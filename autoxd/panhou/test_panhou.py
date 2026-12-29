# -*- coding: utf-8 -*-
"""panhou 模块单元测试(不访问网络/THS/MySQL, 不修改真实缓存)。

运行:
    python -m unittest autoxd.panhou.test_panhou -v
    python -m pytest autoxd/panhou/test_panhou.py -q
"""
import datetime
import importlib.util
import io
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

import numpy as np
import pandas as pd
from bs4 import BeautifulSoup

PANHOU_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(PANHOU_DIR, '..', '..'))
for _p in (PANHOU_DIR, ROOT_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import geometry
import read_tdxcodes as rd
import after_hours_hisdat as ah
import thsstockinfo
import huge_dict as hdmod
import grabThsWebStockInfo as g
import backfill_concepts as bc
import gen_stock_pinyin as gp
import bankuai_zhishu as bkz
import policy_fouravg_func as policy
import test_four_avg as tfa
import migrate_mysql_to_sqlite as mig
from autoxd import stock


def _load_panhou_fenhong():
    path = os.path.join(PANHOU_DIR, 'fenhong.py')
    spec = importlib.util.spec_from_file_location('panhou_fenhong', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class GeometryTest(unittest.TestCase):
    def test_basic_geometry(self):
        self.assertEqual(geometry.CutOff(150), 100)
        self.assertEqual(geometry.CutOff(-150), -100)
        self.assertEqual(geometry.CutOff(30), 30)
        self.assertEqual(geometry.getTwoPointDistance([0, 0], [3, 4]), 5)
        self.assertEqual(geometry.getTriangleArea([[0, 0], [4, 0], [0, 3]]), 6)
        self.assertAlmostEqual(geometry.getFourPointArea([[0, 0], [0, 4], [4, 0], [4, 4]]), 16)

    def test_intersection_angle_and_side(self):
        p = geometry.comput_intersec(np.array([[0, 0], [2, 2]]),
                                     np.array([[0, 2], [2, 0]]))
        self.assertAlmostEqual(p[0], 1.0)
        self.assertAlmostEqual(p[1], 1.0)
        angle, side = geometry.getTwoLineAngle(
            np.array([[0, 0], [10, 0], [0, 0], [0, 10]]))
        self.assertAlmostEqual(angle, 90.0)
        self.assertEqual(side, geometry.enum.ANGLE_LEFT)
        line = np.array([[0, 0], [10, 0]])
        self.assertTrue(geometry.IsPointAtLineUp([5, 1], line))
        self.assertFalse(geometry.IsPointAtLineUp([5, -1], line))


class ReadTdxCodesTest(unittest.TestCase):
    def test_load_convert_get_codes_and_name(self):
        tmp = tempfile.mkdtemp(prefix='autoxd_tdx_')
        self.addCleanup(shutil.rmtree, tmp, True)
        file_a = os.path.join(tmp, '全部Ａ股20260101.txt')
        file_hk = os.path.join(tmp, '港股通20260101.txt')
        with open(file_a, 'w', encoding='gbk') as f:
            f.write('代码\t名称\t保留\n')
            f.write('600000\t浦发银行\tx\n')
            f.write('000001\t平安银行\tx\n')
            f.write('footer1\nfooter2\nfooter3\n')
        with open(file_hk, 'w', encoding='gbk') as f:
            f.write('代码\t名称\t保留\n')
            f.write('00700\t腾讯控股\tx\n')
            f.write('footer1\nfooter2\nfooter3\n')
        out_all = os.path.join(tmp, 'tdx_codes.csv')
        out_gan = os.path.join(tmp, 'tdx_gan_codes.csv')
        with mock.patch.object(rd.enum, 'import_fname', file_a), \
                mock.patch.object(rd.enum, 'exprot_fname', out_all), \
                mock.patch.object(rd.enum, 'exprot_fname2', out_gan):
            names = rd.getTxtFnames()
            self.assertEqual(len(names), 2)
            df, df2 = rd.load_tdx_codes()
            self.assertGreaterEqual(len(df), 1)
            self.assertGreaterEqual(len(df2), 1)
            rd.convert_data()
            self.assertTrue(os.path.isfile(out_all))
            self.assertTrue(os.path.isfile(out_gan))
            codes = list(rd.get_codes())
            self.assertIn('600000', codes)
            self.assertIn('000001', codes)
            self.assertEqual(rd.get_name('600000'), '浦发银行')
            self.assertEqual(rd.get_name('999999'), '新股')


class FenhongAndAfterHoursTest(unittest.TestCase):
    def test_panhou_fenhong_convert(self):
        pfh = _load_panhou_fenhong()
        df = pd.DataFrame([
            {'code': '600000', '分红方案说明': '10送1.2转增2.4股派3.45元(含税)',
             'A股除权除息日': '2026-06-01'},
            {'code': '600001', '分红方案说明': '10派2元(含税)',
             'A股除权除息日': '2026-06-02'},
            {'code': '600002', '分红方案说明': '不分配',
             'A股除权除息日': '2026-06-03'},
        ])
        out = pfh._convert_fenhong(df)
        self.assertEqual(len(out), 2)
        self.assertAlmostEqual(float(out.iloc[0, 0]), 3.6)
        self.assertAlmostEqual(float(out.iloc[0, 1]), 3.45)

    def test_valid_date_helpers(self):
        self.assertTrue(ah.is_valid_date('2025-01-01'))
        self.assertFalse(ah.is_valid_date('2017-01-01'))
        self.assertFalse(ah.is_valid_date('bad'))
        self.assertTrue(ah.is_valid_datetime('2025-01-01 10:00:00'))
        self.assertFalse(ah.is_valid_datetime('bad'))

    def test_get_hisdat_to_mysql_filters_and_skips(self):
        class FakeDT(datetime.datetime):
            @classmethod
            def today(cls):
                return cls(2026, 12, 15, 10, 0, 0)

        idx = pd.DatetimeIndex(['2026-12-14', '2026-12-15'])
        df = pd.DataFrame({'o': [10., 10.1], 'h': [10.5, 10.6], 'l': [9.8, 9.9],
                           'c': [10.2, 10.4], 'v': [100., 120.]}, index=idx)
        saved = []

        def fake_put(rows):
            saved.extend(rows)

        with mock.patch.object(ah, 'datetime', FakeDT), \
                mock.patch.object(ah, 'CurDay', return_value='2026-12-15'), \
                mock.patch.object(ah.agl, 'CurDay', return_value='2026-12-15'), \
                mock.patch.object(ah, 'create_tdx', return_value=None), \
                mock.patch.object(ah.stock, 'get_codes', return_value=['600000']), \
                mock.patch.object(ah.stock, 'get_dapan_codes', return_value=[]), \
                mock.patch.object(ah.stock, 'getHisdatDf', return_value=df), \
                mock.patch.object(ah.mysql, 'getLastHisdatDay', return_value='2026-12-14'), \
                mock.patch.object(ah.mysql, 'putHisdatRows', side_effect=fake_put):
            ah.get_hisdat_to_mysql()
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0][0], '600000')
        self.assertEqual(saved[0][1], '2026-12-15')

        saved = []
        with mock.patch.object(ah, 'datetime', FakeDT), \
                mock.patch.object(ah, 'CurDay', return_value='2026-12-15'), \
                mock.patch.object(ah.agl, 'CurDay', return_value='2026-12-15'), \
                mock.patch.object(ah, 'create_tdx', return_value=None), \
                mock.patch.object(ah.stock, 'get_codes', return_value=['600000']), \
                mock.patch.object(ah.stock, 'get_dapan_codes', return_value=[]), \
                mock.patch.object(ah.stock, 'getHisdatDf') as get_fn, \
                mock.patch.object(ah.mysql, 'getLastHisdatDay', return_value='2026-12-15'), \
                mock.patch.object(ah.mysql, 'putHisdatRows', side_effect=fake_put):
            ah.get_hisdat_to_mysql()
        self.assertFalse(get_fn.called)
        self.assertEqual(saved, [])


