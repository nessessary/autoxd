# coding: utf-8
"""统一界面控制器：数据状态、标注来源判定、Play 调度与标签管理。"""

from __future__ import annotations

import math
import time
from dataclasses import replace

import numpy as np
import pandas as pd
from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from .. import config
from . import data_service as data_service_mod
from . import indicators, reference_levels, signals as signals_mod
from .data_service import DataService
from .labels import LabelRecord, LabelStore
from .models import DisplayState, Quote
from .play_engine import PlayEngine
from .tdx_client import QuoteData, market_of_code, normalize_code


class AppController(QObject):
    state_updated = pyqtSignal(object)
    status_changed = pyqtSignal(str)
    error_occurred = pyqtSignal(str)
    play_state_changed = pyqtSignal(str, object)

    def __init__(
        self,
        data_service: DataService | None = None,
        label_store: LabelStore | None = None,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.data_service = data_service or DataService(parent=self)
        self.label_store = label_store or LabelStore()
        self._connect_signals()

        self._code: str = config.DEFAULT_CODE
        self._daily_df = pd.DataFrame()
        self._five_df = pd.DataFrame()
        self._quote: Quote | None = None
        self._float_shares: float = float("nan")
        self._daily_ind: dict[str, np.ndarray] = {}
        self._five_ind: dict[str, np.ndarray] = {}
        self._daily_ref = reference_levels.compute_daily_reference(self._daily_df)
        self._signals: list = []
        self._labels: list[LabelRecord] = []
        self._undo_stack: list[LabelRecord] = []
        self._show_manual = True
        self._show_predicted = True

        self._play_engine: PlayEngine | None = None
        self._play_state = "IDLE"
        self._play_speed = float(config.PLAY_SPEED_DEFAULT)
        self._pending_play: dict | None = None
        self._play_origin_cursor = 0
        self._play_run_started = 0.0
        self._play_timer = QTimer(self)
        self._play_timer.setInterval(50)
        self._play_timer.timeout.connect(self._on_play_tick)
        self._live_status = ""

    def _connect_signals(self) -> None:
        self.data_service.data_updated.connect(self._on_data_updated)
        self.data_service.status_changed.connect(self._on_status_changed)
        self.data_service.error_occurred.connect(self._on_error)

    # ---------------- public API ----------------
    def start(self, code: str | None = None) -> None:
        self._code = normalize_code(code or self._code or config.DEFAULT_CODE)
        self._reload_labels()
        self.data_service.start_live(self._code)

    def switch_code(self, code: str) -> None:
        code_n = normalize_code(code)
        if not code_n:
            return
        # 切换股票先结束 Play / 停止旧任务
        self._stop_play_internal(resume_live=False)
        self._code = code_n
        self._daily_df = pd.DataFrame()
        self._five_df = pd.DataFrame()
        self._quote = None
        self._float_shares = float("nan")
        self._reload_labels()
        self.data_service.start_live(code_n)

    @property
    def code(self) -> str:
        return self._code

    @property
    def play_state(self) -> str:
        return self._play_state

    @property
    def play_engine(self) -> PlayEngine | None:
        return self._play_engine

    # ---------------- data callbacks ----------------
    def _on_status_changed(self, text: str) -> None:
        self._live_status = text
        self.status_changed.emit(text)

    def _on_error(self, msg: str) -> None:
        self.error_occurred.emit(msg)
        self.status_changed.emit(msg)
        if self._play_state == "LOADING" and self._play_engine is None:
            self._pending_play = None
            self._play_state = "IDLE"
            self.play_state_changed.emit("IDLE", {"error": msg})
            self.data_service.start_live(self._code)

    def _on_data_updated(self, payload: dict, feed_kind: str, gen: int) -> None:
        code = normalize_code(payload.get("code") or self._code)
        if code != self._code:
            return
        if feed_kind == "live":
            self._daily_df = payload.get("daily", pd.DataFrame())
            self._five_df = payload.get("five", pd.DataFrame())
            q = payload.get("quote")
            self._float_shares = float(payload.get("float_shares", float("nan")))
            self._quote = self._quote_from_data(q, code, self._float_shares) if q is not None else None
            self._live_status = payload.get("status", self._live_status)
            self._rebuild_daily_five_indicators()
            self._emit_live_state()
        elif feed_kind == "play_loaded":
            if self._pending_play is None:
                return
            req = self._pending_play
            self._pending_play = None
            try:
                engine = PlayEngine(
                    code=code,
                    daily_df=payload.get("daily", pd.DataFrame()),
                    five_df=payload.get("five", pd.DataFrame()),
                    start_time=req["start_time"],
                    end_time=req.get("end_time"),
                    float_shares=float(payload.get("float_shares", float("nan"))),
                )
            except Exception as exc:
                self._play_state = "IDLE"
                self._play_engine = None
                self._play_timer.stop()
                self.play_state_changed.emit("IDLE", {"error": str(exc)})
                self.error_occurred.emit(f"Play 启动失败: {exc}")
                self.data_service.start_live(self._code)
                return
            self._play_engine = engine
            self._play_speed = float(req.get("speed") or config.PLAY_SPEED_DEFAULT)
            self._play_state = "PLAYING"
            self._play_origin_cursor = engine.cursor
            self._play_run_started = time.monotonic()
            self._play_timer.start()
            self.play_state_changed.emit(
                "PLAYING",
                {
                    "speed": self._play_speed,
                    "start_time": engine.actual_start_time,
                    "total_steps": engine.total_steps,
                },
            )
            self._emit_play_state()
        elif feed_kind == "history_more":
            # 正常情况下用于向前加载更早历史，由 controller 主动调用后合并
            self._daily_df = self._merge_daily(self._daily_df, payload.get("daily"))
            self._five_df = self._merge_five(self._five_df, payload.get("five"))
            self._rebuild_daily_five_indicators()
            self._emit_live_state()

    @staticmethod
    def _merge_daily(old: pd.DataFrame, new: pd.DataFrame | None) -> pd.DataFrame:
        from .tdx_client import merge_bars_df

        return merge_bars_df(new, old)

    @staticmethod
    def _merge_five(old: pd.DataFrame, new: pd.DataFrame | None) -> pd.DataFrame:
        from .tdx_client import merge_bars_df

        return merge_bars_df(new, old)

    @staticmethod
    def _quote_from_data(q: QuoteData, code: str, float_shares: float = float("nan")) -> Quote:
        tr = q.turnover_rate
        if (not np.isfinite(tr)) and np.isfinite(q.volume) and np.isfinite(float_shares) and float_shares > 0:
            # quote.volume 为手，先换成股再计算换手率
            tr = q.volume * 100.0 / float_shares * 100.0
        return Quote(
            code=code,
            name="",
            price=q.price,
            prev_close=q.prev_close,
            open=q.open,
            high=q.high,
            low=q.low,
            volume=q.volume,
            amount=q.amount,
            turnover_rate=tr,
        )

    def _rebuild_daily_five_indicators(self) -> None:
        self._daily_ind = indicators.compute_daily_indicators(self._daily_df, self._float_shares)
        self._five_ind = indicators.compute_five_indicators(self._five_df, self._float_shares)
        self._daily_ref = reference_levels.compute_daily_reference(self._daily_df)
        self._signals = signals_mod.predict_boll_signals(self._code, self._five_df, self._five_ind)

    def _reload_labels(self) -> None:
        try:
            self._labels = self.label_store.get_labels(code=self._code)
        except Exception:
            self._labels = []

    def _labels_payload(self) -> dict:
        return {
            "labels": list(self._labels),
            "show_manual": self._show_manual,
            "show_predicted": self._show_predicted,
            "label_count": len(self._labels),
        }

    def _emit_live_state(self) -> None:
        state = DisplayState(
            code=self._code,
            feed_kind="live",
            daily_df=self._daily_df,
            five_df=self._five_df,
            daily_ind=self._daily_ind,
            five_ind=self._five_ind,
            daily_ref=self._daily_ref,
            signals=list(self._signals),
            quote=self._quote,
            daily_visible_count=None,
            five_visible_count=None,
            play_time=None,
            play_state="IDLE",
            status=self._live_status,
            extra=self._labels_payload(),
        )
        self.state_updated.emit(state)

    def _emit_play_state(self) -> None:
        engine = self._play_engine
        if engine is None:
            return
        vis = engine.visible_data()
        extra = self._labels_payload()
        extra.update(
            {
                "play_speed": self._play_speed,
                "play_cursor": vis.cursor,
                "play_start_idx": vis.start_idx,
                "play_end_idx": vis.end_idx,
                "play_session_id": engine.play_session_id,
                "play_progress": f"{(vis.cursor - vis.start_idx + 1)}/{vis.end_idx - vis.start_idx + 1}",
            }
        )
        state = DisplayState(
            code=self._code,
            feed_kind="play",
            daily_df=vis.daily_df,
            five_df=vis.five_df,
            daily_ind=vis.daily_ind,
            five_ind=vis.five_ind,
            daily_ref=vis.daily_ref,
            signals=vis.signals,
            quote=None,
            daily_visible_count=None,
            five_visible_count=None,
            play_time=vis.current_time,
            play_state=self._play_state,
            status="Play 进行中",
            extra=extra,
        )
        self.state_updated.emit(state)

    # ---------------- Play control ----------------
    def request_play(self, start_time, end_time=None, speed: float | None = None) -> None:
        # 如果当前有 Play 会话先清理但不恢复 live（因为马上重新加载）
        self._stop_play_internal(resume_live=False)
        self._play_speed = float(speed or self._play_speed or config.PLAY_SPEED_DEFAULT)
        self._pending_play = {
            "start_time": pd.Timestamp(start_time),
            "end_time": pd.Timestamp(end_time) if end_time is not None and str(end_time).strip() != "" else None,
            "speed": self._play_speed,
        }
        self._play_state = "LOADING"
        self.play_state_changed.emit("LOADING", {"speed": self._play_speed})
        self.status_changed.emit("加载 Play 历史数据...")
        self.data_service.load_play_data(self._code, self._pending_play["start_time"], self._pending_play["end_time"])

    def play_clicked(self) -> None:
        if self._play_state in ("LOADING",):
            return
        if self._play_state == "PLAYING":
            return
        if self._play_state == "PAUSED" and self._play_engine is not None:
            self.resume_play()
        elif self._play_state == "FINISHED" and self._play_engine is not None:
            self.reset_play()
            self.resume_play()
        # IDLE 下由 MainWindow 读取工具栏参数后调用 request_play（见 MainWindow）

    def pause_play(self) -> None:
        if self._play_state == "PLAYING" and self._play_engine is not None:
            self._play_timer.stop()
            self._play_state = "PAUSED"
            self.play_state_changed.emit("PAUSED", {"speed": self._play_speed})
            self._emit_play_state()

    def resume_play(self) -> None:
        if self._play_state == "PAUSED" and self._play_engine is not None:
            if self._play_engine.is_finished:
                self._play_state = "FINISHED"
                self.play_state_changed.emit("FINISHED", {"speed": self._play_speed})
                self._emit_play_state()
                return
            self._play_origin_cursor = self._play_engine.cursor
            self._play_run_started = time.monotonic()
            self._play_state = "PLAYING"
            self._play_timer.start()
            self.play_state_changed.emit("PLAYING", {"speed": self._play_speed})
            self._emit_play_state()

    def step_play(self) -> None:
        if self._play_engine is None:
            return
        if self._play_state not in ("PAUSED", "FINISHED"):
            return
        self._play_engine.step_forward()
        if self._play_engine.is_finished:
            self._play_state = "FINISHED"
        else:
            self._play_state = "PAUSED"
        self.play_state_changed.emit(self._play_state, {"speed": self._play_speed})
        self._emit_play_state()

    def reset_play(self) -> None:
        if self._play_engine is None:
            return
        self._play_timer.stop()
        self._play_engine.reset()
        self._play_state = "PAUSED"
        self._play_origin_cursor = self._play_engine.cursor
        self.play_state_changed.emit("PAUSED", {"speed": self._play_speed})
        self._emit_play_state()

    def set_speed(self, speed: float) -> None:
        try:
            s = float(speed)
        except (TypeError, ValueError):
            return
        if not math.isfinite(s) or s <= 0:
            return
        self._play_speed = s
        if self._play_state == "PLAYING" and self._play_engine is not None:
            self._play_origin_cursor = self._play_engine.cursor
            self._play_run_started = time.monotonic()
        self.play_state_changed.emit(self._play_state, {"speed": self._play_speed})

    def stop_play_and_return_live(self) -> None:
        self._stop_play_internal(resume_live=True)

    def _stop_play_internal(self, resume_live: bool) -> None:
        self._play_timer.stop()
        had_play = self._play_engine is not None or self._play_state != "IDLE"
        self._play_engine = None
        self._pending_play = None
        self._play_state = "IDLE"
        if had_play:
            self.play_state_changed.emit("IDLE", {})
        if resume_live:
            self.status_changed.emit("返回实时行情...")
            self.data_service.start_live(self._code)

    def _on_play_tick(self) -> None:
        if self._play_state != "PLAYING" or self._play_engine is None:
            return
        engine = self._play_engine
        interval = 300.0 / max(self._play_speed, 1e-9)
        elapsed = max(0.0, time.monotonic() - self._play_run_started)
        steps = int(elapsed // interval)
        target = self._play_origin_cursor + steps
        changed = engine.advance_to(target)
        if engine.is_finished:
            changed = True
        if changed:
            self._emit_play_state()
        if engine.is_finished:
            self._play_timer.stop()
            self._play_state = "FINISHED"
            self.play_state_changed.emit("FINISHED", {"speed": self._play_speed})
            self._emit_play_state()

    # ---------------- labels ----------------
    def label_source_for_click(self, at_latest: bool) -> tuple[str, str | None]:
        if self._play_engine is not None and self._play_state in ("LOADING", "PLAYING", "PAUSED", "FINISHED"):
            return config.LABEL_MODE_PLAY, self._play_engine.play_session_id
        if self._feed_is_live() and at_latest:
            return config.LABEL_MODE_LIVE, None
        return config.LABEL_MODE_HISTORY, None

    def _feed_is_live(self) -> bool:
        return self._play_engine is None

    def add_label_from_click(self, bar_index: int, click_price: float, at_latest: bool) -> LabelRecord | None:
        # 当前可见 5 分钟数据：Play 时来自 engine.visible_data
        if self._play_engine is not None:
            vis = self._play_engine.visible_data()
            five_df = vis.five_df
            five_ind = vis.five_ind
        else:
            five_df = self._five_df
            five_ind = self._five_ind
        if five_df is None or five_df.empty:
            self.error_occurred.emit("没有可标注的 5 分钟数据")
            return None
        idx = int(bar_index)
        if idx < 0 or idx >= len(five_df):
            return None
        mid_arr = np.asarray(five_ind.get("boll_mid", []), dtype=float)
        if idx >= len(mid_arr) or not np.isfinite(mid_arr[idx]):
            self.error_occurred.emit("该 K 线 BOLL 中轨尚未计算，无法判定标注方向")
            return None
        mid = float(mid_arr[idx])
        tol = max(config.LABEL_MIN_PRICE_TOLERANCE, abs(mid) * config.LABEL_MID_TOLERANCE_RATIO)
        if not math.isfinite(click_price) or abs(click_price - mid) <= tol:
            self.error_occurred.emit("点击位置过于接近 BOLL 中线，无法判定买/卖")
            return None
        side = "sell" if click_price > mid else "buy"
        ts = pd.Timestamp(five_df.index[idx])
        row = five_df.iloc[idx]

        def col(name: str) -> float:
            val = five_ind.get(name)
            if val is None or idx >= len(val) or not np.isfinite(val[idx]):
                return float("nan")
            return float(val[idx])

        session_mode, play_session_id = self.label_source_for_click(at_latest)
        rec = LabelRecord(
            code=self._code,
            market=market_of_code(self._code),
            period="5m",
            bar_time=ts.strftime("%Y-%m-%d %H:%M:%S"),
            side=side,
            click_price=float(click_price),
            bar_open=float(row.get("open", float("nan"))),
            bar_high=float(row.get("high", float("nan"))),
            bar_low=float(row.get("low", float("nan"))),
            bar_close=float(row.get("close", float("nan"))),
            volume=float(row.get("volume", float("nan"))),
            turnover_rate=col("turnover_rate"),
            boll_up=col("boll_upper"),
            boll_mid=mid,
            boll_low=col("boll_lower"),
            pdi=col("pdi"),
            mdi=col("mdi"),
            adx=col("adx"),
            adxr=col("adxr"),
            source="manual",
            session_mode=session_mode,
            play_session_id=play_session_id,
        )
        try:
            saved = self.label_store.add_label(rec)
        except Exception as exc:
            self.error_occurred.emit(f"保存标注失败: {exc}")
            return None
        self._reload_labels()
        self.status_changed.emit(
            f"已添加{config.LABEL_MODE_LABELS.get(session_mode, session_mode)} "
            f"{'卖点' if side == 'sell' else '买点'} @ {ts:%m-%d %H:%M}"
        )
        self._emit_current_state()
        return saved

    def delete_label(self, label_id: int) -> bool:
        try:
            rec = self.label_store.delete_label(label_id)
        except Exception as exc:
            self.error_occurred.emit(f"删除标注失败: {exc}")
            return False
        if rec is None:
            return False
        self._undo_stack.append(rec)
        self._reload_labels()
        self.status_changed.emit("已删除标注（Ctrl+Z 可撤销）")
        self._emit_current_state()
        return True

    def undo_last(self) -> bool:
        while self._undo_stack:
            rec = self._undo_stack.pop()
            try:
                seen = self.label_store.get_labels(code=rec.code)
                exists = any(
                    x.bar_time == rec.bar_time and x.side == rec.side for x in seen
                )
                if not exists:
                    rec.id = None
                    self.label_store.add_label(rec)
                self._reload_labels()
                self.status_changed.emit("已撤销删除/恢复标注")
                self._emit_current_state()
                return True
            except Exception as exc:
                self.error_occurred.emit(f"撤销失败: {exc}")
                return False
        return False

    def set_show_flags(self, show_manual: bool, show_predicted: bool) -> None:
        self._show_manual = bool(show_manual)
        self._show_predicted = bool(show_predicted)
        self._emit_current_state()

    def _emit_current_state(self) -> None:
        if self._play_engine is not None:
            self._emit_play_state()
        else:
            self._emit_live_state()

    def export_labels(self, path: str, fmt: str = "csv") -> int:
        if fmt.lower() == "jsonl":
            return self.label_store.export_jsonl(path, code=self._code)
        return self.label_store.export_csv(path, code=self._code)

    def shutdown(self) -> None:
        self._play_timer.stop()
        try:
            self.data_service.shutdown()
        finally:
            try:
                self.label_store.close()
            except Exception:
                pass
