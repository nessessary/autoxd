#coding:utf8
import grabThsWebStockInfo
from autoxd import agl, mysql, myenum, ui
import numpy as np
import pandas as pd
#from autoxd.stock import *
from autoxd import stock
import copy
from autoxd.pypublish import publish
import datetime
import re

g_ths = None
def createThs():
    """注意：在stock中执行的，别的模块不认， 因此需要在bankuai_zhishu.py中执行
    返回一个序列化的类, 单件,
    return: StockInfoThs
    加载一次大约4分钟
    """
    #assert(False)#内存太小，不能加载
    global g_ths
    if g_ths is None:
        g_ths = StockInfoThs()
    return g_ths

class StockInfoThs:
    """基于同花顺的F10"""

    def __init__(self, d={}):
        """d: dict 当F10重新更新时，传入数据, 其它时候不传值"""
        self.pl = None
        if d == {}:
            self.d = grabThsWebStockInfo.getThsResults()
        else:
            from huge_dict import huge_dict
            huge_dict().clear()
            self.d = d
            self._ChangeDf()
            #self._calcHySyl()
            huge_dict(self.d)
        self.dict_code_bankuais = None
        self.dict_bankuai_codes = None
    
    def _ChangeDf(self):
        """调整df"""
        #把财务预测的时间索引提前一年
        #name = '盈利预测'
        #if name in self.d.keys():
            #df = self.d[name]
            #df_year = df[0].map(lambda x: str(int(x)+1))
            #df.index = pd.DatetimeIndex(df_year)
            #df.columns = ['年', '每股收益','利润(亿元)','预测','code','name']
            #self.d[name] = df	

        #市盈率为--认为是亏损
        name = '概要'
        if name in self.d.keys():
            df = self.d[name]
            #df = df.dropna()
            def StrConvert(x):
                try:
                    return float(x)
                except:
                    return 10000.0
            #df['市盈率动态'] = df['市盈率动态'].map(lambda x: x.replace('--','10000'))
            df['市盈率动态'] = df['市盈率动态'].map(StrConvert)
            #用最新的预报替换当前的市盈率
            #df['市盈率动态'] = df['code'].map(lambda x: self.createThsOneCode(x, True).get_syl())
            self.d[name] = df
    def calcBankuaiSyl(self):
        """行业和概念统一为板块， 计算每个板块平均市盈率"""
        #assert (False) # 需要速度优化
        def getHySyl(df, bankuai):
            """求行业平均市盈率, 不统计超过1000的市盈率
            df: 数据源， 概要表
            bankuai: 板块
            return: list [平均市盈率, 第一个聚类, kmeans_2,percent1聚类1占比,  percent2, total_num]"""
            from sklearn.cluster import KMeans
            
            codes = self.getBankuaiCodes(bankuai)	    
            df_hy = df[df['code'].map(lambda x: x in codes)]
            df_hy = df_hy['市盈率动态']
            df_hy = df_hy.dropna()
            df_hy = df_hy.map(lambda x: float(x))
            df_hy = df_hy[df_hy< 1000]		   
            total = len(df_hy)
            if len(df_hy) == 0:
                return [np.nan, np.nan, np.nan, np.nan, np.nan]

            avg = np.average(np.array(df_hy))

            #计算板块最小扣非市盈率, 最小三个的平均数
            min_kfsyls = []
            for code in codes:
                one = self.createThsOneCode(code)
                min_kfsyls.append(one.get_koufei_syl())
            min_kfsyl = 100
            if len(min_kfsyls) >0:
                min_kfsyls = np.array(min_kfsyls)
                min_kfsyls = min_kfsyls[min_kfsyls>0]
                if len(min_kfsyls)>0:
                    min_kfsyls = np.sort(min_kfsyls)
                    min_kfsyls = min_kfsyls[:3]
                    min_kfsyl = int(np.sum(min_kfsyls)/len(min_kfsyls))

            if len(df_hy)<3:
                return [avg, agl.p(avg), '100%', min_kfsyl, np.nan, total]
            #计算聚类
            results_n = np.zeros((len(df_hy),2))
            results_n[:,0] = 1
            results_n[:,1] = np.array(df_hy)
            k = KMeans(n_clusters=2)
            k.fit(results_n)
            a = (k.cluster_centers_[0,1], agl.getPercentString(float(len(k.labels_[k.labels_==0]))/total) )
            b = (k.cluster_centers_[1,1], agl.getPercentString(float(len(k.labels_[k.labels_==1]))/total) )
            #范围大的放前面
            if len(k.labels_[k.labels_==0]) < len(k.labels_[k.labels_==1]):
                c = a
                a = b
                b = c
            return [agl.p(avg), agl.p(a[0]),a[1], min_kfsyl, b[1], total]

        df = self.getDf(0)
        dict_code_bankuais, dict_bankuai_codes = self.getBankuais()
        bankuais = list(dict_bankuai_codes.keys())
        df_bankuai_syl = pd.DataFrame(columns=['板块名称', '平均市盈率','低位聚类市盈率','扣非市盈率平均'])
        df_bankuai_syl['板块名称'] = bankuais
        #统一计算板块平均市盈率
        avg_syls = []
        for bankuai in bankuais:
            codes = self.getBankuaiCodes(bankuai)
            syls = []
            for code in codes:
                row = df[df['code'] == code]
                if len(row) == 0:
                    continue
                syl = row['市盈率动态'].values[0]
                if syl is None or (isinstance(syl, str) and (syl.find('nan') >= 0 or syl.find('亏损') >= 0 or syl.find('未公布') >= 0)):
                    syl = row['市盈率静态'].values[0]
                if isinstance(syl, str) and (syl.find('nan') >= 0 or syl.find('亏损') >= 0 or syl.find('未公布') >= 0):
                    continue    #不统计亏损
                try:
                    syl = float(syl)
                except Exception:
                    continue
                # 与 getHySyl 口径一致：亏损/异常值(10000)和极端高市盈率不参与均值，避免板块均值被抬高
                if not np.isfinite(syl) or syl <= 0 or syl >= 1000:
                    continue
                syls.append(syl)
                    
            syls = np.array(syls)
            if len(syls) == 0 :
                #print(bankuai, codes)
                avg_syl = 0 #板块 全亏损为0
            else:
                avg_syl = np.mean(syls)
            #avg_syl = syls.sum() / len(syls)
            avg_syls.append(avg_syl)
        df_bankuai_syl['平均市盈率'] = avg_syls     
            
        self.df_bankuai_syl = df_bankuai_syl
    def getBankuaiSyl(self, bankuai):
        return self.df_bankuai_syl[self.df_bankuai_syl['板块名称'] == bankuai]['平均市盈率'].values[0]
    def getTableName(self):
        return grabThsWebStockInfo.GrabThsWeb.table_names
    def getDf(self, table_id):
        """取一个表 
        table_id: int 见grabThsWebStockInfo.GrabThsWeb.table_names
        return: df"""
        key = grabThsWebStockInfo.GrabThsWeb.table_names[table_id]
        if key in self.d.keys():
            df = self.d[key]
        else:
            df = pd.DataFrame([])
        return df
    def dumpCodeSlices(self, codes, table_ids, dir_path, chunk_size=500):
        """把指定表按code拆成小文件, 供多进程使用
        避免每个子进程都加载全部huge_dict(约2GB)
        codes: list[str]
        table_ids: list[int] 见grabThsWebStockInfo.GrabThsWeb.table_names
        dir_path: 切片输出目录
        return: int 生成的切片数"""
        import os, pickle
        if not os.path.isdir(dir_path):
            os.makedirs(dir_path)
        table_names = grabThsWebStockInfo.GrabThsWeb.table_names
        codes = [str(c) for c in codes]
        empty = {}
        for table_id in table_ids:
            name = table_names[table_id]
            empty[name] = self.d[name].iloc[0:0]
        for start in range(0, len(codes), chunk_size):
            chunk_codes = codes[start:start+chunk_size]
            chunk_set = set(chunk_codes)
            data = {}
            for table_id in table_ids:
                name = table_names[table_id]
                df = self.d[name]
                sub = df[df['code'].isin(chunk_set)]
                for code, grp in sub.groupby('code'):
                    data.setdefault(str(code), {})[name] = grp
            for code in chunk_codes:
                d = data.get(code, {})
                for table_id in table_ids:
                    name = table_names[table_id]
                    if name not in d:
                        d[name] = empty[name]
                with open(os.path.join(dir_path, code + '.pickle'), 'wb') as f:
                    pickle.dump(d, f, protocol=pickle.HIGHEST_PROTOCOL)
        return len(codes)
    def getYcTable(self):
        """return : df 盈利预测"""
        df = self.d['盈利预测']
        return df

    def getYcDetail(self, code):
        """机构盈利预测明细, 来自F10盈利预测页(不经过mysql)
        return: df columns [corp,name,code,adjust,yc_year,jll,report_date]"""
        cache = getattr(self, '_yc_detail_by_code', None)
        if cache is None:
            cache = {}
            df = self.d.get('预测明细')
            if isinstance(df, pd.DataFrame) and len(df) > 0 and 'code' in df.columns:
                for c, grp in df.groupby('code'):
                    cache[str(c)] = grp
            self._yc_detail_by_code = cache
        return cache.get(str(code), pd.DataFrame([]))
    def getPjSylTable(self):
        """return: df 平均市盈率"""
        return self.d['平均市盈率']
    def getHySyl(self, hy):
        """获取平均市盈率表中的行业市盈率 return: float"""
        df = self.getPjSylTable()
        #return df[df['行业及概念'] == hy]['低位聚类市盈率'].get_values()[0]
        return df[df['行业及概念'] == hy]['最小扣非市盈率'].iloc[0]
    def size(self):
        return len(self.d.keys())
    def getDf_Code(self, table_id, code):
        """一个表中code记录, 一行 return: df"""
        df = self.getDf(table_id)
        return df[df['code'] == code]
    def getCodeDict(self, code):
        """获取所有df 里的code行
        return dict[table_name]"""
        d = {}
        for i,k in enumerate(grabThsWebStockInfo.GrabThsWeb.table_names):
            d[k] = self.getDf_Code(i, code)
        return d
    @staticmethod
    def _is_report_forecast_concept(name):
        """过滤“2026三季报预增/中报预增”等阶段性业绩预告概念。"""
        s = str(name)
        return ('预增' in s or '预减' in s or '预盈' in s or '预亏' in s) and (
            '一季报' in s or '中报' in s or '季报' in s or '年报' in s)

    def getBankuais(self):
        """获取全部的板块和概念,  及板块包含的股票代码
        return: dict[code]=bankuais , dict[bankuai]=codes"""
        df = self.getDf(0)
        industry_col = '所属申万行业'
        concept_col = '概念贴合度排名'
        has_concept = concept_col in df.columns

        # 概念表: columns ['概念','code']
        concept_df = self.d.get('概念')
        code_concepts = {}
        if isinstance(concept_df, pd.DataFrame) and len(concept_df) > 0 \
                and '概念' in concept_df.columns and 'code' in concept_df.columns:
            for c, grp in concept_df.groupby('code'):
                vals = [str(x).strip() for x in grp['概念'].tolist()]
                vals = [x for x in vals if x not in ('', 'nan', 'None')
                        and not self._is_report_forecast_concept(x)]
                if vals:
                    code_concepts[str(c)] = vals

        code_bankuai_dict = {}
        bankuais = []
        for _, row in df.iterrows():
            code = str(row['code'])
            hys = [x.strip() for x in str(row.get(industry_col, '')).split(',')]
            if code_concepts.get(code):
                gainians = list(code_concepts[code])
            elif has_concept:
                gainians = [x.strip() for x in str(row.get(concept_col, '')).split('，')]
                gainians = [x for x in gainians if not self._is_report_forecast_concept(x)]
            else:
                gainians = []
            e_str = '...'
            if e_str in gainians:
                gainians.remove(e_str)
            hys = [x for x in hys if x not in ('', 'nan', 'None')]
            gainians = [x for x in gainians if x not in ('', 'nan', 'None')]
            code_bankuai_dict[code] = list(hys) + list(gainians)
            bankuais += hys + gainians

        # 概念 -> codes
        concept_codes_dict = {}
        for c, cs in code_concepts.items():
            for cn in cs:
                concept_codes_dict.setdefault(cn, []).append(c)

        bankuais = np.unique(np.array(bankuais))
        bankuai_codes_dict = {}
        for bankuai in bankuais:
            codes = []
            df1 = df[df[industry_col].map(lambda x: str(x).find(bankuai) >= 0)]
            if len(df1) > 0:
                codes += df1['code'].tolist()
            if has_concept:
                df2 = df[df[concept_col].map(lambda x: str(x).find(bankuai) >= 0)]
                if len(df2) > 0:
                    codes += df2['code'].tolist()
            codes += concept_codes_dict.get(bankuai, [])
            seen = set()
            codes = [x for x in codes if not (x in seen or seen.add(x))]
            bankuai_codes_dict[bankuai] = codes
        self.dict_bankuai_codes = bankuai_codes_dict
        self.dict_code_bankuais = code_bankuai_dict
        return code_bankuai_dict, bankuai_codes_dict
    
    def getBankuaiCodes(self, bankuai):
        """return: list"""
        if self.dict_bankuai_codes is None or self.dict_code_bankuais is None:
            self.getBankuais()
        return self.dict_bankuai_codes[bankuai]
    def getCodeBankuais(self, code):
        """return: list"""
        if self.dict_bankuai_codes is None or self.dict_code_bankuais is None:
            self.getBankuais()
        return self.dict_code_bankuais[code]
        

    def analyze_bankuai_beta(self, code, start_day, end_day, is_report=False):
        """分析个股中板块相关度最高的那个板块， 并求出beta
        return: (int beta[-1], str bankuai_name, df 板块涨幅分布col=zhangfu,type)"""
        #assert (False) #需要优化
        if not hasattr(StockInfoThs, 'pl'):
            self.pl = None
        if is_report:
            if self.pl == None:
                self.pl = publish.Publish()
            else:
                del self.pl
                self.pl = publish.Publish()	
        else:
            self.pl = None
        if is_report:
            print(code, stock.GetCodeName(code), '关联的行业指数')
            print('从', start_day, '开始 到', end_day)
        hy = self.getCodeBankuais(code)
        df_hisdat = stock.getHisdatDataFrame(code, start_day, end_day)
        df_overview = self.getDf_Code(0, code)
        industry_names = set()
        if len(df_overview) > 0 and '所属申万行业' in df_overview.columns:
            industry_names = {
                x.strip() for x in str(df_overview['所属申万行业'].iloc[0]).split(',')
                if x.strip()
            }
        df_bankuai = pd.DataFrame(columns=['bankuai', 'beta', 'val'])	#把板块名称和beta值记录起来
        for i, s in enumerate(hy):
            if len(s) == 0:
                continue
            df_zhishu = stock.getHisdatDataFrame(s, start_day,end_day)
            #if len(df_zhishu) == 0:
                #continue
            df = pd.DataFrame([])
            df['zhishu'] = df_zhishu
            df['stock'] = df_hisdat['c']
            df = stock.GuiYiHua(df)
            if is_report:
                ui.drawDf(self.pl, df, title=s)
            df_betas = stock.BETA(copy.deepcopy(df['stock']), copy.deepcopy(df['zhishu']), self.pl)
            #集成板块名称和beta结果
            df_bankuai.loc[i] = [s, df_betas['beta'].var(), df_betas['beta'].tolist()[-1]]

        beta_vals = pd.to_numeric(df_bankuai['beta'], errors='coerce')
        valid = beta_vals[np.isfinite(beta_vals)]
        if len(valid) == 0:
            raise myenum.FenshiBetaTinPaiException
        # 优先使用申万行业分类；若行业指数的拟合仅略差于概念板块则保持行业名称，
        # 避免主板块被偶然相关性更高的概念（如毫米波雷达）替换。
        best_idx = valid.idxmin()
        chosen_idx = best_idx
        industry_rows = df_bankuai[df_bankuai['bankuai'].isin(industry_names)].copy()
        if len(industry_rows) > 0:
            industry_rows['_beta_num'] = pd.to_numeric(industry_rows['beta'], errors='coerce')
            industry_valid = industry_rows[np.isfinite(industry_rows['_beta_num'])]
            if len(industry_valid) > 0:
                ind_idx = industry_valid['_beta_num'].idxmin()
                if float(industry_valid.loc[ind_idx, '_beta_num']) <= float(valid.loc[best_idx]) * 1.25:
                    chosen_idx = ind_idx
        chosen = df_bankuai.loc[chosen_idx]
        bankuai = chosen['bankuai']
        if is_report:
            print(df_bankuai.sort_values(by=['beta']))
            print('result: ', bankuai)
        #涨幅分布
        codes = self.getBankuaiCodes(bankuai)
        codes = np.array(codes)
        codes = codes[codes!=code]
        if len(codes) == 0:
            codes = [code]
        #end_day = getKlineLastDay()
        df = stock.summary_bankuai_zhangfu(codes, end_day)
        if is_report:
            if len(df)>0:
                print(df.describe())
                print(df['type'].value_counts())

        return (chosen['val'], bankuai, df)
    @staticmethod
    def getHyAvgSyl(df, hy):
        """获取行业平均市盈率
        df: 概要表, 已计算four技术指标的概要表
        hy: 行业名称
        return: float 平均市盈率, df 过滤后的df"""
        df_hy = df[df['所属申万行业'].map(lambda x: x.find(hy)>=0)]
        return np.average(np.array(df_hy['市盈率动态'], dtype=float)), df_hy
    @staticmethod
    def getGnAvgSyl(df, gn):
        """获取概念平均市盈率
        df: 概要表, 已计算four技术指标的概要表
        gn: 概念名称, 或者是正则表达式
        return: float 平均市盈率, df 过滤后的df"""
        def re_hy(x):
            x = str(x)
            return re.search(gn, x) != None
        #df_hy = df[df['涉及概念'].map(re_hy)]
        #if len(df_hy) == 0:
        df_hy = df[df['概念贴合度排名'].map(re_hy)]
        # df_hy[['code','name','市盈率动态', 'four','流通A股']]
        if len(df_hy) == 0:
            return np.nan, df_hy
        return np.average(np.array(df_hy['市盈率动态'], dtype=float)), df_hy
    @staticmethod
    def genCodeNameTbl():
        """获取代码名称表"""
        ths = createThs()
        df = ths.getDf(0)
        df = df[['code', 'name']]
        return df
    class ThsOneCode:
        def __init__(self, d, price=0):
            self.d = d
            self.price = price
        if 0: getDf = pd.DataFrame
        def getDf(self, table_id):
            """取一个表 
            table_id: grabThsWebStockInfo.GrabThsWeb.table_names
            return: df"""
            df = self.d[grabThsWebStockInfo.GrabThsWeb.table_names[table_id]]
            return df	
        def get_name(self):
            """return: str 股票名称"""
            if len(self.getDf(0)) == 0:
                return ""
            return self.getDf(0)['name'].tolist()[0]
        def get_syl(self,price=0):
            """return: float 市盈率"""
            if self.price>0:
                price = self.price
            syl = SYL(price, self.get_mgsy())
            if syl < 0:
                syl = 10000
            return syl
        def _get_mgsy_3(self):
            """获取每股收益及其预报的时间
            return: 年度净利润, 利润预告时间, 该预告是否有效(在披露之前)"""
            quarters = ['03-31','06-30','09-30','12-31']
            mgsy , quarter = self.get_mgsy_2()
            quarter -= 1
            year = str(agl.curTime().year)
            cur_quarter = int(agl.curTime().month / 3)
            is_valid = abs(cur_quarter - quarter ) < 2
            return mgsy*self.get_zgb(), year+'-'+quarters[quarter], is_valid
        def get_mgsy_2(self):
            """最新的每股收益
            df: 某code的新闻表
            return: float 每股收益, int 季度"""
            df = self.getDf(1)
            if len(df) == 0:
                return 0, 4
            assert(len(df)>0 and len(df.columns))
            #已披露的业绩
            #print df[1]
            df_pilu = df[df[1].map(lambda x: str(x).find('业绩披露') >=0)]
            #预告业绩
            df = df[df[1].map(lambda x: str(x).find('业绩预告')== 0)]
            def getQuarter(s):
                quarter = 0
                #计算当前现实季度
                quarter = agl.getQuarter(agl.curTime())
                if s.find('03-31')>=0 or s.find('一季报')>=0:	#确认是第一季报
                    quarter = 1
                if s.find('06-30')>=0 or s.find('中报')>=0 or s.find('二季报')>=0:
                    quarter = 2
                if s.find('09-30')>=0 or s.find('三季报')>=0:
                    quarter = 3
                if s.find('12-31')>=0 or s.find('年报')>=0:
                    quarter = 4	
                assert(quarter>0)
                return quarter
            def getYuBaoDate(s):
                """获取预报日期"""
                quarters = ['一季报','中报','三季报','年报']
                dates = ['03-31','06-30','09-30','12-31']
                for date in dates:
                    pos = s.find(date)
                    if pos > 0:
                        d = s[pos-5:pos+len(date)]
                        return d
                #文字里只写了季度
                s = s[:50]
                for i,date in enumerate(quarters):
                    pos = s.find(date)
                    if pos > 0:
                        cur_year = agl.CurYear()
                        cur_day = agl.CurDay()
                        yubao_date = str(cur_year) + '-'+dates[i]
                        #解决跨年预报问题, 在上半年预报当年年报业绩不太可能
                        if i>2 and agl.StrToDate(cur_day)<agl.StrToDate(cur_year+'-6-30'):
                            cur_year = str(int(cur_year)-1)
                            yubao_date = cur_year + '-' + dates[i]
                        return yubao_date
                return ''
            def getPiLuDate(s):
                """获取披露的日期"""
                quarters = ['一季报','中报','三季报','年报']
                dates = ['03-31','06-30','09-30','12-31']
                for i,date in enumerate(quarters):
                    pos = s.find('年'+date)
                    if pos > 0:
                        d = s[pos-4:pos] + '-' + dates[i]
                        return d
                return ''
            #业绩预告：预计2014-01-01到2014-12-31业绩：净利润8000万元至8500万元,增长幅度为1915.72%至2041.71%,上年同期业绩:...
            def IsYugaoBeforePilu():
                """预告的内容时间大于当前披露的业绩， 比如已经披露三季报， 
                但预告的是12-31年报的业绩
                return : bool"""
                if len(df) == 0: return False
                #找到最大的预报时间
                yubao_date = '2015-1-1'
                for s in df[1].tolist():
                    date = getYuBaoDate(s)
                    if date != '':
                        if agl.StrToDate(date) - agl.StrToDate(yubao_date) > datetime.timedelta(0):
                            yubao_date = date
                #找到最大的披露时间
                pilu_date = '2015-1-1'
                for s in df_pilu[1].tolist():
                    date = getPiLuDate(s)
                    if date != '':
                        if agl.StrToDate(date) - agl.StrToDate(pilu_date) > datetime.timedelta(0):
                            pilu_date = date
                if pilu_date == '2015-1-1':
                    return True
                return agl.StrToDate(yubao_date) - agl.StrToDate(pilu_date) > datetime.timedelta(0)
            #预告在披露的时间之前
            is_yugao_first = IsYugaoBeforePilu()
            if is_yugao_first or (len(df) > 0 and (len(df_pilu)>0 and df.index[0] > df_pilu.index[0])):
                for s in df[1].tolist():
                    #先把多余的切割掉
                    s1 = agl.find_str_use_re('^(.*)上年同期业绩(.*)$', s, 0)
                    if s1 != '':
                        s = s1		
                    s1 = agl.find_str_use_re('^业绩预告(.*)净利润([-.\d]+)万元至([-.\d]+)万元(.*)$', s, 1)
                    s2 = agl.find_str_use_re('^业绩预告(.*)净利润([-.\d]+)万元至([-.\d]+)万元(.*)$', s, 2)

                    #对于季报，预测是要做相应的处理， 比如第一季度，那么要*4
                    quarter = 1
                    quarter = getQuarter(s)
                    #...等半年报时再来处理...
                    if s1 != "" and s2 != "":
                        #不取中间值， 按黄金分割
                        v = [float (s1), float(s2)]
                        s = agl.calcGoldCut(v, ratio=0.5)
                        return (s/10**4)/self.get_zgb()*(4.0/quarter), quarter
                    #新版写法2016-10-2
                    s1 = agl.find_str_use_re('^业绩预告(.*)净利润([-.\d]+)亿元至([-.\d]+)亿元(.*)$', s, 1)
                    s2 = agl.find_str_use_re('^业绩预告(.*)净利润([-.\d]+)亿元至([-.\d]+)亿元(.*)$', s, 2)
                    if s1 != "" and s2 != "":
                        #不取中间值， 按黄金分割
                        v = [float (s1), float(s2)]
                        s = agl.calcGoldCut(v, ratio=0.5)
                        return (s)/self.get_zgb()*(4.0/quarter), quarter
                    jtsyl = agl.get_string_digit(self.d['概要']['市盈率静态'].tolist()[0])
                    if jtsyl < 0:
                        jtsyl = 10000
                    s1 = agl.find_str_use_re('^业绩预告(.*)下降幅度为([-.\d]+)%至([-.\d]+)%(.*)$', s, 1)
                    if s1=='':
                        s1 = agl.find_str_use_re('^业绩预告(.*)下降幅度为([-.\d]+)%(.*)$', s, 1)
                    if s1 != "":
                        s = -float (s1)/100
                        #(now-yes)/yes = up => now = (up+1)*yes
                        return (s+1.0)/jtsyl, quarter
                    s1 = agl.find_str_use_re('^业绩预告(.*)增长幅度为([-.\d]+)%至([-.\d]+)%(.*)$', s, 1)
                    if s1=='':
                        s1 = agl.find_str_use_re('^业绩预告(.*)增长幅度为([-.\d]+)%(.*)$', s, 1)
                    if s1 != "":
                        s = float (s1)/100
                        return (s+1.0)/jtsyl, quarter

            #通过财务报表取每股收益, 因为有分红转增， 所以还是要用概要里的，季节可由财务汇报中获得
            str_mgsy = self.d['概要']['每股收益'].tolist()[0]
            str_mgsy = str(str_mgsy)
            #b_fhzz = str_mgsy.find("分红")>=0  #是否有分红转增
            mgsy = agl.get_string_digit(str_mgsy)
            quarter= getQuarter(str(self.d['财务主要指标_汇报期'].index[0]))

            pre_year = str(agl.curTime().year-1)
            if len(df_pilu):
                for s in df_pilu[1].tolist():
                    if s.find(str(mgsy))>0:
                        if s.find('一季报')>0 :
                            #在公告里的才是真正的一季度收益
                            str_content = s
                            s = agl.find_str_use_re('^(.*)每股收益([-.\d]+)元(.*)$', str_content, 1)
                            #如果有除权， 那么还是用原来的
                            if s != "" :
                                mgsy = float(s)
                            quarter = np.max([1, quarter])
                        if s.find('中报')>0:
                            quarter = np.max([2, quarter])
                        if s.find('三季报')>0:
                            quarter = np.max([3, quarter])
                        if s.find('年报')>=0:
                            quarter = np.max([4, quarter])
            #每股收益/4*季度=当前的季报 => 每股收益=当前季报*4/季度
            mgsy = mgsy * 4 / quarter
            return mgsy, quarter
        def get_mgsy(self):
            mgsy , quarter = self.get_mgsy_2()
            return mgsy
        def get_yc(self):
            """获取盈利预测
            return: df (year, yc)
            
            """
            df = self.getDf(4)
            return df
        def get_YinLi(self):
            """获取盈利 , 把季度利润反推为年度利润
            return: np.array"""
            df = self.getDf(6)[u'净利润万元']
            yinli , yugao_date, is_valid = self._get_mgsy_3()
            yinli = float(yinli)*10**4
            df = df.astype(float)
            df[df.index.map(lambda x: str(x).find('3-31')>0)] = df[df.index.map(lambda x: str(x).find('3-31')>0)]*4
            df[df.index.map(lambda x: str(x).find('6-30')>0)] = df[df.index.map(lambda x: str(x).find('6-30')>0)]*2
            df[df.index.map(lambda x: str(x).find('9-30')>0)] = df[df.index.map(lambda x: str(x).find('9-30')>0)]*4.0/3.0
            #添加预告业绩
            if len(df[yugao_date]) == 0 and is_valid:
                df = df.append(pd.Series([yinli], index=pd.DatetimeIndex([yugao_date])))
            df = df.sort_index()
            return df
        def get_zgb(self):
            """总股本, 单位， 亿股
            return : float"""
            df = self.getDf(0)
            return agl.get_string_digit(df['总股本'].tolist()[0])
        def get_koufei_syl(self):
            """扣非市盈率
            return: float
            """
            jll = float(self.d['财务主要指标_汇报期'][u'扣非净利润(元)'].iloc[0])/10000.0
            report_day = self.d['财务主要指标_汇报期'].index[0].to_pydatetime()
            quarter = agl.getQuarter(report_day) #报告期季度
            code = self.getDf(0)['code'].iloc[0]
            try:
                shizhi = stock.getHisdatDataFrame(code, start_day='', end_day='').iloc[-1]['c'] * self.get_zgb()	#市值(亿)
                kou_fei_syl = PE(shizhi, jll/quarter*4)
            except:
                #新股
                #print code
                #shizhi = self.getDf(0)['总市值'].iloc[0]
                #shizhi = agl.StrToNumber(shizhi)
                kou_fei_syl = 100
            return kou_fei_syl

        def get_ltgb(self):
            """流通股本, 亿股 return: float"""
            return agl.get_string_digit(self.d['概要']['流通A股'].tolist()[0])
        def get_fenhong(self):
            """获取分红记录 (说明, 股， 派现，除权日)
            分红表有时候更新不及时， 可能需要等待
            return: df columns('股，现金, 日期')"""
            df = self.d.get('分红融资', pd.DataFrame())
            #获取分红表
            df_fenhong = pd.DataFrame([])#股，现金, 日期
            for i in range(len(df)):
                #方案说明
                content = df.iloc[i]['分红方案说明']
                #content = '送1.2转增2.4股派3.45元'
                #取派股信息
                gu = agl.find_str_use_re('^(.*)送([\d.]+)(.*)$', content, 1)
                if gu == '': gu=0
                gu = float(gu)
                gu2 = agl.find_str_use_re('^(.*)转([\d.]+)(.*)$', content, 1)
                if gu2 == '':
                    gu2 = agl.find_str_use_re('^(.*)转增([\d.]+)(.*)$', content, 1)
                if gu2 == '': gu2 = 0
                gu2 = float(gu2)
                gu = gu + gu2
                money = agl.find_str_use_re('^(.*)派([\d.]+)元(.*)$', content, 1)
                if money == '':
                    money = agl.find_str_use_re('^(.*)现金([\d.]+)元(.*)$', content, 1)
                if money == '': money = 0
                money = float(money)
                #print gu, money
                if gu > 0 or money > 0:
                    date = df.iloc[i]['A股除权除息日']
                    if agl.is_valid_date(date):
                        df_fenhong = pd.concat([df_fenhong, pd.DataFrame([gu, money, date]).T])
            return df_fenhong	    
        def convertVolToStockTrunover(self, df):
            """成交量转换手率, 通过历史股本变更表来计算
            df: hisdat
            return: df 换手率覆盖了v字段
            """
            assert (False)  #统一使用stock里的转换
            #股本变动表
            col = '变动后流通A股(股)'
            df_GuBen_change = self.getDf(3)
            #调整一下col
            df_GuBen_change.columns = df_GuBen_change.iloc[0]
            df_GuBen_change = df_GuBen_change.drop(index=0)
            #防止有超过当前日期的数据
            df_GuBen_change.index = pd.DatetimeIndex(df_GuBen_change[df_GuBen_change.columns[0]])
            df_GuBen_change = df_GuBen_change.sort_index(ascending=True)    #与df顺序一致
            last_day = agl.datetime_to_date(df.index[-1].to_pydatetime())

            #计算当时的流通股本
            df_GuBen_change[col] = df_GuBen_change[col].map(lambda x: agl.StrToFloat(x))
            df_GuBen_change = df_GuBen_change.dropna()
            first_day = agl.datetime_to_date(df.index[0].to_pydatetime())
            df_GuBen_change = df_GuBen_change.loc[first_day:last_day]

            #Merge时排序需要对应
            df = df.sort_index()    #mysql存储时有些乱序， merge时必须是排序的，降序
            if len(df_GuBen_change) > 0:
                df2 = pd.merge_asof(df, df_GuBen_change,left_index=True,right_index=True)
                df2 = df2.fillna(method='backfill') #降序， 前面的Nan用第一个有数的值填充
                df2['v'] = df2['v']*10000/df2[col]    #2019-6-21后vol比之前的少100倍
                df['v'] = df2['v']
            else:   #有些老股因为送股太早，因此这里为空
                df['v'] = df['v']*10000/(self.get_ltgb()*myenum.YI)

            #df['v'].plot()
            #pl.show()

            return df

    def createThsOneCode(self, code, use_price_for_syl=False, price=0.0):
        """这种方式 在全遍历的时候效率比较低"""
        d = self.getCodeDict(code)
        if use_price_for_syl:
            db = mysql.createStockDb()
            price = db.getCurrentPrice(code)
        return self.ThsOneCode(d, price)
    @staticmethod
    def Test_Bankuai_Zhishu():
        """由一个股票计算出其所属全部板块的指数, 并显示当前板块涨幅分布"""
        #个股与板块相关性beta的判断,  下面是两个个股的相关性排序，从结果看基本准确
        codes = ['002236', '600048']
        codes = stock.get_codes(myenum.randn, 2)
        codes = ['603357']
        date  = '2014-4-1'
        end_day = stock.getKlineLastDay()
        p = createThs()
        for code in codes:
            beta, bankuai,df = \
                p.analyze_bankuai_beta(code, start_day=date, \
                                       end_day=end_day, is_report=True)
    @staticmethod
    def Test2():
        """测试单个股票的每股收益获取， 即市盈率计算"""
        code = '002346'
        def ReadPart():
            p = StockInfoThs()
            return p.getCodeDict( '002346')
        d = agl.SerialMgr.serialAuto(ReadPart)
        print( d)
        d = StockInfoThs.ThsOneCode(d)
        print( d.get_mgsy(), d.get_zgb(), stock.SYL(stock.getHisdatDf(code)['c'][-1], d.get_mgsy()))

if __name__ == "__main__":
    createThs().calcBankuaiSyl()
    