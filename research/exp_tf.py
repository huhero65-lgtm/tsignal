"""缠论分在 15 / 30 / 60 / 120 分钟和日K上的做T效果（2026-12-01）。

  python research/exp_tf.py

数据：自选 10 只 baostock 前复权 5 分钟线（2020-01 ~ 2026-11，/home/claude/w10/min5.parquet），
合成 15 / 30 / 60 / 120 分钟和日K（日K也由同一份 5 分钟线合成，保证可比）。

一、各周期独立做T（规则同线上：双向配对、信号收盘判断、下一根开盘成交、成本含佣金 / 印花税 / 滑点、
    一轮最长 15 个交易日 = 15 × 每天根数）。每个周期测：
    - 本周期缠论：线上缠论 v2 原样算在该周期K线上（分型、二三类、60 根区间位置都按本周期）；
    - 区间套：分型、二三类按本周期，区间位置改用日线 60 日区间（截至前一交易日的 60 日最高 / 最低）；
    - 止盈止损用本周期 ATR（2 / 1.5 倍），或用前一交易日的日线 ATR（目标幅度与日K策略相同）；
    - 阈值：线上 40/−40，以及选参组阈值全组合（30~70）里 3×3 邻域最稳的一组。
二、日线信号 + 分钟分型择时：日K缠论 v2 的买卖日不变，成交日当天等 15 / 30 / 60 分钟出现同方向分型
    （卖出等顶分型、买入等底分型）后下一根开盘成交，当天没出现就收盘成交；与开盘成交比。

检验：选参（最早 5 只 2020-07~2023-12）、验证A（同 5 只 2024-01~2026-11）、验证B（后加 5 只 2020 年起）；
"年降成本" = 机动仓 25% × 每年各对收益之和；都与同周期、同频、同出场规则的随机做T比。
"""
import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import indicators.core as C  # noqa: E402
import exp_chip as X  # noqa: E402
from engine2 import random_scores, run_pairs  # noqa: E402

END = "2026-11-27"
TFS = {"15分钟": 15, "30分钟": 30, "60分钟": 60, "120分钟": 120, "日K": 240}
SETS = (("选参", "first5", "2020-07-01", "2023-12-31"), ("验证A", "first5", "2024-01-02", "2026-11-26"),
        ("验证B", "new5", "2020-01-02", "2026-11-26"))
FIRST5 = set(pd.read_csv(ROOT / "research/data/watch5.csv").code)
GRID_S, GRID_B = (30, 40, 50, 60, 70), (-30, -40, -50, -60, -70)


