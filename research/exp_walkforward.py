"""管理员自选股的滚动检验（walk-forward）和留一只检验，模拟“按历史挑参数、接着实盘用”的真实效果。

  python research/exp_walkforward.py 数据目录（含 daily.parquet）

滚动检验：每半年为一个检验期（2021-07 起），用此前 2 年 9 只合起来的数据，在全部候选参数里挑“训练期年降成本最高”
（以及“训练期相邻档平均最高”的稳健挑法）的一组，拿到检验期去跑；只统计检验期。
留一只：用其他 8 只（2020-07 ~ 2026-11）挑参数，在剩下那只上检验，轮流 9 次。
固定方案（缠论 33/−21、量价 90/−60）和同频随机在同样的检验期上对比。
成交：次日开盘（线上现在的方式）和尾盘收盘价（14:30 估算后收盘前下单）两种。
"""
import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
from engine2 import random_scores, run_pairs_x  # noqa: E402
import exp_watch5 as W  # noqa: E402

INDS = ["chan", "composite", "meanrev", "chan2", "pattern"]
QS = [0.01, 0.02, 0.03, 0.05, 0.07, 0.10, 0.12, 0.15, 0.20, 0.25, 0.30]
TPS, SLS = [1.5, 2.0, 2.5, 3.0], [1.0, 1.5, 2.0]
MD, SWING = 15, 0.25
FIXED = {"缠论 33/−21（线上）": ("chan", 33.0, -21.0, 2.0, 1.5), "量价 90/−60": ("composite", 90.0, -60.0, 2.0, 1.5)}


def tests_windows():
    out, y, h = [], 2021, 2
    while True:
        a = f"{y}-07-01" if h == 2 else f"{y}-01-01"
        b = f"{y}-12-31" if h == 2 else f"{y}-06-30"
        if a > "2026-11-26":
            break
        ta = f"{y - 2}-07-01" if h == 2 else f"{y - 2}-01-01"
        out.append((ta, (pd.Timestamp(a) - pd.Timedelta(days=1)).strftime("%Y-%m-%d"), a, min(b, "2026-11-26")))
        y, h = (y + 1, 1) if h == 2 else (y, 2)
    return out


def seg(A, a, b):
    ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
    return (int(ii[0]), int(ii[-1]) + 1) if len(ii) >= 40 else None


def run(stocks, a, b, k, s_th, b_th, tp, sl, fill_close, rnd=None):
    tot, yrs, n = 0.0, 0.0, 0
    for A in stocks:
        w = seg(A, a, b)
        if w is None:
            continue
        s = A["scores"][k]
        if rnd is not None:
            s = random_scores(len(s), float((s >= s_th).mean()), float((s <= b_th).mean()), rnd)
        ones = np.ones(len(s), bool)
        _, _, _, r, _ = run_pairs_x(A["o"], A["c"], A["atr"], s, A["can_sell"], A["can_buy"], A["stamp"],
                                    s_th, b_th, tp, sl, MD, ones, ones, w[0], w[1], fill_close)
        tot += r.sum(); n += len(r); yrs += (w[1] - w[0]) / 242
    return (SWING * tot / yrs * 100 if yrs else np.nan), (n / yrs if yrs else np.nan), yrs


def candidates(stocks, a, b):
    """训练期分数分位数 → 绝对阈值。"""
    out = []
    for k in INDS:
        v = np.concatenate([A["scores"][k][w[0]:w[1]] for A in stocks for w in [seg(A, a, b)] if w])
        if len(v) == 0:
            continue
        nz = v[v != 0] if (v != 0).mean() < 0.5 else v
        his = [max(float(np.quantile(nz, 1 - q)), 1e-6) for q in QS]
        los = [min(float(np.quantile(nz, q)), -1e-6) for q in QS]
        for (i, hi), (j, lo), tp, sl in itertools.product(enumerate(his), enumerate(los), TPS, SLS):
            out.append((k, i, j, hi, lo, tp, sl))
    return out


