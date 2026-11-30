"""挂单止盈 / 止损 vs 收盘确认后次日开盘成交（管理员自选 9 只，缠论 33/−21，双向，一轮最长 15 天）。

  python research/exp_limit.py 数据目录

开仓都一样：收盘出信号，次日开盘成交（基准价 = 开盘价）。平仓三种：
- 收盘确认（线上现在）：收盘价碰到止盈 / 止损 → 次日开盘成交
- 挂单止盈：开仓后在止盈价挂单，盘中最高 / 最低价碰到即按挂单价成交（跳空越过则按开盘价）；止损仍收盘确认
- 挂单止盈 + 盘中止损：止损也盘中触发（止损价成交，跳空按开盘价）；同一天两边都碰到按先止损算（保守）
分数到另一端、超时仍收盘确认、次日开盘成交。与同频随机比较。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
from engine2 import COMM, SLIP, random_scores  # noqa: E402
import exp_watch5 as W  # noqa: E402

PERIODS = {"2020-07~2023-12": ("2020-07-01", "2023-12-31"), "2024-01~2026-11": ("2024-01-02", "2026-11-26"),
           "全部": ("2020-07-01", "2026-11-26")}


def sim(o, h, l, c, atr, score, can_sell, can_buy, stamp, s_th, b_th, tp, sl, md, st, en, mode):
    rets, kinds, reasons = [], [], []
    state, pend, base, entry_px, ent_i, sig_i, a = 0, 0, 0.0, 0.0, 0, 0, 0.0
    for i in range(st, en):
        # 开盘：执行挂起的开仓 / 收盘确认的平仓
        if pend:
            if pend == -1 and can_sell[i]:
                state, base, entry_px, ent_i, pend = -1, o[i], o[i] * (1 - SLIP), i, 0
            elif pend == 1 and can_buy[i]:
                state, base, entry_px, ent_i, pend = 1, o[i], o[i] * (1 + SLIP), i, 0
            elif pend in (-2, 2):
                px = o[i]
                pend_reason = reason
                pend = _close(rets, kinds, reasons, state, entry_px, px, ent_i, i, stamp, pend_reason)
                state = 0
        if state != 0 and mode != "close":
            tpp = base - tp * a if state == -1 else base + tp * a
            slp = base + sl * a if state == -1 else base - sl * a
            hit = None
            if mode == "limit_stop":
                if state == -1 and h[i] >= slp:
                    hit = (max(o[i], slp) if i > ent_i else slp, 3)
                elif state == 1 and l[i] <= slp:
                    hit = (min(o[i], slp) if i > ent_i else slp, 3)
            if hit is None:
                if state == -1 and l[i] <= tpp:
                    hit = (min(o[i], tpp) if i > ent_i else tpp, 2)
                elif state == 1 and h[i] >= tpp:
                    hit = (max(o[i], tpp) if i > ent_i else tpp, 2)
            if hit is not None:
                _close(rets, kinds, reasons, state, entry_px, hit[0], ent_i, i, stamp, hit[1])
                state = 0
                continue          # 平仓当天不开新的一对
        if pend or i == en - 1:
            continue
        s = score[i]
        if state == 0:
            if s >= s_th and atr[i] > 0:
                pend, a, sig_i = -1, atr[i], i
            elif s <= b_th and atr[i] > 0:
                pend, a, sig_i = 1, atr[i], i
            continue
        held = i - sig_i
        reason = 0
        if state == -1:
            if s <= b_th: reason = 1
            elif mode == "close" and c[i] <= base - tp * a: reason = 2
            elif mode != "limit_stop" and c[i] >= base + sl * a: reason = 3
            elif held >= md: reason = 4
        else:
            if s >= s_th: reason = 1
            elif mode == "close" and c[i] >= base + tp * a: reason = 2
            elif mode != "limit_stop" and c[i] <= base - sl * a: reason = 3
            elif held >= md: reason = 4
        if reason:
            pend = -2 if state == -1 else 2
    return np.array(rets), np.array(kinds), np.array(reasons)


def _close(rets, kinds, reasons, state, entry_px, px, ent_i, i, stamp, reason):
    if state == -1:
        buy = px * (1 + SLIP)
        rets.append((entry_px * (1 - COMM - stamp[ent_i]) - buy * (1 + COMM)) / entry_px)
    else:
        sell = px * (1 - SLIP)
        rets.append((sell * (1 - COMM - stamp[i]) - entry_px * (1 + COMM)) / entry_px)
    kinds.append(state); reasons.append(reason)
    return 0


def main(d):
    daily = W.prep_daily(pd.read_parquet(Path(d) / "daily.parquet"))
    prev = {c: dict(zip(g.date, g.rclose.shift(1))) for c, g in daily.groupby("code")}
    data = {}
    for c, g in daily.groupby("code"):
        A = W.arrays(g, prev[c]); A["h"] = g.high.to_numpy(float); A["l"] = g.low.to_numpy(float)
        data[c] = A
    rng = np.random.default_rng(2)
    rows = []
    for mode, name in (("close", "收盘确认（线上）"), ("limit", "挂单止盈"), ("limit_stop", "挂单止盈 + 盘中止损")):
        for tp, sl in ((2.0, 1.5), (1.5, 1.5), (1.0, 1.5), (2.5, 1.5), (2.0, 2.0)):
            for per, (a, b) in PERIODS.items():
                out = {}
                for rnd in (False, True):
                    tot, n, yrs, wins, ps = 0.0, 0, 0.0, 0, []
                    for A in data.values():
                        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
                        if len(ii) < 40:
                            continue
                        st, en = int(ii[0]), int(ii[-1]) + 1
                        sc = A["scores"]["chan"]
                        reps = 5 if rnd else 1
                        for _ in range(reps):
                            s = random_scores(len(sc), float((sc >= 33).mean()), float((sc <= -21).mean()), rng) if rnd else sc
                            r, k, rs = sim(A["o"], A["h"], A["l"], A["c"], A["atr"], s, A["can_sell"], A["can_buy"], A["stamp"],
                                           33.0, -21.0, tp, sl, 15, st, en, mode)
                            y = (en - st) / 242
                            tot += r.sum() / reps; n += len(r) / reps; yrs += y / reps * reps / reps if False else 0
                            wins += (r > 0).sum() / reps
                        yrs += (en - st) / 242
                        if not rnd:
                            ps.append(0.25 * r.sum() / ((en - st) / 242) * 100)
                    out[rnd] = (0.25 * tot / yrs * 100, n / yrs, wins / max(n, 1), ps)
                v, nn, wr, ps = out[False]
                rows.append({"平仓方式": name, "止盈/止损": f"{tp}/{sl}", "区间": per, "年降成本%": round(v, 2),
                             "随机%": round(out[True][0], 2), "比随机": round(v - out[True][0], 2), "每只每年对数": round(nn, 1),
                             "胜率": round(wr, 3), "个股为正": f"{sum(x > 0 for x in ps)}/{len(ps)}"})
                print(rows[-1], flush=True)
    pd.DataFrame(rows).to_csv(Path(d) / "limit_results.csv", index=False)


if __name__ == "__main__":
    main(sys.argv[1])
