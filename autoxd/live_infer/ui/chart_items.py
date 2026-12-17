# coding: utf-8
"""pyqtgraph 自定义图元：蜡烛、时间轴、可点击 ViewBox。"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pyqtgraph as pg
from PyQt6 import QtCore, QtGui
from PyQt6.QtCore import Qt, pyqtSignal

from .. import config


class CandlestickItem(pg.GraphicsObject):
    """直接在设备变换后的 QPainter 上绘制蜡烛，避免 QPicture 缩放误差。"""

    def __init__(self, x=None, o=None, h=None, l=None, c=None, width: float = 0.50):
        super().__init__()
        self._bounds = QtCore.QRectF()
        self._width = float(width)
        self._x = np.array([], dtype=float)
        self._o = np.array([], dtype=float)
        self._h = np.array([], dtype=float)
        self._l = np.array([], dtype=float)
        self._c = np.array([], dtype=float)
        if x is not None:
            self.set_data(x, o, h, l, c)

    def set_data(self, x, o, h, l, c):
        self.prepareGeometryChange()
        self._x = np.asarray(x, dtype=float)
        self._o = np.asarray(o, dtype=float)
        self._h = np.asarray(h, dtype=float)
        self._l = np.asarray(l, dtype=float)
        self._c = np.asarray(c, dtype=float)
        n = min(len(self._x), len(self._o), len(self._h), len(self._l), len(self._c))
        self._x = self._x[:n]
        self._o = self._o[:n]
        self._h = self._h[:n]
        self._l = self._l[:n]
        self._c = self._c[:n]
        mask = (
            np.isfinite(self._x)
            & np.isfinite(self._o)
            & np.isfinite(self._h)
            & np.isfinite(self._l)
            & np.isfinite(self._c)
        )
        self._x = self._x[mask]
        self._o = self._o[mask]
        self._h = self._h[mask]
        self._l = self._l[mask]
        self._c = self._c[mask]
        if len(self._x):
            xmin = float(np.min(self._x))
            xmax = float(np.max(self._x))
            ymin = float(np.min(self._l))
            ymax = float(np.max(self._h))
            self._bounds = QtCore.QRectF(xmin - 1.0, ymin, (xmax - xmin) + 2.0, max(ymax - ymin, 1e-6))
        else:
            self._bounds = QtCore.QRectF()
        self.update()

    def paint(self, p, *args):
        n = len(self._x)
        if n == 0:
            return
        up_color = QtGui.QColor(config.COLORS.up)
        down_color = QtGui.QColor(config.COLORS.down)
        bg_color = QtGui.QColor(config.COLORS.background)
        width = float(self._width)
        finite_h = self._h[np.isfinite(self._h)]
        finite_l = self._l[np.isfinite(self._l)]
        if len(finite_h) and len(finite_l):
            price_span = max(float(np.max(finite_h) - np.min(finite_l)), 1e-6)
            min_body = price_span * 8e-5
        else:
            min_body = 1e-4
        # 用设备像素宽度绘制细线，避免高 DPI 下变粗；实体宽度用数据坐标
        solid_pen = QtGui.QPen(up_color)
        solid_pen.setWidthF(1.0)
        solid_pen.setCosmetic(True)
        for i in range(n):
            xi = float(self._x[i])
            oi = float(self._o[i])
            hi = float(self._h[i])
            li = float(self._l[i])
            ci = float(self._c[i])
            is_up = ci >= oi
            color = up_color if is_up else down_color
            pen = QtGui.QPen(color)
            pen.setWidthF(1.0)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.drawLine(QtCore.QPointF(xi, li), QtCore.QPointF(xi, hi))
            body_top = max(oi, ci)
            body_bottom = min(oi, ci)
            if body_top - body_bottom < min_body:
                body_bottom = body_top - min_body
            rect = QtCore.QRectF(
                xi - width / 2.0,
                body_bottom,
                width,
                max(body_top - body_bottom, min_body),
            )
            # 通达信经典：涨为红框空心（黑底），跌为青色实心
            body_pen = QtGui.QPen(color)
            body_pen.setWidthF(1.0)
            body_pen.setCosmetic(True)
            p.setPen(body_pen)
            p.setBrush(QtGui.QBrush(bg_color if is_up else color))
            p.drawRect(rect)

    def boundingRect(self):
        return self._bounds


class AcuteTriangleMarkerItem(pg.GraphicsObject):
    """锐角三角标记：底边宽度按 x 数据坐标限制（不超过蜡烛实体宽度），
    高度按当前视图比例换算为屏幕像素，保持锐角外观。"""

    def __init__(
        self,
        side: str,
        color: str,
        base_width: float = 0.42,
        height_ratio: float = 2.2,
    ):
        super().__init__()
        self._side = side  # "buy": K 线下方朝上；"sell": K 线上方朝下
        self._color = color
        self._base_width = float(base_width)
        self._height_ratio = float(height_ratio)
        self._points: list[tuple[float, float]] = []  # (x, apex_y)
        self._pen = QtGui.QPen(QtGui.QColor(color))
        self._pen.setWidthF(0.8)
        self._pen.setCosmetic(True)
        self._brush = QtGui.QBrush(QtGui.QColor(color))
        self._bounds = QtCore.QRectF()

    def set_points(self, points) -> None:
        self._points = [(float(x), float(y)) for x, y in points]
        self.prepareGeometryChange()
        self.update()

    def _height_data(self) -> float:
        try:
            vb = self.getViewBox()
            if vb is None:
                return 0.0
            sx, sy = vb.viewPixelSize()
            if sx <= 0 or sy <= 0:
                return 0.0
            base_px = self._base_width / float(sx)
            height_px = base_px * self._height_ratio
            return height_px * float(sy)
        except Exception:
            try:
                yr = self.getViewBox().viewRange()[1]
                return max(abs(float(yr[1]) - float(yr[0])) * 0.03, 1e-6)
            except Exception:
                return 0.0

    def _calc_bounds(self) -> QtCore.QRectF:
        if not self._points:
            return QtCore.QRectF()
        h = self._height_data()
        if h <= 0:
            h = 1e-6
        half = self._base_width / 2.0
        xs = [p[0] for p in self._points]
        ys = [p[1] for p in self._points]
        if self._side == "buy":
            y0 = min(ys) - h
            y1 = max(ys)
        else:
            y0 = min(ys)
            y1 = max(ys) + h
        return QtCore.QRectF(
            min(xs) - half,
            y0,
            (max(xs) - min(xs)) + self._base_width,
            max(y1 - y0, 1e-9),
        )

    def boundingRect(self):
        rect = self._calc_bounds()
        self._bounds = rect
        return rect

    def paint(self, p, *args):
        if not self._points:
            return
        h = self._height_data()
        if h <= 0:
            return
        half = self._base_width / 2.0
        p.setPen(self._pen)
        p.setBrush(self._brush)
        for x, apex_y in self._points:
            if self._side == "buy":
                # K 线下方，尖端朝上靠近 K 线，底边在更下方
                poly = QtGui.QPolygonF(
                    [
                        QtCore.QPointF(x, apex_y),
                        QtCore.QPointF(x - half, apex_y - h),
                        QtCore.QPointF(x + half, apex_y - h),
                    ]
                )
            else:
                # K 线上方，尖端朝下靠近 K 线，底边在更上方
                poly = QtGui.QPolygonF(
                    [
                        QtCore.QPointF(x, apex_y),
                        QtCore.QPointF(x - half, apex_y + h),
                        QtCore.QPointF(x + half, apex_y + h),
                    ]
                )
            p.drawPolygon(poly)

    def refresh(self) -> None:
        self.prepareGeometryChange()
        self.update()


class TimeAxisItem(pg.AxisItem):
    def __init__(self, orientation="bottom", fmt: str = "%m-%d %H:%M"):
        super().__init__(orientation=orientation)
        self.fmt = fmt
        self._times: list = []

    def set_times(self, times) -> None:
        self._times = list(times)
        self.picture = None
        self.update()

    def tickStrings(self, values, scale, spacing):
        if not self._times:
            return ["" for _ in values]
        out = []
        n = len(self._times)
        for v in values:
            try:
                idx = int(round(float(v)))
            except Exception:
                out.append("")
                continue
            if idx < 0 or idx >= n:
                out.append("")
                continue
            ts = self._times[idx]
            try:
                out.append(pd.Timestamp(ts).strftime(self.fmt))
            except Exception:
                out.append(str(ts))
        return out


class ClickableViewBox(pg.ViewBox):
    sigChartClicked = pyqtSignal(float, float)
    sigChartRightClicked = pyqtSignal(float, float)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setMouseMode(pg.ViewBox.PanMode)

    def mouseClickEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            pos = self.mapSceneToView(ev.scenePos())
            self.sigChartClicked.emit(float(pos.x()), float(pos.y()))
            ev.accept()
            return
        if ev.button() == Qt.MouseButton.RightButton:
            pos = self.mapSceneToView(ev.scenePos())
            self.sigChartRightClicked.emit(float(pos.x()), float(pos.y()))
            ev.accept()
            return
        super().mouseClickEvent(ev)
