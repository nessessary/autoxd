#-*- coding:utf-8 -*-
# Copyright (c) Kang Wang. All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.
# mail: nessessary@qq.com

#把主目录放到路径中， 这样可以支持不同目录中的库
import os
import numpy as np
import pandas as pd
import sys, datetime
from autoxd import live_policy,stock,agl,help,account, myredis
from dateutil.parser import parse
 
class Backtest(live_policy.Live, account.BackTestingDelegate):
    """兼容在线的回测"""
    def __init__(self, fill_mode='close'):
        """fill_mode: close 委托按给定价格当根成交 | next_open 日线模式下次日开盘成交"""
        self.fill_mode = fill_mode
        self.panel_fiveminhisdat = None
    def get_code(self):
        return self.code
    def set_code(self, code, day, tick):
        """tick: 570等"""
        self.code = code
        self.day = day    #当前日期，字符串
        self.tick = stock.StockTime.s_ToStrTime(tick, day)   
    def createAccount(self, account_type, username, pwd):
        self.account = account.LocalAcount(self)
        self.account.fill_mode = self.fill_mode
        return self.account
    def set_datasource(self, panel_hisdat, dict_fenshi, panel_fiveminhisdat):
        self.panel_hisdat = panel_hisdat
        if 0: self.panel_hisdat = pd.Panel()
        self.dict_fenshi = dict_fenshi
        if 0: self.dict_fenshi = dict()
        self.panel_fiveminhisdat = panel_fiveminhisdat
    def get_hisdat(self, code, dtype='day'):
        """
        dtype: str 5min|day
        5分钟模式下当天的日线由当前时刻之前的5分钟线合成, 避免看到当天收盘价(未来数据);
        还没有5分钟线时(如9:30)当天只有开盘价
        return: df"""
        if dtype == '5min':
            return self.get_fiveminhisdat(code)
        df = self.panel_hisdat[code].loc[:self.day]
        five = self.panel_fiveminhisdat[code] if self.panel_fiveminhisdat is not None \
            and code in self.panel_fiveminhisdat else None
        if five is None or len(df) == 0:
            return df
        day = pd.Timestamp(self.day).normalize()
        tick = pd.Timestamp(self.tick)
        if len(df) == 0 or df.index[-1].normalize() != day or \
                tick.hour * 60 + tick.minute >= 900:
            return df
        today = five[(five.index >= day) & (five.index <= tick)]
        bar = df.iloc[-1].copy()
        if len(today) > 0:
            bar['o'], bar['h'], bar['l'], bar['c'] = today['o'].iloc[0], today['h'].max(), \
                today['l'].min(), today['c'].iloc[-1]
            if 'v' in bar.index:
                bar['v'] = today['v'].sum()
        else:
            bar['h'] = bar['l'] = bar['c'] = bar['o']
            if 'v' in bar.index:
                bar['v'] = 0
        df = df.copy()
        df.iloc[-1] = bar
        return df
    def _cur_bar(self, code):
        """当前bar(5分钟模式为当前5分钟线, 否则为当天日线) 和昨收盘
        return: (pd.Series or None, float)"""
        df_day = self.panel_hisdat[code]
        day = pd.Timestamp(self.day).normalize()
        hist = df_day[df_day.index.normalize() < day]
        pre_close = float(hist['c'].iloc[-1]) if len(hist) else np.nan
        if self.panel_fiveminhisdat is not None and code in self.panel_fiveminhisdat:
            five = self.panel_fiveminhisdat[code]
            five = five[(five.index >= day) & (five.index <= pd.Timestamp(self.tick))]
            return (five.iloc[-1] if len(five) else None), pre_close
        idx = df_day.index[df_day.index.normalize() == day]
        if len(idx) == 0:
            return None, pre_close
        return df_day.loc[idx[-1]], pre_close
    @staticmethod
    def limit_ratio(code, day):
        """涨跌停幅度: 科创板20%, 创业板2020-08-24起20%, 北证30%, 其它10%(未区分ST)
        day: str 'YYYY-MM-DD'"""
        if code[:2] == '68' or (code[:2] == '30' and day >= '2020-08-24'):
            return 0.2
        if code[:1] in ('4', '8') or code[:2] == '92':
            return 0.3
        return 0.1
    def can_fill(self, code, bSell, price):
        """成交检查: 价格须在当前bar最高最低价之间; 整根bar封涨停买不进, 封跌停卖不出
        return: bool"""
        bar, pre_close = self._cur_bar(code)
        if bar is None:
            return False    #停牌
        h, l = float(bar['h']), float(bar['l'])
        tol = 1e-4 * max(abs(price), 1e-9)
        if price > h + tol or price < l - tol:
            return False
        if np.isfinite(pre_close) and pre_close > 0:
            lim = self.limit_ratio(code, pd.Timestamp(self.day).strftime('%Y-%m-%d'))
            if not bSell and l >= pre_close * (1 + lim) * 0.998:
                return False
            if bSell and h <= pre_close * (1 - lim) * 1.002:
                return False
        return True
    def get_open(self, code):
        """当天开盘价, 停牌返回nan"""
        df = self.panel_hisdat[code]
        day = pd.Timestamp(self.day).normalize()
        idx = df.index[df.index.normalize() == day]
        return float(df.loc[idx[-1], 'o']) if len(idx) else np.nan
    def get_fenshi(self, code):
        """
        col名字说明：t - 时间 ; b - 买卖 ; p - 价格; v - 手数; d - 多少账号在交易;
        return: pd.DataFrame
        """
        pre_day = help.MyDate.s_Dec(self.day, -10)
        df = self.dict_fenshi[code]
        df = df.loc[pre_day:self.tick]
        return df
    def get_fiveminhisdat(self, code):
        df = self.panel_fiveminhisdat[code]
        return df[:self.tick]
    def get_bankuaisort(self):
        a = np.zeros(500*200, dtype=np.int8)
        l = self.GetBankuaiSort(a)
        s = agl.ArrayToStr(a[:l])
        a = np.array(s.split("|"))[:-1]
        a=a.reshape((len(a)/2, 2))
        df = pd.DataFrame(a)
        df[1] = df[1].astype('float')
        return df
    def getTotalMoeny(self):
        return self.GetTotalMoney(self.account)
    def getCanUseMoney(self):
        return self.GetCanUseMoney(self.account)
    def get_stocklist(self, code):
        a= np.zeros(200, dtype=np.int8)
        l = self.GetStockList(self.account, code, a)
        s = agl.ArrayToStr(a[:l])
        return s.split('|')
    def buy(self, code, num, price):
        date = self.tick
        return self.account.buy(code, price, num, date)
    def sell(self, code, num, price):
        date = self.tick
        return self.account.sell(code, price, num, date)
    def IsWeituo(self, code, num, price):
        """对于模拟分时买入的判断， """
        order = self.account.getLastWeiTuo(code)
        if order.num == num and agl.Eq(order.price, price):
            return True
        return False
    def getLastWeituo(self, code):
        a= np.zeros(200, dtype=np.int8)
        l = self.GetLastWeituo(self.account, code, a)
        s= agl.ArrayToStr(a[:l])
        return s.split('|')
    #account.BackTestingDelegate
    def getCurTickTime(self):
        return self.tick

