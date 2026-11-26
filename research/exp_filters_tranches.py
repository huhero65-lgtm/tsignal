"""第三轮：趋势过滤 / 分份数 / 执行时点。"""
import itertools
import numpy as np
import pandas as pd
from engine import Data, backtest, summarize

f = pd.read_parquet("features.parquet")
sc = pd.read_parquet("scores.parquet")
score = sc.score_f10.fillna(0).to_numpy()
D = Data(f)
# 尾盘执行：用 t 日收盘价成交（近似 14:55 下单）
o_close = f.groupby("code").aclose.shift(1).fillna(f.aopen).to_numpy()
IS = ("2016-01-04", "2020-12-31"); OOS = ("2021-01-04", "2023-12-29")
up = ((f.aclose > f.ma60) & (f.ma60_slope > 0)).to_numpy()
strong_up = ((f.aclose > f.ma60) & (f.ma60_slope > 0.5)).to_numpy()
filters = {"无": np.ones(len(f), bool), "上升趋势不卖": ~up, "强上升不卖": ~strong_up}

rows = []
for (fn, fl), S, Bt, ntr, ex in itertools.product(filters.items(), [85, 90, 95], [-20, -40], [1, 2, 4], ["开盘", "尾盘"]):
    D.o = o_close if ex == "尾盘" else f.aopen.to_numpy(np.float64)
    res = {}
    for per, (s, e) in (("IS", IS), ("OOS", OOS)):
        r = backtest(D, (score >= S) & fl, score <= Bt, s, e, n_tr=ntr, tp_atr=2, sl_atr=0, max_days=40)
        res[per] = summarize(r)
    rows.append({"过滤": fn, "S": S, "B": Bt, "分份": ntr, "执行": ex,
                 "IS均值%": res["IS"]["全部_年化超额均值%"], "IS中位%": res["IS"]["中位数%"],
                 "IS大盘%": res["IS"]["大盘_年化超额均值%"],
                 "OOS均值%": res["OOS"]["全部_年化超额均值%"], "OOS中位%": res["OOS"]["中位数%"],
                 "OOS大盘%": res["OOS"]["大盘_年化超额均值%"], "OOS跑赢占比": res["OOS"]["跑赢持有占比"],
                 "轮/年": res["OOS"]["每年轮数"]})
g = pd.DataFrame(rows)
pd.set_option("display.width", 250); pd.set_option("display.max_rows", 300)
g.to_csv("run3.csv", index=False)
print(g[g.执行 == "开盘"].sort_values("IS均值%", ascending=False).head(20).to_string(index=False))
print("\n按过滤方式平均(开盘执行):"); print(g[g.执行 == "开盘"].groupby("过滤")[["IS均值%", "OOS均值%", "IS大盘%", "OOS大盘%"]].mean())
print("\n执行时点平均:"); print(g.groupby("执行")[["IS均值%", "OOS均值%"]].mean())
print("\n分份平均:"); print(g[g.执行 == "开盘"].groupby("分份")[["IS均值%", "OOS均值%"]].mean())
