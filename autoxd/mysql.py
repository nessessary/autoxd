#-*- coding:utf-8 -*-
# Copyright (c) Kang Wang. All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.
# mail: nessessary@qq.com

#to define key is F4
try:
    import MySQLdb, struct
except:
    pass
import pandas.io.sql as pdsql
import pandas as pd
import numpy as np
from autoxd import agl
########################################################################

"""在host中配置mydata.com 对应mysql服务器ip"""

class StockMysql:
    """Stock mysql handle"""

    conn = ''
    if 0: cursor = MySQLdb.cursors.Cursor()
    cursor = ''

    #----------------------------------------------------------------------
    def __init__(self, charset='gb2312'):
        """Constructor"""
        self.conn = MySQLdb.connect(host='localhost', user='root', passwd='gochina', db='stock', charset=charset)
        self.cursor = self.conn.cursor();	

    def getGupiao(self):
        #self.cursor.execute("select * from gupiao where substring(stock_code,1,1)!='3'")
        self.cursor.execute("select DISTINCT stock_code from kline")
        gupiao = []
        for row in self.cursor.fetchall():
            #print row[0], row[1], row[2]
            gupiao.append(row[0])
        #gupiao.append(u'999999')
        #gupiao.append(u'399001')
        return gupiao
    def getGuPiaoList(self):
        sql = "select * from gupiao "
        self.cursor.execute(sql)
        return self.cursor.fetchall()

    def getOneGupiao(self, id):
        """return [id, gupiao]"""
        self.cursor.execute("select * from gupiao where substring(stock_code,1,1)!='3' and id>"+str(id)+" limit 1")
        gupiao = []
        id = 0
        for row in self.cursor.fetchall():
            #print row[0], row[1], row[2]
            id = row[0]
            gupiao.append(row[1])
        return [id, gupiao[0]]

    #
    # 获取股票详细信息
    #----------------------------------------------------------------------
    def getGupiaoInfo(self, code):
        """"""
        sql = "select * from gupiao where stock_code='"+code+"'"
        self.cursor.execute(sql)
        return self.cursor.fetchall()

    def getKline(self, code, start_day='', end_day=''):
        sql = "select * from kline where stock_code='"+code+"'"
        if start_day !='' :
            sql += " and kline_time>='" + start_day + "'"
        if end_day !='' :
            sql += " and kline_time<='" + end_day + "'"
        self.cursor.execute(sql)
        return self.cursor.fetchall()
    def getKline30(self, code, start_day='', end_day=''):
        sql = "select * from kline30 where stock_code='"+code+"'"
        if start_day !='' :
            sql += " and kline_time>='" + start_day + "'"
        if end_day !='' :
            end_day = agl.MyDate(end_day).Add(1)
            end_day = str(end_day)
            sql += " and kline_time<='" + end_day + "'"
        self.cursor.execute(sql)
        return self.cursor.fetchall()
    def getCurrentPrice(self, code):
        sql = "select * from kline where stock_code='"+code+"' order by kline_time desc limit 1"
        row = self.cursor.execute(sql)
        if row> 0:
            return self.cursor.fetchone()[6]
        return 20
    def __del__(self):
        self.cursor.close();
        self.conn.close();


    #
    #从复权表获取k线
    #----------------------------------------------------------------------
    def getFuQuanKline(self, code, start_day='', end_day=''):
        """"""
        sql = "select * from kline_fuquan where stock_code='"+code+"'"
        if start_day !='' :
            sql += " and kline_time>='" + start_day + "'"
        if end_day !='' :
            sql += " and kline_time<='" + end_day + "'"
        self.cursor.execute(sql)
        return self.cursor.fetchall()

    #
    #----------------------------------------------------------------------
    def getFenshi(self, code, date):
        """"""
        sql = "select fenshi_data as a , fenshi_day as b from fenshi where stock_code='"+code+"' and fenshi_day='"+date+"' limit 1"
        self.cursor.execute(sql)
        #print self.cursor.fetchall()
        result = []
        n = 15
        for blob , day in self.cursor.fetchall():
            #	    $format = 'ltime/lprice/lorder/Sd/CbSell';
            for i in range(0, len(blob)/15):
                result.append(struct.unpack("=iiihb", blob[n*i:n*(i+1)]))
            #print day, blob
        return result


    def ExecSql(self, sql):
        """新建一个表"""
        self.cursor.execute(sql)
        return self.cursor.fetchall()
    def DelKlineCode(self, code):
        sql = "delete from kline where stock_code='"+code+"';"
        self.cursor.execute(sql)

