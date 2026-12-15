#-*- coding:utf-8 -*-
"""修复mysql中kline表的异常close数据
策略：从左到右扫描，遇到异常就用最后一个正常值替换，直到恢复正常
"""
import sys
sys.path.insert(0, r'I:\workc\autoxd')

import MySQLdb
import pandas as pd
import numpy as np

def get_conn():
    return MySQLdb.connect(host='localhost', user='root', passwd='gochina', db='stock', charset='gb2312')

def fix_all():
    con = get_conn()
    cur = con.cursor()
    
    for round_num in range(1, 20):
        print(f"\n--- 第 {round_num} 轮 ---")
        
        df_codes = pd.read_sql("SELECT DISTINCT stock_code FROM kline", con)
        codes = df_codes['stock_code'].tolist()
        
        total_fixed = 0
        for i, code in enumerate(codes):
            if (i+1) % 1000 == 0:
                print(f"  进度: {i+1}/{len(codes)}, 已修: {total_fixed}")
            
            df_k = pd.read_sql(
                "SELECT kline_time, kline_close FROM kline WHERE stock_code='%s' ORDER BY kline_time" % code, con)
            if len(df_k) < 2:
                continue
            
            c = df_k['kline_close'].values.astype(float)
            
            last_normal = c[0]  # 第一个值作为初始正常值
            fix_dates = []
            fix_values = []
            
            for idx in range(1, len(c)):
                if c[idx] <= 0:
                    # 异常：用前一个正常值
                    fix_dates.append(str(df_k.iloc[idx]['kline_time']))
                    fix_values.append(last_normal)
                elif last_normal > 0 and abs(c[idx] / last_normal - 1) > 1.0:
                    # 涨跌>100%，视为异常，用前一个正常值
                    fix_dates.append(str(df_k.iloc[idx]['kline_time']))
                    fix_values.append(last_normal)
                else:
                    # 正常，更新last_normal
                    last_normal = c[idx]
            
            if not fix_dates:
                continue
            
            # 批量更新
            for date, val in zip(fix_dates, fix_values):
                try:
                    cur.execute(
                        "UPDATE kline SET kline_close=%s, kline_open=%s, kline_high=%s, kline_low=%s "
                        "WHERE stock_code=%s AND kline_time=%s",
                        (val, val, val, val, code, date))
                    total_fixed += 1
                except:
                    pass
        
        con.commit()
        print(f"  第 {round_num} 轮修复: {total_fixed} 条")
        
        if total_fixed == 0:
            print("\n没有更多异常，修复完成！")
            break
    
    con.close()

if __name__ == "__main__":
    fix_all()
