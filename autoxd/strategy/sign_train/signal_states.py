#coding:utf8
"""买点信号识别训练(日内两阶段状态机版)

定义(与用户对齐, 见同目录 买点信号定义.txt):
  sign1(先出现): 当日自高点下跌>=DROP_MIN(2.5%) + close位于下轨与中轨之间、
                 离下轨至少一半(bp∈[0.25,0.5)) + close收敛走平
  sign2(后出现, 同一天): close接近中轨(bp∈[0.35,0.5)) + 中轨走平
  买点 = 同一天内先出现sign1、随后出现sign2
  只做买点, 不做卖点。

数据/特征复用signal_train, 时间8:2切分。
运行: python autoxd/strategy/sign_train/signal_states.py [股票数]
产物: signal_states.pkl, predict_states(df_five, df_day)供实盘调用
"""
import os
import sys
import pickle
import numpy as np
import pandas as pd

from autoxd.strategy.sign_train import signal_train as st

g_here = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.path.join(g_here, 'signal_states.pkl')

# ---- 规则阈值(可调) ----
DROP_MIN = 0.025     # sign1: 当日自高点下跌至少2.5%
PIERCE_TH = 0.0      # sign1: 当日价格曾跌破下轨(bp日内最低<0, 深坑判据)
SIGN1_LO = 0.25      # sign1: bp下限=下轨与中轨距离的一半
SIGN1_HI = 0.50      # sign1: bp上限(中轨)
SIGN2_LO = 0.35      # sign2: bp下限(接近中轨)
FLAT_WIN = 10        # sign2: close在水平范围内维持的根数
FLAT_RANGE = 0.012   # sign2: 水平范围宽度(近FLAT_WIN根max-min)/均价
                     # (高波动股日振幅5%+, 50分钟横盘1.2%已算水平)
MID_FLAT = 0.0002    # sign2: 中轨走平或轻微向下(斜率<=此值; 正斜率=涨过一波, 排除)
LOWER_STEEP = 0.0015  # sign1: 下轨陡峭下探(20根斜率<=-此值; -0.003~-0.007
                      #       为12-02/3-16实测陡跌段, 阴跌段约-0.001)
MID_DOWN = 0.0       # sign1: 中轨向下(20根斜率<=0)

STATE_NAMES = ['sign1', 'sign2']


