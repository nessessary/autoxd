# Redis 去依赖重构方案

## 1. 目标

- 去掉 `autoxd` 和 `panhou` 对 Redis 的运行时依赖
- 保持盘后流程、多进程、four 计算、预测市盈率、图表输出不变
- 不因为去掉 Redis 而明显降低性能
- `stock.LiveData` 已废弃，直接删除；`live/` 目录自己从 TDX 获取行情

## 2. 当前 Redis 使用盘点

| 模块 | 位置/函数 | 当前用途 | 类型 | 处理方式 |
|---|---|---|---|---|
| `myredis.py` | 全局 | 连接、set/get obj/bin、过期时间 | 基础设施 | 全部迁移后删除 |
| `MultiSubProcess.py` | `Run/Reduce/_Clear` | 任务表 `multi`、结果 `multi_<i>` | 进程间通信 | temp 文件 + subprocess |
| `MultiSubProcess_exec.py` | `main` | 子进程取任务、写结果 | 进程间通信 | 读/写临时文件 |
| `stock.py` | `get_bankuais` / `get_bankuai_codes` / `get_bankuai_avg_syl` | THS 表缓存 | 缓存 | 直接调 `createThs()`，或进程内 dict |
| `stock.py` | `getHisdatDataFrameFromRedis` | 日线、板块指数读取 | 共享数据 | 本地快照 + 进程内缓存 |
| `stock.py` | `getFiveFromRedis` | 5 分钟数据 | 共享数据 | 本地文件/MySQL，若已不用则删除 |
| `stock.py` | `FenshiCodeCache` / `getFenshiDfUseRedis` | 分时缓存 | 缓存 | 本地缓存或删除 |
| `stock.py` | `LiveData` | 实时行情二进制 key | 外部实时数据 | 删除（`live/` 自己处理 TDX） |
| `stock.py` | `DumpToRedis` | 批量写日线到 Redis | 共享数据 | 删除，改成生成本地快照 |
| `stock.py` | `calc_bankuai_zhishu` 内 `myredis.get_obj` | 计算板块指数时读日线 | 共享数据 | 改成调用方传数据/loader |
| `panhou/bankuai_zhishu.py` | `DumpToRedis` | 日线写入 Redis | 共享数据 | 本地日线快照 |
| `panhou/bankuai_zhishu.py` | `DumpBuankaiInfo` / `enum.bankuai_dict` | 板块映射写入 Redis | 共享数据 | 本地文件/参数传给 worker |
| `panhou/bankuai_zhishu.py` | `calc` | 读日线和板块映射，结果写 Redis | 共享数据/结果 | worker 返回结果，父进程本地保存 |
| `panhou/policy_fouravg_func.py` | `key="calcfours"` | 当天 four 结果缓存 | 缓存 | 本地 pickle 文件 |
| `panhou/policy_fouravg_func.py` | `enum.gaiyao_key` | 多进程 worker 共享概要表 | 进程间共享 | 写入 `slice_dir/gaiyao.pkl` |
| `panhou/policy_fouravg_func.py` | `getHisdatDataFrameFromRedis` | 日线/板块读取 | 共享数据 | 新的本地数据 provider |
| `panhou/thsstockinfo.py` | `THS` 类 `KEY_THS_*` | THS 表缓存 | 缓存 | 无调用则删除，否则进程内缓存 |
| `panhou/thsstockinfo.py` | beta 计算中的 `getHisdatDataFrameFromRedis` | 日线读取 | 共享数据 | 新的本地数据 provider |
| `panhou/gen_stock_pinyin.py` | `pyjx` / `gen_stockpin_*` | 拼音抓取进度和缓存 | 断点缓存 | 本地 json/pickle，或去掉断点 |
| `panhou/after_hours_hisdat.py` | `gen_keyname` 进度 | 5 分钟下载断点 | 断点缓存 | 本地文件（当前默认流程未启用） |
| `panhou/grabThsWebStockInfo.py` | `ReDownloadAllDatas` 的 `delKeys('stock.')` | 清理 F10 缓存 | 缓存清理 | 删除 |
| `agl.py` | `combin_cur_dir` | 给 MultiSubProcess 子进程传根目录 | 进程间通信 | 删除，子进程直接拿路径/cwd |
| `agl.py` | `PostTask` | 调用频率时间戳 | 缓存 | 本地内存/文件，当前无调用可删除 |
| `sign_observation.py` | `_getFunctionArgs` | 解析信号参数缓存 | 缓存 | 默认 `is_allow=False`，改 dict 或删除 Redis |
| `strategy/*.py` | `myredis.createRedis()` | 判断是否多进程 | 判断 | 删除判断，固定多进程 |
| `run_panhou.bat` | start/stop | 启停 Redis | 运维 | 删除 Redis 启停 |

