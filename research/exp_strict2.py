"""严格版缠论第二轮（2026-12-01）：
B. 背驰加原著辅助条件：一类 / 类一买卖点要求
   - below0：一买在 MACD 黄白线 0 轴下（一卖在 0 轴上）（MACD 定律）；
   - zero_pull：中枢 B 期间黄白线回拉 0 轴附近（穿越 0 轴，或离 0 轴不超过 a+A+b+B+c 期间最大偏离的 15%）；
   - bar_peak：c 段红绿柱最高（低）点低于比较段（柱子高度变低 = 次级别背驰）；
   - sub_div：次级别笔背驰（线段级别看 c 段内部最后一笔；日K笔级别看 c 段期间的 30 分钟笔）。
A. 多级别联立（"大级别一买 + 本级别二买 + 次级别二买"）：
   L1 日K笔 一买/类一买 → 10 个交易日内 30 分钟笔 二买或三买入场；
   L2 日K笔 一买/类一买 → 30 分钟笔 二买 → 1 天内 5 分钟笔 二买或三买入场；
   L3 30 分钟线段 一买/类一买 → 5 个交易日内 5 分钟笔 二买或三买入场；卖点镜像。
出场：入场级别出现反向买卖点（任何一类）、入场买卖点失效（止损价）、最长 15 个交易日；下一根K线开盘成交，成本同 engine2。
随机对照：入场时点随机（数量、方向、止损距离 ATR 倍数不变），出场规则相同，20 次平均。
数据：自选 10 只；日K 为 baostock 前复权（B 部分用全部历史），分钟线由 5 分钟线合成（2020 年起）。另做全市场日K（B 部分）。

  python research/exp_strict2.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "research"))
import chan_strict as CS  # noqa: E402
import exp_strict as E  # noqa: E402
from engine2 import COMM, SLIP  # noqa: E402

SETS = E.SETS
FILTERS = {"不加条件": [], "0轴下(上)": ["below0"], "回拉0轴": ["zero_pull"], "柱子变短": ["bar_peak"], "次级别笔背驰": ["sub_div"],
           "全部条件": ["below0", "zero_pull", "bar_peak", "sub_div"]}


def sim2(A, openers, st, en, max_bars):
    """openers: dict 下标 -> (方向 ±1, 止损价)；平仓用 A["ev"] 里的反向买卖点（任何一类）。"""
    o, c, cs, cb, stamp, ev = A["o"], A["c"], A["can_sell"], A["can_buy"], A["stamp"], A["ev"]
    out = []
    state = 0; pend = None; entry = 0.0; ei = 0; si = 0; stop = 0.0
    for i in range(st, en):
        if pend is not None:
            if pend in (-1, 1) and (cs[i] if pend == -1 else cb[i]):
                entry = o[i] * (1 - SLIP) if pend == -1 else o[i] * (1 + SLIP); state = pend; ei = i; pend = None
            elif pend == "close" and (cb[i] if state == -1 else cs[i]):
                if state == -1:
                    px = o[i] * (1 + SLIP); r = (entry * (1 - COMM - stamp[ei]) - px * (1 + COMM)) / entry
                else:
                    px = o[i] * (1 - SLIP); r = (px * (1 - COMM - stamp[i]) - entry * (1 + COMM)) / entry
                out.append((state, ei, i, r)); state = 0; pend = None
                continue
        if pend is not None or i == en - 1:
            continue
        if state == 0:
            if i in openers:
                pend, stop = openers[i]; si = i
        else:
            opp = [e for e in ev.get(i, []) if (e[0] < 0 if state == 1 else e[0] > 0)]
            if opp:
                pend = "close"
            elif (state == 1 and c[i] < stop) or (state == -1 and c[i] > stop):
                pend = "close"
            elif i - si >= max_bars:
                pend = "close"
    return out


def rand_openers(A, openers, st, en, rng):
    real = [(i, d, s) for i, (d, s) in openers.items() if st <= i < en]
    out = {}
    if not real:
        return out
    for j, (i, d, s) in zip(rng.integers(st, en - 1, size=len(real)), real):
        dist = abs(A["c"][i] - s) / max(A["atr"][i], 1e-9)
        out[int(j)] = (d, A["c"][j] - dist * A["atr"][j] if d > 0 else A["c"][j] + dist * A["atr"][j])
    return out


def run(D, open_map, grp, a, b, reps=20, seed=5):
    """open_map: {code: openers}。返回 年降成本、比随机、对/年、胜率、笔数。"""
    rng = np.random.default_rng(seed)
    tot, rnd, yrs, n, w = 0.0, 0.0, 0.0, 0, 0
    for code, A in D.items():
        if grp and A["group"] != grp:
            continue
        ii = np.flatnonzero((A["day"] >= max(a, A["first_ok"])) & (A["day"] <= b))
        if len(ii) < 30 * A["bpd"]:
            continue
        st, en = int(ii[0]), int(ii[-1]) + 1
        ops = open_map.get(code, {})
        P = sim2(A, ops, st, en, 15 * A["bpd"])
        r = np.array([p[3] for p in P]); tot += r.sum(); n += len(r); w += int((r > 0).sum())
        for _ in range(reps):
            rnd += sum(p[3] for p in sim2(A, rand_openers(A, ops, st, en, rng), st, en, 15 * A["bpd"])) / reps
        yrs += len(np.unique(A["day"][st:en])) / 242
    if yrs == 0:
        return {}
    return {"年降成本": round(0.25 * tot / yrs * 100, 2), "比随机": round(0.25 * (tot - rnd) / yrs * 100, 2),
            "对/年": round(n / yrs, 2), "胜率%": round(w / max(n, 1) * 100), "笔数": n}


def class1_openers(A, need, codes=(1, 4)):
    ops = {}
    for i, k, stp, name, fl, pi in A["events"]:
        if abs(k) not in codes:
            continue
        ok = True
        for f in need:
            v = fl.get(f)
            if v is None or not v:
                ok = False
        if ok and i not in ops:
            ops[i] = (1 if k > 0 else -1, stp)
    return ops


def add_sub30(Dd, D30):
    """日K笔级别一类 / 类一：用 c 段期间的 30 分钟笔判断次级别背驰，写进 flags["sub_div"]。2020 年前没有分钟线，记 None。"""
    for code, A in Dd.items():
        M = D30.get(code)
        if M is None:
            continue
        S = CS.Strokes()
        for i in range(len(M["c"])):
            S.add(i, M["h"][i], M["l"][i])
        pts = S.pts
        pday = np.array([M["day"][p[2]] for p in pts])
        _, hist = CS.macd(M["c"])
        for e in A["events"]:
            fl = e[4]
            if abs(e[1]) not in (1, 4) or "c0" not in fl:
                continue
            d0, d1 = A["day"][fl["c0"]], A["day"][fl["c1"]]
            if d0 < M["day"][0]:
                continue
            ks = [k for k in range(len(pts)) if d0 <= pday[k] <= d1]
            want = -1 if e[1] > 0 else 1          # 买点看底（−1）
            ends = [k for k in ks if pts[k][0] == want and k >= 1]
            if len(ends) < 2:
                fl["sub_div"] = False; continue
            k2, k1 = ends[-1], ends[-2]
            d = -1 if e[1] > 0 else 1
            a2 = CS.area(hist, pts[k2 - 1][2], pts[k2][2], d); a1 = CS.area(hist, pts[k1 - 1][2], pts[k1][2], d)
            beyond = (pts[k2][1] < pts[k1][1]) if d == -1 else (pts[k2][1] > pts[k1][1])
            fl["sub_div"] = bool(beyond and a2 < a1)


def load_5m():
    m = pd.read_parquet("/home/claude/w10/min5.parquet")
    m = m[(m.volume > 0) & (m.date < "2026-11-27")].sort_values(["code", "date", "time"])
    d = pd.read_parquet("/home/claude/w10/bao_daily.parquet")
    d = d[(d.tradestatus == "1") & (d.volume > 0)].sort_values(["code", "date"])
    pcs = {c: dict(zip(g.date, g.close.shift(1))) for c, g in d.groupby("code")}
    out = {}
    for c, g in m.groupby("code"):
        g = g.reset_index(drop=True).assign(day=lambda x: x.date)
        out[c] = E.prep(g, c, "bi", 48, g.day.map(pcs[c]).to_numpy(float))
        out[c]["ts"] = (g.date + " " + g.time).to_numpy()
        print("5分钟", c, len(out[c]["events"]), flush=True)
    return out


def bar_ts(A, bpd):
    """各周期每根K线的结束时刻字符串，用于跨级别对齐。日K = 日期 + 1500。"""
    if "ts" in A:
        return A["ts"]
    return np.array([f"{d} 1500" for d in A["day"]]) if bpd == 1 else None


def nest(big, mid_codes, small, small_codes, win_days, big_codes=(1, 4), big_need=(), mid=None, mid_win_bars=None):
    """联立入场：big 级别出现 big_codes（方向 d）之后 win_days 个交易日内，small 级别出现同方向 small_codes 的买卖点即入场（small 的下一根开盘）。
    mid 不为空时三级：big → mid（mid_codes，win_days 内）→ small（small_codes，mid 信号后 mid_win_bars 根 small K线内）。
    返回 {small 下标: (方向, 止损价)}，止损价用 small 级别买卖点自身的止损价。"""
    ops = {}
    big_ev = []
    for i, k, stp, name, fl, pi in big["events"]:
        if abs(k) in big_codes and all(fl.get(f) for f in big_need):
            big_ev.append((big["tsx"][i], big["day"][i], 1 if k > 0 else -1, stp))
    days_all = np.unique(small["day"])
    s_ts = small["tsx"]
    s_events = [(i, k, stp) for i, k, stp, name, fl, pi in small["events"]]
    if mid is not None:
        m_events = [(mid["tsx"][i], 1 if k > 0 else -1, k) for i, k, stp, name, fl, pi in mid["events"] if abs(k) in mid_codes]
    for ts0, day0, d, bstp in big_ev:
        j = np.searchsorted(days_all, day0)
        if j >= len(days_all):
            continue
        day_end = days_all[min(len(days_all) - 1, j + win_days)]
        if mid is None:
            for i, k, stp in s_events:
                if s_ts[i] > ts0 and small["day"][i] <= day_end and abs(k) in small_codes and (1 if k > 0 else -1) == d:
                    if i not in ops:
                        ops[i] = (d, stp)
                    break
        else:
            mts = [t for t, dd, k in m_events if t > ts0 and t[:10] <= day_end and dd == d]
            if not mts:
                continue
            t1 = mts[0]
            i1 = np.searchsorted(s_ts, t1, side="right")
            for i, k, stp in s_events:
                if i >= i1 and i < i1 + mid_win_bars and abs(k) in small_codes and (1 if k > 0 else -1) == d:
                    if i not in ops:
                        ops[i] = (d, stp)
                    break
    return ops


def main():
    data = E.load_watch()
    D5 = load_5m()
    for (tf, lv), D in data.items():
        for code, A in D.items():
            A["tsx"] = bar_ts(A, A["bpd"]) if A["bpd"] == 1 else None
    # 30/60 分钟的K线结束时刻：按每天根数推出
    for (tf, lv), D in data.items():
        if tf == "日K":
            continue
        n = int(tf.replace("分钟", ""))
        ends = {30: ["1000", "1030", "1100", "1130", "1330", "1400", "1430", "1500"], 60: ["1030", "1130", "1400", "1500"]}[n]
        for code, A in D.items():
            day = A["day"]; pos = np.zeros(len(day), int)
            for x in range(1, len(day)):
                pos[x] = pos[x - 1] + 1 if day[x] == day[x - 1] else 0
            A["tsx"] = np.array([f"{d} {ends[min(p, len(ends) - 1)]}" for d, p in zip(day, pos)])
    for A in D5.values():
        A["tsx"] = A["ts"]
    add_sub30(data[("日K", "bi")], data[("30分钟", "bi")])
    rows = []
    # ---------- B. 背驰辅助条件
    for key in [("日K", "bi"), ("30分钟", "bi"), ("30分钟", "seg"), ("60分钟", "seg")]:
        D = data[key]
        for codes, cname in (((1, 4), "一类+类一"), ((1,), "一类")):
            for fname, need in FILTERS.items():
                if fname == "次级别笔背驰" and key == ("30分钟", "bi"):
                    continue
                om = {c: class1_openers(A, need, codes) for c, A in D.items()}
                row = {"部分": "B 背驰条件", "组合": f"{key[0]}{'笔' if key[1] == 'bi' else '线段'} {cname}", "条件": fname}
                allp = []
                for nm, grp, a, b in SETS:
                    r = run(D, om, grp, a, b)
                    row[nm] = r.get("年降成本"); row[nm + "比随机"] = r.get("比随机"); row[nm + "对/年"] = r.get("对/年")
                    allp.append(r)
                row["笔数合计"] = sum(r.get("笔数", 0) for r in allp)
                row["胜率%"] = round(np.average([r.get("胜率%", 0) for r in allp], weights=[max(r.get("笔数", 0), 1e-9) for r in allp]))
                rows.append(row); print(row, flush=True)
    # ---------- A. 多级别联立
    Dd, D30b, D30s = data[("日K", "bi")], data[("30分钟", "bi")], data[("30分钟", "seg")]
    configs = []
    configs.append(("L1 日K一买/类一 → 30分钟二买/三买", D30b, {c: nest(Dd[c], None, D30b[c], (2, 3), 10) for c in D30b}))
    configs.append(("L1' 日K一买/类一(全部背驰条件) → 30分钟二买/三买", D30b,
                    {c: nest(Dd[c], None, D30b[c], (2, 3), 10, big_need=("below0", "zero_pull", "bar_peak")) for c in D30b}))
    configs.append(("L1'' 日K一买/类一 → 30分钟一二三类任一", D30b, {c: nest(Dd[c], None, D30b[c], (1, 2, 3, 4), 10) for c in D30b}))
    configs.append(("L2 日K一买/类一 → 30分钟二买 → 5分钟二买/三买", D5,
                    {c: nest(Dd[c], (2,), D5[c], (2, 3), 10, mid=D30b[c], mid_win_bars=48) for c in D5}))
    configs.append(("L3 30分钟线段一买/类一 → 5分钟二买/三买", D5, {c: nest(D30s[c], None, D5[c], (2, 3), 5) for c in D5}))
    configs.append(("L3' 30分钟线段一买/类一 → 5分钟一二三类任一", D5, {c: nest(D30s[c], None, D5[c], (1, 2, 3, 4), 5) for c in D5}))
    for name, D, om in configs:
        row = {"部分": "A 多级别联立", "组合": name, "条件": ""}
        allp = []
        for nm, grp, a, b in SETS:
            r = run(D, om, grp, a if a > "2020" else "2020-01-02", b)
            row[nm] = r.get("年降成本"); row[nm + "比随机"] = r.get("比随机"); row[nm + "对/年"] = r.get("对/年")
            allp.append(r)
        row["笔数合计"] = sum(r.get("笔数", 0) for r in allp)
        row["胜率%"] = round(np.average([r.get("胜率%", 0) for r in allp], weights=[max(r.get("笔数", 0), 1e-9) for r in allp]))
        rows.append(row); print(row, flush=True)
    R = pd.DataFrame(rows)
    R.to_csv("/home/claude/w10/strict2_results.csv", index=False)
    # 背驰条件的分布（各条件为真的比例）
    st = []
    for key in [("日K", "bi"), ("30分钟", "bi"), ("30分钟", "seg"), ("60分钟", "seg")]:
        fl = [e[4] for A in data[key].values() for e in A["events"] if abs(e[1]) in (1, 4)]
        st.append({"组合": key, "一类+类一个数": len(fl), **{f: round(np.mean([bool(x.get(f)) for x in fl]) * 100) for f in ("below0", "zero_pull", "bar_peak", "sub_div")}})
    print(pd.DataFrame(st).to_string(index=False))


if __name__ == "__main__":
    main()
