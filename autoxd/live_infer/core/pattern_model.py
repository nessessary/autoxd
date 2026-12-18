# coding: utf-8
"""形态识别模型：基于标注点 K 线相对 BOLL 的形态做模板匹配训练与推理。

不使用未来数据：每个标注点的特征只取该 K 线及之前 PATTERN_WINDOW_BARS 根 K 线，
按每根 K 线的开高低收相对 BOLL 中轨/带宽的归一化位置与影线/实体形态构造向量。
训练即保存标注点形态模板，并用留一法与未标注 K 线校准匹配阈值。
"""

from __future__ import annotations

import json
import os
import pickle
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from .. import config
from . import indicators
from .labels import LabelStore
from .local_kline_store import LocalKlineStore
from .models import Signal
from .tdx_client import normalize_code

FEATURES_PER_BAR = 7
# 参考 shape_distill 的 40 根片段统计特征：趋势斜率/BOLL 位置/带宽/ADX/区间位置/涨跌幅/波动率
SUMMARY_FEATURE_COUNT = 12
SUMMARY_FEATURE_NAMES = (
    "slope_all",
    "slope_20",
    "boll_pos_last",
    "boll_pos_mean",
    "boll_w_last",
    "boll_w_slope",
    "adx_last",
    "adx_slope",
    "close_pos_range",
    "total_chg",
    "volatility_20",
    "mid_slope",
)


def pattern_feature_dim(window: int | None = None) -> int:
    window = int(window or config.PATTERN_WINDOW_BARS)
    return window * FEATURES_PER_BAR + SUMMARY_FEATURE_COUNT


def _finite(values) -> bool:
    try:
        arr = np.asarray(values, dtype=float)
        return bool(np.all(np.isfinite(arr)))
    except Exception:
        return False


def pattern_bar_weights(window: int) -> np.ndarray:
    """越靠近当前 K 线的形态权重越高；均值为 1，阈值尺度稳定。"""
    w = np.linspace(0.6, 1.4, int(window), dtype=float)
    w = w / float(np.mean(w))
    local = np.repeat(w, FEATURES_PER_BAR)
    summary = np.full(SUMMARY_FEATURE_COUNT, 0.8, dtype=float)
    return np.concatenate([local, summary])


def _norm_slope(y: np.ndarray) -> float:
    y = np.asarray(y, dtype=float)
    n = len(y)
    if n < 3:
        return 0.0
    mean = float(np.mean(np.abs(y)))
    if not np.isfinite(mean) or mean < 1e-9:
        return 0.0
    try:
        slope = float(np.polyfit(np.arange(n, dtype=float), y, 1)[0] / mean)
    except Exception:
        return 0.0
    return slope if np.isfinite(slope) else 0.0


