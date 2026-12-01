"""自选日报：每只股票收盘后的结构化分析（2026-12-01 起）。

内容：趋势与位置、量能与历史放量区、筹码分布、关键支撑 / 压力、各指标分数与做T状态、
明日情景推演（5 种走法下主指标会不会出信号）、历史同类情形统计、指标在这只票上的历史表现、规则生成的一句话观点。

不做"明天涨 / 跌"的预测：研究表明没有方法能可靠预测涨跌（docs/strategy.md 4.10~4.18），
所以只给"如果明天怎样走，系统会怎样"的情景，以及这只票历史上类似处境之后的涨跌统计。
数据只用库里已有的收盘日K（与收盘算分同一份），不额外请求行情。
"""
import datetime as dt
import json
import logging

import numpy as np
import pandas as pd

import indicators as ind
from indicators import INDICATORS
from indicators.chip import chip_dist

from . import db, engine, params, store
from .signals import DIRECTION_NAMES, REASON_NAMES

log = logging.getLogger("tsignal.report")
VERSION = "2"


def _r(x, n=2):
    return None if x is None or (isinstance(x, float) and not np.isfinite(x)) else round(float(x), n)


def _ma(c, n):
    return float(c[-n:].mean()) if len(c) >= n else None


def volume_zones(g, lookback=120, top=2):
    """最近 lookback 天里的放量区：成交额 ≥ 60 日中位数 2.5 倍的日子，间隔 ≤ 3 天的连成一段。
    返回 [{start, end, amount_yi, vwap, low, high}]，按成交额从大到小取前 top 段。"""
    a = g["amount"].to_numpy(float)
    med = pd.Series(a).rolling(60, min_periods=20).median().shift(1).to_numpy()
    n = len(g)
    s0 = max(0, n - lookback)
    hot = [i for i in range(s0, n) if np.isfinite(med[i]) and med[i] > 0 and a[i] >= 2.5 * med[i]]
    zones, cur = [], []
    for i in hot:
        if cur and i - cur[-1] > 3:
            zones.append(cur); cur = []
        cur.append(i)
    if cur:
        zones.append(cur)
    out = []
    o, h, l, c = (g[x].to_numpy(float) for x in ("open", "high", "low", "close"))
    for z in zones:
        avgp = (o[z] + h[z] + l[z] + c[z]) / 4
        vol = a[z] / avgp
        out.append({"start": str(g.date.iat[z[0]]), "end": str(g.date.iat[z[-1]]), "days": len(z),
                    "amount_yi": _r(a[z].sum() / 1e8, 1), "vwap": _r(a[z].sum() / vol.sum()),
                    "low": _r(float(np.percentile(avgp, 10))), "high": _r(float(np.percentile(avgp, 90)))})
    out.sort(key=lambda x: -x["amount_yi"])
    return out[:top]


def chips(g):
    if "turnover" not in g.columns or g["turnover"].isna().all():
        return None
    h, l, c, o = (g[x].to_numpy(np.float64) for x in ("high", "low", "close", "open"))
    w, dev, conc, ab, be, grid, ch = chip_dist(h, l, c, (o + h + l + c) / 4, g["turnover"].fillna(0).to_numpy(np.float64),
                                               g["atr"].fillna(0).to_numpy(np.float64))
    s = ch.sum()
    if s <= 0:
        return None
    p = ch / s
    px = c[-1]
    return {"winner": _r(w[-1] * 100, 1), "avg_cost": _r((grid * p).sum()), "conc": _r(conc[-1] * 100, 1),
            "above10": _r(p[(grid > px) & (grid <= px * 1.10)].sum() * 100, 1),
            "below10": _r(p[(grid <= px) & (grid >= px * 0.90)].sum() * 100, 1),
            "cost_dev_atr": _r(dev[-1])}


