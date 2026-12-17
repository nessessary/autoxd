#-*- coding:utf-8 -*-
# Copyright (c) Kang Wang. All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.
# mail: nessessary@qq.com

"""SQLite 数据库适配层(保留原文件名 mysql.py 以兼容旧调用方)。

只维护三张表:
  kline            全部历史日线
  fund             基金持仓明细
  fund_fetch_log   基金抓取进度

5 分钟行情改走 TDX 直连, 不再入库。
"""
import os
import sqlite3
import threading

import pandas as pd
import pandas.io.sql as pdsql

from autoxd import agl

PANHOU_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'panhou')
DEFAULT_DB_PATH = os.path.join(PANHOU_DIR, 'datas', 'stock.db')


def get_db_path():
    """SQLite 文件路径, 可通过 AUTOXD_STOCK_DB 覆盖"""
    return os.environ.get('AUTOXD_STOCK_DB') or DEFAULT_DB_PATH


DB_PATH = get_db_path()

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

_schema_lock = threading.Lock()
_schema_ready = set()


def _date_str(v):
    if v is None:
        return None
    if hasattr(v, 'isoformat'):
        return v.isoformat().split('T')[0].split(' ')[0]
    return str(v).split(' ')[0]


def _datetime_str(v):
    if v is None:
        return None
    if hasattr(v, 'strftime'):
        return v.strftime('%Y-%m-%d %H:%M:%S')
    return str(v)


def _ensure_schema(conn, path):
    key = os.path.abspath(path)
    if key in _schema_ready:
        return
    with _schema_lock:
        if key in _schema_ready:
            return
        for sql in SCHEMA_SQL:
            conn.execute(sql)
        conn.commit()
        _schema_ready.add(key)


def connect(db_path=None):
    path = db_path or get_db_path()
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30, check_same_thread=False)
    conn.execute('PRAGMA journal_mode=WAL')
    conn.execute('PRAGMA busy_timeout=5000')
    conn.execute('PRAGMA synchronous=NORMAL')
    _ensure_schema(conn, path)
    return conn


class StockMysql:
    """SQLite 连接包装(保留类名兼容旧代码)"""

    def __init__(self, charset='utf-8'):
        self.conn = connect()
        self.cursor = self.conn.cursor()

    def getGupiao(self):
        self.cursor.execute('select distinct stock_code from kline order by stock_code')
        return [row[0] for row in self.cursor.fetchall()]

    def getKline(self, code, start_day='', end_day=''):
        sql = 'select * from kline where stock_code=?'
        params = [str(code)]
        if start_day != '':
            sql += ' and kline_time>=?'
            params.append(_date_str(start_day))
        if end_day != '':
            sql += ' and kline_time<=?'
            params.append(_date_str(end_day))
        self.cursor.execute(sql, params)
        return self.cursor.fetchall()

    def getCurrentPrice(self, code):
        self.cursor.execute(
            'select kline_close from kline where stock_code=? '
            'order by kline_time desc limit 1', (str(code),))
        row = self.cursor.fetchone()
        if row and row[0] is not None:
            return float(row[0])
        return 20.0

    def getFenshi(self, code, date):
        """分时表已废弃, 不再迁移; 保留空实现避免旧接口报错"""
        return []

    def ExecSql(self, sql):
        """兼容旧接口: commit/rollback 或执行一条 SQL"""
        s = sql.strip().lower()
        if s == 'commit':
            self.conn.commit()
            return None
        if s == 'rollback':
            self.conn.rollback()
            return None
        self.cursor.execute(sql)
        if self.cursor.description is not None:
            return self.cursor.fetchall()
        return None

    def DelKlineCode(self, code):
        self.cursor.execute('delete from kline where stock_code=?', (str(code),))

    def __del__(self):
        try:
            if getattr(self, 'cursor', None):
                self.cursor.close()
        except Exception:
            pass
        try:
            if getattr(self, 'conn', None):
                self.conn.close()
        except Exception:
            pass


