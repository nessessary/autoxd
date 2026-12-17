# MySQL 迁移到 SQLite 方案

## 1. 目标与范围

目标：

- 去掉 MySQL 服务和 `MySQLdb` 依赖
- 改用 Python 标准库 `sqlite3`，数据落在一个本地 SQLite 文件
- 盘后流程、基金数据抓取继续正常工作
- 不再维护除日 K 和基金以外的数据

保留的表：

```text
kline              日 K 线
fund               基金持仓明细
fund_fetch_log     基金抓取进度
```

明确废弃、不再迁移的表/功能：

```text
kline5min          5 分钟 K 线（5 分钟行情改走 TDX 直连，不入库）
yc                 盈利预测（已改为 huge_dict 预测明细）
tc / tc_*          实盘交易记录
gupiao             股票基础表（不再用）
fenshi             分时数据
fenshi_yunshuan
kline30 / kline_fuquan
ths_bankuai
zljk
```

明确删除的脚本：

```text
autoxd/panhou/fix_bad_close.py     日线修复脚本，删除
autoxd/panhou/scan_bad_close.py    日线扫描脚本，删除
```

说明：

- `live/` 目录自己从 TDX 取实时行情，不依赖数据库
- 5 分钟行情统一使用 TDX 直连数据（`stock.getFiveHisdatDf(..., method='tdx')` / `warp_pytdx`）
- 所有走 `mysql.getFiveHisdat` 的数据库 5 分钟分支删除，不迁移 `kline5min`
- 历史日线 K、基金数据必须迁移到 SQLite，迁移完成并校验后再切换

## 2. 现状

### 2.1 连接方式

`autoxd/mysql.py` 当前：

```python
MySQLdb.connect(host='localhost', user='root',
                passwd='gochina', db='stock', charset='gb2312')
```

基金连接使用 `charset='utf8mb4'`。

这些硬编码配置在迁移后全部去掉。

### 2.2 当前使用到 MySQL 的代码

| 文件 | 用途 |
|---|---|
| `autoxd/mysql.py` | 全部数据库访问封装 |
| `autoxd/stock.py` | `getHisdatDf(method='mysql')`、`getKlineLastDay()`、`DataSources` |
| `autoxd/panhou/after_hours_hisdat.py` | 日线增量入 `kline` |
| `autoxd/panhou/test_four_avg.py` | 预测市盈率里价格兜底 `mysql.getHisdat` |
| `autoxd/panhou/thsstockinfo.py` | 个别地方 `mysql.createStockDb()` |
| `autoxd/panhou/bankuai_zhishu.py` | 老 `save/load` 的 `ths_bankuai`（废弃） |
| `autoxd/panhou/fix_bad_close.py` | 日线修复脚本，直接删除 |
| `autoxd/panhou/scan_bad_close.py` | 日线扫描脚本，直接删除 |
| `autoxd/kline_backfill.py` | 用 MySQL 对比/补齐 baostock 日线（保留则改 SQLite，否则删除） |
| `grabFund/` | 使用 `putFundRows` / `putFundFetchLog` 等基金接口 |

### 2.3 当前需要保留的 mysql.py 函数

日线：

```text
createStockDb
getHisdat
putHisdat
putHisdatRow
putHisdatRows
getLastHisdatDay
get_codes
getCurrentPrice
```

基金：

```text
createFundDb
putFundRows
putFundRow
getFund
getFundCodes
createFundFetchLog
getFetchedCodes
putFundFetchLog
putFundFetchLogs
```

其它兼容：

```text
check_mysql   -> 改名为 check_db 或保留兼容名
StockMysql    -> 保留类名作为 SQLite 包装
```

### 2.4 可以删除的 mysql.py 内容

```text
getFiveHisdat / putFiveHisdat / putFiveHisdatRow
TblYc
Tc
getGuPiaoList / getOneGupiao / getGupiaoInfo
getKline30 / getFuQuanKline / getFenshi
DeleteSomeCodes / DeleteFenshi
gupiao / fenshi / kline30 / kline_fuquan / yc / tc / ths_bankuai 相关 SQL
```

## 3. SQLite 设计

### 3.1 数据库文件位置

建议默认：

```text
autoxd/panhou/datas/stock.db
```

可通过环境变量覆盖：

```text
AUTOXD_STOCK_DB
```

注意：

- `panhou/datas` 已在 `.gitignore` 中，不会进 git
- 用 `os.path.dirname(__file__)` 计算默认路径，避免依赖当前工作目录
- 备份时整体复制 `stock.db`（WAL 模式下需先 checkpoint 或停止写入）

