#-*- coding:utf-8 -*-
import numpy as np
import pandas as pd
import os, pickle
import sys,profile, datetime,time,dateutil,pyprind,warnings,charade,shutil, copy
from autoxd import stock,agl,ui, myenum
import geometry
from autoxd.pypublish import policy_report
import pylab as pl
from autoxd.pypublish.publish import Publish
import publishtoweb
import thsstockinfo
from autoxd.MultiSubProcess import MultiSubProcess
"""四均线函数风格调用, 超卖策略"""
"""用文件拷贝的方式复用"""

def GetSignFormThresHold(vals, up, down):
    """产生交易信号, 信号由1,0构成， 1为持有， 0为卖出， 以下均保持这种约定, 
    up,down为上下阀值
    return: sign (np.ndarray)"""
    sign = np.zeros(len(vals))
    buy = 0
    for i,v in enumerate(vals):
        if v > up:
            buy = 0
        if v < down:
            buy = 1
        sign[i] = buy
    return sign
def GenSignFormCorss(leag,lad):
    """leag: 快 lad : 慢 return: sign"""
    sign = np.zeros(len(leag))
    sign[leag>lad] = 1
    return sign

class enum:
    gaiyao_key = "policy_fouravg_func.gaiyao_df"

MAX_WORKER_NUM = 8  # 父进程预切片后, 单worker约0.3-0.5GB
SLICE_TABLE_IDS = [0, 1, 4, 6]  # 概要, 新闻, 盈利预测, 财务主要指标_汇报期

