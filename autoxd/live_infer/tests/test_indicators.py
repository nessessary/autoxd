# coding: utf-8
import numpy as np
import pandas as pd

from autoxd.live_infer.core import indicators


def _bars(n=120, start=10.0):
    idx = pd.date_range("2026-12-01 09:35", periods=n, freq="5min")
    t = np.arange(n, dtype=float)
    close = start + np.sin(t / 6.0) * 0.5 + t * 0.005
    df = pd.DataFrame(
        {
            "open": close - 0.03,
            "high": close + 0.06,
            "low": close - 0.06,
            "close": close,
            "volume": np.full(n, 1000.0),
            "amount": np.full(n, 30000.0),
        },
        index=idx,
    )
    return df


def test_sma_and_boll_causal():
    df = _bars()
    b = indicators.boll(df["close"])
    assert len(b["mid"]) == len(df)
    assert np.isnan(b["mid"][0])
    assert np.isfinite(b["mid"][-1])
    assert np.isfinite(b["upper"][-1]) and b["upper"][-1] >= b["mid"][-1]
    assert b["lower"][-1] <= b["mid"][-1]
    # 因果性：前缀计算结果和全量计算在前缀位置一致
    for k in (25, 50, 90):
        prefix = indicators.boll(df["close"].iloc[:k])
        np.testing.assert_allclose(prefix["mid"], b["mid"][:k], equal_nan=True)
        np.testing.assert_allclose(prefix["upper"], b["upper"][:k], equal_nan=True)


def test_dmi_adxr_and_causal():
    df = _bars(160)
    d = indicators.dmi(df["high"], df["low"], df["close"])
    for key in ("pdi", "mdi", "adx", "adxr"):
        assert len(d[key]) == len(df)
        assert np.isfinite(d[key][-1])
        assert np.nanmin(d[key]) >= -1e-9
    k = 100
    prefix = indicators.dmi(df["high"].iloc[:k], df["low"].iloc[:k], df["close"].iloc[:k])
    np.testing.assert_allclose(prefix["adxr"], d["adxr"][:k], equal_nan=True)
    np.testing.assert_allclose(prefix["pdi"], d["pdi"][:k], equal_nan=True)


def test_turnover_and_daily_indicators():
    df = _bars(130)
    float_shares = 1_000_000_000.0
    tr = indicators.turnover_rate(df["volume"], float_shares)
    # 1000 手 = 100000 股 -> 0.01%
    expected = 1000.0 * 100.0 / float_shares * 100.0
    assert np.allclose(tr, expected)
    di = indicators.compute_daily_indicators(df, float_shares)
    assert np.isfinite(di["ma30"][-1]) and np.isfinite(di["ma60"][-1])
    assert np.isfinite(di["turnover_ma5"][-1])
    assert np.all(np.isnan(indicators.turnover_rate(df["volume"], float("nan"))))


def test_five_indicators_keys():
    df = _bars(100)
    fi = indicators.compute_five_indicators(df, 1e9)
    for key in ("boll_upper", "boll_mid", "boll_lower", "pdi", "mdi", "adx", "adxr",
                "turnover_rate", "turnover_ma5", "turnover_ma10"):
        assert key in fi
        assert len(fi[key]) == len(df)
