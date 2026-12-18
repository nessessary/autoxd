#coding:utf8

"""用pytdx下载日线， 并插入SQLite， 盘后维护，替换之前的c实现
"""

from autoxd.pinyin import stock_pinyin3 as jx
from autoxd import stock
from autoxd.warp_pytdx import getHisdat, create as create_tdx
from autoxd import mysql
#from progressbar import ProgressBar
from tqdm import tqdm
import shutil
import sys
import time
from autoxd.agl import DateDec, CurDay
from autoxd import agl
import pandas as pd
from datetime import datetime

def is_valid_date(str_date):
    '''判断是否是一个有效的日期字符串'''
    try:
        time.strptime(str_date, "%Y-%m-%d")
    except Exception:
        return False
    #小于当前日期
    strCurDay = CurDay()
    if DateDec(str_date, strCurDay) <= 0 and DateDec(str_date, '2018-1-1')>0:
        return True
    return False
    
def is_valid_datetime(str_date):
    '''判断是否是一个有效的日期字符串'''
    try:
        time.strptime(str_date, "%Y-%m-%d %H:%M:%S")
    except Exception:
        return False
    #小于当前日期
    strCurDay = CurDay()
    str_date = str(str_date).split(' ')[0]
    if DateDec(str_date, strCurDay) <= 0 and DateDec(str_date, '2018-1-1')>0:
        return True
    return False


def _tqdm_progress(iterable):
    """固定窄列宽 ASCII 进度条，避免终端宽度/Unicode 块字符导致换行。"""
    try:
        cols = int(shutil.get_terminal_size(fallback=(80, 20)).columns)
    except Exception:
        cols = 80
    ncols = max(20, min(60, cols - 2))
    return tqdm(
        iterable,
        ncols=ncols,
        dynamic_ncols=False,
        ascii=True,
        file=sys.stdout,
    )


def get_hisdat_to_mysql():
    """用pytdx下载日线保存到mysql"""
    codes = stock.get_codes() + stock.get_dapan_codes()
    #codes = stock.get_dapan_codes()
    #codes = ['000001','688188']
    total = len(codes)
    cur_day = agl.CurDay()
    # 如果 是周六日，回退到周五
    weekday = datetime.today().weekday()
    if weekday == 5:
        cur_day = agl.MyDate.s_Dec(cur_day, -1)
    if weekday == 6:
        cur_day = agl.MyDate.s_Dec(cur_day, -2)

    # 先探活, 避免每支股票重复探测服务器
    create_tdx()
    cur_day_int = agl.DateToInt(cur_day)

    fail_count = 0
    for code in _tqdm_progress(codes):

        # check if haved
        last_day = mysql.getLastHisdatDay(code)
        if last_day is not None and agl.DateToInt(last_day) >= cur_day_int:
            fail_count = 0
            continue

        try:
            # 日线原样入库, 不需要复权
            df = stock.getHisdatDf(code, method='tdx', is_fuquan=False)
        except Exception as e:
            fail_count += 1
            print("get %s failed: %s" % (code, e))
            if fail_count >= 10:
                raise RuntimeError("连续 %d 支股票下载失败, 终止" % fail_count)
            continue
        if df is None or len(df) == 0:
            continue
        fail_count = 0

        # 向量化过滤, 避免逐行 dateutil 解析
        df = df[df['c'] > 0]
        if last_day is not None:
            df = df[df.index.strftime('%Y-%m-%d') > last_day]
        if len(df) == 0:
            continue
        dates = df.index.strftime('%Y-%m-%d')
        rows = [(code, d, r.o, r.h, r.l, r.c, r.v)
                for d, r in zip(dates, df.itertuples())]
        if rows:
            try:
                mysql.putHisdatRows(rows)
            except Exception as e:
                print("put %s failed: %s" % (code, e))
        

def test_is_valid_date():
    print(is_valid_date('2019-01-01'))
    print(is_valid_date('2019-1-1'))
    print(is_valid_date('0000-00-00'))
    print(is_valid_date('2569-06-20'))
    
if __name__ == "__main__":
    
    get_hisdat_to_mysql()
    #get_five_to_mysql()
    #test_is_valid_date()
