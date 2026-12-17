# -*- coding: utf-8 -*-
"""一次性迁移脚本: MySQL(stock) -> SQLite(stock.db)

迁移范围:
  kline            全部历史日线
  fund             全部基金持仓明细
  fund_fetch_log   基金抓取进度

不迁移 kline5min / yc / tc / fenshi 等已废弃表。

用法:
  python autoxd\panhou\migrate_mysql_to_sqlite.py
  python autoxd\panhou\migrate_mysql_to_sqlite.py --out path\to\stock.db --overwrite
"""
from __future__ import print_function

import argparse
import os
import sqlite3
import sys
import time

import pandas as pd


PANHOU_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SQLITE_PATH = os.path.join(PANHOU_DIR, 'datas', 'stock.db')

SCHEMA_SQL = [
    '''
    CREATE TABLE IF NOT EXISTS kline (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        stock_code TEXT NOT NULL,
        kline_time TEXT NOT NULL,
        kline_open REAL,
        kline_high REAL,
        kline_low REAL,
        kline_close REAL,
        kline_volume REAL,
        kline_amount REAL,
        UNIQUE(stock_code, kline_time)
    )
    ''',
    'CREATE INDEX IF NOT EXISTS idx_kline_time ON kline(kline_time)',
    '''
    CREATE TABLE IF NOT EXISTS fund (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT NOT NULL,
        code_name TEXT,
        report_date TEXT NOT NULL,
        ranking INTEGER,
        stock_symbol TEXT,
        stock_name TEXT,
        ratio REAL,
        stock_num REAL,
        market_value REAL,
        UNIQUE(code, report_date, ranking)
    )
    ''',
    '''
    CREATE TABLE IF NOT EXISTS fund_fetch_log (
        code TEXT NOT NULL,
        period TEXT NOT NULL,
        status INTEGER NOT NULL,
        rows_cnt INTEGER NOT NULL DEFAULT 0,
        fetched_at TEXT NOT NULL,
        PRIMARY KEY (code, period)
    )
    ''',
    'CREATE INDEX IF NOT EXISTS idx_fund_period_status ON fund_fetch_log(period, status)',
]


def _date_str(v):
    if v is None:
        return None
    if hasattr(v, 'isoformat'):
        s = v.isoformat()
        return s.split('T')[0].split(' ')[0]
    return str(v).split(' ')[0]


def _datetime_str(v):
    if v is None:
        return None
    if hasattr(v, 'strftime'):
        return v.strftime('%Y-%m-%d %H:%M:%S')
    return str(v)


def init_sqlite(path):
    conn = sqlite3.connect(path)
    cur = conn.cursor()
    for sql in SCHEMA_SQL:
        cur.execute(sql)
    conn.commit()
    return conn


def connect_mysql(args):
    import MySQLdb
    return MySQLdb.connect(host=args.mysql_host, user=args.mysql_user,
                           passwd=args.mysql_passwd, db=args.mysql_db,
                           charset='utf8mb4')