## 3. 总体设计

Redis 目前实际承担三件事：

1. 缓存预计算数据（日线、THS 表、板块指数、calcfours）
2. 多进程/多步骤共享数据
3. 父进程和子进程之间传递任务与结果

对应替换为：

1. **本地快照文件**：父进程一次性从 MySQL/数据源生成，worker 和报告读文件
2. **进程内缓存**：同一进程内用 dict/`lru_cache` 避免重复读取
3. **本地临时文件**：`MultiSubProcess` 的任务和结果通过 tempfile + pickle 传递

### 3.1 本地缓存目录

建议放在 panhou 已被 gitignore 的 `datas/` 下：

```text
autoxd/panhou/datas/cache/
    hisdat/
        2026-12-15/<code>.pkl        # 前复权日线快照
        latest/...                   # 可选：最新一份
    bankuai/
        2026-12-15/<bankuai>.pkl     # 板块指数序列
    meta/
        2026-12-15_bankuai_dict.pkl  # 板块映射（codes + ltgbs）
    calcfours/
        2026-12-15.pkl               # 当天 four 结果（可选）
    pinyin_progress.json             # pinyin 断点
    ths_slices_<pid>/                # 计算过程中的临时切片
```

说明：

- 按日期分目录，避免跨天脏数据
- 运行结束只清理 `ths_slices_<pid>` 等临时目录，日期快照可保留
- 提供清理旧日期缓存的简单函数/手动清理即可

### 3.2 日线数据 provider

保留原有前复权语义。现在 Redis 里的日线来自：

```python
df = stock.getHisdatDf(code, method='mysql')
# getHisdatDf 默认 is_fuquan=True，会做前复权
```

不能改成直接 `mysql.getHisdat(code)`，否则是未复权数据。

新增本地 provider，例如：

```python
# stock.py
_hisdat_cache = {}

def getHisdatDataFrame(code, start_day='', end_day=''):
    """本地快照优先，其次 MySQL(getHisdatDf + 复权)，进程内缓存"""
    ...
```

数据来源解析顺序：

1. 当天本地快照 `datas/cache/hisdat/<date>/<code>.pkl`
2. 如果 `code` 是板块名：读 `datas/cache/bankuai/<date>/<bankuai>.pkl`
3. 否则 MySQL：`getHisdatDf(code, method='mysql')`，写入进程内缓存（可选写快照）
4. 取不到返回空 DataFrame

```python
def dump_hisdat_snapshot(codes, day=None):
    """一次性生成当天日线快照，替代 bankuai_zhishu.DumpToRedis"""
    ...
```

盘中/实时分时不放入这个 provider；`LiveData` 删除。

迁移期可以保留：

```python
getHisdatDataFrameFromRedis = getHisdatDataFrame  # 临时兼容别名
```

等所有调用方改完后删除旧名字。

### 3.3 MultiSubProcess

API 保持不变：

```python
MultiSubProcess().Map(cpus, fname, fn, *args)
.Run()
.Reduce()

MultiSubProcess.run_fn(fn, args, mod, cpu_num)
```

内部改成：

