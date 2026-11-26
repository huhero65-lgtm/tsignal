# tsignal · A股持仓做T信号

为长期持仓做日线级别的高抛低吸提示：每天收盘后给自选股算"顶底分"（−100~+100），次日开盘按信号操作机动仓。
方案与设计文档：<https://claude.ai/artifact/NPJByC9SEaC92GrftWwztt>（"策略与回测"、"系统设计"两页）。

两条线分开推进：

| 目录 | 内容 | 状态 |
|---|---|---|
| `indicators/` | 指标包：4 个合并指标（综合分为主），统一接口 `compute_all(日K)` | v1.0 |
| `research/` | 回测与研究脚本（数据：astock-data release data-v1） | 可复现 |
| `tests/` | 指标包自检 | |
| 系统（算分程序、做T页面、部署） | 基于 tick-stock-panel，UI 设计确认后开发 | 未开始 |

## 指标包

```python
from indicators import compute_all, label
g = compute_all(df)           # df: date, open, high, low, close, amount（复权价）
g.score_composite.iloc[-1]    # 综合分；≥90 顶部信号，≤−60 底部信号
```

## 复现回测

```bash
pip install -r requirements.txt
# 把 astock-data 的 release data-v1 解压到 data/astock（daily_*.parquet、stocks.parquet）
cd research
ASTOCK_DIR=../data/astock python prep.py     # 股票池 + 复权价 → panel.parquet
python features.py                            # 子信号与前瞻收益 → features.parquet
python event_study.py IS && python event_study.py OOS
python composite.py                           # 拟合综合分 → scores.parquet、model.json
python backtest_all.py                        # 4 个指标的做T回测（样本内/外/分年）
python composite2.py                          # 加大盘特征 / GBM 对比（已放弃），并生成 market.parquet
python walkforward.py                         # 滚动前推检验（线性 vs GBM）
python exp_sameday_1430.py                    # 操作时点对比
```

回测口径：每只股票 60% 底仓 + 40% 机动仓，收盘出信号、次日开盘成交，开盘涨跌停不可成交，
佣金万 2.5（最低 5 元）、印花税、过户费、单边滑点 0.05%；与"一直持有"比较，并以同频随机买卖为对照。

## 致谢

形态规则参考 [Sequoia-X](https://github.com/sngyai/Sequoia-X)、[KHunter](https://github.com/ling-0729/KHunter)（MIT）。
