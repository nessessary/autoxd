#-*- coding:utf-8 -*-
#把主目录放到路径中， 这样可以支持不同目录中的库
from __future__ import print_function
import os
import numpy as np
import pandas as pd
import sys,re, unittest,warnings, copy
from autoxd import stock,agl,ui
import grabThsWebStockInfo
import thsstockinfo
import policy_fouravg_func as policy
import bankuai_zhishu
from autoxd.pypublish import publish
from autoxd.pinyin import stock_pinyin3 as jx
from autoxd import mysql
import argparse

""""""

def getCodesFromFundNum(n):
    from grabFund.fund_report import Fund
    fund = Fund()
    df = fund.get()
    df:pd.DataFrame
    df = df['stock_symbol'].value_counts()
    df = df.sort_values(ascending=False)
    df = df[df>100]
    codes = df.index.tolist()
    codes = list(filter(lambda x: len(x)==6, codes))
    return codes

#自己定义的板块
my_bankuai_name_fbs = '福布斯发布2021中国最具创新力企业榜TOP50'
my_custom_bankuais = {'龙头':[
    jx.DFCF东方财富, jx.THS同花顺, jx.HSDZ恒生电子, jx.CFQS财富趋势,   # 电子券商

],
my_bankuai_name_fbs:[
    #半导体及元器件

],
}
my_custom_bankuais['基金个数大于100'] = getCodesFromFundNum(100)


#板块标题必须包括中文, m指自定义板块
#bankuais = ['自选股','m龙头','m'+my_bankuai_name_fbs, ]
bankuais = ['人工智能' ]
#bankuais = ['天然气']
#bankuais = ['自选股']#板块beta较低2

