# coding: utf-8
"""行情数据服务：TDX 拉取、本地 5 分钟库写穿、定时轮询、Play 数据加载。"""

from __future__ import annotations

import math
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Callable

import numpy as np
import pandas as pd
from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from .. import config
from .local_kline_store import LocalKlineStore
from .tdx_client import (
    QuoteData,
    TdxClient,
    TdxError,
    merge_bars_df,
    normalize_bars_df,
    normalize_code,
)


def _empty_snapshot() -> dict:
    return {
        "daily": normalize_bars_df(None),
        "five": normalize_bars_df(None),
        "quote": None,
        "float_shares": float("nan"),
    }


class DataService(QObject):
    data_updated = pyqtSignal(object, str, int)  # payload, feed_kind('live'/'play_loaded'/...), generation
    status_changed = pyqtSignal(str)
    error_occurred = pyqtSignal(str)
    _task_done = pyqtSignal(str, int, object)
    _task_failed = pyqtSignal(str, int, str)

    def __init__(
        self,
        local_store: LocalKlineStore | None = None,
        client_factory: Callable[[], TdxClient] = TdxClient,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.local_store = local_store or LocalKlineStore()
        self.client_factory = client_factory
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="live_infer_tdx")
        self._client: TdxClient | None = None
        self._code: str | None = None
        self._generation = 0
        self._daily = normalize_bars_df(None)
        self._five = normalize_bars_df(None)
        self._quote: QuoteData | None = None
        self._float_shares = float("nan")
        self._polling_enabled = False
        self._inflight: set[tuple[str, int]] = set()

        self._quote_timer = QTimer(self)
        self._quote_timer.setInterval(config.QUOTE_POLL_MS)
        self._quote_timer.timeout.connect(self._poll_quote)
        self._five_timer = QTimer(self)
        self._five_timer.setInterval(config.FIVE_POLL_MS)
        self._five_timer.timeout.connect(self._poll_five)
        self._daily_timer = QTimer(self)
        self._daily_timer.setInterval(config.DAILY_POLL_MS)
        self._daily_timer.timeout.connect(self._poll_daily)

        self._task_done.connect(self._on_task_done)
        self._task_failed.connect(self._on_task_failed)

    # ---------------- public API ----------------
    def start_live(self, code: str) -> None:
        code_n = normalize_code(code)
        self.stop_polling()
        self._code = code_n
        self._generation += 1
        gen = self._generation
        self._daily = normalize_bars_df(None)
        self._five = normalize_bars_df(None)
        self._quote = None
        self._float_shares = float("nan")
        self.status_changed.emit("加载实时行情...")
        self._submit("initial", gen, self._task_initial, code_n)

    def stop_polling(self) -> None:
        self._polling_enabled = False
        for timer in (self._quote_timer, self._five_timer, self._daily_timer):
            timer.stop()

    def load_play_data(self, code: str, start_time: str | pd.Timestamp, end_time: str | pd.Timestamp | None) -> None:
        code_n = normalize_code(code)
        self.stop_polling()
        self._generation += 1
        gen = self._generation
        self.status_changed.emit("加载 Play 历史数据...")
        self._submit("play", gen, self._task_play, code_n, start_time, end_time)

    def load_older_history(self, code: str, start_time: str | pd.Timestamp) -> None:
        """正常界面向前加载更早历史（只追加合并，不进入 Play）。"""
        code_n = normalize_code(code)
        gen = self._generation
        self._submit("history_more", gen, self._task_history_more, code_n, start_time)

    def shutdown(self) -> None:
        self.stop_polling()
        self._generation += 1
        try:
            self._executor.shutdown(wait=False, cancel_futures=True)
        except Exception:
            self._executor.shutdown(wait=False)
        self.local_store.close()

    # ---------------- worker helpers ----------------
    def _get_client(self) -> TdxClient:
        if self._client is None:
            self._client = self.client_factory()
        return self._client

    def _submit(self, task: str, gen: int, fn, *args) -> None:
        key = (task, gen)
        if key in self._inflight:
            return
        self._inflight.add(key)
        self._executor.submit(self._run_task, task, gen, fn, args)

    def _run_task(self, task: str, gen: int, fn, args: tuple) -> None:
        try:
            result = fn(gen, *args)
            self._task_done.emit(task, gen, result)
        except Exception as exc:
            self._task_failed.emit(task, gen, f"{type(exc).__name__}: {exc}")

    def _task_initial(self, gen: int, code: str) -> dict:
        client = self._get_client()
        quote = self._safe_quote(client, code)
        float_shares = self._safe_float_shares(client, code)
        daily = self._fetch_daily_live(client, code)
        five = self._fetch_five_live(client, code)
        return {"daily": daily, "five": five, "quote": quote, "float_shares": float_shares, "code": code}

    def _task_play(self, gen: int, code: str, start_time, end_time) -> dict:
        client = self._get_client()
        quote = self._safe_quote(client, code)
        float_shares = self._safe_float_shares(client, code)
        start_ts = pd.Timestamp(start_time)
        end_ts = pd.Timestamp(end_time) if end_time is not None and str(end_time).strip() != "" else None
        # 5 分钟预热：起始前 14 个自然日足够覆盖 120 根 5 分钟线（含周末）
        five_floor = start_ts - timedelta(days=14)
        daily_floor = start_ts - timedelta(days=400)
        five = self._fetch_five_paged(client, code, five_floor, end_ts)
        if self.local_store.is_persisted_code(code):
            local = self.local_store.load_range(code, five_floor, end_ts)
            five = merge_bars_df(local, five)
            if not five.empty:
                self.local_store.upsert_bars(code, five)
        if five.empty:
            raise TdxError("Play 区间没有取到 5 分钟数据")
        daily = self._fetch_daily_paged(client, code, daily_floor, end_ts)
        if daily.empty:
            daily = normalize_bars_df(None)
        return {
            "daily": daily,
            "five": five,
            "quote": quote,
            "float_shares": float_shares,
            "code": code,
            "play_start": start_ts,
            "play_end": end_ts,
        }

    def _task_history_more(self, gen: int, code: str, start_time) -> dict:
        client = self._get_client()
        start_ts = pd.Timestamp(start_time)
        floor = start_ts - timedelta(days=7)
        five = self._fetch_five_paged(client, code, floor, None)
        if self.local_store.is_persisted_code(code):
            local = self.local_store.load_range(code, floor, None)
            five = merge_bars_df(local, five)
            if not five.empty:
                self.local_store.upsert_bars(code, five)
        daily = self._fetch_daily_paged(client, code, start_ts - timedelta(days=400), None)
        return {"daily": daily, "five": five, "quote": None, "float_shares": float("nan"), "code": code}

    def _task_poll_quote(self, gen: int, code: str) -> QuoteData:
        return self._get_client().get_quote_summary(code)

    def _task_poll_five(self, gen: int, code: str) -> pd.DataFrame:
        client = self._get_client()
        bars = client.get_five_bars(code, count=min(200, config.FIVE_BUFFER), start=0)
        if self.local_store.is_persisted_code(code) and not bars.empty:
            self.local_store.upsert_bars(code, bars)
        return bars

    def _task_poll_daily(self, gen: int, code: str) -> pd.DataFrame:
        return self._get_client().get_daily_bars(code, count=min(120, config.DAILY_BUFFER), start=0)

    def _safe_quote(self, client: TdxClient, code: str) -> QuoteData | None:
        try:
            return client.get_quote_summary(code)
        except Exception:
            return None

    def _safe_float_shares(self, client: TdxClient, code: str) -> float:
        try:
            return client.get_float_shares(code)
        except Exception:
            return float("nan")

    def _fetch_five_live(self, client: TdxClient, code: str) -> pd.DataFrame:
        bars = client.get_five_bars(code, count=config.FIVE_BUFFER, start=0)
        if not bars.empty and self.local_store.is_persisted_code(code):
            self.local_store.upsert_bars(code, bars)
        local = normalize_bars_df(None)
        if self.local_store.is_persisted_code(code):
            local = self.local_store.load_range(code, limit=config.FIVE_BUFFER)
        merged = merge_bars_df(local, bars)
        if merged.empty and not local.empty:
            merged = local
        if merged.empty:
            raise TdxError("未取到 5 分钟行情数据（TDX 不可用且本地无缓存）")
        return merged.tail(config.FIVE_BUFFER)

    def _fetch_daily_live(self, client: TdxClient, code: str) -> pd.DataFrame:
        bars = client.get_daily_bars(code, count=800, start=0)
        if bars.empty:
            return normalize_bars_df(None)
        return bars.tail(max(config.DAILY_BUFFER, 400))

    def _fetch_five_paged(
        self,
        client: TdxClient,
        code: str,
        floor: pd.Timestamp,
        end_time: pd.Timestamp | None,
    ) -> pd.DataFrame:
        pages: list[pd.DataFrame] = []
        page_count = 800
        start = 0
        for _ in range(config.TDX_MAX_PAGES):
            page = client.get_five_bars(code, count=page_count, start=start)
            if page.empty:
                break
            raw_len = len(page)
            oldest_raw = page.index.min()
            page = page[page.index <= (end_time if end_time is not None else page.index.max())]
            if not page.empty:
                pages.append(page)
            if oldest_raw <= floor:
                break
            if raw_len < page_count:
                break
            start += page_count
        if not pages:
            return normalize_bars_df(None)
        merged = merge_bars_df(*pages)
        merged = merged[merged.index >= floor]
        if end_time is not None:
            merged = merged[merged.index <= end_time]
        return merged

    def _fetch_daily_paged(
        self,
        client: TdxClient,
        code: str,
        floor: pd.Timestamp,
        end_time: pd.Timestamp | None,
    ) -> pd.DataFrame:
        pages: list[pd.DataFrame] = []
        page_count = 800
        start = 0
        for _ in range(min(3, config.TDX_MAX_PAGES)):
            page = client.get_daily_bars(code, count=page_count, start=start)
            if page.empty:
                break
            raw_len = len(page)
            oldest_raw = page.index.min()
            if end_time is not None:
                page = page[page.index.normalize() <= end_time.normalize()]
            if not page.empty:
                pages.append(page)
            if oldest_raw.normalize() <= floor.normalize():
                break
            if raw_len < page_count:
                break
            start += page_count
        if not pages:
            return normalize_bars_df(None)
        merged = merge_bars_df(*pages)
        merged = merged[merged.index.normalize() >= floor.normalize()]
        if end_time is not None:
            merged = merged[merged.index.normalize() <= end_time.normalize()]
        return merged

    # ---------------- poll timers ----------------
    def _start_timers(self) -> None:
        if not self._polling_enabled or not self._code:
            return
        self._quote_timer.start()
        self._five_timer.start()
        self._daily_timer.start()

    def _poll_quote(self) -> None:
        if not self._polling_enabled or not self._code:
            return
        self._submit("poll_quote", self._generation, self._task_poll_quote, self._code)

    def _poll_five(self) -> None:
        if not self._polling_enabled or not self._code:
            return
        self._submit("poll_five", self._generation, self._task_poll_five, self._code)

    def _poll_daily(self) -> None:
        if not self._polling_enabled or not self._code:
            return
        self._submit("poll_daily", self._generation, self._task_poll_daily, self._code)

    # ---------------- main-thread results ----------------
    def _snapshot_payload(self) -> dict:
        return {
            "code": self._code or "",
            "daily": self._daily,
            "five": self._five,
            "quote": self._quote,
            "float_shares": self._float_shares,
        }

    def _emit_live_snapshot(self, gen: int, status: str = "") -> None:
        if gen != self._generation:
            return
        payload = self._snapshot_payload()
        payload["status"] = status
        self.data_updated.emit(payload, "live", gen)

    def _on_task_done(self, task: str, gen: int, result) -> None:
        self._inflight.discard((task, gen))
        if gen != self._generation:
            return
        if task == "initial":
            self._daily = result["daily"]
            self._five = result["five"]
            self._quote = result["quote"]
            self._float_shares = result["float_shares"]
            self._code = result["code"]
            self._polling_enabled = True
            self.status_changed.emit("已连接 / 实时刷新中")
            self._emit_live_snapshot(gen, "实时刷新中")
            self._start_timers()
        elif task == "play":
            self._daily = result["daily"]
            self._five = result["five"]
            self._quote = result["quote"]
            self._float_shares = result["float_shares"]
            self._code = result["code"]
            self.status_changed.emit("Play 数据已加载")
            self.data_updated.emit(result, "play_loaded", gen)
        elif task == "history_more":
            self._daily = merge_bars_df(result["daily"], self._daily)
            self._five = merge_bars_df(result["five"], self._five)
            self.status_changed.emit("历史数据已补充")
            self._emit_live_snapshot(gen)
        elif task == "poll_quote":
            if result is not None:
                self._quote = result
                self._emit_live_snapshot(gen)
        elif task == "poll_five":
            if result is not None and not result.empty:
                self._five = merge_bars_df(self._five, result).tail(max(config.FIVE_BUFFER, len(self._five)))
                self._emit_live_snapshot(gen)
        elif task == "poll_daily":
            if result is not None and not result.empty:
                merged = merge_bars_df(self._daily, result)
                self._daily = merged.tail(max(config.DAILY_BUFFER, 800))
                self._emit_live_snapshot(gen)

    def _on_task_failed(self, task: str, gen: int, msg: str) -> None:
        self._inflight.discard((task, gen))
        if gen != self._generation:
            return
        if task == "initial":
            # 初始加载允许离线回退本地白名单数据
            try:
                local_five = normalize_bars_df(None)
                local_daily = normalize_bars_df(None)
                if self._code and self.local_store.is_persisted_code(self._code):
                    local_five = self.local_store.load_range(self._code, limit=config.FIVE_BUFFER)
                if not local_five.empty:
                    self._five = local_five
                    self._daily = local_daily
                    self._float_shares = float("nan")
                    self._polling_enabled = False
                    self.status_changed.emit("TDX 不可用，使用本地 5 分钟缓存")
                    self._emit_live_snapshot(gen, "离线/本地数据")
                    return
            except Exception:
                pass
        self.error_occurred.emit(f"{task} failed: {msg}")
        self.status_changed.emit("加载失败/请检查 TDX 连接")
