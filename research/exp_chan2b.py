"""缠论 v2 权重变体：只看背驰（一类）/ 加二类 / 去掉三类和普通笔。样本内选，样本外看。"""
import itertools, sys, numpy as np, pandas as pd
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
variants = {"全部(基线)": (25, 60, 45, 50), "去三类": (25, 60, 45, 0), "只一类": (0, 60, 0, 0), "一类+二类": (0, 60, 45, 0), "三类反向(不用)": (25, 60, 45, 0)}
rng = np.random.default_rng(7); out = []
for name, w in list(variants.items())[:4]:
    S = pd.concat([pd.DataFrame({"code": r.code, "date": r.date, "s": score_chan2(r, w)}) for r in G], ignore_index=True)
    sc = f[["code", "date"]].merge(S, on=["code", "date"], how="left").s.fillna(0).to_numpy()
    cand = []
    for s_, b_ in itertools.product([50, 60, 70, 80], [-50, -60, -70, -80]):
        r = summarize(backtest(D, sc >= s_, sc <= b_, *IS, n_tr=1, tp_atr=2, sl_atr=2, max_days=40))
        cand.append((r["全部_年化超额均值%"], s_, b_))
    _, s_, b_ = max(cand)
    row = {"变体": name, "阈值": f"{s_}/{b_}"}
    for per, (a, b) in (("IS", IS), ("OOS", OOS)):
        ss, bb = sc >= s_, sc <= b_
        r = summarize(backtest(D, ss, bb, a, b, n_tr=1, tp_atr=2, sl_atr=2, max_days=40))
        rnd = np.mean([backtest(D, rng.random(len(f)) < ss.mean(), rng.random(len(f)) < bb.mean(), a, b, n_tr=1, tp_atr=2, sl_atr=2, max_days=40).ann_excess.mean() * 100 for _ in range(3)])
        row.update({per: r["全部_年化超额均值%"], per + "随机": round(rnd, 2), per + "轮": r["每年轮数"], per + "胜率": r["单轮胜率"]})
    row["分年"] = [round(backtest(D, sc >= s_, sc <= b_, f"{y}-01-01", f"{y}-12-31", n_tr=1, tp_atr=2, sl_atr=2, max_days=40).ann_excess.mean() * 100, 2) for y in range(2016, 2024)]
    print(row, flush=True); out.append(row)
pd.DataFrame(out).to_csv(SW + "chan2_variants.csv", index=False)
