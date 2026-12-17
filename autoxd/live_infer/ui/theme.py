# coding: utf-8
"""深色主题与 QSS。"""

from __future__ import annotations

from ..config import COLORS

APP_STYLE = f"""
QMainWindow, QWidget {{
    background-color: {COLORS.background};
    color: {COLORS.text};
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "SimHei";
    font-size: 12px;
}}
QLabel {{
    background: transparent;
    color: {COLORS.text};
}}
QLabel#titleLabel {{
    font-size: 15px;
    font-weight: bold;
}}
QLabel#priceLabel {{
    font-size: 16px;
    font-weight: bold;
}}
QLabel#playBadge {{
    color: #ffd54a;
    font-weight: bold;
}}
QPushButton {{
    background-color: {COLORS.button_bg};
    color: {COLORS.text};
    border: 1px solid #2b3440;
    border-radius: 2px;
    padding: 2px 7px;
    min-height: 19px;
}}
QPushButton:hover {{
    background-color: {COLORS.button_hover};
    border-color: #4a6381;
}}
QPushButton:pressed {{
    background-color: #30445d;
}}
QPushButton:disabled {{
    color: #4f5965;
    background-color: {COLORS.button_disabled};
    border-color: #161d26;
}}
QPushButton:checked {{
    background-color: #1f5f99;
    border-color: #4aa3ff;
    color: #ffffff;
}}
QComboBox, QDateTimeEdit, QLineEdit, QSpinBox, QDoubleSpinBox {{
    background-color: #080b10;
    color: {COLORS.text};
    border: 1px solid #2b3440;
    border-radius: 2px;
    padding: 1px 4px;
    min-height: 19px;
}}
QComboBox QAbstractItemView {{
    background-color: #101722;
    color: {COLORS.text};
    selection-background-color: #1f5f99;
}}
QCheckBox {{
    spacing: 4px;
    color: {COLORS.text};
}}
QStatusBar {{
    background-color: #0d131c;
    color: {COLORS.text_dim};
    border-top: 1px solid #1e2632;
}}
QToolBar {{
    border: none;
    spacing: 4px;
}}
"""
