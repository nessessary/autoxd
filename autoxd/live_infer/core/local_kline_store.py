# coding: utf-8
"""写死白名单股票的 5 分钟 K 线本地保存（SQLite）。"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from .. import config


def _norm_code(code: str) -> str:
    return str(code).strip().lower().removeprefix("sh").removeprefix("sz").removeprefix("bj")


def _normalize_bars(df: pd.DataFrame | None) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume", "amount"])
    out = df.copy()
    if "datetime" in out.columns:
        out["datetime"] = pd.to_datetime(out["datetime"], errors="coerce")
        out = out.set_index("datetime")
    else:
        out.index = pd.to_datetime(out.index, errors="coerce")
    out = out[~out.index.isna()]
    out = out.sort_index()
    out = out[~out.index.duplicated(keep="last")]
    for col in ("open", "high", "low", "close", "volume", "amount"):
        if col not in out.columns:
            out[col] = np.nan
        out[col] = pd.to_numeric(out[col], errors="coerce")
    return out[["open", "high", "low", "close", "volume", "amount"]]


class LocalKlineStore:
    def __init__(
        self,
        db_path: str | Path = config.LOCAL_5M_DB_PATH,
        whitelist: tuple[str, ...] | list[str] | set[str] = config.PERSIST_5M_CODES,
    ):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.whitelist = tuple(dict.fromkeys(_norm_code(c) for c in whitelist))
        self.whitelist_set = frozenset(self.whitelist)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._open_error: str | None = None
        try:
            self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._init_schema()
        except Exception as exc:  # 本地库不是启动必需，出错时降级内存
            self._open_error = str(exc)
            self._conn = None

    @property
    def available(self) -> bool:
        return self._conn is not None

    @property
    def open_error(self) -> str | None:
        return self._open_error

    def _init_schema(self) -> None:
        assert self._conn is not None
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS kline_5m (
                    code TEXT NOT NULL,
                    bar_time TEXT NOT NULL,
                    open REAL NOT NULL,
                    high REAL NOT NULL,
                    low REAL NOT NULL,
                    close REAL NOT NULL,
                    volume REAL,
                    amount REAL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (code, bar_time)
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_kline5m_code_time ON kline_5m(code, bar_time)"
            )

    def is_persisted_code(self, code: str) -> bool:
        return _norm_code(code) in self.whitelist_set

    def upsert_bars(self, code: str, df: pd.DataFrame | None) -> int:
        code_n = _norm_code(code)
        if code_n not in self.whitelist_set:
            return 0
        if self._conn is None:
            return 0
        bars = _normalize_bars(df)
        if bars.empty:
            return 0
        now = datetime.now().isoformat(timespec="seconds")
        rows = []
        for ts, row in bars.iterrows():
            o, h, l, c = row["open"], row["high"], row["low"], row["close"]
            if not (np.isfinite(o) and np.isfinite(h) and np.isfinite(l) and np.isfinite(c)):
                continue
            if o <= 0 or h <= 0 or l <= 0 or c <= 0:
                continue
            vol = row["volume"] if np.isfinite(row["volume"]) else None
            amt = row["amount"] if np.isfinite(row["amount"]) else None
            rows.append(
                (
                    code_n,
                    pd.Timestamp(ts).strftime("%Y-%m-%d %H:%M:%S"),
                    float(o),
                    float(h),
                    float(l),
                    float(c),
                    float(vol) if vol is not None else None,
                    float(amt) if amt is not None else None,
                    now,
                )
            )
        if not rows:
            return 0
        with self._lock:
            try:
                with self._conn:
                    self._conn.executemany(
                        """
                        INSERT INTO kline_5m
                            (code, bar_time, open, high, low, close, volume, amount, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(code, bar_time) DO UPDATE SET
                            open=excluded.open,
                            high=excluded.high,
                            low=excluded.low,
                            close=excluded.close,
                            volume=excluded.volume,
                            amount=excluded.amount,
                            updated_at=excluded.updated_at
                        """,
                        rows,
                    )
                return len(rows)
            except Exception:
                return 0

    def load_range(
        self,
        code: str,
        start_time: str | pd.Timestamp | None = None,
        end_time: str | pd.Timestamp | None = None,
        limit: int | None = None,
    ) -> pd.DataFrame:
        code_n = _norm_code(code)
        if self._conn is None:
            return _normalize_bars(None)
        sql = "SELECT bar_time, open, high, low, close, volume, amount FROM kline_5m WHERE code = ?"
        params: list[object] = [code_n]
        if start_time is not None:
            sql += " AND bar_time >= ?"
            params.append(pd.Timestamp(start_time).strftime("%Y-%m-%d %H:%M:%S"))
        if end_time is not None:
            sql += " AND bar_time <= ?"
            params.append(pd.Timestamp(end_time).strftime("%Y-%m-%d %H:%M:%S"))
        sql += " ORDER BY bar_time ASC"
        with self._lock:
            try:
                rows = self._conn.execute(sql, params).fetchall()
            except Exception:
                return _normalize_bars(None)
        if not rows:
            return _normalize_bars(None)
        df = pd.DataFrame(
            rows,
            columns=["datetime", "open", "high", "low", "close", "volume", "amount"],
        )
        df["datetime"] = pd.to_datetime(df["datetime"], errors="coerce")
        df = df.set_index("datetime").sort_index()
        if limit is not None and limit > 0:
            df = df.tail(int(limit))
        return df[["open", "high", "low", "close", "volume", "amount"]]

    def get_bounds(self, code: str) -> tuple[pd.Timestamp, pd.Timestamp] | None:
        code_n = _norm_code(code)
        if self._conn is None:
            return None
        with self._lock:
            try:
                row = self._conn.execute(
                    "SELECT MIN(bar_time), MAX(bar_time) FROM kline_5m WHERE code = ?",
                    (code_n,),
                ).fetchone()
            except Exception:
                return None
        if not row or not row[0]:
            return None
        return pd.Timestamp(row[0]), pd.Timestamp(row[1])

    def delete_code(self, code: str) -> int:
        code_n = _norm_code(code)
        if self._conn is None:
            return 0
        with self._lock:
            try:
                with self._conn:
                    cur = self._conn.execute("DELETE FROM kline_5m WHERE code = ?", (code_n,))
                return int(cur.rowcount or 0)
            except Exception:
                return 0

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None
