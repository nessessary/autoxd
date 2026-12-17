# -*- coding: utf-8 -*-
"""autoxd 核心库单元测试(不访问网络/MySQL/真实行情缓存)。

运行:
    python -m unittest autoxd.test_autoxd -v
    python -m pytest autoxd/test_autoxd.py -q
"""
import contextlib
import datetime
import hashlib
import io
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import pandas as pd

from autoxd import account, agl, backtest_policy, backtest_runner
from autoxd import fenhong, kline_backfill, mysql, sign_observation
from autoxd import stock, strategy_common, warp_pytdx, myenum
from autoxd.MultiSubProcess import MultiSubProcess as msp_module
from autoxd.strategy_base import Strategy
from autoxd.strategy import boll_fencang, four_bottom, four_chengben, lowvol_lowprice
from autoxd.pypublish import policy_report, publish


def _sample_daily(days=130, start='2025-01-01', start_price=10.0):
    idx = pd.bdate_range(start, periods=days)
    t = np.arange(days, dtype=float)
    close = start_price + t * 0.05 + np.sin(t / 7.0)
    open_ = close - 0.02
    high = close + 0.1
    low = close - 0.1
    vol = np.full(days, 100.0)
    return pd.DataFrame({'o': open_, 'h': high, 'l': low, 'c': close, 'v': vol},
                        index=idx)


