# coding: utf-8
"""人工标注 SQLite 存储（history / play / live 三种来源）。"""

from __future__ import annotations

import csv
import json
import sqlite3
import threading
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from .. import config

LABEL_COLUMNS = [
    "id",
    "code",
    "market",
    "period",
    "bar_time",
    "side",
    "click_price",
    "bar_open",
    "bar_high",
    "bar_low",
    "bar_close",
    "volume",
    "turnover_rate",
    "boll_up",
    "boll_mid",
    "boll_low",
    "pdi",
    "mdi",
    "adx",
    "adxr",
    "source",
    "session_mode",
    "play_session_id",
    "created_at",
    "updated_at",
]


@dataclass
class LabelRecord:
    code: str
    market: int
    period: str
    bar_time: str
    side: str
    click_price: float
    bar_open: float = float("nan")
    bar_high: float = float("nan")
    bar_low: float = float("nan")
    bar_close: float = float("nan")
    volume: float = float("nan")
    turnover_rate: float = float("nan")
    boll_up: float = float("nan")
    boll_mid: float = float("nan")
    boll_low: float = float("nan")
    pdi: float = float("nan")
    mdi: float = float("nan")
    adx: float = float("nan")
    adxr: float = float("nan")
    source: str = "manual"
    session_mode: str = config.LABEL_MODE_HISTORY
    play_session_id: str | None = None
    created_at: str | None = None
    updated_at: str | None = None
    id: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def source_label(self) -> str:
        return config.LABEL_MODE_LABELS.get(self.session_mode, self.session_mode)