def _get_worker_num():
    """根据可用提交内存计算并行进程数, 避免按CPU数量开进程导致MemoryError
    限制条件通常是页面文件提交上限而非物理内存"""
    cpu_num = min(MAX_WORKER_NUM, max(1, (os.cpu_count() or 2) - 1))
    available = None
    try:
        import ctypes
        class _MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong),
                        ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong),
                        ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                        ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong),
                        ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]
        stat = _MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
        #可用提交内存(物理内存+页面文件的剩余可提交量)
        available = min(stat.ullAvailPhys, stat.ullAvailPageFile)
    except Exception:
        try:
            import psutil
            available = psutil.virtual_memory().available
        except Exception:
            return 1
    per_worker = 500 * 2**20    # 预切片后每个子进程约0.25GB, 留足余量
    reserved = 1000 * 2**20     # 给主进程和系统预留
    mem_num = int((available - reserved) // per_worker)
    return max(1, min(cpu_num, mem_num))
    
def _calc_fours(args):
    """
    df: ([单进程传df, 多进程传df_indexs(list)], four_history_day, days)
    four_history_day : self里的设定值
    days: list four计算 用的4个均线日期
    return: df
    """
    df, four_history_day, days = args[:3]
    #多进程时第4个参数是预切片目录, 有此目录则不再加载整个huge_dict
    slice_dir = args[3] if len(args) > 3 else None
    if type(df) == list:
        n, m = df[0], df[-1]
        gaiyao_path = os.path.join(slice_dir, 'gaiyao.pkl')
        with open(gaiyao_path, 'rb') as f:
            df_all = pickle.load(f)
        #索引是位置(0..len-1), 用iloc避免过滤后索引不连续导致切片错误
        df = df_all.iloc[n:m+1].copy()
    ths = None if slice_dir else thsstockinfo.createThs()
    fours = []
    four_historys = []
    syls = []
    pegs = []
    p_chips = []    #价格筹码比值
    bankuai_avgs = []   # 板块平均市盈率
    #guba_guanzhus = []
    bar = pyprind.ProgBar(len(df), title='calc four')
    for i, row in df.iterrows():
        bar.update()
        code = row['code']
        four = np.array([np.nan])
        syl = 10**4
        peg = -1
        chip_price_ratio = 0.5
        
        df_code = stock.getHisdatDataFrame(code)
        if len(df_code) >0:
            if slice_dir:
                path = os.path.join(slice_dir, str(code) + '.pickle')
                with open(path, 'rb') as f:
                    one = thsstockinfo.StockInfoThs.ThsOneCode(pickle.load(f))
            else:
                one = ths.createThsOneCode(code)
            if len( one.d['概要']) == 0:
                print(code, 'dict is empty')
                continue
            
            # calc chip
            df_gubenbiangen = stock.getGubenbiangen(code)
            if len(df_gubenbiangen) == 0:
                df_gubenbiangen = modify_gubenchange(df_code, code, one)
            df_code = stock.convertVolToStockTrunover(df_code, df_gubenbiangen)
            df_chip = stock.calcChips(df_code)
            
            df_code = df_code[-100:]

            last_close = 0
            if len(df_code) > 0:
                closes = np.array(df_code['c'])
                four = stock.FOUR(closes, days)
                last_close = closes[-1]
            else:
                four = np.array([np.nan])
            # 市盈率动态直接使用同花顺概要口径；旧逻辑用 get_mgsy 重算，
            # 遇到历史业绩预告时会把 EPS 算成 0.03 导致市盈率变成几千。
            try:
                syl = float(row.get('市盈率动态', 10**4))
            except Exception:
                syl = 10**4
            if not np.isfinite(syl) or syl <= 0:
                syl = 10**4
            
            #peg, 
            df_yc = one.get_yc()    #预测盈利
            cagr = stock.calc_CAGR(df_yc[df_yc.columns[2]])
            if syl == 10**4:
                peg = -1
            else:
                if not np.isnan(cagr) and cagr != 0:
                    peg = stock.calc_PEG(syl, cagr)
                else:
                    peg = -1
            if peg == np.inf:
                peg = -1
            
            #chip
            chip_price_ratio = df_chip[df_chip[0]>last_close][1].sum()
        
        syls.append(syl)
        fours.append(four[-1])
        four_history = four[-1] if len(four) ==1 else np.min(four[-four_history_day:])
        four_historys.append(four_history)
        pegs.append(peg)
        p_chips.append(chip_price_ratio)
            
        
    #df['股吧关注数'] = guba_guanzhus
    df.loc[:,'four'] = fours
    df.loc[:, 'four_history'] = four_historys
    df.loc[:,'市盈率动态'] = syls
    df.loc[:,'peg'] = pegs
    assert(len(p_chips) == len(df))
    df.loc[:, '价格筹码比值'] = p_chips
    return df    

class WatchFours:
    def __init__(self, is_show_in_webbrowser=False, four_history_day=10):
        """是否直接显示到浏览器上， 否则需要手动去固定目录打开"""
        self.pl = None
        agl.tic()
        self.ths = thsstockinfo.createThs()
        agl.toc()
        self.days = [5,10,20,60]
        self.bJustCYB = False
        self.is_show_in_webbrowser = is_show_in_webbrowser
        self.df_techs = None
        self.four_history_day = four_history_day    # 为了获取n天前的最小four
    def setJustCYB(self,bJustCYB=True):
        """仅处理创业板"""
        self.bJustCYB = bJustCYB
    def setDays(self , days):
        self.days = days
    def _calcFours(self, df: pd.DataFrame):
        """用ths的概要表， 添加上four ; 各个指标统一这里计算, 添加至df
        df: 先调用filter_df过滤一下df， 选择需要处理的code, 概要表
        return : df"""
        
        cache_file = stock.cache_path('calcfours_%s.pkl' % agl.CurDay())
        df1 = None
        if os.path.isfile(cache_file):
            try:
                with open(cache_file, 'rb') as f:
                    df1 = pickle.load(f)
            except Exception:
                df1 = None
        if isinstance(df1, tuple) and len(df1) == 2:
            df, d = df1
            #忽略之前失败运行缓存的空结果
            if d == agl.CurDay() and len(df) > 0 and 'name' in df.columns:
                print('use local four cache')
                # 缓存里的概要字段可能是旧的截断/重算异常值，按当前 huge_dict 刷新
                try:
                    latest = self.ths.getDf(0)
                    codes_key = latest['code'].astype(str).str.zfill(6)
                    df = df.copy()
                    cache_codes = df['code'].astype(str).str.zfill(6)
                    for col in ('概念贴合度排名', '市盈率动态'):
                        if col not in latest.columns:
                            continue
                        mapping = dict(zip(codes_key, latest[col]))
                        refreshed = cache_codes.map(mapping)
                        if col in df.columns:
                            df[col] = refreshed.fillna(df[col])
                        else:
                            df[col] = refreshed
                except Exception:
                    pass
                return df
        n_rows = len(df)
        cpu_num = _get_worker_num()
        if cpu_num == 1 or agl.IsDebug():
            df = _calc_fours((df, self.four_history_day, self.days))
        else:
            indexs = list(range(len(df)))
            #父进程按code预切片, 子进程只读自己那部分, 避免每个子进程加载整个huge_dict
            cur_dir = os.path.dirname(os.path.abspath(__file__))
            slice_dir = os.path.join(cur_dir, 'datas', 'ths_slice_' + str(os.getpid()))
            shutil.rmtree(slice_dir, ignore_errors=True)
            try:
                self.ths.dumpCodeSlices(df['code'].tolist(), SLICE_TABLE_IDS, slice_dir)
                with open(os.path.join(slice_dir, 'gaiyao.pkl'), 'wb') as f:
                    pickle.dump(df, f, protocol=pickle.HIGHEST_PROTOCOL)
                df = MultiSubProcess.run_fn(_calc_fours,
                        (indexs, self.four_history_day, self.days, slice_dir), __file__, cpu_num)
            finally:
                shutil.rmtree(slice_dir, ignore_errors=True)
        #子进程异常退出时Reduce会得到空表, 不能写入缓存, 否则后续都会拿到空结果
        if df is None or len(df) != n_rows or 'name' not in df.columns:
            raise RuntimeError('four计算失败: 期望%d行, 实际%s行, 子进程可能异常退出'
                               % (n_rows, 0 if df is None else len(df)))
        #本地缓存里没有日线时four全为nan, 不能缓存, 否则当天都会拿到无效结果
        if df['four'].isna().all():
            raise RuntimeError('本地缓存中没有日线数据(hisdat), 请先运行: python bankuai_zhishu.py -f')
            
        with open(cache_file, 'wb') as f:
            pickle.dump((df, agl.CurDay()), f, protocol=pickle.HIGHEST_PROTOCOL)
        return df

    def _resort_df(self, df):
        """根据具体的col， 来对df进行排序"""
        print('市盈率four综合排序')
        df.loc[:,'sort'] = df['four']/df['市盈率动态']
        df = df.sort_index(by=['sort'])
        #df = df.sort_index(by=['four'])
        df = df.head(30)
        return df
    def getDf(self):
        """获取four计算后的df
        包含全部计算 后的指标
        return: df"""    
        def getPreWorkDay():
            """得到上一个工作日, 如果是收盘了，那么就是当天 return: day dtype=str"""
            t = str(datetime.date.today())
            now_t = datetime.datetime.now()
            if 0: now_t = datetime.datetime
            if now_t.hour < 15:
                t = agl.MyDate.s_Dec(t, -1)
                now_t = dateutil.parser.parse(t)
            if now_t.weekday() == 6:
                return agl.MyDate.s_Dec(t, -2)
            if now_t.weekday() == 5:
                return agl.MyDate.s_Dec(t, -1)
            return t
        
        if self.df_techs is not None:
            return copy.deepcopy(self.df_techs)
        #t = getPreWorkDay()
        #t = '2015-2-10'
        t = stock.getKlineLastDay()
        df = self.ths.getDf(0)
        
        # exclude st
        df = df[df['name'].map(lambda x: x.find('ST')<0)]
        
        #过滤创业板
        if self.bJustCYB:
            df = df[df['code'].map(lambda x: x[0]=='3')]        

        #df = df[:200]
        df = self._calcFours(df)
        self.df_techs = df
        print(t)
        self.ths.calcBankuaiSyl()

        return copy.deepcopy(self.df_techs)
    def output(self, fn_sort=None, title=''):
        """输出全部股票Four指标列表
        fn_sort: 回调函数 fn(df) 函数里第一行必须打印一行中文"""

        agl.tic()
        df = self.getDf()
        agl.toc()

        self._initPublish()	

        if title != '':
            print(title)
        #重排df
        if fn_sort != None:
            df = fn_sort(df)
        else:	    
            df = self._resort_df(df)

        self.pl.use_log_title()
        #输出图形
        self._report(df)


    def _initPublish(self, encoding='utf8'):
        if self.pl == None:
            self.pl = publishtoweb.PublishToWeb(explicit=True, is_run_shell=self.is_show_in_webbrowser)
        else:
            del self.pl
            self.pl = publishtoweb.PublishToWeb(explicit=True, is_run_shell=self.is_show_in_webbrowser)	

    def _attach_stock_images(self, df):
        """为表格中的股票生成 K 线图并添加 img 列；相同股票复用同一张图。"""
        if df is None or len(df) == 0 or 'code' not in df.columns:
            return df
        out = df.copy()
        imgs = []
        cache = {}
        bar = pyprind.ProgBar(len(out), title='draw report')
        for _, row in out.iterrows():
            bar.update()
            code = str(row.get('code', '')).strip()
            if code in cache:
                imgs.append(cache[code])
                continue
            img = ''
            try:
                df_code = stock.getHisdatDataFrame(code)
                if len(df_code) > 0:
                    df_code = stock.GuiYiHua(df_code)
                    one = self.ths.createThsOneCode(code)
                    df_dp = None
                    try:
                        df_dp_raw = stock.getHisdatDataFrame(stock.getMainBanCode(code)).sort_index()
                        if len(df_dp_raw) > 0:
                            df_dp = stock.BETA(df_code['c'], df_dp_raw['c'])['zhishu']
                    except Exception:
                        df_dp = None
                    df_jll = None
                    try:
                        df_jll = one.d['财务主要指标_单季度'][u'扣非净利润(元)']
                        df_jll = df_jll[df_jll.map(lambda x: x != '' and x != False)]
                        df_jll = df_jll.map(lambda x: agl.StrToFloat(x)).sort_index()
                        df_jll = df_jll[df_code.index[0]:]
                        df_jll = stock.GuiYiHua(df_jll)
                        # 净利润按最新交易日补齐到右侧边界, 让净利润曲线铺满图表
                        try:
                            df_jll = df_jll.reindex(df_code.index).ffill()
                        except Exception:
                            pass
                    except Exception:
                        df_jll = None
                    sector = str(row.get('板块', '')) if '板块' in out.columns else ''
                    name = str(row.get('name', '')) if 'name' in out.columns else ''
                    pe = row.get('预测市盈率', None)
                    pe_text = ''
                    if pe is not None and not pd.isnull(pe):
                        try:
                            pe_text = '预测PE=%.2f' % float(pe)
                        except Exception:
                            pe_text = ''
                    title = ' '.join([x for x in (sector, code + name, pe_text) if x])
                    ui.drawKline(self.pl, df_code=df_code, df_dp=df_dp,
                                 title=title, df_syl=df_jll,
                                 legend2=['hsl', 'djkfjll'])
                    img = self.pl.get_CurImgFname()
            except Exception as e:
                print('draw %s failed: %s' % (code, e))
                img = ''
            cache[code] = img
            imgs.append(img)
        out['img'] = imgs
        return out

    def output_table(self, fn, title='', with_images=True):
        """发布一个表格；with_images=True 时同时为股票生成 K 线图。

        fn: 返回DataFrame的函数; 在stdout重定向后执行, 其中print的第一行中文作为标题
        title: fn返回空表时用它作为标题
        """
        self._initPublish()
        df = fn()
        if title != '' and (df is None or len(df) == 0):
            print(title)
        # 先确定本次报告输出名，再生成图片，避免多份报告图片互相覆盖
        self.pl.use_log_title()
        if with_images and df is not None and len(df) > 0 and 'code' in df.columns:
            df = self._attach_stock_images(df)
        self.pl.reset(policy_report.df_to_html_table(df))
        self.pl.publish()
    def _report(self, df):
        """绘制图表 df: 概要表"""
        def getHySylString(df):
            """返回个行业及概念的市盈率字符串 return: str"""
            code = df['code']
            #bankuais = self.ths.createThsOneCode(code).get_bankuai()
            ths = thsstockinfo.createThs()
            dict_code_bankuais,dict_bankuai_codes = ths.getBankuais()
            bankuais = dict_code_bankuais[code]
            s = ''
            for bankuai in bankuais:
                s += str(self.ths.getHySyl(bankuai))
                s += ' '
            return s

        imgs = []
        bankuai_syls = np.zeros(len(df))
        betas =	[]
        last_trade_days	= []	#最后一个交易日, 为了确认是否停牌
        syl_report_days	= []	#市盈率报告期
        fenhong_yuans =	[]	#分红预案

        df_syl_history = self.ths.getYcTable()
        #df_hy = self.ths.getPjSylTable()
        bar = pyprind.ProgBar(len(df), title='report')
        for i, code in enumerate(df['code']):
            bar.update()
            df_code = stock.getHisdatDataFrame(code)
            #行业平均市盈率
            #hy_syl = getHySylString( df.iloc[i] )
            #hy_syls.append(hy_syl)	    
            #因为下面使用了赋值， 不能间断
            #剔除上市时间短的样本
            if len(df_code) < 30:
                imgs.append('')
                betas.append(0)
                last_trade_days.append('')
                syl_report_days.append('')
                fenhong_yuans.append('')
                continue
            last_trade_days.append(agl.datetime_to_date(pd.to_datetime(df_code.index[-1])))

            name = df.iloc[i]['name']
            four = df.iloc[i]['four']
            syl = df.iloc[i]['市盈率动态']
            guben = df.iloc[i]['流通A股']
            guben = str(guben).replace('股', '')
            ltsz = df_code.iloc[-1]['c'] * agl.get_string_digit(guben)
            guben = df.iloc[i]['总股本']
            guben = str(guben).replace('股', '')
            shi_zhi = df_code.iloc[-1]['c'] * agl.get_string_digit(guben)
            #获取历史市盈率
            df_syl = df_syl_history[df_syl_history['code'] == code]
            df_syl.is_copy = False
            #中间有些是空值
            df_syl.columns.values[1] = '每股收益'#0,1,2,3 年份 每股收益 年利润 是否实际（SJ,YC)
            df_syl : pd.DataFrame
            #df_syl.columns = ["年", "每股收益", "净利润"]
            df_syl.columns.values[0] = '年'
            df_syl.columns = df_syl.columns.values
            df_syl.loc[:,'每股收益'] = df_syl['每股收益'].map(lambda x: agl.get_string_digit(x))
            #if pd.isnull(df_syl['2015']['每股收益']).all():
                ##填充nan为当前每股收益
                #df_syl['2015']['每股收益'] = agl.get_string_digit(df.iloc[i]['每股收益'])

            def calcHistorySyl(df_code, df_syl):
                """计算历史市盈率 return: df"""
                #去除nan
                df_syl = df_syl.dropna()
                if len(df_syl)==0:
                    return df_syl
                df_syl.loc[:,'市盈率'] = np.nan
                for i in range(len(df_syl)):
                    year = df_syl.iloc[i]['年']
                    mgsy = df_syl.iloc[i]['每股收益']
                    def findYear(df_code):
                        """在索引里发现year, 防止查索引时异常; return: bool"""
                        #df_code里是否有当前年
                        for y in df_code.index:
                            if str(y).find(year)>=0:
                                return True
                        return False
                    if findYear(df_code):
                        #获取当年的收盘价
                        df = df_code[year]
                        if len(df) > 0:
                            price = df.iloc[-1]['c']
                            syl = stock.SYL(price, mgsy)
                            row = df_syl[df_syl['年'] == year]
                            row['市盈率'] = syl
                            df_syl[df_syl['年'] == year] = row
                df_syl = df_syl.dropna()
                return df_syl
            #净利润, 按报告期
            one = self.ths.createThsOneCode(code)
            #df_jll = one.d['财务主要指标_汇报期'][u'扣非净利润万元']
            #按季度扣非净利润
            df_jll = one.d['财务主要指标_单季度'][u'扣非净利润(元)']
            df_jll = df_jll[df_jll.map(lambda x: x!= '' and x!=False)]
            df_jll = df_jll.map(lambda x: agl.StrToFloat(x))
            #df_jll = df_jll.astype(float)
            df_jll = df_jll.sort_index()
            df_jll = df_jll[df_code.index[0]:]
            df_jll = stock.GuiYiHua(df_jll)
            # 净利润按最新交易日补齐到右侧边界, 让净利润曲线铺满图表
            try:
                df_jll = df_jll.reindex(df_code.index).ffill()
            except Exception:
                pass
            #计算扣非净利润计算市盈率
            df_report_jll = one.d['财务主要指标_汇报期'][u'扣非净利润(元)']
            if len(df_report_jll) == 0:
                jll = np.nan
            else:
                jll = agl.StrToFloat(df_report_jll.iloc[0]) / myenum.YI
            
            kou_fei_syl = np.nan
            shizhi = stock.getHisdatDataFrame(code, start_day='', end_day='').iloc[-1]['c'] * one.get_zgb()	#市值(亿)
            report_day = None
            if len(one.d['财务主要指标_汇报期']) > 0:
                report_day = pd.to_datetime(one.d['财务主要指标_汇报期'].index[0])
                quarter = agl.getQuarter(report_day) #报告期季度
                kou_fei_syl = stock.PE(shizhi, jll/quarter*4)

            syl_report_days.append(agl.datetime_to_date(report_day) if report_day is not None else '')
            df_fenhong = one.d.get('分红融资', pd.DataFrame())
            if len(df_fenhong) > 0 and {'分红方案说明', '董事会日期'}.issubset(df_fenhong.columns):
                first = df_fenhong.iloc[0]
                fenhong_yuans.append(''.join(str(first[c]) for c in ('分红方案说明', '董事会日期')))
            else:
                fenhong_yuans.append('')

            #if len(df_syl)>0:
                ##没出年报时只显示第三季度的每股收益， 需要换算为年度的，这里还是直接使用预测的， 或者用mgsy=price/syl
                #df_syl.set_value(df_syl.index[-1], '每股收益',
                                    #agl.get_string_digit(self.ths.getDf_Code(0, code)['每股收益'].tolist()[0]) )
            #画图
            try:
                if code == '002506':
                    print(code)
                df_code = stock.GuiYiHua(df_code)
                bank_code = stock.getMainBanCode(code)
                df_dp = stock.getHisdatDataFrame(bank_code)
                df_dp = df_dp.sort_index()
                df_dp = stock.BETA(df_code['c'], df_dp['c'])
                df_dp = df_dp['zhishu']
                beta, bankuai_name, df_zhangfu_summary = \
                    self.ths.analyze_bankuai_beta(code, start_day='', end_day='')
                df_bankuai = stock.getHisdatDataFrame(bankuai_name)
                assert(len(df_code)>0)
                df_bankuai = stock.BETA(df_code['c'], df_bankuai)
                df_bankuai = df_bankuai['zhishu']
                betas.append(df_code['c'][-1]-df_bankuai[-1])
            except myenum.FenshiBetaTinPaiException:
                betas.append(0)
            bankuai_syl = self.ths.getBankuaiSyl(bankuai_name)
            #bankuai_syls.append(bankuai_syl)
            bankuai_syls[i] = bankuai_syl
            title = bankuai_name + \
                code+ name+ agl.p(four) +\
                ' kfsyl='+ agl.p(kou_fei_syl) +' sz='+agl.p(shi_zhi)+\
                            ' ltsz='+agl.p(ltsz)

            #df_code = one.convertVolToStockTrunover(df_code)
            df_gubenbiangen = stock.getGubenbiangen(code)
            if len(df_gubenbiangen) == 0:
                df_gubenbiangen = modify_gubenchange(df_code, code, one)
            df_code = stock.convertVolToStockTrunover(df_code, df_gubenbiangen)
            if len(df_code)>0:
                ui.drawKline(self.pl, df_code=df_code, \
                             title=title, df_syl = df_jll,df_dp=df_dp,\
                             df_bk=df_bankuai, legend2=['hsl','djkfjll'])	#换手率,单季扣非净利润
                imgs.append(self.pl.get_CurImgFname())
            else:
                imgs.append('')
        df['beta'] = betas	#个股与板块beta的差值
        df['日线最后交易日'] = last_trade_days
        df['市盈率报告期'] = syl_report_days
        df['分红送股预报'] = fenhong_yuans

        df.loc[:, '板块平均市盈率'] = bankuai_syls
        df.loc[:,'img']	= imgs	#最后一个字段只能是图像

        #agl.df_remove_col(df, ['总市值', '解禁股份类型'])

        print(self.days)
        self.pl.reset(policy_report.df_to_html_table(df))
        self.pl.publish()



def ShowFourReport():
    """分别输出four优先和配合基本面排序"""
    def myresort(df):
        print('测试')
        code = stock.jx.HFGF禾丰股份
        df = df[df['code']==code]
        return df
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")	
        WatchFours().output(myresort)
def test_Publish():
    df = pd.DataFrame(['adf','沙发'])
    import charade
    encoding =  charade.detect(str(df))['encoding']
    pl = Publish()
    agl.Print( '中文')
    print('中文')
    print(df)
    
def modify_gubenchange(df_hq, code, one):
    """有些新股是没有股本变更表， 用概要表插入"""
    first_day = agl.datetime_to_date(df_hq.index[0].to_pydatetime())
    ltgb = one.get_ltgb()
    if ltgb < 0:
        ltgb = one.get_zgb()
    ltgb = str(ltgb) + '亿'
    #print(ltgb)
    cols = '变动日期,变动后流通A股(股),code'.split(',')
    df = pd.DataFrame([first_day, ltgb, int(code)]).T
    df.index = pd.DatetimeIndex(df[0])
    df.columns = cols
    return df
    
def test_guben_change():
    codes = stock.get_codes()
    ths = thsstockinfo.createThs()
    for code in codes:
        df = stock.getGubenbiangen(code)
        if len(df) == 0:
            print(code)
            one = ths.createThsOneCode(code)
            df_hq = stock.getHisdatDataFrame(code)
            df = modify_gubenchange(df_hq, code, one)            
            print(df)
        
import unittest        
class mytest(unittest.TestCase):
    def test_report(self):
        obj = WatchFours()
        obj.getDf()
        df = obj.ths.getDf(0)
        obj._report(df)
    
def main(args):
    #TestPolicyUseCode()
    #TestPolicy()
    #UnitestMergeBigZZAndZZ()
    ##GetDvsAndJudge()
    #test_Publish()
    #ShowFourReport()
    #svm_four.Test()
    #MutliShowSvmFour()
    #test_guben_change()
    mytest().test_report()

if __name__ == "__main__":
    args = sys.argv[1:]
    main(args)