```text
Map
  -> 保持 pp_func_param 切分逻辑，生成 pd_task

Run
  -> tempfile.mkdtemp(prefix='autoxd_multi_')
  -> 每个任务写 task_<row>.pkl:
       (task_id, row_index, fname, fn_name, arg)
  -> subprocess.Popen([
         sys.executable,
         MultiSubProcess_exec.py,
         task_pkl,
         result_pkl,
     ])
  -> 等待所有子进程

MultiSubProcess_exec.py
  -> 读 task_pkl
  -> sys.path.insert(0, os.path.dirname(fname))
  -> importlib 按 fname 动态加载模块
  -> result = getattr(mod, fn_name)(arg)
  -> 成功写 result_pkl；异常写 error_pkl（含 traceback）并返回非 0

Reduce
  -> 检查 returncode/error_pkl
  -> 读 result_pkl，按 task_id 合并 DataFrame

_Clear
  -> shutil.rmtree(temp_dir, ignore_errors=True)
```

细节：

- Windows 用 `subprocess.Popen([...])` 列表形式，避免路径空格问题
- `__del__` 只做尽力清理，加 `try/except`，避免解释器退出报错
- `backtest_policy.MultiProcessRun` 只 `Run()` 不 `Reduce()`，需要时显式清理临时目录
- 去掉 `MultiSubProcess` 自测里通过 Redis 传 DataFrame 的 `test3/run_test3`，改成临时文件或参数传递

### 3.4 `panhou/bankuai_zhishu.py`

改造点：

1. `DumpToRedis()` 改为生成本地快照：

```text
dump_to_cache()
  -> 对每只 code 调 getHisdatDf(code, method='mysql')
  -> 写 datas/cache/hisdat/<date>/<code>.pkl
  -> DumpBuankaiInfo() 结果写 datas/cache/meta/<date>_bankuai_dict.pkl
```

2. `calc(bankuais)`：
   - 参数里带本次 worker 负责的 `bankuais` 切片和板块映射文件路径
   - 日线从本地快照读（通过新 provider 或直接读文件）
   - 不再 `myredis.set_obj(bankuai, series)`
   - 返回每个板块的 `{bankuai: series}`，或者返回 DataFrame 结果
   - 父进程 Reduce 后写入 `datas/cache/bankuai/<date>/<bankuai>.pkl`，需要的话再写 MySQL

3. `run_calc`：
   - 删除 `myredis.createRedis()` 检查
   - `cpu_num` 不再依赖 `myredis.is_enabled()`
   - 调用新的本地 dump 和 worker

4. `stock.calc_bankuai_zhishu`：
   - 不再直接 `myredis.get_obj(code)`
   - 接受 `hisdat_loader` 或预加载日线字典作为参数

### 3.5 `panhou/policy_fouravg_func.py`

1. `calcfours` 缓存：

```text
key="calcfours" -> datas/cache/calcfours/<date>.pkl
```

保留“当天已有结果直接使用”的逻辑，但改成读写本地 pickle 文件。

2. `enum.gaiyao_key`：

现在多进程 `_calc_fours` 通过 Redis 读整张概要表，再按 index 切片。改为：

- `WatchFours._calcFours` 在生成 `slice_dir` 时同时写入：
  - 每只股票的 THS 切片（已有）
  - `slice_dir/gaiyao.pkl`（worker 需要的那部分概要行，或按 index 对应的完整行）
- `_calc_fours` 从 `slice_dir` 读，不再读 Redis

3. 所有 `stock.getHisdatDataFrameFromRedis` 改为新的 `stock.getHisdatDataFrame`。

4. `WatchFours.__init__` 删除 Redis 连接检查。

### 3.6 `panhou/thsstockinfo.py`

- `THS` 类（`KEY_THS_GAIYAO/KEY_JLL/KEY_YEAR`）先确认无调用后删除
- beta 计算里的 `getHisdatDataFrameFromRedis` 改为新 provider
- `createThs()`/`StockInfoThs` 继续使用 `huge_dict`，不依赖 Redis

### 3.7 其它调用方