def make_state_label_fn():
    """生成label_fn: return np.array([sign1, sign2])
    首次调用时预计算日内状态并缓存(label_fn按bar调用):
    - 当日累计高点(日内cummax, 无未来函数: 只用截至当根的high)
    - sign1: 日内大跌 + 开口大 + close在中下位置 + 带发散 + 下轨陡下 + 中轨向下
    - sign2: 同日先sign1后(走平+近中轨+中轨平/下行+未穿中轨), 即信号
    全部为严格规则判断, 无概率。"""
    cache = {}

    def label_fn(t, a):
        if 'sign1' not in cache:
            day = pd.Series(a['dt']).dt.date.values
            day_high = pd.Series(a['h']).groupby(day).cummax().values
            drop = (day_high - a['c']) / np.where(day_high > 0, day_high, 1e-9)
            bp = a['band_pos']
            spread = a['middle'] - a['lower']
            cache['drop'] = drop
            cache['diverging'] = st.rolling_slope(spread, 20) > 0
            cache['lower_down'] = st.rolling_slope(
                a['lower'], 20) <= -LOWER_STEEP
            cache['mid_down'] = st.rolling_slope(
                a['middle'], 20) <= MID_DOWN
            cache['mid_slope'] = st.rolling_slope(a['middle'], 20)
            cache['day'] = day
            # 当日破下轨深度(日内bp最小值, cummin到当根为止)
            cache['pierced'] = pd.Series(bp).groupby(day).cummin().values                 < PIERCE_TH
            # 走平: 近FLAT_WIN根close在一个水平范围内(max-min)/均价<=FLAT_RANGE
            cs = pd.Series(a['c'])
            hi = cs.rolling(FLAT_WIN).max()
            lo = cs.rolling(FLAT_WIN).min()
            avg = cs.rolling(FLAT_WIN).mean()
            cache['flat'] = ((hi - lo) / np.where(np.abs(avg) < 1e-9, 1e-9,
                                                  avg) <= FLAT_RANGE).values
        drop = cache['drop']
        bp = a['band_pos'][t]
        mid_slope = cache['mid_slope']
        # 中轨走平或轻微向下: 斜率<=MID_FLAT(0附近及以下)。
        # 正斜率(回升中)不算——那是已经涨过一波的中轨
        mid_slow = mid_slope[t] <= MID_FLAT
        if 'sign1_before' not in cache:
            # 数组形式预计算sign1, 再派生日内状态机的记忆
            s1_arr = (drop >= DROP_MIN) \
                & cache['pierced'] \
                & (a['band_pos'] >= SIGN1_LO) & (a['band_pos'] < SIGN1_HI) \
                & cache['diverging'] & cache['lower_down'] & cache['mid_down']
            day = cache['day']
            # 当日此前是否发生过sign1(严格早于当根)
            cache['sign1_before'] = pd.Series(
                s1_arr.astype(int)).groupby(day).cumsum().values \
                - s1_arr.astype(int)
            # 当日close是否曾站上中轨(严格早于当根, 穿轨即作废)
            c_mid = a['c'] < a['middle']
            cache['crossed_before'] = pd.Series(
                (~c_mid).astype(int)).groupby(day).cumsum().values \
                - (~c_mid).astype(int)
        s1_alive = (cache['sign1_before'][t] > 0) \
            and cache['crossed_before'][t] == 0
        # sign1(当根展示): 当日大跌 + 开口大 + close走回下轨与中轨之间
        #        (至少半程) + 带发散 + 下轨向下 (无走平要求——此时close还在动)
        sign1 = (drop[t] >= DROP_MIN) \
            & cache['pierced'][t] \
            & (bp >= SIGN1_LO) & (bp < SIGN1_HI) \
            & cache['diverging'][t] & cache['lower_down'][t] \
            & cache['mid_down'][t]
        # sign2: 当日有效sign1之后(close未穿中轨), close在水平范围维持
        #        FLAT_WIN根 + 接近中轨下方 + 中轨走平或轻微向下
        sign2 = s1_alive \
            and bool(cache['flat'][t]) \
            and SIGN2_LO <= bp < 0.5 and mid_slow
        return np.array([1. if sign1 else 0., 1. if sign2 else 0.])

    return label_fn


def make_state_samples(code, df, df_day=None):
    """规则标签版样本: y为 n x 2 的0/1矩阵([sign1, sign2])"""
    if len(df) < st.WARM + st.H + 50:
        return [], np.empty((0, 0)), np.empty((0, 2)), np.empty(0)
    ts, X, y, ret = st.make_samples(code, df, label_fn=make_state_label_fn(),
                                    df_day=df_day)
    return ts, X, y, ret


