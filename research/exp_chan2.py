"""缠论 v2 回测：与 v1 同一引擎、同一口径。样本内选阈值，样本外 + 分年 + 随机对照。"""
import itertools, sys, numpy as np, pandas as pd
sys.path.insert(0, "..")
from indicators import base_features
from chan2 import score_chan2, chan2_events
from engine import Data, backtest, summarize
SW = "/home/claude/swing/"
p = pd.read_parquet(SW + "panel.parquet")
parts, kinds = [], []
for cd, g in p.groupby("code", sort=False):
    x = g[["date", "aopen", "ahigh", "alow", "aclose", "amount"]].rename(columns=lambda c: c[1:] if c.startswith("a") and c != "amount" else c)
    r = base_features(x)
    r["score_chan2"] = score_chan2(r)
    _, _, kt, kb = chan2_events(*(r[c].to_numpy(np.float64) for c in ("high", "low", "close")))
    r["kt"], r["kb"], r["code"] = kt, kb, cd
    parts.append(r[["code", "date", "score_chan2", "kt", "kb"]])
S = pd.concat(parts, ignore_index=True)
f = pd.read_parquet(SW + "features.parquet")
S = f[["code", "date"]].merge(S, on=["code", "date"], how="left")
S.to_parquet(SW + "scores_chan2.parquet")
print("事件频率（每股每年）:", {f"顶{k}": round((S.kt == k).sum() / 779 / 8.5, 2) for k in (0, 1, 2, 3)},
      {f"底{k}": round((S.kb == k).sum() / 779 / 8.5, 2) for k in (0, 1, 2, 3)})
print(S.score_chan2.describe(percentiles=[.02, .05, .5, .95, .98]).round(1).to_dict())
# 事件研究：各类事件后 10 日相对收益（x10）与绝对收益（f10）
for side, col in (("顶", "kt"), ("底", "kb")):
    for k in (0, 1, 2, 3):
        m = (S[col] == k).to_numpy()
        print(f"{side}{k}类 n={m.sum():6d}  f10={np.nanmean(f.f10.to_numpy()[m])*100:+.2f}%  x10={np.nanmean(f.x10.to_numpy()[m])*100:+.2f}%")
D = Data(f); IS = ("2016-01-04", "2020-12-31"); OOS = ("2021-01-04", "2023-12-29")
sc = S.score_chan2.fillna(0).to_numpy()
cand = []
for s_, b_ in itertools.product([40, 50, 60, 70, 80], [-40, -50, -60, -70, -80]):
    r = summarize(backtest(D, sc >= s_, sc <= b_, *IS, n_tr=1, tp_atr=2, sl_atr=2, max_days=40))
    cand.append((r["全部_年化超额均值%"], s_, b_, r["每年轮数"])); print(cand[-1], flush=True)
_, s_, b_, _ = max(cand)
rng = np.random.default_rng(7); row = {"阈值": f"{s_}/{b_}"}
for per, (a, b) in (("样本内", IS), ("样本外", OOS)):
    ss, bb = sc >= s_, sc <= b_
    r = summarize(backtest(D, ss, bb, a, b, n_tr=1, tp_atr=2, sl_atr=2, max_days=40))
    rnd = np.mean([backtest(D, rng.random(len(f)) < ss.mean(), rng.random(len(f)) < bb.mean(), a, b, n_tr=1, tp_atr=2, sl_atr=2, max_days=40).ann_excess.mean() * 100 for _ in range(3)])
    row.update({per + "年化%": r["全部_年化超额均值%"], per + "随机%": round(rnd, 2), per + "跑赢持有": r["跑赢持有占比"], per + "轮/年": r["每年轮数"], per + "胜率": r["单轮胜率"]})
for y in range(2016, 2024):
    row[str(y)] = round(backtest(D, sc >= s_, sc <= b_, f"{y}-01-01", f"{y}-12-31", n_tr=1, tp_atr=2, sl_atr=2, max_days=40).ann_excess.mean() * 100, 2)
print(row)
