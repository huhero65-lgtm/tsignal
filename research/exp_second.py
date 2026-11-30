"""第二遍检查（2026-11-30）：
1. 做T玩家常说"赚 2~3 个点就走"，现在止盈是 2 倍 ATR（自选股 ATR 约 4~9%，相当于 8~18%）。
   对缠论 v2 做止盈 / 止损 / 最长天数全组合，只用选参组挑，再看验证 A / B；每组都和同样出场规则的随机做T比。
2. 做T常用的"两个条件同时满足才动手"：偏离 20 日线够远（ATR 倍数）+ 当天出现止涨 / 止跌K线
   （止涨：长上影、阴包阳、放量阴线；止跌：长下影、阳包阴、缩量十字星）。单独用、与缠论 v2 合用各试一次。
3. 缠论 v2 逐只股票看（是不是靠一两只撑起来的）。

  python research/exp_second.py
"""
import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import exp_chip as X  # noqa: E402
from engine2 import random_scores, run_pairs  # noqa: E402

SETS = (("选参", "first5", "2020-07-01", "2023-12-31"), ("验证A", "first5", "2024-01-02", "2026-11-26"),
        ("验证B", "new5", "2000-01-01", "2026-11-26"))


def ev(stocks, a, b, sc, th, tp, sl, md, rand=False, rng=None, reps=4):
    tot, yrs, n = 0.0, 0.0, 0
    for code, A in stocks.items():
        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
        if len(ii) < 40:
            continue
        st, en = int(ii[0]), int(ii[-1]) + 1
        s = sc[code]
        if rand:
            ph, pl = float((s >= th[0]).mean()), float((s <= th[1]).mean())
            for _ in range(reps):
                r = run_pairs(A["o"], A["c"], A["atr"], random_scores(len(s), ph, pl, rng), A["can_sell"], A["can_buy"],
                              A["stamp"], th[0], th[1], tp, sl, md, True, True, st, en)[3]
                tot += r.sum() / reps
        else:
            r = run_pairs(A["o"], A["c"], A["atr"], s, A["can_sell"], A["can_buy"], A["stamp"], th[0], th[1], tp, sl, md,
                          True, True, st, en)[3]
            tot += r.sum(); n += len(r)
        yrs += (en - st) / 242
    return 0.25 * tot / yrs * 100, n / yrs


def reversal(F):
    g = F["g"]
    o, h, l, c, v = (g[k].to_numpy(float) for k in ("open", "high", "low", "close", "amount"))
    pc = np.r_[c[0], c[:-1]]; po = np.r_[o[0], o[:-1]]
    rng_ = np.where(h - l > 0, h - l, np.nan)
    up_sh = np.nan_to_num((h - np.maximum(o, c)) / rng_); lo_sh = np.nan_to_num((np.minimum(o, c) - l) / rng_)
    body = np.nan_to_num(np.abs(c - o) / rng_)
    vr = F["vr"]
    stop_up = (up_sh > 0.5) | ((c < o) & (pc > po) & (o >= pc) & (c <= po)) | ((c < o) & (vr > 1.5))
    stop_dn = (lo_sh > 0.5) | ((c > o) & (pc < po) & (o <= pc) & (c >= po)) | ((body < 0.15) & (vr < 0.7))
    ma = pd.Series(c).rolling(20).mean().to_numpy()
    dev = np.nan_to_num((c - ma) / np.where(F["atr"] > 0, F["atr"], np.nan))
    return stop_up, stop_dn, dev


def scores(F):
    su, sd, dev = reversal(F)
    out = {"缠论 v2": F["chan_v2"]}
    for k in (1.5, 2.0, 2.5):
        t = (dev > k) & su; b = (dev < -k) & sd
        out[f"偏离>{k}ATR + 止涨跌K线"] = 100.0 * (t.astype(float) - b.astype(float))
        hi = np.clip((F["pos60"] - 0.5) * 2, 0, 1); lo = np.clip((0.5 - F["pos60"]) * 2, 0, 1)
        out[f"缠论 v2 + 偏离>{k}ATR 止涨跌加分"] = np.clip(F["chan_v2"] + 30 * (X.decay(t.astype(float)) * hi - X.decay(b.astype(float)) * lo), -100, 100)
    return out


def main():
    watch = X.watch_data()
    grp = {"first5": {c: A for c, A in watch.items() if A["group"] == "first5"},
           "new5": {c: A for c, A in watch.items() if A["group"] == "new5"}}
    atrp = np.nanmedian(np.concatenate([A["atr"][100:] / A["c"][100:] for A in watch.values()]))
    print(f"自选股 ATR 中位数 {atrp * 100:.1f}% 收盘价", flush=True)
    sc = {c: A["F"]["chan_v2"] for c, A in watch.items()}
    th = (40, -40)
    # 1) 出场规则全组合
    rows = []
    for tp, sl, md in itertools.product((0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 99.0), (1.0, 1.5, 2.0, 99.0), (5, 10, 15)):
        row = {"止盈ATR": tp, "止损ATR": sl, "最长天数": md}
        rng = np.random.default_rng(3)
        for name, g, a, b in SETS:
            r, n = ev(grp[g], a, b, sc, th, tp, sl, md)
            rr, _ = ev(grp[g], a, b, sc, th, tp, sl, md, rand=True, rng=rng)
            row[name] = round(r, 2); row[name + "比随机"] = round(r - rr, 2); row[name + "对/年"] = round(n, 1)
        rows.append(row); print(row, flush=True)
    R = pd.DataFrame(rows); R.to_csv("/home/claude/w10/second_exit.csv", index=False)
    # 2) 两条件做T规则
    rows = []
    V = {c: scores(A["F"]) for c, A in watch.items()}
    for name in next(iter(V.values())):
        s = {c: V[c][name] for c in V}
        row = {"算法": name}
        rng = np.random.default_rng(3)
        for sname, g, a, b in SETS:
            r, n = ev(grp[g], a, b, s, th, 2.0, 1.5, 15)
            rr, _ = ev(grp[g], a, b, s, th, 2.0, 1.5, 15, rand=True, rng=rng)
            row[sname + "比随机"] = round(r - rr, 2); row[sname + "对/年"] = round(n, 1)
        rows.append(row); print(row, flush=True)
    pd.DataFrame(rows).to_csv("/home/claude/w10/second_rules.csv", index=False)
    # 3) 逐只
    rows = []
    for code, A in watch.items():
        g = {code: A}
        a, b = ("2020-07-01", "2026-11-26")
        r, n = ev(g, a, b, sc, th, 2.0, 1.5, 15)
        rr, _ = ev(g, a, b, sc, th, 2.0, 1.5, 15, rand=True, rng=np.random.default_rng(5), reps=20)
        rows.append({"代码": code, "组": A["group"], "年降成本": round(r, 2), "比随机": round(r - rr, 2), "对/年": round(n, 1)})
    P = pd.DataFrame(rows); P.to_csv("/home/claude/w10/second_perstock.csv", index=False); print(P.to_string())


if __name__ == "__main__":
    main()
