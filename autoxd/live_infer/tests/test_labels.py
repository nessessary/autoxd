# coding: utf-8
import json

import pytest

from autoxd.live_infer import config
from autoxd.live_infer.core.labels import LabelRecord, LabelStore


def test_label_crud_dedup_and_modes(tmp_path):
    store = LabelStore(tmp_path / "labels.db")
    try:
        base = dict(
            code="002436", market=0, period="5m", bar_time="2026-12-16 10:00:00",
            side="buy", click_price=10.2, boll_mid=10.0,
        )
        r1 = store.add_label(LabelRecord(**base, session_mode="history"))
        assert r1.id and r1.id > 0
        # 重复键更新而不是新增
        r2 = store.add_label(LabelRecord(**{**base, "click_price": 10.3}, session_mode="play"))
        assert r2.id == r1.id
        assert store.count("002436") == 1
        got = store.get_labels(code="002436")
        assert len(got) == 1
        assert got[0].click_price == 10.3
        assert got[0].session_mode == "play"
        # 同一 K 线相反方向可以分别存在（与当前 schema 一致）
        r3 = store.add_label(LabelRecord(**{**base, "side": "sell"}, session_mode="live"))
        assert r3.id != r1.id
        assert store.count("002436") == 2
        assert len(store.get_labels(session_mode="history")) == 0
        assert len(store.get_labels(session_mode="play")) == 1
        assert len(store.get_labels(session_mode="live")) == 1

        csv_path = tmp_path / "out.csv"
        jsonl_path = tmp_path / "out.jsonl"
        assert store.export_csv(csv_path, code="002436") == 2
        assert store.export_jsonl(jsonl_path, code="002436") == 2
        assert csv_path.read_text(encoding="utf-8-sig").count("\n") >= 3
        lines = jsonl_path.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 2
        d = json.loads(lines[0])
        assert d["session_label"] in ("Play 标注", "实盘标注")

        deleted = store.delete_label(r1.id)
        assert deleted is not None
        assert store.count("002436") == 1
        assert store.delete_label(r1.id) is None
    finally:
        store.close()


def test_delete_labels_by_code(tmp_path):
    store = LabelStore(tmp_path / "labels.db")
    try:
        for code, side in (("002436", "buy"), ("002436", "sell"), ("000001", "buy")):
            store.add_label(LabelRecord(
                code=code, market=0, period="5m", bar_time="2026-12-16 10:00:00",
                side=side, click_price=10.0, session_mode="history",
            ))
        assert store.delete_labels(code="002436") == 2
        assert store.count("002436") == 0
        assert store.count("000001") == 1
        assert store.delete_labels() == 1
        assert store.count() == 0
    finally:
        store.close()


def test_invalid_mode_and_side(tmp_path):
    store = LabelStore(tmp_path / "labels.db")
    try:
        with pytest.raises(ValueError):
            store.add_label(LabelRecord(code="002436", market=0, period="5m",
                                        bar_time="2026-12-16 10:00:00", side="buy",
                                        click_price=10.0, session_mode="bad"))
        with pytest.raises(ValueError):
            store.add_label(LabelRecord(code="002436", market=0, period="5m",
                                        bar_time="2026-12-16 10:00:00", side="hold",
                                        click_price=10.0, session_mode="history"))
    finally:
        store.close()