def extract_pattern_vector(
    five_df: pd.DataFrame,
    five_ind: dict,
    idx: int | None = None,
    window: int | None = None,
) -> np.ndarray | None:
    """提取 idx 处（含之前 window 根）相对 BOLL 的 K 线形态向量。"""
    window = int(window or config.PATTERN_WINDOW_BARS)
    if five_df is None or five_df.empty or window <= 0:
        return None
    n = len(five_df)
    idx = n - 1 if idx is None else int(idx)
    start = idx - window + 1
    if idx < 0 or idx >= n or start < 0:
        return None
    try:
        o = five_df["open"].to_numpy(dtype=float)
        h = five_df["high"].to_numpy(dtype=float)
        l = five_df["low"].to_numpy(dtype=float)
        c = five_df["close"].to_numpy(dtype=float)
        upper = np.asarray(five_ind.get("boll_upper", []), dtype=float)
        mid = np.asarray(five_ind.get("boll_mid", []), dtype=float)
        lower = np.asarray(five_ind.get("boll_lower", []), dtype=float)
    except Exception:
        return None
    if min(len(upper), len(mid), len(lower)) <= idx:
        return None
    feats: list[float] = []
    for j in range(start, idx + 1):
        vals = (o[j], h[j], l[j], c[j], upper[j], mid[j], lower[j])
        if not _finite(vals):
            return None
        band = max(float(upper[j] - lower[j]), abs(float(mid[j])) * 1e-4, 1e-6)
        body_hi = max(o[j], c[j])
        body_lo = min(o[j], c[j])
        feats.extend(
            [
                (c[j] - mid[j]) / band,
                (o[j] - mid[j]) / band,
                (h[j] - mid[j]) / band,
                (l[j] - mid[j]) / band,
                (c[j] - o[j]) / band,
                (h[j] - body_hi) / band,
                (body_lo - l[j]) / band,
            ]
        )

    # 参考 shape_distill 的片段统计特征（只取 idx 及之前）
    seg_start = max(0, idx - int(config.PATTERN_SHAPE_SEGMENT) + 1)
    try:
        adx_all = np.asarray(five_ind.get("adx", np.zeros(n, dtype=float)), dtype=float)
        if len(adx_all) < idx + 1:
            adx_all = np.zeros(n, dtype=float)
        seg_slice = slice(seg_start, idx + 1)
        o_s = o[seg_slice]
        h_s = h[seg_slice]
        l_s = l[seg_slice]
        c_s = c[seg_slice]
        up_s = upper[seg_slice]
        mid_s = mid[seg_slice]
        lo_s = lower[seg_slice]
        adx_s = adx_all[seg_slice]
        mask = (
            np.isfinite(o_s) & np.isfinite(h_s) & np.isfinite(l_s) & np.isfinite(c_s)
            & np.isfinite(up_s) & np.isfinite(mid_s) & np.isfinite(lo_s)
        )
        if int(mask.sum()) >= 5:
            h_s, l_s, c_s = h_s[mask], l_s[mask], c_s[mask]
            up_s, mid_s, lo_s = up_s[mask], mid_s[mask], lo_s[mask]
            adx_valid = adx_s[mask] if len(adx_s) == len(mask) else np.zeros(len(h_s))
            adx_valid = np.where(np.isfinite(adx_valid), adx_valid, 0.0)
            band_s = np.maximum(up_s - lo_s, np.maximum(np.abs(mid_s) * 1e-4, 1e-6))
            fc = np.where(h_s > mid_s, h_s, l_s)
            boll_pos = (c_s - mid_s) / band_s
            boll_w = band_s / np.maximum(np.abs(mid_s), 1e-6)
            hi = float(np.max(h_s))
            lo = float(np.min(l_s))
            rng = max(hi - lo, 1e-9)
            close_pos = float((c_s[-1] - lo) / rng)
            total_chg = float((c_s[-1] / c_s[0] - 1.0) * 100.0 / 5.0) if c_s[0] != 0 else 0.0
            rets = np.diff(c_s) / np.where(np.abs(c_s[:-1]) < 1e-9, 1e-9, c_s[:-1])
            vol_window = rets[-20:] if len(rets) >= 20 else rets
            volatility = float(np.std(vol_window) * 15.0) if len(vol_window) else 0.0
            summary = [
                _norm_slope(fc) * 10.0,
                _norm_slope(fc[-20:]) * 10.0,
                float(boll_pos[-1]),
                float(np.mean(boll_pos)),
                float(boll_w[-1] * 5.0),
                _norm_slope(boll_w) * 10.0,
                float(adx_valid[-1]) / 50.0,
                _norm_slope(adx_valid) * 10.0,
                close_pos,
                total_chg,
                volatility,
                _norm_slope(mid_s) * 10.0,
            ]
            feats.extend([float(v) if np.isfinite(v) else 0.0 for v in summary])
        else:
            feats.extend([0.0] * SUMMARY_FEATURE_COUNT)
    except Exception:
        feats.extend([0.0] * SUMMARY_FEATURE_COUNT)

    vec = np.asarray(feats, dtype=float)
    if vec.size != pattern_feature_dim(window) or not np.all(np.isfinite(vec)):
        return None
    return vec


def _weighted_distances(vec: np.ndarray, templates: np.ndarray, weights: np.ndarray) -> np.ndarray:
    if templates is None or len(templates) == 0:
        return np.array([], dtype=float)
    diff = templates - vec[None, :]
    return np.sqrt(np.mean((diff * diff) * weights[None, :], axis=1))


@dataclass
class PatternPrediction:
    side: str
    distance: float
    threshold: float
    confidence: float
    other_distance: float


