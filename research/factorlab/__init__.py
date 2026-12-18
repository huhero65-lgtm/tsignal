"""因子研究框架（2026-12-18 起）：数据面板 → 因子库 → 统一预处理 → 单因子体检 → 筛选漏斗 → 合成 → 组合回测。

- data.py      全市场日线面板（复权价、成交额、换手、流通市值、行业、能否交易、股票池、未来收益标签），缓存在 /home/claude/flab
- library.py   因子库：自建 26 个 + 本站研究改写的 + Qlib Alpha158 + 国泰君安 Alpha191（公式来自 py-alpha-lib，BSD-2，见 vendor/）
- evaluate.py  单因子体检：RankIC（1/5/20 日、样本内外、逐年）、市值 + 行业中性 IC、10 组收益、换手
- screen.py    筛选漏斗：门槛写死在 GATES 里，只用样本内（2016–2021）
- combine.py   合成（等权 / LightGBM）和组合回测（选股 / 避雷，扣费用）
- run.py       一条命令跑完：python -m factorlab.run
"""
