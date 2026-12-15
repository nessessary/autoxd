# -*- coding: utf-8 -*-
"""补抓缺失的概念题材(concept.html)

只处理概念为空的股票, 成功后写回 per-stock 缓存并更新 huge_dict 的概念表.
遇到 403 会立即停止, 过一段时间后重新运行即可断点续抓.

用法:
    python backfill_concepts.py
    python backfill_concepts.py --delay 2 --limit 100
"""
from __future__ import print_function

import argparse
import os
import sys
import time

import pandas as pd
from bs4 import BeautifulSoup

from autoxd import stock
import download
import grabThsWebStockInfo as g

CACHE = 'datas/ths_f10'
HUGEDIR = 'datas/huge_dict'
COLS = ['概念', 'code']


class Blocked(Exception):
    pass


def parse_concepts(html):
    soup = BeautifulSoup(html, 'html.parser')
    names = []
    div = soup.find('div', class_='gntc')
    if div is not None:
        table = div.find('table', class_='gnContent')
        if table is not None:
            for td in table.find_all('td', class_='gnName'):
                name = g.filter_htmlstr(td.get_text()).strip()
                if name and name not in names:
                    names.append(name)
    return names


def fetch_concepts(downloader, code):
    url = 'http://basic.10jqka.com.cn/%s/concept.html' % code
    html = downloader.get_html(url)
    if not html:
        if getattr(downloader, 'blocked', False):
            raise Blocked('403 forbidden')
        return []
    return parse_concepts(html)


def cache_path(code):
    return os.path.join(CACHE, code + '.pickle')


def has_concepts(code):
    path = cache_path(code)
    if not os.path.isfile(path):
        return False
    try:
        d = pd.read_pickle(path)
        df = d.get('概念')
        return isinstance(df, pd.DataFrame) and len(df) > 0
    except Exception:
        return False


def save_concepts(code, names):
    path = cache_path(code)
    d = pd.read_pickle(path)
    df = pd.DataFrame({'概念': names})
    df['code'] = code
    d['概念'] = df[COLS]
    pd.to_pickle(d, path)


def rebuild_huge_concept(updated):
    """把 updated: {code: names} 合并到 huge_dict 概念表"""
    if not updated:
        return
    names_path = os.path.join(HUGEDIR, 'table_names.df')
    tables = pd.read_pickle(names_path).values.T[0].tolist()
    if '概念' not in tables:
        tables.append('概念')
        pd.DataFrame(tables).to_pickle(names_path)
    idx = tables.index('概念')
    path = os.path.join(HUGEDIR, '%d.df' % idx)
    if os.path.isfile(path):
        old = pd.read_pickle(path)
        old = old[~old['code'].astype(str).isin(updated.keys())]
    else:
        old = pd.DataFrame(columns=COLS)
    rows = []
    for code, names in updated.items():
        for n in names:
            rows.append([n, code])
    new = pd.DataFrame(rows, columns=COLS) if rows else pd.DataFrame(columns=COLS)
    out = pd.concat([old, new], ignore_index=True) if len(old) else new
    out.to_pickle(path)
    print('huge_dict 概念表: rows=%d codes=%d' % (len(out), out['code'].nunique()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--delay', type=float, default=2.0)
    parser.add_argument('--limit', type=int, default=0)
    parser.add_argument('--part', default=os.environ.get('AUTOXD_THS_PART', ''),
                        help='i/n 只处理第 i 份(共 n 份)')
    args = parser.parse_args()

    codes = [str(c) for c in stock.get_codes()]
    if args.part:
        idx, total = [int(x) for x in args.part.split('/')]
        codes = sorted(set(codes))
        codes = codes[idx - 1::total]
    todo = [c for c in codes if not has_concepts(c)]
    if args.limit > 0:
        todo = todo[:args.limit]
    print('缺概念: %d / %d, delay=%.1fs' %
          (len(todo), len(codes), args.delay))

    user_data = os.environ.get('AUTOXD_THS_USER_DATA')
    if not user_data:
        if sys.platform == 'win32':
            user_data = r'i:\temp\user-data-ths'
        else:
            import tempfile
            user_data = os.path.join(tempfile.gettempdir(), 'user-data-ths')
    downloader = download.DownThsHtml(user_data=user_data, port='9223')

    updated = {}
    stop = False
    try:
        for i, code in enumerate(todo):
            try:
                names = fetch_concepts(downloader, code)
            except Blocked:
                print('403: IP 被封禁, 停止. 已补 %d 只, 稍后重跑即可.' % len(updated))
                stop = True
                break
            except Exception as e:
                print('fetch failed %s: %r' % (code, e))
                time.sleep(args.delay)
                continue
            if names:
                save_concepts(code, names)
                updated[code] = names
            if (i + 1) % 50 == 0:
                print('progress %d/%d, ok=%d' % (i + 1, len(todo), len(updated)))
            time.sleep(args.delay)
    finally:
        try:
            downloader.close()
        except Exception:
            pass
        rebuild_huge_concept(updated)
    print('done, ok=%d, blocked=%s' % (len(updated), stop))


if __name__ == '__main__':
    main()
