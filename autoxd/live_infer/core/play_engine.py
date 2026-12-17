# coding: utf-8
"""Play 功能引擎：历史数据按 5 分钟游标揭示，防未来数据。"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .. import config
from . import indicators, reference_levels, signals
from .models import DailyReference, Signal
from .tdx_client import merge_bars_df, normalize_bars_df, normalize_code


@dataclass
class PlayVisible:
    code: str
    five_df: pd.DataFrame
    daily_df: pd.DataFrame
    daily_ind: dict[str, np.ndarray]
    five_ind: dict[str, np.ndarray]
    daily_ref: DailyReference
    signals: list[Signal]
    five_count: int
    daily_count: int
    cursor: int
    start_idx: int
    end_idx: int
    current_time: pd.Timestamp


class PlayEngine:
    def __init__(
        self,
        code: str,
        daily_df: pd.DataFrame,
        five_df: pd.DataFrame,
        start_time: str | pd.Timestamp,
        end_time: str | pd.Timestamp | None = None,
        float_shares: float = float("nan"),
        warmup_bars: int = config.PLAY_WARMUP_5M,
    ):
        self.code = normalize_code(code)
        self.full_daily = normalize_bars_df(daily_df)
        self.full_five = normalize_bars_df(five_df)
        if self.full_five.empty:
            raise ValueError("no 5-minute data for Play")
        start_ts = pd.Timestamp(start_time)
        # 起始时间吸附到不早于该时间的第一根有效 5 分钟 K 线；若晚于最后则取最后
        pos = int(self.full_five.index.searchsorted(start_ts, side="left"))
        if pos >= len(self.full_five):
            pos = len(self.full_five) - 1
        # 保留起始前预热段（如果加载数据里包含更早 bars）
        warm_start = max(0, pos - int(warmup_bars))
        if warm_start > 0:
            # 为保持游标 x 坐标简单：保留完整预热段，但游标从 pos 相对索引开始
            pass
        self._cursor_abs = pos
        self._start_abs = pos
        if end_time is not None and str(end_time).strip() != "":
            end_ts = pd.Timestamp(end_time)
            end_pos = int(self.full_five.index.searchsorted(end_ts, side="right")) - 1
            if end_pos < self._start_abs:
                raise ValueError("Play end time is before start time")
            self._end_abs = min(end_pos, len(self.full_five) - 1)
        else:
            self._end_abs = len(self.full_five) - 1

        self.float_shares = float(float_shares) if np.isfinite(float_shares) else float("nan")
        self.full_daily_ind = indicators.compute_daily_indicators(self.full_daily, self.float_shares)
        self.full_five_ind = indicators.compute_five_indicators(self.full_five, self.float_shares)
        self.full_daily_ref = reference_levels.compute_daily_reference(self.full_daily)
        self._all_signals = signals.predict_boll_signals(self.code, self.full_five, self.full_five_ind)
        self.play_session_id = pd.Timestamp.now().strftime("play_%Y%m%d%H%M%S")

    @property
    def cursor(self) -> int:
        return self._cursor_abs

    @property
    def start_idx(self) -> int:
        return self._start_abs

    @property
    def end_idx(self) -> int:
        return self._end_abs

    @property
    def total_steps(self) -> int:
        return self._end_abs - self._start_abs + 1

    @property
    def actual_start_time(self) -> pd.Timestamp:
        return pd.Timestamp(self.full_five.index[self._start_abs])

    @property
    def current_time(self) -> pd.Timestamp:
        return pd.Timestamp(self.full_five.index[self._cursor_abs])

    @property
    def is_finished(self) -> bool:
        return self._cursor_abs >= self._end_abs

    def _completed_daily_count_for_ts(self, ts: pd.Timestamp) -> int:
        if self.full_daily.empty:
            return 0
        dates = self.full_daily.index.normalize().to_numpy(dtype="datetime64[ns]")
        target = pd.Timestamp(ts).normalize().to_datetime64()
        # 严格只显示当前模拟日期之前已收盘的日线；若想看当日合成日 K 可后续扩展策略
        return int(np.searchsorted(dates, target, side="left"))

    def visible_daily_count(self) -> int:
        return self._completed_daily_count_for_ts(self.current_time)

    def visible_five_count(self) -> int:
        return self._cursor_abs + 1

    def visible_data(self) -> PlayVisible:
        fc = self.visible_five_count()
        dc = self.visible_daily_count()
        five_df = self.full_five.iloc[:fc]
        daily_df = self.full_daily.iloc[:dc]
        five_ind = {k: v[:fc] for k, v in self.full_five_ind.items()}
        daily_ind = {k: v[:dc] for k, v in self.full_daily_ind.items()}
        # 参考线数组只取到可见日线（因果序列保证前 dc 个不依赖未来）
        daily_ref = self.full_daily_ref.sliced(dc)
        current_ts = self.current_time
        # 预测点只显示当前游标及之前，且来自已加载的因果规则序列
        vis_signals = [s for s in self._all_signals if pd.Timestamp(s.bar_time) <= current_ts]
        return PlayVisible(
            code=self.code,
            five_df=five_df,
            daily_df=daily_df,
            daily_ind=daily_ind,
            five_ind=five_ind,
            daily_ref=daily_ref,
            signals=vis_signals,
            five_count=fc,
            daily_count=dc,
            cursor=self._cursor_abs,
            start_idx=self._start_abs,
            end_idx=self._end_abs,
            current_time=current_ts,
        )

    def step_forward(self) -> bool:
        if self._cursor_abs >= self._end_abs:
            return False
        self._cursor_abs += 1
        return True

    def advance_to(self, target_cursor: int) -> bool:
        t = max(self._start_abs, min(int(target_cursor), self._end_abs))
        if t == self._cursor_abs:
            return False
        self._cursor_abs = t
        return True

    def reset(self) -> None:
        self._cursor_abs = self._start_abs

    def set_cursor(self, cursor: int) -> None:
        self._cursor_abs = max(self._start_abs, min(int(cursor), self._end_abs))
