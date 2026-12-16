# tsignal · A股自选股做T信号

为长期持仓做日线级别的高抛低吸提示。系统每天收盘后给自选股打分，分数由多个合并指标产生（量价、回归、缠论、形态），每个指标的范围都是 −100 ~ +100。每个指标内，买卖信号严格按“先卖后买”成对产生，并通过企业微信群按人推送。系统只给信号，是否操作由操作员自己决定。

## 文档

| 文档 | 内容 |
|---|---|
| [docs/functional-design.md](docs/functional-design.md) | 系统功能与交互设计（开发依据） |
| [docs/strategy.md](docs/strategy.md) | 策略文档：每个指标的落地规则、买卖信号规则、回测结果 |
| [deploy/README.md](deploy/README.md) | 部署与运维 |
| [docs/README.md](docs/README.md) | 全部文档索引（含 UI 设计稿链接） |

## 目录

| 目录 | 内容 |
|---|---|
| `indicators/` | 指标包：4 个合并指标，统一接口 `compute_all(日K)`，带阈值、简称、版本号 |
| `app/` | 系统：数据源（腾讯行情）、证券列表联想、买卖信号状态机、定时任务、推送、账号、网页接口 |
| `web/` | 网页（原生 HTML + JS，K 线用 lightweight-charts） |
| `research/` | 回测与研究脚本（数据：astock-data release data-v1） |
| `deploy/` | 服务器初始化、版本切换、状态检查脚本 |
| `tests/` | 指标、信号状态机、接口与定时任务的自动化测试 |

## 架构

- **行情**：默认取腾讯行情的前复权日 K（免 Key，交易时段最后一根是当天实时蜡烛；没有成交额字段，用成交量×均价近似）。最初方案是经 tick-stock-panel（TSP）取数，2026-11 部署时 TSP 的上游（TickFlow 免费档、fuyao）在这台服务器上都取不到数据，已放弃；代码里还留着 `TSPSource`，设 `TSIGNAL_SOURCE=tsp` 可以再接。
- **证券列表**：添加自选时按代码、名称、拼音首字母（如 gzmt）联想。列表取自新浪全市场 A 股和 ETF（失败时改用东方财富），存在本地 `instrument` 表；为空或超过 7 天时在后台刷新，15:35 的市场任务也会顺带检查。列表还没下载好时，联想临时走腾讯的搜索接口。
- **算分与信号**：
  1. 指标包对所有用户自选股的并集计算分数。
  2. `app/signals.py` 从固定起点回放出每只股票 × 每个指标的买卖对，规则见策略文档第 3 节。研究回测引擎的交易轮数与回放结果逐一核对一致，见测试 `test_matches_research_engine`。
- **多用户**：信号属于股票，所有人共用一份。自选、页面和推送按用户区分。推送时所有人共用一个企业微信群，按人分段并 @ 对应成员。
- **存储**：单个 SQLite 文件，每天备份。

## 本地开发

```bash
pip install -r requirements-research.txt
python -m pytest -q tests                                   # 全部测试

# 用研究面板数据（research/prep.py 生成的 panel.parquet）在本地跑一遍：
export TSIGNAL_SOURCE=parquet TSIGNAL_PARQUET=/path/to/panel.parquet TSIGNAL_TODAY=2023-06-30 TSIGNAL_DB=/tmp/t.db
ADMIN_PASSWORD=Test1234 python -m app.cli create-admin
python -m app.cli add admin 600519 000001 000333
python -m app.cli close --no-wait                           # 收盘任务：自选股算分、推送、日报（没配 Webhook 时推送一步会记为失败）
python -m app.cli market                                    # 市场任务：板块日K、量化（热点主线 / 双涨停）结算、板块数据导出
python -m app.cli serve                                     # http://127.0.0.1:8090
```

默认数据源是腾讯行情（`TSIGNAL_SOURCE=tencent`）。全部配置项见 `app/config.py`。

## 复现回测

```bash
pip install -r requirements-research.txt
# 把 astock-data 的 release data-v1 解压到 data/astock（daily_*.parquet、stocks.parquet）
cd research
ASTOCK_DIR=../data/astock python prep.py     # 股票池 + 复权价 → panel.parquet
python features.py                            # 子信号与前瞻收益 → features.parquet
python event_study.py IS && python event_study.py OOS
python composite.py                           # 拟合综合分 → scores.parquet、model.json
python backtest_all.py                        # 4 个指标的做T回测（样本内/外/分年）
python walkforward.py                         # 滚动前推检验
python exp_sameday_1430.py                    # 操作时点对比
```

回测口径：

- 每只股票 60% 底仓 + 40% 机动仓。
- 收盘出信号、次日开盘成交，开盘涨跌停不可成交。
- 成本：佣金万 2.5（最低 5 元）、印花税、过户费、单边滑点 0.05%。
- 与“一直持有”比较，并以同频随机买卖为对照。

## 致谢

- 形态规则参考 [Sequoia-X](https://github.com/sngyai/Sequoia-X)、[KHunter](https://github.com/ling-0729/KHunter)（MIT）。
- 行情来自 [tick-stock-panel](https://github.com/shy3130/tick-stock-panel)（MIT）。
- K 线图使用 [TradingView Lightweight Charts](https://github.com/tradingview/lightweight-charts)（Apache-2.0，见 `web/assets/lightweight-charts.LICENSE`）。
