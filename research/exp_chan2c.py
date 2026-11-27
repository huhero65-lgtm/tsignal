"""缠论 v2（只用背驰）稳健性：背驰面积比 0.6~1.0，固定阈值 50/-50。"""
import sys, numpy as np, pandas as pd
sys.path.insert(0, "..")
from indicators import base_features
from chan2 import score_chan2
from engine import Data, backtest, summarize
SW = "/home/claude/swing/"
p = pd.read_parquet(SW + "panel.parquet"); f = pd.read_parquet(SW + "features.parquet")
G = []
for cd, g in p.groupby("code", sort=False):
    x = g[["date", "aopen", "ahigh", "alow", "aclose", "amount"]].rename(columns=lambda c: c[1:] if c.startswith("a") and c != "amount" else c)
    r = base_features(x); r["code"] = cd; G.append(r)
D = Data(f); IS = ("2016-01-04", "2020-12-31"); OOS = ("2021-01-04", "2023-12-29")
for ratio in (0.6, 0.7, 0.8, 0.9, 1.0):
    S = pd.concat([pd.DataFrame({"code": r.code, "date": r.date, "s": score_chan2(r, (0, 60, 0, 0), ratio)}) for r in G], ignore_index=True)
    sc = f[["code", "date"]].merge(S, on=["code", "date"], how="left").s.fillna(0).to_numpy()
    row = {"ratio": ratio}
    for per, (a, b) in (("IS", IS), ("OOS", OOS)):
        r = summarize(backtest(D, sc >= 50, sc <= -50, a, b, n_tr=1, tp_atr=2, sl_atr=2, max_days=40))
        row[per] = r["全部_年化超额均值%"]; row[per + "轮"] = r["每年轮数"]
    print(row, flush=True)
