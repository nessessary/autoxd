# coding: utf-8
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pandas as pd
import pytest

from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest

from autoxd.live_infer.core import indicators, reference_levels
from autoxd.live_infer.core.models import DailyReference, DisplayState, Quote, Signal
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


def test_no_auto_prediction_markers():
    _app()
    from dataclasses import replace
    st = _state()
    sig = Signal(
        code=st.code,
        bar_time=st.five_df.index[-1],
        side="buy",
        source="boll_rule",
        price=float(st.five_df["close"].iloc[-1]),
    )
    st2 = replace(st, signals=[sig], extra={"labels": [], "show_manual": True, "show_predicted": True})
    w = KLineColumnWidget("5m")
    w.resize(800, 700)
    w.set_state(st2)
    w.show()
    QApplication.processEvents()
    assert w._pred_points == []
    assert w.scatter_pred_buy.getData()[0] is None or len(w.scatter_pred_buy.getData()[0]) == 0
    assert w.scatter_pred_sell.getData()[0] is None or len(w.scatter_pred_sell.getData()[0]) == 0
    w.close()


def test_manual_click_uses_bar_close_for_side(tmp_path):
    _app()
    from autoxd.live_infer.core.controller import AppController
    from autoxd.live_infer.core.data_service import DataService
    from autoxd.live_infer.core.labels import LabelStore
    from autoxd.live_infer.core.local_kline_store import LocalKlineStore

    st = _state()
    ds = DataService(local_store=LocalKlineStore(tmp_path / "kline.db", whitelist=("002436",)))
    ls = LabelStore(tmp_path / "labels.db")
    ctrl = AppController(data_service=ds, label_store=ls)
    try:
        ctrl._code = st.code
        ctrl._five_df = st.five_df
        ctrl._five_ind = st.five_ind
        close = st.five_df["close"].to_numpy(dtype=float)
        mid = np.asarray(st.five_ind["boll_mid"], dtype=float)
        buy_idx = next(i for i in range(len(close)) if np.isfinite(mid[i]) and close[i] < mid[i])
        sell_idx = next(i for i in range(len(close)) if np.isfinite(mid[i]) and close[i] > mid[i])
        # 点击的 y 价格故意取反，方向仍应由该 K 线 close 与 BOLL 中轨决定
        rec_buy = ctrl.add_label_from_click(buy_idx, float(mid[buy_idx]) + 10.0, True)
        assert rec_buy is not None and rec_buy.side == "buy"
        rec_sell = ctrl.add_label_from_click(sell_idx, float(mid[sell_idx]) - 10.0, True)
        assert rec_sell is not None and rec_sell.side == "sell"
    finally:
        ctrl.shutdown()


def test_zoom_out_persists_across_live_refresh():
    _app()
    w = KLineColumnWidget("5m")
    w.resize(900, 700)
    w.set_state(_state())
    w.show()
    QApplication.processEvents()

    def span():
        r = w.main_vb.viewRange()[0]
        return float(r[1]) - float(r[0])

    s0 = span()
    w.zoom_by(1.25)
    s1 = span()
    assert s1 > s0
    # 实时刷新 set_state 不应把用户缩小后的视野重置回默认 110 根
    w.set_state(_state())
    QApplication.processEvents()
    assert span() == pytest.approx(s1, rel=1e-4)
    # 继续按向下键可以持续缩小（span 增大），直到覆盖全部数据
    for _ in range(8):
        w.zoom_by(1.25)
        w.set_state(_state())
        QApplication.processEvents()
    assert span() > s0 * 2.0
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


def test_history_mode_single_five_minute_view_and_starts_from_beginning(tmp_path):
    _app()
    from dataclasses import replace
    from autoxd.live_infer.core.controller import AppController
    from autoxd.live_infer.core.data_service import DataService
    from autoxd.live_infer.core.labels import LabelStore
    from autoxd.live_infer.core.local_kline_store import LocalKlineStore

    ds = DataService(local_store=LocalKlineStore(tmp_path / "kline.db", whitelist=("002436",)))
    ls = LabelStore(tmp_path / "labels.db")
    ctrl = AppController(data_service=ds, label_store=ls)
    win = MainWindow(controller=ctrl, default_code="002436")
    try:
        base = _state()
        hist = replace(
            base,
            feed_kind="history",
            extra={"labels": [], "show_manual": True, "show_predicted": False, "history_mode": True},
        )
        win.show()
        win._on_state_updated(hist)
        QApplication.processEvents()
        # 历史模式：隐藏日线列和右侧筹码视图，只保留 5 分钟主视图
        assert win.left_column.isHidden()
        assert not win.right_column._chip_visible
        assert not win.right_column.plot_chips.isVisible()
        assert win.toolbar.btn_history.isChecked()
        # 视图从数据源最早一根 K 线开始，而不是尾部
        xr = win.right_column.main_vb.viewRange()[0]
        assert xr[0] <= 0.0 and xr[1] < 130.0
        # 返回实时模式后恢复日线与筹码视图
        live = replace(base, extra={"labels": [], "show_manual": True, "show_predicted": False})
        win._on_state_updated(live)
        QApplication.processEvents()
        assert not win.left_column.isHidden()
        assert win.right_column._chip_visible
        assert win.right_column.plot_chips.isVisible()
        assert not win.toolbar.btn_history.isChecked()
    finally:
        win.close()
        QApplication.processEvents()