def train_states(n_codes=st.N_CODES, codes=None):
    if codes is None:
        # 默认按实测波动率选股(高波动=新能源/科技类), 不用低波动的银行股
        codes = st.select_volatile_codes(n_codes)
        print('volatile codes:', codes)
    Xs, ys, rets, tss = [], [], [], []
    for code in codes:
        try:
            df = st.mysql.getFiveHisdat(code)
        except Exception as e:
            print('load %s failed: %s' % (code, e))
            continue
        ts, X, y, ret = make_state_samples(code, df)
        if len(y) == 0:
            continue
        Xs.append(X)
        ys.append(y)
        rets.append(ret)
        tss.extend(ts)
        print('%s: %d samples, buy=%d' % (code, len(y), y[:, 0].sum()))
    if not Xs:
        raise RuntimeError('no data')
    X = np.vstack(Xs)
    y = np.vstack(ys)
    ret = np.concatenate(rets)
    ts = pd.DatetimeIndex(tss)
    ts_sorted = ts.sort_values()
    split = ts_sorted[int(len(ts_sorted) * 0.8)]
    tr, va = ts < split, ts >= split
    print('train/val: %d/%d, split at %s' % (tr.sum(), va.sum(), split))

    from sklearn.ensemble import GradientBoostingClassifier
    from sklearn.metrics import precision_recall_fscore_support
    models = []
    for k, name in enumerate(STATE_NAMES):
        yk = y[:, k]
        if yk.sum() < 100:
            print('%s: too few rule fires (%d), skip' % (name, yk.sum()))
            models.append(None)
            continue
        clf = GradientBoostingClassifier(n_estimators=100, learning_rate=0.1,
                                         max_depth=3, random_state=1)
        pos = yk.mean()
        w = np.where(yk == 1, 1 / max(pos, 1e-9), 1 / max(1 - pos, 1e-9))
        w = w / w.mean()
        clf.fit(X[tr], yk[tr], sample_weight=w[tr])
        pred = clf.predict(X[va]) > 0
        p, r, f, _ = precision_recall_fscore_support(
            yk[va], pred, average='binary', zero_division=0)
        rule_rate = yk[va].mean()
        fwd = ret[va][yk[va] == 1].mean() * 100 if yk[va].sum() else 0
        print('%-5s 规则触发率%.3f | 模型 P=%.3f R=%.3f F1=%.3f | '
              '信号后2h均值%+.3f%%' % (name, rule_rate, p, r, f, fwd))
        models.append(clf)
    with open(MODEL_PATH, 'wb') as f:
        pickle.dump({'models': models, 'feature_names': st.FEATURE_NAMES,
                     'state_names': STATE_NAMES}, f)
    print('model saved:', MODEL_PATH)
    return models


def rule_signal(df_five):
    """直接按规则计算最新bar是否为买点(与训练标签同源, 100%忠实定义)
    df_five: 含o,h,l,c,v的5分钟df(>=100根, 需覆盖当日此前走势以回查sign1)
    return: {'buy': (True, 1.0)} 或 {}
    """
    if len(df_five) < 100:
        return {}
    ctx = st.five_context(df_five)
    a = dict(boll_w=ctx['boll_w'], band_pos=ctx['band_pos'],
             middle=ctx['middle'], lower=ctx['lower'],
             sl_all=None, c=ctx['c'], o=ctx['o'], h=ctx['h'],
             dt=df_five.index)
    # sl_20在label_fn里只读不缓存, 用生成器补上
    a['sl_20'] = st.rolling_slope(ctx['fc'], 20)
    y = make_state_label_fn()(len(df_five) - 1, a)
    out = {}
    for k, name in enumerate(STATE_NAMES):
        if y[k] == 1:
            out[name] = (True, 1.0)
    return out


g_states = None
def predict_states(df_five, df_day=None):
    """实盘调用: return {name: (bool, prob)}, 仅返回触发的信号
    df_five: 含o,h,l,c,v的5分钟df(>=100根)
    df_day:  真实日K df(>=50根, 如tdx.getHisdat); 缺省则要求df_five足够深
             (约2500根)自行重采样, 否则日K特征不完整
    """
    global g_states
    if g_states is None:
        if not os.path.exists(MODEL_PATH):
            return {}
        with open(MODEL_PATH, 'rb') as f:
            g_states = pickle.load(f)
    if len(df_five) < 100:
        return {}
    if df_day is None and len(df_five) < 2500:
        return {}
    _, X, _, _ = st.make_samples('live', df_five.tail(150),
                                 df_day=df_day)
    if len(X) == 0:
        return {}
    out = {}
    for k, name in enumerate(g_states['state_names']):
        m = g_states['models'][k]
        if m is None:
            continue
        p = float(m.predict_proba(X[-1:])[0][1])
        if p >= 0.5:
            out[name] = (True, p)
    return out


if __name__ == '__main__':
    args = sys.argv[1:]
    n = int(args[0]) if args and args[0].isdigit() else st.N_CODES
    codes = args[1:] if args and args[0].isdigit() else (args or None)
    train_states(n, codes)