def _check_ohlc(code, date, o, h, l, c):
    """校验 OHLC 语义, 防止 high/open/low/close 写反"""
    try:
        o, h, l, c = float(o), float(h), float(l), float(c)
    except (TypeError, ValueError):
        raise ValueError('invalid OHLC %s %s: %r' % (code, date, (o, h, l, c)))
    eps = 1e-4
    if h + eps < max(o, c, l) or l - eps > min(o, c, h):
        raise ValueError(
            'invalid OHLC %s %s: o=%s h=%s l=%s c=%s '
            '(expect high>=max(o,c,l), low<=min(o,c,h))'
            % (code, date, o, h, l, c))


def getHisdat(code, start_day='', end_day=''):
    """return: pandas.DataFrame columns o,h,l,c,v"""
    con = connect()
    try:
        sql = ('select kline_time,kline_open,kline_high,kline_low,'
               'kline_close,kline_volume from kline where stock_code=?')
        params = [str(code)]
        if start_day != '':
            sql += ' and kline_time>=?'
            params.append(_date_str(start_day))
        if end_day != '':
            sql += ' and kline_time<=?'
            params.append(_date_str(end_day))
        d = pdsql.read_sql_query(sql, con, params=params)
    finally:
        con.close()
    if len(d) == 0:
        return pd.DataFrame(columns=list('ohlcv'))
    d.index = pd.DatetimeIndex(pd.to_datetime(d.pop('kline_time')))
    d = d.rename(columns={'kline_open': 'o', 'kline_high': 'h',
                          'kline_low': 'l', 'kline_close': 'c',
                          'kline_volume': 'v'})
    return d[list('ohlcv')].astype(float).sort_index()


def putHisdat(df):
    """写入日线 DataFrame(需包含 kline 列), 保留旧接口"""
    db = createStockDb()
    df.to_sql(con=db.conn, name='kline', if_exists='append', index=False)
    db.conn.commit()


def putHisdatRow(code, date, o, h, l, c, v):
    _check_ohlc(code, date, o, h, l, c)
    db = createStockDb()
    sql = ('insert into kline (stock_code,kline_time,kline_open,kline_high,'
           'kline_low,kline_close,kline_volume) values (?,?,?,?,?,?,?) '
           'on conflict(stock_code,kline_time) do update set '
           'kline_open=excluded.kline_open, kline_high=excluded.kline_high, '
           'kline_low=excluded.kline_low, kline_close=excluded.kline_close, '
           'kline_volume=excluded.kline_volume')
    db.cursor.execute(sql, (str(code), _date_str(date), float(o), float(h),
                            float(l), float(c), float(v)))
    db.conn.commit()


def putHisdatRows(rows):
    """批量插入/更新 kline, 一次 commit
    rows: list of (code, date, o, h, l, c, v)"""
    if not rows:
        return 0
    for r in rows:
        _check_ohlc(r[0], r[1], r[2], r[3], r[4], r[5])
    db = createStockDb()
    sql = ('insert into kline (stock_code,kline_time,kline_open,kline_high,'
           'kline_low,kline_close,kline_volume) values (?,?,?,?,?,?,?) '
           'on conflict(stock_code,kline_time) do update set '
           'kline_open=excluded.kline_open, kline_high=excluded.kline_high, '
           'kline_low=excluded.kline_low, kline_close=excluded.kline_close, '
           'kline_volume=excluded.kline_volume')
    params = [(str(r[0]), _date_str(r[1]), float(r[2]), float(r[3]),
               float(r[4]), float(r[5]), float(r[6])) for r in rows]
    db.cursor.executemany(sql, params)
    db.conn.commit()
    return len(params)


def getLastHisdatDay(code):
    """获取该股票在 kline 表中的最后日期
    return: str 'YYYY-MM-DD' or None"""
    db = createStockDb()
    db.cursor.execute('select max(kline_time) from kline where stock_code=?',
                      (str(code),))
    row = db.cursor.fetchone()
    if row and row[0]:
        return str(row[0])
    return None


_fund_cols = ('code', 'code_name', 'report_date', 'ranking', 'stock_symbol',
              'stock_name', 'ratio', 'stock_num', 'market_value')