import unittest
class mytest(unittest.TestCase):
    """回测引擎测试, 使用合成数据, 不需要网络"""
    @staticmethod
    def _data():
        days = pd.DatetimeIndex(['2026-01-05', '2026-01-06', '2026-01-07'])
        dfd = pd.DataFrame({'o': [10., 10.5, 12.65], 'h': [10.6, 11.6, 12.65], 'l': [9.9, 10.4, 12.65],
                            'c': [10.4, 11.5, 12.65], 'v': [100., 100., 100.]}, index=days)
        t = pd.DatetimeIndex(['2026-01-06 09:35', '2026-01-06 09:40', '2026-01-06 10:00'])
        five = pd.DataFrame({'o': [10.5, 10.6, 10.7], 'h': [10.7, 10.9, 10.8], 'l': [10.4, 10.5, 10.6],
                             'c': [10.6, 10.7, 10.65], 'v': [10., 20., 30.]}, index=t)
        return dfd, five
    def _bt(self, five=True, fill_mode='close'):
        dfd, df5 = self._data()
        bt = Backtest(fill_mode)
        bt.createAccount(None, None, None)
        bt.set_datasource({'300033': dfd}, None, {'300033': df5} if five else None)
        return bt
    def test_five_mode_no_future_daily(self):
        """5分钟模式: 当天日线只包含当前时刻之前的5分钟线"""
        bt = self._bt()
        bt.set_code('300033', '2026-01-06', 580)     #09:40
        bar = bt.get_hisdat('300033').iloc[-1]
        self.assertEqual([bar['o'], bar['h'], bar['l'], bar['c'], bar['v']], [10.5, 10.9, 10.4, 10.7, 30.])
        self.assertEqual(bt.get_hisdat('300033').iloc[-2]['c'], 10.4)
        bt.set_code('300033', '2026-01-06', 570)     #09:30 只有开盘价
        bar = bt.get_hisdat('300033').iloc[-1]
        self.assertEqual([bar['o'], bar['h'], bar['l'], bar['c']], [10.5] * 4)
        bt.set_code('300033', '2026-01-06', 900)     #收盘后为完整日线
        self.assertEqual(bt.get_hisdat('300033').iloc[-1]['c'], 11.5)
        bt = self._bt(five=False)                    #纯日线模式不变
        bt.set_code('300033', '2026-01-06', 580)
        self.assertEqual(bt.get_hisdat('300033').iloc[-1]['c'], 11.5)
    def test_can_fill(self):
        """价格超出bar范围不成交, 一字涨停买不进可卖出"""
        bt = self._bt(five=False)
        bt.set_code('300033', '2026-01-06', 899)
        self.assertTrue(bt.can_fill('300033', 0, 11.5))
        self.assertFalse(bt.can_fill('300033', 0, 11.7))
        self.assertFalse(bt.can_fill('300033', 1, 10.3))
        bt2 = self._bt(five=False)
        bt2.panel_hisdat = {'000001': bt.panel_hisdat['300033']}
        bt2.set_code('000001', '2026-01-07', 899)
        self.assertFalse(bt2.can_fill('000001', 0, 12.65))
        self.assertTrue(bt2.can_fill('000001', 1, 12.65))
        acc = bt2.account
        acc._buy('000001', 10.0, 1000, '2026-1-5 10:00:00')
        acc._T1('2026-1-7 9:30:00')
        acc.Order(0, '000001', 12.65, 100)
        self.assertEqual(acc.n_reject, 1)
        self.assertEqual(account.AccountMgr(acc, 0, '000001').getCurCanWei(), 1000)
    def test_can_fill_tdx_daily_index(self):
        """TDX日线index常带15:00时间, 当天bar和开盘价仍要能匹配"""
        dfd, five = self._data()
        dfd.index = dfd.index + pd.Timedelta(hours=15)
        bt = Backtest()
        bt.createAccount(None, None, None)
        bt.set_datasource({'300033': dfd}, None, None)
        bt.set_code('300033', '2026-01-06', 899)
        self.assertTrue(bt.can_fill('300033', 0, 11.5))
        self.assertEqual(bt.get_open('300033'), 10.5)

        bt.set_datasource({'300033': dfd}, None, {'300033': five})
        bt.set_code('300033', '2026-01-06', 580)     #09:40
        bar = bt.get_hisdat('300033').iloc[-1]
        self.assertEqual([bar['o'], bar['h'], bar['l'], bar['c']], [10.5, 10.9, 10.4, 10.7])
    def test_next_open(self):
        """next_open: 委托在下一交易日开盘按开盘价成交"""
        bt = self._bt(five=False, fill_mode='next_open')
        bt.set_code('300033', '2026-01-05', 899)
        bt.account.Order(0, '300033', 10.4, 1000)
        mgr = account.AccountMgr(bt.account, 0, '300033')
        self.assertEqual(mgr.getCurCanWei(), 0)
        bt.set_code('300033', '2026-01-06', 570)
        bt.account.ProcessPending()
        self.assertEqual(mgr.getCurCanWei(), 1000)
        self.assertEqual(float(bt.account.ChengJiao().iloc[-1]['成交价格']), 10.5)
    def test_runner_five_bars(self):
        """5分钟模式每天48根bar, 不重复13:00"""
        from autoxd import backtest_runner
        from autoxd.strategy import qjjy
        days = pd.bdate_range('2026-01-05', '2026-01-09')
        times = [t for t in pd.date_range('09:35', '11:30', freq='5min').time] + \
            [t for t in pd.date_range('13:05', '15:00', freq='5min').time]
        idx = pd.DatetimeIndex([pd.Timestamp.combine(d.date(), t) for d in days for t in times])
        five = pd.DataFrame({'o': 10., 'h': 10.1, 'l': 9.9, 'c': 10., 'v': 1.}, index=idx)
        daily = pd.DataFrame({'o': 10., 'h': 10.1, 'l': 9.9, 'c': 10., 'v': 48.}, index=days)
        seen = []
        class S(qjjy.Strategy):
            def Run(self):
                seen.append(self.data.get_hisdat('300033', '5min').index[-1])
        orig = (stock.getFenHong, backtest_runner.BackTestPolicy._Report)
        stock.getFenHong = lambda code: pd.DataFrame([])
        backtest_runner.BackTestPolicy._Report = staticmethod(lambda *a: None)
        try:
            test_strategy(['300033'], S, mode=backtest_runner.BackTestPolicy.enum.hisdat_mode |
                          backtest_runner.BackTestPolicy.enum.hisdat_five_mode,
                          start_day='2026-01-01', end_day='2026-01-09',
                          datasource_mode=stock.DataSources.datafrom.custom,
                          datasource_fn=lambda code, t: five if t == '5' else daily)
        finally:
            stock.getFenHong, backtest_runner.BackTestPolicy._Report = orig
        per_day = pd.Series(seen).dt.date.value_counts()
        self.assertTrue((per_day == 48).all(), per_day.to_dict())
        self.assertEqual(len(seen), len(set(seen)))

