#-*- coding:utf-8 -*-

"""使用， 直接执行， 会执行读取已下载的目录， 然后下载未下载的代码
"""
import numpy as np
import pandas as pd
from abc import ABCMeta, abstractmethod
import sys, re,time, datetime, os, optparse, psutil, random
if sys.version > '3':
    from io import StringIO
    #import urllib
    import urllib3
else:
    import StringIO

from bs4 import BeautifulSoup
from autoxd import myenum,stock,agl
import json,zipfile,pyprind
from autoxd.pinyin import stock_pinyin3 as jx
import unittest
#from spider import download
sys.path.append(r"I:\workc\ehetai_spider")
import download
import thsstockinfo

# 为了调试方便， 调试时关闭try
DEBUG = 1
#中间目录cache_dir
CACHE_DIR="ths_f10"

"""页面抓取同花顺F10数据
单元测试在Run函数里
v2 2015-4-20 
1. 对于业绩预测， 需要根据季报来调整, 由stock里的info类来做后期处理
2. 涉及概念里过滤掉“详情>>"
v3 2020-02-08
由py2升级至py3
在py3下， 下载到一段时间就会假死,  urllib下载几十个后就假死了， urllib3正常
v4 2020-9-30
某些页面需要cookie， cookie在首页获取， 统一先取一下cookie
"""

def getProcessMemory():
    return psutil.Process(os.getpid()).memory_info().rss

def HtmlTableToDf(table_tag):
    """把table标签解析为一个df, 根据tr个数来自动分析row和col
    table_tag: BeautifulSoup解析的table, 也可以是包含有table的div等
    return: df 表格里的内容"""
    if 0: table_tag = BeautifulSoup
    table = table_tag
    df = pd.DataFrame([])
    
    trs = table.findAll('tr')
    for tr in trs:
        tds =  tr.findAll(['th', 'td'])
        td_contents = []
        for td in tds:
            v = td.getText()
            #print(v)
            td_contents.append(filter_htmlstr(v) )
        if len(td_contents)>0:            
            df = agl.df_concat(df, td_contents)

    return df

def HtmlTableToDf2(table_tag):
    """把table标签解析为一个df, 根据tr个数来自动分析row和col
    table_tag: BeautifulSoup解析的table, 也可以是包含有table的div等
    return: df 表格里的内容"""
    assert(False)
    if 0: table_tag = BeautifulSoup.Tag
    trs = table_tag.findAll('tr')
    #因为表格中会缺失td， 因此需要剔除少了td的tr
    def filter_tr(trs):
        """剔除缺少td的tr, 一般是为了删除空行
        对于有合并行的表先不处理
        return: trs"""
        nMaxCol = 0
        for tr in trs:
            col = len(tr.findAll(['th','td']))
            if col > nMaxCol:
                nMaxCol = col
        nForDels = []
        for i, tr in enumerate(trs):
            col = len(tr.findAll(['th','td']))
            #if str(tr).find("rowspan") > 0:
                #return trs
            if col < nMaxCol:
                nForDels.append(i)
        return agl.array_del_element(trs, nForDels)
    trs = filter_tr(trs)
    row = len(trs)

    #从行中取td
    tds = []
    for tr in trs:
        for td in tr.findAll(['th', 'td']):
            tds.append(td)
    td_contents = []
    c =	len(tds)	#col_num

    #如果有合并的td， 重新计算col
    #rowspan_inserts = []
    #for i , td in enumerate( tds):
        #df = pd.DataFrame(td.attrs)
        #if len(df)>0:
            #df = df.set_index(0)
            #if 'rowspan' in df.index and int(df.ix['rowspan'][1]) >1:
                #rows = int(df.ix['rowspan'][1])
                #c += rows -1
                #rowspan_inserts.append((i, rows, td.getText().encode('utf8')))
    col = c / row
    #过滤掉不符合规则的项
    while c != row*col:
        del tds[0]
        c = len(tds)
        row -=1
        col = c/ row

    for td in tds:
        td_contents.append(filter_htmlstr(td.getText()) )

    #分解td
    #for i,rows, v in rowspan_inserts:
        #for j in range(1,rows):
            #td_contents.insert(i+col*j, v)

    ths = np.array(td_contents)
    ths = ths.reshape(row, col)
    return pd.DataFrame(ths)
