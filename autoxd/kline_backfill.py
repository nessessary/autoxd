#coding:utf8
"""用在线行情(baostock)补足 sqlite kline 缺失的日线。

特点:
  - baostock 取不复权日线, 与 mysql.kline 的原始价格口径一致;
  - 只插入 mysql 缺失的交易日, 默认不覆盖已有行;
  - --repair 时用 baostock 修正与 mysql 明显不一致的行;
  - --rewrite 时用 baostock 重写全部重叠日期(会修正本地 kline 的
    OHLC 列错位: open/high/low/close 实际存成了 high/open/close/low);
  - --swap-invalid 只交换 OHLC 非法的行, 不碰已经正确的行;
  - 默认 dry-run, 加 --apply 才写库。

用法:
  python -m autoxd.kline_backfill --codes 300308,300346 --start 2023-01-01 --end 2026-11-05
  python -m autoxd.kline_backfill --swap-invalid --apply
  python -m autoxd.kline_backfill --codes 300308 --start 2023-01-01 --rewrite --apply
  python -m autoxd.kline_backfill --all --start 2015-01-01 --rewrite --apply
"""
import argparse
import os
import sys

import numpy as np
import pandas as pd

from autoxd import mysql


def to_bs_code(code):
    code = str(code).strip()
    if code.startswith(('sh.', 'sz.')):
        return code
    if code.startswith(('sh', 'sz')):
        return code[:2] + '.' + code[2:]
    if code.startswith(('6', '9')):
        return 'sh.' + code
    if code.startswith(('0', '3')):
        return 'sz.' + code
    return None


def fetch_baostock(bs, code, start, end):
    bs_code = to_bs_code(code)
    if bs_code is None:
        return None
    fields = 'date,code,open,high,low,close,volume,amount'
    rs = bs.query_history_k_data_plus(
        bs_code, fields, start_date=start, end_date=end,
        frequency='d', adjustflag='3')
    if rs.error_code != '0':
        raise RuntimeError('%s: %s %s' % (code, rs.error_code, rs.error_msg))
    rows = []
    while rs.next():
        rows.append(rs.get_row_data())
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=fields.split(','))
    df = df[df['close'].astype(str).str.len() > 0]
    df = df[df['volume'].astype(str).str.len() > 0]
    if len(df) == 0:
        return df
    out = pd.DataFrame({
        'o': pd.to_numeric(df['open'], errors='coerce'),
        'h': pd.to_numeric(df['high'], errors='coerce'),
        'l': pd.to_numeric(df['low'], errors='coerce'),
        'c': pd.to_numeric(df['close'], errors='coerce'),
        'v': pd.to_numeric(df['volume'], errors='coerce') / 100.0,
        'a': pd.to_numeric(df['amount'], errors='coerce'),
    })
    out.index = pd.DatetimeIndex(pd.to_datetime(df['date']))
    out = out.dropna(subset=['o', 'h', 'l', 'c', 'v'])
    out = out[out['c'] > 0]
    return out.sort_index()


def mysql_dates(code, start, end):
    df = mysql.getHisdat(code, start, end)
    if len(df) == 0:
        return pd.DataFrame()
    return df


def insert_missing(db, code, bs_df, missing, apply):
    if not missing:
        return 0
    sql = ('insert or ignore into kline '
           '(stock_code,kline_time,kline_open,kline_high,kline_low,'
           'kline_close,kline_volume,kline_amount) '
           'values (?,?,?,?,?,?,?,?)')
    rows = []
    for dt in missing:
        r = bs_df.loc[dt]
        rows.append((code, dt.date().isoformat(), float(r['o']),
                     float(r['h']), float(r['l']), float(r['c']),
                     float(r['v']),
                     None if pd.isna(r['a']) else float(r['a'])))
    if apply:
        db.cursor.executemany(sql, rows)
        db.conn.commit()
    return len(rows)


def repair_rows(db, code, mysql_df, bs_df, bad_dates, apply):
    if not bad_dates:
        return 0
    sql = ('update kline set kline_open=?, kline_high=?, kline_low=?,'
           'kline_close=?, kline_volume=?, kline_amount=? '
           'where stock_code=? and kline_time=?')
    rows = []
    for dt in bad_dates:
        r = bs_df.loc[dt]
        rows.append((float(r['o']), float(r['h']), float(r['l']),
                     float(r['c']), float(r['v']),
                     None if pd.isna(r['a']) else float(r['a']),
                     code, dt.date().isoformat()))
    if apply:
        db.cursor.executemany(sql, rows)
        db.conn.commit()
    return len(rows)


