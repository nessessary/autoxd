# coding: utf-8
"""标注用板块代表股列表（每个申万一级行业选一只，可手动编辑 watchlist.json）。"""

from __future__ import annotations

import json
from pathlib import Path

from .. import config
from .tdx_client import normalize_code

# 兜底列表，与 autoxd/live_infer/watchlist.json 对应
DEFAULT_WATCHLIST: tuple[tuple[str, str, str], ...] = (
    ("002436", "兴森科技", "电子"),
    ("601919", "中远海控", "交通运输"),
    ("002602", "世纪华通", "传媒"),
    ("600900", "长江电力", "公用事业"),
    ("002714", "牧原股份", "农林牧渔"),
    ("688235", "百济神州", "医药生物"),
    ("601888", "中国中免", "商贸零售"),
    ("600150", "中国船舶", "国防军工"),
    ("600309", "万华化学", "基础化工"),
    ("000333", "美的集团", "家用电器"),
    ("600176", "中国巨石", "建筑材料"),
    ("601668", "中国建筑", "建筑装饰"),
    ("001979", "招商蛇口", "房地产"),
    ("601899", "紫金矿业", "有色金属"),
    ("601766", "中国中车", "机械设备"),
    ("002594", "比亚迪", "汽车"),
    ("601088", "中国神华", "煤炭"),
    ("603568", "伟明环保", "环保"),
    ("300750", "宁德时代", "电力设备"),
    ("601857", "中国石油", "石油石化"),
    ("300012", "华测检测", "社会服务"),
    ("300979", "华利集团", "纺织服饰"),
    ("600089", "特变电工", "综合"),
    ("300896", "爱美客", "美容护理"),
    ("002415", "海康威视", "计算机"),
    ("603195", "公牛集团", "轻工制造"),
    ("600941", "中国移动", "通信"),
    ("600019", "宝钢股份", "钢铁"),
    ("601398", "工商银行", "银行"),
    ("601628", "中国人寿", "非银金融"),
    ("600519", "贵州茅台", "食品饮料"),
)


def default_watchlist() -> list[dict]:
    return [
        {"code": normalize_code(code), "name": name, "sector": sector, "industry": sector}
        for code, name, sector in DEFAULT_WATCHLIST
    ]


def load_watchlist(path: str | Path | None = None) -> list[dict]:
    path = Path(path or config.WATCHLIST_PATH)
    items: list[dict] = []
    try:
        if path.is_file():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                for row in raw:
                    if isinstance(row, dict) and row.get("code"):
                        items.append(
                            {
                                **row,
                                "code": normalize_code(str(row.get("code"))),
                                "name": str(row.get("name") or ""),
                                "sector": str(row.get("sector") or row.get("industry") or ""),
                            }
                        )
    except Exception:
        items = []
    # 去重保序
    seen: set[str] = set()
    out: list[dict] = []
    for item in items:
        if item["code"] and item["code"] not in seen:
            seen.add(item["code"])
            out.append(item)
    return out or default_watchlist()
