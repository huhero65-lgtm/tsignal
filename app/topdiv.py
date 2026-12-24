"""持仓分时图上的 MACD 背离买卖点：顶背离 = 卖、底背离 = 买（底边 2026-12-24 加：价格取倒数、DIF 取负，走同一套规则）。
“顶背离高抛点”（2026-12-23 用户：涨了才高抛，MACD 只要用来判断高抛点；明显的顶背离会跌）。

规则和 app/tresearch9.py 完全一样（scan_day）：
- 背离（V0，高抛点）：价格碰到当天前高（≥ 前高 × 0.999、相隔 ≥ 15 分钟、前高时 DIF > 0），这根的 DIF 不到前高时的 90%；
- 死叉确认（V2）：新高确认成高点、背离成立后 60 分钟内 DIF 下穿 DEA、价格还在今天高点 1 个带宽内；死叉前不久刚金叉过的标“金叉失败”。
分时 / 1 分钟：MACD 每天从开盘重新算（同看盘软件的分时），k = 5；5 分钟K：MACD 连续算，k = 2，画最近 3 天。只用走完的K线。
"""
import numpy as np

from . import intraday
from .tresearch9 import scan_day

PARAMS = {"m1": (5, 15, 15, 60), "m5": (2, 3, 6, 12)}       # k, 两个高点至少隔几根, 金叉失败看几根, 背离后几根内等死叉


def daily_macd(bars):
    """分时口径：每天从开盘重新算 MACD。"""
    dif, dea = [0.0] * len(bars), [0.0] * len(bars)
    days = intraday.split_days(bars)
    pos = {id(b): i for i, b in enumerate(bars)}
    for d in sorted(days):
        idx = [pos[id(b)] for b in days[d]]
        a, b, _ = intraday.macd([bars[i]["close"] for i in idx])
        for j, i in enumerate(idx):
            dif[i], dea[i] = a[j], b[j]
    return dif, dea


def compute(symbol, freq, m1=None, m5=None, closed_until=None):
    if freq not in ("line", "m1", "m5"):
        return {"ok": False, "msg": "顶背离只在分时 / 1 分钟 / 5 分钟图上标"}
    key = "m5" if freq == "m5" else "m1"
    m5 = m5 if m5 is not None else intraday.fetch(symbol, "m5")
    bars = m5 if key == "m5" else (m1 if m1 is not None else intraday.fetch(symbol, "m1"))
    days = intraday.split_days(bars)
    if not days:
        return {"ok": False, "msg": "还没有分钟K"}
    ds = sorted(days)
    day = ds[-1]
    cu = closed_until if closed_until is not None else intraday._closed_until(day)
    bars = [b for b in bars if b["dt"][:10] < day or not cu or b["dt"][11:16] <= cu]
    if not bars:
        return {"ok": True, "events": [], "pending": None}
    o, h, l, c = (np.array([b[x] for b in bars], float) for x in ("open", "high", "low", "close"))
    if key == "m5":
        a, b, _ = intraday.macd(list(c))
    else:
        a, b = daily_macd(bars)
    dif, dea = np.array(a), np.array(b)
    tt = [b_["dt"][11:16] for b_ in bars]
    dd = [b_["dt"][:10] for b_ in bars]
    m5days = intraday.split_days(m5)
    m5ds = sorted(m5days)
    k, gap, gwin, hold = PARAMS[key]
    shown = sorted(set(dd))[-(3 if key == "m5" else 1):]
    events, pending = [], None
    for d in shown:
        ids = [i for i in range(len(bars)) if dd[i] == d]
        prev = [m5days[x] for x in m5ds if x < d][-5:]
        band, _ = intraday.band_of(prev)
        times = [tt[i] for i in ids]
        for side, O_, H_, L_, C_, df, de, px, sg in (("top", o, h, l, c, dif, dea, h, 1), ("bottom", 1 / o, 1 / l, 1 / h, 1 / c, -dif, -dea, l, -1)):
            info = {}
            hits = scan_day(O_, H_, L_, C_, df, de, ids, times, band, k, gap, gwin, hold, info)
            pt = lambda p: {"t": times[p[0]], "price": round(float(px[ids[p[0]]]), 3), "dif_t": times[p[3]], "dif": round(float(sg * p[2]), 4)}  # noqa: E731
            w = lambda p: float(sum(bars[ids[x]].get("vol") or 0 for x in range(max(0, p[0] - k), p[0] + 1)))  # noqa: E731  只用到高点那根，不看后面
            # V0 = 价格碰到前高、这根 DIF 不到前高时的 90%：背离，可以高抛（用户：明显背离了就可以卖，不一定等死叉）；V2 = 之后死叉确认
            for v, kind in (("V0", "背离"), ("V2", "死叉确认")):
                if v not in hits or not info.get(v):
                    continue
                i = hits[v]
                p1, p2 = info[v]["p1"], info[v]["p2"]
                v1, v2 = w(p1), w(p2)
                events.append({"d": d, "t": tt[i], "price": round(float(c[i]), 3), "var": v, "side": side,
                               "kind": ("金叉失败" if side == "top" else "死叉失败") if v == "V2" and hits.get("V3") == i else kind if side == "top" else {"背离": "底背离", "死叉确认": "金叉确认"}[kind],
                               "p1": pt(p1), "p2": pt(p2), "dif_ratio": round(float(p2[2] / p1[2]), 3) if p1[2] else None,
                               "vol_ratio": round(v2 / v1, 3) if v1 > 0 else None})
            arm = info.get("armed")
            if side == "top" and d == day and arm and not any(e["side"] == side and e["d"] == day and e["var"] == "V2" for e in events):
                m_now = len(ids) - 1
                if m_now <= arm["until"]:
                    pending = {"since": times[arm["confirmed"]], "p1": times[arm["p1"][0]], "p2": times[arm["p2"][0]],
                               "dif_ratio": round(float(arm["p2"][2] / arm["p1"][2]), 3) if arm["p1"][2] else None,
                               "until": times[min(arm["until"], len(times) - 1)] if arm["until"] < len(times) else None}
    events.sort(key=lambda e: (e["d"], e["t"]))
    return {"ok": True, "events": events, "pending": pending, "freq": key}
