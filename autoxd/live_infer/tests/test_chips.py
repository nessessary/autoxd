# coding: utf-8
import numpy as np
import pandas as pd
import pytest

from autoxd.live_infer.core import chips


def test_chip_distribution_single_day_triangle_and_stats():
    idx = pd.DatetimeIndex(["2026-12-14"])
    df = pd.DataFrame(
        {"high": [10.05], "low": [10.00], "close": [10.03], "volume": [100.0]},
        index=idx,
    )
    prof = chips.compute_chip_distribution(df, turnover_pct=np.array([1.0]), reference_price=10.02)
    assert prof is not None
    np.testing.assert_allclose(prof.prices, [10.01, 10.02, 10.03, 10.04])
    np.testing.assert_allclose(prof.chips, [0.0, 1.0 / 3.0, 2.0 / 3.0, 0.0], atol=1e-12)
    assert prof.profit_ratio == pytest.approx(1.0 / 3.0, abs=1e-12)
    assert prof.avg_cost == pytest.approx((10.02 / 3.0 + 10.03 * 2.0 / 3.0), abs=1e-12)
    assert prof.date == pd.Timestamp("2026-12-14")


def test_chip_distribution_turnover_decay():
    idx = pd.DatetimeIndex(["2026-12-14", "2026-12-15"])
    df = pd.DataFrame(
        {
            "high": [10.04, 20.04],
            "low": [10.00, 20.00],
            "close": [10.02, 20.02],
            "volume": [100.0, 100.0],
        },
        index=idx,
    )
    prof = chips.compute_chip_distribution(
        df, turnover_pct=np.array([10.0, 10.0]), reference_price=20.02
    )
    assert prof is not None
    assert prof.chips.sum() == pytest.approx(1.0)
    by_price = dict(zip(np.round(prof.prices, 2), prof.chips))
    total = 0.1425
    assert by_price[10.02] == pytest.approx(0.0225 / total, abs=1e-12)
    assert by_price[10.03] == pytest.approx(0.0450 / total, abs=1e-12)
    assert by_price[20.01] == pytest.approx(0.0250 / total, abs=1e-12)
    assert by_price[20.02] == pytest.approx(0.0500 / total, abs=1e-12)
    # 20.02 及以下已包含全部筹码
    assert prof.profit_ratio == pytest.approx(1.0, abs=1e-12)


def test_chip_distribution_empty_and_invalid():
    assert chips.compute_chip_distribution(pd.DataFrame(), None) is None
    df = pd.DataFrame(
        {"high": [10.0], "low": [10.0], "close": [10.0], "volume": [100.0]},
        index=pd.DatetimeIndex(["2026-12-14"]),
    )
    # 只有一个价位时没有有效 0.01 档位，按通达信逻辑返回 None
    assert chips.compute_chip_distribution(df, turnover_pct=np.array([1.0])) is None
