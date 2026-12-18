# coding: utf-8
import numpy as np
import pandas as pd

from autoxd.live_infer.core import indicators
from autoxd.live_infer.core.labels import LabelRecord, LabelStore
from autoxd.live_infer.core.local_kline_store import LocalKlineStore
from autoxd.live_infer.core.pattern_model import (
    PatternMatcher,
    extract_pattern_vector,
    pattern_feature_dim,
    train_pattern_model,
)


def _bars(n=120):
    idx = pd.date_range("2026-12-01 09:35", periods=n, freq="5min")
    t = np.arange(n, dtype=float)
    close = 10.0 + np.sin(t / 5.0) * 0.4 + t * 0.005
    return pd.DataFrame(
        {
            "open": close - 0.02,
            "high": close + 0.08,
            "low": close - 0.08,
            "close": close,
            "volume": np.full(n, 1000.0),
            "amount": np.full(n, 30000.0),
        },
        index=idx,
    )


def test_pattern_features_are_causal_and_scaled_by_boll():
    df = _bars()
    ind = indicators.compute_five_indicators(df, 1e9)
    idx = 60
    v1 = extract_pattern_vector(df, ind, idx, window=10)
    assert v1 is not None
    assert v1.shape == (pattern_feature_dim(10),)
    # 修改 idx 之后的未来数据不应影响当前形态向量
    df2 = df.copy()
    df2.iloc[idx + 1:] = df2.iloc[idx + 1:] * 1.5
    ind2 = indicators.compute_five_indicators(df2, 1e9)
    v2 = extract_pattern_vector(df2, ind2, idx, window=10)
    np.testing.assert_allclose(v1, v2, rtol=1e-9, atol=1e-9)
    # 前面数据不足返回 None
    assert extract_pattern_vector(df, ind, 2, window=10) is None


def test_train_and_match_pattern_templates(tmp_path):
    df = _bars(140)
    local = LocalKlineStore(tmp_path / "kline.db", whitelist=("002436",))
    local.upsert_bars("002436", df)
    store = LabelStore(tmp_path / "labels.db")
    try:
        # 选择有效向量位置构造买卖标注
        ind = indicators.compute_five_indicators(df, 1e9)
        valid = [i for i in range(25, len(df) - 2) if extract_pattern_vector(df, ind, i, 8) is not None]
        buy_idx = valid[5]
        sell_idx = valid[25]
        buy_idx2 = buy_idx + 1
        sell_idx2 = sell_idx + 1
        for idx, side in ((buy_idx, "buy"), (sell_idx, "sell"), (buy_idx2, "buy"), (sell_idx2, "sell")):
            store.add_label(LabelRecord(
                code="002436", market=0, period="5m",
                bar_time=str(df.index[idx]), side=side, click_price=float(df["close"].iloc[idx]),
                session_mode="history",
            ))
        model_path = tmp_path / "pattern_model.pkl"
        stats = train_pattern_model(
            model_path=model_path,
            local_store=local,
            label_store=store,
            window=8,
        )
        assert stats["buy_labels"] == 2
        assert stats["sell_labels"] == 2
        assert stats["negatives"] > 50
        assert model_path.is_file()
        matcher = PatternMatcher.from_file(model_path)
        assert matcher is not None and matcher.ready
        sig_buy = matcher.predict_at("002436", df, ind, buy_idx)
        assert sig_buy is not None and sig_buy.side == "buy"
        sig_sell = matcher.predict_at("002436", df, ind, sell_idx)
        assert sig_sell is not None and sig_sell.side == "sell"
    finally:
        store.close()
        local.close()