class PatternMatcher:
    """标注点形态模板匹配器（纯 numpy，可在 live_infer 环境直接运行）。"""

    def __init__(
        self,
        buy_templates: np.ndarray,
        sell_templates: np.ndarray,
        weights: np.ndarray,
        buy_threshold: float,
        sell_threshold: float,
        window: int,
        margin: float | None = None,
        stats: dict | None = None,
    ):
        window = int(window)
        dim = pattern_feature_dim(window)
        self.buy_templates = np.asarray(buy_templates, dtype=float).reshape((-1, dim)) if buy_templates is not None and np.asarray(buy_templates).size else np.zeros((0, dim))
        self.sell_templates = np.asarray(sell_templates, dtype=float).reshape((-1, dim)) if sell_templates is not None and np.asarray(sell_templates).size else np.zeros((0, dim))
        self.weights = np.asarray(weights, dtype=float)
        if self.weights.size != dim:
            self.weights = pattern_bar_weights(window)
        self.buy_threshold = float(buy_threshold)
        self.sell_threshold = float(sell_threshold)
        self.window = int(window)
        self.margin = float(config.PATTERN_ALERT_MARGIN if margin is None else margin)
        self.stats = dict(stats or {})

    @property
    def ready(self) -> bool:
        return len(self.buy_templates) > 0 or len(self.sell_templates) > 0

    def predict_vector(self, vec: np.ndarray | None) -> PatternPrediction | None:
        if vec is None or not self.ready:
            return None
        vec = np.asarray(vec, dtype=float)
        if vec.size != pattern_feature_dim(self.window):
            return None
        d_buy = _weighted_distances(vec, self.buy_templates, self.weights)
        d_sell = _weighted_distances(vec, self.sell_templates, self.weights)
        min_buy = float(np.min(d_buy)) if len(d_buy) else float("inf")
        min_sell = float(np.min(d_sell)) if len(d_sell) else float("inf")
        cands: list[PatternPrediction] = []
        if len(self.buy_templates) and min_buy <= self.buy_threshold:
            other = min_sell
            if not np.isfinite(other) or other - min_buy >= self.margin:
                conf = max(0.0, min(1.0, 1.0 - min_buy / max(self.buy_threshold, 1e-9)))
                cands.append(PatternPrediction("buy", min_buy, self.buy_threshold, conf, other))
        if len(self.sell_templates) and min_sell <= self.sell_threshold:
            other = min_buy
            if not np.isfinite(other) or other - min_sell >= self.margin:
                conf = max(0.0, min(1.0, 1.0 - min_sell / max(self.sell_threshold, 1e-9)))
                cands.append(PatternPrediction("sell", min_sell, self.sell_threshold, conf, other))
        if not cands:
            return None
        cands.sort(key=lambda p: p.distance / max(p.threshold, 1e-9))
        return cands[0]

    def predict_at(
        self,
        code: str,
        five_df: pd.DataFrame,
        five_ind: dict,
        idx: int | None = None,
    ) -> Signal | None:
        idx = len(five_df) - 1 if idx is None else int(idx)
        vec = extract_pattern_vector(five_df, five_ind, idx, self.window)
        pred = self.predict_vector(vec)
        if pred is None or five_df is None or idx < 0 or idx >= len(five_df):
            return None
        ts = pd.Timestamp(five_df.index[idx])
        try:
            price = float(five_df["close"].iloc[idx])
        except Exception:
            price = float("nan")
        return Signal(
            code=normalize_code(code),
            bar_time=ts,
            side=pred.side,
            source="pattern_model",
            price=price,
            confidence=float(pred.confidence),
        )

    def save(self, path: str | Path | None = None) -> Path:
        path = Path(path or config.PATTERN_MODEL_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "window": self.window,
            "buy_templates": self.buy_templates,
            "sell_templates": self.sell_templates,
            "weights": self.weights,
            "buy_threshold": self.buy_threshold,
            "sell_threshold": self.sell_threshold,
            "margin": self.margin,
            "stats": self.stats,
        }
        tmp = path.with_suffix(path.suffix + ".tmp")
        with open(tmp, "wb") as f:
            pickle.dump(payload, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, path)
        return path

    @classmethod
    def from_file(cls, path: str | Path | None = None) -> "PatternMatcher | None":
        path = Path(path or config.PATTERN_MODEL_PATH)
        if not path.is_file():
            return None
        try:
            with open(path, "rb") as f:
                data = pickle.load(f)
            if not isinstance(data, dict):
                return None
            window = int(data.get("window") or config.PATTERN_WINDOW_BARS)
            weights = data.get("weights")
            if weights is None:
                weights = pattern_bar_weights(window)
            return cls(
                buy_templates=data.get("buy_templates"),
                sell_templates=data.get("sell_templates"),
                weights=weights,
                buy_threshold=float(data.get("buy_threshold", config.PATTERN_DEFAULT_THRESHOLD)),
                sell_threshold=float(data.get("sell_threshold", config.PATTERN_DEFAULT_THRESHOLD)),
                window=window,
                margin=data.get("margin"),
                stats=data.get("stats") or {},
            )
        except Exception:
            return None


