"""把有效的底部形态作为“额外买入条件”加到量价指标上，看是否改善做T（卖出规则不变）。"""
import sys, numpy as np, pandas as pd
sys.path.insert(0, "..")
from engine import Data, backtest, summarize
SW = "/home/claude/swing/"
f = pd.read_parquet(SW + "features.parquet"); X = pd.read_parquet(SW + "patterns2.parquet")
S = pd.read_parquet(SW + "scores_all.parquet")
IS = X.date < "2021-01-01"
print("基线 f10：IS %+.2f%%  OOS %+.2f%%" % (X.f10[IS].mean() * 100, X.f10[~IS].mean() * 100))
D = Data(f); P = (("IS", ("2016-01-04", "2020-12-31")), ("OOS", ("2021-01-04", "2023-12-29")))
sc = S.score_composite.fillna(0).to_numpy()
sell = sc >= 90; base_buy = sc <= -60
def b(col, cond=None):
    m = X[col].fillna(False).to_numpy(bool).copy()
    if cond: m &= X[cond].fillna(False).to_numpy(bool)
    return m
variants = {"量价基线": base_buy, "+超跌反弹": base_buy | b("B_oversold_bounce"), "+布林回到带内": base_buy | b("B_boll_back"),
            "+低位V反": base_buy | b("B_v_rev", "lowpos"), "+低位W底": base_buy | b("B_w_bottom", "lowpos"),
            "+超跌反弹+低位V反": base_buy | b("B_oversold_bounce") | b("B_v_rev", "lowpos")}
for name, buy in variants.items():
    row = {"变体": name}
    for nm, (a, z) in P:
        r = summarize(backtest(D, sell, buy, a, z, n_tr=1, tp_atr=2, sl_atr=2, max_days=40))
        row[nm] = r["全部_年化超额均值%"]; row[nm + "轮"] = r["每年轮数"]; row[nm + "胜率"] = r["单轮胜率"]
    print(row, flush=True)
