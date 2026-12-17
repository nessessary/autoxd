# coding: utf-8
"""右侧筹码分布图元与统计信息面板。"""

from __future__ import annotations

import math

import numpy as np
import pyqtgraph as pg
from PyQt6 import QtCore, QtGui
from PyQt6.QtCore import Qt, QRectF
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QBrush
from PyQt6.QtWidgets import QWidget

from .. import config
from ..core.chips import ChipProfile


class ChipProfileItem(pg.GraphicsObject):
    """水平筹码分布图：x 为筹码占比，y 为价格（与主图价格轴联动）。"""

    def __init__(self, fill_color: str | None = None, outline_color: str | None = None):
        super().__init__()
        self._prices = np.array([], dtype=float)
        self._chips = np.array([], dtype=float)
        self._bounds = QRectF()
        self._fill = QColor(fill_color or config.COLORS.chip_fill)
        self._outline = QColor(outline_color or config.COLORS.chip_outline)
        self._pen = QPen(self._outline)
        self._pen.setWidthF(1.0)
        self._pen.setCosmetic(True)
        self._brush = QBrush(self._fill)

    def set_profile(self, prices, chips) -> None:
        self.prepareGeometryChange()
        p = np.asarray(prices, dtype=float).ravel()
        c = np.asarray(chips, dtype=float).ravel()
        n = min(len(p), len(c))
        p = p[:n]
        c = c[:n]
        mask = np.isfinite(p) & np.isfinite(c)
        p = p[mask]
        c = c[mask]
        if n > 1:
            order = np.argsort(p)
            p = p[order]
            c = c[order]
        self._prices = p
        self._chips = np.maximum(c, 0.0)
        if len(p):
            step = self._bin_step()
            max_x = float(np.max(self._chips)) if len(self._chips) else 0.0
            self._bounds = QRectF(
                0.0,
                float(p[0]) - step / 2.0,
                max(max_x, 1e-9),
                max(float(p[-1]) - float(p[0]) + step, step),
            )
        else:
            self._bounds = QRectF()
        self.update()

    def _bin_step(self) -> float:
        if len(self._prices) >= 2:
            diffs = np.diff(self._prices)
            diffs = diffs[np.isfinite(diffs) & (diffs > 0)]
            if len(diffs):
                return float(np.median(diffs))
        return 0.01

    def boundingRect(self):
        return self._bounds

    def paint(self, p, *args):
        if len(self._prices) == 0:
            return
        step = self._bin_step()
        half = step / 2.0
        prices = self._prices
        chips = self._chips
        fill_path = QPainterPath()
        fill_path.moveTo(0.0, float(prices[0]) - half)
        outline_path = QPainterPath()
        outline_path.moveTo(float(chips[0]), float(prices[0]) - half)
        for x, y in zip(chips, prices):
            y0 = float(y) - half
            y1 = float(y) + half
            fill_path.lineTo(float(x), y0)
            fill_path.lineTo(float(x), y1)
            outline_path.lineTo(float(x), y0)
            outline_path.lineTo(float(x), y1)
        fill_path.lineTo(0.0, float(prices[-1]) + half)
        fill_path.closeSubpath()

        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._brush)
        p.drawPath(fill_path)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(self._pen)
        p.drawPath(outline_path)


class ChipStatsWidget(QWidget):
    """筹码分布统计文字面板，叠加在右侧空白区底部。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._profile: ChipProfile | None = None
        self.setMinimumHeight(94)
        self.setStyleSheet("background: transparent;")

    def set_profile(self, profile: ChipProfile | None) -> None:
        self._profile = profile
        self.update()

    def sizeHint(self):
        return QtCore.QSize(config.CHIP_PANEL_WIDTH, 102)

    @staticmethod
    def _fmt_price(v) -> str:
        try:
            f = float(v)
            if math.isfinite(f):
                return f"{f:.2f}"
        except Exception:
            pass
        return "--"

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 232))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        font = QFont("Microsoft YaHei UI", 8)
        font.setPixelSize(10)
        p.setFont(font)
        w = self.width()
        h = self.height()
        text_color = QColor("#d8d8d8")
        dim_color = QColor("#9a9a9a")

        prof = self._profile
        if prof is None:
            p.setPen(dim_color)
            p.drawText(2, 15, "成本分布: --")
            p.drawText(2, 34, "获利比例: --")
            p.drawText(2, 52, "平均成本: --")
            return

        date_text = f"{prof.date:%Y/%m/%d}" if prof.date is not None else "--"
        p.setPen(text_color)
        p.drawText(2, 14, f"成本分布日期: {date_text}")

        # 获利比例：文字 + 进度条
        y_profit = 18
        p.setPen(text_color)
        p.drawText(2, y_profit + 12, "获利比例:")
        bar_x = 62
        bar_y = y_profit + 1
        bar_w = max(20, w - bar_x - 3)
        bar_h = 15
        p.setPen(QPen(QColor("#e8e000"), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(bar_x, bar_y, bar_w, bar_h))
        ratio = max(0.0, min(1.0, float(prof.profit_ratio)))
        if ratio > 0:
            fill_w = max(1.0, bar_w * ratio)
            p.fillRect(QRectF(bar_x + 1, bar_y + 1, max(0.0, fill_w - 1), bar_h - 2), QColor(185, 155, 0, 100))
        p.setPen(QPen(QColor("#f0f0f0"), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(bar_x + 1, bar_y + 1, max(0.0, bar_w - 2), bar_h - 2))
        p.setPen(text_color)
        p.drawText(QRectF(bar_x, bar_y, bar_w, bar_h), int(Qt.AlignmentFlag.AlignCenter), f"{ratio * 100.0:.1f}%")

        y = y_profit + 32
        p.setPen(text_color)
        p.drawText(2, y, f"{self._fmt_price(prof.reference_price)}处获利盘:")
        y += 16
        p.drawText(2, y, f"平均成本: {self._fmt_price(prof.avg_cost)}元")
        y += 16
        p.drawText(
            2,
            y,
            f"90%成本{self._fmt_price(prof.cost90_low)}-{self._fmt_price(prof.cost90_high)}"
            f"集中{prof.cost90_concentration:.1f}%",
        )
        y += 16
        if y + 4 <= h:
            p.drawText(
                2,
                y,
                f"70%成本{self._fmt_price(prof.cost70_low)}-{self._fmt_price(prof.cost70_high)}"
                f"集中{prof.cost70_concentration:.1f}%",
            )
