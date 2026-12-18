# coding: utf-8
"""主窗口：顶栏 + 统一工具栏 + 左右双列图表 + 状态栏。"""

from __future__ import annotations

import math

import pandas as pd
from PyQt6.QtCore import Qt, pyqtSignal, QEvent
from PyQt6.QtGui import QColor, QIcon
from PyQt6.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QSplitter,
    QLineEdit,
    QStatusBar,
    QFileDialog,
    QApplication,
    QAbstractSpinBox,
    QComboBox,
    QMessageBox,
)

from .. import config
from ..core.controller import AppController
from ..core.models import DisplayState, Quote
from .kline_column import KLineColumnWidget
from .toolbar import LiveToolBar


def _fmt_num(v, digits=2, default="--") -> str:
    try:
        f = float(v)
        if math.isfinite(f):
            return f"{f:.{digits}f}"
    except Exception:
        pass
    return default


def _fmt_big(v, default="--") -> str:
    try:
        f = float(v)
        if not math.isfinite(f):
            return default
        if abs(f) >= 1e8:
            return f"{f / 1e8:.2f}亿"
        if abs(f) >= 1e4:
            return f"{f / 1e4:.2f}万"
        return f"{f:.0f}"
    except Exception:
        return default


class HeaderWidget(QWidget):
    code_submitted = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("headerWidget")
        self.setStyleSheet(
            "QWidget#headerWidget { background-color: #05080d; border-bottom: 1px solid #1b2430; }"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(10)

        self.lbl_title = QLabel("--")
        self.lbl_title.setObjectName("titleLabel")
        layout.addWidget(self.lbl_title)

        self.code_edit = QLineEdit(self)
        self.code_edit.setPlaceholderText("代码")
        self.code_edit.setFixedWidth(64)
        self.code_edit.returnPressed.connect(self._on_code_enter)
        layout.addWidget(self.code_edit)

        self.lbl_price = QLabel("--")
        self.lbl_price.setObjectName("priceLabel")
        self.lbl_price.setMinimumWidth(92)
        layout.addWidget(self.lbl_price)

        self.lbl_change = QLabel("--")
        self.lbl_change.setMinimumWidth(120)
        layout.addWidget(self.lbl_change)

        self.lbl_summary = QLabel("")
        layout.addWidget(self.lbl_summary, 1)

        self.lbl_play = QLabel("")
        self.lbl_play.setObjectName("playBadge")
        layout.addWidget(self.lbl_play)

        self.lbl_signal = QLabel("")
        self.lbl_signal.setStyleSheet(f"color: {config.COLORS.text_dim}; font-weight: bold; padding: 0 6px;")
        layout.addWidget(self.lbl_signal)

        self.lbl_status = QLabel(config.COLORS.text_dim and "加载中...")
        self.lbl_status.setStyleSheet(f"color: {config.COLORS.text_dim};")
        layout.addWidget(self.lbl_status)

    def _on_code_enter(self):
        code = self.code_edit.text().strip()
        if code:
            self.code_submitted.emit(code)

    def set_status(self, text: str) -> None:
        self.lbl_status.setText(text or "")

    def set_pattern_signal(self, sig) -> None:
        if sig is None:
            self.lbl_signal.setText("")
            return
        side_cn = "卖点" if getattr(sig, "side", "") == "sell" else "买点"
        color = config.COLORS.manual_sell if getattr(sig, "side", "") == "sell" else config.COLORS.manual_buy
        try:
            ts_text = pd.Timestamp(sig.bar_time).strftime("%m-%d %H:%M")
        except Exception:
            ts_text = str(getattr(sig, "bar_time", ""))
        conf = getattr(sig, "confidence", None)
        conf_text = f" {float(conf):.0%}" if conf is not None else ""
        self.lbl_signal.setText(f"形态信号: {side_cn} @ {ts_text}{conf_text}")
        self.lbl_signal.setStyleSheet(f"color: {color}; font-weight: bold; padding: 0 6px;")

    def update_state(self, state: DisplayState) -> None:
        is_history = bool((state.extra or {}).get("history_mode")) or state.feed_kind == "history"
        self.lbl_title.setText(f"{state.code}  5分钟" if is_history else f"{state.code}  日K / 5分钟")
        if self.code_edit.text().strip() != state.code:
            self.code_edit.setText(state.code)
        quote: Quote | None = state.quote
        if quote is not None and math.isfinite(quote.price):
            price = quote.price
            chg = quote.change
            pct = quote.change_pct
            color = config.COLORS.up if (math.isfinite(chg) and chg >= 0) else config.COLORS.down
            if not math.isfinite(chg):
                color = config.COLORS.text
            self.lbl_price.setText(f"{price:.2f}")
            self.lbl_price.setStyleSheet(f"color: {color}; font-size: 16px; font-weight: bold;")
            self.lbl_change.setText(
                f"{chg:+.2f} ({pct:+.2f}%)" if math.isfinite(chg) and math.isfinite(pct) else "--"
            )
            self.lbl_change.setStyleSheet(f"color: {color}; font-size: 14px; font-weight: bold;")
            self.lbl_summary.setText(
                f"今开 {_fmt_num(quote.open)}  最高 {_fmt_num(quote.high)}  最低 {_fmt_num(quote.low)}  "
                f"成交量 {_fmt_big(quote.volume)}  成交额 {_fmt_big(quote.amount)}  "
                f"换手 {_fmt_num(quote.turnover_rate)}%"
            )
        else:
            self.lbl_price.setText("--")
            self.lbl_price.setStyleSheet(f"color: {config.COLORS.text}; font-size: 16px; font-weight: bold;")
            self.lbl_change.setText("--")
            self.lbl_change.setStyleSheet(f"color: {config.COLORS.text_dim};")
            # Play 或无实时报价时尽量显示当前可见 K 线收盘/区间信息
            if state.feed_kind == "play" and not state.five_df.empty:
                close = float(state.five_df["close"].iloc[-1])
                self.lbl_summary.setText(f"Play 当前 K 线收盘 {close:.2f}  （不混入实时行情摘要）")
            elif not state.five_df.empty:
                close = float(state.five_df["close"].iloc[-1])
                self.lbl_summary.setText(
                    f"最新可见 5 分钟收盘 {close:.2f}  （实时摘要暂不可用 / 离线本地数据）"
                )
            else:
                self.lbl_summary.setText("行情摘要 --")
        if state.feed_kind == "play" and state.play_time is not None:
            extra = state.extra or {}
            progress = extra.get("play_progress", "")
            speed = extra.get("play_speed", config.PLAY_SPEED_DEFAULT)
            self.lbl_play.setText(
                f"Play {state.play_state} {pd.Timestamp(state.play_time):%m-%d %H:%M} "
                f"第{progress}根  {float(speed):g}x"
            )
        else:
            self.lbl_play.setText("")


class MainWindow(QMainWindow):
    def __init__(self, controller: AppController | None = None, default_code: str = config.DEFAULT_CODE):
        super().__init__()
        self.controller = controller or AppController(parent=self)
        self._default_code = default_code
        self.setWindowTitle("live_infer - 双周期行情标注与 Play")
        self.resize(1680, 960)
        if config.APP_ICON_PATH.exists():
            self.setWindowIcon(QIcon(str(config.APP_ICON_PATH)))

        central = QWidget(self)
        vbox = QVBoxLayout(central)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        self.header = HeaderWidget(self)
        self.toolbar = LiveToolBar(self)
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.left_column = KLineColumnWidget("daily", self)
        self.right_column = KLineColumnWidget("5m", self)
        self.splitter.addWidget(self.left_column)
        self.splitter.addWidget(self.right_column)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([800, 880])

        vbox.addWidget(self.header)
        vbox.addWidget(self.toolbar)
        vbox.addWidget(self.splitter, 1)
        self.setCentralWidget(central)
        self.setStatusBar(QStatusBar(self))
        self.statusBar().showMessage("初始化...")

        self._wire()
        self.toolbar.set_play_state("IDLE")
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    def eventFilter(self, obj, event):
        """通达信风格键盘操作：↑放大、↓缩小、←/→移动十字光标一根 K 线。"""
        if event.type() == QEvent.Type.KeyPress:
            fw = QApplication.focusWidget()
            if isinstance(fw, (QLineEdit, QAbstractSpinBox, QComboBox)):
                return super().eventFilter(obj, event)
            key = event.key()
            if key == Qt.Key.Key_Up:
                self._zoom_columns(0.8)
                return True
            if key == Qt.Key.Key_Down:
                self._zoom_columns(1.25)
                return True
            if key == Qt.Key.Key_Left:
                self._move_crosshair(-1)
                return True
            if key == Qt.Key.Key_Right:
                self._move_crosshair(1)
                return True
        return super().eventFilter(obj, event)

    def _zoom_columns(self, factor: float) -> None:
        self.left_column.zoom_by(factor)
        self.right_column.zoom_by(factor)

    def _move_crosshair(self, delta: int) -> None:
        # Play 暂停时：若光标/游标已在最后一根（或默认位于最后一根），再按右键
        # 相当于 next，显示下一根 K 线。
        if (
            delta > 0
            and self.controller.play_state == "PAUSED"
            and self.controller.play_engine is not None
            and not self.controller.play_engine.is_finished
        ):
            last = self.right_column._n - 1
            idx = self.right_column._hover_index
            if last >= 0 and (idx is None or idx >= last):
                self.controller.step_play()
                new_last = self.right_column._n - 1
                if new_last >= 0:
                    self.right_column.set_crosshair_index(new_last)
                return
        self.left_column.move_crosshair(delta)
        self.right_column.move_crosshair(delta)

    def _wire(self) -> None:
        self.controller.state_updated.connect(self._on_state_updated)
        self.controller.status_changed.connect(self._on_status)
        self.controller.error_occurred.connect(self._on_error)
        self.controller.play_state_changed.connect(self._on_play_state_changed)
        self.controller.label_added.connect(self._on_label_added)
        self.controller.pattern_signal.connect(self._on_pattern_signal)

        self.toolbar.play_requested.connect(self._on_play_requested)
        self.toolbar.history_toggled.connect(self._on_history_toggled)
        self.toolbar.pause_requested.connect(self.controller.pause_play)
        self.toolbar.step_requested.connect(self.controller.step_play)
        self.toolbar.reset_requested.connect(self.controller.reset_play)
        self.toolbar.stop_requested.connect(self.controller.stop_play_and_return_live)
        self.toolbar.speed_changed.connect(self._on_speed_changed)
        self.toolbar.show_flags_changed.connect(self.controller.set_show_flags)
        self.toolbar.undo_requested.connect(self.controller.undo_last)
        self.toolbar.clear_requested.connect(self._on_clear_requested)
        self.toolbar.train_requested.connect(self._on_train_requested)
        self.toolbar.next_stock_requested.connect(self._on_next_stock_requested)
        self.toolbar.latest_requested.connect(self._on_latest_requested)
        self.toolbar.export_requested.connect(self._on_export_requested)

        self.right_column.bar_clicked.connect(self.controller.add_label_from_click)
        self.right_column.delete_label_requested.connect(self.controller.delete_label)
        self.right_column.marker_hovered.connect(self._on_marker_hovered)
        self.header.code_submitted.connect(self._on_code_submitted)

    def start(self) -> None:
        # 启动后把焦点放在图表上，键盘方向键立即可用，不被代码输入框吞掉
        self.right_column.glw.setFocus()
        self.controller.start(self._default_code)
        self._update_watchlist_info()

    def _on_state_updated(self, state: DisplayState) -> None:
        is_history = bool((state.extra or {}).get("history_mode")) or state.feed_kind == "history"
        self.toolbar.set_history_mode(is_history)
        self._apply_history_layout(is_history)
        self.header.update_state(state)
        self.left_column.set_state(state)
        self.right_column.set_state(state)
        if state.feed_kind == "live" and state.five_df is not None and len(state.five_df) > 0:
            try:
                self.toolbar.set_default_start(state.five_df.index[0])
            except Exception:
                pass
        if state.status:
            self.statusBar().showMessage(
                f"{state.code} | {state.status} | 人工标注 {len((state.extra or {}).get('labels', []))} 条"
            )
        labels = list((state.extra or {}).get("labels", []))
        buy_n = sum(1 for lab in labels if getattr(lab, "code", "") == state.code and getattr(lab, "side", "") == "buy")
        sell_n = sum(1 for lab in labels if getattr(lab, "code", "") == state.code and getattr(lab, "side", "") == "sell")
        self.toolbar.set_label_stats(buy_n, sell_n)
        self._update_watchlist_info()

    def _update_watchlist_info(self) -> None:
        try:
            self.toolbar.set_watchlist_info(self.controller.watchlist_label())
        except Exception:
            self.toolbar.set_watchlist_info("")

    def _on_status(self, text: str) -> None:
        self.header.set_status(text)
        self.statusBar().showMessage(text, 5000)

    def _on_error(self, text: str) -> None:
        self.header.set_status(text)
        self.statusBar().showMessage(text, 8000)

    def _on_history_toggled(self, enabled: bool) -> None:
        self.controller.set_history_mode(bool(enabled))
        if not enabled:
            self._apply_history_layout(False)

    def _apply_history_layout(self, enabled: bool) -> None:
        """历史模式：隐藏日线列与 5 分钟右侧筹码分布视图，只保留单个 5 分钟视图。"""
        enabled = bool(enabled)
        if self.left_column.isHidden() != enabled:
            self.left_column.setVisible(not enabled)
        self.right_column.set_chip_visible(not enabled)
        if enabled:
            self.splitter.setSizes([0, max(1, self.splitter.width())])

    def _on_label_added(self, rec) -> None:
        if self.controller.history_mode:
            try:
                self.right_column.shift_right(int(config.HISTORY_AUTO_SHIFT_BARS))
            except Exception:
                pass

    def _on_play_state_changed(self, state: str, info: object) -> None:
        self.toolbar.set_play_state(state)
        if isinstance(info, dict):
            speed = info.get("speed")
            if speed:
                self.toolbar.set_speed(float(speed))
            if info.get("error"):
                self.statusBar().showMessage(f"Play 失败: {info['error']}", 8000)
        mapping = {
            "IDLE": "正常行情",
            "LOADING": "加载 Play 数据...",
            "PLAYING": "Play 播放中",
            "PAUSED": "Play 已暂停",
            "FINISHED": "Play 结束",
        }
        self.statusBar().showMessage(mapping.get(state, state), 4000)

    def _on_play_requested(self, start, end, speed: float) -> None:
        state = self.controller.play_state
        if state == "PAUSED":
            self.controller.play_clicked()  # 继续
            return
        if state == "FINISHED":
            self.controller.play_clicked()  # 重置并继续
            return
        if state in ("LOADING", "PLAYING"):
            return
        if end is not None and pd.Timestamp(end) <= pd.Timestamp(start):
            self.statusBar().showMessage("结束时间必须晚于起始时间", 5000)
            return
        if self.toolbar.btn_history.isChecked():
            self.toolbar.set_history_mode(False)
        self._apply_history_layout(False)
        self.controller.set_speed(float(speed))
        self.controller.request_play(start, end, float(speed))

    def _on_speed_changed(self, speed: float) -> None:
        if self.controller.play_state in ("PLAYING", "PAUSED", "FINISHED", "LOADING"):
            self.controller.set_speed(speed)

    def _on_latest_requested(self) -> None:
        self.left_column.go_latest()
        self.right_column.go_latest()
        if self.controller.play_state == "IDLE":
            # 回到最新区域后恢复跟随最新（标注来源判定使用 at_latest）
            self.right_column._follow_latest = True

    def _on_marker_hovered(self, info) -> None:
        if info:
            self.statusBar().showMessage(str(info), 6000)

    def _on_pattern_signal(self, sig) -> None:
        self.header.set_pattern_signal(sig)
        side_cn = "卖点" if getattr(sig, "side", "") == "sell" else "买点"
        try:
            ts_text = pd.Timestamp(sig.bar_time).strftime("%m-%d %H:%M")
        except Exception:
            ts_text = str(getattr(sig, "bar_time", ""))
        self.statusBar().showMessage(f"形态信号: {side_cn} @ {ts_text}", 10000)
        try:
            QApplication.beep()
        except Exception:
            pass

    def _on_train_requested(self) -> None:
        self.statusBar().showMessage("正在训练形态模型...", 0)
        QApplication.processEvents()
        stats = self.controller.train_pattern_model()
        if stats:
            msg = (
                f"形态模型已更新: 买模板 {stats.get('buy_labels', 0)} / "
                f"卖模板 {stats.get('sell_labels', 0)} / 负样本 {stats.get('negatives', 0)}"
            )
            self.header.set_status(msg)
            self.statusBar().showMessage(msg, 10000)

    def _on_next_stock_requested(self) -> None:
        code = self.controller.next_watchlist_code()
        if not code:
            return
        self.header.set_pattern_signal(None)
        self.toolbar.reset_default_start()
        self.controller.switch_code(code)
        self._update_watchlist_info()

    def _on_clear_requested(self) -> None:
        code = self.controller.code
        count = self.controller.label_count
        if count > 0:
            ret = QMessageBox.question(
                self,
                "清空标记",
                f"确定清空 {code} 的全部 {count} 条标记吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ret != QMessageBox.StandardButton.Yes:
                return
        self.controller.clear_labels()

    def _on_export_requested(self) -> None:
        default_name = f"live_infer_labels_{self.controller.code}.csv"
        path, selected = QFileDialog.getSaveFileName(
            self,
            "导出人工标注",
            default_name,
            "CSV (*.csv);;JSONL (*.jsonl)",
        )
        if not path:
            return
        fmt = "jsonl" if path.lower().endswith(".jsonl") or "jsonl" in selected.lower() else "csv"
        try:
            n = self.controller.export_labels(path, fmt)
            self.statusBar().showMessage(f"已导出 {n} 条标注 -> {path}", 6000)
        except Exception as exc:
            self.statusBar().showMessage(f"导出失败: {exc}", 8000)

    def _on_code_submitted(self, code: str) -> None:
        self.header.set_pattern_signal(None)
        self.toolbar.reset_default_start()
        self.controller.switch_code(code)
        self._update_watchlist_info()

    def closeEvent(self, event) -> None:
        try:
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
        except Exception:
            pass
        try:
            self.controller.shutdown()
        except Exception:
            pass
        super().closeEvent(event)