def migrate_kline(src, dst, batch_size):
    print('[1/3] migrate kline ...')
    scur = src.cursor()
    dcur = dst.cursor()
    last_id = 0
    total = 0
    t0 = time.time()
    select_sql = (
        'SELECT id, stock_code, kline_time, kline_open, kline_high, '
        'kline_low, kline_close, kline_volume, kline_amount '
        'FROM kline WHERE id > %s ORDER BY id LIMIT %s'
    )
    insert_sql = (
        'INSERT OR IGNORE INTO kline '
        '(stock_code, kline_time, kline_open, kline_high, kline_low, '
        'kline_close, kline_volume, kline_amount) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?)'
    )
    while True:
        scur.execute(select_sql, (last_id, batch_size))
        rows = scur.fetchall()
        if not rows:
            break
        last_id = rows[-1][0]
        params = []
        for r in rows:
            params.append((str(r[1]), _date_str(r[2]), r[3], r[4], r[5],
                           r[6], r[7], r[8]))
        dcur.executemany(insert_sql, params)
        dst.commit()
        total += len(rows)
        if (total // batch_size) % 10 == 0 or len(rows) < batch_size:
            elapsed = time.time() - t0
            rate = total / elapsed if elapsed > 0 else 0
            print('  kline %d rows, id=%s, %.0f rows/s, %.1fs' % (
                total, last_id, rate, elapsed))
    print('  kline done: %d rows, %.1fs' % (total, time.time() - t0))
    return total


def migrate_fund(src, dst, batch_size):
    print('[2/3] migrate fund ...')
    scur = src.cursor()
    dcur = dst.cursor()
    scur.execute(
        'SELECT code, code_name, report_date, ranking, stock_symbol, '
        'stock_name, ratio, stock_num, market_value FROM fund'
    )
    insert_sql = (
        'INSERT OR IGNORE INTO fund '
        '(code, code_name, report_date, ranking, stock_symbol, stock_name, '
        'ratio, stock_num, market_value) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)'
    )
    total = 0
    while True:
        rows = scur.fetchmany(batch_size)
        if not rows:
            break
        params = [(r[0], r[1], _date_str(r[2]), int(r[3]), r[4], r[5],
                   r[6], r[7], r[8]) for r in rows]
        dcur.executemany(insert_sql, params)
        dst.commit()
        total += len(rows)
        print('  fund %d rows' % total)
    print('  fund done: %d rows' % total)
    return total


def migrate_fund_log(src, dst):
    print('[3/3] migrate fund_fetch_log ...')
    scur = src.cursor()
    dcur = dst.cursor()
    scur.execute(
        'SELECT code, period, status, rows_cnt, fetched_at FROM fund_fetch_log'
    )
    rows = scur.fetchall()
    params = [(r[0], _date_str(r[1]), int(r[2]), int(r[3]),
               _datetime_str(r[4])) for r in rows]
    dcur.executemany(
        'INSERT OR REPLACE INTO fund_fetch_log '
        '(code, period, status, rows_cnt, fetched_at) VALUES (?, ?, ?, ?, ?)',
        params)
    dst.commit()
    print('  fund_fetch_log done: %d rows' % len(params))
    return len(params)


def validate(src, dst, tolerance=1e-6):
    print('== validate ==')
    scur = src.cursor()
    dcur = dst.cursor()

    # kline 总体
    scur.execute('SELECT COUNT(*), COUNT(DISTINCT stock_code), '
                 'MIN(kline_time), MAX(kline_time) FROM kline')
    my_cnt, my_codes, my_min, my_max = scur.fetchone()
    my_min, my_max = _date_str(my_min), _date_str(my_max)
    dcur.execute('SELECT COUNT(*), COUNT(DISTINCT stock_code), '
                 'MIN(kline_time), MAX(kline_time) FROM kline')
    sq_cnt, sq_codes, sq_min, sq_max = dcur.fetchone()
    print('kline rows  mysql=%s sqlite=%s' % (my_cnt, sq_cnt))
    print('kline codes mysql=%s sqlite=%s' % (my_codes, sq_codes))
    print('kline range mysql=%s~%s sqlite=%s~%s' % (my_min, my_max, sq_min, sq_max))
    assert int(my_cnt) == int(sq_cnt), 'kline count mismatch'
    assert int(my_codes) == int(sq_codes), 'kline code count mismatch'
    assert my_min == sq_min and my_max == sq_max, 'kline date range mismatch'

    # 每只股票的 count/min/max
    scur.execute('SELECT stock_code, COUNT(*), MIN(kline_time), MAX(kline_time) '
                 'FROM kline GROUP BY stock_code')
    my_per = [(r[0], int(r[1]), _date_str(r[2]), _date_str(r[3]))
              for r in scur.fetchall()]
    dcur.execute('SELECT stock_code, COUNT(*), MIN(kline_time), MAX(kline_time) '
                 'FROM kline GROUP BY stock_code')
    sq_per = [(r[0], int(r[1]), r[2], r[3]) for r in dcur.fetchall()]
    my_map = {r[0]: r for r in my_per}
    sq_map = {r[0]: r for r in sq_per}
    assert my_map == sq_map, 'kline per-code count/range mismatch'
    print('kline per-code count/range: OK (%d codes)' % len(sq_map))

    # OHLCV 抽样对比(覆盖首尾及中间各代码)
    codes = sorted(sq_map.keys())
    sample_codes = codes[:5] + codes[len(codes) // 2 - 2:len(codes) // 2 + 3] + codes[-5:]
    sample_codes = list(dict.fromkeys(sample_codes))
    for code in sample_codes:
        scur.execute(
            'SELECT kline_time, kline_open, kline_high, kline_low, '
            'kline_close, kline_volume, kline_amount FROM kline '
            'WHERE stock_code=%s ORDER BY kline_time', (code,))
        my_rows = scur.fetchall()
        dcur.execute(
            'SELECT kline_time, kline_open, kline_high, kline_low, '
            'kline_close, kline_volume, kline_amount FROM kline '
            'WHERE stock_code=? ORDER BY kline_time', (code,))
        sq_rows = dcur.fetchall()
        assert len(my_rows) == len(sq_rows), 'sample len mismatch %s' % code
        for a, b in zip(my_rows, sq_rows):
            assert _date_str(a[0]) == b[0], 'sample date mismatch %s' % code
            for x, y in zip(a[1:], b[1:]):
                if x is None or y is None:
                    assert x is None and y is None, 'sample null mismatch %s' % code
                else:
                    assert abs(float(x) - float(y)) <= tolerance, (
                        'sample value mismatch %s %s: %r vs %r' % (code, b[0], x, y))
    print('kline OHLCV sample: OK (%d codes)' % len(sample_codes))

    # fund
    scur.execute('SELECT COUNT(*), COUNT(DISTINCT code), COUNT(DISTINCT report_date) FROM fund')
    my_fund = scur.fetchone()
    dcur.execute('SELECT COUNT(*), COUNT(DISTINCT code), COUNT(DISTINCT report_date) FROM fund')
    sq_fund = dcur.fetchone()
    print('fund rows mysql=%s sqlite=%s' % (my_fund[0], sq_fund[0]))
    print('fund codes/dates mysql=%s/%s sqlite=%s/%s' % (
        my_fund[1], my_fund[2], sq_fund[1], sq_fund[2]))
    assert tuple(int(x) for x in my_fund[:2]) == tuple(int(x) for x in sq_fund[:2]), 'fund mismatch'
    assert int(my_fund[2]) == int(sq_fund[2]), 'fund report_date mismatch'
    dcur.execute('SELECT COUNT(*) FROM (SELECT code, report_date, ranking '
                 'FROM fund GROUP BY code, report_date, ranking HAVING COUNT(*)>1)')
    assert int(dcur.fetchone()[0]) == 0, 'fund unique key conflict'
    print('fund unique key: OK')

    # fund_fetch_log
    scur.execute('SELECT COUNT(*), SUM(CASE WHEN status>=0 THEN 1 ELSE 0 END) FROM fund_fetch_log')
    my_log = scur.fetchone()
    dcur.execute('SELECT COUNT(*), SUM(CASE WHEN status>=0 THEN 1 ELSE 0 END) FROM fund_fetch_log')
    sq_log = dcur.fetchone()
    print('fund_fetch_log rows mysql=%s sqlite=%s' % (my_log[0], sq_log[0]))
    assert int(my_log[0]) == int(sq_log[0]), 'fund_fetch_log count mismatch'
    assert int(my_log[1]) == int(sq_log[1]), 'fund_fetch_log status mismatch'
    print('== all validation passed ==')


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=os.environ.get('AUTOXD_STOCK_DB') or DEFAULT_SQLITE_PATH)
    ap.add_argument('--overwrite', action='store_true', help='删除已存在的目标文件后重建')
    ap.add_argument('--mysql-host', default='localhost')
    ap.add_argument('--mysql-user', default='root')
    ap.add_argument('--mysql-passwd', default=os.environ.get('AUTOXD_MYSQL_PASSWD') or 'gochina')
    ap.add_argument('--mysql-db', default='stock')
    ap.add_argument('--batch', type=int, default=50000)
    args = ap.parse_args(argv)

    out = os.path.abspath(args.out)
    if os.path.exists(out):
        if not args.overwrite:
            print('目标文件已存在，请备份后删掉或加 --overwrite: %s' % out, file=sys.stderr)
            return 2
        os.remove(out)
        for suffix in ('-wal', '-shm'):
            p = out + suffix
            if os.path.exists(p):
                os.remove(p)
    os.makedirs(os.path.dirname(out), exist_ok=True)

    print('source mysql: %s@%s/%s' % (args.mysql_user, args.mysql_host, args.mysql_db))
    print('target sqlite: %s' % out)
    src = connect_mysql(args)
    dst = init_sqlite(out)
    dst.execute('PRAGMA journal_mode=WAL')
    dst.execute('PRAGMA synchronous=OFF')
    dst.execute('PRAGMA cache_size=-200000')
    dst.execute('PRAGMA temp_store=MEMORY')
    try:
        t0 = time.time()
        migrate_kline(src, dst, args.batch)
        migrate_fund(src, dst, args.batch)
        migrate_fund_log(src, dst)
        validate(src, dst)
        dst.execute('PRAGMA synchronous=NORMAL')
        dst.execute('ANALYZE')
        dst.commit()
        try:
            dst.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        except Exception:
            pass
        print('migration done in %.1fs' % (time.time() - t0))
        return 0
    finally:
        try:
            src.close()
        except Exception:
            pass
        try:
            dst.close()
        except Exception:
            pass


if __name__ == '__main__':
    sys.exit(main())