import sys
import threading

def DeleteSomeCodes():
    """删除指数日线"""
    db = StockMysql()
    sql = "SELECT DISTINCT stock_code FROM kline WHERE SUBSTRING(kline.stock_code,1,2)='88'";
    codes = db.ExecSql(sql)
    for code in codes:
        db.DelKlineCode(code[0])
    db.ExecSql('commit')
def DeleteFenshi(day='2011-1-1'):
    """删除分时表里的早期数据"""
    import h5py
    db = StockMysql()
    sql = "SELECT DISTINCT stock_code FROM fenshi";
    codes = db.ExecSql(sql)
    for code in codes:
        code = code[0]
        print(code)
        sql = "delete from fenshi where fenshi_day<'"+day+"' and stock_code='"+code+"';"
        db.ExecSql(sql)
        db.ExecSql('commit')

def _check_ohlc(code, date, o, h, l, c):
    """校验 OHLC 语义, 防止 high/open/low/close 写反。"""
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
    """return: pandas.DateFrame columns o,h,l,c,v"""
    con = MySQLdb.connect(host='localhost', user='root', passwd='gochina', db='stock', charset='gb2312')
    sql = ("select kline_time,kline_open,kline_high,kline_low,"
           "kline_close,kline_volume from kline where stock_code='"+code+"'")
    if start_day !='' :
        sql += " and kline_time>='" + start_day + "'"
    if end_day !='' :
        sql += " and kline_time<='" + end_day + "'"
    d = pdsql.read_sql(sql, con)
    if len(d) == 0:
        return pd.DataFrame(columns=list('ohlcv'))
    d.index = pd.DatetimeIndex(d.pop('kline_time'))
    d = d.rename(columns={'kline_open': 'o', 'kline_high': 'h',
                          'kline_low': 'l', 'kline_close': 'c',
                          'kline_volume': 'v'})
    return d[list('ohlcv')].astype(float).sort_index()

def putHisdat(df):
    tbl_name = 'kline'
    df.to_sql(con=createStockDb().conn, name=tbl_name,if_exists='append', flavor='mysql')
def putHisdatRow(code, date, o,h,l,c,v):
    _check_ohlc(code, date, o, h, l, c)
    db = createStockDb()
    sql = "insert into kline (stock_code,kline_time,kline_open,kline_high,kline_low,kline_close,kline_volume) VALUES('%s','%s',%.2f,%.2f,%.2f,%.2f,%f)"%\
            (code, date, o, h, l, c, v)
    db.ExecSql(sql)
    db.ExecSql('commit')
def putHisdatRows(rows):
    """批量插入kline, 一次commit
    rows: list of (code, date, o, h, l, c, v)"""
    for r in rows:
        _check_ohlc(r[0], r[1], r[2], r[3], r[4], r[5])
    db = createStockDb()
    sql = "insert into kline (stock_code,kline_time,kline_open,kline_high,kline_low,kline_close,kline_volume) VALUES(%s,%s,%s,%s,%s,%s,%s)"
    db.cursor.executemany(sql, rows)
    db.conn.commit()
def getLastHisdatDay(code):
    """获取该股票在kline表中的最后日期 return: str 'YYYY-MM-DD' or None"""
    db = createStockDb()
    db.cursor.execute("select max(kline_time) from kline where stock_code=%s", (code,))
    row = db.cursor.fetchone()
    if row and row[0]:
        return str(row[0])
    return None