#import stock
#ths = stock.createThs()
#ths.getBankuais()
#array(['IT服务', 'LED', '一般物业经营', '一般零售', '专业工程', '专业市场', '专业连锁', '专业零售',
       #'专用设备', '丝绸', '中压设备', '中药Ⅱ', '中药Ⅲ', '乘用车', '乳品', '互联网传媒',
       #'互联网信息服务', '人工景点', '仪器仪表', '休闲服装', '低压设备', '保险', '储能设备', '元件Ⅱ',
       #'光伏设备', '光学元件', '光学光电子', '公交Ⅱ', '公交Ⅲ', '其他专业工程', '其他互联网服务',
       #'其他交运设备', '其他农产品加工', '其他化学制品', '其他化学原料', '其他基础建设', '其他塑料制品',
       #'其他家用轻工', '其他建材', '其他文化传媒', '其他服装', '其他橡胶制品', '其他电子', '其他种植业',
       #'其他稀有小金属', '其他纤维', '其他纺织', '其他轻工制造', '其他酒类', '其他采掘Ⅱ', '其他采掘Ⅲ',
       #'其他采掘服务', '其它专用机械', '其它电源设备', '其它视听器材', '其它通用机械', '内燃机', '农业综合Ⅱ',
       #'农业综合Ⅲ', '农产品加工', '农用机械', '农药', '冰箱', '冶金矿采化工设备', '分立器件', '制冷空调设备',
       #'动物保健', '包装印刷Ⅱ', '包装印刷Ⅲ', '化学制剂', '化学制品', '化学制药', '化学原料', '化学原料药',
       #'化学工程', '化学纤维', '医疗器械Ⅱ', '医疗器械Ⅲ', '医疗服务Ⅱ', '医疗服务Ⅲ', '医药商业Ⅱ',
       #'医药商业Ⅲ', '半导体', '半导体材料', '印制电路板', '印刷包装机械', '印染', '合成革', '商业物业经营',
       #'商用载客车', '商用载货车', '啤酒', '园区开发Ⅱ', '园区开发Ⅲ', '园林工程', '国际工程承包', '地面兵装',
       #'城轨建设', '基础建设', '塑料Ⅱ', '复合肥', '多业态零售', '多元金融', '女装', '家具', '家用轻工',
       #'家电零部件', '家纺', '小家电', '工业金属', '工控自动化', '工程机械', '平面媒体', '建筑装饰',
       #'彩电', '影视动漫', '房地产开发Ⅱ', '房地产开发Ⅲ', '房屋建设', '改性塑料', '文化传媒', '文娱用品',
       #'新能源发电', '旅游综合Ⅱ', '旅游综合Ⅲ', '无机盐', '日用化学产品', '显示器件Ⅲ', '普钢', '景点',
       #'有线电视网络', '服装家纺', '机场Ⅱ', '机场Ⅲ', '机床工具', '机械基础件', '林业Ⅱ', '林业Ⅲ',
       #'果蔬加工', '棉纺', '楼宇设备', '橡胶', '毛纺', '民爆用品', '氟化工及制冷剂', '氨纶', '氮肥',
       #'氯碱', '水产养殖', '水利工程', '水务Ⅱ', '水务Ⅲ', '水泥制造', '水电', '汽车整车', '汽车服务',
       #'汽车零部件', '油气钻采服务', '洗衣机', '海洋捕捞', '涂料油漆油墨制造', '涤纶', '渔业', '港口Ⅱ',
       #'港口Ⅲ', '火电', '火电设备', '炭黑', '热电', '焦炭加工', '煤炭开采Ⅱ', '煤炭开采Ⅲ', '燃机发电',
       #'燃气Ⅱ', '燃气Ⅲ', '物流Ⅱ', '物流Ⅲ', '特钢', '环保工程及服务', '环保设备', '玻璃制造', '玻纤',
       #'珠宝首饰', '生物制品Ⅱ', '生物制品Ⅲ', '电力', '电子制造', '电子系统组装', '电子零部件制造', '电机',
       #'电气自动化设备', '电源设备', '电网自动化', '男装', '畜禽养殖', '白色家电', '白酒', '百货',
       #'石油加工', '石油化工', '石油开采Ⅱ', '石油开采Ⅲ', '石油贸易', '磁性材料', '磨具磨料',
       #'磷化工及磷酸盐', '磷肥', '种子生产', '种植业', '移动互联网服务', '稀土', '稀有金属', '空调',
       #'管材', '粘胶', '粮油加工', '粮食种植', '纯碱', '纺织制造', '纺织化学用品', '纺织服装设备',
       #'线缆部件及其他', '终端设备', '维纶', '综合Ⅱ', '综合Ⅲ', '综合电力设备商', '耐火材料', '聚氨酯',
       #'肉制品', '自然景点', '航天装备', '航空装备', '航空运输Ⅱ', '航空运输Ⅲ', '航运Ⅱ', '航运Ⅲ',
       #'船舶制造', '营销传播', '营销服务', '葡萄酒', '被动元件', '装修装饰', '视听器材', '计算机应用',
       #'计算机设备', '计量仪表', '证券', '调味发酵品', '贸易Ⅱ', '贸易Ⅲ', '超市', '路桥施工', '轮胎',
       #'软件开发', '软饮料', '辅料', '运输设备', '通信传输设备', '通信服务', '通信设备', '通信运营',
       #'通信配套服务', '通用机械', '造纸Ⅱ', '造纸Ⅲ', '酒店Ⅱ', '酒店Ⅲ', '采掘服务', '重型机械',
       #'金属制品', '金属新材料Ⅲ', '金属非金属新材料', '钢结构', '钢铁', '钨', '钾肥', '铁路建设',
       #'铁路设备', '铁路运输Ⅱ', '铁路运输Ⅲ', '铅锌', '铜', '铝', '银行', '锂', '集成电路',
       #'非金属新材料', '鞋帽', '风电设备', '食品加工', '食品综合', '餐饮Ⅱ', '餐饮Ⅲ', '饮料制造',
       #'饲料Ⅱ', '饲料Ⅲ', '高低压设备', '高压设备', '高速公路Ⅱ', '高速公路Ⅲ', '黄酒', '黄金'],
      #dtype='<U8')


def load_ths_web_export():
    """加载i问财导出的数据, return: df 股票代码  股票简称 最新涨跌幅(%)  现价(元) 关键词资讯"""
    from bs4 import BeautifulSoup
    fname = 'c:/temp/%s.xls'%(agl.CurDay())
    html = agl.ReadFile(fname)
    soup = BeautifulSoup(html, 'html.parser')
    df = grabThsWebStockInfo.HtmlTableToDf(soup.find('table'))
    df.columns = df.iloc[0]
    df = df.drop(0)
    return df

