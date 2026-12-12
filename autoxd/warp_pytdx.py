#coding:utf8

"""pytdx test
通达信网络在8：45-9：05可能访问不了
"""
from pytdx.hq import TdxHq_API as tdx
from pytdx.base_socket_client import HqHeartBeatThread
from autoxd.pinyin import stock_pinyin3 as jx
import pandas as pd
import time
from autoxd import stock

g_api = None
# 上次连接成功的服务器, 重连时优先尝试
g_host_addr = None

# 可用的公共行情服务器列表 (来源: pytdx.config.hosts.hq_hosts, 2026-09-10验证可用)
HQ_HOSTS = [
    ('59.36.5.11', 7709),
    ('117.34.114.13', 7709),
    ('117.34.114.14', 7709),
    ('117.34.114.15', 7709),
    ('117.34.114.16', 7709),
    ('117.34.114.17', 7709),
    ('117.34.114.18', 7709),
    ('117.34.114.20', 7709),
    ('117.34.114.27', 7709),
]

# 心跳保活: 午休等服务端空闲较久时会断开连接, 心跳包(默认10秒)可避免
HEARTBEAT = True

class _DaemonHeartBeatThread(HqHeartBeatThread):
    """pytdx心跳线程设为daemon, 否则它一直在wait, 进程退出时会挂住"""
    def __init__(self, *args, **kwargs):
        super(_DaemonHeartBeatThread, self).__init__(*args, **kwargs)
        self.daemon = True

# connect()里用的是base_socket_client模块内的这个名字
import pytdx.base_socket_client as _base_socket_client
_base_socket_client.HqHeartBeatThread = _DaemonHeartBeatThread

def _connect(host_addr, time_out=5):
    """连接指定服务器 return: api 或 None"""
    ip, port = host_addr
    api = tdx(heartbeat=HEARTBEAT)
    try:
        if api.connect(ip, port, time_out=time_out):
            return api
    except Exception:
        pass
    try:
        api.disconnect()
    except Exception:
        pass
    return None

def _find_working_host(hosts, test_code='603063', timeout=5):
    """从候选服务器中挑一个能返回有效日线数据的"""
    market = stock.IsShangHai(test_code)
    for ip, port in hosts:
        api = None
        try:
            api = tdx()
            if not api.connect(ip, port, time_out=timeout):
                continue
            data = api.get_security_bars(category=9, market=market,
                                         code=test_code, start=0, count=10)
            if data:
                return ip, port
        except Exception:
            continue
        finally:
            if api is not None:
                try:
                    api.disconnect()
                except Exception:
                    pass
    return None

def reset():
    """断开当前连接, 下次 create() 会重连(优先上次可用的服务器)
    服务端在午休/网络抖动后会断开连接, 继续复用旧api只会一直失败"""
    global g_api
    if g_api is not None:
        try:
            g_api.disconnect()
        except Exception:
            pass
        g_api = None

def create():
    """拿到可用的行情api, 断线时自动重连 return: api"""
    global g_api, g_host_addr
    if g_api is not None:
        return g_api
    # 先重连上次可用的服务器, 不行再重新搜索
    if g_host_addr is not None:
        g_api = _connect(g_host_addr)
        if g_api is not None:
            return g_api
        g_host_addr = None
    g_host_addr = _find_working_host(HQ_HOSTS)
    if g_host_addr is None:
        raise ConnectionError("no available tdx hq host")
    g_api = _connect(g_host_addr)
    if g_api is None:
        g_host_addr = None
        raise ConnectionError("connect tdx hq host failed")
    return g_api

def _bars(api, name, **kw):
    """调用K线接口, 异常返回None"""
    if api is None:
        return None
    try:
        return getattr(api, name)(**kw)
    except Exception:
        return None

def _valid_df(api, data):
    """原始数据转df, 无效返回None"""
    if not data:
        return None
    try:
        df = api.to_df(data)
    except Exception:
        return None
    if not DataIsValid(df):
        return None
    return df

def getFive(code, count=800):
    """return: df"""
    market = stock.IsShangHai(code)
    df = None
    for i in range(3):
        try:
            api = create()
        except ConnectionError:
            api = None
        data = _bars(api, 'get_security_bars', category=0, market=market,
                     code=code, start=0, count=count)
        if data == []:
            # 服务端明确返回空(新股/退市等), 重试无意义
            return pd.DataFrame([])
        df = _valid_df(api, data)
        if df is not None:
            break
        # 多见于午休/断网后连接已失效: 断开重连再试
        reset()
        time.sleep(2)
    if df is None:
        print("tdx get data failed")
        raise ValueError("tdx data error")
    if len(df) == 0:
        return pd.DataFrame([])
    idx = pd.DatetimeIndex(df['datetime'])
    df = df[['open','close', 'high','low','vol']]
    df.columns = list('ochlv')
    df.index = idx
    return df

def DataIsValid(df:pd.DataFrame):
    if df.shape == (1,1) and df.iloc[0][0] is None:
        return False
    return True

def getHisdat(code):
    market = stock.IsShangHai(code)
    #指数必须用get_index_bars, get_security_bars对指数返回损坏数据
    is_index = code[:3] == '399' or code == '999999'
    # 支持 sh/sz 前缀(大盘列表里是 sh000688), 带前缀的均按指数处理
    if code[:2] in ('sh', 'sz'):
        market = 1 if code[:2] == 'sh' else 0
        code = code[2:]
        is_index = True

    name = 'get_index_bars' if is_index else 'get_security_bars'
    df = None
    for i in range(3):
        try:
            api = create()
        except ConnectionError:
            api = None
        data = _bars(api, name, category=9, market=market, code=code,
                     start=0, count=800)
        if data == []:
            # 服务端明确返回空(停牌/退市等), 重试无意义
            return pd.DataFrame([])
        df = _valid_df(api, data)
        if df is not None and 'open' in df.columns:
            break
        # 午休/断网后连接已失效: 断开重连再试
        reset()
        time.sleep(2)

    if df is None or 'open' not in df.columns:
        raise ValueError("tdx data error")
    df.index = pd.DatetimeIndex(df['datetime'])
    df = df[['open','close', 'high','low', 'vol']]
    df.columns = list('ochlv')
    return df

    
def test():
    print(getFive(jx.HWDQ禾望电气))
    
if __name__ == "__main__":
    
    test()