_fund_cols = ('code', 'code_name', 'report_date', 'ranking', 'stock_symbol',
              'stock_name', 'ratio', 'stock_num', 'market_value')

def putFundRows(rows):
    """批量写入fund表, 幂等(唯一键冲突时更新数值列), 一个事务提交
    rows: list of dict/Series, 键见_fund_cols
    return: 写入行数"""
    rows = [r for r in rows if r is not None]
    if not rows:
        return 0
    db = createFundDb()
    sql = ("insert into fund (%s) values (%s) "
           "on duplicate key update code_name=values(code_name), ratio=values(ratio), "
           "stock_num=values(stock_num), market_value=values(market_value)"
           % (','.join(_fund_cols), ','.join(['%s'] * len(_fund_cols))))
    params = [tuple(r[c] for c in _fund_cols) for r in rows]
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
          code      varchar(20) not null,
          period    date        not null,
          status    tinyint     not null,
          rows_cnt  int         not null default 0,
          fetched_at datetime   not null,
          primary key (code, period),
          key idx_period_status (period, status)
        ) engine=InnoDB default charset=utf8mb3""")
    db.conn.commit()

def getFetchedCodes(period):
    """某个报告期已处理的code集合(失败的除外, 下次会重试)"""
    db = createFundDb()
    db.cursor.execute("select code from fund_fetch_log where period=%s and status>=0", (period,))
    return set(row[0] for row in db.cursor.fetchall())

def putFundFetchLog(code, period, status, rows_cnt=0):
    db = createFundDb()
    db.cursor.execute(
        "insert into fund_fetch_log (code, period, status, rows_cnt, fetched_at) "
        "values (%s,%s,%s,%s,now()) "
        "on duplicate key update status=values(status), rows_cnt=values(rows_cnt), "
        "fetched_at=values(fetched_at)",
        (code, period, status, rows_cnt))
    db.conn.commit()

def putFundFetchLogs(codes, period, status, rows_cnt=0):
    """批量导入已处理记录, 用于迁移"""
    db = createFundDb()
    sql = ("insert into fund_fetch_log (code, period, status, rows_cnt, fetched_at) "
           "values (%s,%s,%s,%s,now()) "
           "on duplicate key update status=values(status), rows_cnt=values(rows_cnt), "
           "fetched_at=values(fetched_at)")
    db.cursor.executemany(sql, [(c, period, status, rows_cnt) for c in codes])
    db.conn.commit()
    return len(codes)

def getFundCodes():
    """历史上出现过持仓记录的基金代码(用于区分'本来没持仓'和'抓取失败')"""
    db = createFundDb()
    db.cursor.execute("select distinct code from fund")
    return set(row[0] for row in db.cursor.fetchall())

def getFund():
    """return: df"""
    con = MySQLdb.connect(host='localhost', user='root', passwd='gochina', db='stock', charset='utf8mb4')
    sql = "select * from fund"
    return pdsql.read_sql(sql, con)

def getFiveHisdat(code, start_day='', end_day=''):
    """return: pandas.DateFrame"""
    con = MySQLdb.connect(host='localhost', user='root', passwd='gochina', db='stock', charset='gb2312')
    sql = "select * from kline5min where stock_code='"+code+"'"
    if start_day !='' :
        sql += " and kline_time>='" + start_day + "'"
    if end_day !='' :
        sql += " and kline_time<=date_add('" + end_day + "', interval 1 day)"
    d = pdsql.read_sql(sql, con)
    d = np.array(d)
    return pd.DataFrame(d[:,3:], index=pd.DatetimeIndex(d[:,2]), dtype=float, columns=list('ohlcv'))

def putFiveHisdat(df):
    tbl_name = 'kline5min'
    df.to_sql(con=createStockDb().conn, name=tbl_name,if_exists='append', flavor='mysql')
def putFiveHisdatRow(code, date, o,h,l,c,v):
    db = createStockDb()
    sql = "insert into kline5min (stock_code,kline_time,kline_open,kline_high,kline_low,kline_close,kline_volume) VALUES('%s','%s',%.2f,%.2f,%.2f,%.2f,%f)"%\
            (code, date, o, h, l, c, v)
    db.ExecSql(sql)
    db.ExecSql('commit')
    
_db_local = threading.local()

def createStockDb():
    """每个线程一个连接(MySQLdb连接不是线程安全的, 多线程共用会导致堆损坏)"""
    db = getattr(_db_local, 'db', None)
    if db is None:
        db = StockMysql()
        _db_local.db = db
    return db

_fund_db_local = threading.local()

def createFundDb():
    """fund相关表用utf8mb4连接, 股票名里有gb2312之外的生僻字(如'碁'/'璟')"""
    db = getattr(_fund_db_local, 'db', None)
    if db is None:
        db = StockMysql(charset='utf8mb4')
        _fund_db_local.db = db
    return db

def check_mysql():
    try:
        createStockDb()
        return True
    except:
        return False
    
def get_codes():
    return createStockDb().getGupiao()

class myException(Exception):
    def __init__(self, errorcode, info):
        self.errorcode = errorcode
        self.info = info
        
_yc_lock = threading.Lock()


class TblYc(object):
    """预测表"""
    def __init__(self):
        self.db = createStockDb()
    def _rollback(self):
        try:
            self.db.conn.rollback()
        except Exception:
            pass

    def insert(self, corp, name,code,adjust, jll,yc_year: int,report_date):
        try:
            
            sql = "insert into yc(corp, name,code,adjust,jll,yc_year,report_date) values('%s','%s','%s','%s','%s',%d,'%s');" %\
                (corp, name,code,adjust, jll,yc_year,report_date)
            with _yc_lock:
                self.db.ExecSql(sql)
                self.db.ExecSql('commit')
        except MySQLdb.IntegrityError as e:
            # unique conflict; 必须回滚, 否则事务会一直持有锁
            self._rollback()
        except Exception:
            self._rollback()
            raise
                
        return True

    def insert_many(self, rows):
        """批量写入预测表, 忽略重复, 一次commit

        rows: [(corp, name, code, adjust, jll, yc_year, report_date), ...]
        return: 写入行数
        """
        if not rows:
            return 0
        sql = ("insert ignore into yc(corp, name, code, adjust, jll, yc_year, report_date) "
               "values(%s, %s, %s, %s, %s, %s, %s)")
        with _yc_lock:
            try:
                n = self.db.cursor.executemany(sql, rows)
                self.db.conn.commit()
                return n
            except Exception:
                self._rollback()
                raise
        
    def get(self, code, year):
        sql = "select * from yc where yc.code=%s and yc.yc_year >= %s" % (code, year)
        return pdsql.read_sql(sql, self.db.conn)
        
class Tc:
    """保存实盘交易信息"""
    class enum:
        zhijin = 'tc_zhijin'
        chenjiao = 'tc_chenjiao'
    def __init__(self):
        self.db = createStockDb().conn
    def getZhiJinCols(self):
        """mysql 表的col return: list"""
        return ['yu_e','ke_yong','shi_zhi','zhi_can']
    def getChenJiaoCols(self):
        """return: list"""
        return ['stock_code','is_sell','num','price','money','trade_id']
    def save(self, df, tbl_name):
        df.to_sql(con=self.db, name=tbl_name,if_exists='append', flavor='mysql')
    def load(self, tbl_name):
        sql = 'select * from %s'%(tbl_name)
        return pdsql.read_sql(sql, self.db)
def main(args):
    #DeleteFenshi()
    print("end")

if __name__ == "__main__":
    args = sys.argv[1:]
    main(args)