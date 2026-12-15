#-*- coding:utf-8 -*-
#把主目录放到路径中， 这样可以支持不同目录中的库
import os
import numpy as np
import pandas as pd
import pandas.io.sql as psql
import sys, copy
from autoxd import stock,agl,mysql,myredis,myenum
import pyprind
import thsstockinfo
from autoxd.MultiSubProcess import MultiSubProcess

"""在日线下载完成后， 对板块指数做一次计算, 集成到play_day.bat中"""
class enum:
    bankuai_dict = 'bankuai_zhishu.bankuai_dict'

def DumpToRedis():
    """把数据放入redis， code为日线，分时会发生out of memory"""
    codes = stock.get_codes() + stock.get_dapan_codes() + stock.get_etf_codes()
    
    for code in pyprind.prog_bar(codes, title='all codes kline dump'):
        df = stock.getHisdatDf(code, method='mysql')
        #碰到新股没数据
        if len(df) == 0:
            continue
        myredis.set_obj(code, df)
        
    DumpBuankaiInfo()
    
    return True
    
def DumpBuankaiInfo():
    """记录板块信息到redis"""
    tt = agl.tic_toc()
    
    # dump ths bankuan_dict
    ths = thsstockinfo.createThs()
    dict_code_bankuais,dict_bankuai_codes = ths.getBankuais()
    bankuais = list(dict_bankuai_codes.keys())
    #get ltgbs
    df = copy.deepcopy(ths.getDf(0))

    df.loc[:, '流通A股'] = df['流通A股'].map(lambda x: agl.get_string_digit(x))
    #agl.get_string_digit(self.d['概要']['流通A股'].tolist()[0])
    d = {}
    col = '流通A股'
    df_codes = df['code'].tolist()
    for bankuai in bankuais:
        bankuai_codes = dict_bankuai_codes[bankuai]
        #print(bankuai, len(bankuai_codes), bankuai_codes)

        # 以下两种选择 都会碰到选少的情况        
        #ltgbs = df[df['code'].map(lambda x: str(x) in bankuai_codes)]['流通A股'].tolist()
        #ltgbs = df.loc[df['code'].isin(bankuai_codes), :][col].tolist()

        ltgbs =[]        
        for i, code in enumerate(bankuai_codes):
            ltgb = df[df['code'] == code][col].values[0]
            ltgbs.append(ltgb)
            #print(i, code, ltgb)
        assert (len(bankuai_codes) == len(ltgbs))
        d[bankuai] = (bankuai_codes, ltgbs)
    agl.toc()
    myredis.set_obj(enum.bankuai_dict, d)
    
    
#1. 创建表， sql保存在docs/db.sql中
#2. 表字段为name, t, c, v
def calc(bankuais):
    """对全部板块做一次指数计算, 并保存到ths_bankuai表中
    保存到redis的记录包括3部分， 结束日期， 板块列表， 各板块的series
    全部执行大概要20分钟
    """
    #print('start bankuai zhishu calc')
    end_day = stock.getKlineLastDay()
    date = agl.MyDate.s_Dec(end_day, -700)
    d = myredis.get_obj(enum.bankuai_dict)
    for bankuai in pyprind.prog_bar(bankuais, title='bankuai zhishu'):
        bankuai_codes, ltgbs = d[bankuai]
        series = stock.calc_bankuai_zhishu(bankuai_codes, date, end_day, ltgbs)
        if series.empty:
            continue
        myredis.set_obj(bankuai, series)

        
def save(df):
    """df to mysql"""
    db = mysql.createStockDb()
    #sql.write_frame(df, 'ths_bankuai', mysql.createStockDb().conn)
    for i in range(len(df)):
        n,t,c,v = 'askdf', '2014-1-2',30,30
        c,n,t,v = df.iloc[i]
        t = str(t).split(' ')[0]
        n = agl.convert(n)
        n = n.encode('gbk')
        query = 'insert into ths_bankuai values("","%s", "%s", "%f", "%f")'%(n,t,c,v)
        print(query)
        try:
            db.ExecSql(query)
        except:
            print('duplicate')
    db.ExecSql('commit')
    
def load():
    """从数据库读取板块指数 return: df"""
    sql = 'select * from zljk limit 10'
    df = psql.frame_query(sql, mysql.createStockDb().conn)
    print(df)

def run_calc(force=False):
    """执行指数计算， 放到日线获取后的执行

    每次运行都重新加载数据到 redis(不再使用 gen_data_at_curday 的当天缓存)
    force: 保留参数兼容 -f, 现在总是强制加载
    """
    if myredis.createRedis() is None:
        raise RuntimeError(
            'Redis 未运行: 板块指数计算需要 redis, 请运行 run_panhou.bat')
    a = agl.tic_toc()
    print("加载数据到redis...")
    DumpToRedis()
    d = myredis.get_obj(enum.bankuai_dict)
    d: dict
    bankuais = list(d.keys())
    cpu_num = 0 if myredis.is_enabled() else 1
    if cpu_num == 1:
        calc(bankuais)
    else:
        MultiSubProcess.run_fn(calc, bankuais, __file__, cpu_num)
    
def main(args):
    #load()
    #save('')
    #unittest()
    force = '-f' in args
    run_calc(force=force)
    #read_frame()
    
    #DumpBuankaiInfo()

if __name__ == "__main__":
    args = sys.argv[1:]
    main(args)