def predict_curday_zhangting():
    """根据同花顺i问财里的今日涨停预测来选股"""
    pl = publish.Publish()	
    df = load_ths_web_export()
    df[df.columns[0]] = df[df.columns[0]].map(lambda x: x.split('.')[0])
    for code in df[df.columns[0]]:
        df_close = stock.getHisdatDataFrame(code)
        print(code, stock.ZhangFu(df_close.iloc[-1]['c'], df_close.iloc[-2]['c']))
        df_five = stock.getFiveHisdatDf(code)
        df_five = df_five[agl.CurDay()]
        ui.drawDf(pl, df_five['c'], title=stock.GetCodeName(code))
        ui.drawDf(pl, df_close['c'][-20:], title=code)    

custom_codes = stock.load_ths_custom_codes()
i = 0
def resort_bankuai(df):
    if 0: df = pd.DataFrame
    #ban_kuai = '机器人'
    ban_kuai = bankuais[i]
    print(ban_kuai)
    if ban_kuai == '自选股':
        df2 = df[df['code'].map(lambda x: x in custom_codes)]
    elif ban_kuai[0] == 'm':  #自定义板块
        cur_bankuai_name = ban_kuai[1:]
        codes = my_custom_bankuais[cur_bankuai_name]
        df2 = df[df['code'].map(lambda x: x in codes)]
    else:
        a, df2 = thsstockinfo.StockInfoThs.getGnAvgSyl(df, ban_kuai)
        if len(df2) == 0:
            a, df2 = thsstockinfo.StockInfoThs.getHyAvgSyl(df, ban_kuai)

    df = df2
    #df.loc[:,'sort'] = df['four']/df['市盈率动态']
    #df = df.sort_values(by=['sort'])
    df = df.sort_values(by=['four'], ascending=True)
    return df        

def resort_four_high(df):
    print('four 最高')
    df = df.sort_values(by=['four'], ascending=False)
    df = df.head(30)
    return df

def resort_four_small(df):
    """按four顺序"""
    if 0: df = pd.DataFrame
    print('短线four最低')
    # 剔除负市盈率（负PE在_calc_fours中被设为10000）
    df = df[df['市盈率动态'] < 10000]
    df = df.sort_values(by=['four'])
    df = df.head(30)
    return df
def resort_fourandsyl_small(df):
    print('短线市盈率four综合排序')
    df = df[df['市盈率动态'] <= 200]
    df.loc[:,'sort'] = df['four']/df['市盈率动态']
    df = df.sort_values(by=['sort'])
    #df = df.sort_values(by=['four'])
    df = df.head(30)
    return df
FOUR_MIN_NET_PROFIT_YI = 1.0  # four最低：最低累计净利润门槛（亿元），过滤微利/不赚钱公司


def _parse_net_profit(value):
    """解析概要表“净利润”字段，返回 (净利润数值:亿元, 同比增速%)。

    真实数据形如:
      391.86亿元同比增长12.51%
      -1.12亿元同比下降1502.61%
    """
    s = str(value).strip().replace(',', '')
    if not s or s.lower() in ('nan', 'none', '--'):
        return None, None
    if '亏损' in s:
        return None, None
    amount = None
    m = re.match(r'^([+-]?\d+(?:\.\d+)?)\s*(亿|万)?', s)
    if m is not None:
        try:
            amount = float(m.group(1))
            unit = m.group(2)
            if unit == '万':
                amount = amount / 10000.0
        except Exception:
            amount = None
    growth = None
    mg = re.search(r'增长\s*([+-]?\d+(?:\.\d+)?)\s*%', s)
    if mg is not None:
        try:
            growth = float(mg.group(1))
        except Exception:
            growth = None
    else:
        md = re.search(r'下降\s*([+-]?\d+(?:\.\d+)?)\s*%', s)
        if md is not None:
            try:
                growth = -abs(float(md.group(1)))
            except Exception:
                growth = None
    return amount, growth


