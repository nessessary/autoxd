# coding: utf-8
"""TDX 行情客户端：独立封装 pytdx，避免引入旧 autoxd 3.7 依赖。"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from .. import config

try:
    from pytdx.hq import TdxHq_API
    from pytdx.base_socket_client import HqHeartBeatThread
    import pytdx.base_socket_client as _base_socket_client
except Exception as exc:  # pragma: no cover
    TdxHq_API = None
    HqHeartBeatThread = None
    _base_socket_client = None
    _IMPORT_ERROR = exc
else:
    _IMPORT_ERROR = None


DEFAULT_HOSTS: list[tuple[str, int]] = [
    ("59.36.5.11", 7709),
    ("117.34.114.13", 7709),
    ("117.34.114.14", 7709),
    ("117.34.114.15", 7709),
    ("117.34.114.16", 7709),
    ("117.34.114.17", 7709),
    ("117.34.114.18", 7709),
    ("117.34.114.20", 7709),
    ("117.34.114.27", 7709),
]

try:
    from pytdx.config.hosts import hq_hosts as _PYTDX_HOSTS
    for _h in _PYTDX_HOSTS:
        # (name, ip, port) or similar
        if isinstance(_h, (tuple, list)) and len(_h) >= 3:
            pair = (str(_h[1]), int(_h[2]))
            if pair not in DEFAULT_HOSTS:
                DEFAULT_HOSTS.append(pair)
except Exception:
    pass


if _base_socket_client is not None and HqHeartBeatThread is not None:
    class _DaemonHeartBeatThread(HqHeartBeatThread):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.daemon = True

    _base_socket_client.HqHeartBeatThread = _DaemonHeartBeatThread


# 2026-07 起 TDX 服务端废弃旧初始化报文（行情类命令会静默返回空），
# 旧 3.7 环境里已有补丁；这里在 3.12 封装内自动应用，无需手改 site-packages。
def _patch_tdx_setup_commands() -> None:
    try:
        import pytdx.parser.setup_commands as setup_commands
    except Exception:
        return

    def _new_setup_cmd3(self):
        self.send_pkg = bytearray.fromhex(
            "0c 03 18 99 00 01 20 00 20 00 db 0f b9"
            "fa bd f0 d6 a4 c8 af 00 00 00 f6 28 f4"
            "40 00 00 00 00 00 00 00 00 00 00 00 00"
            "00 00 04"
        )

    try:
        setup_commands.SetupCmd3.setup = _new_setup_cmd3
    except Exception:
        pass


_patch_tdx_setup_commands()


class TdxError(RuntimeError):
    pass


def normalize_code(code: str) -> str:
    c = str(code).strip().lower()
    for prefix in ("sh", "sz", "bj"):
        if c.startswith(prefix) and len(c) > 2:
            return c[2:]
    return c


def market_of_code(code: str) -> int:
    c = str(code).strip().lower()
    if c.startswith("sh"):
        return 1
    if c.startswith("sz") or c.startswith("bj"):
        return 0
    c = normalize_code(c)
    if c.startswith(("6", "5", "9")):
        return 1
    return 0


def _to_float(value: Any, default: float = float("nan")) -> float:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


def normalize_bars_df(df: pd.DataFrame | list | None) -> pd.DataFrame:
    empty = pd.DataFrame(columns=["open", "high", "low", "close", "volume", "amount"])
    if df is None:
        return empty
    if isinstance(df, pd.DataFrame):
        out = df.copy()
    else:
        out = pd.DataFrame(df)
    if out.empty:
        return empty
    if "datetime" in out.columns:
        out["datetime"] = pd.to_datetime(out["datetime"], errors="coerce")
        out = out.set_index("datetime")
    else:
        out.index = pd.to_datetime(out.index, errors="coerce")
    out = out[~out.index.isna()]
    if out.empty:
        return empty
    # TDX/pytdx 列名兼容
    rename = {
        "vol": "volume",
        "volume": "volume",
        "o": "open",
        "h": "high",
        "l": "low",
        "c": "close",
        "v": "volume",
    }
    out = out.rename(columns={k: v for k, v in rename.items() if k in out.columns})
    for col in ("open", "high", "low", "close", "volume", "amount"):
        if col not in out.columns:
            out[col] = np.nan
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out.sort_index()
    out = out[~out.index.duplicated(keep="last")]
    out = out[(out["close"].notna()) & (out["close"] > 0)]
    return out[["open", "high", "low", "close", "volume", "amount"]]


def merge_bars_df(*frames: pd.DataFrame | None) -> pd.DataFrame:
    valid = [normalize_bars_df(f) for f in frames if f is not None and not f.empty]
    if not valid:
        return normalize_bars_df(None)
    merged = pd.concat(valid)
    merged = merged[~merged.index.duplicated(keep="last")].sort_index()
    return merged[["open", "high", "low", "close", "volume", "amount"]]


def _parse_bar_item(item: dict) -> dict | None:
    if not isinstance(item, dict):
        return None
    dt = item.get("datetime")
    if not dt:
        try:
            year = int(item.get("year", 0))
            month = int(item.get("month", 0))
            day = int(item.get("day", 0))
            hour = int(item.get("hour", 0))
            minute = int(item.get("minute", 0))
            if year > 0:
                dt = f"{year:04d}-{month:02d}-{day:02d} {hour:02d}:{minute:02d}:00"
        except Exception:
            dt = None
    if not dt:
        return None
    o = _to_float(item.get("open"))
    h = _to_float(item.get("high"))
    l = _to_float(item.get("low"))
    c = _to_float(item.get("close"))
    v = _to_float(item.get("vol", item.get("volume", 0.0)), 0.0)
    amt = _to_float(item.get("amount", float("nan")))
    if not (math.isfinite(o) and math.isfinite(h) and math.isfinite(l) and math.isfinite(c)):
        return None
    return {
        "datetime": pd.Timestamp(dt),
        "open": o,
        "high": h,
        "low": l,
        "close": c,
        "volume": v,
        "amount": amt,
    }


@dataclass
class QuoteData:
    code: str
    price: float = float("nan")
    prev_close: float = float("nan")
    open: float = float("nan")
    high: float = float("nan")
    low: float = float("nan")
    volume: float = float("nan")
    amount: float = float("nan")
    turnover_rate: float = float("nan")


class TdxClient:
    def __init__(self, hosts: list[tuple[str, int]] | None = None, timeout: float = 3.0):
        if TdxHq_API is None:
            raise TdxError(f"pytdx import failed: {_IMPORT_ERROR}")
        self.hosts = list(hosts or DEFAULT_HOSTS)
        self.timeout = timeout
        self._api = None
        self._host: tuple[str, int] | None = None
        self._last_float_info: dict[str, tuple[float, float]] = {}

    @property
    def api(self):
        if self._api is None:
            self._connect()
        return self._api

    def close(self) -> None:
        if self._api is not None:
            try:
                self._api.disconnect()
            except Exception:
                pass
            self._api = None
        self._host = None

    def reset(self) -> None:
        self.close()

    def _try_connect(self, host: tuple[str, int]) -> bool:
        ip, port = host
        api = TdxHq_API(heartbeat=True)
        try:
            ok = api.connect(ip, port, time_out=self.timeout)
            if ok:
                self._api = api
                self._host = host
                return True
        except Exception:
            pass
        try:
            api.disconnect()
        except Exception:
            pass
        return False

    def _connect(self) -> None:
        # 先尝试上次成功的服务器
        hosts = list(self.hosts)
        if self._host is not None:
            hosts = [self._host] + [h for h in hosts if h != self._host]
        for host in hosts:
            if self._try_connect(host):
                return
        self._api = None
        self._host = None
        raise TdxError("no available TDX hq host")

    def _call(self, method: str, **kwargs):
        for attempt in range(3):
            try:
                api = self.api
                result = getattr(api, method)(**kwargs)
                if result is not None:
                    return result
            except Exception:
                pass
            self.reset()
            time.sleep(0.2 * (attempt + 1))
        return None

    def _get_bars_raw(self, code: str, category: int, start: int, count: int) -> list[dict]:
        market = market_of_code(code)
        code_n = normalize_code(code)
        count = max(1, min(int(count), 800))
        data = self._call(
            "get_security_bars",
            category=int(category),
            market=market,
            code=code_n,
            start=int(start),
            count=count,
        )
        if not data:
            return []
        rows = []
        for item in data:
            parsed = _parse_bar_item(item)
            if parsed is not None:
                rows.append(parsed)
        return rows

    def get_bars(self, code: str, category: int, count: int = 800, start: int = 0) -> pd.DataFrame:
        rows = self._get_bars_raw(code, category, start, count)
        if not rows:
            return normalize_bars_df(None)
        return normalize_bars_df(pd.DataFrame(rows))

    def get_five_bars(self, code: str, count: int = 800, start: int = 0) -> pd.DataFrame:
        return self.get_bars(code, category=0, count=count, start=start)

    def get_daily_bars(self, code: str, count: int = 800, start: int = 0) -> pd.DataFrame:
        return self.get_bars(code, category=9, count=count, start=start)

    def get_quote_summary(self, code: str) -> QuoteData:
        code_n = normalize_code(code)
        market = market_of_code(code_n)
        data = self._call("get_security_quotes", all_stock=[(market, code_n)])
        if not data:
            return QuoteData(code=code_n)
        item = data[0] if isinstance(data, (list, tuple)) else data
        if not isinstance(item, dict):
            return QuoteData(code=code_n)
        return QuoteData(
            code=code_n,
            price=_to_float(item.get("price")),
            prev_close=_to_float(item.get("last_close")),
            open=_to_float(item.get("open")),
            high=_to_float(item.get("high")),
            low=_to_float(item.get("low")),
            volume=_to_float(item.get("vol")),
            amount=_to_float(item.get("amount")),
            turnover_rate=_to_float(item.get("turnover", float("nan"))),
        )

    def get_float_shares(self, code: str, ttl_sec: float = 3600.0) -> float:
        code_n = normalize_code(code)
        now = time.time()
        cached = self._last_float_info.get(code_n)
        if cached and now - cached[0] < ttl_sec:
            return cached[1]
        market = market_of_code(code_n)
        data = self._call("get_finance_info", market=market, code=code_n)
        value = float("nan")
        if isinstance(data, dict):
            value = _to_float(data.get("liutongguben", data.get("流通股本", float("nan"))))
        if value > 0:
            self._last_float_info[code_n] = (now, value)
        return value

    def get_stock_name(self, code: str) -> str:
        # 避免依赖旧 autoxd.stock；名称作为可选信息，取不到不影响行情
        code_n = normalize_code(code)
        market = market_of_code(code_n)
        try:
            data = self._call("get_security_list", market=market, start=0)
            if data:
                for item in data:
                    if isinstance(item, dict) and str(item.get("code")) == code_n:
                        return str(item.get("name", ""))
        except Exception:
            pass
        return ""