def pick(stocks, a, b, fill_close):
    cands = candidates(stocks, a, b)
    res = {}
    for c in cands:
        res[c] = run(stocks, a, b, c[0], c[3], c[4], c[5], c[6], fill_close)[0]
    best = max(res, key=lambda c: -1e9 if np.isnan(res[c]) else res[c])
    # 稳健挑法：同指标同止盈止损下相邻阈值档（3×3）平均
    grid = {}
    for c, v in res.items():
        grid[(c[0], c[5], c[6], c[1], c[2])] = v
    def smooth(c):
        vals = [grid.get((c[0], c[5], c[6], c[1] + di, c[2] + dj)) for di in (-1, 0, 1) for dj in (-1, 0, 1)]
        vals = [x for x in vals if x is not None and not np.isnan(x)]
        return np.mean(vals) if vals else -1e9
    robust = max(res, key=smooth)
    return best, robust, res[best], smooth(robust)


def main(d):
    daily = W.prep_daily(pd.read_parquet(Path(d) / "daily.parquet"))
    prev = {c: dict(zip(g.date, g.rclose.shift(1))) for c, g in daily.groupby("code")}
    data = {c: W.arrays(g, prev[c]) for c, g in daily.groupby("code")}
    names = dict(pd.read_csv(ROOT / "research/data/watch9.csv")[["code", "name"]].values)
    stocks = list(data.values())
    rng = np.random.default_rng(1)
    rows = []
    for fill_close in (False, True):
        fill = "尾盘收盘价" if fill_close else "次日开盘"
        for ta, tb, a, b in tests_windows():
            best, robust, tr_b, tr_r = pick(stocks, ta, tb, fill_close)
            row = {"成交": fill, "检验期": f"{a[:7]}~{b[:7]}"}
            for label, c in (("挑最高", best), ("稳健挑", robust)):
                v, n, y = run(stocks, a, b, c[0], c[3], c[4], c[5], c[6], fill_close)
                row[f"{label}"] = f"{c[0]} {c[3]:.0f}/{c[4]:.0f} {c[5]}/{c[6]}"
                row[f"{label}%"] = round(v, 2); row[f"{label}对数"] = round(n, 1)
            for label, (k, s, bb, tp, sl) in FIXED.items():
                v, n, y = run(stocks, a, b, k, s, bb, tp, sl, fill_close)
                row[label] = round(v, 2)
            k, s, bb, tp, sl = FIXED["缠论 33/−21（线上）"]
            row["随机%"] = round(np.mean([run(stocks, a, b, k, s, bb, tp, sl, fill_close, rnd=rng)[0] for _ in range(5)]), 2)
            row["检验年数"] = round(y, 2)
            rows.append(row)
            print(row, flush=True)
    R = pd.DataFrame(rows)
    R.to_csv(Path(d) / "walkforward.csv", index=False)
    # 留一只
    lo = []
    for fill_close in (False, True):
        for code in data:
            others = [A for c, A in data.items() if c != code]
            best, robust, _, _ = pick(others, "2020-07-01", "2026-11-26", fill_close)
            row = {"成交": "尾盘收盘价" if fill_close else "次日开盘", "检验股票": names.get(code, code)}
            for label, c in (("挑最高", best), ("稳健挑", robust)):
                v, n, _ = run([data[code]], "2020-07-01", "2026-11-26", c[0], c[3], c[4], c[5], c[6], fill_close)
                row[label] = f"{c[0]} {c[3]:.0f}/{c[4]:.0f} {c[5]}/{c[6]}"; row[f"{label}%"] = round(v, 2)
            for label, (k, s, bb, tp, sl) in FIXED.items():
                row[label] = round(run([data[code]], "2020-07-01", "2026-11-26", k, s, bb, tp, sl, fill_close)[0], 2)
            lo.append(row); print(row, flush=True)
    pd.DataFrame(lo).to_csv(Path(d) / "leave_one_out.csv", index=False)


if __name__ == "__main__":
    main(sys.argv[1])