def putFundRows(rows):
    """批量写入 fund 表, 幂等(唯一键冲突时更新), 一个事务提交
    rows: list of dict/Series, 键见 _fund_cols
    return: 写入行数"""
    rows = [r for r in rows if r is not None]
    if not rows:
        return 0
    db = createFundDb()
    sql = ('insert into fund (%s) values (%s) '
           'on conflict(code, report_date, ranking) do update set '
           'code_name=excluded.code_name, stock_symbol=excluded.stock_symbol, '
           'stock_name=excluded.stock_name, ratio=excluded.ratio, '
           'stock_num=excluded.stock_num, market_value=excluded.market_value'
           % (','.join(_fund_cols), ','.join(['?'] * len(_fund_cols))))
    params = []
    for r in rows:
        params.append((
            str(r['code']), r['code_name'], _date_str(r['report_date']),
            int(r['ranking']), r['stock_symbol'], r['stock_name'],
            float(r['ratio']), float(r['stock_num']), float(r['market_value']),
        ))
    db.cursor.executemany(sql, params)
    db.conn.commit()
    return len(params)


def putFundRow(row):
    """写入单行, 保留旧接口"""
    return putFundRows([row])


def createFundFetchLog():
    """已处理状态表: (code, period) 唯一, status 1=有持仓 0=无持仓 -1=失败"""
    db = createFundDb()
    db.cursor.execute("""
        create table if not exists fund_fetch_log (
          code      text    not null,
          period    text    not null,
          status    integer not null,
          rows_cnt  integer not null default 0,
          fetched_at text   not null,
          primary key (code, period)
        )""")
    db.cursor.execute(
        'create index if not exists idx_fund_period_status '
        'on fund_fetch_log(period, status)')
    db.conn.commit()


def getFetchedCodes(period):
    """某个报告期已处理的code集合(失败的除外, 下次会重试)"""
    db = createFundDb()
    db.cursor.execute(
        'select code from fund_fetch_log where period=? and status>=0',
        (_date_str(period),))
    return set(row[0] for row in db.cursor.fetchall())


def putFundFetchLog(code, period, status, rows_cnt=0):
    db = createFundDb()
    db.cursor.execute(
        'insert into fund_fetch_log '
        '(code, period, status, rows_cnt, fetched_at) '
        'values (?,?,?,?,CURRENT_TIMESTAMP) '
        'on conflict(code, period) do update set '
        'status=excluded.status, rows_cnt=excluded.rows_cnt, '
        'fetched_at=excluded.fetched_at',
        (str(code), _date_str(period), int(status), int(rows_cnt)))
    db.conn.commit()


def putFundFetchLogs(codes, period, status, rows_cnt=0):
    """批量导入已处理记录, 用于迁移"""
    db = createFundDb()
    sql = ('insert into fund_fetch_log '
           '(code, period, status, rows_cnt, fetched_at) '
           'values (?,?,?,?,CURRENT_TIMESTAMP) '
           'on conflict(code, period) do update set '
           'status=excluded.status, rows_cnt=excluded.rows_cnt, '
           'fetched_at=excluded.fetched_at')
    p = _date_str(period)
    db.cursor.executemany(
        sql, [(str(c), p, int(status), int(rows_cnt)) for c in codes])
    db.conn.commit()
    return len(codes)


def getFundCodes():
    """历史上出现过持仓记录的基金代码(用于区分'本来没持仓'和'抓取失败')"""
    db = createFundDb()
    db.cursor.execute('select distinct code from fund')
    return set(row[0] for row in db.cursor.fetchall())


def getFund():
    """return: df"""
    con = connect()
    try:
        return pdsql.read_sql_query('select * from fund', con)
    finally:
        con.close()


_db_local = threading.local()


def createStockDb():
    """每个线程一个 SQLite 连接"""
    db = getattr(_db_local, 'db', None)
    if db is None:
        db = StockMysql()
        _db_local.db = db
    return db


_fund_db_local = threading.local()


def createFundDb():
    """每个线程一个 SQLite 连接"""
    db = getattr(_fund_db_local, 'db', None)
    if db is None:
        db = StockMysql()
        _fund_db_local.db = db
    return db


def check_mysql():
    try:
        con = connect()
        try:
            con.execute('select 1').fetchone()
        finally:
            con.close()
        return True
    except Exception:
        return False


check_db = check_mysql


def get_codes():
    return createStockDb().getGupiao()


def main(args=None):
    print('end')


if __name__ == '__main__':
    import sys
    main(sys.argv[1:])