def getTableRow(html, table_names):
    """返回指定表格的列数
    table_names: dict 表名与列数的对应
    return: (table_name,  table_row)"""
    for key,v in table_names.items():
        if str(html).find(key) >= 0 :
            return (key, v)
    return ('', 0)

def filter_htmlstr(s):
    """过滤掉常见的html特殊字符"""
    s = s.replace('&nbsp;', '')
    s = s.replace(' ', '')
    s = re.sub('\s', '', s)
    return s


def extract_concept_field(content):
    """从概要页 td 文本中提取概念字段值。

    同花顺旧页面为“概念贴合度排名：...”，新页面改为“概念行情贴合度：...”。
    return: str or None
    """
    if content is None:
        return None
    s = str(content).replace('详情>>', '').replace('详情>', '')
    s = filter_htmlstr(s)
    m = re.match(r'^概念(?:行情)?贴合度(?:排名)?[:：]?(.*)$', s)
    if m is None:
        return None
    return m.group(1).strip()


class GrabThsWeb:
    """获取同花顺全部基本面信息F10， 并输出为一个pd.DataFrame"""
    table_names = ['概要','新闻','解禁','历次股本变动','盈利预测', '详细指标预测', \
                   '财务主要指标_汇报期','财务主要指标_年','财务主要指标_单季度','分红融资','概念']
    #__metaclass__ = ABCMeta     
    def __init__(self):
        self.have_html_analyze_except =	False	    #为了处理重要事件中包含的空格行
        #name, url, function
        #与table_names同步
        self.urls = [
            ['最新动态','http://basic.10jqka.com.cn/%s/', '_index'],
            ['股本结构','http://basic.10jqka.com.cn/%s/equity.html', '_equity'],
            ['盈利预测','http://basic.10jqka.com.cn/%s/worth.html', '_worth'],
            ['财务概况','http://basic.10jqka.com.cn/%s/finance.html', '_finance'],
            #['主要指标','http://basic.10jqka.com.cn/%s/flash/main.txt', '_finance_main'],#对应财务概况的表
            #['资产负债表','http://basic.10jqka.com.cn/%s/flash/debt.txt', '_finance_debt'],
            #['利润表','http://basic.10jqka.com.cn/%s/flash/benefit.txt','_finance_benefit'],
            #['现金流量表', 'http://basic.10jqka.com.cn/%s/flash/cash.txt','_finance_cash'],#对应财务概况里的现金流量表
            #['财务诊断','http://basic.10jqka.com.cn/%s/diagn.html#diagn','_diagn'],
            ['分红融资','http://basic.10jqka.com.cn/%s/bonus.html','_bonus'],
            ['行业对比','http://basic.10jqka.com.cn/%s/field.html','_field'],
            ['概念题材','http://basic.10jqka.com.cn/%s/concept.html','_concept'],
        ]
        #描述一个表格有多少列
        self.table_row_dict = {'解禁日期': 6, '股份构成':7}
        #当前一个股票的结果集
        self.dict_results = {}
        #全部的结果集
        self.all_dict_results = {}
        self.code = None
        
        #headers = {
            #'User-Agent': r'Mozilla/5.0 (Windows NT 6.1; WOW64) AppleWebKit/537.36 (KHTML, like Gecko) '
                          #r'Chrome/45.0.2454.85 Safari/537.36 115Browser/6.0.3',                
        #}
        #self.http =  urllib3.PoolManager(num_pools=5, headers=headers)

    def Run(self):
        print('警告: 同花顺会封禁请求过于频繁的 IP, 请保持单浏览器、控制抓取频率, 不要用多线程/多进程并发抓取')
        #异常处理， 通常是因为网络短线或超时等原因
        codes = stock.get_codes()
        #codes.remove(u'000573') #剔除异常的code
        #codes.remove(u'000584')
        #codes = [code for code in codes if code not in ['600120','600219', '300650','603229', '603501','603728','603985']]
        #codes = [code for code in codes if code > '603985']
        #codes = [code for code in codes if int(code)> int('600120')]
        #codes = [code for code in codes if code[0]=='3']
        #单元测试
        #codes =[u'600106',u'002379', u'600051', u'600126', u'000777']
        #codes =['430017']
        #codes =[u'002634']
        #codes = simulator.ISimulator.getGupiaos(myenum.rand100)     
        self._Run(codes)
        #for k, v in self.all_dict_results.iteritems():
            #print k
            #print v
        return self.all_dict_results
    @staticmethod
    def Test():
        p = GrabThsWeb()
        return p.Run()
    def _Failed(self, html):
        return html.find('The requested URL could not be retrieved')>0
    def _Run(self, codes):
        """执行遍历下载(Selenium 单浏览器, 每只股票 sleep 2 秒)"""
        codes = [agl.convert(c) for c in codes]
        part = os.environ.get('AUTOXD_THS_PART', '')
        if part:
            idx, total = [int(x) for x in part.split('/')]
            codes = sorted(set(codes))
            codes = codes[idx - 1::total]
        limit = int(os.environ.get('AUTOXD_THS_LIMIT', '0') or 0)
        if limit > 0:
            codes = codes[:limit]
        user_data = os.environ.get('AUTOXD_THS_USER_DATA')
        if not user_data:
            if sys.platform == 'win32':
                user_data = r'i:\temp\user-data-ths'
            else:
                import tempfile
                user_data = os.path.join(tempfile.gettempdir(),
                                         'user-data-ths')
        downloader = download.DownThsHtml(user_data=user_data, port='9223')
        print('ths f10: %d codes, part=%s' % (len(codes), part or '-'))
        try:
            for i, code in enumerate(codes):
                if getattr(downloader, 'blocked', False):
                    print('THS 403: IP 被封禁, 停止下载')
                    break
                print(code, getProcessMemory(), 'download_count=%d' % i)
                self.dict_results = self._DownloadOne(code, downloader, random.uniform(1.5, 2.5))
        finally:
            try:
                downloader.close()
            except Exception:
                pass
        return self.all_dict_results

    def _DownloadOne(self, code, downloader, sleep_time=0.0):
        """下载并解析一个股票, 结果放在 self.dict_results"""
        self.code = code
        self.dict_results = self._ReadFromCacheDir()
        self.table_name_index = 0
        if self.dict_results != {}:
            self._Merge()
            return self.dict_results
        if sleep_time > 0:
            time.sleep(sleep_time)
        failed_pages = 0
        for k, url, fn in self.urls:
            url = url % (code,)
            count = 0
            self.have_html_analyze_except = False
            while True:
                html = downloader.get_html(url)
                if html == '':
                    print('html is empty %s, %s' % (url, code))
                    self._parseFailedAndIgnore()
                    failed_pages += 1
                    break
                while self._Failed(html) and count <= 5:
                    time.sleep(3 + count * 2)
                    html = downloader.get_html(url)
                    count += 1
                if self._Failed(html):
                    print(url, 'proxy failed, skip')
                    self._parseFailedAndIgnore()
                    failed_pages += 1
                    break
                idx_before = self.table_name_index
                try:
                    if DEBUG:
                        self.soup = BeautifulSoup(html, "html.parser")
                    else:
                        self.soup = BeautifulSoup(html)
                    eval('self.%s()' % fn)
                    break
                except Exception:
                    if self.table_name_index != idx_before:
                        # 已经写入部分表, 不能再重试, 否则表序号会错位
                        print(url, 'parse failed after partial add, skip')
                        failed_pages += 1
                        break
                    self._parseFailedAndIgnore()
                    count += 1
                    if count > 5:
                        print(url, 'html result except, skip')
                        self.have_html_analyze_except = True
                        failed_pages += 1
                        break
                    time.sleep(1 + count * 0.5)
                    print(url, 'html result except')
                    self.have_html_analyze_except = True
        if '预测明细' not in self.dict_results:
            # 没有机构预测的股票, 页面上没有明细, 用空表占位
            self.dict_results['预测明细'] = pd.DataFrame(
                columns=['corp', 'name', 'code', 'adjust', 'yc_year',
                         'jll', 'report_date'])
        self._ChangeDf(code)
        if failed_pages == 0:
            self._SaveToCacheDir()
        else:
            print('skip cache, failed pages=%d: %s' % (failed_pages, code))
        self._Merge()
        return self.dict_results

    def _AddTable(self, df):
        """把子表放入大表, 注意， 每个表都是按顺序添加的， 因此该函数必须执行"""
        #print df
        self.dict_results[self.table_names[self.table_name_index]] = df
        self.table_name_index += 1
    def _SaveToCacheDir(self):
        fname = 'datas/'+CACHE_DIR + '/'+self.code + '.pickle'
        agl.SerialMgr.serial(self.dict_results, fname)
    def _ReadFromCacheDir(self):
        """return: dict (缓存由 grabths.bat 每次开始前清空)"""
        fname = 'datas/'+CACHE_DIR + '/'+self.code + '.pickle'
        if not os.path.isfile(fname):
            return {}
        d = agl.SerialMgr.unserial(fname)
        if '预测明细' not in d:
            # 没有机构预测的股票, 页面上没有明细, 用空表占位
            d['预测明细'] = pd.DataFrame(
                columns=['corp', 'name', 'code', 'adjust', 'yc_year',
                         'jll', 'report_date'])
        if '概念' not in d:
            d['概念'] = pd.DataFrame(columns=['概念', 'code'])
        # 旧缓存里可能还有JS渲染的人气排名, 去掉, 与新数据保持一致
        df = d.get('概要')
        if isinstance(df, pd.DataFrame):
            cols = [c for c in ('市场人气排名', '行业人气排名') if c in df.columns]
            if cols:
                d['概要'] = df.drop(columns=cols)
        return d
    def _Merge(self):
        """把一个股票的信息合并到最后的结果集"""
        self._MergeDict(self.dict_results)

    def _MergeDict(self, d):
        for k, v in d.items():
            if k in self.all_dict_results.keys():
                self.all_dict_results[k] = pd.concat([self.all_dict_results[k], v], ignore_index=False)
            else:
                self.all_dict_results[k] = v
    def _ChangeDf(self, code):
        """把每个股票的信息合并到一起"""
        #if '股本变更' in self.dict_results.keys():
            #df = self.dict_results['股本变更']
            #df = df.T
            #columns = df.iloc[0][1:]
            #df = df.drop(0)
            #df = df.set_index(0)
            #df.columns = columns
            ##[注意], 多重索引里的时间索引并不能按年来索引， 于单独索引不同
            #df.index = pd.DatetimeIndex(df.index)
            #self.dict_results['股本变更'] = df

        if '财务评分' in self.dict_results.keys():
            df = self.dict_results['财务评分']
            df = df.T
            columns = df.iloc[0]
            df = df.drop(0)
            df.columns = columns
            self.dict_results['财务评分'] = df	

        if '解禁' in self.dict_results.keys():
            df = self.dict_results['解禁']
            columns = df.iloc[0][1:]
            df = df.drop(0)
            df = df.set_index(0)
            df.columns = columns
            df.index = pd.DatetimeIndex(df.index)
            self.dict_results['解禁'] = df	

        if '概要' in self.dict_results.keys():
            df = self.dict_results['概要']
            df = df.T
            columns = df.iloc[0]
            df = df.drop(0)
            df.columns = columns
            # 人气排名由页面JS渲染, 盘后流程不使用, 去掉
            for col in ('市场人气排名', '行业人气排名'):
                if col in df.columns:
                    df = df.drop(columns=[col])
            self.dict_results['概要'] = df

        for name in self.table_names:
            if name in self.dict_results.keys():
                self.dict_results[name]['code'] = code
                self.dict_results[name]['name'] = self.name
    def _downloadPage(self, url):
        def downhtml(url):
            #req = request.Request(url, headers=headers)
            #html = request.urlopen(req).read()
            #html = html.decode('gbk')
            resp = self.http.request('GET', url)
            html = resp.data
            html = html.decode('gbk', 'ignore') # 跳过非法字符https://www.cnblogs.com/baiyuyang/archive/2011/10/29/2228667.html
            return html
            
        #有时候会发生socket错误， 做一些容错处理
        count = 0
        html = ''
        while 1:
            try:
                html = downhtml(url)
                break
            except:
                count += 1
                print(url, 'down fail %d'%(count))
                time.sleep(5)
        #assert(html != '')
        return html
    # 开始分析页面
    def _index(self):
        """最新动态"""
        #名称
        h1 = self.soup.find('h1')
        code_name = h1.getText()
        self.name = filter_htmlstr(code_name)

        #公司概要,涉及概念等 
        a = []
        table = self.soup.find('table', {'class':'m_table m_table_db'})
        trs = table.findAll('tr')
        for tr in trs:
            if not tr.has_attr('id'):# 过滤掉可比公司那一栏(一行)
                spans = tr.findAll('span')
                for span in spans:
                    content =  span.getText()
                    content =  re.sub('\s|：', '', content)
                    content = content.replace('详情>>', '')
                    content = content.replace('详情>', '')
                    a.append(content)
        #如果最后一个是涉及概念，且无内容， 那么删除之
        if a[-1] == '涉及概念':
            del a[-1]

        #单独取一次概念贴合度排名
        tds = table.findAll('td')
        bFindCaiWuFenXi	= False	#有些没有财务分析这一项
        for td in tds:
            content =  td.getText()
            content = content.replace('详情>>', '')
            content = content.replace('详情>', '')
            content = filter_htmlstr(content)
            concept_val = extract_concept_field(content)
            if concept_val is not None and concept_val != '':
                key_idx = None
                for j, x in enumerate(a):
                    if x in ('概念贴合度排名', '概念行情贴合度'):
                        key_idx = j
                        break
                if key_idx is not None:
                    a[key_idx] = '概念贴合度排名'
                    a[key_idx + 1] = concept_val
                else:
                    a += ['概念贴合度排名', concept_val]
            if content.find('财务分析') == 0:
                b = content.split('：')
                a += b
                bFindCaiWuFenXi = True
        if not bFindCaiWuFenXi:
            a += ['财务分析', '']

        tables = self.soup.findAll('table', {'class':'m_table m_table_db mt10'})
        tds = tables[0].findAll('td')
        for td in tds:
            td_content = ''
            spans = td.findAll('span')
            for span in spans:
                if span.findParent().name=='td':
                    td_content += filter_htmlstr(span.getText())
            td_content = td_content.replace('(','')
            td_content = td_content.replace(')', '')
            if td_content == '':
                continue
            td_content = td_content.split('：')
            if isinstance(td_content, list):
                for t in td_content:
                    a.append(t)
            else:
                a.append(td_content)
        a = np.array(a)
        assert(len(a)%2 == 0)
        df = pd.DataFrame(a.reshape((int(len(a)/2), 2)))
        #print df
        self._AddTable(df)

        #近期重要事件,  主要是取业绩预报
        div = self.soup.find('div', {'class':'m_box event new_msg z101', 'id':'pointnew'})
        if not agl.IsNone(div):
            tables = div.findAll('table')
            #assert(len(tables) == 2)
            table = tables[-1]
            df = HtmlTableToDf(table)
            df[0] = df[0].map(lambda x: x.replace('今天', str(datetime.date.today())))
            df[0] = df[0].map(lambda x: str(np.where(x=='', '1980', x)))
            if self.code == jx.DHGF大华股份:
                df[0] = df[0].map(lambda x: x.replace('202-03-24', str('2022-03-24')))
            df[0] = pd.to_datetime(df[0], errors="coerce")
            df.index = pd.DatetimeIndex(df[0])
        else:
            df = pd.DataFrame([])
        #print df
        self._AddTable(df)

    def _equity(self):
        """股本结构"""

        #解禁表,股本结构表,A股历次股本变动
        ids = ['liftban']
        for id in ids:
            div = self.soup.find('div', {'id':id})
            if div == None:
                self._parseFailedAndIgnore()
            else:
                table = div.find('table')
                df = HtmlTableToDf(table)
                self._AddTable(df)	    
        
        #历次股本变动
        ids = ['astockchange']
        for id in ids:
            div = self.soup.find('div', {'id':id})
            if div == None:
                self._parseFailedAndIgnore()
            else:
                table = div.find('table')
                df = HtmlTableToDf(table)
                self._AddTable(df)	          

    def _worth(self):
        """盈利预测"""
        #盈利预测图
        #<div id="yjycData" class="none">[["2008","0.23","0.13","SJ"],["2009","0.28","0.16","SJ"],["2010","0.55","0.33","SJ"],["2011","0.62","0.44","SJ"],["2012","0.22","0.26","SJ"],["2013","0.42","0.50","SJ"],["2014","0.49","1.28","YC"],["2015","0.73","1.90","YC"],["2016","0.85","2.21","YC"]]</div>
        #年，每股收益，净利润(亿元)，预测YC/实际SJ
        div = self.soup.find(name='div', attrs={'id':'yjycData'})
        s = div.getText()
        s = s.replace('null', 'np.nan')
        s = s.replace('false', 'np.nan')
        df=pd.DataFrame(eval(s))
        df[0]=df[0].map(lambda x: str(x))
        df.index = pd.DatetimeIndex(df[0])
        #print df 
        self._AddTable(df)
        
        df = pd.DataFrame([])
        
        # 获取业绩预测详表(只解析, 不写 mysql)
        div = self.soup.find(name='div', attrs={'id':'forecastdetail'})
        div : BeautifulSoup
        if div is not None:
            # 机构预测明细, 保存到 dict_results['预测明细'] (不写 mysql)
            try:
                self._parse_forecast_detail(div)
            except Exception as e:
                print('forecastdetail parse failed:', e)

            # 详细指标预测
            #m_table m_hl ggintro ggintro_1 organData
            table = div.find(name='table', attrs={'class':'m_table m_hl ggintro ggintro_1 organData'})
            if table is not None:
                thead = table.findAll('thead')[0]
                columns = []
                ths = thead.findAll('th')
                for th in ths:
                    columns.append(th.getText())
                
                # get rows val
                tbody = table.findAll('tbody')[0]
                trs = tbody.findAll('tr', recursive=False)
                rows = []
                row_names = []
                for tr in trs:
                    row_name = tr.findAll('th')[0].getText()
                    row_names.append(row_name)
                    tds = tr.findAll('td', recursive=False)
                    vals = []
                    for td in tds:
                        val = td.getText()
                        if val.find('预测机构') > 0:
                            val = val.split('预测机构')[0]
                        val = val.replace('\n', '')
                        val = val.replace('\t', '')
                        vals.append(val)
                    rows.append(vals)
                df = pd.DataFrame(rows)
                df.columns = columns[1:]
                df.index = row_names
        self._AddTable(df)

    def _parse_forecast_detail(self, div):
        """解析机构盈利预测明细, 放入 dict_results['预测明细']

        columns: corp, name, code, adjust, yc_year, jll, report_date
        """
        tables = div.findAll(name='table')
        if not tables:
            return
        table = tables[0]
        thead = table.findAll('thead')
        if not thead:
            return
        trs = thead[0].findAll('tr')
        if len(trs) < 2:
            return
        ths = trs[1].findAll('th')
        years = []
        for i in range(min(3, len(ths))):
            year = ths[i].getText().replace('预测', '').strip()
            years.append(int(year))
        if not years:
            return
        tbody = table.findAll('tbody')
        if not tbody:
            return
        rows = []
        for tr in tbody[0].findAll('tr'):
            th = tr.findAll('th')
            tds = tr.findAll('td')
            if not th or len(tds) < 2:
                continue
            corp = th[0].getText()
            name = tds[0].getText()
            report_date = tds[-1].getText()
            for i, yc_year in enumerate(years):
                td_i = 1 + 3 + i
                if td_i >= len(tds):
                    break
                td = tds[td_i]
                s_tags = td.findAll('s')
                adjust = ''
                if s_tags:
                    classes = s_tags[0].attrs.get('class') or []
                    adjust = classes[0] if classes else ''
                rows.append([corp, name, self.code, adjust, yc_year,
                             td.getText(), report_date])
        if rows:
            self.dict_results['预测明细'] = pd.DataFrame(
                rows, columns=['corp', 'name', 'code', 'adjust',
                               'yc_year', 'jll', 'report_date'])
        
    def _finance(self):
        """财务概况 """
        #公司业绩预报
        #<a href="javascript:void(0);" class="y-anniu">
            #预告年报业绩增长<span class="upcolor">119.9</span>%
        #</a>
        a = self.soup.find('a', {'href':"javascript:void(0);", 'class':"y-anniu"})
        if a != None:
            span = a.findChild()
            if span !=None:
                yc = span.getText()
                if 'downcolor' in span.attrs[0]:
                    yc = '-' + yc
            else:
                yc = np.nan
        else:
            yc = np.nan
        self.dict_results[self.table_names[0]] = pd.concat([self.dict_results[self.table_names[0]], \
                                                            pd.DataFrame(['公司业绩预报',yc]).T ])
        
        #财报直接放到页面的json中了
        #源代码搜 <p id="main">
        finance_json = self.soup.find('p', {'id':'main'})
        if finance_json is not None:
            self._finance_main(finance_json.text)

        #各时期收益表
        #...会请求txt文件
    def _finance_main(self, p_lable_text):
        """财务主要指标 , 来自一个txt
        p_lable_text: 财报json
        """
        #主要指标里根据报告方式不同又分为3个报表， 按报告期report， 按年度year， 按单季度simple
        content = json.loads(p_lable_text)
        #最左边的科目描述在title里, 名称,单位
        titles = []
        for c in content['title'][1:]:
            title = c[0]
            if c[1] != "":
                title += "("+c[1]+")"
            titles.append(title)
        df_title = pd.DataFrame(titles)
        for t in ['report', 'year', 'simple']:
            df = pd.DataFrame(content[t]).T
            df = df.set_index(0)
            #print df_title[0]
            #print df.iloc[0]
            if len(df.columns) < len(df_title[0]):  #simple少了最后的一个column， column均是数字, 因此人工添加最后一个col
                df[len(df.columns) +1] = df[len(df.columns) ]
            assert(len(df.columns) == len(df_title[0]))
            df.columns = df_title[0]
            #过滤掉错误的日期
            def filter_error_data(df):
                for day in df.index:
                    org_day = day
                    day = str(day)
                    if day == '':
                        df = df.drop(index=org_day)
                    elif agl.DateDec(day, '1980')<0:
                        df = df.drop(index=org_day)
                return df
            #这个碰到的次数很少
            df = filter_error_data(df)
            if type(df.index[0]) == np.int64:
                df.index = df.index.astype(str)
            df.index = pd.DatetimeIndex(df.index)
            #print df
            self._AddTable(df)
    #def _diagn(self):
        #"""财务诊断, 对财务状况进行评分"""
        ##总评分
        #score = self.soup.find('p', {'class':'score'})
        #if score == None:
            #self.table_name_index += 1
            #return
        #a = [['总分', score.findChild().getText().encode('utf8')]]
        #df = pd.DataFrame(a)
        ##更新描述
        #detail = self.soup.find('div', {'class':'star_judge f14 fl'})
        ##print detail.getText()
        ##'更新时间：2014-11-04星级较2014-09-02变动：无诊断显示，该公司最新财务状况市场排名218/2696，同行业排名11/72名词解释诊'
        #pattern = '^更新时间：(.*)星级较(.*)变动：(.*)诊断显示，该公司最新财务状况市场排名(.*)，同行业排名(.*)名词解释诊(.*)$'
        #m = ReMatch(pattern, detail.getText().encode('utf8'))[:-1]
        #a = np.array(['更新时间', '变动时间','变动', '市场排名', '同业排名'] + list(m) )
        #a = a.reshape((  2, len(a)/2)).T
        #df = pd.concat([df, pd.DataFrame(a)])

        ##盈利能力
        #divs = self.soup.findAll('div', {'class':'ability_title'})
        ##ability_minus, 排名下降,  ability_rise, 排名上升
        #a = []
        #for div in divs:
            #s = div.getText().encode('utf8') 
            #s = s.replace('持平', '0')
            #m = ReMatch('^([^0-9]*)([0-9]*)([^0-9]*)([0-9]*)(.*)$', s)
            #a.append([m[0], m[1]])
        #df = pd.concat([df, pd.DataFrame(a)])
        ##print df
        #self._AddTable(df)

    def _bonus(self):
        """分红融资"""
        table = self.soup.find('table', {'class':'m_table m_hl mt15'})
        if table == None:
            self._parseFailedAndIgnore()
            return
        df = HtmlTableToDf(table)
        df.columns = df.iloc[0]
        #df = df.drop(0)
        df = df[1:]
        df = df[df['董事会日期']!='--']
        df.index = pd.DatetimeIndex(df['董事会日期'])
        #print df
        self._AddTable(df)

    def _field(self):
        """行业对比"""
        #获取行业分级

        #三级行业分类
        p = self.soup.find('p', {'class':'threecate fl'})
        if p == None:
            return
        #self.soup.find('p', {'class':re.compile(r'fl')})
        s = p.getText()
        s = s.split('（')
        s = s[0].split('：')
        s = filter_htmlstr(s[1])
        s = s.replace('--',',')
        #self.dict_results[self.table_names[0]] = self.dict_results[self.table_names[0]].set_value(1,1,s)
        #修改 所属申万行业
        index = agl.array_val_to_pos(np.array(self.dict_results[self.table_names[0]][0]), '所属申万行业')
        self.dict_results[self.table_names[0]].iat[index,1] = s
        

        #排位, 排位应该是二次获取的内容， 因为获取比较麻烦，暂时也可不用， 这里就先不实现

        #二级行业分类
        p = self.soup.find('p', {'class':'threecate'})
        #print p.getText()

    def _concept(self):
        """概念题材"""
        names = []
        div = self.soup.find('div', class_='gntc')
        if div is not None:
            table = div.find('table', class_='gnContent')
            if table is not None:
                for td in table.find_all('td', class_='gnName'):
                    name = filter_htmlstr(td.get_text()).strip()
                    if name and name not in names:
                        names.append(name)
        self._AddTable(pd.DataFrame(names, columns=['概念']))

    def _parseFailedAndIgnore(self):
        #print("[%s]\"%s\"解析失败"%(self.code, self.table_names[self.table_name_index]))
        agl.LOG("[%s]\"%s\"解析失败"%(self.code, self.table_names[self.table_name_index]))
        self.table_name_index += 1
        
