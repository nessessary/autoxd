# coding: utf-8
"""数据结构定义。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd


@dataclass
class Quote:
    code: str
    name: str = ""
    price: float = float("nan")
    prev_close: float = float("nan")
    open: float = float("nan")
    high: float = float("nan")
    low: float = float("nan")
    volume: float = float("nan")
    amount: float = float("nan")
    turnover_rate: float = float("nan")
    volume_ratio: float = float("nan")
    status: str = ""

    @property
    def change(self) -> float:
        if not (np.isfinite(self.price) and np.isfinite(self.prev_close)) or self.prev_close == 0:
            return float("nan")
        return self.price - self.prev_close

    @property
    def change_pct(self) -> float:
        if not (np.isfinite(self.price) and np.isfinite(self.prev_close)) or self.prev_close == 0:
            return float("nan")
        return (self.price / self.prev_close - 1.0) * 100.0


@dataclass(frozen=True)
class Signal:
    code: str
    bar_time: pd.Timestamp
    side: str  # "buy" / "sell"
    source: str  # "boll_rule" / "model"
    price: float
    confidence: float | None = None

    @property
    def key(self) -> tuple[str, pd.Timestamp, str, str]:
        return (self.code, pd.Timestamp(self.bar_time), self.side, self.source)


@dataclass
class DailyReference:
    ma30: np.ndarray
    ma60: np.ndarray
    pressure: np.ndarray

    def sliced(self, count: int) -> "DailyReference":
        count = max(0, min(int(count), len(self.ma30)))
        return DailyReference(
            ma30=self.ma30[:count],
            ma60=self.ma60[:count],
            pressure=self.pressure[:count],
        )

    def latest_levels(self, visible_count: int | None = None) -> dict[str, float]:
        n = len(self.ma30) if visible_count is None else min(int(visible_count), len(self.ma30))
        if n <= 0:
            return {"ma30": float("nan"), "ma60": float("nan"), "pressure": float("nan")}
        i = n - 1
        return {
            "ma30": float(self.ma30[i]),
            "ma60": float(self.ma60[i]),
            "pressure": float(self.pressure[i]),
        }


@dataclass
class DisplayState:
    code: str
    feed_kind: str  # live / history / play
    daily_df: pd.DataFrame
    five_df: pd.DataFrame
    daily_ind: dict[str, np.ndarray]
    five_ind: dict[str, np.ndarray]
    daily_ref: DailyReference
    signals: list[Signal]
    quote: Quote | None = None
    daily_visible_count: int | None = None
    five_visible_count: int | None = None
    play_time: pd.Timestamp | None = None
    play_state: str = "IDLE"
    status: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def visible_daily_count(self) -> int:
        n = len(self.daily_df)
        if self.daily_visible_count is None:
            return n
        return max(0, min(int(self.daily_visible_count), n))

    @property
    def visible_five_count(self) -> int:
        n = len(self.five_df)
        if self.five_visible_count is None:
            return n
        return max(0, min(int(self.five_visible_count), n))