### 3.2 表结构

```sql
CREATE TABLE IF NOT EXISTS kline (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_code TEXT NOT NULL,
    kline_time TEXT NOT NULL,          -- 'YYYY-MM-DD'
    kline_open REAL,
    kline_high REAL,
    kline_low REAL,
    kline_close REAL,
    kline_volume REAL,
    kline_amount REAL,
    UNIQUE(stock_code, kline_time)
);

CREATE INDEX IF NOT EXISTS idx_kline_time ON kline(kline_time);
```

```sql
CREATE TABLE IF NOT EXISTS fund (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL,
    code_name TEXT,
    report_date TEXT NOT NULL,         -- 'YYYY-MM-DD'
    ranking INTEGER,
    stock_symbol TEXT,
    stock_name TEXT,
    ratio REAL,
    stock_num REAL,
    market_value REAL,
    UNIQUE(code, report_date, ranking)
);
```

```sql
CREATE TABLE IF NOT EXISTS fund_fetch_log (
    code TEXT NOT NULL,
    period TEXT NOT NULL,              -- 'YYYY-MM-DD'
    status INTEGER NOT NULL,
    rows_cnt INTEGER NOT NULL DEFAULT 0,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (code, period)
);

CREATE INDEX IF NOT EXISTS idx_fund_period_status
    ON fund_fetch_log(period, status);
```

### 3.3 连接 PRAGMA

每个连接打开后执行：

```sql
PRAGMA journal_mode = WAL;
PRAGMA busy_timeout = 5000;
PRAGMA synchronous = NORMAL;
```

可选迁移完成后执行一次：

```sql
ANALYZE;
```

说明：

- WAL 支持多读单写
- `after_hours_hisdat.py` 是单进程顺序写
- 不要多个进程同时写同一个 SQLite 文件
- `createStockDb()` / `createFundDb()` 继续使用 thread-local 连接

## 4. `mysql.py` 适配层改造

### 4.1 原则

保留现有函数名和外部行为，内部从 `MySQLdb` 换成 `sqlite3`，这样调用方基本不用改。

```python
import sqlite3

DB_PATH = os.environ.get('AUTOXD_STOCK_DB') or default_db_path

def connect():
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    conn.execute('PRAGMA journal_mode=WAL')
    conn.execute('PRAGMA busy_timeout=5000')
    conn.execute('PRAGMA synchronous=NORMAL')
    return conn
```

`StockMysql` 保留为连接包装：

```python
class StockMysql:
    def __init__(self, charset='utf-8'):
        self.conn = connect()
        self.cursor = self.conn.cursor()

    def ExecSql(self, sql):
        s = sql.strip().lower()
        if s == 'commit':
            self.conn.commit()
            return None
        if s == 'rollback':
            self.conn.rollback()
            return None
        self.cursor.execute(sql)
        return self.cursor.fetchall()
```

### 4.2 参数占位符

SQLite 使用 `?`：

```python
db.cursor.execute(
    "select max(kline_time) from kline where stock_code=?",
    (code,))
```

当前 `mysql.py` 里 `%s` 占位符都要改。

### 4.3 日线函数

`getHisdat`：

```python
def getHisdat(code, start_day='', end_day=''):
    con = connect()
    sql = (
        "select kline_time, kline_open, kline_high, kline_low, "
        "kline_close, kline_volume from kline where stock_code=?"
    )
    params = [code]
    if start_day:
        sql += " and kline_time>=?"
        params.append(start_day)
    if end_day:
        sql += " and kline_time<=?"
        params.append(end_day)
    d = pd.read_sql_query(sql, con, params=params)
    con.close()
    if len(d) == 0:
        return pd.DataFrame(columns=list('ohlcv'))
    d.index = pd.DatetimeIndex(d.pop('kline_time'))
    d = d.rename(columns={
        'kline_open': 'o', 'kline_high': 'h',
        'kline_low': 'l', 'kline_close': 'c',
        'kline_volume': 'v',
    })
    return d[list('ohlcv')].astype(float).sort_index()
```

`putHisdatRows`：

```python
sql = (
    "insert into kline "
    "(stock_code,kline_time,kline_open,kline_high,kline_low,"
    "kline_close,kline_volume) "
    "values (?,?,?,?,?,?,?)"
)
db.cursor.executemany(sql, rows)
db.conn.commit()
```

