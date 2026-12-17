# coding: utf-8
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pandas as pd
import pytest

from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest

from autoxd.live_infer.core import indicators, reference_levels
from autoxd.live_infer.core.models import DailyReference, DisplayState, Quote
from autoxd.live_infer.ui.kline_column import KLineColumnWidget
from autoxd.live_infer.ui.main_window import MainWindow


_APP = None


def _app():
    global _APP
    _APP = QApplication.instance() or QApplication(["live_infer_test"])
    return _APP


def _state(feed_kind="live"):
    n = 150
    idx = pd.date_range("2026-12-16 09:35", periods=n, freq="5min")
    close = 10.0 + np.sin(np.arange(n) / 8.0) * 0.2
    df = pd.DataFrame(
        {
            "open": close - 0.02, "high": close + 0.05, "low": close - 0.05,
            "close": close, "volume": np.full(n, 1000.0), "amount": np.full(n, 30000.0),
        },
        index=idx,
    )
    di = indicators.compute_daily_indicators(df, 1e9)
    fi = indicators.compute_five_indicators(df, 1e9)
    ref = DailyReference(di["ma30"], di["ma60"], np.full(n, 10.05))
    return DisplayState(
        code="002436",
        feed_kind=feed_kind,
        daily_df=df,
        five_df=df,
        daily_ind=di,
        five_ind=fi,
        daily_ref=ref,
        signals=[],
        quote=Quote(code="002436", price=10.2, prev_close=10.0, open=10.05, high=10.25, low=10.0,
                    volume=1000.0, amount=30000.0, turnover_rate=1.2),
        status="测试",
        extra={"labels": [], "show_manual": True, "show_predicted": True},
    )


def test_column_widget_state_update():
    _app()
    w = KLineColumnWidget("5m")
    w.resize(800, 700)
    w.set_state(_state())
    w.show()
    QApplication.processEvents()
    assert w._n == 150
    assert w.is_at_latest()
    w.close()


def test_keyboard_zoom_crosshair_and_live_refresh_persistence():
    _app()
    w = KLineColumnWidget("5m")
    w.resize(800, 700)
    w.set_state(_state())
    w.show()
    QApplication.processEvents()
    span0 = w.main_vb.viewRange()[0][1] - w.main_vb.viewRange()[0][0]
    w.zoom_by(0.8)
    span1 = w.main_vb.viewRange()[0][1] - w.main_vb.viewRange()[0][0]
    assert span1 < span0
    w.zoom_by(1.25)
    span2 = w.main_vb.viewRange()[0][1] - w.main_vb.viewRange()[0][0]
    assert span2 > span1
    for _ in range(5):
        w.move_crosshair(-1)
    idx = w._hover_index
    assert idx is not None and idx == 149 - 5
    r_before = tuple(w.main_vb.viewRange()[0])
    # 模拟行情定时刷新重新 set_state，不应清空光标也不应把视口/光标拉回最新
    w.set_state(_state())
    assert w._hover_index == idx
    r_after = tuple(w.main_vb.viewRange()[0])
    assert abs(r_after[0] - r_before[0]) < 1e-6 and abs(r_after[1] - r_before[1]) < 1e-6
    assert w.vlines[0].isVisible() and w.vlines[0].value() == idx
    w.close()


def test_far_ref_lines_do_not_expand_y_and_triangles_are_small_acute():
    _app()
    from dataclasses import replace
    from autoxd.live_infer.core.labels import LabelRecord

    base = _state()
    df = base.five_df
    n = len(df)
    far_ref = DailyReference(
        np.full(n, 40.0),
        np.full(n, 45.0),
        np.full(n, 50.0),
    )
    labels = [
        LabelRecord(id=1, code="002436", market=0, period="5m", bar_time=str(df.index[100]),
                    side="buy", click_price=9.8, source="live",
                    boll_mid=10.0, created_at="x"),
        LabelRecord(id=2, code="002436", market=0, period="5m", bar_time=str(df.index[110]),
                    side="sell", click_price=10.2, source="history",
                    boll_mid=10.0, created_at="x"),
    ]
    st = replace(
        base,
        daily_ref=far_ref,
        extra={"labels": labels, "show_manual": True, "show_predicted": True},
    )
    w = KLineColumnWidget("5m")
    w.resize(1000, 700)
    w.set_state(st)
    w.show()
    QApplication.processEvents()
    yr = w.main_vb.viewRange()[1]
    # 远处压力/支撑水平线不应把 Y 轴撑到 40/45/50
    assert yr[1] < 20.0
    assert len(w._manual_points) == 2
    buy_hit = w._manual_points[0][2]
    sell_hit = w._manual_points[1][2]
    assert buy_hit < float(df["low"].iloc[100])
    assert sell_hit > float(df["high"].iloc[110])
    # 三角底边宽度不超过蜡烛实体宽度（0.50）
    assert w.triangle_manual_buy._base_width < 0.50
    assert w.triangle_manual_sell._base_width < 0.50
    # 尖端位于对应 K 线下方/上方
    assert w.triangle_manual_buy._points[0][1] < float(df["low"].iloc[100])
    assert w.triangle_manual_sell._points[0][1] > float(df["high"].iloc[110])
    w.close()