class ThsParsingAndStorageTest(unittest.TestCase):
    def test_grab_ths_pure_helpers(self):
        html = '''<table>
        <tr><th>项目</th><td>数值&nbsp;</td></tr>
        <tr><td>总股本</td><td>10亿</td></tr>
        </table>'''
        tbl = BeautifulSoup(html, 'html.parser').find('table')
        df = g.HtmlTableToDf(tbl)
        self.assertEqual(df.shape, (2, 2))
        self.assertEqual(df.iloc[0, 0], '项目')
        self.assertEqual(g.filter_htmlstr(' a&nbsp; b\n'), 'ab')
        self.assertEqual(g.getTableRow('abc 解禁日期 xyz', {'解禁日期': 6, '股本': 7}),
                         ('解禁日期', 6))
        self.assertEqual(g.getTableRow('none', {'解禁日期': 6}), ('', 0))
        self.assertEqual(g.ReMatch(r'(\d+)-(\d+)', '12-34'), ('12', '34'))
        # 概要页概念字段：旧标签 + 新标签
        self.assertEqual(
            g.extract_concept_field('概念贴合度排名：人工智能，算力详情>>'),
            '人工智能，算力',
        )
        self.assertEqual(
            g.extract_concept_field('概念行情贴合度: 超级品牌,参股银行,绿色电力详情>>'),
            '超级品牌,参股银行,绿色电力',
        )
        self.assertIsNone(g.extract_concept_field('所属申万行业：电子'))
        self.assertEqual(g.parse_args(['--part', '1/4']), '1/4')
        self.assertEqual(g.parse_args(['--part=3/8']), '3/8')
        self.assertEqual(g.parse_args([]), '')
        with self.assertRaises(ValueError):
            g.parse_args(['--part', 'bad'])

    def test_grab_ths_change_merge_concept_forecast(self):
        obj = g.GrabThsWeb()
        obj.name = '浦发银行'
        obj.dict_results = {
            '概要': pd.DataFrame([
                ['code', '600000'], ['name', '浦发银行'],
                ['市盈率动态', '5.5'], ['市场人气排名', '1'],
            ])
        }
        obj._ChangeDf('600000')
        out = obj.dict_results['概要']
        self.assertEqual(len(out), 1)
        self.assertNotIn('市场人气排名', out.columns)
        row = out.iloc[0]
        self.assertEqual(row['code'], '600000')
        self.assertEqual(row['name'], '浦发银行')
        self.assertEqual(row['市盈率动态'], '5.5')

        obj.all_dict_results = {}
        obj._MergeDict({'概览': pd.DataFrame({'a': [1]})})
        obj._MergeDict({'概览': pd.DataFrame({'a': [2]})})
        obj._MergeDict({'其他': pd.DataFrame({'b': [3]})})
        self.assertEqual(len(obj.all_dict_results['概览']), 2)
        self.assertEqual(len(obj.all_dict_results['其他']), 1)

        obj = g.GrabThsWeb()
        obj.dict_results = {}
        obj.table_name_index = g.GrabThsWeb.table_names.index('概念')
        obj.soup = BeautifulSoup(
            '''<div class="gntc"><table class="gnContent">
               <tr><td class="gnName">人工智能</td><td class="gnName">算力</td></tr>
               <tr><td class="gnName">人工智能</td></tr>
               </table></div>''', 'html.parser')
        obj._concept()
        cdf = obj.dict_results['概念']
        self.assertEqual(cdf['概念'].tolist(), ['人工智能', '算力'])

        div = BeautifulSoup(
            '''<div>
            <table>
              <thead><tr><th>机构</th><th>名称</th></tr>
                  <tr><th>预测2026</th><th>预测2027</th><th>预测2028</th></tr></thead>
              <tbody><tr><th>某证券</th><td>测试公司</td><td>x</td><td>x</td><td>x</td>
                <td><s class="up">1.2</s></td><td>1.3</td><td>1.4</td><td>2026-09-30</td></tr>
              </tbody>
            </table></div>''', 'html.parser')
        obj = g.GrabThsWeb()
        obj.code = '600000'
        obj.dict_results = {}
        obj._parse_forecast_detail(div)
        yc = obj.dict_results['预测明细']
        self.assertEqual(len(yc), 3)
        self.assertEqual(yc.columns.tolist(),
                         ['corp', 'name', 'code', 'adjust', 'yc_year', 'jll', 'report_date'])
        self.assertEqual(yc.iloc[0]['code'], '600000')
        self.assertEqual(yc.iloc[0]['adjust'], 'up')
        self.assertEqual(yc['yc_year'].tolist(), [2026, 2027, 2028])

    def test_huge_dict_roundtrip(self):
        tmp = tempfile.mkdtemp(prefix='autoxd_hd_')
        self.addCleanup(shutil.rmtree, tmp, True)
        with mock.patch.object(hdmod, '__file__', os.path.join(tmp, 'fake.py')):
            d = {'a': pd.DataFrame({'x': [1, 2]}), 'b': pd.DataFrame({'y': ['x']})}
            hd = hdmod.huge_dict(d)
            self.assertTrue(os.path.isdir(hd.dir_path))
            hd2 = hdmod.huge_dict()
            got = hd2.get()
            self.assertEqual(set(got.keys()), {'a', 'b'})
            pd.testing.assert_frame_equal(got['a'], d['a'])
            hd2.clear()
            self.assertFalse(any(os.path.isfile(os.path.join(hd.dir_path, f))
                                 for f in os.listdir(hd.dir_path)))

    def test_thsstockinfo_methods(self):
        inst = object.__new__(thsstockinfo.StockInfoThs)
        self.assertEqual(inst.getTableName(), g.GrabThsWeb.table_names)

        inst.d = {'概要': pd.DataFrame({'code': ['600000', '000001'],
                                        'name': ['浦发银行', '平安银行'],
                                        '市盈率动态': ['--', '12.5'],
                                        '所属申万行业': ['银行', '银行,金融'],
                                        '概念贴合度排名': ['人工智能，算力', '']}),
                  '概念': pd.DataFrame({'概念': ['人工智能', '算力', '人工智能'],
                                        'code': ['600000', '600000', '000001']}),
                  '平均市盈率': pd.DataFrame({'行业及概念': ['银行'],
                                              '最小扣非市盈率': [8.0]})}
        inst._ChangeDf()
        self.assertEqual(inst.d['概要']['市盈率动态'].tolist(), [10000.0, 12.5])
        self.assertEqual(len(inst.getDf(0)), 2)
        self.assertEqual(len(inst.getDf_Code(0, '600000')), 1)
        self.assertEqual(len(inst.getDf(5)), 0)
        code_bk, bk_codes = inst.getBankuais()
        self.assertIn('银行', code_bk['600000'])
        self.assertIn('人工智能', code_bk['600000'])
        self.assertIn('600000', bk_codes['银行'])
        self.assertIn('000001', bk_codes['银行'])
        self.assertIn('600000', inst.getBankuaiCodes('人工智能'))
        self.assertIn('银行', inst.getCodeBankuais('600000'))
        self.assertEqual(inst.getPjSylTable().iloc[0]['最小扣非市盈率'], 8.0)
        self.assertEqual(inst.getHySyl('银行'), 8.0)

        # 分红融资是 table_names 中固定表，不能用 getDf(-1)（-1 是概念表）
        oc = thsstockinfo.StockInfoThs.ThsOneCode({
            '概念': pd.DataFrame({'概念': ['人工智能'], 'code': ['600000']}),
            '分红融资': pd.DataFrame({
                '分红方案说明': ['10派1元'], 'A股除权除息日': ['2025-06-01'],
            }),
        })
        fh = oc.get_fenhong()
        self.assertEqual(len(fh), 1)
        self.assertEqual(float(fh.iloc[0, 1]), 1.0)

        avg, sub = thsstockinfo.StockInfoThs.getGnAvgSyl(
            inst.d['概要'].copy(), '人工智能')
        self.assertEqual(len(sub), 1)
        avg2, sub2 = thsstockinfo.StockInfoThs.getHyAvgSyl(
            inst.d['概要'].copy(), '银行')
        self.assertEqual(len(sub2), 2)
        self.assertTrue(np.isfinite(avg2))

        inst.d['预测明细'] = pd.DataFrame({
            'code': ['600000', '600000', '000001'],
            'corp': ['A', 'B', 'C'],
            'yc_year': [2026, 2027, 2026],
            'jll': ['1', '2', '3'],
        })
        self.assertEqual(len(inst.getYcDetail('600000')), 2)
        self.assertEqual(len(inst.getYcDetail('000001')), 1)
        self.assertEqual(len(inst.getYcDetail('999999')), 0)

        # dumpCodeSlices
        tmp = tempfile.mkdtemp(prefix='autoxd_slice_')
        self.addCleanup(shutil.rmtree, tmp, True)
        inst.d = {
            '概要': pd.DataFrame({'code': ['600000', '000001'], 'name': ['a', 'b']}),
            '新闻': pd.DataFrame({'code': ['600000'], 'title': ['t']}),
        }
        n = inst.dumpCodeSlices(['600000', '000001'], [0, 1], tmp)
        self.assertEqual(n, 2)
        for code in ('600000', '000001'):
            path = os.path.join(tmp, code + '.pickle')
            self.assertTrue(os.path.isfile(path))
            d = pd.read_pickle(path)
            self.assertIn('概要', d)
            self.assertIn('新闻', d)
        d2 = pd.read_pickle(os.path.join(tmp, '000001.pickle'))
        self.assertEqual(len(d2['新闻']), 0)


class CacheToolsTest(unittest.TestCase):
    def test_backfill_concepts(self):
        tmp = tempfile.mkdtemp(prefix='autoxd_bc_')
        self.addCleanup(shutil.rmtree, tmp, True)
        old_cache, old_huge = bc.CACHE, bc.HUGEDIR
        bc.CACHE = os.path.join(tmp, 'ths_f10')
        bc.HUGEDIR = os.path.join(tmp, 'huge_dict')
        try:
            html = '''<div class="gntc"><table class="gnContent">
                <td class="gnName"> 人工智能 </td><td class="gnName">算力</td>
                <td class="gnName">人工智能</td></table></div>'''
            names = bc.parse_concepts(html)
            self.assertEqual(names, ['人工智能', '算力'])

            class FakeDL(object):
                blocked = False

                def get_html(self, url):
                    return html

            self.assertEqual(bc.fetch_concepts(FakeDL(), '600000'), ['人工智能', '算力'])

            class BlockedDL(object):
                blocked = True

                def get_html(self, url):
                    return ''

            with self.assertRaises(bc.Blocked):
                bc.fetch_concepts(BlockedDL(), '600000')

            os.makedirs(bc.CACHE)
            path = bc.cache_path('600000')
            pd.to_pickle({'概要': pd.DataFrame({'code': ['600000']})}, path)
            self.assertFalse(bc.has_concepts('600000'))
            bc.save_concepts('600000', ['人工智能', '算力'])
            self.assertTrue(bc.has_concepts('600000'))
            d = pd.read_pickle(path)
            self.assertIn('概要', d)
            self.assertEqual(d['概念']['概念'].tolist(), ['人工智能', '算力'])

            os.makedirs(bc.HUGEDIR)
            names_path = os.path.join(bc.HUGEDIR, 'table_names.df')
            pd.DataFrame(['概要']).to_pickle(names_path)
            bc.rebuild_huge_concept({'600000': ['人工智能'], '000001': ['算力']})
            tables = pd.read_pickle(names_path).values.T[0].tolist()
            self.assertIn('概念', tables)
            idx = tables.index('概念')
            df = pd.read_pickle(os.path.join(bc.HUGEDIR, '%d.df' % idx))
            self.assertEqual(len(df), 2)
            bc.rebuild_huge_concept({'600000': ['新概念']})
            df = pd.read_pickle(os.path.join(bc.HUGEDIR, '%d.df' % idx))
            self.assertEqual(set(df['概念']), {'新概念', '算力'})
        finally:
            bc.CACHE, bc.HUGEDIR = old_cache, old_huge

    def test_merge_ths_cache(self):
        tmp = tempfile.mkdtemp(prefix='autoxd_merge_')
        self.addCleanup(shutil.rmtree, tmp, True)
        old_cwd = os.getcwd()
        try:
            if PANHOU_DIR not in sys.path:
                sys.path.insert(0, PANHOU_DIR)
            import merge_ths_cache as m
        finally:
            os.chdir(old_cwd)
        self.addCleanup(lambda: os.chdir(old_cwd))

        src = os.path.join(tmp, 'src')
        os.makedirs(src)
        for code in ('600000', '000001'):
            with open(os.path.join(src, code + '.pickle'), 'wb') as f:
                f.write(b'test')
        with open(os.path.join(src, 'ignore.txt'), 'w') as f:
            f.write('x')
        zpath = os.path.join(tmp, 'part.zip')
        with zipfile.ZipFile(zpath, 'w') as z:
            z.writestr('ths_f10/300001.pickle', b'pickle-zip')
        cache = os.path.join(tmp, 'cache')
        os.makedirs(cache)
        old_cache = m.CACHE
        m.CACHE = cache
        try:
            self.assertEqual(m.copy_source(src), 2)
            self.assertEqual(m.copy_source(zpath), 1)
            self.assertEqual(m.copy_source(os.path.join(tmp, 'missing')), 0)
            self.assertEqual(len(os.listdir(cache)), 3)
        finally:
            m.CACHE = old_cache

        df = pd.DataFrame({'概念贴合度排名': ['x'], '市场人气排名': ['1'],
                           '行业人气排名': ['2']})
        d = m.normalize({'概要': df})
        self.assertNotIn('市场人气排名', d['概要'].columns)
        self.assertNotIn('行业人气排名', d['概要'].columns)
        self.assertIn('预测明细', d)
        self.assertIn('概念', d)

    def test_gen_stock_pinyin_helpers(self):
        tmp = tempfile.mkdtemp(prefix='autoxd_py_')
        self.addCleanup(shutil.rmtree, tmp, True)
        path = os.path.join(tmp, 'sub', 'x.json')
        self.assertEqual(gp._load_json(path, {'a': 1}), {'a': 1})
        gp._save_json(path, {'中文': 2})
        self.assertEqual(gp._load_json(path, {}), {'中文': 2})
        self.assertEqual(gp.num_to_pinyin('1'), 'Y')
        self.assertEqual(gp.num_to_pinyin('9'), 'J')
        self.assertEqual(gp.num_to_pinyin('a'), 'a')
        self.assertEqual(gp.filter_k('12a3'), 'YEaS')

        codes_csv = os.path.join(tmp, 'tdx_codes.csv')
        pd.DataFrame({'idx': [0, 1], 'code': ['600000', '000001'],
                      'name': ['XD浦发', '平安']}).to_csv(codes_csv, index=False)

        class One(object):
            def get_name(self):
                return '浦发银行'

        class FakeThs(object):
            def createThsOneCode(self, code):
                return One()

        with mock.patch.object(gp, 'DATA_DIR', tmp), \
                mock.patch.object(gp.thsstockinfo, 'createThs', return_value=FakeThs()):
            gp.notify_tdx_codes_csv()
        df = pd.read_csv(codes_csv, index_col=0, dtype=str)
        self.assertEqual(df[df['code'] == '600000']['name'].iloc[0], '浦发银行')
        self.assertEqual(df[df['code'] == '000001']['name'].iloc[0], '平安')


class BankuaiZhishuTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='autoxd_bkz_')
        self.old_cache = stock.CACHE_DIR
        self.old_hisdat = stock.HISDAT_CACHE_DIR
        stock.CACHE_DIR = os.path.join(self.tmp, 'cache')
        stock.HISDAT_CACHE_DIR = os.path.join(stock.CACHE_DIR, 'hisdat')

    def tearDown(self):
        stock.CACHE_DIR = self.old_cache
        stock.HISDAT_CACHE_DIR = self.old_hisdat
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_calc_save_and_dump(self):
        idx = pd.DatetimeIndex(['2026-01-05', '2026-01-06', '2026-01-07'])
        stock.save_hisdat_cache('A', pd.DataFrame({'c': [10., 11., 12.]}, index=idx))
        stock.save_hisdat_cache('B', pd.DataFrame({'c': [20., 20., 18.]}, index=idx))
        d = {'测试板块': (['A', 'B'], [100., 50.])}
        with mock.patch.object(stock, 'getKlineLastDay', return_value='2026-01-07'):
            res = bkz.calc((['测试板块'], d))
        self.assertEqual(len(res), 1)
        self.assertEqual(res.iloc[0]['bankuai'], '测试板块')
        self.assertEqual(len(res.iloc[0]['series']), 3)
        n = bkz._save_results(res)
        self.assertEqual(n, 1)
        self.assertEqual(len(stock.getHisdatDataFrame('测试板块')), 3)
        self.assertEqual(bkz._save_results(None), 0)
        self.assertEqual(bkz._save_results([]), 0)
        with mock.patch.object(stock, 'calc_bankuai_zhishu',
                               return_value=pd.Series(dtype=float)):
            empty = bkz.calc((['测试板块'], d))
        self.assertTrue(empty.empty)

        with mock.patch.object(bkz.stock, 'get_codes', return_value=['A']), \
                mock.patch.object(bkz.stock, 'get_dapan_codes', return_value=[]), \
                mock.patch.object(bkz.stock, 'get_etf_codes', return_value=[]), \
                mock.patch.object(bkz.stock, 'dump_hisdat_snapshot', return_value=1), \
                mock.patch.object(bkz, 'DumpBuankaiInfo', return_value=d):
            got = bkz.DumpToCache()
        self.assertEqual(got, d)
        path = stock.cache_path('meta', 'bankuai_dict.pkl')
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(pd.read_pickle(path).keys(), d.keys())

        calls = []

        def fake_save_results(res):
            calls.append(res)
            return 1

        with mock.patch.object(bkz, 'DumpToCache', return_value=d), \
                mock.patch.object(bkz.MultiSubProcess, 'run_fn', return_value=res), \
                mock.patch.object(bkz, '_save_results', side_effect=fake_save_results):
            bkz.run_calc()
        self.assertEqual(len(calls), 1)


