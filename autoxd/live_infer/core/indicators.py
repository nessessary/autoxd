# coding: utf-8
"""纯 numpy/pandas 指标计算，全部只使用当前及过去数据。"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .. import config


def _to_float_array(values) -> np.ndarray:
    return np.asarray(values, dtype=float)


def sma(values, n: int) -> np.ndarray:
    arr = _to_float_array(values)
    if arr.size == 0 or n <= 0:
        return np.full(arr.shape, np.nan, dtype=float)
    s = pd.Series(arr)
    return s.rolling(window=int(n), min_periods=int(n)).mean().to_numpy(dtype=float)


def ema_tdx(values, n: int) -> np.ndarray:
    """类通达信 EXPMEMA/EMA：首值作为种子，再递推 alpha=2/(n+1)。"""
    arr = _to_float_array(values)
    out = np.full(arr.shape, np.nan, dtype=float)
    if arr.size == 0 or n <= 0:
        return out
    finite = np.isfinite(arr)
    if not finite.any():
        return out
    seed = int(np.argmax(finite))
    out[seed] = arr[seed]
    alpha = 2.0 / (float(n) + 1.0)
    prev = out[seed]
    for i in range(seed + 1, len(arr)):
        if np.isfinite(arr[i]):
            prev = alpha * arr[i] + (1.0 - alpha) * prev
            out[i] = prev
        else:
            out[i] = prev
    return out


def boll(closes, n: int = config.BOLL_N, k: float = config.BOLL_K) -> dict[str, np.ndarray]:
    c = _to_float_array(closes)
    mid = sma(c, n)
    if c.size == 0:
        empty = np.array([], dtype=float)
        return {"upper": empty, "mid": empty, "lower": empty}
    # 与通达信公式一致：对 (C-MID)^2 做 N 周期均值后开方
    dev = pd.Series((c - mid) ** 2)
    var = dev.rolling(window=int(n), min_periods=int(n)).mean().to_numpy(dtype=float)
    std = np.sqrt(np.maximum(var, 0.0))
    return {
        "upper": mid + float(k) * std,
        "mid": mid,
        "lower": mid - float(k) * std,
    }


def dmi(
    highs,
    lows,
    closes,
    n: int = config.DMI_N,
    m: int = config.DMI_M,
) -> dict[str, np.ndarray]:
    h = _to_float_array(highs)
    l = _to_float_array(lows)
    c = _to_float_array(closes)
    size = len(c)
    if size == 0:
        empty = np.array([], dtype=float)
        return {"pdi": empty, "mdi": empty, "adx": empty, "adxr": empty}

    mtr = np.zeros(size, dtype=float)
    hd = np.zeros(size, dtype=float)
    ld = np.zeros(size, dtype=float)
    if size > 0:
        mtr[0] = h[0] - l[0] if np.isfinite(h[0]) and np.isfinite(l[0]) else 0.0
    for i in range(1, size):
        if np.isfinite(c[i - 1]):
            mtr[i] = max(
                h[i] - l[i],
                abs(h[i] - c[i - 1]),
                abs(c[i - 1] - l[i]),
            )
            hd[i] = h[i] - h[i - 1]
            ld[i] = l[i - 1] - l[i]
            if not (hd[i] > 0 and hd[i] > ld[i]):
                hd[i] = 0.0
            if not (ld[i] > 0 and ld[i] > hd[i]):
                ld[i] = 0.0

    mtr_ema = ema_tdx(mtr, n)
    dmp = ema_tdx(hd, n)
    dmm = ema_tdx(ld, n)

    pdi = np.full(size, np.nan, dtype=float)
    mdi = np.full(size, np.nan, dtype=float)
    valid_tr = np.isfinite(mtr_ema) & (mtr_ema > 1e-12)
    pdi[valid_tr] = dmp[valid_tr] * 100.0 / mtr_ema[valid_tr]
    mdi[valid_tr] = dmm[valid_tr] * 100.0 / mtr_ema[valid_tr]

    denom = pdi + mdi
    dx = np.full(size, np.nan, dtype=float)
    good = np.isfinite(denom) & (np.abs(denom) > 1e-12)
    dx[good] = np.abs(mdi[good] - pdi[good]) / denom[good] * 100.0
    adx = ema_tdx(dx, m)
    adxr = ema_tdx(adx, m)
    return {"pdi": pdi, "mdi": mdi, "adx": adx, "adxr": adxr}


def turnover_rate(volume_hands, float_shares: float | None) -> np.ndarray:
    """TDX K 线/报价成交量单位为手（1 手=100 股），流通股本单位为股。"""
    v = _to_float_array(volume_hands)
    if float_shares is None or not np.isfinite(float_shares) or float_shares <= 0:
        return np.full(v.shape, np.nan, dtype=float)
    return v * 100.0 / float(float_shares) * 100.0


def _empty_indicator_dict(keys: tuple[str, ...]) -> dict[str, np.ndarray]:
    return {key: np.array([], dtype=float) for key in keys}


def compute_daily_indicators(daily_df: pd.DataFrame, float_shares: float | None) -> dict[str, np.ndarray]:
    if daily_df is None or daily_df.empty:
        return _empty_indicator_dict(
            ("ma30", "ma60", "pdi", "mdi", "adx", "adxr", "turnover_rate", "turnover_ma5", "turnover_ma10")
        )
    c = daily_df["close"].to_numpy(dtype=float)
    h = daily_df["high"].to_numpy(dtype=float)
    l = daily_df["low"].to_numpy(dtype=float)
    v = daily_df["volume"].to_numpy(dtype=float)
    dmi_d = dmi(h, l, c, config.DMI_N, config.DMI_M)
    tr = turnover_rate(v, float_shares)
    return {
        "ma30": sma(c, config.MA_SHORT),
        "ma60": sma(c, config.MA_LONG),
        "pdi": dmi_d["pdi"],
        "mdi": dmi_d["mdi"],
        "adx": dmi_d["adx"],
        "adxr": dmi_d["adxr"],
        "turnover_rate": tr,
        "turnover_ma5": sma(tr, config.TURNOVER_MA_FAST),
        "turnover_ma10": sma(tr, config.TURNOVER_MA_SLOW),
    }


def compute_five_indicators(five_df: pd.DataFrame, float_shares: float | None) -> dict[str, np.ndarray]:
    if five_df is None or five_df.empty:
        return _empty_indicator_dict(
            (
                "boll_upper",
                "boll_mid",
                "boll_lower",
                "pdi",
                "mdi",
                "adx",
                "adxr",
                "turnover_rate",
                "turnover_ma5",
                "turnover_ma10",
            )
        )
    c = five_df["close"].to_numpy(dtype=float)
    h = five_df["high"].to_numpy(dtype=float)
    l = five_df["low"].to_numpy(dtype=float)
    v = five_df["volume"].to_numpy(dtype=float)
    b = boll(c, config.BOLL_N, config.BOLL_K)
    dmi_d = dmi(h, l, c, config.DMI_N, config.DMI_M)
    tr = turnover_rate(v, float_shares)
    return {
        "boll_upper": b["upper"],
        "boll_mid": b["mid"],
        "boll_lower": b["lower"],
        "pdi": dmi_d["pdi"],
        "mdi": dmi_d["mdi"],
        "adx": dmi_d["adx"],
        "adxr": dmi_d["adxr"],
        "turnover_rate": tr,
        "turnover_ma5": sma(tr, config.TURNOVER_MA_FAST),
        "turnover_ma10": sma(tr, config.TURNOVER_MA_SLOW),
    }
