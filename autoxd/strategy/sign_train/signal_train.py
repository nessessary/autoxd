#coding:utf8
"""买卖信号监督训练
特征: 5分钟级(斜率/布林/ADX/波动, 同shape_distill思路) + 日K级(用已完成日, 无未来函数)
标签: 未来H根5分钟的收益率 ret = c[t+H]/c[t]-1
  ret >= +COST_TH -> buy(2); ret <= -COST_TH -> sell(0); 其余 hold(1)
数据: mysql kline5min 深历史(约2015~2022), 按时间切分训练/验证并留出标签窗口(embargo)
运行: python autoxd/live/signal_train.py [样本股票数, 默认10] [codes...]
产物: signal_model.pkl, predict_signal(df_five, df_day=None) 供实盘调用
"""
import os
import sys
import pickle
import numpy as np
import pandas as pd

from autoxd import stock, agl
from autoxd import mysql

g_here = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.path.join(g_here, 'signal_model.pkl')

H = 24              # 标签前瞻根数(5分钟*24 = 2个交易小时)
COST_TH = 0.005     # 标签阈值(往返成本之上, 太小则hold类过少)
WARM = 60           # 指标预热根数
N_CODES = 10        # 默认样本股票数

# buy=2, hold=1, sell=0
LABEL_NAMES = ['sell', 'hold', 'buy']
FEATURE_NAMES = [
    # 5分钟级
    'slope_all', 'slope_40', 'slope_20',
    'band_pos', 'band_pos_mean',
    'boll_w_last', 'boll_w_slope',
    'adx_last', 'adx_slope',
    'close_pos_in_range', 'chg_40', 'volatility_20', 'vol_ratio',
    # 日K级(已完成日 + 当日开盘)
    'day_ret_1', 'day_ret_5', 'day_ret_20',
    'day_band_pos', 'day_adx', 'day_slope20', 'day_ma20_rel',
    'gap_pct', 'day_range_pos',
]


def rolling_slope(y, w):
    """滚动线性回归斜率(归一化), 全向量化"""
    y = np.asarray(y, dtype=float)
    y = np.nan_to_num(y, nan=0.)
    if len(y) < w:
        return np.zeros(len(y))
    windows = np.lib.stride_tricks.sliding_window_view(y, w)
    idx = np.arange(w)
    denom = w * (idx ** 2).sum() - idx.sum() ** 2
    num = w * (windows * idx).sum(1) - idx.sum() * windows.sum(1)
    mean = pd.Series(np.abs(y)).rolling(w).mean().shift(1).fillna(1.).values
    mean = np.where(mean < 1e-9, 1., mean)
    out = np.full(len(y), np.nan)
    out[w - 1:] = num / (denom * mean[w - 1:])
    return out


def filter_close_arr(h, l, middle):
    middle = np.asarray(middle, dtype=float)
    with np.errstate(invalid='ignore'):
        return np.where(h > middle, h, l)


def resample_day(df):
    """5分钟 -> 日K(用于日线特征, 只用已完成日)"""
    g = df.resample('1D')
    d = pd.DataFrame({
        'o': g['o'].first(), 'h': g['h'].max(),
        'l': g['l'].min(), 'c': g['c'].last(), 'v': g['v'].sum()})
    return d.dropna(subset=['c'])


def day_context(d):
    """日线级特征, return: dates(list), feat(np: len(d) x 8)"""
    c = d['c'].values
    o = d['o'].values
    h = d['h'].values
    l = d['l'].values
    upper, middle, lower = stock.TDX_BOLL(c)
    # 带内位置: 0=下轨, 1=上轨
    band_pos = (c - lower) / np.maximum(upper - lower, 1e-9)
    adx = np.asarray(stock.ADX(h, l, c), dtype=float)
    ma20 = pd.Series(c).rolling(20).mean().values
    ret1 = pd.Series(c).pct_change().values
    ret5 = pd.Series(c).pct_change(5).values
    ret20 = pd.Series(c).pct_change(20).values
    slope20 = rolling_slope(c, 20)
    rng = np.maximum(h - l, 1e-9)
    day_range_pos = (c - l) / rng
    feat = np.vstack([
        np.nan_to_num(ret1), np.nan_to_num(ret5), np.nan_to_num(ret20),
        np.nan_to_num(band_pos, nan=0.), np.nan_to_num(adx, nan=0.),
        np.nan_to_num(slope20),
        np.nan_to_num(c / np.where(np.abs(ma20) < 1e-9, 1e-9, ma20) - 1),
        np.nan_to_num(day_range_pos),
    ]).T
    dates = [ts.date() for ts in d.index]
    return dates, feat, o, c


