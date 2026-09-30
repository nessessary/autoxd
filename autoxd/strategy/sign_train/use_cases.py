#coding:utf8
"""批量用例回测: 多股票×多行情阶段, 一份pypublish报告
覆盖2015股灾/2018熊市/2019反弹回调/2020疫情/2022下跌等阶段的高波动股,
逐用例输出总览大图(日K+5分钟BOLL+sign标记)+事件放大图+事件表。
运行: python -m autoxd.strategy.sign_train.use_cases
"""
import os
import sys
import numpy as np
import pandas as pd

from autoxd import stock, ui
from autoxd.strategy.sign_train import signal_states as ss
from autoxd.strategy.sign_train import signal_train as st
from autoxd.strategy.sign_train.strategy_sign import (
    load_data, backtest_one)

# (code, start, end, 阶段说明)
USE_CASES = [
    ('300078', '2015-07-01', '2015-12-31', '2015股灾反弹'),
    ('300274', '2015-07-01', '2015-12-31', '2015股灾反弹'),
    ('300248', '2018-01-01', '2018-12-31', '2018熊市'),
    ('300274', '2018-01-01', '2018-12-31', '2018熊市'),
    ('002594', '2018-01-01', '2018-12-31', '2018熊市'),
    ('300274', '2019-01-01', '2019-06-30', '2019反弹后回调'),
    ('002594', '2019-01-01', '2019-06-30', '2019反弹后回调'),
    ('300274', '2020-03-01', '2020-06-30', '2020疫情冲击'),
    ('002594', '2020-03-01', '2020-06-30', '2020疫情冲击'),
    ('300274', '2022-01-05', '2022-04-12', '2022下跌(已核对)'),
    ('002594', '2022-01-05', '2022-04-12', '2022下跌(已核对)'),
]


def Run(cases=None, n_show=999999):
    from autoxd.pypublish import publish
    pl = publish.Publish(explicit=True)
    cases = cases or USE_CASES
    summary = []
    for code, s, e, label in cases:
        df, df_day = load_data(code, s, e)
        if len(df) < 300:
            print('skip %s %s: only %d bars' % (code, s, len(df)))
            continue
        pl.insertHtml('<h2>%s %s %s ~ %s  [%s]</h2>' % (
            code, stock.GetCodeName(code), s, e, label))
        events = backtest_one(code, pl, df=df, df_day=df_day, n_show=n_show)
        names = [n for _, n, _ in events]
        summary.append((code, s[:7], label, len(df),
                        names.count('sign1'), names.count('sign2')))
        print('%s %s: %d events (s1=%d s2=%d)' % (
            code, s[:7], len(events), names.count('sign1'),
            names.count('sign2')))
    # 汇总表
    rows = ''.join(
        '<tr><td>%s</td><td>%s</td><td>%s</td><td>%d</td>'
        '<td>%d</td><td>%d</td></tr>' % r for r in summary)
    pl.insertHtml('<h2>汇总</h2><table border="1" cellpadding="3" '
                  'cellspacing="0"><tr><th>code</th><th>月份</th>'
                  '<th>阶段</th><th>bars</th><th>sign1</th><th>sign2</th>'
                  '</tr>%s</table>' % rows)
    pl.publish()
    return summary


if __name__ == '__main__':
    Run()
