#-*- coding:utf-8 -*-

from __future__ import print_function
import os
import numpy as np
import pandas as pd
import sys, shutil
from autoxd import stock, agl, ui
import time
import thsstockinfo
import pypinyin
import json
"""取股票简拼列表"""


from urllib import request
import requests

PANHOU_DIR = os.path.dirname(os.path.abspath(__file__))
AUTOXD_DIR = os.path.abspath(os.path.join(PANHOU_DIR, '..'))
DATA_DIR = os.path.join(AUTOXD_DIR, 'datas')
PINYIN_PATH = os.path.join(AUTOXD_DIR, 'pinyin', 'stock_pinyin3.py')
CACHE_DIR = os.path.join(PANHOU_DIR, 'datas', 'cache')
PINYIN_PROGRESS_PATH = os.path.join(CACHE_DIR, 'pinyin_progress.json')
PINYIN_RESULT_PATH = os.path.join(CACHE_DIR, 'pinyin_result.json')


def _load_json(path, default):
    if not os.path.isfile(path):
        return default
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def _save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)

def downhtml(url):
    """经常会卡死"""
    f = request.urlopen(url)
    html = f.read()
    html = html.decode("gbk")
    return html

def downhtml2(url):
    headers = {'User-Agent': r'Mozilla/5.0 (Windows NT 6.1; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/85.0.4183.83 Safari/537.36'}
    response=requests.get(url,headers=headers)
    html = response.content
    html = html.decode("utf8")
    return html
    

def confirm_down(url):
    #有可能网站锁ip
    while 1:
        try:
            return downhtml2(url)
        except:
            time.sleep(1)
            print('down error')
key = 'pyjx'


def savePyjx():
    """下载股票简拼, 进度保存在本地 json, Ctrl+C 后可继续"""
    progress = _load_json(PINYIN_PROGRESS_PATH, {'finished': False, 'items': {}})
    if progress.get('finished'):
        print("clear cache and restart...")
        progress = {'finished': False, 'items': {}}
    items = progress.get('items', {})

    d = {}
    codes = list(stock.get_codes(stock.myenum.all)) + list(stock.get_gan_codes())
    for i, code in enumerate(codes):
        cur_d = items.get(code)
        if cur_d is None:
            url = 'http://suggest.eastmoney.com/suggest/default.aspx?name=sData&input='+code
            result = confirm_down(url)
            print(result)
            r = result.split(';')
            for r1 in r:
                a = r1.split(',')
                if len(a)<3:
                    continue
                if a[2] == '1' and len(code)==6:
                    pyjx = a[3]
                    name = a[4]
                    if str(name).lower().find('xd') >= 0 or name[0] == 'C':
                        # filte xd
                        old_name = name
                        name = stock.GetCodeName(code)
                        results = pypinyin.pinyin(name)
                        r = [i[0][0] for i in results]
                        pyjx = ''.join(r).upper()
                        print(code, old_name,'=>', name, pyjx)
                    pyjx = pyjx.replace('-','_')
                    d[code] = pyjx
                    items[code] = pyjx
                    break
                if a[2] == '21' and len(code)==5:   #hk
                    pyjx = a[3]
                    d[code] = pyjx
                    items[code] = pyjx
                    break
            if (i + 1) % 20 == 0:
                progress['items'] = items
                _save_json(PINYIN_PROGRESS_PATH, progress)
        else:
            d[code] = cur_d
    progress['items'] = items
    progress['finished'] = True
    _save_json(PINYIN_PROGRESS_PATH, progress)
    _save_json(PINYIN_RESULT_PATH, d)
    print("net grab finished.")
    return d

#savePyjx()
#from pypinyin import lazy_pinyin
#def getPyjx(code):
    #v = ''.join([ x[0] for x in lazy_pinyin(stock.GetCodeName(code).decode('utf8'))])
    #return v.upper()
#def check():
    #for key in pyjxs.keys():
        #pinyin = getPyjx(key)
        #if pinyin != pyjxs[key]:
            #print key, pyjxs[key], pinyin