def five_context(df):
    """5分钟级全序列指标"""
    o = df['o'].values.astype(float)
    h = df['h'].values.astype(float)
    l = df['l'].values.astype(float)
    c = df['c'].values.astype(float)
    v = df['v'].values.astype(float)
    upper, middle, lower = stock.TDX_BOLL(c)
    middle = agl.arrary_fillna(middle)
    fc = filter_close_arr(h, l, middle)
    boll_w = (upper - lower) / np.where(np.abs(middle) < 1e-9, 1e-9, middle)
    adx = np.asarray(stock.ADX(h, l, c), dtype=float)
    band_pos = (c - lower) / np.maximum(upper - lower, 1e-9)
    vol_ma = pd.Series(v).rolling(40).mean().values
    volat = pd.Series(c).pct_change().rolling(20).std().values
    return dict(o=o, h=h, l=l, c=c, v=v, upper=upper, middle=middle,
                lower=lower, fc=fc, boll_w=boll_w, adx=adx, band_pos=band_pos,
                vol_ma=vol_ma, volat=volat)


def make_samples(code, df, label_fn=None, df_day=None):
    """一只股票的全部样本
    label_fn: 可选, 自定义标签函数 label_fn(t, arrays) -> 标签(标量或向量);
    缺省用未来收益三分类
    df_day: 可选, 真实日K df(ohlc, >=50根); 缺省从df_five重采样,
            重采样需要足够深的5分钟数据, 实盘传真实日K
    return: timestamps(list), X(np), y(np), fwd_ret(np)"""
    df = df[df['c'] > 0]
    df = df[df.index.notna()]       # mysql里存在空kline_time的脏行
    if len(df) < WARM + H + 50:
        return [], np.empty((0, 0)), np.empty(0), np.empty(0)
    ctx = five_context(df)
    if df_day is not None:
        d = df_day[df_day['c'] > 0]
        d = d[d.index.notna()]
    else:
        d = resample_day(df)
    if len(d) < 45:
        # 日K特征(布林20+MA20+ret20预热)需要至少45个交易日
        print('%s: day bars %d < 45, skip' % (code, len(d)))
        return [], np.empty((0, 0)), np.empty(0), np.empty(0)
    d_dates, d_feat, d_open, d_close = day_context(d)
    o, h, l, c, v = ctx['o'], ctx['h'], ctx['l'], ctx['c'], ctx['v']
    fc, boll_w, adx = ctx['fc'], ctx['boll_w'], ctx['adx']
    band_pos = ctx['band_pos']
    lower = ctx['lower']
    middle = ctx['middle']

    sl_all = rolling_slope(fc, 40)
    sl_40 = rolling_slope(fc, 40)
    sl_20 = rolling_slope(fc, 20)
    bws = rolling_slope(boll_w, 40)
    ads = rolling_slope(adx, 40)
    bp_mean = pd.Series(np.nan_to_num(band_pos, nan=0.)).rolling(40).mean().values
    chg40 = pd.Series(c).pct_change(40).values
    volat = np.nan_to_num(ctx['volat'], nan=0.)
    vol_ratio = v / np.where(np.abs(ctx['vol_ma']) < 1e-9, 1e-9, ctx['vol_ma'])

    rng = pd.Series(h).rolling(40).max().values - \
        pd.Series(l).rolling(40).min().values
    close_pos = (c - pd.Series(l).rolling(40).min().values) / \
        np.where(np.abs(rng) < 1e-9, 1e-9, rng)

    fwd_ret = np.full(len(c), np.nan)
    fwd_ret[:-H] = c[H:] / c[:-H] - 1
    # 跨除权/停牌巨幅跳空(±21%涨跌停外)的窗口作废, 否则统计被假跌幅污染
    jumps = np.abs(c[1:] / np.where(np.abs(c[:-1]) < 1e-9, 1e-9, c[:-1]) - 1)
    gap_idx = np.where(jumps > 0.21)[0] + 1
    for g in gap_idx:
        fwd_ret[max(g - H, 0):g] = np.nan

    n = len(c)
    day_dates = np.array(d_dates, dtype='datetime64[D]')
    bar_dates = df.index.date
    arrays = dict(boll_w=boll_w, band_pos=band_pos, middle=middle,
                  lower=lower, sl_all=sl_all, sl_20=sl_20, c=c, o=o,
                  h=h, dt=df.index)
    keep_ts, keep_X, keep_y, keep_ret = [], [], [], []
    for t in range(WARM, n - H):
        dt = np.datetime64(bar_dates[t])
        di = np.searchsorted(day_dates, dt, side='left') - 1  # 已完成日
        if di < 25 or np.isnan(fwd_ret[t]) or np.isnan(sl_all[t]):
            continue
        keep_X.append([
            sl_all[t], sl_40[t], sl_20[t],
            band_pos[t], bp_mean[t],
            boll_w[t], bws[t],
            adx[t], ads[t],
            close_pos[t], chg40[t], volat[t], vol_ratio[t],
            d_feat[di][0], d_feat[di][1], d_feat[di][2],
            d_feat[di][3], d_feat[di][4], d_feat[di][5], d_feat[di][6],
            (o[t] / d_close[di] - 1) if d_close[di] != 0 else 0.,
            d_feat[di][7],
        ])
        keep_ts.append(df.index[t])
        if label_fn is None:
            keep_y.append(2 if fwd_ret[t] >= COST_TH else
                          (0 if fwd_ret[t] <= -COST_TH else 1))
        else:
            keep_y.append(label_fn(t, arrays))
        keep_ret.append(fwd_ret[t])
    return (keep_ts, np.array(keep_X, dtype=np.float32),
            np.array(keep_y), np.array(keep_ret))


