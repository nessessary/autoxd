# 买卖信号监督训练 (signal_train)

> 2026-09-29  用5分钟+日K特征, 未来行情涨跌作标签, 训练buy/hold/sell三分类

## 定义

- 特征(22个, 严格无未来函数):
  - 5分钟级: filter_close多窗口斜率(40/20), 带内位置(c-lower)/(upper-lower)
    及其均值, boll_w及其斜率, ADX及其斜率, 40根区间内收盘位置, 40根累计涨幅,
    20根波动率, 量比(现量/40根均量);
  - 日K级(只用已完成日, 当日仅用开盘价): 日收益率1/5/20天, 日线带内位置,
    日线ADX, 日线20天斜率, 收盘/日MA20, 今日开盘缺口, 昨日日内位置。
- 标签: 未来24根(2个交易小时)收益率 ret = c[t+24]/c[t]-1
  - ret >= +0.5% -> buy;  ret <= -0.5% -> sell;  其余 hold
- 数据: mysql `kline5min`(约2015-07 ~ 2022-04, 每只3万+根), 默认取数据量最大的
  10只; 按时间8:2切分训练/验证(split点取自全局排序后的80%分位)。

## 运行

```bash
python autoxd/strategy/sign_train/signal_train.py            # 默认10只
python autoxd/strategy/sign_train/signal_train.py 30         # 30只(更慢)
python autoxd/strategy/sign_train/signal_train.py 3 000001 000009   # 指定codes
```

实盘推理: `signal_train.predict_signal(df_five, df_day=None)` ->
`('buy'/'sell'/'hold', {'buy':p, 'sell':p, 'hold':p})`, 模型为 `signal_model.pkl`。

## 首次训练结果(10只, 验证段2020-05 ~ 2022-04, 63923样本)

```
3分类准确率 38.7% (随机33%)
pred buy : mean_fwd_ret +2.52%  (base +1.76%, 高0.77pp)
pred sell: mean_fwd_ret +0.84%  (低0.92pp, 方向区分有效)
pred hold: mean_fwd_ret +2.37%
高置信子集(prob>=0.5): buy +0.29%, sell +0.46%  —— 反而不如base
```

## 买点信号训练 (sign_train/) — 日内两阶段状态机

只做买点。完整定义见 `autoxd/strategy/sign_train/买点信号定义.txt`, 核心:

> **sign1(先出现, close还在动, 无走平要求)**: 当日自高点跌>=2.5% + close走回
> 下轨与中轨之间(离下轨至少一半, bp∈[0.25,0.5)) + 下轨与中轨发散(带距20根
> 斜率向上) + 下轨向下(20根斜率向下, 陡峭下探);
> **sign2(同日随后)**: 当日此前出现过sign1且close未穿中轨(穿轨即作废)
> + close走平(20根斜率<=0.0002) + 接近中轨(bp∈[0.35,0.5])
> + 中轨走平或轻微向下(斜率<=0.0002; 正斜率=中轨已涨过一波, 排除);
> **买点 = 同一天内先sign1后sign2**(日内状态机)。

选股: `select_volatile_codes` 按日波动率(截断±21%滤除权缺口)取最大的N只,
缓存 sign_train/volatile_codes.csv。

目录: `autoxd/strategy/sign_train/`。

训练(高波动10只, 验证段2020-05~2022-04): buy 触发率0.7%,
模型 P=0.20 R=0.97; sign1 触发率5.5% P=0.38 R=0.95;
sign2 触发率2.3% P=0.48 R=0.98。跨跳空(±21%外)收益窗口已作废。

回测三层标记(橙空心△=sign1, 红空心△=sign2, 红实心▲=买点):

```
python autoxd/strategy/sign_train/signal_backtest.py 300078 mysql 1500
python autoxd/strategy/sign_train/signal_backtest.py 002436 tdx 700
```

实盘: `signal_states.rule_signal(df_five)` 直接跑规则(100%忠实定义),
`predict_states(df_five, df_day)` 为模型近似。


## 结论与注意

- 聚合层面有方向区分力(buy/sell 两组未来收益差约1.7pp), 但**高置信子集没有
  超额收益**, 当前模型不足以直接实盘跟单;
- 训练数据止于2022-04(mysql库限制), 与当前市场存在regime差异; 近3年数据可用
  `mysql.putFiveHisdat` 补录后重训;
- 改进方向: 加大样本股数、标签改为回归(预测收益率)、加入更多日线因子
  (换手率/市值/行业)、或直接用强化学习(trading_gym已有雏形);
- 所有特征均为向后看; 日线级只用已完成日, 当日仅用开盘价, 回测无未来函数。