def load():
    m = pd.read_parquet("/home/claude/w10/min5.parquet")
    m = m[(m.volume > 0) & (m.date < END)].copy()
    t = m.time.astype(int); hm = (t // 100) * 60 + t % 100
    m["sm"] = np.where(t <= 1130, hm - 570, 120 + hm - 780)          # 交易时段内第几分钟（K线结束时刻）
    return m


def agg(m, n):
    m = m.assign(b=np.ceil(m.sm / n).astype(int))
    g = m.groupby(["code", "date", "b"], sort=True)
    out = g.agg(time=("time", "last"), open=("open", "first"), high=("high", "max"), low=("low", "min"),
                close=("close", "last"), volume=("volume", "sum"), amount=("amount", "sum")).reset_index()
    return out


def decay(x):
    y = x.copy(); y[1:] = np.maximum(y[1:], 0.6 * x[:-1]); y[2:] = np.maximum(y[2:], 0.3 * x[:-2])
    return y


def build(m):
    """返回 {周期: {股票: 数组}}。"""
    daily = agg(m, 240)
    dd = {}
    for code, g in daily.groupby("code"):
        g = g.reset_index(drop=True)
        f = C.base_features(g.assign(date=g.date)[["date", "open", "high", "low", "close", "amount"]])
        hh = g.high.rolling(60, min_periods=20).max().shift(1); ll = g.low.rolling(60, min_periods=20).min().shift(1)
        dd[code] = pd.DataFrame({"date": g.date, "pc": g.close.shift(1), "hh": hh, "ll": ll,
                                 "atr_prev": f.atr.shift(1), "chan_d": pd.Series(C.score_chan(f)).fillna(0)})
    data = {}
    for tf, n in TFS.items():
        bars = agg(m, n) if n < 240 else daily
        S = {}
        for code, g in bars.groupby("code"):
            g = g.reset_index(drop=True)
            key = g.date + " " + g.time
            f = C.base_features(pd.DataFrame({"date": key, "open": g.open, "high": g.high, "low": g.low,
                                              "close": g.close, "amount": g.amount}))
            d = g[["date"]].merge(dd[code], on="date", how="left")
            c = g.close.to_numpy(float)
            # 区间套位置：本根收盘在日线前 60 日区间里的位置
            pos_d = np.clip((c - d.ll.to_numpy()) / (d.hh - d.ll).replace(0, np.nan).to_numpy(), 0, 1)
            pos_d = np.nan_to_num(pos_d, nan=0.5)
            hi, lo = np.clip((pos_d - 0.5) * 2, 0, 1), np.clip((0.5 - pos_d) * 2, 0, 1)
            T, B = f.T_chan.to_numpy(float), f.B_chan.to_numpy(float)
            tk, bk = f.T_chan_k23.to_numpy(float), f.B_chan_k23.to_numpy(float)
            nest = np.clip(100 * (decay(T) * hi + decay(T * 0.3 * tk) - decay(B) * lo - decay(B * 0.3 * bk)), -100, 100)
            pct = 0.2 if code[:3] in ("688", "300", "301") else 0.1
            ro = g.open.to_numpy(float) / d.pc.to_numpy(float) - 1
            days = g.date.to_numpy()
            ud = pd.unique(days)
            S[code] = {"o": g.open.to_numpy(float), "c": c, "atr_tf": f.atr.fillna(0).to_numpy(float),
                       "atr_d": d.atr_prev.fillna(0).to_numpy(float),
                       "can_sell": ~np.nan_to_num(ro <= -pct + 0.003, nan=0).astype(bool),
                       "can_buy": ~np.nan_to_num(ro >= pct - 0.003, nan=0).astype(bool),
                       "stamp": np.where(days < "2023-08-28", 0.001, 0.0005), "day": days, "time": g.time.to_numpy(),
                       "first_ok": ud[min(60, len(ud) - 1)], "group": "first5" if code in FIRST5 else "new5",
                       "V": {"本周期缠论": pd.Series(C.score_chan(f)).fillna(0).to_numpy(), "区间套": nest},
                       "T": T, "B": B, "bpd": 240 // n}
        data[tf] = S
        print(tf, "就绪", {k: len(v["c"]) for k, v in list(S.items())[:2]}, flush=True)
    return data


def ev(S, grp, a, b, var, atrk, th, rand=False, rng=None, reps=3):
    tot, yrs, n, hold = 0.0, 0.0, 0, []
    for code, A in S.items():
        if A["group"] != grp:
            continue
        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
        if len(ii) < 30 * A["bpd"]:
            continue
        st, en = int(ii[0]), int(ii[-1]) + 1
        s = A["V"][var]; atr = A[atrk]; mb = 15 * A["bpd"]
        if rand:
            ph, pl = float((s >= th[0]).mean()), float((s <= th[1]).mean())
            for _ in range(reps):
                r = run_pairs(A["o"], A["c"], atr, random_scores(len(s), ph, pl, rng), A["can_sell"], A["can_buy"],
                              A["stamp"], th[0], th[1], 2.0, 1.5, mb, True, True, st, en)[3]
                tot += r.sum() / reps
        else:
            k, op, cl, r, _ = run_pairs(A["o"], A["c"], atr, s, A["can_sell"], A["can_buy"], A["stamp"], th[0], th[1],
                                        2.0, 1.5, mb, True, True, st, en)
            tot += r.sum(); n += len(r); hold += list((cl - op) / A["bpd"])
        yrs += len(np.unique(A["day"][st:en])) / 242
    if yrs == 0:
        return np.nan, 0, np.nan
    return 0.25 * tot / yrs * 100, n / yrs, (float(np.mean(hold)) if hold else np.nan)


def part1(data):
    rows = []
    for tf, S in data.items():
        for var, atrk in itertools.product(("本周期缠论", "区间套"), ("atr_tf", "atr_d")):
            if tf == "日K" and atrk == "atr_d":
                continue
            # 选参组阈值全组合，取 3×3 邻域平均最高的中心
            P = np.array([[ev(S, "first5", "2020-07-01", "2023-12-31", var, atrk, (s_, b_))[0] for b_ in GRID_B] for s_ in GRID_S])
            Q = np.full(P.shape, -np.inf)
            for i in range(1, 4):
                for j in range(1, 4):
                    Q[i, j] = np.nanmean(P[i - 1:i + 2, j - 1:j + 2])
            i, j = np.unravel_index(np.argmax(Q), Q.shape)
            for tname, th in (("40/−40", (40, -40)), (f"选参最稳 {GRID_S[i]}/{GRID_B[j]}", (GRID_S[i], GRID_B[j]))):
                row = {"周期": tf, "算法": var, "止盈止损ATR": "本周期" if atrk == "atr_tf" else "日线", "阈值": tname}
                rng = np.random.default_rng(5)
                for nm, grp, a, b in SETS:
                    r, n, hd = ev(S, grp, a, b, var, atrk, th)
                    rr, _, _ = ev(S, grp, a, b, var, atrk, th, rand=True, rng=rng)
                    row[nm] = round(r, 2); row[nm + "比随机"] = round(r - rr, 2); row[nm + "对/年"] = round(n, 1)
                    row[nm + "持有天"] = round(hd, 1)
                row["三组比随机均"] = round(np.mean([row[s[0] + "比随机"] for s in SETS]), 2)
                rows.append(row); print(row, flush=True)
    R = pd.DataFrame(rows); R.to_csv("/home/claude/w10/tf_results.csv", index=False)
    return R


def part2(data):
    """日线信号 + 分钟分型择时。"""
    D = data["日K"]
    rows = []
    for code, A in D.items():
        ii = np.flatnonzero(A["day"] >= max("2020-07-01", A["first_ok"])); st, en = int(ii[0]), int(ii[-1]) + 1
        k, op, cl, r, _ = run_pairs(A["o"], A["c"], A["atr_tf"], A["V"]["本周期缠论"], A["can_sell"], A["can_buy"], A["stamp"],
                                    40, -40, 2.0, 1.5, 15, True, True, st, en)
        legs = [(A["day"][a], kind == -1) for kind, a in zip(k, op)] + [(A["day"][b], kind != -1) for kind, b in zip(k, cl)]
        for d, sell in legs:
            row = {"code": code, "date": d, "side": "卖出" if sell else "买入"}
            for tf in ("15分钟", "30分钟", "60分钟"):
                M = data[tf][code]
                jj = np.flatnonzero(M["day"] == d)
                if len(jj) == 0:
                    continue
                o0 = M["o"][jj[0]]; px = M["c"][jj[-1]]
                ev_ = M["T"] if sell else M["B"]
                for j in jj[:-1]:
                    if ev_[j] > 0:
                        px = M["o"][j + 1]; break
                row[tf] = (px / o0 - 1) if sell else (1 - px / o0)
            rows.append(row)
    L = pd.DataFrame(rows)
    yrs = sum(len(np.unique(A["day"][A["day"] >= max("2020-07-01", A["first_ok"])])) / 242 for A in D.values())
    out = [{"择时周期": tf, "每笔平均改善%": round(L[tf].mean() * 100, 3), "改善为正%": round((L[tf] > 0).mean() * 100, 1),
            "年降成本变化": round(0.25 * L[tf].sum() / yrs * 100, 2)} for tf in ("15分钟", "30分钟", "60分钟")]
    O = pd.DataFrame(out); print(O.to_string(index=False)); O.to_csv("/home/claude/w10/tf_timing.csv", index=False)


def main():
    data = build(load())
    part1(data)
    part2(data)


if __name__ == "__main__":
    main()
