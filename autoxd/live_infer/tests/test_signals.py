# coding: utf-8
import numpy as np
import pandas as pd

from autoxd.live_infer.core import indicators, signals


def test_boll_signals_side_constraint_and_dedup():
    n = 80
    idx = pd.date_range("2026-12-16 09:35", periods=n, freq="5min")
    t = np.arange(n, dtype=float)
    # 先跌后涨，制造下轨/上轨附近的转折
    close = 10.0 + np.sin(t / 5.0) * 0.8
    df = pd.DataFrame(
        {
            "open": close - 0.02, "high": close + 0.05, "low": close - 0.05,
            "close": close, "volume": np.full(n, 1000.0), "amount": np.full(n, 30000.0),
        },
        index=idx,
    )
    ind = indicators.compute_five_indicators(df, 1e9)
    sigs = signals.predict_boll_signals("002436", df, ind)
    assert len(sigs) > 0
    for s in sigs:
        i = df.index.get_loc(pd.Timestamp(s.bar_time))
        mid = ind["boll_mid"][i]
        if s.side == "buy":
            assert s.price < mid
        elif s.side == "sell":
            assert s.price > mid
        else:
            raise AssertionError(s.side)
    # 去重
    dup = signals.dedup_signals(sigs + sigs)
    assert len(dup) == len(sigs)
    # 前缀因果：前缀计算的结果是全集结果的前缀子集
    k = 60
    pre_ind = indicators.compute_five_indicators(df.iloc[:k], 1e9)
    pre_sigs = signals.predict_boll_signals("002436", df.iloc[:k], pre_ind)
    full_keys = {s.key for s in sigs}
    for s in pre_sigs:
        assert s.key in full_keys
