# coding: utf-8
import numpy as np
import pandas as pd

from autoxd.live_infer.core import indicators, reference_levels
from autoxd.live_infer.core.play_engine import PlayEngine


def _five_data(days=4, bars_per_day=48):
    rows = []
    d0 = pd.Timestamp("2026-12-01 00:00")
    for d in range(days):
        day = d0 + pd.Timedelta(days=d)
        for b in range(bars_per_day):
            if b < 24:
                ts = day + pd.Timedelta(hours=9, minutes=35 + 5 * b)
            else:
                ts = day + pd.Timedelta(hours=13, minutes=5 + 5 * (b - 24))
            price = 10.0 + d * 0.1 + b * 0.01 + np.sin(b / 4.0) * 0.05
            rows.append((ts, price - 0.02, price + 0.05, price - 0.05, price, 1000.0, 30000.0))
    df = pd.DataFrame(rows, columns=["datetime", "open", "high", "low", "close", "volume", "amount"])
    return df.set_index("datetime").sort_index()


def _daily_data(days=100):
    idx = pd.bdate_range("2026-07-01", periods=days)
    t = np.arange(days, dtype=float)
    close = 10.0 + t * 0.01 + np.sin(t / 8.0) * 0.1
    return pd.DataFrame(
        {
            "open": close - 0.02, "high": close + 0.05, "low": close - 0.05,
            "close": close, "volume": np.full(days, 10000.0), "amount": np.full(days, 300000.0),
        },
        index=idx,
    )


def test_play_daily_completed_only_and_step():
    five = _five_data()
    daily = _daily_data()
    start = pd.Timestamp("2026-12-03 10:30")
    eng = PlayEngine("002436", daily, five, start, end_time=None, float_shares=1e9)
    assert eng.start_idx > 0
    assert eng.current_time == start
    # 起始日盘中不显示当日日线，只显示之前已收盘日线
    assert eng.visible_daily_count() == int((daily.index.normalize() < start.normalize()).sum())
    assert eng.visible_five_count() == eng.cursor + 1
    # 推进到下一交易日，前一日日线可见
    target = int(five.index.searchsorted(pd.Timestamp("2026-12-04 09:35"), side="left"))
    eng.advance_to(target)
    assert eng.visible_daily_count() == int((daily.index.normalize() < pd.Timestamp("2026-12-04").normalize()).sum())
    vis = eng.visible_data()
    assert all(pd.Timestamp(s.bar_time) <= vis.current_time for s in vis.signals)
    # 重置
    eng.reset()
    assert eng.cursor == eng.start_idx


def test_play_prefix_equivalence_and_no_future():
    five = _five_data()
    daily = _daily_data()
    start = pd.Timestamp("2026-12-02 10:00")
    eng = PlayEngine("002436", daily, five, start, float_shares=1e9)
    # 推进若干根
    for _ in range(30):
        eng.step_forward()
    vis = eng.visible_data()
    prefix_five = five.iloc[: vis.five_count]
    prefix_ind = indicators.compute_five_indicators(prefix_five, 1e9)
    # 关键指标只在游标前计算，结果应与全量因果指标切片一致
    np.testing.assert_allclose(prefix_ind["boll_mid"], vis.five_ind["boll_mid"], equal_nan=True)
    np.testing.assert_allclose(prefix_ind["adx"], vis.five_ind["adx"], equal_nan=True)
    # 日线参考线只依赖可见已收盘日线
    vis_daily = daily.iloc[: vis.daily_count]
    ref = reference_levels.compute_daily_reference(vis_daily)
    np.testing.assert_allclose(ref.ma30, vis.daily_ref.ma30, equal_nan=True)
    np.testing.assert_allclose(ref.pressure, vis.daily_ref.pressure, equal_nan=True)
    # 不能提前出现未来预测点
    assert all(pd.Timestamp(sig.bar_time) <= vis.current_time for sig in vis.signals)


def test_play_end_validation_and_finish():
    five = _five_data()
    daily = _daily_data()
    with np.testing.assert_raises(ValueError):
        PlayEngine("002436", daily, five, "2026-12-04 10:00", end_time="2026-12-01 10:00")
    eng = PlayEngine("002436", daily, five, "2026-12-03 14:00", end_time="2026-12-03 14:30", float_shares=1e9)
    assert not eng.is_finished
    for _ in range(100):
        eng.step_forward()
    assert eng.is_finished
    assert eng.current_time <= pd.Timestamp("2026-12-03 14:30")
