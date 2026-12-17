# coding: utf-8
"""BOLL 规则预测信号（预留后续模型适配）。"""

from __future__ import annotations

from typing import Iterable

import numpy as np
import pandas as pd

from .models import Signal


def predict_boll_signals(
    code: str,
    five_df: pd.DataFrame,
    five_ind: dict[str, np.ndarray],
    source: str = "boll_rule",
) -> list[Signal]:
    if five_df is None or five_df.empty or not five_ind:
        return []
    close = five_df["close"].to_numpy(dtype=float)
    mid = np.asarray(five_ind.get("boll_mid", []), dtype=float)
    upper = np.asarray(five_ind.get("boll_upper", []), dtype=float)
    lower = np.asarray(five_ind.get("boll_lower", []), dtype=float)
    n = len(five_df)
    if len(mid) != n or len(upper) != n or len(lower) != n:
        return []
    times = five_df.index
    signals: list[Signal] = []
    seen: set[tuple] = set()
    for i in range(1, n):
        c = close[i]
        prev = close[i - 1]
        m = mid[i]
        u = upper[i]
        l = lower[i]
        if not (np.isfinite(c) and np.isfinite(prev) and np.isfinite(m) and np.isfinite(u) and np.isfinite(l)):
            continue
        lower_half = (m + l) / 2.0
        upper_half = (u + m) / 2.0
        side = None
        if c < prev and c < lower_half and c < m:
            side = "buy"
        elif c > prev and c > upper_half and c > m:
            side = "sell"
        if side is None:
            continue
        ts = pd.Timestamp(times[i])
        sig = Signal(code=code, bar_time=ts, side=side, source=source, price=float(c))
        if sig.key in seen:
            continue
        seen.add(sig.key)
        signals.append(sig)
    return signals


def dedup_signals(signals: Iterable[Signal]) -> list[Signal]:
    out: list[Signal] = []
    seen: set[tuple] = set()
    for s in signals:
        if s.key in seen:
            continue
        seen.add(s.key)
        out.append(s)
    return out
