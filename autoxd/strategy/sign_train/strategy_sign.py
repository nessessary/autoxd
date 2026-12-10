#coding:utf8
"""sign信号回测: 自跑回测循环(不用autoxd回测框架), pypublish发布报告
对每个code: 按日滑窗逐bar跑严格规则(无概率), 复用signal_backtest的PNG大图
(日K+5分钟BOLL+sign标记), 每个sign1/sign2状态沿另出局部放大图,
全部经pypublish发布为一个html报告(图片+事件日志)。

运行:
  python -m autoxd.strategy.sign_train.strategy_sign 300274 [300078 ...]
或:
  from autoxd.strategy.sign_train.strategy_sign import Run
  Run(['300274'], start_day='2022-01-05', end_day='2022-04-12')
"""
import os
import sys
import numpy as np
import pandas as pd

from autoxd import stock, ui, agl
from autoxd.strategy.sign_train import signal_states as ss
from autoxd.strategy.sign_train import signal_train as st

MARKS = {
    'sign1': ('^', 'darkorange', 'sign1(跌2.5%+破下轨+中下位+发散)', True),
    'sign2': ('^', 'red', 'sign2(走平+近中轨)=信号', True),
}


def load_data(code, start_day, end_day):
    """5分钟+日K, mysql同期数据"""
    from autoxd import mysql
    df = mysql.getFiveHisdat(code).sort_index()
    df = df[df['c'] > 0]
    df = df[df.index.notna()]
    if start_day:
        df = df[df.index >= pd.Timestamp(start_day)]
    if end_day:
        df = df[df.index <= pd.Timestamp(end_day) + pd.Timedelta(days=1)]
    df_day = fn_day(code)
    return df, df_day


def fn_day(code):
    """mysql日K -> ohlc df"""
    import MySQLdb
    con = MySQLdb.connect(host='localhost', user='root', passwd='gochina',
                          db='stock', charset='gb2312')
    d = pd.read_sql(
        "select kline_time, kline_open, kline_high, kline_low, "
        "kline_close, kline_volume from kline where stock_code='%s'" % code,
        con)
    con.close()
    d.columns = ['dt', 'o', 'h', 'l', 'c', 'v']
    d.index = pd.DatetimeIndex(d.pop('dt'))
    return d.sort_index()


def draw_candles(ax, df, xs=None, width=0.7):
    """日K蜡烛; xs为各蜡烛的x位置(与5分钟面板逐日对齐), 缺省0..n"""
    o, c = df['o'].values, df['c'].values
    h, l = df['h'].values, df['l'].values
    if xs is None:
        xs = np.arange(len(df))
    colors = np.where(c >= o, 'r', 'g')
    ax.vlines(xs, l, h, color=colors, linewidth=1.0)
    body = np.maximum(np.abs(c - o), (np.nanmax(h) - np.nanmin(l)) * 1e-4)
    ax.bar(xs, body, bottom=np.minimum(o, c), color=colors,
           width=width, linewidth=0)


