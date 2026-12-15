#-*- coding:utf-8 -*-
#把主目录放到路径中， 这样可以支持不同目录中的库
import os
import numpy as np
import pandas as pd
import pandas.io.sql as psql
import sys, copy
from autoxd import stock,agl,mysql,myenum
import pickle
import pyprind
import thsstockinfo
from autoxd.MultiSubProcess import MultiSubProcess

"""在日线下载完成后， 对板块指数做一次计算, 集成到play_day.bat中"""
class enum:
    bankuai_dict = 'bankuai_zhishu.bankuai_dict'

def DumpToCache():
    """把全市场日线写入本地快照, 板块信息写入本地文件"""
    codes = stock.get_codes() + stock.get_dapan_codes() + stock.get_etf_codes()
    n = stock.dump_hisdat_snapshot(codes)
    d = DumpBuankaiInfo()
    path = stock.cache_path('meta', 'bankuai_dict.pkl')
    with open(path, 'wb') as f:
        pickle.dump(d, f, protocol=pickle.HIGHEST_PROTOCOL)
    print('hisdat %d, bankuai_dict saved: %s' % (n, path))
    return d

def DumpBuankaiInfo():
    """记录板块信息"""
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
    return d
    
    
#1. 创建表， sql保存在docs/db.sql中
#2. 表字段为name, t, c, v
def calc(args):
    """对全部板块做一次指数计算, 返回每个板块的 series
    args: (bankuais, d) 或 bankuais; d: bankuai -> (codes, ltgbs)
    """
    if isinstance(args, tuple) and len(args) == 2:
        bankuais, d = args
    else:
        bankuais = args
        path = stock.cache_path('meta', 'bankuai_dict.pkl')
        with open(path, 'rb') as f:
            d = pickle.load(f)
    end_day = stock.getKlineLastDay()
    date = agl.MyDate.s_Dec(end_day, -700)
    rows = []
    for bankuai in pyprind.prog_bar(bankuais, title='bankuai zhishu'):
        bankuai_codes, ltgbs = d[bankuai]
        series = stock.calc_bankuai_zhishu(bankuai_codes, date, end_day, ltgbs)
        if series is None or series.empty:
            continue
        rows.append({'bankuai': bankuai, 'series': series})
    if not rows:
        return pd.DataFrame(columns=['bankuai', 'series'])
    return pd.DataFrame(rows, columns=['bankuai', 'series'])


def _save_results(res):
    """把 calc 返回的板块指数写入本地快照缓存"""
    if res is None:
        return 0
    if isinstance(res, list):
        if not res:
            return 0
        res = pd.concat(res, ignore_index=True)
    if len(res) == 0:
        return 0
    n = 0
    for _, row in res.iterrows():
        bankuai = row['bankuai']
        series = row['series']
        stock.save_hisdat_cache(str(bankuai), series)
        n += 1
    return n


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
    """执行板块指数计算, 结果写入本地缓存"""
    a = agl.tic_toc()
    print("加载数据到本地缓存...")
    d = DumpToCache()
    bankuais = list(d.keys())
    cpu_num = 0
    if cpu_num == 1:
        res = calc((bankuais, d))
    else:
        res = MultiSubProcess.run_fn(calc, (bankuais, d), __file__, cpu_num)
    n = _save_results(res)
    print('bankuai zhishu saved: %d' % n)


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
