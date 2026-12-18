# coding: utf-8
"""集中配置：路径、刷新频率、显示数量、颜色和默认业务参数。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = PACKAGE_DIR / "assets"
APP_ICON_PATH = ASSETS_DIR / "live_infer.ico"
DATA_DIR = PACKAGE_DIR / "data"
LABELS_DB_PATH = DATA_DIR / "labels.db"
LOCAL_5M_DB_PATH = DATA_DIR / "kline_5m.db"
WATCHLIST_PATH = PACKAGE_DIR / "watchlist.json"

# 默认展示股票（可由命令行 --code 覆盖）
DEFAULT_CODE = "002436"

# 只对这几只写死的股票保存 5 分钟 K 线到本地；清单修改请直接改这里。
# 注意：保留顺序，重复项会在初始化时去重。
PERSIST_5M_CODES: tuple[str, ...] = (
    "002436", "601919", "002602", "600900", "002714", "688235",
    "601888", "600150", "600309", "000333", "600176", "601668",
    "001979", "601899", "601766", "002594", "601088", "603568",
    "300750", "601857", "300012", "300979", "600089", "300896",
    "002415", "603195", "600941", "600019", "601398", "601628",
    "600519",
)

# 行情刷新间隔（毫秒）
QUOTE_POLL_MS = 3000
FIVE_POLL_MS = 15000
DAILY_POLL_MS = 60000

# 显示与缓冲
FIVE_BUFFER = 800
DAILY_BUFFER = 250
DAILY_SHOW_BARS = 100
FIVE_SHOW_BARS = 110
# 历史模式标注后可见 K 线滑动窗口自动向右移动的根数
HISTORY_AUTO_SHIFT_BARS = 1

# 形态识别（标注点 K 线形态相对 BOLL 位置）
PATTERN_WINDOW_BARS = 10
PATTERN_SHAPE_SEGMENT = 40
PATTERN_DEFAULT_THRESHOLD = 0.15
PATTERN_MIN_THRESHOLD = 0.03
PATTERN_ALERT_MARGIN = 0.01
PATTERN_NEG_EXCLUDE_BARS = 4
PATTERN_MAX_NEGATIVES_PER_CODE = 2000
PATTERN_MODEL_PATH = DATA_DIR / "models" / "pattern_model.pkl"

# Play 预热
PLAY_WARMUP_5M = 120
PLAY_WARMUP_DAILY = 180
PLAY_SPEED_DEFAULT = 60.0
PLAY_SPEEDS = (60, 300, 600)

# 指标参数
BOLL_N = 20
BOLL_K = 2.0
DMI_N = 14
DMI_M = 6
TURNOVER_MA_FAST = 5
TURNOVER_MA_SLOW = 10
MA_SHORT = 30
MA_LONG = 60

# 价格压力/支撑线参数（待确认后可直接调整这一组）
PRESSURE_WINDOW_DAYS = 60
PRESSURE_PRICE_BINS = 40
PRESSURE_MIN_DAYS = 5
PRESSURE_INCLUDE_CURRENT_DAY = False
PRESSURE_STAT_FIELD = "amount"  # "amount" or "volume"
PRESSURE_FALLBACK_VOLUME_WHEN_AMOUNT_MISSING = True

# 历史回放数据分页最大页数（每页 800 根）
TDX_MAX_PAGES = 12

# 右侧筹码分布面板
CHIP_PANEL_WIDTH = 170

# 标注点击
LABEL_MID_TOLERANCE_RATIO = 1e-4  # 相对中轨的容差，实际至少 0.01 元
LABEL_MIN_PRICE_TOLERANCE = 0.01

# 标签来源（历史功能场景）
LABEL_MODE_HISTORY = "history"
LABEL_MODE_PLAY = "play"
LABEL_MODE_LIVE = "live"
LABEL_MODE_VALUES = (LABEL_MODE_HISTORY, LABEL_MODE_PLAY, LABEL_MODE_LIVE)
LABEL_MODE_LABELS = {
    LABEL_MODE_HISTORY: "历史标注",
    LABEL_MODE_PLAY: "Play 标注",
    LABEL_MODE_LIVE: "实盘标注",
}


@dataclass(frozen=True)
class Colors:
    # 通达信风格：纯黑背景、暗红点状网格、红涨（空心）青跌（实心）
    background: str = "#000000"
    panel_background: str = "#000000"
    grid: str = "#4a1414"
    text: str = "#d0d0d0"
    text_dim: str = "#8a8a8a"
    up: str = "#ff3b3b"
    down: str = "#00e5ff"
    neutral: str = "#aaaaaa"
    boll_upper: str = "#e8e000"
    boll_mid: str = "#c8c8c8"
    boll_lower: str = "#ff00ff"
    ma30: str = "#ff9f43"
    ma60: str = "#4cc9f0"
    pressure: str = "#e8e000"
    boll_half: str = "#ffffff"
    chip_fill: str = "#f2c21a"
    chip_outline: str = "#ffffff"
    chip_grid: str = "#4a1414"
    dmi_pdi: str = "#f0f0f0"
    dmi_mdi: str = "#e8e000"
    dmi_adx: str = "#ff00ff"
    dmi_adxr: str = "#00e5ff"
    manual_buy: str = "#ff3b30"
    manual_sell: str = "#00d386"
    predict_buy: str = "#3da5ff"
    predict_sell: str = "#ff9f43"
    crosshair: str = "#b0b0b0"
    toolbar_bg: str = "#0a0d12"
    button_bg: str = "#141a22"
    button_hover: str = "#202c3b"
    button_disabled: str = "#0c1016"


COLORS = Colors()