def _calibrate_threshold(
    templates: np.ndarray,
    negative_vectors: np.ndarray,
    weights: np.ndarray,
    window: int,
) -> tuple[float, dict]:
    m = len(templates)
    info: dict = {"templates": m}
    if m == 0:
        return float(config.PATTERN_DEFAULT_THRESHOLD), info
    if m >= 2:
        loo: list[float] = []
        for i in range(m):
            others = np.delete(templates, i, axis=0)
            dists = _weighted_distances(templates[i], others, weights)
            loo.append(float(np.min(dists)))
        loo_arr = np.asarray(loo, dtype=float)
        pos_ref = float(np.percentile(loo_arr, 90))
        info["loo_median"] = float(np.percentile(loo_arr, 50))
        info["loo_max"] = float(np.max(loo_arr))
    else:
        pos_ref = float(config.PATTERN_DEFAULT_THRESHOLD)
        info["loo_median"] = float("nan")
        info["loo_max"] = float("nan")
    neg_cap = float("inf")
    if negative_vectors is not None and len(negative_vectors) >= 10:
        ds = []
        for v in negative_vectors:
            d = _weighted_distances(v, templates, weights)
            if len(d):
                ds.append(float(np.min(d)))
        if ds:
            arr = np.asarray(ds, dtype=float)
            # 留出少量极近负样本容差，但限制阈值避免大量误报
            neg_cap = float(np.percentile(arr, 3))
            info["neg_min"] = float(np.min(arr))
            info["neg_p3"] = neg_cap
    threshold = pos_ref * 1.15
    if np.isfinite(neg_cap) and neg_cap > 0:
        threshold = min(threshold, max(neg_cap, config.PATTERN_MIN_THRESHOLD))
    if not np.isfinite(threshold) or threshold <= 0:
        threshold = float(config.PATTERN_DEFAULT_THRESHOLD)
    threshold = max(float(config.PATTERN_MIN_THRESHOLD), float(threshold))
    info["threshold"] = threshold
    return threshold, info