`putHisdat` 如果保留，用 `df.to_sql(..., con=db.conn, if_exists='append', index=False)`，不再传 `flavor='mysql'`。

`get_codes()`：

```sql
select distinct stock_code from kline
```

行为不变。

`getKlineLastDay`（`stock.py`）：

```sql
select max(kline_time) from kline
```

通过 `createStockDb().ExecSql(...)` 或新增 `getKlineLastDay()` helper。

### 4.4 基金函数

`putFundRows` 改成 SQLite upsert：

```sql
INSERT INTO fund (
    code, code_name, report_date, ranking, stock_symbol,
    stock_name, ratio, stock_num, market_value
) VALUES (?,?,?,?,?,?,?,?,?)
ON CONFLICT(code, report_date, ranking) DO UPDATE SET
    code_name=excluded.code_name,
    ratio=excluded.ratio,
    stock_num=excluded.stock_num,
    market_value=excluded.market_value
```

要求 SQLite >= 3.24；如果 Python 自带的 SQLite 版本太老，改成：

```text
先 INSERT OR IGNORE，再 UPDATE
```

`fund_fetch_log`：

```sql
create table if not exists fund_fetch_log (
  code text not null,
  period text not null,
  status integer not null,
  rows_cnt integer not null default 0,
  fetched_at text not null,
  primary key (code, period)
)
```

`putFundFetchLog` 里的 `now()` 改成 `CURRENT_TIMESTAMP`，`ON DUPLICATE KEY UPDATE` 改成 `ON CONFLICT(code, period) DO UPDATE SET ...`。

`getFund`：

```python
con = connect()
return pd.read_sql_query("select * from fund", con)
```

基金中文生僻字不再是问题，SQLite UTF-8 可以直接存。

### 4.5 删除废弃分支

- `MySQLdb.IntegrityError` → `sqlite3.IntegrityError`
- `TblYc`、`Tc`、5 分钟相关函数整块删除
- `getFiveHisdat` 不再存在，所有调用方删除对应分支
- `check_mysql()` 可以保留名字，内部检查 SQLite 连接；或改名 `check_db()`

## 5. 各调用方改造

### `autoxd/panhou/after_hours_hisdat.py`

- 只保留 `get_hisdat_to_mysql()` 日线入库逻辑
- `get_five_to_mysql()` / `putFiveHisdatRow` 删除
- `mysql.getLastHisdatDay`、`mysql.putHisdatRows` 接口不变，底层改 SQLite
- 不需要改 SQL，因为 SQL 都在 `mysql.py`

### `autoxd/stock.py`

- `getHisdatDf(method='mysql')` 继续调用 `mysql.getHisdat`，名字保留或以后统一改 `method='localdb'`
- `getKlineLastDay()` 当前直接写 MySQL SQL，改成调用 `mysql` 层的 helper 或保留 `ExecSql` 兼容
- 删除 `getFiveHisdatDf(method='mysql')` 分支；5 分钟行情保留 `method='tdx'` 直连 TDX
- `DataSources.getHisdatPanl` 的 `datafrom.mysql` 分支继续可用（读 SQLite 日线）
- `DataSources.getFenshiPanl` 里的 `mysql.getFiveHisdat` 分支删除，需要 5 分钟数据时走 TDX
- `DataSources.datafrom.livedata` 删除（LiveData 已废弃）

### `autoxd/panhou/fix_bad_close.py`、`scan_bad_close.py`

直接删除这两个脚本，不再保留，也不需要改造成 SQLite。

### `autoxd/panhou/live/chips` 等 5 分钟调用

所有依赖 `mysql.getFiveHisdat` 的地方：

- 删除 `method='mysql'` 分支
- 改为 `getFiveHisdatDf(..., method='tdx')` / TDX 直连
- 不把 5 分钟数据写入 SQLite

### `autoxd/panhou/test_four_avg.py`

- 价格兜底 `mysql.getHisdat(code)` 继续走新适配层

### `autoxd/kline_backfill.py`

- 如果保留：`mysql.getHisdat`、`mysql.createStockDb` 改走 SQLite，并调整脚本里的 SQL 占位符
- 如果不使用：直接删除

### `autoxd/panhou/bankuai_zhishu.py`

- `save()` / `load()` 里老的 `ths_bankuai` 表逻辑废弃，不需要迁移
- 与 Redis 重构方案一起，板块指数改本地文件存储

### `grabFund/`

基金接口保持函数名不变，SQL 在 `mysql.py` 层适应 SQLite 即可。

## 6. 历史数据迁移（必须执行）