def _is_net_profit_growing(value):
    """净利润达到最低盈利门槛且同比增长（严格大于0）才保留。"""
    amount, growth = _parse_net_profit(value)
    if amount is None or amount < FOUR_MIN_NET_PROFIT_YI:
        return False
    if growth is None or growth <= 0:
        return False
    return True


def _is_negative_net_profit(value):
    """判断概要表“净利润”字段是否为负。"""
    amount, _ = _parse_net_profit(value)
    if amount is not None:
        return amount < 0
    return '亏损' in str(value)


def resort_four(df):
    """按four顺序"""
    if 0: df = pd.DataFrame
    print('four最低')
    #过滤掉ST股票
    df = df[df['name'].map(lambda x: str(x).find('ST')<0)]
    #剔除负市盈率（负PE在_calc_fours中被设为10000）
    df = df[df['市盈率动态'] < 10000]
    #只保留赚钱且净利润同比增长的股票
    if '净利润' in df.columns:
        df = df[df['净利润'].map(_is_net_profit_growing)]
    df = df.sort_values(by=['four'])
    #df = df.iloc[20:70]
    df = df.head(30)
    return df
def resort_four_history(df: pd.DataFrame):
    """之前n天里four最低排序"""
    print(resort_four_history.__doc__)
    #过滤掉ST股票
    df = df[df['name'].map(lambda x: str(x).find('ST')<0)]
    #剔除负市盈率（负PE在_calc_fours中被设为10000）
    df = df[df['市盈率动态'] < 10000]
    df = df.sort_values(by=['four_history'])
    df = df.head(30)
    return df        
    
def resort_four_baimagu(df):
    """按four顺序, 白马股"""
    if 0: df = pd.DataFrame
    print('four最低, 白马股')
    df = df[df['概念贴合度排名'].map(lambda x: str(x).find('白马股')>=0)]
    #剔除负市盈率（负PE在_calc_fours中被设为10000）
    df = df[df['市盈率动态'] < 10000]
    df = df.sort_values(by=['four'])
    df = df.head(30)
    return df
def resort_four_lanchou(df):
    """按four顺序, 蓝筹"""
    if 0: df = pd.DataFrame
    print('four最低, 蓝筹')
    df = df[df['财务分析'].map(lambda x: str(x).find('蓝筹')>=0)]
    #剔除负市盈率（负PE在_calc_fours中被设为10000）
    df = df[df['市盈率动态'] < 10000]
    df = df.sort_values(by=['four'])
    df = df.head(30)
    return df
def resort_fourandsyl(df):
    print('市盈率four综合排序')
    df = df[df['市盈率动态'] <= 200]
    df.loc[:,'sort'] = df['four']/df['市盈率动态']
    df = df.sort_values(by=['sort'])
    #df = df.sort_values(by=['four'])
    df = df.head(30)
    return df
def resort_syl(df):
    """只找市盈率低于20的个股"""
    if 0: df = pd.DataFrame
    print('市盈率低于20')
    df = df[df['市盈率动态'] <= 20]
    #屏蔽行业为银行
    df = df[df['所属申万行业'].map(lambda x: not x.find('银行')>=0)]
    #df = df[df['市值(亿)']<200]
    #df = df[df['流通A股'].map(lambda x: agl.get_string_digit(x)<15)]   #小于15亿
    #df.loc[:,'sort'] = df['four']*df['市盈率动态']
    df.loc[:,'sort'] = df['市盈率动态']/df['市值(亿)']
    df = df.sort_values(by=['sort'])
    df = df.head(30)
    return df
def resort_jll(df):
    """找到净利润增长高的个股"""
    print(resort_jll.__doc__)
    def get_jll_zhengzhang(s):
        """得到净利润增长 return: float"""
        s = agl.find_str_use_re('^(.*)增长(.*)%$', s, 1)
        if s!= '':
            return float(s)
        return -1
    df['净利润增长'] = df['净利润'].map(get_jll_zhengzhang)
    df = df.sort_values(by=['净利润增长'], ascending=False)
    df = df.head(30)
    return df

def resort_syl_cyb(df):
    """找到创业板市盈率低的个股"""
    if 0: df = pd.DataFrame
    print('创业板市盈率低于60')
    df = df[df['市盈率动态'] <= 60]
    df = df[df['流通A股'].map(lambda x: agl.get_string_digit(x)<15)]   #小于15亿
    #df.loc[:,'sort'] = df['four']*df['市盈率动态']
    df.loc[:,'sort'] = df['市盈率动态']
    df = df.sort_values(by=['sort'])
    #df = df.head(20)
    return df
