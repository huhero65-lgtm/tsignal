"""全市场大涨大跌之后的表现（个股分析“后续怎么走”的历史参考），生成 app/move_stats.json。

样本：2016–2023 全部 A 股（/home/claude/data，后复权）+ 2024-01~2026-12 全部 A 股（/home/claude/hot_p，前复权）。
分类见 app/moves.py。之后的表现：次日、5 日、10 日收盘涨跌（不扣成本），以及同口径全部交易日的基准。
用法：python research/exp_moves.py
"""
import glob
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import moves  # noqa: E402

HOT = Path("/home/claude/hot_p")
PANEL = Path("/home/claude/data")


def events(sym, o, h, l, c, a, lim):
    """逐日（向量化）：返回 DataFrame[board, kind, vol, pos, f1, f5, f10]，kind 为空表示普通日子。分类与 app/moves.kind_of 一致。"""
    n = len(c)
    if n < 80:
        return None
    pc = np.r_[np.nan, c[:-1]]
    chg, hi = c / pc - 1, h / pc - 1
    kind = np.full(n, "", dtype=object)
    kind[(chg <= -moves.BIG)] = "大跌"
    kind[(chg >= moves.BIG)] = "大涨"
    kind[(hi >= lim - 0.003)] = "冲板回落"
    kind[(chg <= -lim + 0.003)] = "跌停"
    kind[(chg >= lim - 0.003)] = "涨停"
    a5 = pd.Series(a).rolling(5).mean().shift(1).to_numpy()
    vr = np.where(a5 > 0, a / np.where(a5 > 0, a5, 1), np.nan)
    hh = pd.Series(h).rolling(60).max().to_numpy(); ll = pd.Series(l).rolling(60).min().to_numpy()
    pos = (c - ll) / np.where(hh > ll, hh - ll, np.nan)
    vol = np.where(vr >= 2, "放量", "常量")
    pb = np.where(pos >= 0.8, "高位", np.where(pos <= 0.2, "低位", "中部"))
    f1 = np.r_[c[1:] / c[:-1] - 1, np.nan]
    f5 = np.r_[c[5:] / c[:-5] - 1, [np.nan] * 5]
    f10 = np.r_[c[10:] / c[:-10] - 1, [np.nan] * 10]
    sl = slice(60, n - 10)
    board = np.where(lim >= 0.195, "20cm", "10cm")
    return pd.DataFrame({"board": board[sl], "kind": kind[sl], "vol": np.where(kind[sl] != "", vol[sl], ""),
                         "pos": np.where(kind[sl] != "", pb[sl], ""), "f1": f1[sl], "f5": f5[sl], "f10": f10[sl]})


def panel():
    rows = []
    for y in range(2016, 2024):
        d = pd.read_parquet(PANEL / f"daily_{y}.parquet",
                            columns=["date", "code", "open", "high", "low", "close", "amount", "adj_factor", "is_st"])
        rows.append(d)
    d = pd.concat(rows)
    d = d[~d.code.str.endswith(".BJ")].sort_values(["code", "date"])
    out = []
    for sym, g in d.groupby("code", sort=False):
        f = g.adj_factor.to_numpy(float)
        o, h, l, c = (g[k].to_numpy(float) * f for k in ("open", "high", "low", "close"))
        dates = pd.to_datetime(g.date).dt.strftime("%Y-%m-%d").to_numpy()
        code = sym.split(".")[0]
        big = code.startswith(("688", "689")) or (code.startswith(("300", "301")))
        lim = np.where(g.is_st.to_numpy() == 1, 0.05,
                       np.where(code.startswith(("688", "689")), 0.20,
                                np.where(big & (dates >= "2020-08-24"), 0.20, 0.10)))
        out.append(events(sym, o, h, l, c, g.amount.to_numpy(float), lim))
    return pd.concat([x for x in out if x is not None])


def hot():
    s = pd.concat([pd.read_parquet(f) for f in sorted(glob.glob(str(HOT / "stocks_2024_*.parquet")))]).drop_duplicates(["symbol", "date"])
    s = s[~s.symbol.str.endswith(".BJ") & (s.date >= "2024-01-01")].sort_values(["symbol", "date"])
    out = []
    for sym, g in s.groupby("symbol", sort=False):
        lim = np.full(len(g), moves.limit_pct(sym))
        out.append(events(sym, *(g[k].to_numpy(float) for k in ("open", "high", "low", "close", "amount")), lim))
    return pd.concat([x for x in out if x is not None])


def summarize(df):
    cells = {}
    ev = df[df.kind != ""]
    for (b, k, v, p), x in ev.groupby(["board", "kind", "vol", "pos"]):
        if len(x) < 30:
            continue
        cells[f"{b}|{k}|{v}|{p}"] = {"n": int(len(x)), "r1": round(x.f1.mean() * 100, 2), "up1": round((x.f1 > 0).mean() * 100, 1),
                                    "r5": round(x.f5.mean() * 100, 2), "up5": round((x.f5 > 0).mean() * 100, 1),
                                    "r10": round(x.f10.mean() * 100, 2), "up10": round((x.f10 > 0).mean() * 100, 1),
                                    "med5": round(x.f5.median() * 100, 2)}
    base = {}
    for b, x in df.groupby("board"):
        base[b] = {"n": int(len(x)), "r1": round(x.f1.mean() * 100, 2), "up1": round((x.f1 > 0).mean() * 100, 1),
                   "r5": round(x.f5.mean() * 100, 2), "up5": round((x.f5 > 0).mean() * 100, 1),
                   "r10": round(x.f10.mean() * 100, 2), "up10": round((x.f10 > 0).mean() * 100, 1)}
    return cells, base


if __name__ == "__main__":
    A = panel(); A["period"] = "2016-2023"
    B = hot(); B["period"] = "2024-2026"
    df = pd.concat([A, B]).dropna(subset=["f1", "f5", "f10"])
    cells, base = summarize(df)
    ca, _ = summarize(A.dropna(subset=["f10"]))
    cb, _ = summarize(B.dropna(subset=["f10"]))
    for k, v in cells.items():          # 两段分别的 5 日平均，页面不用，留作检查稳定性
        v["r5_a"] = ca.get(k, {}).get("r5"); v["r5_b"] = cb.get(k, {}).get("r5")
    out = {"span": "2016-01~2026-12 全部 A 股（不含北交所）", "cells": cells, "base": base}
    Path(__file__).resolve().parents[1].joinpath("app", "move_stats.json").write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")
    t = pd.DataFrame(cells).T
    pd.set_option("display.width", 220); pd.set_option("display.max_rows", 100)
    print(t[["n", "r1", "up1", "r5", "up5", "r10", "up10", "r5_a", "r5_b"]].to_string())
    print(base)