def key_levels(g, zones, chip):
    """关键位：60 日高低、近 20 日波段高低、均线、放量区均价、筹码平均成本。各取离现价最近的 2 个。"""
    c = g["close"].to_numpy(float); px = c[-1]
    cand = []
    hh = float(g.high.tail(60).max()); ll = float(g.low.tail(60).min())
    cand += [(hh, "60日最高"), (ll, "60日最低")]
    cand += [(float(g.high.tail(20).max()), "20日最高"), (float(g.low.tail(20).min()), "20日最低")]
    for n in (10, 20, 60):
        m = _ma(c, n)
        if m:
            cand.append((m, f"{n}日线"))
    for z in zones:
        cand.append((z["vwap"], f"{z['start'][5:]}~{z['end'][5:]} 放量区均价"))
    if chip and chip.get("avg_cost"):
        cand.append((chip["avg_cost"], "筹码平均成本"))
    up = sorted([x for x in cand if x[0] > px * 1.002], key=lambda x: x[0])
    dn = sorted([x for x in cand if x[0] < px * 0.998], key=lambda x: -x[0])

    def dedup(xs):
        out = []
        for v, nm in xs:
            if out and abs(v / out[-1][0] - 1) < 0.01:
                out[-1] = (out[-1][0], out[-1][1] + "、" + nm)
                continue
            out.append((v, nm))
        return [{"price": _r(v), "name": nm, "dist": _r((v / px - 1) * 100, 1)} for v, nm in out[:2]]
    return {"resist": dedup(up), "support": dedup(dn)}


def scenarios(bars, anchor, k_main, state_before):
    """5 种明日走法（按今天的高低点和 ATR 构造），看主指标会出什么信号。"""
    last = bars.iloc[-1]
    g0 = ind.compute_all(bars[["date", "open", "high", "low", "close", "amount"] + (["turnover"] if "turnover" in bars.columns else [])])
    A = float(g0["atr"].iat[-1]) or float(last.close) * 0.03
    H, L, C = float(last.high), float(last.low), float(last.close)
    nxt = _next_day(str(last.date))
    o1 = min(C, H - 0.25 * A)
    S = {   # 名称: (开, 高, 低, 收)
        "冲不过今日高点、回落跌破今日低点": (o1, H - 0.05 * A, L - 0.1 * A, max(L - 0.1 * A, o1 - 0.3 * A)),
        "低开继续下跌（跌约 1.3 倍 ATR）": (C - 0.2 * A, min(C, H - 0.05 * A), C - 1.6 * A, C - 1.3 * A),
        "在今日高低点之内窄幅震荡": (C, min(H, C + 0.3 * A), max(L, C - 0.3 * A), C),
        "放量上涨、突破今日高点": (C + 0.1 * A, max(H, C) + 1.0 * A, C - 0.1 * A, max(H, C) + 0.8 * A),
        "不破今日低点、收涨": (C, H + 0.1 * A, L + 0.05 * A, C + 0.6 * A),
    }
    out = []
    amt = float(bars.amount.tail(5).mean())
    for name, (o, h, l, c) in S.items():
        h = max(h, o, c); l = min(l, o, c)
        row = {"date": nxt, "open": o, "high": h, "low": l, "close": c, "amount": amt}
        if "turnover" in bars.columns:
            row["turnover"] = float(bars.turnover.tail(5).mean())
        b2 = pd.concat([bars, pd.DataFrame([row])], ignore_index=True)
        try:
            res = engine.compute(b2, anchor)
        except Exception:          # noqa: BLE001
            continue
        g = res["g"]
        sc = float(g["score_" + k_main].iat[-1]) if pd.notna(g["score_" + k_main].iat[-1]) else 0.0
        evs = [e for e in res["events"][k_main] if e.date == nxt]
        if evs:
            e = evs[-1]
            act = f"{DIRECTION_NAMES.get(e.direction, '')}{'开仓' if e.role == 'open' else '平仓'}："
            act += ("卖出" if e.side == "sell" else "买入")
            if e.role == "close" and e.reason:
                act += f"（{REASON_NAMES.get(e.reason, e.reason)}）"
        else:
            act = "无信号"
        out.append({"name": name, "bar": [_r(o), _r(h), _r(l), _r(c)], "chg": _r((c / C - 1) * 100, 1),
                    "score": _r(sc, 0), "action": act})
    return out


def _next_day(d):
    x = dt.date.fromisoformat(d) + dt.timedelta(days=1)
    while x.weekday() >= 5:
        x += dt.timedelta(days=1)
    return x.isoformat()


