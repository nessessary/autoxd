# live_infer

统一界面的双周期（日 K + 5 分钟 K）行情标注、BOLL 规则预测与 Play 历史复盘工具。

## 运行环境

- Python 3.12（Conda 环境示例：`I:\conda_envs\live_infer`）
- 依赖见 `requirements.txt`：PyQt6、pyqtgraph、numpy、pandas、pytdx、pytest、pytest-qt

```powershell
conda activate I:\conda_envs\live_infer
# 在仓库根目录 I:\workc\autoxd 下运行
python -m autoxd.live_infer --code 002436
```

## 界面与功能

- 左侧：日 K 线 + MA30/MA60 + 价格压力/支撑线、日线换手率、日线 DMI(14,6)
- 右侧：5 分钟 K 线 + BOLL(20,2) + 压力/支撑线 + 日 MA30/MA60 水平线、5 分钟换手率、5 分钟 DMI(14,6)
- 顶栏：代码/价格/行情摘要/连接状态；可输入代码回车切换股票
- 工具栏（没有三模式切换按钮）：
  - 起始/结束时间、到最新、倍速
  - 播放、暂停、单步、重置、停止/返回
  - 显示人工点/预测点、撤销、回到最新、导出
- 键盘操作（通达信风格）：
  - `↑` 放大 K 线（减少可见根数）
  - `↓` 缩小 K 线（增加可见根数）
  - `←` / `→` 十字光标向左/右移动一根 K 线，移动到边缘自动平移
  - Play 暂停时，光标在最后一根再按 `→` 相当于 next，显示下一根 K 线
- Play 倍速固定 3 档：`60x / 300x / 600x`（默认 60x）
- 标注：
  - 右侧 5 分钟主图左键点击：BOLL 中轨上方生成卖点、下方生成买点
  - 右键点击人工标记删除，`Ctrl+Z` 撤销最近一次删除
  - 标注来源自动记录为 `history`（正常历史查看）/ `play`（Play 会话中）/ `live`（实时行情跟随最新）
- 本地 5 分钟 K 线保存：
  - 只保存 `autoxd/live_infer/config.py` 中 `PERSIST_5M_CODES` 写死的少量股票到 `autoxd/live_infer/data/kline_5m.db`
  - 其余股票只在内存查看，不落盘长期库
- 人工标注保存在 `autoxd/live_infer/data/labels.db`，可通过工具栏“导出”导出 CSV/JSONL

## 配置

- `config.py`：默认代码、刷新间隔、显示根数、指标参数、压力/支撑线参数、`PERSIST_5M_CODES`（写死保存 5 分钟线的股票列表）
- `tdx_client.py`：内置对 2026-07 后 TDX 服务端新初始化报文的兼容补丁，无需手动修改 site-packages 中的 pytdx

## 测试

```powershell
$env:QT_QPA_PLATFORM='offscreen'
python -m pytest autoxd\live_infer\tests -q
```