def resort_JingZhiCan(df):
    """净资产"""
    if 0: df = pd.DataFrame
    print('净资产收益率高的排序')
    df['净资产收益率'] = df['净资产收益率'].map(lambda x: agl.get_string_digit(x))
    df = df[df['净资产收益率'] >= 20]
    df.loc[:,'sort'] = df['four']/df['市盈率动态']
    df = df.sort_values(by=['sort'])
    df = df.head(20)
    return df
def resort_small(df):
    """市值小于50亿的four最低"""
    print('市值小于50亿的four最低')
    df = df[df['市值(亿)'] < 50]
    df = df[df['市盈率动态'] <= 40]
    df.loc[:,'sort'] = df['four']/df['市盈率动态']
    df = df.sort_values(by=['sort'])
    df = df.head(30)
    return df
def resort_shizhi_big(df):
    """市值大"""
    print('市值大于1500亿的four最低')
    df = df[df['市值(亿)'] > 1500]
    df = df[df['市盈率动态'] <= 20]
    df.loc[:,'sort'] = df['four']/df['市盈率动态']
    df = df.sort_values(by=['sort'])
    df = df.head(30)
    return df
def resort_zero(df):
    """在0附近"""
    print('在0附近的')
    #df = df[abs(df['four'])<0.05]
    df = df[df['four']<0.2]
    df = df[df['four']>0]
    df.loc[:,'sort'] = df['four']/df['市盈率动态']
    df = df.sort_values(by=['sort'])
    df = df.head(30)
    return df
def resort_beta(df):
    print('根据beta小的排序')
    df = df[df['beta'] < 0]
    df = df.sort_values(by=['beta'])
    df = df.head(30)
    return df
def resort_peg(df):
    """peg越小越好"""
    print('根据peg排序, 从小到大')
    # 获取下一年的预测
    #yc_year = 1
    df = df[df['市盈率动态']>7]
    df = df[df['市盈率动态']<30]
    #df = df[df['市值(亿)'] > 200]
    df = df[df['peg']>0]
    df = df.sort_values(by=['peg'])
    df = df.head(30)
    return df
def resort_ChengZhangNenLi(df):
    """财务概况.财务诊断.成长能力"""
    print('成长能力排序')
    
    #详细指标预测
    
    df = df[df['市值(亿)'] < 400]
    df = df[df['市盈率动态'] < 50]
    assert(False)
    #已经没有成长能力这个字段了， 可能是之前同花顺数据下载时删除了一些选项
    df['成长能力'] = df['成长能力'].astype(float)
    df = df.sort_values(by=['成长能力'], ascending=False)
    df = df.head(30)
    return df

def resort_tupo(df):
    """放量突破, 发现一个主赛道"""
    #计算成交量
    
    #four 
    #boll up
    pass
def resort_chip(df:pd.DataFrame):
    """当前价格与筹码的对比， 比如在90%之下"""
    col_name = '价格筹码比值'
    print(col_name)
    if col_name in df.columns:
        df = df[df[col_name] > 0.9]
        col = '净资产收益率'
        df[col] = df[col].map(lambda x: agl.StrToFloat(x))
        df[col] = df[col].astype(float)
        df = df[df[col] > 10]
        df = df.sort_values(by=['four'], ascending=False)
        df = df.head(30)
        return df
    return None

def resort_yc_detail(df):
    """根据预测详细表输出， 已经计算了 后两年的市盈率"""
    print(resort_yc_detail.__doc__)
    ths = thsstockinfo.createThs()
    df_yc = ths.getDf(5)
    cols = ['净利润增长率', '市盈率(动态)']
    # read last two year
    yc_pe = df_yc[cols[-1]][[-1, -2]]
    
    