def swap_invalid(db, apply=False):
    """只交换 OHLC 非法的行, 不碰已经正确的行。"""
    cond = (
        'kline_open <= 0 or kline_close <= 0 '
        'or kline_high < kline_low '
        'or kline_high < max(kline_open, kline_close, kline_low) '
        'or kline_low > min(kline_open, kline_close, kline_high)')
    db.cursor.execute('select count(*) from kline where ' + cond)
    n = int(db.cursor.fetchone()[0])
    print('invalid OHLC rows:', n)
    if not apply:
        print('[dry-run] 加 --apply 执行')
        return n
    db.cursor.execute(
        'select id,kline_open,kline_high,kline_low,kline_close '
        'from kline where ' + cond)
    params = [(r[2], r[1], r[4], r[3], r[0]) for r in db.cursor.fetchall()]
    db.cursor.executemany(
        'update kline set kline_open=?, kline_high=?, kline_low=?, '
        'kline_close=? where id=?', params)
    db.conn.commit()
    print('swapped invalid rows:', n)
    return n


def run_one(bs, db, code, start, end, repair=False, rewrite=False,
            tol=0.01, apply=False, verbose=True):
    m = mysql_dates(code, start, end)
    bs_df = fetch_baostock(bs, code, start, end)
    if bs_df is None:
        return dict(code=code, mysql=0, bs=0, missing=0, repair=0,
                    error='unsupported code')
    if len(bs_df) == 0:
        return dict(code=code, mysql=len(m), bs=0, missing=0, repair=0,
                    error='no baostock data')
    if len(m) > 0:
        m_dates = set(pd.DatetimeIndex(m.index).normalize())
    else:
        m_dates = set()
    bs_dates = set(bs_df.index.normalize())
    missing = sorted(bs_dates - m_dates)
    bad = []
    common = sorted(bs_dates & m_dates)
    if rewrite and len(m) > 0:
        # 本地 kline 的 OHLC 列顺序整体错位, 必须整段重写
        bad = common
    elif repair and len(m) > 0:
        for dt in common:
            if dt not in bs_df.index or dt not in m.index:
                continue
            rb = bs_df.loc[dt]
            rm = m.loc[dt]
            base = max(abs(float(rb['c'])), 1e-9)
            if abs(float(rb['c']) - float(rm['c'])) / base > tol:
                bad.append(dt)
    n_missing = insert_missing(db, code, bs_df, missing, apply)
    n_repair = repair_rows(db, code, m, bs_df, bad, apply)
    if verbose:
        print('%-8s mysql=%-6d bs=%-6d missing=%-6d repair=%-4d%s' % (
            code, len(m), len(bs_df), len(missing), len(bad),
            '' if apply else '  [dry-run]'))
        if missing[:3]:
            print('  missing sample:', [d.date().isoformat()
                                        for d in missing[:3]])
    return dict(code=code, mysql=len(m), bs=len(bs_df),
                missing=len(missing), repair=len(bad), error='')


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    p = argparse.ArgumentParser()
    p.add_argument('--codes', default='')
    p.add_argument('--codes-file', default='')
    p.add_argument('--all', action='store_true')
    p.add_argument('--start', default='2010-01-01')
    p.add_argument('--end', default=pd.Timestamp.today()
                   .strftime('%Y-%m-%d'))
    p.add_argument('--repair', action='store_true')
    p.add_argument('--rewrite', action='store_true',
                   help='重写全部重叠日期, 修正 OHLC 列顺序')
    p.add_argument('--swap-invalid', action='store_true',
                   help='只交换 OHLC 非法的行, 修正 open/high/low/close 错位')
    p.add_argument('--tol', type=float, default=0.01)
    p.add_argument('--apply', action='store_true')
    args = p.parse_args(argv)

    if args.swap_invalid:
        db = mysql.createStockDb()
        swap_invalid(db, apply=args.apply)
        return 0

    codes = []
    if args.codes:
        codes.extend([c.strip() for c in args.codes.split(',') if c.strip()])
    if args.codes_file:
        with open(args.codes_file, encoding='utf-8') as f:
            codes.extend([line.strip().split(',')[0]
                          for line in f if line.strip()])
    if args.all:
        codes = mysql.get_codes()
    codes = list(dict.fromkeys(codes))
    if not codes:
        print('请用 --codes / --codes-file / --all 指定股票', file=sys.stderr)
        return 2

    import baostock as bs
    lg = bs.login()
    if lg.error_code != '0':
        print('baostock login failed: %s %s' % (lg.error_code, lg.error_msg),
              file=sys.stderr)
        return 3
    db = mysql.createStockDb()
    summary = []
    try:
        for i, code in enumerate(codes):
            try:
                r = run_one(bs, db, code, args.start, args.end,
                            repair=args.repair, rewrite=args.rewrite,
                            tol=args.tol, apply=args.apply)
            except Exception as e:
                r = dict(code=code, mysql=0, bs=0, missing=0, repair=0,
                         error=str(e))
                print('%-8s ERROR %s' % (code, e), file=sys.stderr)
                if not args.apply:
                    pass
            summary.append(r)
    finally:
        bs.logout()
    df = pd.DataFrame(summary)
    print('\n== summary ==')
    print('codes=%d  missing=%d  repair=%d  apply=%s' % (
        len(df), int(df['missing'].sum()), int(df['repair'].sum()),
        args.apply))
    print(df.to_string(index=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
