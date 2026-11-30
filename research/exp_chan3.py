"""缠论分第四轮（2026-11-30）：不改信号本身，研究"什么时候该用 / 不该用"。

  python research/exp_chan3.py

1. 趋势不对称：MA60 向上（20 日前到今天上升）时看顶分 × (1 − a)，向下时看底分 × (1 − a)，a = 0.3 / 0.5。
2. 波动过滤：ATR / 收盘 < 2.5% / 3% / 3.5% 时不出信号（价差不够覆盖成本）。
3. 区间位置换成收盘价在 60 日里的百分位排名。
4. 与回归分 v2（布林带回到带内）相加：缠论 v2 + w × 回归，w = 0.3 / 0.5。
5. 自适应开关：每只股票用"影子账户"一直按缠论 v2 回放；最近 K 轮（K = 4 / 6 / 10）已平仓的价差合计 < 0 时，
   真实账户暂停开新的一对，等影子账户转正再恢复。只用开仓当时已经平仓的轮次，没有未来信息。

检验同前：自选 10 只三组 + 全市场科创创业 / 主板各 300 只两段，阈值 40/−40，都和同频随机比。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import indicators.core as C  # noqa: E402
import exp_chip as X  # noqa: E402
from engine2 import random_scores, run_pairs  # noqa: E402

TH = (40, -40)


def variants(F):
    g = F["g"]; c = g.close.to_numpy(float); v2 = F["chan_v2"]
    out = {"缠论 v2（线上）": v2}
    ma60 = pd.Series(c).rolling(60).mean()
    up = np.nan_to_num((ma60 - ma60.shift(20)).to_numpy()) > 0
    for a in (0.3, 0.5):
        out[f"趋势不对称 {a}"] = np.where(v2 > 0, v2 * np.where(up, 1 - a, 1), v2 * np.where(~up, 1 - a, 1))
    atrp = np.nan_to_num(F["atr"] / c)
    for x in (0.025, 0.03, 0.035):
        out[f"波动过滤 ATR≥{x * 100:.1f}%"] = np.where(atrp >= x, v2, 0.0)
    rank = pd.Series(c).rolling(60).rank(pct=True).fillna(0.5).to_numpy()
    hi, lo = np.clip((rank - 0.5) * 2, 0, 1), np.clip((0.5 - rank) * 2, 0, 1)
    t = X.decay(F["T_chan"]) * hi + X.decay(F["T_chan"] * 0.3 * F["T_k23"])
    b = X.decay(F["B_chan"]) * lo + X.decay(F["B_chan"] * 0.3 * F["B_k23"])
    out["位置用 60 日百分位排名"] = np.clip(100 * (t - b), -100, 100)
    mr = np.nan_to_num(C.score_meanrev(g))
    for w in (0.3, 0.5):
        out[f"+ 回归（布林带）× {w}"] = np.clip(v2 + w * mr, -100, 100)
    return out


def pairs(A, s, st, en):
    k, o, cl, r, _ = run_pairs(A["o"], A["c"], A["atr"], s, A["can_sell"], A["can_buy"], A["stamp"], TH[0], TH[1],
                               2.0, 1.5, 15, True, True, st, en)
    return o, cl, r


def gate_mask(o, cl, r, K):
    """影子账户最近 K 轮（开仓前已平仓的）价差合计 < 0 时，这一轮不做。返回保留掩码。"""
    keep = np.ones(len(r), bool)
    for i in range(len(r)):
        done = np.flatnonzero(cl[:i] < o[i])[-K:]
        if len(done) >= K and r[done].sum() < 0:
            keep[i] = False
    return keep


def ev(stocks, a, b, get, K=None, rand=False, rng=None, reps=3):
    tot, yrs, kept = 0.0, 0.0, []
    for code, A in stocks.items():
        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
        if len(ii) < 40:
            continue
        # 自适应开关需要此前的历史：影子账户从数据开头回放，只统计区间内开仓的轮次
        st0, st, en = int(np.flatnonzero(A["day"] >= A["first_ok"])[0]), int(ii[0]), int(ii[-1]) + 1
        s = get(A)
        for rep in range(reps if rand else 1):
            ss = random_scores(len(s), float((s >= TH[0]).mean()), float((s <= TH[1]).mean()), rng) if rand else s
            o, cl, r = pairs(A, ss, st0, en)
            m = o >= st
            if K:
                keep = gate_mask(o, cl, r, K)
                sel = r[m & keep]; kept.append(keep[m].mean() if m.any() else 1.0)
            else:
                sel = r[m]
            tot += sel.sum() / (reps if rand else 1)
        yrs += (en - st) / 242
    return 0.25 * tot / yrs * 100, (float(np.mean(kept)) if kept else 1.0)


def main():
    watch = X.watch_data(); mk = X.market_data()
    for d in [watch] + list(mk.values()):
        for A in d.values():
            A["V"] = variants(A["F"])
    f5 = {c: A for c, A in watch.items() if A["group"] == "first5"}
    n5 = {c: A for c, A in watch.items() if A["group"] == "new5"}
    sets = (("选参", f5, "2020-07-01", "2023-12-31"), ("验证A", f5, "2024-01-02", "2026-11-26"), ("验证B", n5, "2000-01-01", "2026-11-26"))
    jobs = [(name, None) for name in next(iter(watch.values()))["V"]] + [(f"自适应开关 K={K}", K) for K in (4, 6, 10)]
    rows = []
    for name, K in jobs:
        key = name if K is None else "缠论 v2（线上）"
        get = lambda A, key=key: A["V"][key]
        row = {"算法": name}; rng = np.random.default_rng(8)
        for col, st, a, b in sets:
            r, kp = ev(st, a, b, get, K)
            rr, _ = ev(st, a, b, get, K, rand=True, rng=rng)
            row[col] = round(r, 2); row[col + "比随机"] = round(r - rr, 2)
            if K:
                row[col + "保留"] = round(kp, 2)
        mm = []
        for k, st in mk.items():
            for a, b in (("2019-01-01", "2020-12-31"), ("2021-01-01", "2023-12-29")):
                r, _ = ev(st, a, b, get, K)
                rr, _ = ev(st, a, b, get, K, rand=True, rng=rng, reps=1)
                mm.append(r - rr)
        row["全市场比随机"] = round(float(np.mean(mm)), 2)
        row["自选比随机均"] = round(np.mean([row[s[0] + "比随机"] for s in sets]), 2)
        row["最差一组"] = min(row[s[0] + "比随机"] for s in sets)
        rows.append(row); print(row, flush=True)
    pd.DataFrame(rows).to_csv("/home/claude/w10/chan3_results.csv", index=False)


if __name__ == "__main__":
    main()