def train_pattern_model(
    model_path: str | Path | None = None,
    labels: list | None = None,
    codes: list[str] | None = None,
    local_store: LocalKlineStore | None = None,
    label_store: LabelStore | None = None,
    window: int | None = None,
    max_negatives: int | None = None,
) -> dict:
    """根据 labels.db 中的人工标注训练形态模板模型并保存到模型文件。"""
    window = int(window or config.PATTERN_WINDOW_BARS)
    model_path = Path(model_path or config.PATTERN_MODEL_PATH)
    own_local = local_store is None
    own_labels = labels is None and label_store is None
    local = local_store or LocalKlineStore()
    store = label_store
    if store is None and labels is None:
        store = LabelStore()
    try:
        if labels is None:
            labels = store.get_labels()
            if codes:
                wanted = {normalize_code(c) for c in codes}
                labels = [lab for lab in labels if normalize_code(lab.code) in wanted]
        elif codes:
            wanted = {normalize_code(c) for c in codes}
            labels = [lab for lab in labels if normalize_code(lab.code) in wanted]
        # 仅支持 5m 标注
        labels = [lab for lab in labels if getattr(lab, "period", "5m") == "5m"]
        by_code: dict[str, list] = {}
        for lab in labels:
            by_code.setdefault(normalize_code(lab.code), []).append(lab)

        buy_vecs: list[np.ndarray] = []
        sell_vecs: list[np.ndarray] = []
        neg_vecs: list[np.ndarray] = []
        skipped_labels = 0
        skipped_codes: list[str] = []
        code_stats: dict[str, dict] = {}
        df_cache: dict[str, tuple[pd.DataFrame, dict, dict[pd.Timestamp, int]]] = {}

        for code, code_labels in by_code.items():
            df = local.load_range(code)
            if df is None or df.empty:
                skipped_codes.append(code)
                skipped_labels += len(code_labels)
                continue
            ind = indicators.compute_five_indicators(df, float("nan"))
            ts_map = {pd.Timestamp(ts): i for i, ts in enumerate(df.index)}
            used_idx: set[int] = set()
            used_count = 0
            for lab in code_labels:
                try:
                    ts = pd.Timestamp(lab.bar_time)
                except Exception:
                    skipped_labels += 1
                    continue
                idx = ts_map.get(ts)
                if idx is None:
                    skipped_labels += 1
                    continue
                vec = extract_pattern_vector(df, ind, idx, window)
                if vec is None:
                    skipped_labels += 1
                    continue
                if lab.side == "buy":
                    buy_vecs.append(vec)
                elif lab.side == "sell":
                    sell_vecs.append(vec)
                else:
                    skipped_labels += 1
                    continue
                used_idx.add(idx)
                used_count += 1
            # 未标注 K 线作为负样本（避开标注点附近少量 K 线）
            exclude = max(0, int(config.PATTERN_NEG_EXCLUDE_BARS))
            neg_indices: list[int] = []
            for idx in range(window - 1, len(df)):
                if any(abs(idx - li) <= exclude for li in used_idx):
                    continue
                neg_indices.append(idx)
            cap = int(max_negatives if max_negatives is not None else config.PATTERN_MAX_NEGATIVES_PER_CODE)
            if cap > 0 and len(neg_indices) > cap:
                pick = np.linspace(0, len(neg_indices) - 1, cap).round().astype(int)
                neg_indices = [neg_indices[int(i)] for i in pick]
            for idx in neg_indices:
                vec = extract_pattern_vector(df, ind, idx, window)
                if vec is not None:
                    neg_vecs.append(vec)
            code_stats[code] = {
                "labels": used_count,
                "skipped_labels": len(code_labels) - used_count,
                "negatives": len(neg_indices),
                "bars": len(df),
            }
            df_cache[code] = (df, ind, ts_map)

        if not buy_vecs and not sell_vecs:
            raise ValueError("没有可用于训练的有效形态标注（需本地有对应股票 5m 数据）")

        buy_arr = np.asarray(buy_vecs, dtype=float) if buy_vecs else np.zeros((0, pattern_feature_dim(window)))
        sell_arr = np.asarray(sell_vecs, dtype=float) if sell_vecs else np.zeros((0, pattern_feature_dim(window)))
        neg_arr = np.asarray(neg_vecs, dtype=float) if neg_vecs else np.zeros((0, pattern_feature_dim(window)))
        weights = pattern_bar_weights(window)
        buy_thr, buy_info = _calibrate_threshold(buy_arr, neg_arr, weights, window)
        sell_thr, sell_info = _calibrate_threshold(sell_arr, neg_arr, weights, window)
        stats = {
            "trained_at": datetime.now().isoformat(timespec="seconds"),
            "window": window,
            "buy_labels": int(len(buy_arr)),
            "sell_labels": int(len(sell_arr)),
            "negatives": int(len(neg_arr)),
            "skipped_labels": int(skipped_labels),
            "skipped_codes": skipped_codes,
            "codes": code_stats,
            "buy_threshold": float(buy_thr),
            "sell_threshold": float(sell_thr),
            "buy_calibration": buy_info,
            "sell_calibration": sell_info,
        }
        matcher = PatternMatcher(
            buy_arr,
            sell_arr,
            weights,
            buy_thr,
            sell_thr,
            window,
            stats=stats,
        )
        saved = matcher.save(model_path)
        stats["model_path"] = str(saved)
        return stats
    finally:
        if own_labels and store is not None:
            try:
                store.close()
            except Exception:
                pass
        if own_local:
            try:
                local.close()
            except Exception:
                pass


def _main() -> None:  # 手动训练入口: python -m autoxd.live_infer.core.pattern_model
    import argparse

    parser = argparse.ArgumentParser(description="训练 live_infer 形态识别模型")
    parser.add_argument("--codes", nargs="*", default=None, help="只训练指定股票代码")
    parser.add_argument("--model", default=None, help="模型输出路径")
    args = parser.parse_args()
    stats = train_pattern_model(model_path=args.model, codes=args.codes)
    print(json.dumps(stats, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    _main()