def date_ticks(ax, df, n=8):
    step = max(len(df) // n, 1)
    idx = list(range(0, len(df), step))
    ax.set_xticks(idx)
    ax.set_xticklabels([df.index[i].strftime('%m-%d %H:%M') for i in idx],
                       fontsize=8)


def backtest_one(code, pl, df=None, df_day=None, n_show=1500):
    """一只股票的回测+出图, return: 事件列表[(time, name, price)]"""
    import matplotlib.pyplot as plt
    import time as _time
    _t0 = _time.time()
    if df is None:
        df, df_day = load_data(code, '', '')
    df = df[df['c'] > 0]
    df = df[df.index.notna()]
    # 只算显示窗口+预热的数据(全历史逐bar特征要几分钟; 日K特征来自df_day不受影响)
    if n_show is not None and len(df) > n_show + 300:
        df = df.iloc[-(n_show + 300):]
    print('  [%s] samples on %d five bars...' % (
        code, len(df)), file=sys.stderr, flush=True)
    ts, X, y, ret = ss.make_state_samples(code, df, df_day=df_day)
    if len(X) == 0:
        print('%s: no samples' % code, file=sys.stderr, flush=True)
        return []
    ts = pd.DatetimeIndex(ts)
    print('  [%s] %d samples, %.1fs' % (
        code, len(ts), _time.time() - _t0), file=sys.stderr, flush=True)
    show_ts = ts[-n_show:]
    fires = y[-n_show:] == 1

    # ---- 大图: 复用signal_backtest的布局 ----
    fig, (ax_day, ax_five) = plt.subplots(
        2, 1, figsize=(16, 8), gridspec_kw={'height_ratios': [1, 1.4]})
    fig.subplots_adjust(left=0.05, right=0.98, top=0.93,
                        bottom=0.06, hspace=0.10)
    font = ui.getFont()
    ax_day.set_title('%s %s  %s ~ %s' % (
        code, stock.GetCodeName(code),
        show_ts[0].strftime('%Y-%m-%d'), show_ts[-1].strftime('%Y-%m-%d')),
        fontproperties=font, fontsize=12)

    # ---- 先画5分钟面板, 建立 交易日 -> x位置 映射 ----
    pos0 = df.index.searchsorted(show_ts[0])
    pos1 = df.index.searchsorted(show_ts[-1], side='right')
    off = max(pos0 - 60, 0)
    show = df.iloc[off:pos1 + 1]
    upper, middle, lower = stock.TDX_BOLL(show['c'].values)
    x = np.arange(len(show))
    ax_five.plot(x, show['c'].values, 'k', linewidth=1.0, label='close')
    ax_five.plot(x, upper, color='orange', linewidth=0.7)
    ax_five.plot(x, middle, color='g', linewidth=0.7)
    ax_five.plot(x, lower, color='r', linewidth=0.7)
    day_first_x = {}
    for i, t in enumerate(show.index):
        d = t.normalize()
        if d not in day_first_x:
            day_first_x[d] = i

    # ---- 日K: 只画5分钟数据里存在的交易日, x位置逐日对齐, 蜡烛加粗 ----
    if df_day is not None:
        mask = np.array([t.normalize() in day_first_x
                         for t in df_day.index])
        dshow = df_day[mask]
        dshow = dshow[dshow.index >= show_ts[0].normalize()]
        if len(dshow) > 1:
            dxs = np.array([day_first_x[t.normalize()]
                            for t in dshow.index])
            spacing = float(np.median(np.diff(dxs))) if len(dxs) > 1 else 1.
            draw_candles(ax_day, dshow, xs=dxs, width=0.7 * spacing)
    ax_day.set_xlim(ax_five.get_xlim())
    ax_day.set_xticks([])       # 日期刻度用下面板的
    ax_day.grid(True, linewidth=0.3)

    for k, name in enumerate(ss.STATE_NAMES):
        mk, clr, label, hollow = MARKS[name]
        idxs = np.where(fires[:, k])[0]
        if len(idxs) == 0:
            continue
        xs, ys = [], []
        for i in idxs:
            p = df.index.searchsorted(show_ts[i])
            if p >= len(df):
                continue
            xs.append(p - off)
            ys.append(df['c'].values[p])
        if hollow:
            ax_five.plot(xs, ys, mk, color=clr, markersize=8,
                         markerfacecolor='none', markeredgewidth=1.6,
                         linestyle='None', label=label, zorder=5, alpha=0.9)
        else:
            ax_five.plot(xs, ys, mk, color=clr, markersize=7,
                         linestyle='None', label=label, zorder=5, alpha=0.9)
        # 同画到日K面板: sign标记在当日最高价上方
        if df_day is not None and len(dshow) > 1:
            day_x = {t.normalize(): x0
                     for t, x0 in zip(dshow.index, dxs)}
            d_xs, d_ys = [], []
            for i, x0 in zip(idxs, xs):
                d = show_ts[i].normalize()
                if d not in day_x:
                    continue
                row = dshow.loc[d]
                d_xs.append(x0)
                d_ys.append(float(row['h']) * 1.01)
            if d_xs:
                lk = label + '(日)'
                if hollow:
                    ax_day.plot(d_xs, d_ys, mk, color=clr, markersize=9,
                                markerfacecolor='none', markeredgewidth=1.8,
                                linestyle='None', label=lk, zorder=5,
                                alpha=0.95)
                else:
                    ax_day.plot(d_xs, d_ys, mk, color=clr, markersize=8,
                                linestyle='None', label=lk, zorder=5,
                                alpha=0.95)
    if any(v in fires[:, k].sum() for k, v in []):
        pass
    ax_five.legend(prop=_font(9), loc='upper left')
    date_ticks(ax_five, show)
    ax_five.set_xlim(x[0] - 1, x[-1] + 1)
    ax_five.grid(True, linewidth=0.3)
    ov_name = 'sign_overview_%s_%s.png' % (
        code, show_ts[0].strftime('%Y%m%d'))   # 同股多窗口不互相覆盖
    fig.savefig(os.path.join(pl.path, ov_name),
                dpi=110, bbox_inches='tight')
    plt.close(fig)
    pl.insertHtml('<img src="%s"><br>' % ov_name)

    # ---- 逐事件: 状态沿触发, 出放大图 ----
    events = []
    prev = {'sign1': False, 'sign2': False}
    for i in range(len(show_ts)):
        cur = {'sign1': fires[i, 0] == 1, 'sign2': fires[i, 1] == 1}
        for name in ('sign1', 'sign2'):
            if cur[name] and not prev[name]:
                price = float(df['c'].values[
                    df.index.searchsorted(show_ts[i])])
                events.append((str(show_ts[i]), name, price))
                draw_event(pl, code, df, show_ts[i], name, show_ts, fires)
        prev = cur
    return events


def _font(size):
    f = ui.getFont()
    f.set_size(size)
    return f


def draw_event(pl, code, df, t, name, show_ts, fires):
    """单个事件的局部放大图: 近150根 close+BOLL+标记, 蓝虚线=事件bar
    标记用权威的全量fires数据(与总览图同源), 不在窗口内现算——
    状态机的当日记忆依赖完整日内数据, 窗口截断会标错"""
    import matplotlib.pyplot as plt
    p = df.index.searchsorted(t)
    start = max(p - 149, 0)
    win = df.iloc[start:p + 1]
    if len(win) < 30:
        return
    upper, middle, lower = stock.TDX_BOLL(win['c'].values)
    x = np.arange(len(win))
    fig = plt.figure(figsize=(12, 6))
    plt.plot(x, win['c'].values, 'k', linewidth=1.0, label='close')
    plt.plot(x, upper, color='orange', linewidth=0.8)
    plt.plot(x, middle, color='g', linewidth=0.8)
    plt.plot(x, lower, color='r', linewidth=0.8)
    # 权威标记: 全量样本与窗口求交集
    for k, sname in enumerate(('sign1', 'sign2')):
        mk, clr, label, hollow = MARKS[sname]
        idxs = []
        for j in np.where(fires[:, k])[0]:
            if j >= len(show_ts):
                continue
            tj = show_ts[j]
            if tj >= win.index[0] and tj <= win.index[-1]:
                idxs.append(win.index.searchsorted(tj))
        if not idxs:
            continue
        ys = win['c'].values[idxs]
        if hollow:
            plt.plot(idxs, ys, mk, color=clr, markersize=9,
                     markerfacecolor='none', markeredgewidth=1.8,
                     linestyle='None', label=label, zorder=5)
        else:
            plt.plot(idxs, ys, mk, color=clr, markersize=7,
                     linestyle='None', label=label, zorder=5)
    pos = len(win) - 1
    plt.plot([pos, pos], [float(np.nanmin(win['c'].values)),
                          float(np.nanmax(win['c'].values))], 'b--', linewidth=1.0)
    font = _font(9)
    plt.title('%s %s %s @ %s price=%.2f' % (
        code, stock.GetCodeName(code), name,
        win.index[-1].strftime('%Y-%m-%d %H:%M'),
        win['c'].values[-1]), fontproperties=font, fontsize=11)
    plt.legend(prop=font, loc='upper left')
    plt.grid(True, linewidth=0.3)
    fname = os.path.join(pl.path, 'sign_%s_%s_%s.png' % (
        code, name, str(t).replace(' ', '_').replace(':', '')))
    fig.savefig(fname, dpi=80, bbox_inches='tight')
    plt.close(fig)
    pl.insertHtml('<img src="%s"><br>' % os.path.basename(fname))


def Run(codes, start_day='', end_day='', n_show=1500):
    """自跑回测循环, pypublish发布html报告
    注意: Publish会把stdout重定向到html/log*.txt, 进度走stderr"""
    import time as _time
    from autoxd.pypublish import publish
    t0 = _time.time()
    print('sign backtest: %s %s~%s (进度见本行下方, 报告完成会自动开浏览器)'
          % (codes, start_day or '全历史', end_day or '今'),
          file=sys.stderr, flush=True)
    pl = publish.Publish(explicit=True)
    all_events = []
    for code in codes:
        print('backtest %s %s' % (code, stock.GetCodeName(code)),
              file=sys.stderr, flush=True)
        if start_day or end_day:
            df, df_day = load_data(code, start_day, end_day)
            events = backtest_one(code, pl, df=df, df_day=df_day,
                                  n_show=n_show)
        else:
            events = backtest_one(code, pl, n_show=n_show)
        all_events.extend([(code,) + e for e in events])
    # 事件表
    html_rows = ''.join(
        '<tr><td>%s</td><td>%s</td><td>%s</td><td>%.2f</td></tr>' % (
            c, t, n, p) for c, t, n, p in all_events)
    pl.insertHtml('<table border="1" cellpadding="3" cellspacing="0">'
                  '<tr><th>code</th><th>time</th><th>sign</th>'
                  '<th>price</th></tr>%s</table>' % html_rows)
    print('total events: %d, elapsed %.1fs, publishing...' % (
        len(all_events), _time.time() - t0), file=sys.stderr, flush=True)
    pl.publish()
    return all_events


if __name__ == '__main__':
    codes = [c for c in sys.argv[1:] if c.isdigit()]
    codes = codes or ['300274']
    Run(codes)