def test_history_button_second_click_cancels_history_mode(tmp_path):
    _app()
    from autoxd.live_infer.core.controller import AppController
    from autoxd.live_infer.core.data_service import DataService
    from autoxd.live_infer.core.labels import LabelStore
    from autoxd.live_infer.core.local_kline_store import LocalKlineStore

    ds = DataService(local_store=LocalKlineStore(tmp_path / "kline.db", whitelist=("002436",)))
    ls = LabelStore(tmp_path / "labels.db")
    ctrl = AppController(data_service=ds, label_store=ls)
    win = MainWindow(controller=ctrl, default_code="002436")
    try:
        st = _state()
        ctrl._code = st.code
        ctrl._daily_df = st.daily_df
        ctrl._five_df = st.five_df
        ctrl._daily_ind = st.daily_ind
        ctrl._five_ind = st.five_ind
        ctrl._daily_ref = st.daily_ref
        win.show()
        win._on_state_updated(st)
        QApplication.processEvents()
        # 第一次点击进入历史模式
        win.toolbar.btn_history.click()
        QApplication.processEvents()
        assert win.toolbar.btn_history.isChecked()
        assert ctrl.history_mode
        assert win.left_column.isHidden()
        assert not win.right_column._chip_visible
        # 再次点击取消历史模式，恢复日线和筹码视图
        win.toolbar.btn_history.click()
        QApplication.processEvents()
        assert not win.toolbar.btn_history.isChecked()
        assert not ctrl.history_mode
        assert not win.left_column.isHidden()
        assert win.right_column._chip_visible
        assert win.right_column.plot_chips.isVisible()
    finally:
        win.close()
        QApplication.processEvents()


def test_history_label_auto_shifts_window_right(tmp_path):
    _app()
    from dataclasses import replace
    from autoxd.live_infer.core.controller import AppController
    from autoxd.live_infer.core.data_service import DataService
    from autoxd.live_infer.core.labels import LabelStore
    from autoxd.live_infer.core.local_kline_store import LocalKlineStore

    st = _state()
    ds = DataService(local_store=LocalKlineStore(tmp_path / "kline.db", whitelist=("002436",)))
    ls = LabelStore(tmp_path / "labels.db")
    ctrl = AppController(data_service=ds, label_store=ls)
    win = MainWindow(controller=ctrl, default_code="002436")
    try:
        ctrl._code = st.code
        ctrl._five_df = st.five_df
        ctrl._five_ind = st.five_ind
        ctrl._history_mode = True
        hist = replace(
            st,
            feed_kind="history",
            extra={"labels": [], "show_manual": True, "show_predicted": False, "history_mode": True},
        )
        win.show()
        win._on_state_updated(hist)
        QApplication.processEvents()
        xr0 = win.right_column.main_vb.viewRange()[0]
        # 标注后视图滑动窗口自动向右平移 1 根 K 线
        added = []
        ctrl.label_added.connect(lambda rec: added.append(rec))
        rec = ctrl.add_label_from_click(40, float(st.five_df["close"].iloc[40]), False)
        QApplication.processEvents()
        assert rec is not None
        assert len(added) == 1
        xr1 = win.right_column.main_vb.viewRange()[0]
        assert xr1[0] == pytest.approx(xr0[0] + 1.0, abs=1e-3)
        assert xr1[1] == pytest.approx(xr0[1] + 1.0, abs=1e-3)
        # 再次点击同一标注位置取消标注，且视图窗口不再右移
        rec2 = ctrl.add_label_from_click(40, float(st.five_df["close"].iloc[40]), False)
        QApplication.processEvents()
        assert rec2 is None
        assert ctrl.label_count == 0
        assert len(added) == 1
        xr2 = win.right_column.main_vb.viewRange()[0]
        assert xr2[0] == pytest.approx(xr1[0], abs=1e-3)
        assert xr2[1] == pytest.approx(xr1[1], abs=1e-3)
    finally:
        win.close()
        QApplication.processEvents()


