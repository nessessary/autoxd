#-*- coding:utf-8 -*-
"""扫描mysql中kline表的异常close数据"""
import MySQLdb
import pandas as pd

def get_conn():
    return MySQLdb.connect(host='localhost', user='root', passwd='gochina', db='stock', charset='gb2312')

def scan_bad_close():
    con = get_conn()
    
    # 总记录数
    df = pd.read_sql("SELECT COUNT(*) as total FROM kline", con)
    print("总记录数:", df['total'].values[0])
    
    # 1. close为0或负数
    df = pd.read_sql("SELECT COUNT(*) as cnt FROM kline WHERE kline_close <= 0", con)
    print("\n[1] close <= 0:", df['cnt'].values[0])
    if df['cnt'].values[0] > 0:
        df2 = pd.read_sql("SELECT stock_code, kline_time, kline_close FROM kline WHERE kline_close <= 0 LIMIT 20", con)
        print(df2.to_string())
    
    # 2. close为NULL
    df = pd.read_sql("SELECT COUNT(*) as cnt FROM kline WHERE kline_close IS NULL", con)
    print("\n[2] close IS NULL:", df['cnt'].values[0])
    
    # 3. close异常大（>500元）
    df = pd.read_sql("SELECT COUNT(*) as cnt FROM kline WHERE kline_close > 500", con)
    print("\n[3] close > 500:", df['cnt'].values[0])
    if df['cnt'].values[0] > 0:
        df2 = pd.read_sql("SELECT stock_code, kline_time, kline_close FROM kline WHERE kline_close > 500 ORDER BY kline_close DESC LIMIT 20", con)
        print(df2.to_string())
    
    # 4. close < 1元
    df = pd.read_sql("SELECT COUNT(*) as cnt FROM kline WHERE kline_close > 0 AND kline_close < 1", con)
    print("\n[4] 0 < close < 1:", df['cnt'].values[0])
    if df['cnt'].values[0] > 0:
        df2 = pd.read_sql("SELECT stock_code, kline_time, kline_close FROM kline WHERE kline_close > 0 AND kline_close < 1 LIMIT 20", con)
        print(df2.to_string())
    
    # 5. 逐只股票检查单日异常跳变（>100%）
    print("\n[5] 扫描单日涨跌>100%的异常...")
    df_codes = pd.read_sql("SELECT DISTINCT stock_code FROM kline", con)
    codes = df_codes['stock_code'].tolist()
    
    bad_records = []
    for code in codes:
        df_k = pd.read_sql(
            "SELECT kline_time, kline_close FROM kline WHERE stock_code='%s' ORDER BY kline_time" % code, con)
        if len(df_k) < 2:
            continue
        pct = df_k['kline_close'].pct_change().abs()
        bad_idx = pct[pct > 1.0].index
        for idx in bad_idx:
            bad_records.append({
                'code': code,
                'date': df_k.loc[idx, 'kline_time'],
                'close': df_k.loc[idx, 'kline_close'],
                'prev_close': df_k.loc[idx-1, 'kline_close'],
                'pct': round(pct[idx] * 100, 2)
            })
    
    print(f"单日涨跌>100%的记录数: {len(bad_records)}")
    if bad_records:
        df_bad = pd.DataFrame(bad_records)
        df_bad = df_bad.sort_values('pct', ascending=False)
        print(df_bad.head(30).to_string())
    
    con.close()

if __name__ == "__main__":
    scan_bad_close()