def ReMatch(pattern, string):
    m = re.match(pattern, string)
    return m.groups()

def getThsResults(refresh=False):
    """获取全部的同花顺F10数据, 结果集是dict包含几个df
    refresh: 是否重新抓取数据, 否则从cache中读取
    return : dict[df[...]]"""
    agl.createDir('datas/ths_f10/')
    from huge_dict import huge_dict
    if refresh:
        data = GrabThsWeb.Test()
        
        #保存data至目录
        thsstockinfo.StockInfoThs(data)
    else:
        #还原
        data = huge_dict().get()
        if len(data.keys()) == 0:
            return getThsResults(True)
    return data

def ReDownloadAllDatas():
    """重新获取一遍数据"""
    #清除serial, createThs函数生成的文件, 这样下次可以重新生成
    a = agl.tic_toc()
    fname = 'datas/stock_createThs.searial'
    agl.FileDelete(fname)
    #重新获取数据
    print(getThsResults(True))

    #不能直接在这里做dump， 否则报内存错误， 单独在一个进程里跑createThs    
    #删除F10相关

def grab_i_wencai(url):
    """导出i问财里的code"""
    #下载url

    html = GrabThsWeb()._downloadPage(url)
    lines = html.split('\n')
    codes = []
    #使用正则表达式发现code
    elm = '^(.*)class="em">([\d]+)</div>(.*)$'
    for line in lines:
        code = agl.find_str_use_re(elm, line, 1)
        if code != '':
            print(code)
            codes.append(code)
    return codes