def test_sliding_window_overview_marks_box_range_and_drag_moves_main_view():
    _app()
    from dataclasses import replace
    st = _state()
    hist = replace(
        st,
        feed_kind="history",
        extra={"labels": [], "show_manual": True, "show_predicted": False, "history_mode": True},
    )
    w = KLineColumnWidget("5m")
    w.resize(900, 700)
    w.set_state(st)
    w.show()
    QApplication.processEvents()
    # 非历史模式不显示滑动窗口
    assert hasattr(w, "plot_window")
    assert not w._window_visible
    assert not w.plot_window.isVisible()
    # 进入历史模式后显示，位于 5 分钟主图与换手率之间
    w.set_state(hist)
    QApplication.processEvents()
    assert w._window_visible
    assert w.plot_window.isVisible()
    assert w._window_row < w._turn_row < w._dmi_row
    # 总览视图内有 K 线缩略图和代表当前可见区间的箱体
    assert len(w.plot_window.items) == 2
    assert w.thumbnail_item in w.plot_window.items
    assert w.window_box_item in w.plot_window.items
    assert w.thumbnail_item._n == len(hist.five_df)
    assert not w.thumbnail_item.boundingRect().isEmpty()
    xr = w.main_vb.viewRange()[0]
    bx0, bx1 = w.window_box_item.window_range()
    assert bx0 == pytest.approx(max(-0.8, xr[0]), abs=1e-3)
    assert bx1 == pytest.approx(min(w._n - 1 + 4.0, xr[1]), abs=1e-3)
    # 拖动箱体向右：主图可见窗口同步右移，箱体同步更新
    w._on_window_dragged(10.0)
    xr2 = w.main_vb.viewRange()[0]
    assert xr2[0] == pytest.approx(xr[0] + 10.0, abs=1e-3)
    assert xr2[1] == pytest.approx(xr[1] + 10.0, abs=1e-3)
    bx0, bx1 = w.window_box_item.window_range()
    assert bx0 == pytest.approx(xr2[0], abs=1e-3)
    assert bx1 == pytest.approx(xr2[1], abs=1e-3)
    # 点击总览条：以点击位置为中心显示
    w._on_window_clicked(80.0)
    xr3 = w.main_vb.viewRange()[0]
    assert (xr3[0] + xr3[1]) / 2.0 == pytest.approx(80.0, abs=1e-2)
    # 日线视图不增加滑动窗口条
    wd = KLineColumnWidget("daily")
    assert not hasattr(wd, "plot_window")
    w.close()
    wd.close()


def test_clear_markers_button_clears_labels(tmp_path, monkeypatch):
    _app()
    from autoxd.live_infer.core.controller import AppController
    from autoxd.live_infer.core.data_service import DataService
    from autoxd.live_infer.core.labels import LabelRecord, LabelStore
    from autoxd.live_infer.core.local_kline_store import LocalKlineStore
    from PyQt6.QtWidgets import QMessageBox
    from dataclasses import replace

    st = _state()
    ds = DataService(local_store=LocalKlineStore(tmp_path / "kline.db", whitelist=("002436",)))
    ls = LabelStore(tmp_path / "labels.db")
    ctrl = AppController(data_service=ds, label_store=ls)
    win = MainWindow(controller=ctrl, default_code="002436")
    try:
        ls.add_label(LabelRecord(
            code="002436", market=0, period="5m", bar_time=str(st.five_df.index[40]),
            side="buy", click_price=10.0, session_mode="history",
        ))
        ctrl._code = st.code
        ctrl._reload_labels()
        win.show()
        st_labels = replace(st, extra={"labels": ctrl._labels, "show_manual": True, "show_predicted": False})
        win._on_state_updated(st_labels)
        QApplication.processEvents()
        assert win.toolbar.btn_clear.text() == "清空标记"
        assert win.toolbar.lbl_label_stats.text() == "买点 1 | 卖点 0 | 总数 1"
        assert len(win.right_column._manual_points) == 1
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
        win.toolbar.btn_clear.click()
        QApplication.processEvents()
        assert ctrl.label_count == 0
        assert ls.count("002436") == 0
        assert win.right_column._manual_points == []
        assert win.toolbar.lbl_label_stats.text() == "买点 0 | 卖点 0 | 总数 0"
    finally:
        win.close()
        QApplication.processEvents()