class LabelStore:
    def __init__(self, db_path: str | Path = config.LABELS_DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS manual_labels (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT NOT NULL,
                    market INTEGER NOT NULL,
                    period TEXT NOT NULL,
                    bar_time TEXT NOT NULL,
                    side TEXT NOT NULL CHECK(side IN ('buy','sell')),
                    click_price REAL NOT NULL,
                    bar_open REAL,
                    bar_high REAL,
                    bar_low REAL,
                    bar_close REAL,
                    volume REAL,
                    turnover_rate REAL,
                    boll_up REAL,
                    boll_mid REAL,
                    boll_low REAL,
                    pdi REAL,
                    mdi REAL,
                    adx REAL,
                    adxr REAL,
                    source TEXT NOT NULL DEFAULT 'manual',
                    session_mode TEXT NOT NULL CHECK(session_mode IN ('history','play','live')),
                    play_session_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT,
                    UNIQUE(code, period, bar_time, side)
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_manual_labels_code_time ON manual_labels(code, bar_time)"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_manual_labels_mode ON manual_labels(session_mode)"
            )

    @staticmethod
    def _clean_float(value) -> float | None:
        try:
            f = float(value)
        except (TypeError, ValueError):
            return None
        return f if np.isfinite(f) else None

    def add_label(self, record: LabelRecord | dict) -> LabelRecord:
        if isinstance(record, dict):
            data = {k: record.get(k) for k in LABEL_COLUMNS if k in record}
            record = LabelRecord(**{k: v for k, v in data.items() if k in LabelRecord.__dataclass_fields__})
        if record.session_mode not in config.LABEL_MODE_VALUES:
            raise ValueError(f"invalid session_mode: {record.session_mode}")
        if record.side not in ("buy", "sell"):
            raise ValueError(f"invalid side: {record.side}")
        now = datetime.now().isoformat(timespec="seconds")
        created = record.created_at or now
        updated = now
        bar_time = pd.Timestamp(record.bar_time).strftime("%Y-%m-%d %H:%M:%S")
        vals = (
            record.code,
            int(record.market),
            record.period,
            bar_time,
            record.side,
            float(record.click_price),
            self._clean_float(record.bar_open),
            self._clean_float(record.bar_high),
            self._clean_float(record.bar_low),
            self._clean_float(record.bar_close),
            self._clean_float(record.volume),
            self._clean_float(record.turnover_rate),
            self._clean_float(record.boll_up),
            self._clean_float(record.boll_mid),
            self._clean_float(record.boll_low),
            self._clean_float(record.pdi),
            self._clean_float(record.mdi),
            self._clean_float(record.adx),
            self._clean_float(record.adxr),
            record.source or "manual",
            record.session_mode,
            record.play_session_id,
            created,
            updated,
        )
        with self._lock:
            with self._conn:
                self._conn.execute(
                    """
                    INSERT INTO manual_labels
                        (code, market, period, bar_time, side, click_price,
                         bar_open, bar_high, bar_low, bar_close, volume, turnover_rate,
                         boll_up, boll_mid, boll_low, pdi, mdi, adx, adxr,
                         source, session_mode, play_session_id, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(code, period, bar_time, side) DO UPDATE SET
                        market=excluded.market,
                        click_price=excluded.click_price,
                        bar_open=excluded.bar_open,
                        bar_high=excluded.bar_high,
                        bar_low=excluded.bar_low,
                        bar_close=excluded.bar_close,
                        volume=excluded.volume,
                        turnover_rate=excluded.turnover_rate,
                        boll_up=excluded.boll_up,
                        boll_mid=excluded.boll_mid,
                        boll_low=excluded.boll_low,
                        pdi=excluded.pdi,
                        mdi=excluded.mdi,
                        adx=excluded.adx,
                        adxr=excluded.adxr,
                        source=excluded.source,
                        session_mode=excluded.session_mode,
                        play_session_id=excluded.play_session_id,
                        updated_at=excluded.updated_at
                    """,
                    vals,
                )
                row = self._conn.execute(
                    "SELECT id FROM manual_labels WHERE code=? AND period=? AND bar_time=? AND side=?",
                    (record.code, record.period, bar_time, record.side),
                ).fetchone()
        record.id = int(row["id"]) if row else record.id
        record.bar_time = bar_time
        record.created_at = created
        record.updated_at = updated
        return record

    def get_by_id(self, label_id: int) -> LabelRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM manual_labels WHERE id = ?", (int(label_id),)
            ).fetchone()
        return self._row_to_record(row) if row else None

    def delete_label(self, label_id: int) -> LabelRecord | None:
        with self._lock:
            rec = self.get_by_id(label_id)
            if rec is None:
                return None
            with self._conn:
                self._conn.execute("DELETE FROM manual_labels WHERE id = ?", (int(label_id),))
        return rec

    def delete_labels(self, code: str | None = None) -> int:
        """清空标注；指定 code 时只清空该股票，否则清空全部。"""
        with self._lock:
            with self._conn:
                if code:
                    cur = self._conn.execute(
                        "DELETE FROM manual_labels WHERE code = ?", (str(code),)
                    )
                else:
                    cur = self._conn.execute("DELETE FROM manual_labels")
            return int(cur.rowcount or 0)

    def delete_label_by_key(self, code: str, period: str, bar_time: str, side: str) -> bool:
        bar_time_n = pd.Timestamp(bar_time).strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            with self._conn:
                cur = self._conn.execute(
                    "DELETE FROM manual_labels WHERE code=? AND period=? AND bar_time=? AND side=?",
                    (code, period, bar_time_n, side),
                )
            return bool(cur.rowcount)

    def get_labels(
        self,
        code: str | None = None,
        start_time: str | pd.Timestamp | None = None,
        end_time: str | pd.Timestamp | None = None,
        session_mode: str | Iterable[str] | None = None,
    ) -> list[LabelRecord]:
        sql = "SELECT * FROM manual_labels WHERE 1=1"
        params: list[object] = []
        if code:
            sql += " AND code = ?"
            params.append(code)
        if start_time is not None:
            sql += " AND bar_time >= ?"
            params.append(pd.Timestamp(start_time).strftime("%Y-%m-%d %H:%M:%S"))
        if end_time is not None:
            sql += " AND bar_time <= ?"
            params.append(pd.Timestamp(end_time).strftime("%Y-%m-%d %H:%M:%S"))
        if session_mode:
            if isinstance(session_mode, str):
                modes = [session_mode]
            else:
                modes = list(session_mode)
            if modes:
                placeholders = ",".join("?" for _ in modes)
                sql += f" AND session_mode IN ({placeholders})"
                params.extend(modes)
        sql += " ORDER BY bar_time ASC, id ASC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._row_to_record(r) for r in rows]

    def count(self, code: str | None = None) -> int:
        sql = "SELECT COUNT(*) AS c FROM manual_labels"
        params: list[object] = []
        if code:
            sql += " WHERE code = ?"
            params.append(code)
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
        return int(row["c"]) if row else 0

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> LabelRecord:
        d = dict(row)
        return LabelRecord(
            id=d.get("id"),
            code=d.get("code") or "",
            market=int(d.get("market") or 0),
            period=d.get("period") or "5m",
            bar_time=d.get("bar_time") or "",
            side=d.get("side") or "",
            click_price=float(d.get("click_price") or 0.0),
            bar_open=float(d.get("bar_open")) if d.get("bar_open") is not None else float("nan"),
            bar_high=float(d.get("bar_high")) if d.get("bar_high") is not None else float("nan"),
            bar_low=float(d.get("bar_low")) if d.get("bar_low") is not None else float("nan"),
            bar_close=float(d.get("bar_close")) if d.get("bar_close") is not None else float("nan"),
            volume=float(d.get("volume")) if d.get("volume") is not None else float("nan"),
            turnover_rate=float(d.get("turnover_rate")) if d.get("turnover_rate") is not None else float("nan"),
            boll_up=float(d.get("boll_up")) if d.get("boll_up") is not None else float("nan"),
            boll_mid=float(d.get("boll_mid")) if d.get("boll_mid") is not None else float("nan"),
            boll_low=float(d.get("boll_low")) if d.get("boll_low") is not None else float("nan"),
            pdi=float(d.get("pdi")) if d.get("pdi") is not None else float("nan"),
            mdi=float(d.get("mdi")) if d.get("mdi") is not None else float("nan"),
            adx=float(d.get("adx")) if d.get("adx") is not None else float("nan"),
            adxr=float(d.get("adxr")) if d.get("adxr") is not None else float("nan"),
            source=d.get("source") or "manual",
            session_mode=d.get("session_mode") or config.LABEL_MODE_HISTORY,
            play_session_id=d.get("play_session_id"),
            created_at=d.get("created_at"),
            updated_at=d.get("updated_at"),
        )

    def export_csv(self, path: str | Path, **filters) -> int:
        labels = self.get_labels(**filters)
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=LABEL_COLUMNS + ["session_label"])
            writer.writeheader()
            for rec in labels:
                d = rec.to_dict()
                d["session_label"] = rec.source_label
                writer.writerow(d)
        return len(labels)

    def export_jsonl(self, path: str | Path, **filters) -> int:
        labels = self.get_labels(**filters)
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            for rec in labels:
                d = rec.to_dict()
                d["session_label"] = rec.source_label
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
        return len(labels)

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass
