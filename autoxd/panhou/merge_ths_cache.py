# -*- coding: utf-8 -*-
"""合并多台机器下载的 ths_f10 缓存, 并重建 huge_dict

用法:
    python merge_ths_cache.py part1_dir part2_dir ...
    python merge_ths_cache.py part1.zip part2.zip --no-rebuild

每个 part 目录/zip 里是 datas/ths_f10/<code>.pickle.
"""
from __future__ import print_function

import argparse
import glob
import os
import shutil
import sys
import time
import zipfile

import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE)
sys.path.insert(0, BASE)

from autoxd import stock
import grabThsWebStockInfo as g
import thsstockinfo

CACHE = 'datas/ths_f10'
HUGEDIR = 'datas/huge_dict'
YC_COLS = ['corp', 'name', 'code', 'adjust', 'yc_year', 'jll', 'report_date']
RANK_COLS = ('市场人气排名', '行业人气排名')


def copy_source(path):
    copied = 0
    if os.path.isdir(path):
        files = glob.glob(os.path.join(path, '*.pickle'))
        for f in files:
            shutil.copy2(f, os.path.join(CACHE, os.path.basename(f)))
            copied += 1
    elif path.lower().endswith('.zip') and os.path.isfile(path):
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                if name.endswith('.pickle') and not name.endswith('/'):
                    target = os.path.join(CACHE, os.path.basename(name))
                    with z.open(name) as src, open(target, 'wb') as dst:
                        shutil.copyfileobj(src, dst)
                    copied += 1
    else:
        print('skip (not found):', path)
    return copied


def normalize(d):
    df = d.get('概要')
    if isinstance(df, pd.DataFrame):
        cols = [c for c in RANK_COLS if c in df.columns]
        if cols:
            d['概要'] = df.drop(columns=cols)
        # 概要里的概念字段可能被同花顺截断成“...”，与同花顺完整概念表合并去重后输出
        cdf = d.get('概念')
        vals = []
        if '概念贴合度排名' in d['概要'].columns and len(d['概要']) > 0:
            old = str(d['概要']['概念贴合度排名'].iloc[0])
            for part in old.replace('…', '，').split('，'):
                s = part.strip()
                if s and '...' not in s and s not in ('nan', 'None') and s not in vals:
                    vals.append(s)
        if isinstance(cdf, pd.DataFrame) and '概念' in cdf.columns and len(cdf) > 0:
            for x in cdf['概念'].tolist():
                s = str(x).strip()
                if s and s not in ('nan', 'None') and s not in vals:
                    vals.append(s)
        if vals or '概念贴合度排名' not in d['概要'].columns:
            d['概要'] = d['概要'].copy()
            d['概要']['概念贴合度排名'] = '，'.join(vals)
    if '预测明细' not in d:
        d['预测明细'] = pd.DataFrame(columns=YC_COLS)
    if '概念' not in d:
        d['概念'] = pd.DataFrame(columns=['概念', 'code'])
    return d


def rebuild(codes):
    p = g.GrabThsWeb()
    t = time.time()
    ok = 0
    missing = []
    errors = []
    for i, code in enumerate(codes):
        path = os.path.join(CACHE, code + '.pickle')
        if not os.path.isfile(path):
            missing.append(code)
            continue
        try:
            d = normalize(pd.read_pickle(path))
        except Exception as e:
            errors.append((code, repr(e)))
            continue
        p._MergeDict(d)
        ok += 1
        if (i + 1) % 500 == 0:
            print('merge %d/%d  %.1fs' % (i + 1, len(codes), time.time() - t))
    print('merged files=%d missing=%d errors=%d' % (ok, len(missing), len(errors)))
    if missing:
        print('missing sample:', missing[:20])
    if errors:
        print('errors sample:', errors[:5])
    if ok == 0:
        raise RuntimeError('没有可合并的缓存')
    print('tables:', {k: getattr(v, 'shape', None)
                      for k, v in p.all_dict_results.items()})
    print('writing huge_dict ...')
    ths = thsstockinfo.StockInfoThs(p.all_dict_results)
    print('概要:', ths.d['概要'].shape,
          '概念:', ths.d.get('概念').shape if '概念' in ths.d else None)
    print('done %.1fs' % (time.time() - t))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('sources', nargs='*', help='part 目录或 zip')
    parser.add_argument('--no-rebuild', action='store_true',
                        help='只合并 pickle, 不重建 huge_dict')
    parser.add_argument('--backup', action='store_true',
                        help='重建前备份 huge_dict')
    args = parser.parse_args()

    os.makedirs(CACHE, exist_ok=True)
    total_copied = 0
    for src in args.sources:
        n = copy_source(src)
        total_copied += n
        print('copied %d pickles from %s' % (n, src))

    codes = [str(c) for c in stock.get_codes()]
    have = [c for c in codes if os.path.isfile(os.path.join(CACHE, c + '.pickle'))]
    missing = [c for c in codes if c not in set(have)]
    print('codes=%d have=%d missing=%d (copied=%d)' %
          (len(codes), len(have), len(missing), total_copied))
    if missing:
        print('missing sample:', missing[:20])

    if args.no_rebuild:
        print('skip huge_dict rebuild')
        return
    if args.backup and os.path.isdir(HUGEDIR):
        bak = HUGEDIR + '.bak_' + time.strftime('%Y%m%d%H%M%S')
        shutil.move(HUGEDIR, bak)
        print('backup huge_dict ->', bak)
    rebuild(codes)


if __name__ == '__main__':
    main()