def load_codes(n_codes, codes=None):
    """取mysql中数据最多的n只(或指定codes)"""
    if codes:
        return codes
    import MySQLdb
    con = MySQLdb.connect(host='localhost', user='root', passwd='gochina',
                          db='stock', charset='gb2312')
    cur = con.cursor()
    cur.execute("select stock_code from kline5min group by stock_code "
                "order by count(*) desc limit %d" % int(n_codes))
    rows = cur.fetchall()
    con.close()
    return [r[0] for r in rows]


VOL_CSV = os.path.join(g_here, 'volatile_codes.csv')


def select_volatile_codes(n_codes, sample=300, min_bars=5000):
    """按实测日波动率选股(高波动=新能源/科技类), 排序缓存到volatile_codes.csv
    先按数据量取sample只候选, 逐只计算日收益率标准差, 取最大的n只"""
    if os.path.exists(VOL_CSV):
        dfv = pd.read_csv(VOL_CSV, dtype={'code': str})
        return dfv['code'].head(n_codes).tolist()
    import random
    candidates = load_codes(sample)
    random.shuffle(candidates)
    rows = []
    for i, code in enumerate(candidates):
        try:
            df = mysql.getFiveHisdat(code)
        except Exception:
            continue
        df = df[df['c'] > 0]
        if len(df) < min_bars:
            continue
        d = df['c'].resample('1D').last().dropna()
        if len(d) < 200:
            continue
        # 截断到涨跌停范围, 滤掉除权缺口(不复权数据)的假波动
        vol = float(d.pct_change().clip(-0.21, 0.21).std() * 100)
        rows.append((code, vol, len(df)))
        if (i + 1) % 20 == 0:
            print('vol scan %d/%d' % (i + 1, len(candidates)))
    dfv = pd.DataFrame(rows, columns=['code', 'vol_pct', 'bars'])
    dfv = dfv.sort_values('vol_pct', ascending=False).reset_index(drop=True)
    dfv.to_csv(VOL_CSV, index=False, encoding='utf8')
    print('vol ranking saved:', VOL_CSV)
    print(dfv.head(15).to_string())
    return dfv['code'].head(n_codes).tolist()