- `test_four_avg.py`、`ui.py`、`stock.py` 内部 `getHisdatDataFrameFromRedis` 全部替换
- `gen_stock_pinyin.py`：缓存/完成标记改成本地 json/pickle；仍保留“无缓存直接跑完”能力
- `after_hours_hisdat.py`：5 分钟下载进度改成本地文件；当前默认未启用
- `grabThsWebStockInfo.py`：删除 `myredis.delKeys('stock.')`
- `strategy/*.py`：删除 `if myredis.createRedis() is None: cpu_num=1`，统一走新 MultiSubProcess
- `agl.combin_cur_dir`：新 MultiSubProcess 子进程不需要 Redis 取目录，删除或改为直接计算
- `agl.PostTask`：改本地时间记录或删除
- `sign_observation.py`：有需要就改成本地 dict，不需要缓存则删 Redis 部分

### 3.8 最终清理

- 删除 `autoxd/myredis.py`
- `run_panhou.bat` 去掉 Redis 启停和等待逻辑
- `guid.txt` 去掉 Redis 说明
- `requirements.txt` 去掉 redis 依赖（如果存在）
- 确认全库 `grep -R myredis`、`redis.Redis` 无残留

## 4. 性能和正确性注意事项

### 性能

- 不要改成每只股票每次直接查 MySQL
- 用“按日期本地快照 + 进程内 dict 缓存”
- 本地文件由 OS 页缓存承载，读取成本主要仍是 `pickle.loads`，与 Redis 读取同量级
- Redis 的单线程响应、额外内存副本、TCP 往返去掉后，多进程并发读本地文件通常不会更慢
- 如果 5000 个小文件开销明显，可以把日线快照改成按批打包的 pickle/parquet/hdf5，或者在父进程读入共享内存

### 正确性

- 日线必须保持前复权语义，使用 `getHisdatDf(code, method='mysql')`，不要直接用 `mysql.getHisdat`
- 板块指数不是 MySQL 数据，必须通过 `bankuai_zhishu` 结果本地存储
- 当天缓存（`calcfours`、日线快照、板块指数）要有日期隔离，避免跨天复用
- `MultiSubProcess` 子进程仍按 `fname` 动态加载模块，注意 `sys.path` 加上模块所在目录（当前平铺 import panhou 模块的做法）
- 临时目录在正常结束、异常结束、对象析构时都要清理

### 已确认删除的内容

- `stock.LiveData` 及 `_test_livedata`、`getFiveHisdatDf(method='live')`
- `DataSources.datafrom.livedata` 相关默认值改为新的本地/MySQL provider
- `backtest_policy.test_strategy` 默认 `datasource_mode` 不再指向 `livedata`

## 5. 实施顺序

1. `MultiSubProcess.py` / `MultiSubProcess_exec.py` 去 Redis，改临时文件
2. `stock.py` 新增 `getHisdatDataFrame`、本地快照、进程内缓存；删除 `LiveData`
3. `bankuai_zhishu.py` 去 Redis，结果落本地
4. `policy_fouravg_func.py` 去 Redis，日线/概要表走本地切片
5. `thsstockinfo.py`、`test_four_avg.py`、`ui.py` 替换数据读取
6. `gen_stock_pinyin.py`、`after_hours_hisdat.py`、`grabThsWebStockInfo.py`、策略、`agl.py`、`sign_observation.py` 清理
7. 删除 `myredis.py`、更新 `run_panhou.bat` / `guid.txt` / `requirements.txt`

## 6. 验证计划

- 全库搜索 `myredis`、`redis` 无运行时代码引用
- 不启动 Redis 跑通：
  - `bankuai_zhishu.py`
  - `test_four_avg.py`
  - `MultiSubProcess` 自测
  - 多进程 four 计算
- 与改造前对比：
  - 板块指数序列
  - four 计算结果
  - 预测市盈率结果
  - 图表输出
- 性能对比：记录 dump、four、报告各阶段耗时，确认无 Per-Code MySQL 退化
- 异常场景：
  - 子进程异常退出时父进程能报错
  - 中断后临时目录可清理
  - 跨天缓存不串用