def history_like(g, exclude=20):
    """历史同类情形：这只票过去 60 日区间位置相差 ≤ 10 个百分点、20 日涨跌方向相同的日子，之后 5 / 10 天的表现。"""
    c = g["close"].to_numpy(float)
    pos = g["pos60"].to_numpy(float)
    r20 = np.r_[np.full(20, np.nan), c[20:] / c[:-20] - 1]
    n = len(c)
    if n < 200 or not np.isfinite(pos[-1]) or not np.isfinite(r20[-1]):
        return None
    idx = np.arange(60, n - exclude - 10)
    m = (np.abs(pos[idx] - pos[-1]) <= 0.10) & (np.sign(r20[idx]) == np.sign(r20[-1]))
    sel = idx[m]
    if len(sel) < 20:
        return {"n": int(len(sel))}
    f5 = c[sel + 5] / c[sel] - 1; f10 = c[sel + 10] / c[sel] - 1
    a5 = c[idx + 5] / c[idx] - 1; a10 = c[idx + 10] / c[idx] - 1
    return {"n": int(len(sel)), "ret5": _r(f5.mean() * 100), "up5": _r((f5 > 0).mean() * 100, 0),
            "ret10": _r(f10.mean() * 100), "up10": _r((f10 > 0).mean() * 100, 0),
            "all_ret5": _r(a5.mean() * 100), "all_up5": _r((a5 > 0).mean() * 100, 0),
            "all_ret10": _r(a10.mean() * 100), "all_up10": _r((a10 > 0).mean() * 100, 0)}


def view(d):
    """规则生成的一句话观点（不是预测）。"""
    pos, ch, trend = d["position"]["pos60"], d.get("chip") or {}, d["trend"]["align"]
    w = ch.get("winner")
    vr = d["volume"]["ratio5"]
    lines = []
    if pos is not None and pos >= 70 and w is not None and w >= 85:
        lines.append("处在近期高位、获利盘很重：短线获利了结压力大，适合逢高正T，不宜追高。")
    elif pos is not None and pos >= 70:
        lines.append("处在近期高位：留意冲高乏力（长上影、量缩）时的正T机会。")
    elif pos is not None and pos <= 30 and w is not None and w <= 20:
        lines.append("处在近期低位、套牢盘很重：等止跌信号（底分型、缩量企稳）再考虑反T，不急于抄底。")
    elif pos is not None and pos <= 30:
        lines.append("处在近期低位：关注底分型和缩量企稳，偏向反T（先买后卖）。")
    else:
        lines.append("处在区间中部：方向不明，按信号做，没有信号就不动。")
    if trend == "多头排列" and vr is not None and vr >= 1.3:
        lines.append("均线多头且放量，趋势在加强，正T要防卖飞，跌回 10 日线以下再看弱。")
    elif trend == "空头排列" and vr is not None and vr >= 1.3:
        lines.append("均线空头且放量下跌，反T要等止跌，别急着接。")
    for z in d["volume"]["zones"]:
        px = d["close"]
        if z["low"] and z["high"] and z["low"] * 0.99 <= px <= z["high"] * 1.01:
            lines.append(f"现价在 {z['start'][5:]}~{z['end'][5:]} 放量区（均价 {z['vwap']}）里，这一带有压力或支撑，容易反复。")
            break
    return lines