SQLite 切换前必须把现有 MySQL 数据迁过去，否则历史日线和基金记录会丢失。

迁移范围：

```text
kline           全部历史日线
fund            全部基金持仓明细
fund_fetch_log  基金抓取进度
```

不迁移：

```text
kline5min       5 分钟行情改为 TDX 直连
yc / tc / 老表  已废弃
```

建议写一个一次性迁移脚本，例如：

```text
autoxd/panhou/migrate_mysql_to_sqlite.py
```

### 6.1 流程

1. 用 `MySQLdb` 只读连接旧 MySQL
2. 在 SQLite 建表和索引
3. 迁移 `kline`

   因为 `kline` 约 1200 万行，不能一次性读入内存，使用游标分块：

   ```text
   SELECT id, stock_code, kline_time,
          kline_open, kline_high, kline_low,
          kline_close, kline_volume, kline_amount
   FROM kline
   WHERE id > ?
   ORDER BY id
   LIMIT 50000
   ```

   每批 `executemany` 写入 SQLite，一次 commit。

   日期统一转成字符串 `'YYYY-MM-DD'`。

4. 迁移 `fund`（数据量小，可整表迁移）

   ```text
   SELECT code, code_name, report_date, ranking,
          stock_symbol, stock_name, ratio, stock_num, market_value
   FROM fund
   ```

5. 迁移 `fund_fetch_log`

6. 校验数据

7. 关闭 MySQL 连接

### 6.2 校验项

```text
kline 行数一致
kline 股票数量一致
kline 首尾日期一致
每只股票抽样 OHLCV 浮点值一致
fund 行数一致
fund 唯一键 (code, report_date, ranking) 无冲突
fund_fetch_log 行数一致
```

### 6.3 迁移注意事项

- 先备份旧 MySQL 数据；SQLite 目标文件如果已存在先备份/删除
- 迁移脚本建议 `INSERT OR IGNORE` 或先用新文件名，失败可以重跑
- 金额/价格用 REAL，不要用 TEXT
- 日期字符串统一 `YYYY-MM-DD`，保证字典序比较
- 迁移完成后执行 `ANALYZE` 和可选 `VACUUM`
- 不在业务代码里保留迁移逻辑，迁移完就切换

## 7. 性能与并发注意

- `kline` 建好 `(stock_code, kline_time)` 唯一索引和 `kline_time` 索引
- 单次按股票查日线是索引查询，速度和本机 MySQL 接近
- `putHisdatRows` 批量 `executemany` + 一次 commit，性能足够
- WAL 模式允许同时读、单写；不要多个进程同时写
- 盘后流程：`after_hours` 单进程写，随后分析只读
- 报告/多进程分析不要每只股票重复查 DB，仍使用本地快照 + 进程内缓存
- 5 分钟行情统一走 TDX 直连，不写入 SQLite 主库
- `SQLite` 文件放 SSD，避免网络盘

## 8. 实施顺序

```text
第1步  写 SQLite schema + 迁移脚本，迁移过程中不改业务代码
第2步  备份旧 MySQL，迁移 kline / fund / fund_fetch_log 并校验
第3步  把 mysql.py 改成 sqlite3 适配层，保留原有函数名
第4步  改 after_hours_hisdat.py、stock.py 等调用方，删除 fix_bad_close.py / scan_bad_close.py
第5步  删除 yc / tc / 老表相关代码与函数；5 分钟行情切到 TDX 直连
第6步  grabFund 验证基金写入和断点日志
第7步  删除 MySQLdb 依赖，检查全库无 MySQLdb/mysql 连接残留
第8步  连 SQLite 和本地快照跑一遍 bankuai/test_four_avg，对比结果与耗时
```

和 Redis 重构关系：

- 两者可以独立实施
- 建议先完成 Redis 去依赖，再做 MySQL -> SQLite
- 最终运行时不再需要 MySQL 服务和 Redis 服务

## 9. 待确认事项

已确定：

```text
历史日线、基金数据全部迁移到 SQLite
fix_bad_close.py / scan_bad_close.py 删除
5 分钟行情改为 TDX 直连，不迁移 kline5min
```

已确定：

1. SQLite 文件路径默认用 `autoxd/panhou/datas/stock.db`，支持 `AUTOXD_STOCK_DB` 覆盖
2. `kline_backfill.py` 保留并适配 SQLite
3. `fund` 表唯一键为 `(code, report_date, ranking)`
4. 保留 `mysql.py` 文件名作为 SQLite 兼容层
