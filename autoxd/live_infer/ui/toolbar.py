# coding: utf-8
"""统一工具栏：Play 参数/播放控制/显示开关/撤销/回到最新（无三模式切换）。"""

from __future__ import annotations

from PyQt6.QtCore import QDate, QDateTime, QTime, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QWidget,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QDateTimeEdit,
    QComboBox,
    QCheckBox,
    QSizePolicy,
)

from .. import config


class LiveToolBar(QWidget):
    play_requested = pyqtSignal(object, object, float)  # start(datetime), end(datetime|None), speed
    history_toggled = pyqtSignal(bool)
    pause_requested = pyqtSignal()
    step_requested = pyqtSignal()
    reset_requested = pyqtSignal()
    stop_requested = pyqtSignal()
    speed_changed = pyqtSignal(float)
    show_flags_changed = pyqtSignal(bool, bool)
    undo_requested = pyqtSignal()
    clear_requested = pyqtSignal()
    train_requested = pyqtSignal()
    next_stock_requested = pyqtSignal()
    latest_requested = pyqtSignal()
    export_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("liveToolBar")
        self.setStyleSheet(
            "QWidget#liveToolBar { background-color: %s; border-bottom: 1px solid #1b2430; }"
            % config.COLORS.toolbar_bg
        )
        self._play_state = "IDLE"
        self._start_user_modified = False
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(6)

        layout.addWidget(QLabel("起始"))
        self.start_edit = QDateTimeEdit(self)
        self.start_edit.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.start_edit.setCalendarPopup(True)
        self.start_edit.setFixedWidth(144)
        default_dt = QDateTime(QDate.currentDate().addDays(-7), QTime(9, 35))
        self.start_edit.setDateTime(default_dt)
        self.start_edit.dateTimeChanged.connect(self._on_start_changed)
        layout.addWidget(self.start_edit)

        layout.addWidget(QLabel("结束"))
        self.end_edit = QDateTimeEdit(self)
        self.end_edit.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.end_edit.setCalendarPopup(True)
        self.end_edit.setFixedWidth(144)
        self.end_edit.setDateTime(QDateTime(QDate.currentDate(), QTime(15, 0)))
        self.end_edit.setEnabled(False)
        layout.addWidget(self.end_edit)

        self.end_latest_check = QCheckBox("到最新")
        self.end_latest_check.setChecked(True)
        self.end_latest_check.toggled.connect(lambda checked: self.end_edit.setEnabled(not checked))
        layout.addWidget(self.end_latest_check)

        layout.addWidget(QLabel("倍速"))
        self.speed_combo = QComboBox(self)
        self.speed_combo.setEditable(False)
        self.speed_combo.setFixedWidth(86)
        for s in config.PLAY_SPEEDS:
            self.speed_combo.addItem(f"{s}x", float(s))
        idx = self.speed_combo.findData(float(config.PLAY_SPEED_DEFAULT))
        if idx >= 0:
            self.speed_combo.setCurrentIndex(idx)
        else:
            self.speed_combo.setEditText(f"{config.PLAY_SPEED_DEFAULT:g}x")
        self.speed_combo.currentTextChanged.connect(self._on_speed_text_changed)
        layout.addWidget(self.speed_combo)

        self.btn_play = QPushButton("▶ 播放", self)
        self.btn_history = QPushButton("历史", self)
        self.btn_history.setCheckable(True)
        self.btn_pause = QPushButton("⏸ 暂停", self)
        self.btn_step = QPushButton("⏭ 单步", self)
        self.btn_reset = QPushButton("⟲ 重置", self)
        self.btn_stop = QPushButton("⏹ 停止/返回", self)
        self.btn_play.clicked.connect(self._on_play_clicked)
        self.btn_history.toggled.connect(self.history_toggled.emit)
        self.btn_pause.clicked.connect(self.pause_requested.emit)
        self.btn_step.clicked.connect(self.step_requested.emit)
        self.btn_reset.clicked.connect(self.reset_requested.emit)
        self.btn_stop.clicked.connect(self.stop_requested.emit)
        for b in (self.btn_play, self.btn_history, self.btn_pause, self.btn_step, self.btn_reset, self.btn_stop):
            layout.addWidget(b)

        layout.addSpacing(8)
        self.chk_manual = QCheckBox("显示人工点", self)
        self.chk_manual.setChecked(True)
        self.chk_manual.toggled.connect(self._emit_show_flags)
        layout.addWidget(self.chk_manual)

        self.btn_undo = QPushButton("撤销", self)
        self.btn_clear = QPushButton("清空标记", self)
        self.btn_latest = QPushButton("回到最新", self)
        self.btn_export = QPushButton("导出", self)
        self.btn_train = QPushButton("训练形态", self)
        self.btn_next_stock = QPushButton("下一只", self)
        self.btn_undo.clicked.connect(self.undo_requested.emit)
        self.btn_clear.clicked.connect(self.clear_requested.emit)
        self.btn_latest.clicked.connect(self.latest_requested.emit)
        self.btn_export.clicked.connect(self.export_requested.emit)
        self.btn_train.clicked.connect(self.train_requested.emit)
        self.btn_next_stock.clicked.connect(self.next_stock_requested.emit)
        layout.addWidget(self.btn_undo)
        layout.addWidget(self.btn_clear)
        layout.addWidget(self.btn_latest)
        layout.addWidget(self.btn_export)
        layout.addWidget(self.btn_train)
        layout.addWidget(self.btn_next_stock)

        self.lbl_watchlist = QLabel("", self)
        self.lbl_watchlist.setStyleSheet(f"color: {config.COLORS.text_dim}; padding: 0 4px;")
        layout.addWidget(self.lbl_watchlist)

        spacer = QWidget(self)
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        spacer.setStyleSheet("background: transparent;")
        layout.addWidget(spacer)

        self.lbl_label_stats = QLabel("买点 0 | 卖点 0 | 总数 0", self)
        self.lbl_label_stats.setStyleSheet(f"color: {config.COLORS.text}; padding: 0 6px;")
        layout.addWidget(self.lbl_label_stats)

        self.set_play_state("IDLE")

    def _on_speed_text_changed(self, text: str) -> None:
        text = text.strip().lower().replace("x", "").strip()
        try:
            val = float(text)
            if val > 0:
                self.speed_changed.emit(val)
        except Exception:
            pass

    def _on_start_changed(self, *args) -> None:
        self._start_user_modified = True

    def _emit_show_flags(self, *args) -> None:
        self.show_flags_changed.emit(self.chk_manual.isChecked(), False)

    def _on_play_clicked(self) -> None:
        speed = self.current_speed()
        start = self.start_edit.dateTime().toPyDateTime()
        end = None if self.end_latest_check.isChecked() else self.end_edit.dateTime().toPyDateTime()
        if end is not None and end <= start:
            return
        self.play_requested.emit(start, end, speed)

    def current_speed(self) -> float:
        data = self.speed_combo.currentData()
        try:
            if data is not None and float(data) > 0:
                return float(data)
        except Exception:
            pass
        text = self.speed_combo.currentText().strip().lower().replace("x", "").strip()
        try:
            val = float(text)
            if val > 0:
                return val
        except Exception:
            pass
        return float(config.PLAY_SPEED_DEFAULT)

    def set_speed(self, speed: float) -> None:
        try:
            target = float(speed)
        except Exception:
            return
        for i in range(self.speed_combo.count()):
            try:
                if abs(float(self.speed_combo.itemData(i)) - target) < 1e-6:
                    if self.speed_combo.currentIndex() != i:
                        self.speed_combo.blockSignals(True)
                        self.speed_combo.setCurrentIndex(i)
                        self.speed_combo.blockSignals(False)
                    return
            except Exception:
                continue

    def set_play_state(self, state: str) -> None:
        self._play_state = state
        idle = state == "IDLE"
        loading = state == "LOADING"
        playing = state == "PLAYING"
        paused = state == "PAUSED"
        finished = state == "FINISHED"
        self.btn_play.setEnabled((idle or paused or finished) and not loading)
        self.btn_history.setEnabled(not loading)
        self.btn_pause.setEnabled(playing)
        self.btn_step.setEnabled(paused or finished)
        self.btn_reset.setEnabled(not idle and not loading)
        self.btn_stop.setEnabled(not idle and not loading)
        self.start_edit.setEnabled(idle)
        self.end_edit.setEnabled(idle and not self.end_latest_check.isChecked())
        self.end_latest_check.setEnabled(idle)
        self.speed_combo.setEnabled(not loading)

    def set_label_stats(self, buy_count: int, sell_count: int) -> None:
        buy = max(0, int(buy_count))
        sell = max(0, int(sell_count))
        self.lbl_label_stats.setText(f"买点 {buy} | 卖点 {sell} | 总数 {buy + sell}")

    def set_watchlist_info(self, text: str) -> None:
        self.lbl_watchlist.setText(text or "")

    def set_default_start(self, ts) -> None:
        """数据加载后默认将 Play 起始时间设为数据源最早一根 K 线。"""
        if self._start_user_modified or ts is None:
            return
        try:
            import pandas as pd
            dt = pd.Timestamp(ts).to_pydatetime()
        except Exception:
            return
        self.start_edit.blockSignals(True)
        try:
            self.start_edit.setDateTime(QDateTime(QDate(dt.year, dt.month, dt.day),
                                                   QTime(dt.hour, dt.minute)))
        finally:
            self.start_edit.blockSignals(False)

    def reset_default_start(self) -> None:
        self._start_user_modified = False

    def set_history_mode(self, enabled: bool) -> None:
        self.btn_history.blockSignals(True)
        try:
            self.btn_history.setChecked(bool(enabled))
        finally:
            self.btn_history.blockSignals(False)
