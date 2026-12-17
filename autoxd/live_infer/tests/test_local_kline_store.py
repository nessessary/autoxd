# coding: utf-8
import numpy as np
import pandas as pd

from autoxd.live_infer.core.local_kline_store import LocalKlineStore


def _bars(n=10, start="2026-12-16 09:35"):
    idx = pd.date_range(start, periods=n, freq="5min")
    return pd.DataFrame(
        {
            "open": np.arange(n) + 10.0,
            "high": np.arange(n) + 10.2,
            "low": np.arange(n) + 9.8,
            "close": np.arange(n) + 10.1,
            "volume": np.full(n, 100.0),
            "amount": np.full(n, 10000.0),
        },
        index=idx,
    )


def test_whitelist_only_and_dedup(tmp_path):
    store = LocalKlineStore(tmp_path / "kline.db", whitelist=("002436",))
    try:
        bars = _bars(5)
        assert store.upsert_bars("002436", bars) == 5
        # 清单外拒绝落盘
        assert store.upsert_bars("000001", bars) == 0
        assert store.load_range("000001").empty
        # 重复时间戳覆盖
        bars2 = bars.copy()
        bars2["close"] = bars2["close"] + 1.0
        assert store.upsert_bars("002436", bars2) == 5
        loaded = store.load_range("002436")
        assert len(loaded) == 5
        np.testing.assert_allclose(loaded["close"], bars2["close"])
        bounds = store.get_bounds("002436")
        assert bounds is not None
        assert bounds[0] == bars.index[0] and bounds[1] == bars.index[-1]
        # 范围读取
        sub = store.load_range("002436", start_time=bars.index[2], end_time=bars.index[3])
        assert len(sub) == 2
        assert store.delete_code("002436") == 5
        assert store.load_range("002436").empty
    finally:
        store.close()


def test_invalid_bars_filtered(tmp_path):
    store = LocalKlineStore(tmp_path / "kline.db", whitelist=("002436",))
    try:
        idx = pd.date_range("2026-12-16 09:35", periods=2, freq="5min")
        bars = pd.DataFrame(
            {"open": [0.0, 10.0], "high": [0.0, 10.1], "low": [0.0, 9.9],
             "close": [0.0, 10.0], "volume": [100.0, 200.0], "amount": [np.nan, 3000.0]},
            index=idx,
        )
        assert store.upsert_bars("002436", bars) == 1
        loaded = store.load_range("002436")
        assert len(loaded) == 1 and loaded["close"].iloc[0] == 10.0
    finally:
        store.close()
