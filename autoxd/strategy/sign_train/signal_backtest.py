#coding:utf8
"""买点信号回测可视化
在5分钟BOLL图上标记 signal_states 的买点(sign1→sign2日内状态机), 输出PNG
运行: python autoxd/strategy/sign_train/signal_backtest.py [code] [mysql|tdx] [显示根数]
"""
import os
import sys
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

from autoxd import stock, ui
from autoxd import mysql
from autoxd import warp_pytdx as tdx
from autoxd.strategy.sign_train import signal_train as st
from autoxd.strategy.sign_train import signal_states as ss

g_here = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(g_here, 'backtest_imgs')

# 两层标记: sign1空心橙(下跌+开口大+中下位+发散), sign2空心红(走平+近中轨)
MARKS = {
    'sign1': ('^', 'darkorange', 'sign1(跌2.5%+开口大+中下位+发散)', True),
    'sign2': ('^', 'red', 'sign2(走平+近中轨)', True),
}


def load_data(code, source):
    if source == 'mysql':
        df = mysql.getFiveHisdat(code)
        return df, None
    df = tdx.getFive(code, 800)
    df_day = tdx.getHisdat(code)
    return df, df_day


def backtest(code, source='mysql', n_show=1500, start=None, end=None):
    """return: png路径, 统计dict"""
    df, df_day = load_data(code, source)
    df = df[df['c'] > 0]
    df = df[df.index.notna()]
    if start is not None:
        df = df[df.index >= pd.Timestamp(start)]
    if end is not None:
        df = df[df.index <= pd.Timestamp(end)]
    ts, X, y, ret = ss.make_state_samples(code, df, df_day=df_day)
    if len(X) == 0:
        raise RuntimeError('no samples for %s' % code)
    ts = pd.DatetimeIndex(ts)

    # 标记规则信号本身(用户定义), 模型在实盘负责捕捉
    show_ts = ts[-n_show:]
    show_ret = ret[-n_show:]
    fires = y[-n_show:] == 1

    # 画图
    os.makedirs(OUT_DIR, exist_ok=True)
    fig, (ax_day, ax_five) = plt.subplots(
        2, 1, figsize=(16, 8), gridspec_kw={'height_ratios': [1, 1.4]})
    fig.subplots_adjust(left=0.05, right=0.98, top=0.93,
                        bottom=0.06, hspace=0.10)

    font = ui.getFont()
    src_txt = 'mysql' if df_day is None else 'tdx实时'
    title = '%s %s [%s] %s ~ %s' % (
        code, stock.GetCodeName(code), src_txt,
        show_ts[0].strftime('%Y-%m-%d'), show_ts[-1].strftime('%Y-%m-%d %H:%M'))
    ax_day.set_title(title + '   (信号概率>=0.5触发)', fontproperties=font,
                     fontsize=12)

    # 日K(有df_day时)
    if df_day is not None:
        dshow = df_day.tail(120)
        draw_candles(ax_day, dshow)
    ax_day.grid(True, linewidth=0.3)

    # 5分钟 close+BOLL, 取显示窗口对应的df切片
    dfc = df
    pos0 = dfc.index.searchsorted(show_ts[0])
    pos1 = dfc.index.searchsorted(show_ts[-1], side='right')
    show = dfc.iloc[max(pos0 - 60, 0):pos1 + 1]
    upper, middle, lower = stock.TDX_BOLL(show['c'].values)
    x = np.arange(len(show))
    ax_five.plot(x, show['c'].values, color='k', linewidth=1.0, label='close')
    ax_five.plot(x, upper, color='orange', linewidth=0.7)
    ax_five.plot(x, middle, color='g', linewidth=0.7)
    ax_five.plot(x, lower, color='r', linewidth=0.7)

    stats = {}
    for k, name in enumerate(ss.STATE_NAMES):
        mk, clr, label, hollow = MARKS[name]
        idxs = np.where(fires[:, k])[0]
        stats[name] = dict(n=len(idxs), fwd=0.)
        if len(idxs) == 0:
            continue
        xs, ys = [], []
        for i in idxs:
            p = dfc.index.searchsorted(show_ts[i])
            if p >= len(dfc):
                continue
            xs.append(p - (max(pos0 - 60, 0)))
            ys.append(dfc['c'].values[p])
        if hollow:
            ax_five.scatter(xs, ys, marker=mk, s=62, facecolors='none',
                            edgecolors=clr, linewidths=1.6, label=label,
                            zorder=5, alpha=0.9)
        else:
            ax_five.scatter(xs, ys, marker=mk, c=clr, s=42, label=label,
                            zorder=5, alpha=0.85)
        stats[name]['fwd'] = float(show_ret[idxs].mean() * 100)
    if any(v['n'] for v in stats.values()):
        ax_five.legend(prop=_font(9), loc='upper left')
    _date_ticks(ax_five, show)
    ax_five.grid(True, linewidth=0.3)

    png = os.path.join(OUT_DIR, '%s_%s_%s.png' % (
        code, source, show_ts[0].strftime('%Y%m%d')))
    fig.savefig(png, dpi=110)
    plt.close(fig)
    return png, stats


def pickle_load():
    import pickle
    with open(ss.MODEL_PATH, 'rb') as f:
        return pickle.load(f)


def _font(size):
    f = ui.getFont()
    f.set_size(size)
    return f


def draw_candles(ax, df):
    o, c = df['o'].values, df['c'].values
    h, l = df['h'].values, df['l'].values
    x = np.arange(len(df))
    colors = np.where(c >= o, 'r', 'g')
    ax.vlines(x, l, h, color=colors, linewidth=0.7)
    body = np.maximum(np.abs(c - o), (h.max() - l.min()) * 1e-4)
    ax.bar(x, body, bottom=np.minimum(o, c), color=colors,
           width=0.7, linewidth=0)


def _date_ticks(ax, df, n=8):
    step = max(len(df) // n, 1)
    idx = list(range(0, len(df), step))
    ax.set_xticks(idx)
    labels = []
    for i in idx:
        t = df.index[i]
        labels.append(t.strftime('%m-%d %H:%M'))
    ax.set_xticklabels(labels, fontsize=8)


if __name__ == '__main__':
    code = sys.argv[1] if len(sys.argv) > 1 else '000001'
    source = sys.argv[2] if len(sys.argv) > 2 else 'mysql'
    n_show = int(sys.argv[3]) if len(sys.argv) > 3 else 1500
    png, stats = backtest(code, source, n_show)
    print('saved:', png)
    for name, v in stats.items():
        print('  %-9s fires=%4d  信号后2h均值=%+.3f%%' % (name, v['n'], v['fwd']))