def test_daily_no_right_blank_and_five_keeps_tdx_space():
    _app()
    st = _state()
    wd = KLineColumnWidget("daily")
    wd.resize(800, 700)
    wd.set_state(st)
    wd.show()
    QApplication.processEvents()
    daily_right_margin = wd.main_vb.viewRange()[0][1] - (wd._n - 1)
    assert daily_right_margin <= 0.75
    wf = KLineColumnWidget("5m")
    wf.resize(800, 700)
    wf.set_state(st)
    wf.show()
    QApplication.processEvents()
    five_right_margin = wf.main_vb.viewRange()[0][1] - (wf._n - 1)
    assert abs(five_right_margin - 4.0) < 0.05
    wd.close()
    wf.close()


def test_boll_half_lines_in_future_space():
    _app()
    st = _state()
    w = KLineColumnWidget("5m")
    w.resize(800, 700)
    w.set_state(st)
    w.show()
    QApplication.processEvents()
    n = len(st.five_df)
    upper = float(st.five_ind["boll_upper"][-1])
    mid = float(st.five_ind["boll_mid"][-1])
    lower = float(st.five_ind["boll_lower"][-1])
    ux, uy = w.boll_half_upper.getData()
    lx, ly = w.boll_half_lower.getData()
    assert len(ux) == 2 and len(uy) == 2
    assert len(lx) == 2 and len(ly) == 2
    assert uy[0] == uy[1] == pytest.approx((upper + mid) / 2.0)
    assert ly[0] == ly[1] == pytest.approx((lower + mid) / 2.0)
    width = float(getattr(w.candles, "_width", 0.48))
    assert ux[0] == pytest.approx(n - 1 - width / 2.0)
    assert ux[1] == pytest.approx(n - 1 + width / 2.0)
    assert lx[0] == pytest.approx(n - 1 - width / 2.0)
    assert lx[1] == pytest.approx(n - 1 + width / 2.0)
    assert ux[1] - ux[0] == pytest.approx(width)
    w.close()


def test_crosshair_hover_price_and_date_tags():
    _app()
    w = KLineColumnWidget("5m")
    w.resize(900, 700)
    w.set_state(_state())
    w.show()
    QApplication.processEvents()
    p = w.plot_main.sceneBoundingRect().center()
    QTest.mouseMove(w.glw.viewport(), w.glw.mapFromScene(p))
    QApplication.processEvents()
    assert w._hover_index is not None
    assert w.hline.isVisible()
    assert all(vl.isVisible() for vl in w.vlines)
    assert w.price_tag.isVisible() and w.price_tag.text()
    assert w.date_tag.isVisible() and w.date_tag.text()
    # 移到右侧筹码面板上：横向十字线、价格标签继续显示
    pc = w.plot_chips.sceneBoundingRect().center()
    QTest.mouseMove(w.glw.viewport(), w.glw.mapFromScene(pc))
    QApplication.processEvents()
    assert w.hline.isVisible()
    assert w.chip_hline.isVisible()
    assert w.price_tag.isVisible() and w.price_tag.text()
    w.close()


def test_right_chip_distribution_view():
    _app()
    w = KLineColumnWidget("5m")
    w.resize(900, 700)
    w.set_state(_state())
    w.show()
    QApplication.processEvents()
    assert hasattr(w, "plot_chips")
    assert w._chip_profile is not None
    assert len(w._chip_profile.prices) > 0
    assert w.chip_item._bounds.width() > 0
    assert w.chip_stats._profile is not None
    np.testing.assert_allclose(
        w.plot_chips.getViewBox().viewRange()[1],
        w.main_vb.viewRange()[1],
        rtol=1e-6,
        atol=1e-6,
    )
    xr = w.plot_chips.getViewBox().viewRange()[0]
    assert xr[0] == pytest.approx(0.0, abs=1e-6)
    assert xr[1] >= float(np.max(w._chip_profile.chips))
    wd = KLineColumnWidget("daily")
    assert not hasattr(wd, "plot_chips")
    w.close()


def test_toolbar_no_mode_buttons_and_state():
    _app()
    from autoxd.live_infer.ui.toolbar import LiveToolBar
    tb = LiveToolBar()
    texts = [b.text() for b in tb.findChildren(type(tb.btn_play))]
    assert not any("历史浏览" in t or t.strip() == "实盘" for t in texts)
    tb.set_play_state("IDLE")
    assert tb.btn_play.isEnabled() and not tb.btn_pause.isEnabled()
    tb.set_play_state("PLAYING")
    assert not tb.btn_play.isEnabled() and tb.btn_pause.isEnabled()
    tb.set_play_state("PAUSED")
    assert tb.btn_play.isEnabled() and tb.btn_step.isEnabled() and not tb.btn_pause.isEnabled()
    tb.close()


def test_main_window_offscreen(tmp_path):
    _app()
    from autoxd.live_infer.core.controller import AppController
    from autoxd.live_infer.core.data_service import DataService
    from autoxd.live_infer.core.labels import LabelStore
    from autoxd.live_infer.core.local_kline_store import LocalKlineStore

    ds = DataService(local_store=LocalKlineStore(tmp_path / "kline.db", whitelist=("002436",)))
    ls = LabelStore(tmp_path / "labels.db")
    ctrl = AppController(data_service=ds, label_store=ls)
    win = MainWindow(controller=ctrl, default_code="002436")
    win._on_state_updated(_state())
    win.show()
    QApplication.processEvents()
    assert win.left_column._n == 150
    assert win.right_column._n == 150
    # 不启动网络，直接关闭并确保无异常
    win.close()
    QApplication.processEvents()