#check()
#print (stock.GetCodeName('000403'))
#print getPyjx('000002')
def createPinYinFile():
    global key
    fname = "stock_pinyin.py"
    content = 'from enum import Enum\n'
    d = _load_json(PINYIN_RESULT_PATH, {})
    print(len(list(d.keys())))
    print(len(np.unique(d.values())))
    a = np.array(d.values())

    def getList(d, val):
        """找到值相同的k列表
        return: list keys"""
        l =[]
        i = 97
        for k, v in d.iteritems():
            if v == val:
                k = '%s#%s'%(chr(i), agl.utf8_to_unicode(stock.GetCodeName(k)))
                i = i+1
                l.append(k)
        return l
    d_count = {}    #统计冲突的简写
    for k, v in d.iteritems():
        if v=='':   #有一些没有简拼
            continue
        c = len(a[a==v])
        if c>1:
            if v not in d_count.keys():
                #XYGF = Enum('XYGF','a#星云股份')
                #XYGF._member_map_._OrderedDict__update({chr(97):'600770'})        
                l = getList(d, v)
                content += "%s = Enum('%s', '%s')\n"%(v, v, ' '.join(l))
                content += "%s._member_map_._OrderedDict__update({'%s':'%s'})#%s\n"%(v, chr(97),k, agl.utf8_to_unicode(stock.GetCodeName(k)))
                d_count[v] = 1
            else:
                content += "%s._member_map_._OrderedDict__update({'%s':'%s'})#%s\n"%(v, chr(97+d_count[v]),k, agl.utf8_to_unicode(stock.GetCodeName(k)))
                d_count[v] += 1
        else:
            content += "%s='%s' #"%(v,k)
            content += agl.utf8_to_unicode(stock.GetCodeName(k))
            content += '\n'
    content = content.replace('*','')
    content_head = '#-*- coding:utf-8 -*-\n'
    content = content_head + content
    agl.WriteFile(fname, agl.unicode_to_utf8(content))
#createPinYinFile()
#savePyjx()

def num_to_pinyin(x):
    if x in list('123456789'):
        x = int(x)
        assert(x>=1 and x <= 9)
        pinyin = list('YESSWLQBJ')
        return pinyin[x-1]
    return x

def filter_k(k):
    k = list(map(num_to_pinyin, k))
    return ''.join(k)

def notify_tdx_codes_csv():
    """把前缀xd的名称改为原有名称; 替换tdx_codes.csv"""
    ths = thsstockinfo.createThs()
    fname = os.path.join(DATA_DIR, 'tdx_codes.csv')
    df = pd.read_csv(fname, index_col=0, dtype=str)
    for i, row in df.iterrows():
        if str(row[df.columns[1]]).lower().find('xd') >= 0:
            code = row[df.columns[0]]
            old_name = row[df.columns[1]]
            one = ths.createThsOneCode(code)
            name = one.get_name()
            if name == "":
                name = old_name
            df.loc[i, df.columns[1]] = name
            print(i, old_name,'=>', name)
    df.to_csv(fname, line_terminator='\n')

def createPinYinFileAt3(d=None):
    """python3
    class里能够直接用中文作为变量 =>
    300033 THS同花顺
    """

    #获取数据
    global key
    if d is None:
        d = _load_json(PINYIN_RESULT_PATH, {})
    if not d:
        raise RuntimeError('没有拼音数据, 请先运行 savePyjx()')
    print(len(d.keys()))
    print(len(np.unique(d.values())))
    #a = np.array(d.values())    
    #重整数据, 以简写为key    
    dict_jx_code = {}
    for k, v in d.items():
        if v not in dict_jx_code.keys():
            dict_jx_code[v] = []
        dict_jx_code[v] += [k]
    print(dict_jx_code)

    #填写文件内容
    content = '"""for python 3 """\n'
    for k, v in dict_jx_code.items():
        if k == '':
            continue
        for c in v:
            codename = stock.GetCodeName(c)
            codename = codename.replace('\'', '')
            codename = codename.replace('（', '')
            codename = codename.replace('）', '')
            codename = codename.replace('－', '')
            codename = codename.replace('-', '')
            codename = codename.replace('＆', '')
            
            k = filter_k(k)
            content += "%s%s='%s'"%(k,codename,c)
            content += '\n'

    #写文件
    fname = PINYIN_PATH
    os.makedirs(os.path.dirname(fname), exist_ok=True)
    content = content.replace('*','')
    content_head = '#-*- coding:utf-8 -*-\n'
    content = content_head + content
    f = open(fname, 'w', encoding='utf-8')
    f.write(content)
    f.close()    


def main():
    notify_tdx_codes_csv()
    #依赖ths
    d = savePyjx()  #重新拉取; 可能需要更新codelist; 更新thsinfo; 支持断线后继续
    #createPinYinFile()
    createPinYinFileAt3(d)
    
def test():
    notify_tdx_codes_csv()

if __name__ == '__main__':
    main()
    #test()