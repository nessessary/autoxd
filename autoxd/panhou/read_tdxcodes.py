#coding:utf8
import pandas as pd
import time, os, shutil
from pprint import pprint

PANHOU_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.abspath(os.path.join(PANHOU_DIR, '..', 'datas'))
os.makedirs(DATA_DIR, exist_ok=True)

class enum:
    # tdx导出, use cur day replace 
    import_fname = r'I:\MyApp\zd_zxjtzq\T0002\export\全部Ａ股%s.txt'
    import_fname2 = r'I:\MyApp\zd_zxjtzq\T0002\export\沪港通%s.txt'
    exprot_fname = os.path.join(DATA_DIR, 'tdx_codes.csv')
    exprot_fname2 = os.path.join(DATA_DIR, 'tdx_gan_codes.csv')
def load_tdx_codes():
    fname, fname2 = getTxtFnames()
    df = pd.read_csv(fname, sep='\t', encoding='gbk')
    df = df[:-3][df.columns[:2]]
    df2 = pd.read_csv(fname2, sep='\t', encoding='gbk')
    df2 = df2[:-1][df2.columns[:2]]
    #df = pd.concat([df, df2])
    return df, df2
    
def getTxtFnames():
    """ 得到当前目录最新文件
    return: list
    """
    dir_path = os.path.dirname(enum.import_fname)
    #获取目录的文件名列表， 降序
    files = os.listdir(dir_path)
    files:list
    files.sort(reverse=True)
    #需要同时有沪港通和沪深A股
    keys = ['港股通', '全部Ａ股']
    file_names = []
    for key in keys:
        sub_files = list(filter(lambda x: x.find(key)>=0, files))
        fname = os.path.join(dir_path , sub_files[0])
        file_names.append(fname)
    return file_names
    
def convert_data():
    df, df2 = load_tdx_codes()
    if len(df)>0:
        fname = enum.exprot_fname2
        df.to_csv(fname, line_terminator='\n')
    if len(df2)>0:
        fname = enum.exprot_fname
        df2.to_csv(fname, line_terminator='\n')

def get_codes():
    df = pd.read_csv(enum.exprot_fname,index_col=0, dtype=str)
    return df[df.columns[0]].values

def get_name(code):
    df = pd.read_csv(enum.exprot_fname,index_col=0, dtype=str)
    try:
        name = df[df[df.columns[0]] == code][df.columns[-1]].values[0]
        return name
    except:
        return '新股'
    
if __name__== "__main__":
    #pprint(getTxtFname())
    convert_data()
    
    #print(get_codes())
    #print(get_name('000001'))
    