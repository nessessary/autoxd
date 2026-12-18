# coding: utf-8
"""单列三图行情组件：主图 + 换手率 + DMI（左列日线 / 右列 5 分钟）。"""

from __future__ import annotations

import math
from typing import Iterable

import numpy as np
import pandas as pd
import pyqtgraph as pg
from PyQt6 import QtCore, QtGui
from PyQt6.QtCore import Qt, pyqtSignal, QRect
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QLabel, QToolTip, QSizePolicy

from .. import config
from ..core.chips import ChipProfile, compute_chip_distribution
from ..core.labels import LabelRecord
from ..core.models import DisplayState, Signal
from .chart_items import (
    AcuteTriangleMarkerItem,
    CandlestickItem,
    ClickableViewBox,
    KlineThumbnailItem,
    SlidingWindowBoxItem,
    TimeAxisItem,
    WindowRangeViewBox,
)
from .chip_view import ChipProfileItem, ChipStatsWidget


def _finite(v) -> bool:
    try:
        return v is not None and math.isfinite(float(v))
    except Exception:
        return False


class KLineColumnWidget(QWidget):
    bar_clicked = pyqtSignal(int, float, bool)  # index in visible 5m df, price, at_latest
    delete_label_requested = pyqtSignal(int)
    marker_hovered = pyqtSignal(object)

    def __init__(self, timeframe: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.timeframe = timeframe
        self._state: DisplayState | None = None
        self._n = 0
        self._follow_latest = True
        self._programmatic_range = False
        self._hover_index: int | None = None
        self._zoom_span: float | None = None
        self._manual_points: list[tuple[int, float, float, LabelRecord]] = []
        self._pred_points: list[tuple[float, float, str]] = []
        self._main_low = np.array([], dtype=float)
        self._main_high = np.array([], dtype=float)
        self._main_close = np.array([], dtype=float)
        self._main_overlays: list[np.ndarray] = []
        self._turn_values = np.array([], dtype=float)
        self._dmi_arrays: list[np.ndarray] = []
        self._ref_levels: list[float] = []
        self._marker_ys: list[tuple[float, float]] = []
        self._chip_profile: ChipProfile | None = None
        self._chip_visible = True
        self._window_visible = False
        self._tag_idx: int | None = None
        self._tag_price: float | None = None

        self._build_ui()

    # ---------------- layout ----------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.glw = pg.GraphicsLayoutWidget()
        self.glw.setBackground(config.COLORS.background)
        self.glw.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        layout.addWidget(self.glw)

        self.main_vb = ClickableViewBox() if self.timeframe == "5m" else pg.ViewBox()
        self.plot_main = pg.PlotItem(viewBox=self.main_vb)
        self.glw.addItem(self.plot_main, row=0, col=0)
        if self.timeframe == "5m":
            self.window_vb = WindowRangeViewBox()
            self.window_vb.sigWindowDragged.connect(self._on_window_dragged)
            self.window_vb.sigWindowClicked.connect(self._on_window_clicked)
            self.plot_window = pg.PlotItem(viewBox=self.window_vb)
            self.glw.addItem(self.plot_window, row=1, col=0, colspan=2)
            self.thumbnail_item = KlineThumbnailItem()
            self.plot_window.addItem(self.thumbnail_item)
            self.window_box_item = SlidingWindowBoxItem()
            self.window_box_item.setZValue(10)
            self.plot_window.addItem(self.window_box_item)
            self.plot_window.setVisible(False)
            self.plot_window.hideButtons()
            self.plot_window.setMenuEnabled(False)
            for axis_name in ("left", "right", "top", "bottom"):
                self.plot_window.hideAxis(axis_name)
            try:
                self.window_vb.disableAutoRange()
                self.window_vb.setPen(pg.mkPen((38, 12, 12), width=0.8))
            except Exception:
                pass
            self._window_row = 1
            self._turn_row = 2
            self._dmi_row = 3
        else:
            self._window_row = None
            self._turn_row = 1
            self._dmi_row = 2
        self.plot_turn = pg.PlotItem()
        self.time_axis = TimeAxisItem(orientation="bottom", fmt="%Y-%m-%d" if self.timeframe == "daily" else "%m-%d %H:%M")
        self.plot_dmi = pg.PlotItem(axisItems={"bottom": self.time_axis})
        self.glw.addItem(self.plot_turn, row=self._turn_row, col=0)
        self.glw.addItem(self.plot_dmi, row=self._dmi_row, col=0)
        if self.timeframe == "5m":
            self.plot_chips = pg.PlotItem()
            self.glw.addItem(self.plot_chips, row=0, col=1)
            self.chip_item = ChipProfileItem()
            self.plot_chips.addItem(self.chip_item)
            self.plot_chips.hideButtons()
            self.plot_chips.setMenuEnabled(False)
            for axis_name in ("left", "right", "top", "bottom"):
                self.plot_chips.hideAxis(axis_name)
            self.plot_chips.setYLink(self.plot_main)
            try:
                self.plot_chips.getViewBox().disableAutoRange()
                self.plot_chips.getViewBox().setPen(pg.mkPen((38, 12, 12), width=0.8))
            except Exception:
                pass
            try:
                self.glw.ci.layout.setColumnFixedWidth(1, config.CHIP_PANEL_WIDTH)
                self.glw.ci.layout.setColumnStretchFactor(0, 1)
            except Exception:
                pass
        try:
            self.glw.ci.layout.setRowStretchFactor(0, 18)
            self.glw.ci.layout.setRowStretchFactor(self._turn_row, 5)
            self.glw.ci.layout.setRowStretchFactor(self._dmi_row, 7)
            if self._window_row is not None:
                self.glw.ci.layout.setRowStretchFactor(
                    self._window_row, 2 if self._window_visible else 0
                )
        except Exception:
            pass
        self.glw.ci.layout.setContentsMargins(0, 0, 0, 0)
        self.glw.ci.layout.setSpacing(0)

        self.plot_turn.setXLink(self.plot_main)
        self.plot_dmi.setXLink(self.plot_main)

        for plot in (self.plot_main, self.plot_turn, self.plot_dmi):
            plot.hideButtons()
            plot.setMenuEnabled(False)
            plot.hideAxis("left")
            plot.showAxis("right")
            raxis = plot.getAxis("right")
            raxis.setWidth(52)
            raxis.setPen(pg.mkPen((0, 0, 0, 0)))
            raxis.setTextPen(pg.mkPen("#b8b8b8"))
            # 通达信风格暗红虚点网格
            grid = pg.GridItem(pen=pg.mkPen((105, 26, 26), width=0.8, style=Qt.PenStyle.DotLine), textPen=None)
            plot.addItem(grid, ignoreBounds=True)
            try:
                plot.getViewBox().setPen(pg.mkPen((38, 12, 12), width=0.8))
            except Exception:
                pass
        self.plot_main.hideAxis("bottom")
        self.plot_turn.hideAxis("bottom")
        self.time_axis.setPen(pg.mkPen((0, 0, 0, 0)))
        self.time_axis.setTextPen(pg.mkPen("#b8b8b8"))
        self.time_axis.setHeight(20)

        for vb in (self.main_vb, self.plot_turn.getViewBox(), self.plot_dmi.getViewBox()):
            try:
                vb.disableAutoRange()
            except Exception:
                pass
        self.main_vb.sigXRangeChanged.connect(self._on_xrange_changed)
        if self.timeframe == "5m":
            self.main_vb.sigChartClicked.connect(self._on_main_left_clicked)
            self.main_vb.sigChartRightClicked.connect(self._on_main_right_clicked)

        self.glw.viewport().setMouseTracking(True)
        self.glw.viewport().installEventFilter(self)

        self._build_main_items()
        self._build_turnover_items()
        self._build_dmi_items()
        self._build_crosshair()

        if self.timeframe == "5m":
            self.chip_stats = ChipStatsWidget(self)
            self.chip_stats.set_profile(None)
            self.chip_stats.raise_()

        self.info_label = QLabel(self)
        self.info_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.info_label.setStyleSheet(
            "QLabel { background: transparent; color: %s; padding: 0px 2px; "
            "border: none; font-size: 10px; }" % config.COLORS.text
        )
        self.info_label.setText("")
        self.info_label.raise_()

        self.price_tag = QLabel(self)
        self.price_tag.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.price_tag.setStyleSheet(
            "QLabel { background-color: #262626; color: #ffffff; "
            "border: 1px solid #c8c8c8; font-size: 10px; padding: 0px 2px; }"
        )
        self.price_tag.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.price_tag.hide()

        self.date_tag = QLabel(self)
        self.date_tag.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.date_tag.setStyleSheet(
            "QLabel { background-color: #1a1a1a; color: #ffe000; "
            "border: 1px solid #c8c8c8; font-size: 10px; padding: 0px 3px; }"
        )
        self.date_tag.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.date_tag.hide()

    def _mk_line(self, color: str, width: float = 0.9, style=Qt.PenStyle.SolidLine):
        pen = pg.mkPen(color=color, width=width, style=style)
        item = pg.PlotDataItem(pen=pen)
        self.plot_main.addItem(item)
        return item

    def _build_main_items(self) -> None:
        self.candles = CandlestickItem(width=0.48)
        self.plot_main.addItem(self.candles)
        if self.timeframe == "daily":
            self.ma30_curve = self._mk_line(config.COLORS.ma30, 1.0)
            self.ma60_curve = self._mk_line(config.COLORS.ma60, 1.0)
            self.boll_items = {}
            self._line_pressure = pg.InfiniteLine(
                angle=0, movable=False, pen=pg.mkPen(config.COLORS.pressure, width=1.0, style=Qt.PenStyle.DashLine)
            )
            self._line_pressure.setVisible(False)
            self.plot_main.addItem(self._line_pressure, ignoreBounds=True)
            self._line_ma30 = None
            self._line_ma60 = None
        else:
            self.boll_items = {
                "upper": self._mk_line(config.COLORS.boll_upper, 0.9),
                "mid": self._mk_line(config.COLORS.boll_mid, 0.9),
                "lower": self._mk_line(config.COLORS.boll_lower, 0.9),
            }
            # 右侧空白区的BOLL半区参考短线: 上轨-中轨中点、下轨-中轨中点
            self.boll_half_upper = self._mk_line(config.COLORS.boll_half, 0.9)
            self.boll_half_lower = self._mk_line(config.COLORS.boll_half, 0.9)
            self.ma30_curve = None
            self.ma60_curve = None
            self._line_pressure = pg.InfiniteLine(
                angle=0, movable=False, pen=pg.mkPen(config.COLORS.pressure, width=1.0, style=Qt.PenStyle.DashLine)
            )
            self._line_ma30 = pg.InfiniteLine(
                angle=0, movable=False, pen=pg.mkPen(config.COLORS.ma30, width=0.9, style=Qt.PenStyle.DashDotLine)
            )
            self._line_ma60 = pg.InfiniteLine(
                angle=0, movable=False, pen=pg.mkPen(config.COLORS.ma60, width=0.9, style=Qt.PenStyle.DotLine)
            )
            for line in (self._line_pressure, self._line_ma30, self._line_ma60):
                line.setVisible(False)
                self.plot_main.addItem(line, ignoreBounds=True)

        # 人工/预测标记
        # 人工点用锐角小三角，底边宽度 0.42 < 蜡烛实体宽度 0.50，避免遮挡或超出 K 线
        self.triangle_manual_buy = AcuteTriangleMarkerItem(
            "buy",
            config.COLORS.manual_buy,
            base_width=0.42,
            height_ratio=2.2,
        )
        self.triangle_manual_sell = AcuteTriangleMarkerItem(
            "sell",
            config.COLORS.manual_sell,
            base_width=0.42,
            height_ratio=2.2,
        )
        self.scatter_pred_buy = pg.ScatterPlotItem(
            size=11,
            symbol="d",
            brush=pg.mkBrush(None),
            pen=pg.mkPen(config.COLORS.predict_buy, width=1.4, style=Qt.PenStyle.DashLine),
        )
        self.scatter_pred_sell = pg.ScatterPlotItem(
            size=11,
            symbol="d",
            brush=pg.mkBrush(None),
            pen=pg.mkPen(config.COLORS.predict_sell, width=1.4, style=Qt.PenStyle.DashLine),
        )
        self.triangle_manual_buy.setZValue(20)
        self.triangle_manual_sell.setZValue(20)
        self.scatter_pred_buy.setZValue(19)
        self.scatter_pred_sell.setZValue(19)
        for sc in (
            self.triangle_manual_buy,
            self.triangle_manual_sell,
            self.scatter_pred_buy,
            self.scatter_pred_sell,
        ):
            self.plot_main.addItem(sc)

    def _build_turnover_items(self) -> None:
        self.turn_up_item = None
        self.turn_down_item = None
        self.turn_ma5 = pg.PlotDataItem(pen=pg.mkPen("#e8e000", width=0.8))
        self.turn_ma10 = pg.PlotDataItem(pen=pg.mkPen("#d0d0d0", width=0.8))
        self.plot_turn.addItem(self.turn_ma5)
        self.plot_turn.addItem(self.turn_ma10)

    def _build_dmi_items(self) -> None:
        self.dmi_items = {
            "pdi": pg.PlotDataItem(pen=pg.mkPen(config.COLORS.dmi_pdi, width=0.85)),
            "mdi": pg.PlotDataItem(pen=pg.mkPen(config.COLORS.dmi_mdi, width=0.85)),
            "adx": pg.PlotDataItem(pen=pg.mkPen(config.COLORS.dmi_adx, width=0.85)),
            "adxr": pg.PlotDataItem(pen=pg.mkPen(config.COLORS.dmi_adxr, width=0.85)),
        }
        for item in self.dmi_items.values():
            self.plot_dmi.addItem(item)

    def _build_crosshair(self) -> None:
        pen = pg.mkPen(config.COLORS.crosshair, width=0.8, style=Qt.PenStyle.DashLine)
        self.vlines = []
        for plot in (self.plot_main, self.plot_turn, self.plot_dmi):
            vl = pg.InfiniteLine(angle=90, movable=False, pen=pen)
            vl.setVisible(False)
            plot.addItem(vl, ignoreBounds=True)
            self.vlines.append(vl)
        self.hline = pg.InfiniteLine(angle=0, movable=False, pen=pen)
        self.hline.setVisible(False)
        self.plot_main.addItem(self.hline, ignoreBounds=True)
        if self.timeframe == "5m" and hasattr(self, "plot_chips"):
            self.chip_hline = pg.InfiniteLine(angle=0, movable=False, pen=pen)
            self.chip_hline.setVisible(False)
            self.plot_chips.addItem(self.chip_hline, ignoreBounds=True)

    # ---------------- range helpers ----------------
    def _show_count(self) -> int:
        if self.timeframe == "daily":
            return config.DAILY_SHOW_BARS
        return config.FIVE_SHOW_BARS

    def _apply_tail_range(self) -> None:
        if self._n <= 0:
            return
        # 5分钟图右侧保留 4 根K线空间(与TDX一致)；日线图不留空
        right_pad = 4.0 if self.timeframe == "5m" else 0.5
        xmax = self._n - 1 + right_pad
        if self._zoom_span is not None:
            span = max(float(self._zoom_span), 12.0)
            xmin = xmax - span
        else:
            show = min(self._show_count(), self._n)
            xmin = max(-0.8, xmax - show - 0.8)
        self._programmatic_range = True
        try:
            self.main_vb.setXRange(xmin, xmax, padding=0.0)
        finally:
            self._programmatic_range = False

    def go_latest(self) -> None:
        self._follow_latest = True
        self._hover_index = None
        self._apply_tail_range()
        self._update_y_ranges()
        self._clear_crosshair()
        self._update_info_label()

    def _apply_head_range(self) -> None:
        """5 分钟历史模式：视图定位到数据源最早一根 K 线。"""
        if self._n <= 0:
            return
        right_pad = 4.0 if self.timeframe == "5m" else 0.5
        if self._zoom_span is not None:
            span = max(float(self._zoom_span), 12.0)
        else:
            show = min(self._show_count(), self._n)
            span = show + 0.8
        xmin = -0.8
        xmax = min(xmin + span, max(12.0, self._n - 1 + right_pad))
        self._programmatic_range = True
        try:
            self.main_vb.setXRange(xmin, xmax, padding=0.0)
        finally:
            self._programmatic_range = False
        self._follow_latest = False

    def go_start(self) -> None:
        if self._n <= 0:
            return
        self._follow_latest = False
        self._hover_index = None
        self._apply_head_range()
        self._update_y_ranges()
        self._clear_crosshair()
        self._update_info_label()

    def shift_right(self, bars: int = 1) -> bool:
        """将当前可见滑动窗口向右平移若干根 K 线（历史模式标注后自动调用）。"""
        if self._n <= 0 or bars <= 0:
            return False
        xr = self.main_vb.viewRange()[0]
        xmin, xmax = float(xr[0]), float(xr[1])
        right_pad = 4.0 if self.timeframe == "5m" else 0.5
        max_xmax = (self._n - 1) + right_pad
        if xmax >= max_xmax - 1e-6:
            return False
        delta = min(float(bars), max_xmax - xmax)
        new_xmin = xmin + delta
        new_xmax = xmax + delta
        self._programmatic_range = True
        try:
            self.main_vb.setXRange(new_xmin, new_xmax, padding=0.0)
        finally:
            self._programmatic_range = False
        self._follow_latest = new_xmax >= (self._n - 1) - 1.0
        self._update_y_ranges()
        if self._hover_index is not None:
            self._show_crosshair_at(self._hover_index)
        self._force_repaint_chart()
        return True

    def _update_window_box(self) -> None:
        """同步总览条中的箱体区间为当前 5 分钟主图的可见范围。"""
        if not hasattr(self, "window_box_item"):
            return
        if not self._window_visible or self._n <= 0:
            self.window_box_item.setVisible(False)
            return
        self.window_box_item.setVisible(True)
        full_min = -0.8
        full_max = max(self._n - 1 + 4.0, full_min + 1.0)
        try:
            xr = self.main_vb.viewRange()[0]
            x0 = max(full_min, min(float(xr[0]), full_max))
            x1 = max(full_min, min(float(xr[1]), full_max))
        except Exception:
            x0, x1 = full_min, full_max
        if x1 <= x0:
            x1 = min(full_max, x0 + 1.0)
        self.window_box_item.set_window(x0, x1)
        try:
            self.plot_window.setXRange(full_min, full_max, padding=0.0)
            self.plot_window.setYRange(0.0, 1.0, padding=0.0)
        except Exception:
            pass

    def _on_window_dragged(self, dx: float) -> None:
        if self._n <= 0 or not math.isfinite(float(dx)) or abs(float(dx)) < 1e-9:
            return
        xr = self.main_vb.viewRange()[0]
        xmin, xmax = float(xr[0]), float(xr[1])
        span = max(xmax - xmin, 1.0)
        full_min = -0.8
        full_max = max(self._n - 1 + 4.0, full_min + 1.0)
        new_xmin = max(full_min, min(xmin + float(dx), full_max - span))
        if abs(new_xmin - xmin) < 1e-9:
            return
        self._programmatic_range = True
        try:
            self.main_vb.setXRange(new_xmin, new_xmin + span, padding=0.0)
        finally:
            self._programmatic_range = False
        self._follow_latest = (new_xmin + span) >= (self._n - 1) - 1.0
        self._update_y_ranges()
        if self._hover_index is not None:
            self._show_crosshair_at(self._hover_index)
        self._update_window_box()
        self._force_repaint_chart()

    def _on_window_clicked(self, x: float) -> None:
        if self._n <= 0 or not math.isfinite(float(x)):
            return
        xr = self.main_vb.viewRange()[0]
        xmin, xmax = float(xr[0]), float(xr[1])
        span = max(xmax - xmin, 1.0)
        full_min = -0.8
        full_max = max(self._n - 1 + 4.0, full_min + 1.0)
        new_xmin = max(full_min, min(float(x) - span / 2.0, full_max - span))
        self._programmatic_range = True
        try:
            self.main_vb.setXRange(new_xmin, new_xmin + span, padding=0.0)
        finally:
            self._programmatic_range = False
        self._follow_latest = (new_xmin + span) >= (self._n - 1) - 1.0
        self._update_y_ranges()
        if self._hover_index is not None:
            self._show_crosshair_at(self._hover_index)
        self._update_window_box()
        self._force_repaint_chart()

    def set_window_visible(self, visible: bool) -> None:
        """仅历史模式显示滑动窗口总览条（带 K 线缩略图与箱体）。"""
        if self.timeframe != "5m" or not hasattr(self, "plot_window"):
            return
        visible = bool(visible)
        changed = visible != self._window_visible
        self._window_visible = visible
        try:
            self.plot_window.setVisible(visible)
            self.glw.ci.layout.setRowStretchFactor(self._window_row, 2 if visible else 0)
            if changed:
                self.glw.ci.layout.invalidate()
        except Exception:
            pass
        if visible:
            self._update_window_box()
        elif hasattr(self, "window_box_item"):
            self.window_box_item.setVisible(False)

    def set_chip_visible(self, visible: bool) -> None:
        """历史模式下隐藏右侧筹码分布视图；正常/Play 模式恢复。"""
        if self.timeframe != "5m" or not hasattr(self, "plot_chips"):
            return
        visible = bool(visible)
        self._chip_visible = visible
        try:
            self.plot_chips.setVisible(visible)
            self.glw.ci.layout.setColumnFixedWidth(
                1, config.CHIP_PANEL_WIDTH if visible else 0
            )
            self.glw.ci.layout.setColumnStretchFactor(1, 0)
        except Exception:
            pass
        if hasattr(self, "chip_stats"):
            self.chip_stats.setVisible(visible)
            if visible:
                self._position_chip_stats()
        if not visible:
            self._chip_profile = None
            self.chip_item.set_profile([], [])
            self.chip_stats.set_profile(None)
        elif self._state is not None:
            self._update_chip_view(self._state)

    def zoom_by(self, factor: float) -> None:
        """键盘上下键缩放：factor<1 放大（可见根数变少），factor>1 缩小。"""
        if self._n <= 0:
            return
        xr = self.main_vb.viewRange()[0]
        cur_span = max(float(xr[1]) - float(xr[0]), 1.0)
        new_span = max(12.0, min(cur_span * float(factor), max(self._n + 12.0, 300.0)))
        self._zoom_span = new_span
        if self._follow_latest and self._hover_index is None:
            # 跟随最新时以右侧为锚，保持末根 K 线在视野内
            right = float(xr[1])
            left = right - new_span
        elif self._hover_index is not None:
            center = float(self._hover_index)
            left = center - new_span / 2.0
            right = left + new_span
        else:
            center = (float(xr[0]) + float(xr[1])) / 2.0
            left = center - new_span / 2.0
            right = left + new_span
        self._programmatic_range = True
        try:
            self.main_vb.setXRange(left, right, padding=0.0)
        finally:
            self._programmatic_range = False
        self._follow_latest = right >= (self._n - 1) - 1.5
        self._update_y_ranges()

    def set_crosshair_index(self, idx: int) -> None:
        """直接定位十字光标到指定 K 线下标，必要时平移视图。"""
        if self._n <= 0:
            return
        idx = max(0, min(int(idx), self._n - 1))
        self._hover_index = idx
        self.move_crosshair(0)

    def move_crosshair(self, delta: int) -> None:
        """键盘左右键移动十字光标一根 K 线，必要时平移视图。"""
        if self._n <= 0:
            return
        if self._hover_index is None:
            if self._follow_latest:
                idx = self._n - 1
            else:
                xr = self.main_vb.viewRange()[0]
                idx = int(round((float(xr[0]) + float(xr[1])) / 2.0))
        else:
            idx = int(self._hover_index)
        idx = max(0, min(self._n - 1, idx + int(delta)))
        xr = self.main_vb.viewRange()[0]
        xmin, xmax = float(xr[0]), float(xr[1])
        span = max(xmax - xmin, 12.0)
        panned = False
        if idx < xmin + 1.0:
            new_xmin = max(-1.0, idx - 1.5)
            self._programmatic_range = True
            try:
                self.main_vb.setXRange(new_xmin, new_xmin + span, padding=0.0)
            finally:
                self._programmatic_range = False
            panned = True
        elif idx > xmax - 1.0:
            new_xmax = idx + 1.5
            self._programmatic_range = True
            try:
                self.main_vb.setXRange(new_xmax - span, new_xmax, padding=0.0)
            finally:
                self._programmatic_range = False
            panned = True
        # 键盘查看历史时停止自动跟随最新，避免行情刷新把视口/光标拉回最后一根
        self._follow_latest = (idx >= self._n - 1) and (
            float(self.main_vb.viewRange()[0][1]) >= (self._n - 1) - 1.5
        )
        self._hover_index = idx
        if panned:
            self._update_y_ranges()
        self._show_crosshair_at(idx)
        self._force_repaint_chart()
        self._update_info_label()
        self._position_info_label()

    def _show_crosshair_at(self, idx: int) -> None:
        for vl in self.vlines:
            vl.setValue(float(idx))
            vl.setVisible(True)
        price = None
        if len(self._main_close) == self._n and 0 <= idx < self._n and np.isfinite(self._main_close[idx]):
            price = float(self._main_close[idx])
            self.hline.setValue(price)
            self.hline.setVisible(True)
            if hasattr(self, "chip_hline"):
                self.chip_hline.setValue(price)
                self.chip_hline.setVisible(True)
        else:
            self.hline.setVisible(False)
            if hasattr(self, "chip_hline"):
                self.chip_hline.setVisible(False)
        self._update_crosshair_tags(idx, price)

    def _time_at_index(self, idx: int) -> pd.Timestamp | None:
        state = self._state
        if state is None or idx < 0:
            return None
        df = state.daily_df if self.timeframe == "daily" else state.five_df
        try:
            if df is None or idx >= len(df):
                return None
            return pd.Timestamp(df.index[idx])
        except Exception:
            return None

    def _update_crosshair_tags(self, idx: int | None, price: float | None) -> None:
        self._tag_idx = int(idx) if idx is not None else None
        self._tag_price = float(price) if price is not None and math.isfinite(float(price)) else None
        self._position_crosshair_tags()

    def _position_crosshair_tags(self) -> None:
        if not hasattr(self, "price_tag"):
            return
        idx = self._tag_idx
        ts = self._time_at_index(idx) if idx is not None else None
        if ts is not None and idx is not None:
            fmt = "%Y-%m-%d" if self.timeframe == "daily" else "%Y-%m-%d %H:%M"
            self.date_tag.setText(ts.strftime(fmt))
            hint = self.date_tag.sizeHint()
            w = max(40, min(int(hint.width()) + 2, max(1, self.width())))
            h = max(int(hint.height()), 15)
            try:
                sx = self.main_vb.mapViewToScene(QtCore.QPointF(float(idx), 0.0)).x()
                wx = self.glw.mapFromScene(QtCore.QPointF(sx, 0.0)).x()
                axis_rect = self.time_axis.sceneBoundingRect()
                wy = self.glw.mapFromScene(QtCore.QPointF(axis_rect.left(), axis_rect.top())).y()
                x = int(round(wx - w / 2.0))
                x = max(0, min(x, max(0, self.width() - w)))
                y = max(0, min(int(round(wy)), max(0, self.height() - h)))
                self.date_tag.setGeometry(x, y, w, h)
                self.date_tag.show()
                self.date_tag.raise_()
            except Exception:
                self.date_tag.hide()
        else:
            self.date_tag.hide()

        price = self._tag_price
        if price is not None and math.isfinite(price):
            self.price_tag.setText(f"{price:.2f}")
            try:
                vb_rect = self.main_vb.sceneBoundingRect()
                plot_rect = self.plot_main.sceneBoundingRect()
                left_pt = self.glw.mapFromScene(QtCore.QPointF(vb_rect.right(), 0.0))
                right_pt = self.glw.mapFromScene(QtCore.QPointF(plot_rect.right(), 0.0))
                top_pt = self.glw.mapFromScene(QtCore.QPointF(0.0, vb_rect.top()))
                bottom_pt = self.glw.mapFromScene(QtCore.QPointF(0.0, vb_rect.bottom()))
                x = int(round(left_pt.x()))
                w = max(44, int(round(right_pt.x() - left_pt.x())))
                h = 16
                sy = self.main_vb.mapViewToScene(QtCore.QPointF(0.0, price)).y()
                wy = self.glw.mapFromScene(QtCore.QPointF(0.0, sy)).y()
                y = int(round(wy - h / 2.0))
                y = max(int(round(top_pt.y())), min(y, int(round(bottom_pt.y())) - h))
                self.price_tag.setGeometry(x, y, w, h)
                self.price_tag.show()
                self.price_tag.raise_()
            except Exception:
                self.price_tag.hide()
        else:
            self.price_tag.hide()

    def _force_repaint_chart(self) -> None:
        """键盘移动十字光标时强制整列重绘，避免旧光标竖线残影。"""
        try:
            plots = [self.plot_main, self.plot_turn, self.plot_dmi]
            if hasattr(self, "plot_window"):
                plots.append(self.plot_window)
            if hasattr(self, "plot_chips"):
                plots.append(self.plot_chips)
            for plot in plots:
                plot.getViewBox().update()
            self.glw.viewport().update()
            self.glw.scene().update()
        except Exception:
            pass

    def is_at_latest(self) -> bool:
        if self._n <= 0:
            return True
        vr = self.main_vb.viewRange()[0]
        return float(vr[1]) >= (self._n - 1) - 1.0

    def _on_xrange_changed(self, *args) -> None:
        self._update_window_box()
        if self._programmatic_range or self._n <= 0:
            return
        try:
            vr = self.main_vb.viewRange()[0]
            self._follow_latest = float(vr[1]) >= (self._n - 1) - 1.0
        except Exception:
            pass
        self._update_y_ranges()

    def _update_y_ranges(self) -> None:
        n = self._n
        if n <= 0:
            return
        try:
            xr = self.main_vb.viewRange()[0]
            i0 = max(0, int(math.floor(float(xr[0]))))
            i1 = min(n - 1, int(math.ceil(float(xr[1]))))
            if i1 < i0:
                i0, i1 = 0, n - 1
            lows = self._main_low[i0:i1 + 1]
            highs = self._main_high[i0:i1 + 1]
            vals = [lows, highs] + [arr[i0:i1 + 1] for arr in self._main_overlays if len(arr) == n]
            finite_vals = np.concatenate([np.asarray(v, dtype=float).ravel() for v in vals])
            finite_vals = finite_vals[np.isfinite(finite_vals)]
            # 水平参考线（压力/支撑、日 MA30/60）允许落在视图外；
            # Y 轴优先贴合当前可见 K 线与 BOLL/MA 指标，避免被远处水平线
            # 或视图外旧标注撑大。
            if self._marker_ys:
                vis_marker_ys = [
                    y for x, y in self._marker_ys
                    if (i0 - 0.5) <= x <= (i1 + 0.5) and np.isfinite(y)
                ]
                if vis_marker_ys:
                    finite_vals = np.concatenate(
                        [finite_vals, np.asarray(vis_marker_ys, dtype=float)]
                    )
            if finite_vals.size:
                lo = float(np.nanmin(finite_vals))
                hi = float(np.nanmax(finite_vals))
                if hi <= lo:
                    hi = lo + max(abs(lo) * 0.01, 0.01)
                pad = (hi - lo) * 0.04
                self.main_vb.setYRange(lo - pad, hi + pad, padding=0.0)
            # 换手率
            tv = self._turn_values[i0:i1 + 1] if len(self._turn_values) == n else np.array([])
            tv = tv[np.isfinite(tv)]
            max_tr = float(np.max(tv)) if tv.size else 0.0
            if max_tr <= 0:
                max_tr = 1.0
            self.plot_turn.getViewBox().setYRange(0.0, max_tr * 1.12, padding=0.0)
            # DMI
            dvals = []
            for arr in self._dmi_arrays:
                if len(arr) == n:
                    seg = np.asarray(arr[i0:i1 + 1], dtype=float)
                    seg = seg[np.isfinite(seg)]
                    if seg.size:
                        dvals.append(seg)
            if dvals:
                cat = np.concatenate(dvals)
                dlo = float(np.min(cat))
                dhi = float(np.max(cat))
            else:
                dlo, dhi = 0.0, 100.0
            if dhi <= dlo:
                dhi = dlo + 1.0
            self.plot_dmi.getViewBox().setYRange(dlo, dhi * 1.06 if dhi > 0 else 1.0, padding=0.0)
            for item in (
                getattr(self, "triangle_manual_buy", None),
                getattr(self, "triangle_manual_sell", None),
            ):
                if item is not None:
                    item.refresh()
        except Exception:
            pass

    # ---------------- state update ----------------
    def set_state(self, state: DisplayState) -> None:
        prev_state = self._state
        prev_kind = prev_state.feed_kind if prev_state is not None else None
        prev_code = prev_state.code if prev_state is not None else None
        kind_changed = prev_kind is not None and prev_kind != state.feed_kind
        code_changed = prev_code is not None and prev_code != state.code
        reset_view = prev_kind is None or kind_changed or code_changed
        prev_hover = None if reset_view else self._hover_index
        is_history = bool((state.extra or {}).get("history_mode")) or state.feed_kind == "history"
        self._state = state
        if reset_view:
            self._follow_latest = not is_history
            self._zoom_span = None
            prev_hover = None
        if self.timeframe == "daily":
            self._set_daily_state(state)
        else:
            self._set_five_state(state)
        if self._n <= 0:
            self._hover_index = None
        elif prev_hover is not None:
            self._hover_index = max(0, min(int(prev_hover), self._n - 1))
        else:
            self._hover_index = None
        if self._follow_latest or reset_view:
            if is_history and self.timeframe == "5m" and not self._follow_latest:
                self._apply_head_range()
            else:
                self._apply_tail_range()
        self._update_y_ranges()
        if self._hover_index is not None:
            self._show_crosshair_at(self._hover_index)
        else:
            self._clear_crosshair()
        self._update_info_label()
        self._position_info_label()
        self.set_window_visible(is_history and self.timeframe == "5m")
        self._update_window_box()

    def _set_daily_state(self, state: DisplayState) -> None:
        df = state.daily_df
        ind = state.daily_ind
        n = 0
        if df is not None and not df.empty:
            n = len(df)
            x = np.arange(n, dtype=float)
            self.candles.set_data(
                x,
                df["open"].to_numpy(dtype=float),
                df["high"].to_numpy(dtype=float),
                df["low"].to_numpy(dtype=float),
                df["close"].to_numpy(dtype=float),
            )
            self.ma30_curve.setData(x, np.asarray(ind.get("ma30", np.full(n, np.nan)), dtype=float))
            self.ma60_curve.setData(x, np.asarray(ind.get("ma60", np.full(n, np.nan)), dtype=float))
            self._main_low = df["low"].to_numpy(dtype=float)
            self._main_high = df["high"].to_numpy(dtype=float)
            self._main_close = df["close"].to_numpy(dtype=float)
            self._main_overlays = [
                np.asarray(ind.get("ma30", np.full(n, np.nan)), dtype=float),
                np.asarray(ind.get("ma60", np.full(n, np.nan)), dtype=float),
            ]
            self.time_axis.set_times(df.index)
            pressure = state.daily_ref.pressure if state.daily_ref else np.array([])
            self._ref_levels = []
            if len(pressure) >= n and _finite(pressure[n - 1]):
                pv = float(pressure[n - 1])
                self._line_pressure.setValue(pv)
                self._line_pressure.setVisible(True)
                self._ref_levels.append(pv)
            else:
                self._line_pressure.setVisible(False)
            self._set_turnover(df, ind)
            self._set_dmi(df, ind)
        else:
            self.candles.set_data([], [], [], [], [])
            self.ma30_curve.setData([], [])
            self.ma60_curve.setData([], [])
            self._line_pressure.setVisible(False)
            self._main_low = np.array([], dtype=float)
            self._main_high = np.array([], dtype=float)
            self._main_close = np.array([], dtype=float)
            self._main_overlays = []
            self._ref_levels = []
            self._set_turnover(None, ind)
            self._set_dmi(None, ind)
            self.time_axis.set_times([])
        self._n = n
        self._clear_scatter()

    def _set_five_state(self, state: DisplayState) -> None:
        df = state.five_df
        ind = state.five_ind
        n = 0
        if df is not None and not df.empty:
            n = len(df)
            x = np.arange(n, dtype=float)
            self.candles.set_data(
                x,
                df["open"].to_numpy(dtype=float),
                df["high"].to_numpy(dtype=float),
                df["low"].to_numpy(dtype=float),
                df["close"].to_numpy(dtype=float),
            )
            self._main_low = df["low"].to_numpy(dtype=float)
            self._main_high = df["high"].to_numpy(dtype=float)
            self._main_close = df["close"].to_numpy(dtype=float)
            self._main_overlays = []
            for key, item in self.boll_items.items():
                arr = np.asarray(ind.get(f"boll_{key}", np.full(n, np.nan)), dtype=float)
                item.setData(x, arr)
                self._main_overlays.append(arr)
            self._update_boll_half_lines(df, ind)
            self.time_axis.set_times(df.index)
            ref = state.daily_ref
            levels = ref.latest_levels() if ref is not None else {"ma30": float("nan"), "ma60": float("nan"), "pressure": float("nan")}
            self._ref_levels = []
            for line, key in (
                (self._line_pressure, "pressure"),
                (self._line_ma30, "ma30"),
                (self._line_ma60, "ma60"),
            ):
                val = levels.get(key, float("nan"))
                if _finite(val):
                    line.setValue(float(val))
                    line.setVisible(True)
                    self._ref_levels.append(float(val))
                else:
                    line.setVisible(False)
            self._set_turnover(df, ind)
            self._set_dmi(df, ind)
            self._set_markers(state, df)
            self._update_chip_view(state)
            if hasattr(self, "thumbnail_item"):
                self.thumbnail_item.set_data(
                    df["open"].to_numpy(dtype=float),
                    df["high"].to_numpy(dtype=float),
                    df["low"].to_numpy(dtype=float),
                    df["close"].to_numpy(dtype=float),
                )
        else:
            self.candles.set_data([], [], [], [], [])
            for item in self.boll_items.values():
                item.setData([], [])
            self._clear_boll_half_lines()
            for line in (self._line_pressure, self._line_ma30, self._line_ma60):
                line.setVisible(False)
            self._main_low = np.array([], dtype=float)
            self._main_high = np.array([], dtype=float)
            self._main_close = np.array([], dtype=float)
            self._main_overlays = []
            self._ref_levels = []
            self._set_turnover(None, ind)
            self._set_dmi(None, ind)
            self.time_axis.set_times([])
            self._clear_scatter()
            self._set_chip_profile(None)
            if hasattr(self, "thumbnail_item"):
                self.thumbnail_item.set_data([], [], [], [])
        self._n = n

    def _clear_boll_half_lines(self) -> None:
        if hasattr(self, "boll_half_upper"):
            self.boll_half_upper.setData([], [])
        if hasattr(self, "boll_half_lower"):
            self.boll_half_lower.setData([], [])

    def _update_boll_half_lines(self, df: pd.DataFrame, ind: dict) -> None:
        """在右侧留空区画上/下半区BOLL中点短线。"""
        if not hasattr(self, "boll_half_upper"):
            return
        if df is None or df.empty:
            self._clear_boll_half_lines()
            return
        try:
            upper = float(ind.get("boll_upper")[-1])
            mid = float(ind.get("boll_mid")[-1])
            lower = float(ind.get("boll_lower")[-1])
        except Exception:
            self._clear_boll_half_lines()
            return
        if not (np.isfinite(upper) and np.isfinite(mid) and np.isfinite(lower)):
            self._clear_boll_half_lines()
            return
        n = len(df)
        # 在最后一根K线位置画短线，线长等于K棒宽度
        width = float(getattr(self.candles, "_width", 0.48))
        center = float(n - 1)
        xs = [center - width / 2.0, center + width / 2.0]
        self.boll_half_upper.setData(xs, [(upper + mid) / 2.0] * 2)
        self.boll_half_lower.setData(xs, [(lower + mid) / 2.0] * 2)

    def _set_turnover(self, df: pd.DataFrame | None, ind: dict) -> None:
        if df is None or df.empty:
            x = np.array([])
            tr = np.array([])
            ma5 = np.array([])
            ma10 = np.array([])
            colors_up = np.array([], dtype=bool)
        else:
            n = len(df)
            x = np.arange(n, dtype=float)
            tr = np.asarray(ind.get("turnover_rate", np.full(n, np.nan)), dtype=float)
            ma5 = np.asarray(ind.get("turnover_ma5", np.full(n, np.nan)), dtype=float)
            ma10 = np.asarray(ind.get("turnover_ma10", np.full(n, np.nan)), dtype=float)
            close = df["close"].to_numpy(dtype=float)
            op = df["open"].to_numpy(dtype=float)
            colors_up = np.isfinite(close) & np.isfinite(op) & (close >= op)
        # 重建 BarGraphItem，避免不同版本 setOpts 差异
        if self.turn_up_item is not None:
            self.plot_turn.removeItem(self.turn_up_item)
        if self.turn_down_item is not None:
            self.plot_turn.removeItem(self.turn_down_item)
        vals = np.nan_to_num(tr, nan=0.0)
        up_mask = colors_up & (vals > 0)
        down_mask = (~colors_up) & (vals > 0)
        # 通达信习惯：涨为红框空心柱，跌为青色实心柱
        self.turn_up_item = pg.BarGraphItem(
            x=x[up_mask], height=vals[up_mask], width=0.38,
            brush=pg.mkBrush(config.COLORS.background), pen=pg.mkPen(config.COLORS.up, width=0.8),
        )
        self.turn_down_item = pg.BarGraphItem(
            x=x[down_mask], height=vals[down_mask], width=0.38,
            brush=pg.mkBrush(config.COLORS.down), pen=pg.mkPen(config.COLORS.down, width=0.8),
        )
        self.plot_turn.addItem(self.turn_up_item)
        self.plot_turn.addItem(self.turn_down_item)
        self.turn_ma5.setData(x, ma5)
        self.turn_ma10.setData(x, ma10)
        self._turn_values = np.asarray(tr, dtype=float)

    def _set_dmi(self, df: pd.DataFrame | None, ind: dict) -> None:
        if df is None or df.empty:
            for item in self.dmi_items.values():
                item.setData([], [])
            self._dmi_arrays = []
            return
        n = len(df)
        x = np.arange(n, dtype=float)
        self._dmi_arrays = []
        for key, item in self.dmi_items.items():
            arr = np.asarray(ind.get(key, np.full(n, np.nan)), dtype=float)
            item.setData(x, arr)
            self._dmi_arrays.append(arr)

    def _update_chip_view(self, state: DisplayState) -> None:
        """用日线筹码算法计算右侧筹码分布，并按当前 5 分钟主图价格轴显示。"""
        if self.timeframe != "5m" or not self._chip_visible:
            return
        daily_df = state.daily_df
        if daily_df is None or len(daily_df) == 0:
            self._set_chip_profile(None)
            return
        ind = state.daily_ind or {}
        turnover_arr = None
        if ind.get("turnover_rate") is not None:
            try:
                turnover_arr = np.asarray(ind.get("turnover_rate"), dtype=float)
            except Exception:
                turnover_arr = None
        # 换手率缺失时尝试用最新报价反推流通股本，再回算历史换手率
        quote = state.quote
        if (
            (turnover_arr is None or not np.isfinite(turnover_arr).any())
            and quote is not None
            and _finite(quote.turnover_rate)
            and float(quote.turnover_rate) > 0.0
            and _finite(quote.volume)
            and float(quote.volume) > 0.0
            and "volume" in daily_df.columns
        ):
            float_shares = float(quote.volume) * 10000.0 / float(quote.turnover_rate)
            if np.isfinite(float_shares) and float_shares > 0:
                turnover_arr = daily_df["volume"].to_numpy(dtype=float) * 10000.0 / float_shares

        ref_price = None
        if quote is not None and _finite(quote.price):
            ref_price = float(quote.price)
        elif state.five_df is not None and len(state.five_df) > 0:
            try:
                c = float(state.five_df["close"].iloc[-1])
                if math.isfinite(c):
                    ref_price = c
            except Exception:
                ref_price = None
        try:
            profile = compute_chip_distribution(
                daily_df, turnover_pct=turnover_arr, reference_price=ref_price
            )
        except Exception:
            profile = None
        self._set_chip_profile(profile)

    def _set_chip_profile(self, profile: ChipProfile | None) -> None:
        if self.timeframe != "5m":
            return
        self._chip_profile = profile
        if profile is None or len(profile.prices) == 0:
            self.chip_item.set_profile([], [])
            try:
                self.plot_chips.getViewBox().setXRange(0.0, 1.0, padding=0.0)
            except Exception:
                pass
            self.chip_stats.set_profile(None)
        else:
            self.chip_item.set_profile(profile.prices, profile.chips)
            max_chip = float(np.max(profile.chips)) if len(profile.chips) else 0.0
            xmax = max(max_chip * 1.08, 1e-6)
            try:
                self.plot_chips.getViewBox().setXRange(0.0, xmax, padding=0.0)
            except Exception:
                pass
            self.chip_stats.set_profile(profile)
        self._position_chip_stats()

    def _position_chip_stats(self) -> None:
        if not hasattr(self, "chip_stats"):
            return
        hint = self.chip_stats.sizeHint()
        w = min(max(int(hint.width()), 60), max(1, self.width()))
        h = max(90, int(hint.height()))
        x = max(0, self.width() - w - 2)
        y = max(0, self.height() - h - 22)
        self.chip_stats.setGeometry(x, y, w, h)
        self.chip_stats.raise_()

    def _clear_scatter(self) -> None:
        self.triangle_manual_buy.set_points([])
        self.triangle_manual_sell.set_points([])
        for sc in (
            self.scatter_pred_buy,
            self.scatter_pred_sell,
        ):
            sc.setData([], [])
        self._manual_points = []
        self._pred_points = []
        self._marker_ys = []

    def _set_markers(self, state: DisplayState, df: pd.DataFrame) -> None:
        self._manual_points = []
        self._pred_points = []
        self._marker_ys = []
        extra = state.extra or {}
        show_manual = bool(extra.get("show_manual", True))
        labels: list[LabelRecord] = list(extra.get("labels", []))
        time_map: dict[pd.Timestamp, int] = {pd.Timestamp(ts): i for i, ts in enumerate(df.index)}
        highs = df["high"].to_numpy(dtype=float)
        lows = df["low"].to_numpy(dtype=float)
        # 偏移量按当前默认可见范围（尾部若干根）的波动幅度计算，
        # 不按整段 800 根缓冲区的巨大跨度计算，避免标记离 K 线过远。
        tail_n = min(len(df), max(self._show_count(), 60))
        tail_h = highs[-tail_n:]
        tail_l = lows[-tail_n:]
        finite_h = tail_h[np.isfinite(tail_h)]
        finite_l = tail_l[np.isfinite(tail_l)]
        if len(finite_h) and len(finite_l):
            price_span = max(float(np.nanmax(finite_h) - np.nanmin(finite_l)), 0.01)
        else:
            price_span = 1.0
        offset = max(price_span * 0.018, 0.01)

        def marker_y(idx: int, side: str, distance: float) -> float:
            lo = float(lows[idx]) if 0 <= idx < len(lows) and np.isfinite(lows[idx]) else float("nan")
            hi = float(highs[idx]) if 0 <= idx < len(highs) and np.isfinite(highs[idx]) else float("nan")
            if side == "buy":
                base = lo if np.isfinite(lo) else (float(df["close"].iloc[idx]) if idx < len(df) else 0.0)
                return base - offset * distance
            base = hi if np.isfinite(hi) else (float(df["close"].iloc[idx]) if idx < len(df) else 0.0)
            return base + offset * distance

        manual_buy_pts: list[tuple[float, float]] = []
        manual_sell_pts: list[tuple[float, float]] = []
        if show_manual:
            for lab in labels:
                if lab.code != state.code:
                    continue
                try:
                    ts = pd.Timestamp(lab.bar_time)
                except Exception:
                    continue
                idx = time_map.get(ts)
                if idx is None:
                    continue
                # 人工标注统一画在 K 线下方（买）或上方（卖），不按鼠标点击 y 乱放
                x = float(idx)
                # 三角尖端贴近 K 线，底边向外展开；命中/悬停用大致中心位置
                apex_y = marker_y(idx, lab.side, 0.30)
                hit_y = marker_y(idx, lab.side, 0.85)
                text = (
                    f"{lab.source_label} {'卖点' if lab.side == 'sell' else '买点'}\n"
                    f"时间: {ts:%Y-%m-%d %H:%M}\n点击价: {float(lab.click_price):.2f}"
                )
                self._manual_points.append((int(lab.id or 0), x, hit_y, lab))
                self._marker_ys.append((x, hit_y))
                if lab.side == "buy":
                    manual_buy_pts.append((x, apex_y))
                else:
                    manual_sell_pts.append((x, apex_y))
        self.triangle_manual_buy.set_points(manual_buy_pts)
        self.triangle_manual_sell.set_points(manual_sell_pts)
        # 不再显示自动规则预测点，只保留人工标注
        self.scatter_pred_buy.setData([], [])
        self.scatter_pred_sell.setData([], [])

    # ---------------- info overlay ----------------
    def _info_values(self, idx: int) -> str:
        state = self._state
        if state is None:
            return ""
        if self.timeframe == "daily":
            df = state.daily_df
            if df is None or df.empty or idx < 0 or idx >= len(df):
                return ""
            ind = state.daily_ind
            row = df.iloc[idx]
            ts = pd.Timestamp(df.index[idx])

            def v(key, digits=2, suffix=""):
                arr = ind.get(key)
                if arr is None or idx >= len(arr) or not _finite(arr[idx]):
                    return "--"
                return f"{float(arr[idx]):.{digits}f}{suffix}"

            ref = state.daily_ref
            pv = ref.pressure[idx] if ref is not None and idx < len(ref.pressure) and _finite(ref.pressure[idx]) else float("nan")
            pv_text = f"{pv:.2f}" if _finite(pv) else "--"
            return (
                f"{ts:%Y-%m-%d} 开{float(row['open']):.2f} 高{float(row['high']):.2f} "
                f"低{float(row['low']):.2f} 收{float(row['close']):.2f}\n"
                f"MA30:{v('ma30')} MA60:{v('ma60')} 压力/支撑:{pv_text}  "
                f"换手:{v('turnover_rate', 2, '%')}  DMI PDI:{v('pdi')} MDI:{v('mdi')} ADX:{v('adx')} ADXR:{v('adxr')}"
            )
        df = state.five_df
        if df is None or df.empty or idx < 0 or idx >= len(df):
            return ""
        ind = state.five_ind
        row = df.iloc[idx]
        ts = pd.Timestamp(df.index[idx])

        def v(key, digits=2, suffix=""):
            arr = ind.get(key)
            if arr is None or idx >= len(arr) or not _finite(arr[idx]):
                return "--"
            return f"{float(arr[idx]):.{digits}f}{suffix}"

        ref = state.daily_ref
        levels = ref.latest_levels() if ref is not None else {"pressure": float("nan"), "ma30": float("nan"), "ma60": float("nan")}
        p = levels.get("pressure", float("nan"))
        m30 = levels.get("ma30", float("nan"))
        m60 = levels.get("ma60", float("nan"))
        return (
            f"{ts:%m-%d %H:%M} 开{float(row['open']):.2f} 高{float(row['high']):.2f} "
            f"低{float(row['low']):.2f} 收{float(row['close']):.2f}\n"
            f"BOLL {v('boll_upper')} / MID {v('boll_mid')} / {v('boll_lower')}  "
            f"压力/支撑 {f'{p:.2f}' if _finite(p) else '--'}  "
            f"MA30 {f'{m30:.2f}' if _finite(m30) else '--'}  MA60 {f'{m60:.2f}' if _finite(m60) else '--'}  "
            f"换手 {v('turnover_rate', 2, '%')}  "
            f"DMI PDI{v('pdi')} MDI{v('mdi')} ADX{v('adx')} ADXR{v('adxr')}"
        )

    def _update_info_label(self) -> None:
        idx = self._hover_index
        if idx is None:
            idx = max(0, self._n - 1) if self._n > 0 else -1
        text = self._info_values(idx) if idx >= 0 else ""
        self.info_label.setText(text)
        self.info_label.adjustSize()

    def _position_info_label(self) -> None:
        hint = self.info_label.sizeHint()
        w = min(max(hint.width(), 120), max(200, self.width() - 70))
        self.info_label.move(4, 2)
        self.info_label.resize(w, max(hint.height(), 14))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_info_label()
        self._position_chip_stats()
        self._position_crosshair_tags()

    # ---------------- mouse / crosshair ----------------
    def _clear_crosshair(self) -> None:
        for vl in getattr(self, "vlines", []):
            vl.setVisible(False)
        if hasattr(self, "hline"):
            self.hline.setVisible(False)
        if hasattr(self, "chip_hline"):
            self.chip_hline.setVisible(False)
        if hasattr(self, "price_tag"):
            self.price_tag.hide()
        if hasattr(self, "date_tag"):
            self.date_tag.hide()
        self._tag_idx = None
        self._tag_price = None

    def eventFilter(self, obj, event):
        """直接监听 GraphicsView 鼠标事件，保证悬停即出现十字线。"""
        try:
            if obj is self.glw.viewport():
                et = event.type()
                if et in (
                    QtCore.QEvent.Type.MouseMove,
                    QtCore.QEvent.Type.MouseButtonPress,
                    QtCore.QEvent.Type.MouseButtonDblClick,
                ):
                    pos = event.position().toPoint()
                    self._on_scene_mouse_moved(self.glw.mapToScene(pos))
                elif et == QtCore.QEvent.Type.Leave:
                    self._hover_index = None
                    self._clear_crosshair()
                    QToolTip.hideText()
                    self._update_info_label()
        except Exception:
            pass
        return super().eventFilter(obj, event)

    def _on_scene_mouse_moved(self, pos) -> None:
        if self._state is None or self._n <= 0:
            return
        # 判断鼠标在哪个区域内；副图与主图共用同一 x 轴
        chart_plot = None
        for plot in (self.plot_main, self.plot_turn, self.plot_dmi):
            rect = plot.sceneBoundingRect()
            if rect.contains(pos):
                chart_plot = plot
                break
        chip_rect = None
        if self._chip_visible and hasattr(self, "plot_chips"):
            chip_rect = self.plot_chips.sceneBoundingRect()
        in_chip = chip_rect is not None and chip_rect.contains(pos)
        if chart_plot is None and not in_chip:
            self._hover_index = None
            self._clear_crosshair()
            QToolTip.hideText()
            self._update_info_label()
            return
        if in_chip:
            # 右侧筹码分布面板：按 y 映射价格，显示横向十字线 + 右侧价格标签
            try:
                chip_pos = self.plot_chips.getViewBox().mapSceneToView(pos)
                y = float(chip_pos.y())
            except Exception:
                return
            for vl in self.vlines:
                vl.setVisible(False)
            self.hline.setValue(y)
            self.hline.setVisible(True)
            if hasattr(self, "chip_hline"):
                self.chip_hline.setValue(y)
                self.chip_hline.setVisible(True)
            self._update_crosshair_tags(None, y)
            self._update_info_label()
            self._position_info_label()
            QToolTip.hideText()
            self.marker_hovered.emit(None)
            return
        main_pos = self.main_vb.mapSceneToView(pos)
        x = float(main_pos.x())
        y = float(main_pos.y())
        idx = int(round(x))
        idx = max(0, min(idx, self._n - 1))
        self._hover_index = idx
        for vl in self.vlines:
            vl.setValue(float(idx))
            vl.setVisible(True)
        hover_y = y if chart_plot is self.plot_main else None
        if hover_y is not None and math.isfinite(hover_y):
            self.hline.setValue(hover_y)
            self.hline.setVisible(True)
            if hasattr(self, "chip_hline"):
                self.chip_hline.setValue(hover_y)
                self.chip_hline.setVisible(True)
            self._update_crosshair_tags(idx, hover_y)
        else:
            self.hline.setVisible(False)
            if hasattr(self, "chip_hline"):
                self.chip_hline.setVisible(False)
            self._update_crosshair_tags(idx, None)
        self._update_info_label()
        self._position_info_label()
        # 悬停标记提示
        hover_text = None
        if self.timeframe == "5m":
            for lid, mx, my, lab in self._manual_points:
                if abs(mx - idx) <= 0.6 and self._price_near(y, my):
                    hover_text = (
                        f"{lab.source_label} {'卖点' if lab.side == 'sell' else '买点'} | "
                        f"{lab.bar_time} | 点击价 {lab.click_price:.2f} | 中轨 {lab.boll_mid:.2f}"
                    )
                    break
        if hover_text:
            cursor_pos = QtGui.QCursor.pos()
            QToolTip.showText(cursor_pos, hover_text, self)
            self.marker_hovered.emit(hover_text)
        else:
            QToolTip.hideText()
            self.marker_hovered.emit(None)

    def _price_near(self, y: float, price_y: float) -> bool:
        yr = self.main_vb.viewRange()[1]
        span = abs(float(yr[1]) - float(yr[0]))
        tol = max(span * 0.035, 1e-6)
        return abs(y - price_y) <= tol

    def _on_main_left_clicked(self, x: float, y: float) -> None:
        if self.timeframe != "5m" or self._n <= 0 or self._state is None:
            return
        # 以十字线所在 K 线的 x 坐标落点，忽略点击的 y 价格
        if self._hover_index is not None:
            idx = int(self._hover_index)
        else:
            idx = int(round(float(x)))
        if idx < 0 or idx >= self._n:
            return
        self.bar_clicked.emit(idx, float(y), self.is_at_latest())

    def _on_main_right_clicked(self, x: float, y: float) -> None:
        if self.timeframe != "5m" or not self._manual_points:
            return
        idx = int(round(float(x)))
        best = None
        for lid, mx, my, lab in self._manual_points:
            if abs(mx - idx) <= 0.6 and self._price_near(y, my):
                dist = abs(my - y)
                if best is None or dist < best[0]:
                    best = (dist, lid)
        if best is not None:
            self.delete_label_requested.emit(int(best[1]))
