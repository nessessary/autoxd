# coding: utf-8
import numpy as np
import pandas as pd

from autoxd.live_infer.core import reference_levels


def _daily(n=120):
    idx = pd.bdate_range("2026-01-01", periods=n)
    t = np.arange(n, dtype=float)
    close = 10.0 + np.sin(t / 12.0) * 0.2
    df = pd.DataFrame(
        {
            "open": close - 0.05,
            "high": close + 0.15,
            "low": close - 0.15,
            "close": close,
            "volume": np.full(n, 100000.0),
            "amount": np.full(n, 1_000_000.0),
        },
        index=idx,
    )
    # 前 60 天集中在 10.0 附近，后面趋势上行
    df.iloc[:60, :] = df.iloc[:60, :] * 0 + df.iloc[:60, :]
    return df


def test_pressure_dense_zone_near_price():
    idx = pd.bdate_range("2026-01-01", periods=80)
    df = pd.DataFrame(
        {
            "open": np.r_[np.full(70, 10.0), np.linspace(10.5, 12, 10)],
            "high": np.r_[np.full(70, 10.05), np.linspace(10.6, 12.1, 10)],
            "low": np.r_[np.full(70, 9.95), np.linspace(10.4, 11.9, 10)],
            "close": np.r_[np.full(70, 10.0), np.linspace(10.5, 12, 10)],
            "volume": np.full(80, 1000.0),
            "amount": np.full(80, 10000.0),
        },
        index=idx,
    )
    price = reference_levels.calc_pressure_price(df.iloc[:60])
    assert np.isfinite(price)
    assert abs(price - 10.0) < 0.2


def test_reference_ma_and_causality():
    df = _daily(120)
    full = reference_levels.compute_daily_reference(df)
    prefix = reference_levels.compute_daily_reference(df.iloc[:90])
    np.testing.assert_allclose(prefix.ma30, full.ma30[:90], equal_nan=True)
    np.testing.assert_allclose(prefix.ma60, full.ma60[:90], equal_nan=True)
    np.testing.assert_allclose(prefix.pressure, full.pressure[:90], equal_nan=True)
    # 追加未来数据不应改变前面已算出的压力线
    df2 = pd.concat([df, df.iloc[-1:] * 1.0 + 2.0])
    full2 = reference_levels.compute_daily_reference(df2)
    np.testing.assert_allclose(full2.pressure[:120], full.pressure[:120], equal_nan=True)
    assert np.isfinite(full.pressure[-1])


def test_insufficient_data_is_nan():
    idx = pd.bdate_range("2026-01-01", periods=3)
    df = pd.DataFrame(
        {"open": [10, 10, 10], "high": [10.1, 10.1, 10.1], "low": [9.9, 9.9, 9.9],
         "close": [10, 10, 10], "volume": [100, 100, 100], "amount": [1000, 1000, 1000]},
        index=idx,
    )
    ref = reference_levels.compute_daily_reference(df)
    assert np.isnan(ref.pressure[-1])
