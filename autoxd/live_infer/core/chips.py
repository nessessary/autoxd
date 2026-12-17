# coding: utf-8
"""通达信筹码分布计算（按 TCalc.dll WINNER 逻辑）。"""

from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class ChipProfile:
    prices: np.ndarray          # 价格档位，升序
    chips: np.ndarray           # 筹码占比，与 prices 对齐，合计为 1
    date: pd.Timestamp | None   # 成本分布日期（最新日线日期）
    reference_price: float      # 计算获利比例使用的参考价
    profit_ratio: float         # 获利比例，0~1
    avg_cost: float             # 平均成本
    cost70_low: float
    cost70_high: float
    cost70_concentration: float
    cost90_low: float
    cost90_high: float
    cost90_concentration: float


def _price_index(price: float) -> int:
    return int(math.floor(float(price) * 100.0 + 0.503))


def _finite(v) -> bool:
    try:
        return v is not None and math.isfinite(float(v))
    except Exception:
        return False


def _cost_quantile(cumulative: np.ndarray, prices: np.ndarray, q: float) -> float:
    q = max(0.0, min(1.0, float(q)))
    if len(prices) == 0:
        return float("nan")
    try:
        return float(np.interp(q, cumulative, prices))
    except Exception:
        return float("nan")


def _concentration(low: float, high: float) -> float:
    if not (_finite(low) and _finite(high)):
        return float("nan")
    mid = (low + high) / 2.0
    if mid <= 0:
        return 0.0
    return max(0.0, (high - low) / mid * 100.0)


def compute_chip_distribution(
    daily_df: pd.DataFrame | None,
    turnover_pct=None,
    reference_price: float | None = None,
) -> ChipProfile | None:
    """按通达信 WINNER / 筹码分布逻辑计算筹码分布。

    daily_df: 日线数据，需要 high/low/close，可选 volume（手）
    turnover_pct: 与 daily_df 对齐的换手率百分数数组（例如 2.5 表示 2.5%）
    reference_price: 计算获利比例的价格；缺省用最新日线收盘价
    """
    if daily_df is None or len(daily_df) == 0:
        return None

    df = daily_df
    try:
        highs = df["high"].to_numpy(dtype=float)
        lows = df["low"].to_numpy(dtype=float)
        closes = df["close"].to_numpy(dtype=float)
    except Exception:
        return None
    if len(highs) == 0:
        return None

    if "volume" in df.columns:
        volumes = df["volume"].to_numpy(dtype=float)
    else:
        volumes = np.full(len(df), np.nan, dtype=float)

    if turnover_pct is None:
        turnover = np.full(len(df), np.nan, dtype=float)
    else:
        try:
            turnover = np.asarray(turnover_pct, dtype=float)
        except Exception:
            turnover = np.full(len(df), np.nan, dtype=float)
        if len(turnover) < len(df):
            pad = np.full(len(df) - len(turnover), np.nan, dtype=float)
            turnover = np.concatenate([turnover, pad])
        elif len(turnover) > len(df):
            turnover = turnover[-len(df):]
    turnover_frac = turnover / 100.0

    valid = np.isfinite(highs) & np.isfinite(lows) & (highs > 0) & (lows > 0)
    if not valid.any():
        return None

    finite_lows = lows[valid]
    finite_highs = highs[valid]
    min_low = float(np.min(finite_lows))
    max_high = float(np.max(finite_highs))
    if not np.isfinite(min_low) or not np.isfinite(max_high) or max_high > 10000.0:
        return None

    lo0 = int(math.floor(min_low * 100.0 + 1.503))
    hi0 = int(math.floor(max_high * 100.0 - 0.497))
    n_bins = hi0 - lo0 + 1
    if n_bins < 1:
        return None

    bar_count = len(df)
    start = 0
    if bar_count * n_bins > 50_000_000:
        start = max(0, bar_count - 50_000_000 // n_bins)

    chips = np.zeros(n_bins, dtype=np.float64)
    for i in range(start, bar_count):
        if not valid[i]:
            continue
        t = turnover_frac[i]
        if not np.isfinite(t) or t == 0.0:
            continue

        # 旧筹码按换手率衰减
        chips *= (1.0 - t)

        # 新增筹码量：优先用成交量（与通达信 Q 一致），否则退回换手率
        v = volumes[i] if i < len(volumes) else float("nan")
        q = float(v) if np.isfinite(v) and v > 0 else float(t)

        lo = _price_index(lows[i]) - lo0
        hi = _price_index(highs[i]) - lo0
        lo = max(0, min(n_bins - 1, lo))
        hi = max(0, min(n_bins - 1, hi))

        mid = int(math.floor((lo + hi) * 0.5 + 0.503))
        if mid == lo or mid == hi:
            chips[mid] += q
        else:
            w = mid - lo
            h = q / w
            left_k = np.arange(w, dtype=np.float64)
            chips[lo:mid] += left_k * (h / w)

            w2 = hi - mid
            right_j = np.arange(w2 + 1, dtype=np.float64)
            chips[mid:hi + 1] += (w2 - right_j) * (h / w2)

    total = float(chips.sum())
    if not np.isfinite(total) or total <= 1e-12:
        return None
    chips /= total

    prices = np.arange(lo0, hi0 + 1, dtype=np.float64) / 100.0
    try:
        last_date = pd.Timestamp(df.index[-1])
    except Exception:
        last_date = None

    if reference_price is None or not _finite(reference_price):
        ref = float(closes[-1]) if len(closes) and _finite(closes[-1]) else float(prices[-1])
    else:
        ref = float(reference_price)

    idx = _price_index(ref) - lo0
    if idx < 0:
        profit_ratio = 0.0
    else:
        idx = min(idx, n_bins - 1)
        profit_ratio = float(chips[:idx + 1].sum())
    profit_ratio = max(0.0, min(1.0, profit_ratio))

    finite_price = np.isfinite(prices) & np.isfinite(chips)
    if finite_price.any():
        p = prices[finite_price]
        c = chips[finite_price]
        avg_cost = float(np.sum(p * c) / max(float(np.sum(c)), 1e-12))
    else:
        avg_cost = float("nan")

    cumulative = np.cumsum(chips)
    c70_low = _cost_quantile(cumulative, prices, 0.15)
    c70_high = _cost_quantile(cumulative, prices, 0.85)
    c90_low = _cost_quantile(cumulative, prices, 0.05)
    c90_high = _cost_quantile(cumulative, prices, 0.95)

    return ChipProfile(
        prices=prices,
        chips=chips,
        date=last_date,
        reference_price=ref,
        profit_ratio=profit_ratio,
        avg_cost=avg_cost,
        cost70_low=c70_low,
        cost70_high=c70_high,
        cost70_concentration=_concentration(c70_low, c70_high),
        cost90_low=c90_low,
        cost90_high=c90_high,
        cost90_concentration=_concentration(c90_low, c90_high),
    )