class PolicyAndReportTest(unittest.TestCase):
    def test_policy_signal_helpers(self):
        sign = policy.GetSignFormThresHold([0.1, 0.4, 0.1, 0.2, 0.4], 0.3, 0.15)
        self.assertEqual(sign.tolist(), [1, 0, 1, 1, 0])
        cross = policy.GenSignFormCorss(np.array([1, 3, 2]), np.array([2, 2, 2]))
        self.assertEqual(cross.tolist(), [0, 1, 0])
        self.assertGreaterEqual(policy._get_worker_num(), 1)

        class One(object):
            def get_ltgb(self):
                return 10.5

            def get_zgb(self):
                return 20.0

        df_hq = pd.DataFrame({'c': [10.0]},
                             index=pd.DatetimeIndex(['2026-01-05']))
        out = policy.modify_gubenchange(df_hq, '600000', One())
        self.assertEqual(out.columns.tolist(),
                         ['变动日期', '变动后流通A股(股)', 'code'])
        self.assertEqual(out.iloc[0]['变动后流通A股(股)'], '10.5亿')
        self.assertEqual(int(out.iloc[0]['code']), 600000)

    def test_test_four_avg_resorts(self):
        df = pd.DataFrame({
            'code': ['600000', '000001', '300001', '000002', '600001'],
            'name': ['浦发银行', 'ST测试', '创业科技', '平安银行', '大盘股'],
            '市盈率动态': [5., 10000., 50., 15., 8.],
            'four': [1., -5., -2., 0.5, 2.],
            'four_history': [2., -1., -1., 5., 0.],
            'peg': [0.5, -1., 5., 1.5, 0.2],
            'beta': [-1., 2., -3., 0.5, -0.2],
            '市值(亿)': [100., 10., 3000., 40., 2000.],
            '所属申万行业': ['银行', '电子', '创业板', '电子', '银行'],
            '流通A股': ['1亿', '2亿', '3亿', '1亿', '10亿'],
            '概念贴合度排名': ['人工智能', '白马股', '白马股 人工智能', '5G', ''],
            '财务分析': ['蓝筹', '', '蓝筹', '', '蓝筹'],
            '净资产收益率': ['25%', '5%', '22%', '15%', '30%'],
            '价格筹码比值': [0.95, 0.8, 5.0, 0.95, 0.8],
            '净利润': ['1亿元同比增长20%', '1亿元同比下降', '2亿元同比增长50%', '1亿元同比增长10%', '1亿元同比增长5%'],
            '总市值': ['1000亿'] * 5,
            '总股本': ['10亿'] * 5,
        })
        out = tfa.resort_four(df.copy())
        self.assertEqual(out.iloc[0]['code'], '300001')
        self.assertTrue(all(out['市盈率动态'] < 10000))
        self.assertTrue(all('ST' not in str(x) for x in out['name']))
        # 净利润为负/亏损或同比下降的股票要从 four最低 剔除，只保留赚钱且净利润增长的
        df_neg = df.copy()
        df_neg['净利润'] = [
            '1亿元同比增长10%',
            '1亿元同比下降5%',
            '-2亿元同比增长20%',
            '亏损',
            '1.5亿元同比增长8%',
        ]
        out_neg = tfa.resort_four(df_neg)
        self.assertNotIn('300001', out_neg['code'].tolist())
        self.assertNotIn('000002', out_neg['code'].tolist())
        self.assertEqual(set(out_neg['code']), {'600000', '600001'})
        # 真实同花顺概要字符串：盈利且达到规模、正增长通过；微利/亏损/下降/缺失剔除
        self.assertTrue(tfa._is_net_profit_growing('2.26亿元同比增长27.82%'))
        self.assertTrue(tfa._is_net_profit_growing('9.71亿元同比增长349.42%'))
        self.assertFalse(tfa._is_net_profit_growing('0.57亿元同比增长36.65%'))
        self.assertFalse(tfa._is_net_profit_growing('-239.44亿元同比增长14.53%'))
        self.assertFalse(tfa._is_net_profit_growing('1.12亿元同比下降5.2%'))
        self.assertFalse(tfa._is_net_profit_growing('--'))
        self.assertFalse(tfa._is_net_profit_growing('亏损'))

        out = tfa.resort_four_small(df.copy())
        self.assertEqual(out.iloc[0]['code'], '300001')
        out = tfa.resort_four_history(df.copy())
        self.assertEqual(out.iloc[0]['code'], '300001')
        out = tfa.resort_four_baimagu(df.copy())
        self.assertEqual(out['code'].tolist(), ['300001'])
        out = tfa.resort_four_lanchou(df.copy())
        self.assertEqual(set(out['code']), {'600000', '300001', '600001'})
        out = tfa.resort_four_high(df.copy())
        self.assertEqual(out.iloc[0]['code'], '600001')
        out = tfa.resort_fourandsyl_small(df.copy())
        self.assertEqual(out.iloc[0]['code'], '300001')
        out = tfa.resort_fourandsyl(df.copy())
        self.assertEqual(out.iloc[0]['code'], '300001')
        out = tfa.resort_syl(df.copy())
        self.assertEqual(out['code'].tolist(), ['000002'])
        out = tfa.resort_jll(df.copy())
        self.assertEqual(out.iloc[0]['code'], '300001')
        self.assertEqual(out.iloc[0]['净利润增长'], 50.0)
        out = tfa.resort_peg(df.copy())
        self.assertEqual(out.iloc[0]['code'], '600001')
        out = tfa.resort_syl_cyb(df.copy())
        self.assertEqual(out.iloc[0]['code'], '600000')
        out = tfa.resort_JingZhiCan(df.copy())
        self.assertEqual(out.iloc[0]['code'], '300001')
        out = tfa.resort_small(df.copy())
        self.assertEqual(out['code'].tolist(), ['000002'])
        out = tfa.resort_shizhi_big(df.copy())
        self.assertEqual(out['code'].tolist(), ['600001'])
        out = tfa.resort_zero(df.copy())
        self.assertTrue(len(out) == 0)
        out = tfa.resort_beta(df.copy())
        self.assertEqual(out.iloc[0]['code'], '300001')
        out = tfa.resort_chip(df.copy())
        self.assertEqual(out.iloc[0]['code'], '600000')
        self.assertIsNone(tfa.resort_chip(df.drop(columns=['价格筹码比值']).copy()))

        class FakeThs(object):
            def getYcDetail(self, code):
                jll = {'600000': '10亿', '000001': '5亿', '300001': '20亿',
                       '000002': '2亿', '600001': '3亿'}.get(code)
                if jll is None:
                    return pd.DataFrame()
                return pd.DataFrame({'corp': ['A'], 'name': [code], 'code': [code],
                                     'adjust': [''], 'yc_year': [2026],
                                     'jll': [jll], 'report_date': ['2026-09-30']})

            def getBankuais(self):
                return ({'600000': ['银行'], '000001': ['银行'], '300001': ['创业板'],
                         '000002': ['电子'], '600001': ['银行']},
                        {'银行': ['600000', '000001', '600001'],
                         '创业板': ['300001'], '电子': ['000002']})

        with mock.patch.object(tfa.thsstockinfo, 'createThs', return_value=FakeThs()):
            yc = tfa.resort_yc(df.copy())
        self.assertEqual(yc.columns[:4].tolist(),
                         ['板块', 'code', 'name', '预测市盈率'])
        self.assertEqual(len(yc), 3)
        self.assertTrue((yc['预测市盈率'] > 3).all())

    def test_migration_helpers(self):
        self.assertEqual(mig._date_str(datetime.date(2026, 1, 2)), '2026-01-02')
        self.assertEqual(mig._date_str('2026-01-02 03:04:05'), '2026-01-02')
        self.assertEqual(
            mig._datetime_str(datetime.datetime(2026, 1, 2, 3, 4, 5)),
            '2026-01-02 03:04:05')
        tmp = tempfile.mkdtemp(prefix='autoxd_mig_')
        self.addCleanup(shutil.rmtree, tmp, True)
        path = os.path.join(tmp, 'stock.db')
        con = mig.init_sqlite(path)
        try:
            tables = {r[0] for r in con.execute(
                "select name from sqlite_master where type='table'")}
            self.assertTrue({'kline', 'fund', 'fund_fetch_log'} <= tables)
        finally:
            con.close()


if __name__ == '__main__':
    unittest.main()
