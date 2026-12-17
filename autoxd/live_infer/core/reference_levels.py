# coding: utf-8
"""价格压力/支撑线、日线 MA30/MA60 及其因果序列。"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .. import config
from .indicators import sma
from .models import DailyReference


def _window_weights(win: pd.DataFrame) -> np.ndarray:
    field = config.PRESSURE_STAT_FIELD
    weights = None
    if field == "amount" and "amount" in win.columns:
        weights = win["amount"].to_numpy(dtype=float)
        invalid = ~np.isfinite(weights) | (weights <= 0)
        if invalid.all() and config.PRESSURE_FALLBACK_VOLUME_WHEN_AMOUNT_MISSING:
            weights = win["volume"].to_numpy(dtype=float)
        else:
            # 个别缺失的 amount 用 volume 权重替代比例交给 fallback 处理
            if invalid.any() and config.PRESSURE_FALLBACK_VOLUME_WHEN_AMOUNT_MISSING:
                v = win["volume"].to_numpy(dtype=float)
                weights = np.where(invalid, v, weights)
    if weights is None:
        weights = win["volume"].to_numpy(dtype=float)
    weights = np.asarray(weights, dtype=float)
    weights = np.where(np.isfinite(weights) & (weights > 0), weights, 0.0)
    return weights


def calc_pressure_price(window: pd.DataFrame, bins: int | None = None, min_days: int | None = None) -> float:
    """根据窗口内日线成交分布找连续密集成交区中心价位。

    约定：
    - 每个交易日的成交权重均匀分布到其 [low, high] 覆盖的价格档；
    - 一个价格档被至少 min_days 个交易日覆盖才视为“连续密集”候选；
    - 在连续候选档中取总权重最大的连续价格带，返回其成交加权中心价；
    - 若没有档达到 min_days，退化为权重最高的价格档中心。
    """
    if window is None or window.empty:
        return float("nan")
    bins = int(bins or config.PRESSURE_PRICE_BINS)
    bins = max(8, bins)
    min_days = int(min_days or config.PRESSURE_MIN_DAYS)
    if len(window) < 2:
        return float("nan")
    low = window["low"].to_numpy(dtype=float)
    high = window["high"].to_numpy(dtype=float)
    close = window["close"].to_numpy(dtype=float)
    weights = _window_weights(window)
    valid = np.isfinite(low) & np.isfinite(high) & np.isfinite(close) & (weights > 0)
    if valid.sum() < 2:
        return float("nan")
    low, high, close, weights = low[valid], high[valid], close[valid], weights[valid]
    pmin = float(np.nanmin(low))
    pmax = float(np.nanmax(high))
    if not np.isfinite(pmin) or not np.isfinite(pmax) or pmax <= pmin:
        return float(pmin) if np.isfinite(pmin) else float("nan")

    edges = np.linspace(pmin, pmax, bins + 1)
    centers = (edges[:-1] + edges[1:]) / 2.0
    bin_weight = np.zeros(bins, dtype=float)
    day_count = np.zeros(bins, dtype=int)
    for lo, hi, cl, w in zip(low, high, close, weights):
        if hi < lo:
            lo, hi = hi, lo
        if hi - lo <= (pmax - pmin) * 1e-9:
            idx = int(np.argmin(np.abs(centers - cl)))
            bin_weight[idx] += w
            day_count[idx] += 1
            continue
        mask = (centers >= lo) & (centers <= hi)
        if not mask.any():
            idx = int(np.argmin(np.abs(centers - cl)))
            bin_weight[idx] += w
            day_count[idx] += 1
            continue
        share = w / float(mask.sum())
        bin_weight[mask] += share
        day_count[mask] += 1

    # 连续候选段
    active = day_count >= max(1, min_days)
    runs: list[tuple[int, int]] = []
    i = 0
    while i < bins:
        if not active[i]:
            i += 1
            continue
        j = i
        while j + 1 < bins and active[j + 1]:
            j += 1
        runs.append((i, j + 1))
        i = j + 1
    if runs:
        def score(run):
            s, e = run
            return float(bin_weight[s:e].sum())

        start, end = max(runs, key=score)
    else:
        idx = int(np.nanargmax(bin_weight)) if np.any(bin_weight > 0) else 0
        start, end = idx, idx + 1
    w = bin_weight[start:end]
    c = centers[start:end]
    total = float(w.sum())
    if total <= 0:
        return float(np.nanmean(c))
    return float(np.sum(c * w) / total)


def compute_daily_reference(daily_df: pd.DataFrame) -> DailyReference:
    """计算整段日线的因果参考序列。

    pressure[i] 只使用 i 之前（默认不含 i）的窗口日线；
    ma30/ma60[i] 只使用截至 i 的日线收盘价。
    """
    if daily_df is None or daily_df.empty:
        empty = np.array([], dtype=float)
        return DailyReference(ma30=empty, ma60=empty, pressure=empty)
    c = daily_df["close"].to_numpy(dtype=float)
    n = len(daily_df)
    ma30 = sma(c, config.MA_SHORT)
    ma60 = sma(c, config.MA_LONG)
    pressure = np.full(n, np.nan, dtype=float)
    window_days = int(config.PRESSURE_WINDOW_DAYS)
    include_current = bool(config.PRESSURE_INCLUDE_CURRENT_DAY)
    for i in range(n):
        end = i + 1 if include_current else i
        start = max(0, end - window_days)
        if end - start < max(2, min(10, window_days)):
            continue
        window = daily_df.iloc[start:end]
        pressure[i] = calc_pressure_price(window)
    return DailyReference(ma30=ma30, ma60=ma60, pressure=pressure)


def is_valid_price(value: float) -> bool:
    return isinstance(value, (int, float, np.floating)) and math.isfinite(float(value)) and float(value) > 0