def main(args):
    print("end")

def MultiProcessRun(cpu, codes, fn_name, mod):
    """多进程执行, 并行
    cpu : CPU 数量
    codes : list 股票代码
    fn_name : 执行函数
    mod : 调用者__file__
    """
    assert(cpu>1)
    from autoxd.MultiSubProcess import MultiSubProcess
    multi = MultiSubProcess.MultiSubProcess()
    multi.Map(cpu, mod, fn_name, codes)
    multi.Run()	  
def test_strategy(codes, strategy_name, cbfn_setparams=None, mode=1, start_day='', end_day='',
                  datasource_mode=stock.DataSources.datafrom.livedata, datasource_fn=None,
                  warmup_days=100, fill_mode='close'):
    """strategy_name: str 通过策略名称来构造策略
    cbfn_setparams: callback function 回调函数 fn(strategy) 用该函数来重新设置参数
    mode : enum/int tick=0/hisdat=1
    datasource_mode : 数据源引用地 stock.DataSource.data_mode
    datasource_fn:  函数, data_mode需要使用自定义
    warmup_days: int 开始日之前额外加载的日线自然日数, 用于指标预热(如MA250需要约400)
    fill_mode: close 按委托价当根成交 | next_open 日线模式次日开盘成交(一字板不成交, 当日有效)
    """
    from autoxd import backtest_runner
    if mode == 0:
        mode = backtest_runner.BackTestPolicy.enum.tick_mode
    stock.DataSources.data_mode = datasource_mode
    stock.datasource_fn = datasource_fn
    for code in codes:
        print(code, stock.GetCodeName(code))
        p = backtest_runner.BackTestPolicy(mode, warmup_days=warmup_days)
        p.SetStockCodes([code])
        backtesting = Backtest(fill_mode)
        account = backtesting.createAccount(account_type=None, username=None, pwd=None)
        #p.Regist(Strategy_basesign(backtesting, is_backtesting=True))
        strategy = strategy_name(backtesting, is_backtesting=True, mode=mode)
        #设置策略参数
        if cbfn_setparams is not None:
            cbfn_setparams(strategy)
        else:
            strategy.setParams()
        print(strategy.getParams())
        p.Regist(strategy)
        #p.Regist(Strategy_Trade(backtesting, is_backtesting=True))
        cur_day = agl.CurDay() 
        if end_day == '':
            end_day = cur_day
        #if start_day == '':
            ##再次修正为已有数据的20天
            #start_day = help.MyDate.s_Dec(end_day, -day_num)
        d1,d2 = p.initData(start_day, end_day)
        
        if d1 != d2:        
            print(d1, d2)
            p.Run(d1, d2)    
        else:
            print('没有数据')

if __name__ == "__main__":
    try:
        args = sys.argv[1:]
        main(args)
    except:
        main(None)