def test_watchlist_and_pattern_ui_controls(tmp_path, monkeypatch):
    _app()
    from dataclasses import replace
    from autoxd.live_infer import config
    from autoxd.live_infer.core.controller import AppController
    from autoxd.live_infer.core.data_service import DataService
    from autoxd.live_infer.core.labels import LabelStore
    from autoxd.live_infer.core.local_kline_store import LocalKlineStore
    from autoxd.live_infer.core.models import Signal
    from autoxd.live_infer.core.watchlist import load_watchlist

    items = load_watchlist()
    assert len(items) >= 20
    assert len({x["sector"] for x in items}) == len(items)
    assert items[0]["code"] == "002436"

    monkeypatch.setattr(config, "PATTERN_MODEL_PATH", tmp_path / "pattern_model.pkl")
    ds = DataService(local_store=LocalKlineStore(tmp_path / "kline.db", whitelist=("002436", "000001")))
    ls = LabelStore(tmp_path / "labels.db")
    wl = [
        {"code": "002436", "name": "兴森科技", "sector": "电子"},
        {"code": "000001", "name": "平安银行", "sector": "银行"},
    ]
    ctrl = AppController(data_service=ds, label_store=ls, watchlist=wl)
    win = MainWindow(controller=ctrl, default_code="002436")
    try:
        st = _state()
        ctrl._code = "002436"
        win.show()
        win._on_state_updated(st)
        QApplication.processEvents()
        assert win.toolbar.btn_train.text() == "训练形态"
        assert win.toolbar.btn_next_stock.text() == "下一只"
        assert "1/2" in win.toolbar.lbl_watchlist.text()
        assert "电子" in win.toolbar.lbl_watchlist.text()
        assert ctrl.next_watchlist_code() == "000001"
        ctrl._code = "000001"
        assert "2/2" in ctrl.watchlist_label()
        assert ctrl.next_watchlist_code() is None
        # 形态信号通知到顶栏
        sig = Signal(code="002436", bar_time=st.five_df.index[-1], side="buy",
                     source="pattern_model", price=10.0, confidence=0.9)
        win._on_pattern_signal(sig)
        assert "形态信号" in win.header.lbl_signal.text()
        assert "买点" in win.header.lbl_signal.text()
    finally:
        win.close()
        QApplication.processEvents()


def test_controller_train_and_pattern_alert(tmp_path, monkeypatch):
    _app()
    import numpy as np
    import pandas as pd
    from autoxd.live_infer import config
    from autoxd.live_infer.core import indicators
    from autoxd.live_infer.core.controller import AppController
    from autoxd.live_infer.core.data_service import DataService
    from autoxd.live_infer.core.labels import LabelRecord, LabelStore
    from autoxd.live_infer.core.local_kline_store import LocalKlineStore

    monkeypatch.setattr(config, "PATTERN_MODEL_PATH", tmp_path / "pattern_model.pkl")
    n = 140
    idx = pd.date_range("2026-12-01 09:35", periods=n, freq="5min")
    t = np.arange(n, dtype=float)
    close = 10.0 + np.sin(t / 5.0) * 0.4 + t * 0.005
    df = pd.DataFrame({
        "open": close - 0.02, "high": close + 0.08, "low": close - 0.08,
        "close": close, "volume": np.full(n, 1000.0), "amount": np.full(n, 30000.0),
    }, index=idx)
    local = LocalKlineStore(tmp_path / "kline.db", whitelist=("002436",))
    local.upsert_bars("002436", df)
    ls = LabelStore(tmp_path / "labels.db")
    ind = indicators.compute_five_indicators(df, 1e9)
    buy_idx, sell_idx = 60, 100
    for i, side in ((buy_idx, "buy"), (buy_idx + 1, "buy"), (sell_idx, "sell"), (sell_idx + 1, "sell")):
        ls.add_label(LabelRecord(
            code="002436", market=0, period="5m", bar_time=str(df.index[i]),
            side=side, click_price=float(close[i]), session_mode="history",
        ))
    ds = DataService(local_store=local)
    ctrl = AppController(data_service=ds, label_store=ls, watchlist=[])
    try:
        stats = ctrl.train_pattern_model()
        assert stats is not None and stats["buy_labels"] == 2 and stats["sell_labels"] == 2
        alerts = []
        ctrl.pattern_signal.connect(lambda s: alerts.append(s))
        sig1 = ctrl._check_pattern_alert("002436", df, ind, buy_idx)
        assert sig1 is not None and sig1.side == "buy"
        assert len(alerts) == 1
        # 同一根重复刷新不重复通知
        assert ctrl._check_pattern_alert("002436", df, ind, buy_idx) is None
        assert len(alerts) == 1
    finally:
        ctrl.shutdown()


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
    assert not win.windowIcon().isNull()
    # Play 默认起始时间应为数据源最早一根 5 分钟 K 线
    st = _state()
    assert pd.Timestamp(win.toolbar.start_edit.dateTime().toPyDateTime()) == st.five_df.index[0]
    # 不启动网络，直接关闭并确保无异常
    win.close()
    QApplication.processEvents()
