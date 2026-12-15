#-*- coding:utf-8 -*-

"""自定义板块"""

import stock_pinyin as jx, stock

my_bankuai = {'my人工智能_软件':[jx.DFCF, jx.THS, jx.KDXF, jx.SWTX.a, jx.HSDZ, jx.DFGX, jx.XLXX, jx.DFWL.a, jx.GXX, jx.GWD],
              'my人工智能_硬件':[jx.JFDZ, jx.ZYCX, jx.ZKSG, jx.LCXX, jx.ZGGX, jx.ZGGF]
              }

def Output():
    """输出股票名"""
    for v in my_bankuai.itervalues():
        v = map(stock.GetCodeName, v)
        print(','.join(v))
        
#Output()