def build_dataset(n_codes, codes=None):
    Xs, ys, rets, tss = [], [], [], []
    for code in load_codes(n_codes, codes):
        try:
            df = mysql.getFiveHisdat(code)
        except Exception as e:
            print('load %s failed: %s' % (code, e))
            continue
        ts, X, y, ret = make_samples(code, df)
        if len(y) == 0:
            continue
        Xs.append(X)
        ys.append(y)
        rets.append(ret)
        tss.extend(ts)
        print('%s: %d samples' % (code, len(y)))
    if not Xs:
        raise RuntimeError('no data')
    return (np.vstack(Xs), np.concatenate(ys), np.concatenate(rets),
            pd.DatetimeIndex(tss))


def train(n_codes=N_CODES, codes=None):
    X, y, ret, ts = build_dataset(n_codes, codes)
    # ts按code拼接非全局有序, 先排序再取分位点
    ts_sorted = ts.sort_values()
    split = ts_sorted[int(len(ts_sorted) * 0.8)]
    tr, va = ts < split, ts >= split
    print('train/val: %d/%d, split at %s (buy%%=%.3f sell%%=%.3f)' % (
        tr.sum(), va.sum(), split, (y == 2).mean(), (y == 0).mean()))

    from sklearn.ensemble import GradientBoostingClassifier
    from sklearn.metrics import classification_report
    clf = GradientBoostingClassifier(n_estimators=150, learning_rate=0.1,
                                     max_depth=3, random_state=1)
    # 类别均衡权重
    w = np.where(y == 2, 1 / max((y == 2).mean(), 1e-9),
                 np.where(y == 0, 1 / max((y == 0).mean(), 1e-9),
                          1 / max((y == 1).mean(), 1e-9)))
    w = w / w.mean()
    clf.fit(X[tr], y[tr], sample_weight=w[tr])
    proba = clf.predict_proba(X[va])
    pred = proba.argmax(1)
    print(classification_report(y[va], pred, target_names=LABEL_NAMES,
                                digits=3))
    # 资金视角: 按预测类别看平均未来收益(验证段)
    for k, name in enumerate(LABEL_NAMES):
        m = pred == k
        if m.any():
            print('pred %-4s: n=%6d, mean_fwd_ret=%+.4f%%' % (
                name, m.sum(), ret[va][m].mean() * 100))
    print('base mean_fwd_ret=%+.4f%%' % (ret[va].mean() * 100))
    # 高置信子集
    for k, th in ((2, 0.5), (0, 0.5)):
        m = proba[:, k] >= th
        if m.any():
            print('pred %-4s prob>=%.1f: n=%5d, mean_fwd_ret=%+.4f%%' % (
                LABEL_NAMES[k], th, m.sum(), ret[va][m].mean() * 100))
    with open(MODEL_PATH, 'wb') as f:
        pickle.dump({'model': clf, 'feature_names': FEATURE_NAMES,
                     'H': H, 'cost_th': COST_TH}, f)
    print('model saved:', MODEL_PATH)
    return clf


g_model = None
def predict_signal(df_five, df_day=None):
    """实盘调用: 返回 ('buy'/'sell'/'hold', {'buy':p,'hold':p,'sell':p})
    df_five: 含o,h,l,c,v的5分钟df(>=WARM根); df_day: 日K df(可选, 缺省从df_five重采样)
    """
    global g_model
    if g_model is None:
        if not os.path.exists(MODEL_PATH):
            return None
        with open(MODEL_PATH, 'rb') as f:
            g_model = pickle.load(f)
    if len(df_five) < WARM:
        return None
    ts, X, y, ret = make_samples('live', df_five.tail(300))
    if len(y) == 0:
        return None
    proba = g_model['model'].predict_proba(X[-1:])
    k = int(proba[0].argmax())
    probs = {LABEL_NAMES[i]: float(proba[0][i])
             for i in range(len(LABEL_NAMES))}
    return LABEL_NAMES[k], probs


if __name__ == '__main__':
    args = sys.argv[1:]
    n = int(args[0]) if args and args[0].isdigit() else N_CODES
    codes = args[1:] if args and args[0].isdigit() else (args or None)
    train(n, codes)
