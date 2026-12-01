"""严格版缠论（research/chan_strict.py）做T回测，与线上缠论 v2 对比（2026-12-01）。

  python research/exp_strict.py

组合（级别 × 周期）：日K笔级别、日K线段级别、30 分钟笔级别、30 分钟线段级别、60 分钟线段级别。
数据：自选 10 只（日K：baostock 前复权，上市 60 天后起；30/60 分钟：由 5 分钟线合成，2020 年起）。
另做全市场日K笔级别（2016-2023，随机 1500 只，排除 ST）。

两套出场：
1. 原著出场："买点买、卖点卖"——出现反向买卖点（任何一类）平仓；买点失效止损（收盘跌破一买低点 / 二买对应的一买低点 /
   三买跌回 ZG 以下，卖点镜像）；最长 15 个交易日。
2. 线上出场：与缠论 v2 相同（止盈 2 倍 ATR、止损 1.5 倍 ATR、15 天，反向信号平仓）。
都是下一根K线开盘成交，成本同 engine2（佣金万 2.5、印花税、滑点单边 0.05%）；"年降成本" = 机动仓 25% × 每年各对收益之和。
随机对照：同样数量、同样方向的信号放到随机时点（原著出场的止损距离按真实信号的 ATR 倍数抽样），重复 20 次取平均。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import chan_strict as CS  # noqa: E402
import exp_chip as X  # noqa: E402
from engine2 import COMM, SLIP, run_pairs  # noqa: E402

CLASSES = {"全部": None, "一类": (1,), "类一（盘整背驰）": (4,), "二类": (2,), "三类": (3,), "一类+二类": (1, 2), "一二三类（不含类一）": (1, 2, 3)}
SETS = (("选参", "first5", "2020-07-01", "2023-12-31"), ("验证A", "first5", "2024-01-02", "2026-11-26"),
        ("验证B", "new5", "2000-01-01", "2026-11-26"))
FIRST5 = set(pd.read_csv(ROOT / "research/data/watch5.csv").code)


def atr_of(h, l, c, n=14):
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    return pd.Series(tr).ewm(alpha=1 / n, adjust=False).mean().to_numpy()


def limits(code, o, prev_close):
    pct = 0.2 if code[:3] in ("688", "300", "301") else 0.1
    ro = o / prev_close - 1
    can_sell = ~np.nan_to_num(ro <= -pct + 0.003, nan=0).astype(bool)
    can_buy = ~np.nan_to_num(ro >= pct - 0.003, nan=0).astype(bool)
    return can_sell, can_buy


def sim(o, c, ev, can_sell, can_buy, stamp, st, en, max_bars, classes):
    """原著出场。ev: dict 下标 -> [(代码, 止损价)]（同一根可能多个）。返回每对 (方向, 开仓下标, 平仓下标, 收益, 原因, 开仓类别)。"""
    out = []
    state = 0; pend = None; entry = 0.0; ei = 0; si = 0; stop = 0.0; cls = 0
    for i in range(st, en):
        if pend is not None:
            kind, why = pend
            if kind in (-1, 1) and (can_sell[i] if kind == -1 else can_buy[i]):
                entry = o[i] * (1 - SLIP) if kind == -1 else o[i] * (1 + SLIP)
                state = kind; ei = i; pend = None
            elif kind == "close" and (can_buy[i] if state == -1 else can_sell[i]):
                if state == -1:
                    px = o[i] * (1 + SLIP); r = (entry * (1 - COMM - stamp[ei]) - px * (1 + COMM)) / entry
                else:
                    px = o[i] * (1 - SLIP); r = (px * (1 - COMM - stamp[i]) - entry * (1 + COMM)) / entry
                out.append((state, ei, i, r, why, cls)); state = 0; pend = None
                continue                       # 平仓当根不开新的一对
        if pend is not None or i == en - 1:
            continue
        evs = ev.get(i, [])
        if state == 0:
            for code, stp in evs:
                if classes is None or abs(code) in classes:
                    pend = (1 if code > 0 else -1, ""); si = i; stop = stp; cls = abs(code)
                    break
        else:
            opp = [e for e in evs if (e[0] < 0 if state == 1 else e[0] > 0)]
            if opp:
                pend = ("close", "反向买卖点")
            elif (state == 1 and c[i] < stop) or (state == -1 and c[i] > stop):
                pend = ("close", "买点失效")
            elif i - si >= max_bars:
                pend = ("close", "超时")
    return out


GAP = 4


def prep(bars, code, level, bpd, prev_close):
    o, h, l, c = (bars[x].to_numpy(float) for x in ("open", "high", "low", "close"))
    evs, _ = CS.replay(h, l, c, level, gap=GAP)
    ev = {}
    for i, k, stp, name, mok, pi in evs:
        ev.setdefault(i, []).append((k, stp))
    cs, cb = limits(code, o, prev_close)
    day = bars.day.to_numpy()
    ud = pd.unique(day)
    return {"o": o, "h": h, "l": l, "c": c, "atr": atr_of(h, l, c), "ev": ev, "events": evs, "can_sell": cs, "can_buy": cb,
            "stamp": np.where(day < "2023-08-28", 0.001, 0.0005), "day": day, "bpd": bpd,
            "first_ok": ud[min(60, len(ud) - 1)], "group": "first5" if code in FIRST5 else "new5"}


def rand_ev(A, st, en, rng):
    """随机时点：真实信号的数量、方向、止损距离（ATR 倍数）不变，换到随机K线。"""
    real = [(i, k, s) for i, lst in A["ev"].items() if st <= i < en for k, s in lst]
    if not real:
        return {}
    idx = rng.integers(st, en - 1, size=len(real))
    out = {}
    for j, (i, k, s) in zip(idx, real):
        dist = abs(A["c"][i] - s) / max(A["atr"][i], 1e-9)
        stp = A["c"][j] - dist * A["atr"][j] if k > 0 else A["c"][j] + dist * A["atr"][j]
        out.setdefault(int(j), []).append((k, stp))
    return out


def score_from_ev(A, classes, ev=None):
    ev = A["ev"] if ev is None else ev
    s = np.zeros(len(A["c"]))
    for i, lst in ev.items():
        for k, _ in lst:
            if classes is None or abs(k) in classes:
                s[i] = 100.0 if k < 0 else -100.0       # 卖点 = 看顶 +100，买点 = 看底 −100（与线上分数方向一致）
                break
    return s


def evaluate(D, grp, a, b, classes, mode, reps=20, seed=3):
    rng = np.random.default_rng(seed)
    tot, rnd, yrs, n, wins, hold, why = 0.0, 0.0, 0.0, 0, 0, [], {}
    for code, A in D.items():
        if grp and A["group"] != grp:
            continue
        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
        if len(ii) < 30 * A["bpd"]:
            continue
        st, en = int(ii[0]), int(ii[-1]) + 1
        mb = 15 * A["bpd"]
        if mode == "原著出场":
            P = sim(A["o"], A["c"], A["ev"], A["can_sell"], A["can_buy"], A["stamp"], st, en, mb, classes)
            r = np.array([p[3] for p in P])
            for p in P:
                why[p[4]] = why.get(p[4], 0) + 1
                hold.append((p[2] - p[1]) / A["bpd"])
            for _ in range(reps):
                Pr = sim(A["o"], A["c"], rand_ev(A, st, en, rng), A["can_sell"], A["can_buy"], A["stamp"], st, en, mb, classes)
                rnd += sum(p[3] for p in Pr) / reps
        else:
            sc = score_from_ev(A, classes)
            k, op, cl, r, _ = run_pairs(A["o"], A["c"], A["atr"], sc, A["can_sell"], A["can_buy"], A["stamp"], 50, -50,
                                        2.0, 1.5, mb, True, True, st, en)
            hold += list((cl - op) / A["bpd"])
            for _ in range(reps):
                sr = score_from_ev(A, classes, rand_ev(A, st, en, rng))
                rnd += run_pairs(A["o"], A["c"], A["atr"], sr, A["can_sell"], A["can_buy"], A["stamp"], 50, -50,
                                 2.0, 1.5, mb, True, True, st, en)[3].sum() / reps
        tot += r.sum(); n += len(r); wins += int((r > 0).sum())
        yrs += len(np.unique(A["day"][st:en])) / 242
    if yrs == 0:
        return None
    return {"年降成本": round(0.25 * tot / yrs * 100, 2), "比随机": round(0.25 * (tot - rnd) / yrs * 100, 2),
            "对/年": round(n / yrs, 1), "胜率%": round(wins / max(n, 1) * 100, 0),
            "平均持有天": round(float(np.mean(hold)), 1) if hold else None,
            "平仓原因": ",".join(f"{k}{v}" for k, v in sorted(why.items(), key=lambda x: -x[1])) if why else ""}


def load_watch():
    d = pd.read_parquet("/home/claude/w10/bao_daily.parquet")
    d = d[(d.tradestatus == "1") & (d.volume > 0) & (d.date < "2026-11-27")].sort_values(["code", "date"])
    m = pd.read_parquet("/home/claude/w10/min5.parquet")
    m = m[(m.volume > 0) & (m.date < "2026-11-27")].copy()
    t = m.time.astype(int); hm = (t // 100) * 60 + t % 100
    m["sm"] = np.where(t <= 1130, hm - 570, 120 + hm - 780)
    data = {}
    daily = {c: g.reset_index(drop=True).assign(day=lambda x: x.date) for c, g in d.groupby("code")}
    pcs = {c: dict(zip(g.date, g.close.shift(1))) for c, g in daily.items()}
    for lv in ("bi", "seg"):
        data[("日K", lv)] = {c: prep(g, c, lv, 1, g.close.shift(1).to_numpy()) for c, g in daily.items()}
        print("日K", lv, "就绪", flush=True)
    for tfm in (30, 60):
        mm = m.assign(b=np.ceil(m.sm / tfm).astype(int))
        bars = mm.groupby(["code", "date", "b"], sort=True).agg(open=("open", "first"), high=("high", "max"), low=("low", "min"),
                                                                close=("close", "last")).reset_index()
        for lv in (("bi", "seg") if tfm == 30 else ("seg",)):
            S = {}
            for c, g in bars.groupby("code"):
                g = g.reset_index(drop=True).assign(day=lambda x: x.date)
                prev = g.day.map(pcs[c]).to_numpy(float)
                S[c] = prep(g, c, lv, 240 // tfm, prev)
            data[(f"{tfm}分钟", lv)] = S
            print(tfm, lv, "就绪", flush=True)
    return data


def v2_baseline():
    """线上缠论 v2（日K）同样三组的结果，作为对照。"""
    W = X.watch_data()
    rows = {}
    for nm, grp, a, b in SETS:
        tot, yrs, n = 0.0, 0.0, 0
        for code, A in W.items():
            if A["group"] != grp:
                continue
            ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
            if len(ii) < 30:
                continue
            st, en = int(ii[0]), int(ii[-1]) + 1
            r = run_pairs(A["o"], A["c"], A["atr"], A["F"]["chan_v2"], A["can_sell"], A["can_buy"], A["stamp"], 40, -40,
                          2.0, 1.5, 15, True, True, st, en)[3]
            tot += r.sum(); n += len(r); yrs += (en - st) / 242
        rows[nm] = (round(0.25 * tot / yrs * 100, 2), round(n / yrs, 1))
    return rows


def main():
    base = v2_baseline()
    print("缠论 v2（日K，线上）", base, flush=True)
    data = load_watch()
    rows = []
    for (tf, lv), D in data.items():
        for mode in ("原著出场", "线上出场"):
            for cname, cls in CLASSES.items():
                row = {"周期": tf, "级别": "笔" if lv == "bi" else "线段", "出场": mode, "买卖点": cname}
                for nm, grp, a, b in SETS:
                    r = evaluate(D, grp, a, b, cls, mode)
                    if r:
                        row[nm] = r["年降成本"]; row[nm + "比随机"] = r["比随机"]; row[nm + "对/年"] = r["对/年"]
                        row[nm + "胜率%"] = r["胜率%"]; row[nm + "持有天"] = r["平均持有天"]
                        if nm == "验证A":
                            row["平仓原因(验证A)"] = r["平仓原因"]
                rows.append(row); print(row, flush=True)
    R = pd.DataFrame(rows)
    R.to_csv("/home/claude/w10/strict_results.csv", index=False)
    # 信号统计
    st = []
    for (tf, lv), D in data.items():
        cnt = {}
        for A in D.values():
            for e in A["events"]:
                cnt[e[3]] = cnt.get(e[3], 0) + 1
        st.append({"周期": tf, "级别": lv, **cnt})
    print(pd.DataFrame(st).to_string(index=False))
    pd.DataFrame(st).to_csv("/home/claude/w10/strict_counts.csv", index=False)


if __name__ == "__main__":
    main()