def resort_yc(df2: pd.DataFrame):
    """根据预测市盈率进行排序,列出板块前三"""
    print('预测市盈率')
    df = copy.deepcopy(df2)
    # get cur year
    year = int(agl.CurYear())
    # 机构预测明细来自F10(不经过mysql)
    df['yc_pe'] = np.nan
    df.index = range(len(df))
    ths = thsstockinfo.createThs()
    
    # loop yc codes
    for i, code in enumerate(df['code']):
        # calc yc_syl
        df_yc = ths.getYcDetail(code)
        if len(df_yc) > 0:
            df_yc = df_yc[df_yc['yc_year'] >= year]
            df_yc = df_yc['jll'][df_yc['jll'] != '-']
            df_yc = df_yc.map(lambda x: agl.StrToFloat(x))
            df_yc = df_yc[df_yc.notna()]
        if len(df_yc):
            yc = df_yc[:5].min()
            shizhi = np.nan
            if '总市值' in df.columns:
                shizhi = agl.StrToFloat(df.iloc[i]['总市值'])
            if pd.isnull(shizhi) or shizhi <= 0:
                guben = df.iloc[i]['总股本']
                guben = guben.replace('股', '')
                guben = agl.StrToFloat(guben)
                df_close = stock.getHisdatDataFrame(code)
                if len(df_close) == 0:
                    try:
                        df_close = mysql.getHisdat(code)
                    except Exception:
                        df_close = pd.DataFrame([])
                if len(df_close) > 0:
                    shizhi = float(df_close.iloc[-1]['c']) * guben
            if not pd.isnull(shizhi) and shizhi > 0:
                pe = stock.PE(shizhi, yc)
                df.loc[i, 'yc_pe'] = pe
        
    # sort df
    df = df[df['yc_pe']>3]
    df = df.sort_values(by=['yc_pe'], ascending=True)
    #df = df.head(30)
    
    # 各板块预测市盈率最低的一只
    records = []
    dict_code_bankuais, dict_bankuai_codes = ths.getBankuais()
    for bankuai, codes in dict_bankuai_codes.items():
        if bankuai == '':
            continue
        df_cur = df[df['code'].map(lambda x: x in codes)]
        if len(df_cur) == 0:
            continue
        row = df_cur.iloc[0].to_dict()
        row['预测市盈率'] = row.pop('yc_pe', np.nan)
        row['板块'] = bankuai
        records.append(row)
    if not records:
        return pd.DataFrame([])
    out = pd.DataFrame(records)
    front = ['板块', 'code', 'name', '预测市盈率']
    cols = front + [c for c in out.columns if c not in front]
    return out[cols].reset_index(drop=True)
    
class findZhuangGu:
    """发现庄股, 一种是成交量放大, 一种是Sword， 中长周期或短周期"""
    @staticmethod    
    def find_zhuanggu(df):
        """通过成交量放大, 连续上攻"""
        print("发现成交量放大, 连续上攻的庄股")
        #思考， 可以使用机器学习来识别成交量放大的心态， 未来可以统一使用机器学习的方式, 少量的人工加增强来判定形态
        #在没有硬件支持的情况下， 先使用传统编程方式

        return df
    @staticmethod
    def find_Sword_Long(df):
        """山峰形态， 振幅排序， 一个相对长的周期,30-60日
        1. 发现山峰Sword
        2. 返回振幅和周期
        """
        print("发现大幅上涨并大幅回落的潜在庄股")
        return df
    @staticmethod
    def find_Sword_Short(df):
        """由于指数压制而回落的上冲个股, 指数需要回落较大， 个股出现短期的振幅较大"""
        print("发现小山峰的潜在个股")
        codes = stock.get_codes()
        from autoxd import myenum
        #codes = stock.get_codes(flag=myenum.randn, n=100)
        df_result = pd.DataFrame([])
        for code in codes:
            df_hisdat = stock.getHisdatDataFrame(code)
            #去除新股
            if len(df_hisdat) < 60:
                continue
            #去除停牌
            cur_day = agl.CurDay()
            last_day = str(df_hisdat.index[-1]).split(' ')[0]
            if agl.DateDec(cur_day, last_day) > 10:
                continue
            opens, hights, lows, closes = df_hisdat['o'],df_hisdat['h'], df_hisdat['l'], df_hisdat['c']
            #振幅计算
            d = 5
            opens, hights, lows, closes = opens[-d:], hights[-d:], lows[-d:], closes[-d:]
            m = np.max(hights)
            n = np.min(lows)
            z = (m-n)/closes[-1]	    
            #open和close小于zhengfu的50%
            #open和close差价小于2%
            if z<0.2 and opens[0] < m - z*0.5*m and closes[-1]< m-z*.5*m and opens[0] - closes[-1]<closes[-1]*0.02:
                df_result = agl.df_concat(df_result, [code, z])
        #df_result = df_result.sort_values(by=1, ascending=False)
        #print df_result
        df_result.columns = ['code', '5日振幅']
        df = pd.merge(df, df_result)
        df = df.sort_values(by='5日振幅', ascending=False)
        df = df.head(30)
        return df