class mytest(unittest.TestCase):
    def test_getThsResults(self):
        getThsResults()

def parse_args(args):
    """解析下载参数

    --part 1/4 或 --part=1/4: 只下载第 1 份(共 4 份)
    """
    part = os.environ.get('AUTOXD_THS_PART', '')
    args = [str(a) for a in args]
    i = 0
    while i < len(args):
        a = args[i].strip()
        al = a.lower()
        if a == '--part' and i + 1 < len(args):
            part = args[i + 1].strip()
            i += 2
            continue
        if al.startswith('--part='):
            part = a.split('=', 1)[1].strip()
        i += 1
    if part:
        p = part.split('/')
        if len(p) != 2:
            raise ValueError('invalid --part: %s (expect i/n)' % part)
        idx, total = int(p[0]), int(p[1])
        if idx < 1 or total < 1 or idx > total:
            raise ValueError('invalid --part: %s (expect 1<=i<=n)' % part)
        part = '%d/%d' % (idx, total)
    return part


def main(args):
    part = parse_args(args)
    os.environ['AUTOXD_THS_PART'] = part
    print('THS download part=%s' % (part or '-'))
    limit = int(os.environ.get('AUTOXD_THS_LIMIT', '0') or 0)
    if part or limit > 0:
        # 分机/限量下载只写 per-stock 缓存, 不重建 huge_dict(本地合并后再重建)
        GrabThsWeb().Run()
    else:
        ReDownloadAllDatas()
    #grab_i_wencai('')
    print("end")

if __name__ == "__main__":
    args = sys.argv[1:]
    main(args)