class AglTest(unittest.TestCase):
    def test_time_and_date(self):
        today = datetime.date.today()
        self.assertEqual(agl.CurYear(), str(today.year))
        self.assertEqual(agl.CurDay(), str(today))
        self.assertRegex(agl.getCurTime(), r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$')
        self.assertIsInstance(agl.curTime(), datetime.datetime)
        self.assertEqual(agl.getQuarter(datetime.datetime(2026, 4, 1)), 2)
        self.assertEqual(agl.getQuarter(datetime.datetime(2026, 12, 31)), 4)
        self.assertTrue(agl.is_valid_date('2026-01-01'))
        self.assertFalse(agl.is_valid_date('2026/01/01'))
        self.assertEqual(agl.DateTimeToDate('2026-01-01 10:20:30'), '2026-01-01')
        self.assertEqual(agl.DateTimeToDate('2026-01-01'), '2026-01-01')
        self.assertTrue(agl.DateTimeCmp('2026-1-1', '2026-01-01 00:00:00'))
        self.assertEqual(agl.DateDec('2026-01-10', '2026-01-01'), 9)
        self.assertEqual(agl.DateCmp('2026-01-10', '2026-01-01'), 9)
        self.assertTrue(agl.DateEq('2026-01-01', datetime.date(2026, 1, 1)))
        self.assertEqual(agl.StrToDate('2026-01-02'), datetime.date(2026, 1, 2))
        self.assertEqual(agl.DateToInt(datetime.date(2026, 1, 2)), 20260102)
        self.assertEqual(agl.datetime_to_date(datetime.datetime(2026, 1, 2, 3, 4)), '2026-01-02')
        self.assertEqual(agl.datetime_to_date('2026-01-02'), '2026-01-02')
        self.assertEqual(agl.MyDate('2026-01-01').ToStr(), '2026-01-01')
        d = agl.MyDate('2026-01-01')
        self.assertEqual(d.GetDate(), datetime.date(2026, 1, 1))
        self.assertEqual(d.Add(1), datetime.date(2026, 1, 2))
        self.assertEqual(d.Next(), datetime.date(2026, 1, 3))
        self.assertEqual(d.echo(), '2026-01-03')
        self.assertEqual(agl.MyDate.s_Dec('2026-01-01', -1), '2025-12-31')
        self.assertEqual(agl.TimeDelta.FromMinutes(2), 120)
        self.assertEqual(agl.TimeDelta.FromHours(2), 7200)
        p = agl.SpliteDate('2026-01-01', '2026-01-11', 2)
        self.assertEqual(p[0], '2026-01-01')
        self.assertEqual(len(p), 3)

    def test_arrays_and_math(self):
        np.testing.assert_allclose(agl.normalization([0.0, 5.0, 10.0]), [0, 0.5, 1])
        z = agl.standardization(np.array([1.0, 2.0, 3.0]))
        np.testing.assert_allclose(z.mean(), 0, atol=1e-12)
        np.testing.assert_allclose(z.std(), 1, atol=1e-12)
        self.assertEqual(agl.max2([1, 5, 2]), [5, 1])
        self.assertEqual(agl.min2([3, 1, 2]), [1, 1])
        self.assertEqual(agl.array_del_element([1, 2, 3, 4], [1, 3]), [1, 3])
        self.assertEqual(agl.GetSortedArrayIndexs([29, 30, 19, 50]), [3, 1, 0, 2])
        self.assertEqual(agl.GetSortedArrayIndexs([29, 30, 19, 50], 2), [3, 1])
        a = np.array([1.0, np.nan, 3.0])
        filled = agl.arrary_fillna(a.copy())
        self.assertEqual(filled[1], 2.0)
        a1 = np.array([1.0, np.nan, 3.0])
        a2 = np.array([1.0, np.nan, 3.0])
        self.assertTrue(agl.array_equal(a1, a2))
        self.assertEqual(agl.array_val_to_pos(np.array([1, 2, 3]), 3), 2)
        np.testing.assert_array_equal(agl.array_gen(4), [0, 1, 2, 3])
        np.testing.assert_array_equal(agl.array_reverse(np.array([1, 2, 3])), [3, 2, 1])
        m = np.array([1, 2, 3])
        self.assertEqual(agl.array_transpose(m).shape, (3, 1))
        m2 = np.array([[1, 2], [3, 4]])
        np.testing.assert_array_equal(agl.array_transpose(m2), m2.T)
        np.testing.assert_array_equal(agl.array_insert(m2, 1, [5, 6]),
                                      [[1, 2], [5, 6], [3, 4]])
        np.testing.assert_array_equal(agl.array_insert_col(m2, 1, [5, 6]),
                                      [[1, 5, 2], [3, 6, 4]])
        self.assertEqual(agl.distance([0, 0], [3, 4]), 5)
        self.assertEqual(agl.get_middle_point_y_val([[0, 0], [10, 10]], 5), 5)
        self.assertEqual(len(agl.calc_vert(0, 0, 1, 1)), 4)
        self.assertEqual(agl.swap(1, 2), (2, 1))
        self.assertEqual(agl.calcPTLength(3, 4), 5)
        self.assertEqual(agl.calcGoldCut([10, 20], True), 13.8)
        self.assertEqual(agl.calcGoldCut([10, 20], False), 16.2)
        self.assertEqual(agl.sign(3), 1)
        self.assertEqual(agl.sign(-3), -1)
        self.assertEqual(agl.sign(0), 0)

    def test_strings_numbers_and_df_helpers(self):
        self.assertEqual(agl.convert('abc'), 'abc')
        self.assertAlmostEqual(agl.StrToFloat('1.5亿'), 1.5 * myenum.YI)
        self.assertAlmostEqual(agl.StrToFloat('2.5万'), 2.5 * myenum.WAN)
        self.assertTrue(np.isnan(agl.StrToFloat('无')))
        self.assertEqual(agl.FloatToStr(1.2), '1.20')
        self.assertEqual(agl.float_to_2(1.236), '1.24')
        self.assertEqual(agl.GetIntWeiShu(100), 3)
        self.assertEqual(agl.IntToQianFenHaoStr(1234567), '1,234,567')
        self.assertEqual(agl.MD5('abc'), hashlib.md5(b'abc').hexdigest())
        self.assertEqual(agl.find_str_use_re(r'a(\d+)', 'a123', 0), '123')
        self.assertEqual(agl.find_str_use_re(r'a(\d+)', 'b123', 0), '')
        self.assertAlmostEqual(agl.get_string_digit('总股本10.5亿'), 10.5)
        self.assertEqual(agl.get_string_digit(''), -0.01)
        self.assertEqual(agl.get_string_digit(None), -0.01)
        self.assertEqual(agl.get_string_digit('np.nan'), -0.01)
        self.assertEqual(agl.where(None, 1, 2), 2)
        self.assertEqual(agl.where(True, 1, 2), 1)
        self.assertEqual(agl.where(False, 1, 2), 2)
        self.assertEqual(agl.getPercentString(0.1234), '12.34%')
        self.assertEqual(agl.getPercentString(None), '')
        self.assertTrue(agl.Eq(10.0, 10.0))
        self.assertTrue(agl.float_EQ(1.0, 1.005))
        self.assertTrue(agl.IsNone(None))
        self.assertTrue(agl.is_unicode('abc'))
        self.assertTrue(agl.is_function(lambda: None))
        class X(object):
            def __init__(self):
                self.a = 1
        self.assertEqual(agl.get_print_object(X()), 'a:1')
        df = pd.DataFrame({'c': [1.0, 2.0, 4.0], 'x': [1, 2, 3]},
                          index=pd.DatetimeIndex(['2026-01-01', '2026-01-02', '2026-01-03']))
        out = agl.df_zhangfu(df.copy())
        self.assertAlmostEqual(out.loc['2026-01-02', 'zhangfu'], 1.0)
        self.assertAlmostEqual(out.loc['2026-01-03', 'zhangfu'], 1.0)
        self.assertEqual(agl.df_concat(pd.DataFrame(), [1, 2]).values.tolist(), [[1, 2]])
        self.assertEqual(agl.df_remove_col(pd.DataFrame({'a': [1], 'b': [2]}), ['b']).columns.tolist(), ['a'])
        d = pd.DataFrame({'a': [1]}, index=['x'])
        agl.df_set(d, 'x', 'a', 2)
        self.assertEqual(d.loc['x', 'a'], 2)
        self.assertEqual(agl.df_get_pre_date(df, '2026-01-03'), '2026-01-02')
        self.assertTrue(agl.df_eq(pd.DataFrame({'a': [1]}), pd.DataFrame({'a': [1]})))
        self.assertEqual(agl.getModuleName(r'C:\a\b.py'), 'b')
        self.assertTrue(agl.getFunctionName())
        self.assertTrue(agl.get_exec_file_path())

    def test_files_and_classes(self):
        tmp = tempfile.mkdtemp(prefix='autoxd_agl_')
        self.addCleanup(shutil.rmtree, tmp, True)
        d = os.path.join(tmp, 'sub')
        agl.createDir(d)
        self.assertTrue(os.path.isdir(d))
        agl.CreateDir(os.path.join(tmp, 'sub2'))
        f = os.path.join(tmp, 'a.txt')
        agl.WriteFile(f, b'hello')
        self.assertEqual(agl.ReadFile(f), 'hello')
        self.assertTrue(agl.FileExist(f))
        z = os.path.join(tmp, 'a.zip')
        agl.zip_file(f, z)
        uz = os.path.join(tmp, 'u.txt')
        agl.unzip_file(z, uz)
        self.assertEqual(agl.ReadFile(uz), 'hello')
        gz = os.path.join(tmp, 'a.gz')
        agl.compress_file(f, gz)
        ugz = os.path.join(tmp, 'ugz.txt')
        agl.uncompress_file(gz, ugz)
        self.assertEqual(agl.ReadFile(ugz), 'hello')
        az = os.path.join(tmp, 'dir.zip')
        agl.archiveZip(az, tmp)
        self.assertTrue(os.path.isfile(az))
        moved = os.path.join(tmp, 'moved.txt')
        agl.MoveFile(f, moved)
        self.assertFalse(os.path.exists(f))
        agl.FileDelete(moved)
        self.assertFalse(os.path.exists(moved))
        self.assertEqual(agl.abspath_join(__file__, 'x'), os.path.join(os.path.dirname(os.path.abspath(__file__)), 'x'))
        self.assertEqual(agl.GetParentDir(os.path.join(tmp, 'x')), tmp)

        # Df helper
        df = pd.DataFrame({'p': [10.0, 10.5], 'c': [10.0, 10.6], 'v': [100, 200],
                           't': [930, 935]},
                          index=pd.DatetimeIndex(['2026-01-05 09:30', '2026-01-05 09:35']))
        helper = agl.Df(df)
        self.assertEqual(helper.getLastDate(), datetime.date(2026, 1, 5))
        self.assertEqual(helper.getLastTime(), 935)
        self.assertEqual(helper.getLastPrice(), 10.5)
        np.testing.assert_array_equal(helper.getCloses(), [10.0, 10.6])
        np.testing.assert_array_equal(helper.getVolumes(), [100, 200])
        # StatReport
        stat = agl.StatReport()
        self.assertEqual(stat.ReadLine('a b 1000'), 1000.0)
        f2 = os.path.join(tmp, 'stat.txt')
        with open(f2, 'w') as fh:
            fh.write('x y 40000\n')
        stat.ReadFileLastLin(f2)
        self.assertEqual(stat.lose_num, 1)
        stat_dir = os.path.join(tmp, 'statdir')
        os.makedirs(stat_dir)
        with open(os.path.join(stat_dir, 's.txt'), 'w') as fh:
            fh.write('x y 40000\n')
        self.assertEqual(stat.Travl(stat_dir + os.sep), [2, 1])

    def test_posttask_throttle(self):
        calls = []

        def fn():
            calls.append(1)

        agl.PostTask(fn, 100, reset=True)
        agl.PostTask(fn, 100)
        self.assertEqual(len(calls), 1)
        agl.PostTask(fn, 100, reset=True)
        self.assertEqual(len(calls), 2)


class AccountTest(unittest.TestCase):
    def test_fee_model_and_shoushu(self):
        self.assertEqual(account.ShouShu(99), 0)
        self.assertEqual(account.ShouShu(100), 100)
        self.assertEqual(account.ShouShu(199), 100)
        fm = account.FeeModel(commission=0.001, min_commission=0, stamp=0.001, transfer=0.0001)
        self.assertEqual(fm.calc(0, 10000), 11.0)
        self.assertAlmostEqual(fm.calc(1, 10000), 21.0)
        self.assertEqual(fm.calc(0, 0), 0.0)
        self.assertAlmostEqual(fm.rate(), 0.0021)
        old = (account.g_fee.commission, account.g_fee.min_commission,
               account.g_fee.stamp, account.g_fee.transfer)
        try:
            account.set_fee(commission=0.0016, min_commission=0, stamp=0, transfer=0)
            self.assertAlmostEqual(account.calc_fee(0, 10000), 16.0)
            self.assertAlmostEqual(account.sxf(), 0.0016)
        finally:
            account.g_fee.commission, account.g_fee.min_commission, \
                account.g_fee.stamp, account.g_fee.transfer = old

    def test_local_account_buy_sell_t1_and_mgr(self):
        class FakeBT(object):
            tick = '2026-01-05 10:00:00'

            def getCurTickTime(self):
                return self.tick

            def can_fill(self, code, bSell, price):
                return True

            def get_open(self, code):
                return 10.5

        bt = FakeBT()
        acc = account.LocalAcount(bt, money=100000, date='2026-01-05 09:30:00')
        acc.Order(0, '600000', 10.0, 1000)
        self.assertEqual(len(acc.ChengJiao()), 1)
        self.assertEqual(int(acc.StockList().iloc[0]['库存数量']), 1000)
        self.assertEqual(int(acc.StockList().iloc[0]['可卖数量']), 0)
        bt.tick = '2026-01-06 10:00:00'
        acc._T1(bt.tick)
        self.assertEqual(int(acc.StockList().iloc[0]['可卖数量']), 1000)
        acc.Order(1, '600000', 11.0, 500)
        self.assertEqual(int(acc.StockList().iloc[0]['库存数量']), 500)
        self.assertEqual(len(acc.ChengJiao()), 2)
        mgr = account.AccountMgr(acc, 11.0, '600000')
        self.assertEqual(mgr.getCurCanWei(), 500)
        self.assertEqual(mgr.getCanSellNum(), 500)
        self.assertEqual(mgr.get_BuyAvgPrice(), 10.0)
        self.assertEqual(mgr.last_chengjiao_price(is_sell=0), 10.0)
        self.assertEqual(mgr.last_chengjiao_price(is_sell=1), 11.0)
        self.assertEqual(mgr.last_chengjiao_num(is_sell=1), 500)
        self.assertEqual(mgr.getInitCanWei(), 1000)
        self.assertEqual(mgr.queryTradeCount(1), 1)
        self.assertEqual(mgr.queryTradeCount(0), 0)
        self.assertAlmostEqual(mgr.init_money(), 100000.0)
        self.assertLess(mgr.can_use_money(), 100000.0)
        self.assertGreater(mgr.total_money(), 0)
        self.assertNotEqual(mgr.yin_kui(), 0)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            acc.Report('2026-01-06', 11.0)
        self.assertIn('总资产', out.getvalue())

        # next_open pending
        bt.tick = '2026-01-06 09:30:00'
        acc.fill_mode = 'next_open'
        acc.Order(0, '600000', 11.0, 100)
        self.assertEqual(len(acc.pending), 1)
        acc.ProcessPending()
        self.assertEqual(len(acc.pending), 0)
        self.assertEqual(len(acc.ChengJiao()), 3)

        # T+1 卖出限制与清仓
        bt.tick = '2026-01-07 10:00:00'
        acc.fill_mode = 'close'
        acc.Order(1, '600000', 12.0, 600)
        self.assertEqual(len(acc.StockList()), 0)

        with self.assertRaises(AssertionError):
            acc.Order(0, '600000', 10.0, 50)


class BacktestTest(unittest.TestCase):
    @staticmethod
    def _data():
        days = pd.DatetimeIndex(['2026-01-05', '2026-01-06', '2026-01-07'])
        dfd = pd.DataFrame({'o': [10., 10.5, 12.65], 'h': [10.6, 11.6, 12.65],
                            'l': [9.9, 10.4, 12.65], 'c': [10.4, 11.5, 12.65],
                            'v': [100., 100., 100.]}, index=days)
        t = pd.DatetimeIndex(['2026-01-06 09:35', '2026-01-06 09:40', '2026-01-06 10:00'])
        five = pd.DataFrame({'o': [10.5, 10.6, 10.7], 'h': [10.7, 10.9, 10.8],
                             'l': [10.4, 10.5, 10.6], 'c': [10.6, 10.7, 10.65],
                             'v': [10., 20., 30.]}, index=t)
        return dfd, five

    def test_backtest_can_fill_and_five_bars(self):
        dfd, five = self._data()
        bt = backtest_policy.Backtest('close')
        bt.createAccount(None, None, None)
        bt.set_datasource({'300033': dfd}, None, {'300033': five})
        bt.set_code('300033', '2026-01-06', 580)
        self.assertEqual(bt.get_hisdat('300033').iloc[-1]['c'], 10.7)
        bt.set_code('300033', '2026-01-06', 900)
        self.assertEqual(bt.get_hisdat('300033').iloc[-1]['c'], 11.5)
        bt_d = backtest_policy.Backtest('close')
        bt_d.createAccount(None, None, None)
        bt_d.set_datasource({'300033': dfd}, None, None)
        bt_d.set_code('300033', '2026-01-06', 900)
        self.assertTrue(bt_d.can_fill('300033', 0, 11.5))
        self.assertFalse(bt_d.can_fill('300033', 0, 11.7))
        self.assertFalse(bt_d.can_fill('300033', 1, 10.3))
        self.assertEqual(bt_d.limit_ratio('300033', '2026-01-06'), 0.2)
        self.assertEqual(bt_d.get_open('300033'), 10.5)

    def test_strategy_base(self):
        class Data(object):
            def __init__(self):
                self.created = True
                self.account = 'acc'
                self.tick = '2026-01-05 10:00:00'
                self.hisdat = {('600000', 'day'): self._df()}
                self.data = self

            @staticmethod
            def _df():
                return pd.DataFrame({'c': [1.0, 2.0]},
                                    index=pd.DatetimeIndex(['2026-01-05', '2026-01-06']))

            def createAccount(self, *args):
                self.account = 'acc'

            def get_code(self):
                return '600000'

            def get_hisdat(self, code, dtype='day'):
                return self.hisdat[(code, dtype)]

            def set_code(self, code, day, tick):
                self.tick = day + ' 09:30:00'

            def getCurTickTime(self):
                return self.tick

        data = Data()
        s = Strategy(data, is_backtesting=True)
        self.assertIs(s.get(), data)
        self.assertIs(s._getAccount(), 'acc')
        self.assertEqual(s.getCurTime(), data.tick)
        s.setParams(a=1, b=2)
        self.assertEqual(s.a, 1)
        self.assertEqual(s.getParams()['a'], 1)
        s._log('ignore')

    def test_runner_and_publish(self):
        tmp = tempfile.mkdtemp(prefix='autoxd_bt_')
        old_cwd = os.getcwd()
        try:
            os.chdir(tmp)
            seen = []

            class S(Strategy):
                def Run(self):
                    seen.append(self.data.get_code())

            dfd, five = self._data()
            orig_fh = stock.getFenHong
            orig_report = backtest_runner.BackTestPolicy._Report
            stock.getFenHong = lambda code: pd.DataFrame([])
            backtest_runner.BackTestPolicy._Report = staticmethod(lambda *a: None)
            try:
                def set_params(s):
                    s.setParams(pl=publish.Publish(explicit=True, is_run_shell=False))
                backtest_policy.test_strategy(
                    ['300033'], S, set_params,
                    start_day='2026-01-01', end_day='2026-01-07',
                    mode=backtest_runner.BackTestPolicy.enum.hisdat_mode,
                    datasource_mode=stock.DataSources.datafrom.custom,
                    datasource_fn=lambda code, t: five if t == '5' else dfd)
            finally:
                stock.getFenHong = orig_fh
                backtest_runner.BackTestPolicy._Report = orig_report
            self.assertEqual(len(seen), 3)
        finally:
            os.chdir(old_cwd)
            if sys.exc_info()[0] is not None:
                sys.stdout = sys.__stdout__
            shutil.rmtree(tmp, ignore_errors=True)

    def test_multi_subprocess(self):
        tmp = tempfile.mkdtemp(prefix='autoxd_msp_')
        self.addCleanup(shutil.rmtree, tmp, True)
        mod_path = os.path.join(tmp, 'msp_helper.py')
        with open(mod_path, 'w', encoding='utf-8') as f:
            f.write('''# -*- coding: utf-8 -*-
import pandas as pd

def double(args):
    return pd.DataFrame({'v': list(args), 'd': [x * 2 for x in args]})

def with_factor(args):
    chunk, factor = args
    return pd.DataFrame({'v': list(chunk), 'd': [x * factor for x in chunk]})

def fail(args):
    raise ValueError('boom')

def echo(args):
    return pd.DataFrame({'arg': [repr(args)]})
''')

        def load_helper():
            import importlib.util
            spec = importlib.util.spec_from_file_location('msp_helper', mod_path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        mod = load_helper()
        m = msp_module.MultiSubProcess()
        m.Map(2, mod_path, mod.double, [1, 2, 3, 4])
        m.Run()
        res = m.Reduce()
        self.assertIsInstance(res, pd.DataFrame)
        self.assertEqual(sorted(res['v'].tolist()), [1, 2, 3, 4])
        temp_dir = m.temp_dir
        self.assertTrue(os.path.isdir(temp_dir))
        m._Clear()
        self.assertFalse(os.path.exists(temp_dir))

        out = msp_module.run_fn(mod.with_factor, ([1, 2, 3], 10), mod_path, 2)
        self.assertIsInstance(out, pd.DataFrame)
        self.assertEqual(sorted(out['v'].tolist()), [1, 2, 3])
        self.assertEqual(sorted(out['d'].tolist()), [10, 20, 30])

        # cpu_num=1 走单进程
        out2 = msp_module.run_fn(mod.double, [1, 2], mod_path, 1)
        self.assertEqual(sorted(out2['v'].tolist()), [1, 2])

        # 列表比 cpu 少时也保留 tuple 后面的参数
        out3 = msp_module.run_fn(mod.with_factor, ([1], 7), mod_path, 4)
        self.assertIsInstance(out3, pd.DataFrame)
        self.assertEqual(out3['d'].tolist(), [7])

        # 子进程异常应抛 RuntimeError
        with self.assertRaises(RuntimeError):
            msp_module.run_fn(mod.fail, [1, 2], mod_path, 2)

    def test_multi_subprocess_large_and_data_types(self):
        """大数据 + 多种数据类型: 多进程结果必须与原函数直接调用一致。"""
        tmp = tempfile.mkdtemp(prefix='autoxd_msp_types_')
        self.addCleanup(shutil.rmtree, tmp, True)
        mod_path = os.path.join(tmp, 'msp_types_helper.py')
        with open(mod_path, 'w', encoding='utf-8') as f:
            f.write('''# -*- coding: utf-8 -*-
import numpy as np
import pandas as pd

def calc_df(df):
    out = df.copy()
    out['y'] = out['i'] * 2 + out['f']
    out['label'] = out['s'] + '_ok'
    out['flag2'] = out['flag'].map(lambda x: not x)
    return out

def calc_list(items):
    out = []
    for x in items:
        if isinstance(x, bool):
            out.append(not x)
        elif isinstance(x, int):
            out.append(x * 2)
        elif isinstance(x, float):
            out.append(x + 0.5)
        elif isinstance(x, str):
            out.append(x + '!')
        elif isinstance(x, dict):
            out.append({'k': x.get('k'), 'v': x.get('v', 0) + 1})
        elif isinstance(x, list):
            out.append(x + ['x'])
        else:
            out.append(x)
    return out

def calc_series(s):
    return s * 2 + 1

def calc_array(arr):
    return arr * 2

def calc_dict(items):
    return {str(x): x * x for x in items}
''')
        import importlib.util
        spec = importlib.util.spec_from_file_location('msp_types_helper', mod_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        # 1) 大 DataFrame，多种列类型 + 非默认索引
        n = 30000
        rng = np.random.RandomState(20261216)
        cat = ['a', 'b', 'c'] * (n // 3)
        df = pd.DataFrame({
            'i': np.arange(n, dtype=np.int64),
            'f': rng.randn(n),
            's': ['股票_%d' % (i % 1000) for i in range(n)],
            'flag': (np.arange(n) % 2 == 0),
            'dt': pd.date_range('2026-01-01', periods=n, freq='T'),
            'cat': pd.Categorical(cat),
        }, index=pd.Index(['r%06d' % i for i in range(n)]))
        df.loc[5, 'f'] = np.nan
        expected_df = mod.calc_df(df)
        got_df = msp_module.run_fn(mod.calc_df, df, mod_path, 4)
        self.assertIsInstance(got_df, pd.DataFrame)
        pd.testing.assert_frame_equal(got_df, expected_df)

        # 2) 大 list，元素类型混合(含 bool/int/float/str/dict/list/None)
        pattern = [1, 2.5, 'abc', {'k': 1, 'v': 2}, [1, 2], None, True, False]
        items = pattern * (40000 // len(pattern))
        expected_list = mod.calc_list(items)
        got_list = msp_module.run_fn(mod.calc_list, items, mod_path, 4)
        self.assertIsInstance(got_list, list)
        self.assertEqual(got_list, expected_list)
        self.assertEqual([type(x) for x in got_list],
                         [type(x) for x in expected_list])

        # 3) Series
        n_s = 15000
        s = pd.Series(np.arange(n_s, dtype=np.float64) * 0.5,
                      index=['s%05d' % i for i in range(n_s)], name='val')
        expected_s = mod.calc_series(s)
        got_s = msp_module.run_fn(mod.calc_series, s, mod_path, 3)
        self.assertIsInstance(got_s, pd.Series)
        pd.testing.assert_series_equal(got_s, expected_s)

        # 4) ndarray
        arr = np.arange(15000 * 3, dtype=np.int32).reshape(15000, 3)
        expected_a = mod.calc_array(arr)
        got_a = msp_module.run_fn(mod.calc_array, arr, mod_path, 3)
        self.assertIsInstance(got_a, np.ndarray)
        self.assertEqual(got_a.dtype, expected_a.dtype)
        np.testing.assert_array_equal(got_a, expected_a)

        # 5) dict 结果合并
        nums = list(range(12000))
        expected_d = mod.calc_dict(nums)
        got_d = msp_module.run_fn(mod.calc_dict, nums, mod_path, 3)
        self.assertIsInstance(got_d, dict)
        self.assertEqual(got_d, expected_d)


class StockTest(unittest.TestCase):
    def setUp(self):
        self._old_cache = stock.CACHE_DIR
        self._old_hisdat = stock.HISDAT_CACHE_DIR
        self.tmp = tempfile.mkdtemp(prefix='autoxd_stock_')
        stock.CACHE_DIR = os.path.join(self.tmp, 'cache')
        stock.HISDAT_CACHE_DIR = os.path.join(stock.CACHE_DIR, 'hisdat')

    def tearDown(self):
        stock.CACHE_DIR = self._old_cache
        stock.HISDAT_CACHE_DIR = self._old_hisdat
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_code_and_price_basics(self):
        self.assertEqual(stock.IsShangHai('600000'), 1)
        self.assertEqual(stock.IsShangHai('688001'), 1)
        self.assertEqual(stock.IsShangHai('000001'), 0)
        self.assertTrue(stock.IsZhongXiaoBan('002001'))
        self.assertFalse(stock.IsZhongXiaoBan('000001'))
        self.assertTrue(stock.IsChuanYeBan('300001'))
        self.assertTrue(stock.IsCode('600000'))
        self.assertFalse(stock.IsCode('60000'))
        self.assertFalse(stock.IsCode('60000a'))
        self.assertTrue(stock.IsZhiShuCode('999999'))
        self.assertFalse(stock.IsZhiShuCode('600000'))
        self.assertEqual(stock.getMainBanCode('688001'), myenum.DaPan.kechuanban)
        self.assertEqual(stock.getMainBanCode('300001'), myenum.DaPan.chuangyeban)
        self.assertEqual(stock.getMainBanCode('600000'), myenum.DaPan.shanghai)
        self.assertEqual(stock.getMainBanCode('002001'), myenum.DaPan.zhongxiao)
        self.assertEqual(stock.getMainBanCode('000001'), myenum.DaPan.shengzheng)
        self.assertEqual(stock.ZhengFu(10.0, 11.0), 0.1)
        self.assertEqual(stock.ZhangFu(11.0, 10.0), 0.1)
        self.assertEqual(stock.SYL(10.0, 2.0), 5.0)
        self.assertEqual(stock.SYL(-1.0, 2.0), 0.005)
        self.assertEqual(stock.SYL(10.0, 0), -0.01)
        self.assertEqual(stock.PE(100.0, 10.0), 10.0)
        self.assertAlmostEqual(stock.calc_PEG(10.0, 0.1), 1.0)
        self.assertAlmostEqual(stock.calc_CAGR(pd.Series([10.0, 11.0])), 0.1)
        self.assertTrue(np.isnan(stock.calc_CAGR(pd.Series([10.0, np.nan]))))
        self.assertEqual(stock.GetCodeName('510050'), '50ETF')
        self.assertEqual(stock.getGanCodeName('not_exist'), '新股')
        self.assertEqual(stock.get_dapan_codes(), myenum.DaPan.all_codes)
        self.assertEqual(stock.get_etf_codes(), myenum.ETF.all_codes)
        codes = stock.get_codes(flag=myenum.exclude_st | myenum.exclude_beizhen, n=3)
        self.assertEqual(len(codes), 3)
        self.assertTrue(all(len(str(c)) == 6 for c in codes))
        self.assertIsInstance(stock.get_gan_codes(), (list, np.ndarray))

    def test_technical_indicators(self):
        df = _sample_daily(120)
        closes = df['c'].values
        highs = df['h'].values
        lows = df['l'].values
        self.assertEqual(len(stock.MA(closes, 5)), 120)
        self.assertEqual(len(stock.getMAs(closes, [5, 10])), 2)
        self.assertEqual(len(stock.RSI(closes, 12)), 120)
        macd, signal, hist = stock.MACD(closes)
        self.assertEqual(len(macd), 120)
        self.assertEqual(len(stock.WILLR(highs, lows, closes)), 120)
        self.assertEqual(len(stock.OBV(closes, df['v'].values)), 120)
        upper, mid, lower = stock.BOLL(closes)
        self.assertEqual(len(upper), 120)
        old_err = np.geterr()
        try:
            up2, mid2, low2 = stock.TDX_BOLL(closes)
            self.assertEqual(len(up2), 120)
            up3, mid3, low3, w = stock.TDX_BOLL2(closes)
            self.assertEqual(len(w), 120)
        finally:
            np.seterr(**old_err)
        self.assertEqual(len(stock.BOLLW(upper, lower, closes)), 120)
        self.assertEqual(len(stock.ATR(highs, lows, closes)), 120)
        self.assertEqual(len(stock.TDX_ADX(highs, lows, closes)), 120)
        self.assertEqual(len(stock.ADX(highs, lows, closes)), 120)
        self.assertEqual(len(stock.ADXR(highs, lows, closes)), 120)
        self.assertEqual(len(stock.DX(highs, lows, closes)), 120)
        four = stock.FOUR(closes)
        self.assertEqual(len(four), 120)
        self.assertTrue(np.isnan(four[:60]).all())
        chips = stock.calcChips(df.tail(30).assign(v=1.0))
        self.assertGreaterEqual(len(chips), 30)
        self.assertEqual(list(chips.columns), [0, 1])
        poss = stock.boll_poss(upper, mid, lower)
        self.assertEqual(len(poss), 5)
        u = np.array([11.0, 12.0, 13.0])
        m = np.array([10.0, 11.0, 12.0])
        l = np.array([9.0, 10.0, 11.0])
        c = np.array([10.5, 11.5, 12.5])
        self.assertEqual(stock.calc_boll_left(u, m, l, c), 0)
        g = stock.GuiYiHua(pd.Series([2.0, 4.0]))
        self.assertEqual(g.tolist(), [0.5, 1.0])
        self.assertEqual(stock.GuiYiHua(np.array([2.0, 4.0])).tolist(), [0.5, 1.0])
        self.assertAlmostEqual(stock.df_zhangfu(pd.DataFrame({'c': [1.0, 2.0]})).iloc[1]['zhangfu'], 1.0)

    def test_calc_chips_tdx_logic(self):
        # 单日 [10.00, 10.05]：有效档位 10.01~10.04，
        # 中点为 10.03，筹码占比归一化后应为 10.04:0, 10.03:2/3, 10.02:1/3, 10.01:0
        idx = pd.DatetimeIndex(['2026-01-05'])
        df = pd.DataFrame({'h': [10.05], 'l': [10.00], 'c': [10.03], 'v': [1.0]}, index=idx)
        chips = stock.calcChips(df)
        np.testing.assert_allclose(chips[0].to_numpy(), [10.04, 10.03, 10.02, 10.01])
        np.testing.assert_allclose(chips[1].to_numpy(), [0.0, 2.0 / 3.0, 1.0 / 3.0, 0.0], atol=1e-12)
        self.assertAlmostEqual(chips[1].sum(), 1.0)

        # 第二日旧筹码按换手率衰减，新筹码按 TDX 三角分布落入区间档位
        idx2 = pd.DatetimeIndex(['2026-01-05', '2026-01-06'])
        df2 = pd.DataFrame({
            'h': [10.04, 20.04], 'l': [10.00, 20.00],
            'c': [10.02, 20.02], 'v': [10.0, 10.0],
        }, index=idx2)
        chips2 = stock.calcChips(df2)
        by_price = dict(zip(chips2[0].round(2), chips2[1]))
        total2 = 0.1425  # 旧 .075*0.9 + 新 .075
        self.assertAlmostEqual(by_price[10.02], 0.0225 / total2, places=12)
        self.assertAlmostEqual(by_price[10.03], 0.0450 / total2, places=12)
        self.assertAlmostEqual(by_price[20.01], 0.0250 / total2, places=12)
        self.assertAlmostEqual(by_price[20.02], 0.0500 / total2, places=12)
        self.assertAlmostEqual(chips2[1].sum(), 1.0)

        # 空数据/无有效档位
        self.assertEqual(list(stock.calcChips(pd.DataFrame(columns=['h', 'l', 'c', 'v'])).columns), [0, 1])

    def test_fenshi_and_zigzag(self):
        close = np.array([10.0 + np.sin(i / 2.0) for i in range(40)])
        zz = stock.ZigZag(close, percent=5)
        self.assertGreaterEqual(len(zz), 2)
        self.assertEqual(int(zz[0][0]), 0)
        self.assertEqual(int(zz[-1][0]), 39)
        self.assertEqual(stock.analyzeZZ(np.array([[0, 10.0], [1, 12.0]]))[0], 0)
        y0, y1 = stock.analyzeZZ(np.array([[0, 10.0], [2, 12.0], [4, 9.0]]))
        self.assertAlmostEqual(y0, 0.2)
        self.assertAlmostEqual(y1, -0.25)
        self.assertAlmostEqual(stock.analyzeZZSlope(np.array([[0, 10.0], [2, 12.0]])), 0.1)
        df = pd.DataFrame({'c': [10.0, 12.0, 9.0]},
                          index=pd.DatetimeIndex(['2026-01-01', '2026-01-02', '2026-01-03']))
        df_long = pd.DataFrame({'c': close}, index=pd.date_range('2026-01-01', periods=len(close)))
        dfzz = stock.zz_to_dfzz(zz, df_long)
        self.assertEqual(dfzz.shape[1], 1)
        f = pd.DataFrame({'p': [10.0, 11.0, 12.0], 'v': [100.0, 100.0, 100.0]})
        out = stock.FENSHI_BIAS(f.copy())
        self.assertIn('avg', out.columns)
        self.assertIn('bias', out.columns)
        self.assertAlmostEqual(out['avg'].iloc[0], 10.0)
        self.assertAlmostEqual(out['bias'].iloc[0], 0.0)

    def test_fuquan_and_volume_functions(self):
        idx = pd.DatetimeIndex(['2026-01-05', '2026-01-06', '2026-01-07'])
        df = pd.DataFrame({'o': [10., 10., 10.5], 'h': [10.5, 10.2, 11.0],
                           'l': [9.8, 9.8, 10.2], 'c': [10., 10., 11.],
                           'v': [100., 100., 100.]}, index=idx)
        fh = pd.DataFrame([[0, 10, '2026-01-06', 0, 0]])
        out = stock.calc_fuquan_use_fenhong(df, fh)
        np.testing.assert_allclose(out['c'].values, [9.0, 10.0, 11.0])
        self.assertEqual(len(stock.calc_fuquan_use_fenhong(df, pd.DataFrame())), 3)
        # 10送10 -> 除权日前因子 0.5
        fh2 = pd.DataFrame([[10, 0, '2026-01-06']])
        out2 = stock.calc_fuquan_use_fenhong(df, fh2)
        np.testing.assert_allclose(out2['c'].values, [5.0, 10.0, 11.0])
        # 股本变动 -> 换手率
        gb = pd.DataFrame({'变动后流通A股(股)': ['1亿', '2亿']},
                          index=pd.DatetimeIndex(['2025-12-01', '2026-01-06']))
        df2 = pd.DataFrame({'c': [10., 10., 10.], 'v': [10000., 10000., 10000.]}, index=idx)
        out3 = stock.convertVolToStockTrunover(df2, gb.copy())
        self.assertAlmostEqual(out3['v'].iloc[0], 0.5)
        self.assertAlmostEqual(out3['v'].iloc[2], 0.5)
        # five-minute path data source
        f = os.path.join(self.tmp, '600000.csv')
        pd.DataFrame({'datetime': ['2026-01-05 09:35', '2026-01-05 09:40'],
                      'o': [10, 10.1], 'h': [10.2, 10.3], 'l': [9.9, 10.0],
                      'c': [10.1, 10.2], 'v': [100, 200]}).to_csv(f, index=False)
        five = stock.getFiveHisdatDf('600000', method='path', path=self.tmp)
        self.assertEqual(len(five), 2)
        self.assertEqual(five.index[0], pd.Timestamp('2026-01-05 09:35'))
        with mock.patch.object(stock.tdx, 'getFive', return_value=five.copy()):
            got = stock.getFiveHisdatDf('600000', method='tdx')
            self.assertEqual(len(got), 2)

    def test_cache_provider_and_calculations(self):
        idx = pd.DatetimeIndex(['2026-01-05', '2026-01-06', '2026-01-07'])
        df = pd.DataFrame({'o': [10., 10.5, 11.], 'h': [10.2, 10.8, 11.5],
                           'l': [9.8, 10.2, 10.8], 'c': [10., 10.5, 11.],
                           'v': [100., 100., 100.]}, index=idx)
        stock.save_hisdat_cache('600000', df)
        self.assertTrue(os.path.isfile(stock.hisdat_cache_path('600000')))
        got = stock.getHisdatDataFrame('600000')
        self.assertEqual(len(got), 3)
        got2 = stock.getHisdatDataFrame('600000', '2026-01-06', '2026-01-07')
        self.assertEqual(len(got2), 2)
        got3 = stock.getHisdatDataFrame('600000', start_day='2026-01-06')
        self.assertEqual(len(got3), 2)
        got4 = stock.getHisdatDataFrame('600000', end_day='2026-01-06')
        self.assertEqual(len(got4), 2)
        self.assertEqual(len(stock.getHisdatDataFrame('不存在的板块')), 0)
        path = stock.hisdat_cache_path('东数西算(算力)')
        self.assertTrue(os.path.basename(path).endswith('.pkl'))
        self.assertTrue(os.path.isdir(os.path.dirname(stock.cache_path('meta', 'x.pkl'))))

        # fallback 到 getHisdatDf 并保存快照
        with mock.patch.object(stock, 'getHisdatDf', return_value=df) as fn:
            got5 = stock.getHisdatDataFrame('600001')
            self.assertEqual(len(got5), 3)
            self.assertTrue(os.path.isfile(stock.hisdat_cache_path('600001')))
            fn.assert_called_once()
        with mock.patch.object(stock, 'getHisdatDf', side_effect=RuntimeError('bad')):
            self.assertEqual(len(stock.getHisdatDataFrame('600002')), 0)

        # dump snapshot 跳过失败/空数据
        def fake_get(code, **kwargs):
            if code == '600002':
                return df
            if code == '600003':
                return pd.DataFrame()
            raise RuntimeError('bad')
        with mock.patch.object(stock, 'getHisdatDf', side_effect=fake_get):
            n = stock.dump_hisdat_snapshot(['600002', '600003', '600004'], verbose=False)
            self.assertEqual(n, 1)
            self.assertTrue(os.path.isfile(stock.hisdat_cache_path('600002')))

        # 板块指数计算
        getter = {
            'A': pd.DataFrame({'c': [10., 11., 12.]}, index=idx),
            'B': pd.DataFrame({'c': [20., 20., 18.]}, index=idx),
        }
        s = stock.calc_bankuai_zhishu(['A', 'B'], '2026-01-05', '2026-01-07',
                                      [100.0, 50.0], lambda code: getter[code].copy())
        np.testing.assert_allclose(s.values, [1.0, 1.05, 1.05])
        empty = stock.calc_bankuai_zhishu([], '2026-01-05', '2026-01-07', [])
        self.assertTrue(empty.empty)

        # summary_bankuai_zhangfu
        with mock.patch.object(stock, 'getHisdatDataFrame',
                               side_effect=lambda c, a='', b='': getter[c]):
            res = stock.summary_bankuai_zhangfu(['A', 'B'], '2026-01-07')
            self.assertEqual(len(res), 2)
            self.assertIn('type', res.columns)

        # BETA / get_onecode_beta / getFenshiDf
        s1 = pd.Series(np.linspace(10, 11, 20), index=pd.date_range('2026-01-01', periods=20))
        s2 = pd.Series(np.linspace(20, 21, 20), index=pd.date_range('2026-01-01', periods=20))
        beta = stock.BETA(s1, s2)
        self.assertEqual(set(beta.columns), {'beta', 'stock', 'zhishu'})
        getter2 = dict(getter)
        getter2['手机游戏'] = getter['A']
        with mock.patch.object(stock, 'getHisdatDataFrame',
                               side_effect=lambda c, *a: getter2.get(c, pd.DataFrame())):
            beta_df = stock.get_onecode_beta('A', '2026-01-01')
            self.assertIn('beta', beta_df.columns)
        with mock.patch.object(stock, 'getHisdatDataFrame', return_value=pd.DataFrame()):
            self.assertIsNone(stock.get_onecode_beta('A', '2026-01-01'))

    def test_time_helpers(self):
        with mock.patch.object(agl, 'CurDay', return_value='2026-01-05'), \
                mock.patch.object(agl, 'getCurTime', return_value='2026-01-05 10:00:00'):
            self.assertTrue(stock.is_trade_session())
            self.assertFalse(stock.is_lunch_break())
            self.assertTrue(stock.is_livetime())
        with mock.patch.object(agl, 'CurDay', return_value='2026-01-05'), \
                mock.patch.object(agl, 'getCurTime', return_value='2026-01-05 12:00:00'):
            self.assertTrue(stock.is_trade_session())
            self.assertTrue(stock.is_lunch_break())
            self.assertFalse(stock.is_livetime())
        with mock.patch.object(agl, 'CurDay', return_value='2026-01-05'), \
                mock.patch.object(agl, 'getCurTime', return_value='2026-01-05 15:30:00'):
            self.assertFalse(stock.is_trade_session())
        self.assertIsInstance(stock.IsKaiPan(), bool)
        self.assertIsInstance(stock.IsShouPan(), bool)

    def test_data_sources_custom(self):
        idx = pd.DatetimeIndex(['2026-01-05', '2026-01-06'])
        df = pd.DataFrame({'o': [10., 11.], 'h': [11., 12.], 'l': [9., 10.],
                           'c': [10.5, 11.5], 'v': [100., 200.]}, index=idx)
        five = pd.DataFrame({'o': [10., 11.], 'h': [11., 12.], 'l': [9., 10.],
                             'c': [10.5, 11.5], 'v': [100., 200.]}, index=idx)
        old_mode = stock.DataSources.data_mode
        old_fn = stock.datasource_fn
        old_fh = stock.getFenHong
        try:
            stock.DataSources.data_mode = stock.DataSources.datafrom.custom
            stock.datasource_fn = lambda code, t: five if t == '5' else df
            stock.getFenHong = lambda code: pd.DataFrame([])
            d = stock.DataSources.getHisdatPanl(['600000'], ('2026-01-05', '2026-01-06'))
            self.assertIn('600000', d)
            self.assertEqual(len(d['600000']), 2)
            d5 = stock.DataSources.getFiveMinHisdatPanl(
                ['600000'], ('2026-01-05', '2026-01-06'))
            self.assertEqual(len(d5['600000']), 2)
        finally:
            stock.DataSources.data_mode = old_mode
            stock.datasource_fn = old_fn
            stock.getFenHong = old_fh

    def test_data_store_adapter(self):
        tmp = tempfile.mkdtemp(prefix='autoxd_db_')
        self.addCleanup(shutil.rmtree, tmp, True)
        old_env = os.environ.get('AUTOXD_STOCK_DB')
        os.environ['AUTOXD_STOCK_DB'] = os.path.join(tmp, 'stock.db')
        try:
            # clean thread-local connections if any
            for attr in ('_db_local', '_fund_db_local'):
                local = getattr(mysql, attr, None)
                db = getattr(local, 'db', None) if local else None
                if db is not None:
                    try:
                        db.conn.close()
                    except Exception:
                        pass
                    try:
                        delattr(local, 'db')
                    except Exception:
                        pass
            mysql._schema_ready.clear()
            self.assertTrue(mysql.check_mysql())
            self.assertEqual(mysql.get_db_path(), os.environ['AUTOXD_STOCK_DB'])
            rows = [
                ('600000', '2026-01-05', 10.0, 10.5, 9.8, 10.2, 1000.0),
                ('600000', '2026-01-06', 10.2, 10.6, 10.0, 10.5, 1200.0),
                ('000001', '2026-01-05', 12.0, 12.3, 11.8, 12.1, 2000.0),
            ]
            self.assertEqual(mysql.putHisdatRows(rows), 3)
            mysql.putHisdatRow('600000', '2026-01-06', 10.2, 10.7, 10.0, 10.6, 1300.0)
            df = mysql.getHisdat('600000')
            self.assertEqual(len(df), 2)
            self.assertEqual(df['c'].tolist(), [10.2, 10.6])
            self.assertEqual(len(mysql.getHisdat('600000', '2026-01-06', '2026-01-07')), 1)
            self.assertEqual(mysql.getLastHisdatDay('600000'), '2026-01-06')
            self.assertEqual(mysql.get_codes(), ['000001', '600000'])
            self.assertEqual(mysql.createStockDb().getCurrentPrice('600000'), 10.6)
            self.assertEqual(mysql.createStockDb().getCurrentPrice('999999'), 20.0)
            self.assertEqual(mysql.createStockDb().getFenshi('600000', '2026-01-05'), [])
            self.assertEqual(stock.getKlineLastDay(), '2026-01-06')
            self.assertEqual(len(stock.getHisdatDf('600000', method='mysql', is_fuquan=False)), 2)

            mysql.createFundFetchLog()
            fr = {'code': '000001', 'code_name': '测试基金𠮷', 'report_date': '2020-09-30',
                  'ranking': 1, 'stock_symbol': '002127', 'stock_name': '南极电商',
                  'ratio': 7.84, 'stock_num': 2267.36, 'market_value': 39134.6}
            self.assertEqual(mysql.putFundRows([fr]), 1)
            fr['ratio'] = 8.0
            self.assertEqual(mysql.putFundRow(fr), 1)
            fund = mysql.getFund()
            self.assertEqual(len(fund), 1)
            self.assertEqual(fund.iloc[0]['ratio'], 8.0)
            self.assertEqual(mysql.getFundCodes(), {'000001'})
            mysql.putFundFetchLog('000001', '2026-09-30', 1, 2)
            mysql.putFundFetchLog('000002', '2026-09-30', -1, 0)
            self.assertEqual(mysql.getFetchedCodes('2026-09-30'), {'000001'})
            mysql.putFundFetchLogs(['000002', '000003'], '2026-09-30', 0, 0)
            self.assertEqual(mysql.getFetchedCodes('2026-09-30'),
                             {'000001', '000002', '000003'})
            self.assertIsNone(mysql.createStockDb().ExecSql('commit'))
        finally:
            for attr in ('_db_local', '_fund_db_local'):
                local = getattr(mysql, attr, None)
                db = getattr(local, 'db', None) if local else None
                if db is not None:
                    try:
                        db.conn.close()
                    except Exception:
                        pass
                    try:
                        delattr(local, 'db')
                    except Exception:
                        pass
            if old_env is None:
                os.environ.pop('AUTOXD_STOCK_DB', None)
            else:
                os.environ['AUTOXD_STOCK_DB'] = old_env
            mysql._schema_ready.clear()


class MiscLibTest(unittest.TestCase):
    def test_sign_observation(self):
        old = sign_observation.is_allow
        try:
            sign_observation.is_allow = False
            self.assertTrue(sign_observation.assemble(True, True, 1))
            self.assertFalse(sign_observation.assemble(True, False))
        finally:
            sign_observation.is_allow = old
        tmp = tempfile.mkdtemp(prefix='autoxd_so_')
        self.addCleanup(shutil.rmtree, tmp, True)
        fn = os.path.join(tmp, 'sample.py')
        with open(fn, 'w', encoding='utf-8') as f:
            f.write('def f():\n    r = assemble(1<2, 3<4)\n')
        sign_observation.init()
        got = sign_observation._getFunctionArgs(fn, 2, 'assemble')
        self.assertEqual([x.strip() for x in got], ['r = 1<2', '3<4'])
        self.assertEqual(sign_observation._getFunctionArgs(fn, 2, 'assemble'), got)
        self.assertGreater(len(sign_observation._CACHE), 0)
        sign_observation.init()
        self.assertEqual(len(sign_observation._CACHE), 0)

    def test_fenhong_convert(self):
        df = pd.DataFrame([
            {'code': '600000', '分红方案说明': '10送1.2转增2.4股派3.45元(含税)',
             'A股除权除息日': '2026-06-01'},
            {'code': '600001', '分红方案说明': '10派2元(含税)',
             'A股除权除息日': '2026-06-02'},
            {'code': '600002', '分红方案说明': '不分配',
             'A股除权除息日': '2026-06-03'},
            {'code': '600003', '分红方案说明': '10派1元(含税)',
             'A股除权除息日': 'bad-date'},
        ])
        out = fenhong._convert_fenhong(df)
        self.assertEqual(len(out), 2)
        self.assertAlmostEqual(float(out.iloc[0, 0]), 3.6)
        self.assertAlmostEqual(float(out.iloc[0, 1]), 3.45)
        self.assertEqual(out.iloc[0, 2], '2026-06-01')
        self.assertEqual(out.iloc[1, 3], '600001')
        table = fenhong.FenHongTable()
        one = table.getOne('600000')
        self.assertIsInstance(one, pd.DataFrame)
        chg = fenhong.AStockChangeTable()
        self.assertIsInstance(chg.getOne('600000'), pd.DataFrame)

    def test_strategy_common(self):
        idx = pd.DatetimeIndex(['2026-01-02', '2026-01-01', '2026-01-02'])
        df = pd.DataFrame({'open': [1., 2., 3.], 'high': [1., 2., 3.],
                           'low': [1., 2., 3.], 'close': [1., 2., 4.],
                           'vol': [1., 2., 3.]}, index=idx)
        out = strategy_common._normalize_ohlc(df)
        self.assertEqual(list(out.columns), ['o', 'c', 'h', 'l', 'v'])
        self.assertTrue(out.index.is_monotonic_increasing)
        self.assertEqual(out.loc['2026-01-02', 'c'], 4.0)
        self.assertIsNone(strategy_common._normalize_ohlc(None))
        with self.assertRaises(ValueError):
            strategy_common._normalize_ohlc(pd.DataFrame({'x': [1.0]}))

        class FakeApi(object):
            def __init__(self):
                self.calls = 0

            def get_security_bars(self, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    return [{'datetime': '2026-01-02', 'open': 1., 'close': 2.,
                             'high': 3., 'low': 0.5, 'vol': 10.},
                            {'datetime': '2026-01-01', 'open': 1., 'close': 2.,
                             'high': 3., 'low': 0.5, 'vol': 10.}]
                return []

            def to_df(self, data):
                return pd.DataFrame(data)

        with mock.patch.object(warp_pytdx, 'create', return_value=FakeApi()):
            out = strategy_common._fetch_pytdx_raw('600000', max_pages=2)
            self.assertEqual(len(out), 2)
            self.assertEqual(list(out.columns), ['o', 'c', 'h', 'l', 'v'])

        class EmptyApi(object):
            def get_security_bars(self, **kwargs):
                return []

        with mock.patch.object(warp_pytdx, 'create', return_value=EmptyApi()):
            with self.assertRaises(RuntimeError):
                strategy_common._fetch_pytdx_raw('600000')

    def test_publish_and_report(self):
        self.assertEqual(policy_report.df_to_html_table(None), '<p>no data</p>')
        html = policy_report.df_to_html_table(pd.DataFrame([['a', 1], ['b', 2]]))
        self.assertIn('<table', html.lower())
        self.assertIn('a', html)
        self.assertIn('2', html)
        tmp = tempfile.mkdtemp(prefix='autoxd_pub_')
        old_cwd = os.getcwd()
        try:
            os.chdir(tmp)
            p = publish.Publish(explicit=True, is_run_shell=False)
            self.assertTrue(publish.IsPublish(p))
            p.plot([1, 2, 3], [1, 4, 9])
            p.title('demo')
            p.save()
            p.publish()
            files = os.listdir(os.path.join(tmp, 'html'))
            self.assertTrue(any(f.endswith('.png') for f in files))
            self.assertTrue(any(f.endswith('.html') for f in files))
        finally:
            sys.stdout = sys.__stdout__
            os.chdir(old_cwd)
            shutil.rmtree(tmp, ignore_errors=True)

    def test_warp_pytdx_and_kline_backfill(self):
        self.assertFalse(warp_pytdx.DataIsValid(pd.DataFrame([[None]])))
        self.assertTrue(warp_pytdx.DataIsValid(pd.DataFrame({'a': [1]})))

        class Api(object):
            def to_df(self, data):
                return pd.DataFrame(data)

        self.assertIsNone(warp_pytdx._valid_df(Api(), None))
        self.assertIsNone(warp_pytdx._valid_df(Api(), [[None]]))
        df = warp_pytdx._valid_df(Api(), [[1, 2]])
        self.assertEqual(df.shape, (1, 2))

        self.assertEqual(kline_backfill.to_bs_code('600000'), 'sh.600000')
        self.assertEqual(kline_backfill.to_bs_code('000001'), 'sz.000001')
        self.assertEqual(kline_backfill.to_bs_code('sh.600000'), 'sh.600000')
        self.assertEqual(kline_backfill.to_bs_code('300001'), 'sz.300001')
        self.assertIsNone(kline_backfill.to_bs_code('abc'))

        # 用临时 SQLite 测试 insert_missing/repair_rows/swap_invalid
        tmp = tempfile.mkdtemp(prefix='autoxd_kb_')
        self.addCleanup(shutil.rmtree, tmp, True)
        old_env = os.environ.get('AUTOXD_STOCK_DB')
        os.environ['AUTOXD_STOCK_DB'] = os.path.join(tmp, 'stock.db')
        try:
            for attr in ('_db_local', '_fund_db_local'):
                local = getattr(mysql, attr, None)
                db = getattr(local, 'db', None) if local else None
                if db is not None:
                    try:
                        db.conn.close()
                    except Exception:
                        pass
                    try:
                        delattr(local, 'db')
                    except Exception:
                        pass
            mysql._schema_ready.clear()
            db = mysql.createStockDb()
            idx = pd.DatetimeIndex(['2026-01-05', '2026-01-06'])
            bs_df = pd.DataFrame({'o': [10., 11.], 'h': [10.5, 11.5],
                                  'l': [9.8, 10.5], 'c': [10.2, 11.2],
                                  'v': [100., 200.], 'a': [1000., 2000.]}, index=idx)
            self.assertEqual(kline_backfill.insert_missing(
                db, '600000', bs_df, [idx[0]], apply=False), 1)
            self.assertEqual(len(mysql.getHisdat('600000')), 0)
            self.assertEqual(kline_backfill.insert_missing(
                db, '600000', bs_df, [idx[0]], apply=True), 1)
            self.assertEqual(len(mysql.getHisdat('600000')), 1)
            self.assertEqual(kline_backfill.repair_rows(
                db, '600000', mysql.getHisdat('600000'), bs_df, [idx[0]], apply=True), 1)
            db.cursor.execute(
                'insert into kline (stock_code,kline_time,kline_open,kline_high,'
                'kline_low,kline_close,kline_volume) values (?,?,?,?,?,?,?)',
                ('600001', '2026-01-05', 13.0, 12.0, 12.5, 12.1, 100.0))
            db.conn.commit()
            self.assertEqual(kline_backfill.swap_invalid(db, apply=True), 1)
            row = db.ExecSql("select kline_open,kline_high,kline_low,kline_close "
                             "from kline where stock_code='600001'")[0]
            self.assertEqual(row, (12.0, 13.0, 12.1, 12.5))
        finally:
            for attr in ('_db_local', '_fund_db_local'):
                local = getattr(mysql, attr, None)
                db = getattr(local, 'db', None) if local else None
                if db is not None:
                    try:
                        db.conn.close()
                    except Exception:
                        pass
                    try:
                        delattr(local, 'db')
                    except Exception:
                        pass
            if old_env is None:
                os.environ.pop('AUTOXD_STOCK_DB', None)
            else:
                os.environ['AUTOXD_STOCK_DB'] = old_env
            mysql._schema_ready.clear()

    def test_strategy_logic(self):
        # boll fencang 纯函数
        self.assertAlmostEqual(boll_fencang.calcYinKui(9.0, 10.0), -0.1)
        s = boll_fencang.BollFenCangKline(None, is_backtesting=True)
        s.setParams()
        self.assertAlmostEqual(s._Fire(-0.06), 0.05)
        self.assertEqual(s._Fire(-0.06), 0.0)
        self.assertAlmostEqual(s._Fire(-0.13), 0.07)

        # 策略公共工具与基础回调
        df = _sample_daily(300)
        with mock.patch.object(stock, 'FOUR', return_value=np.linspace(-0.5, 0.5, 300)):
            s4 = four_bottom.Strategy_FourBottom(None, is_backtesting=True)
            s4.setParams()
            s4.OnCalcTech(df, None)
            self.assertIn('four', s4.calc_tech)
            self.assertEqual(len(s4.calc_tech['low']), 300)
            s4c = four_chengben.Strategy_FourChengBen(None, is_backtesting=True)
            s4c.setParams()
            s4c.OnCalcTech(df, None)
            self.assertIn('flat', s4c.calc_tech)
            self.assertIn('four_low', s4c.calc_tech)

        # lowvol_lowprice 打分与回测
        idx = pd.bdate_range('2025-01-01', periods=160)
        C = pd.DataFrame({
            'A': np.linspace(10, 12, 160) + np.sin(np.arange(160)),
            'B': np.linspace(20, 22, 160),
            'C': np.linspace(5, 4, 160),
        }, index=idx)
        V = pd.DataFrame(100.0, index=idx, columns=C.columns)
        RAW = pd.DataFrame(10.0, index=idx, columns=C.columns)
        score = lowvol_lowprice.calc_score(C, V, RAW, vol_win=20)
        self.assertTrue(score.iloc[-1].notna().all())
        curve, log = lowvol_lowprice.backtest(
            C, C, C + 0.1, C - 0.1, score, idx[130], idx[-1], top=2, rebalance=5)
        self.assertIsInstance(curve, pd.Series)
        self.assertGreater(len(curve), 0)
        self.assertGreater(len(log), 0)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            lowvol_lowprice.report(curve, '测试')
        self.assertIn('测试', out.getvalue())


if __name__ == '__main__':
    unittest.main()
