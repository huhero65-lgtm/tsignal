"""持仓票 5 分钟K上的量价分和日内做T点（2026-12-23 用户：量价放到持仓股日内T的 5 分钟K线上，按自选股那边的画法展示）。

- 分数：日线量价 v2 模型（indicators/core.py score_composite_v2）原样用到 5 分钟K——把每根走完的 5 分钟K当一根K线算分，
  前 120 根不打分（腾讯给最近 320 根，够用）。
  回测（app/tresearch7.py，2026-12-23，125 只一年 5 分钟K，后半年检验）：照这些点逆着做每轮毛 −0.07%、扣万一 −0.20%，比同一天同方向随机时点差 0.07%；
  顺着做毛 +0.05%、扣万一 −0.08%。都不赚钱，页面上写明“只作参考”。
- 买卖点照自选股页面：分数 ≥ 88 先卖（正T）、≤ −60 先买（反T）；9:45–14:30 才开；下一根开盘成交；
  止盈 1 个带宽（带宽 = max(0.6%, 前 5 天日内振幅中位数 / 4)）、止损 max(1%, 带宽 × 1.5)，14:50 收盘还原；一次只做一轮，一天最多两轮。
- 只用走完的K线；给最近 3 天的（和 5 分钟K图一样）。
"""
import time

import numpy as np
import pandas as pd

from . import intraday

TH = (88, -60)
START = "09:45"
ROUNDS = 2
SHOW_DAYS = 3            # 5 分钟K画最近 3 天（2026-12-23 用户），买卖点也给这 3 天的
_cache = {}


def compute(symbol, m5=None, closed_until=None):
    from indicators import core
    R = intraday.RULES
    m5 = m5 if m5 is not None else intraday.fetch(symbol, "m5")
    days = intraday.split_days(m5)
    if not days:
        return {"ok": False, "msg": "还没有分钟K"}
    ds = sorted(days)
    day = ds[-1]
    cu = closed_until if closed_until is not None else intraday._closed_until(day)
    key = (symbol, len(m5), m5[-1]["dt"], m5[-1]["close"], sum(b["close"] for b in m5[-48:]), cu)
    hit = _cache.get(symbol)
    if hit and hit[0] == key and time.time() - hit[1] < 60:
        return hit[2]
    bars = [b for b in m5 if b["dt"][:10] < day or not cu or b["dt"][11:16] <= cu]
    if len(bars) < core.WARMUP_V2 + 5:
        return {"ok": False, "msg": f"5 分钟K只有 {len(bars)} 根，量价分要至少 {core.WARMUP_V2} 根"}
    df = pd.DataFrame({"date": [b["dt"] for b in bars], "open": [b["open"] for b in bars], "high": [b["high"] for b in bars],
                       "low": [b["low"] for b in bars], "close": [b["close"] for b in bars],
                       "amount": [b["close"] * (b["vol"] or 0) for b in bars]})
    g = core.base_features(df)
    sc = core.score_composite_v2(g)
    o_all = [b["open"] for b in m5]          # 下一根（可能还在走）的开盘价用全部K线取
    o, h, l, c = (np.array([b[k] for b in bars], float) for k in ("open", "high", "low", "close"))
    tt = [b["dt"][11:16] for b in bars]
    dd = [b["dt"][:10] for b in bars]
    show = [d for d in ds if any(x == d for x in dd)][-SHOW_DAYS:]
    out = {"ok": True, "day": day, "thresholds": list(TH), "series": [], "marks": [], "pairs": [], "position": None, "latest": None,
           "rounds": 0}
    nm = {1: ("买", "反T"), -1: ("卖", "正T")}
    for d in show:
        idx = [i for i in range(len(bars)) if dd[i] == d]
        k = ds.index(d)
        band, _ = intraday.band_of([days[x] for x in ds[max(0, k - 5):k]])
        tp, sl = band, max(R["stop_min"], band * R["stop_band"])
        if d == day:
            out.update(band=band, tp=tp, sl=sl)
        out["series"] += [{"d": d, "t": tt[i], "score": round(float(sc[i]), 1)} for i in idx if sc[i] == sc[i]]
        pos, rounds = None, 0

        def close_pos(i, price, why):
            r = (price / pos["p0"] - 1) * pos["side"]
            out["marks"].append({"d": d, "t": tt[i], "kind": "close", "side": "sell" if pos["side"] == 1 else "buy", "price": round(price, 3),
                                 "text": f"量价{'卖' if pos['side'] == 1 else '买'} · {why}"})
            out["pairs"].append({"d": d, "t0": pos["t0"], "p0": round(pos["p0"], 3), "t1": tt[i], "p1": round(price, 3), "ret": r,
                                 "open": False, "dir": nm[pos["side"]][1], "why": why})

        for i in idx:
            t = tt[i]
            if pos and pos["p0"] is not None and i >= pos["fill_i"]:
                s_, p0 = pos["side"], pos["p0"]
                done = None
                if s_ == 1:
                    if l[i] <= p0 * (1 - sl):
                        done = (p0 * (1 - sl), "止损")
                    elif h[i] >= p0 * (1 + tp):
                        done = (p0 * (1 + tp), "止盈")
                else:
                    if h[i] >= p0 * (1 + sl):
                        done = (p0 * (1 + sl), "止损")
                    elif l[i] <= p0 * (1 - tp):
                        done = (p0 * (1 - tp), "止盈")
                if not done and t >= R["force"]:
                    done = (c[i], "收盘还原")
                if done:
                    close_pos(i, *done)
                    pos = None
                continue
            if pos:
                continue
            if rounds >= ROUNDS or not (START <= t <= R["last_open"]):
                continue
            v = sc[i]
            side = -1 if v == v and v >= TH[0] else 1 if v == v and v <= TH[1] else 0
            if not side:
                continue
            p0 = o_all[i + 1] if i + 1 < len(o_all) and m5[i + 1]["dt"][:10] == d else None
            pos = {"side": side, "t0": t, "p0": p0, "fill_i": i + 1, "score": float(v)}
            rounds += 1
            out["marks"].append({"d": d, "t": t, "kind": "open", "side": "sell" if side == -1 else "buy", "price": round(float(c[i]), 3),
                                 "text": f"量价{nm[side][0]} · {nm[side][1]}开 {v:+.0f}"})
        if d == day:
            out["rounds"] = rounds
            if pos:
                s_, p0 = pos["side"], pos["p0"]
                out["position"] = {"dir": nm[s_][1], "t0": pos["t0"], "p0": p0, "score": round(pos["score"], 1),
                                   "tp_price": round(p0 * (1 + tp * s_), 3) if p0 else None,
                                   "sl_price": round(p0 * (1 - sl * s_), 3) if p0 else None}
                if p0 and idx:
                    out["pairs"].append({"d": d, "t0": pos["t0"], "p0": round(p0, 3), "t1": tt[idx[-1]], "p1": round(float(c[idx[-1]]), 3),
                                         "ret": (c[idx[-1]] / p0 - 1) * s_, "open": True, "dir": nm[s_][1]})
    today = [x for x in out["series"] if x["d"] == day]
    out["latest"] = today[-1] if today else None
    _cache[symbol] = (key, time.time(), out)
    return out