def run_all_fn():
    global i
    p = policy.WatchFours(is_show_in_webbrowser=True, four_history_day=30)
    p.setDays([1, 5, 10, 20])

    #p.outputUseJbm(resort_ChengZhangNenLi)  #成长能力
    #return
    #p.output(resort_jll)
    #return

    #p.output(resort_four_small)
    #p.output(resort_fourandsyl_small)
    #return

    #for i in range(len(bankuais)):
        #p.output(resort_bankuai)
    #p.output(resort_small)
    #p.output(resort_syl)

    p.setDays( [1, 5,10,20,60])
    p.output(resort_four)
    # 不处理三季报预增
    #p.output_table(lambda: resort_yc(p.ths.getDf(0)), title='预测市盈率', with_images=True)
    #p.output(resort_fourandsyl)
    #p.output(resort_four_history)
    
    #p.output(resort_peg)

    #p.output(resort_four_baimagu)
    #p.output(resort_four_lanchou)
    #p.output(resort_shizhi_big)
    #p.output(resort_small)

    #p.output(resort_four_high)
    #p.output(resort_JingZhiCan)
    #p.output(resort_zero)
    #p.output(resort_beta)
    #p.output(resort_syl)
    #p.output(resort_chip)
    #p.output(findZhuangGu.find_Sword_Short)
    #p.output(resort_small)
    
    #for i in range(len(bankuais)):
        #p.output(resort_bankuai)

    #p.setJustCYB()
    #p.output(resort_syl_cyb)
    #p.output(resort_four, title='创业板four最低')

class mytest(unittest.TestCase):
    def _testBankuai(self):
        global i
        p = policy.WatchFours()
        for i in range(len(bankuais)):
            p.output(resort_bankuai)
    def _test_Four(self):
        policy.WatchFours().output(resort_four)
    def _testJll(self):
        policy.WatchFours().output(resort_small)
    def _test_ths_web_export(self):
        predict_curday_zhangting()
    def _test_run_one_bankuai(self):
        global i
        p = policy.WatchFours()
        p.setDays( [1, 5,10,20,60])
        for i in range(len(bankuais)):
            p.output(resort_bankuai)	
    def _test_CYB(self):
        p = policy.WatchFours()
        p.setDays( [1, 5,10,20,60])
        p.setJustCYB()	
        p.output(resort_four, title='创业板four最低')
    def _test_bankuai(self):
        p = policy.WatchFours()
        p.setDays( [1, 5,10,20,60])
        p.output(resort_bankuai)
    def _test_findZhuangGu_find_Sword_Short(self):
        findZhuangGu.find_Sword_Short(None)
    def test_yc_syl(self):
        df = thsstockinfo.createThs().getDf(0)
        df = resort_yc(df)
        print(df)

        
def main(args):
    #更新本地日线快照
    #stock.dump_hisdat_snapshot()
    #bankuai_zhishu.calc()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")	    
        run_all_fn()

def run_zhidingyi():
    """只跑自定义"""
    global i
    global bankuais
    bankuais = ['自选股']
    bankuais = ['储能']
    p = policy.WatchFours(is_show_in_webbrowser=True)#因为输出目录和publish的默认目录已经不一致
    for i in range(len(bankuais)):
        p.output(resort_bankuai)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('-c','--custom', type=int, default=0)  # just handle custom
    args = parser.parse_args()
    if args.custom == 0:
        args = sys.argv[1:]
        main(args)
    else:
        run_zhidingyi()