def build(symbol):
    bars = store.load_bars(symbol)
    if len(bars) < 80:
        return None
    bars = store.with_turnover(symbol, bars, refresh=False)
    st = db.q1("SELECT anchor_date FROM stocks WHERE symbol=?", (symbol,))
    anchor = st["anchor_date"] if st else None
    g = ind.compute_all(bars[["date", "open", "high", "low", "close", "amount"] + (["turnover"] if "turnover" in bars.columns else [])])
    c = g["close"].to_numpy(float); a = g["amount"].to_numpy(float)
    px = c[-1]
    k_main = params.main_indicator()
    ma = {n: _ma(c, n) for n in (5, 10, 20, 60)}
    if all(ma.values()):
        align = "多头排列" if ma[5] > ma[10] > ma[20] else ("空头排列" if ma[5] < ma[10] < ma[20] else "均线缠绕")
    else:
        align = "数据不足"
    a20 = a[-21:-1].mean() if len(a) > 21 else np.nan
    hot = 0
    for i in range(len(a) - 1, max(0, len(a) - 30), -1):
        base = a[max(0, i - 20):i].mean()
        if base > 0 and a[i] >= 1.5 * base:
            hot += 1
        else:
            break
    zones = volume_zones(g)
    chip = chips(g)
    hh, ll = float(g.high.tail(60).max()), float(g.low.tail(60).min())
    tr = db.q1("SELECT * FROM track WHERE symbol=? AND indicator=?", (symbol, k_main))
    track = None
    if tr and tr["state"] in ("short", "long"):
        track = {"state": tr["state"], "direction": DIRECTION_NAMES.get(tr["state"]), "open_date": tr["sell_date"],
                 "base": _r(tr["base"]), "tp": _r(tr["tp_price"]), "sl": _r(tr["sl_price"]),
                 "days_used": tr["days_used"], "max_days": tr["max_days"]}
    sig = db.q("SELECT side,direction,role,reason,score FROM signal WHERE symbol=? AND indicator=? AND date=?",
               (symbol, k_main, str(g.date.iat[-1])))
    ev = db.q1("SELECT ann_excess, winrate, rounds_py, years FROM evaluation WHERE symbol=? AND indicator=?", (symbol, k_main))
    scores = []
    for k in params.enabled_indicators():
        s = g["score_" + k].iat[-1]
        scores.append({"k": k, "name": params.short(k), "score": _r(s, 0) if pd.notna(s) else None, "label": ind.label(s, k),
                       "main": k == k_main})
    d = {
        "symbol": symbol, "name": store.name_of(symbol), "date": str(g.date.iat[-1]), "close": _r(px),
        "chg": _r((px / c[-2] - 1) * 100), "ret5": _r((px / c[-6] - 1) * 100, 1) if len(c) > 6 else None,
        "ret20": _r((px / c[-21] - 1) * 100, 1) if len(c) > 21 else None,
        "trend": {"align": align, "ma": {str(n): _r(v) for n, v in ma.items()}, "above_ma60": bool(ma[60] and px > ma[60])},
        "position": {"high60": _r(hh), "low60": _r(ll), "pos60": _r((px - ll) / (hh - ll) * 100, 0) if hh > ll else None,
                     "to_high": _r((hh / px - 1) * 100, 1), "to_low": _r((ll / px - 1) * 100, 1)},
        "volume": {"amount_yi": _r(a[-1] / 1e8), "ratio5": _r(a[-1] / a[-6:-1].mean()) if len(a) > 6 else None,
                   "ratio20": _r(a[-1] / a20) if np.isfinite(a20) and a20 > 0 else None, "hot_days": hot,
                   "turnover": _r(float(g["turnover"].iat[-1]) * 100, 1) if "turnover" in g.columns and pd.notna(g["turnover"].iat[-1]) else None,
                   "zones": zones},
        "chip": chip, "main": k_main, "main_name": params.short(k_main), "scores": scores, "track": track,
        "today_signals": [dict(x) for x in sig], "levels": key_levels(g, zones, chip),
        "evaluation": dict(ev) if ev else None, "history": history_like(g),
        "bars": [[str(r.date), _r(r.open), _r(r.high), _r(r.low), _r(r.close), _r(r.amount / 1e8, 2)] for r in g.tail(120).itertuples()],
    }
    try:
        d["scenarios"] = scenarios(bars, anchor, k_main, track)
    except Exception:              # noqa: BLE001
        log.exception("情景推演失败 %s", symbol)
        d["scenarios"] = []
    d["view"] = view(d)
    return d


def generate(symbols=None):
    """生成全部股票（默认：所有用户自选并集）的日报，按各自最后一根日K的日期存。返回 (成功数, 日期集合)。"""
    syms = symbols or store.universe()
    ok, dates = 0, set()
    for s in syms:
        try:
            d = build(s)
        except Exception:          # noqa: BLE001
            log.exception("日报失败 %s", s)
            continue
        if not d:
            continue
        db.ex("INSERT OR REPLACE INTO report(date,symbol,data,version,created_at) VALUES(?,?,?,?,datetime('now','localtime'))",
              (d["date"], s, json.dumps(d, ensure_ascii=False), VERSION))
        ok += 1; dates.add(d["date"])
    return ok, dates


def dates(limit=30):
    return [r["date"] for r in db.q("SELECT DISTINCT date FROM report ORDER BY date DESC LIMIT ?", (limit,))]


def load(date, symbols):
    if not symbols:
        return []
    qs = ",".join("?" * len(symbols))
    rows = db.q(f"SELECT data FROM report WHERE date=? AND symbol IN ({qs})", (date, *symbols))
    out = [json.loads(r["data"]) for r in rows]
    order = {s: i for i, s in enumerate(symbols)}
    out.sort(key=lambda d: order.get(d["symbol"], 0))
    return out
