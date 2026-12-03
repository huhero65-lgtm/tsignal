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
import re

import numpy as np
import pandas as pd

import indicators as ind
from indicators import INDICATORS
from indicators.chip import chip_dist

from . import db, engine, moves, params, stockctx, store, summary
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
    episodes = int(1 + (np.diff(sel) > 5).sum())       # 相邻日子大多是同一段行情，按间隔 > 5 天分段数一下
    return {"n": int(len(sel)), "episodes": episodes, "ret5": _r(f5.mean() * 100), "up5": _r((f5 > 0).mean() * 100, 0),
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


SCEN_SHORT = {"冲不过今日高点、回落跌破今日低点": "冲高回落、破今日低点", "低开继续下跌（跌约 1.3 倍 ATR）": "继续大跌",
              "在今日高低点之内窄幅震荡": "窄幅震荡", "放量上涨、突破今日高点": "放量突破今日高点", "不破今日低点、收涨": "小幅收涨"}


def brief(d):
    """个股一句话结论 + 最多 3 条要点（2026-12-01 起，日报卡片顶部显示）。
    只说有判断价值的：现在处在什么状态、该怎么做、明天什么走法会出信号、最值得注意的一个风险。
    只用日报里已有的数据，旧日期的日报读取时也能现算。"""
    t, p, v = d["trend"], d["position"], d["volume"]
    ch = d.get("chip") or {}
    pos, w, chg = p.get("pos60"), ch.get("winner"), d.get("chg") or 0
    up = t["align"] == "多头排列" and t.get("above_ma60")
    dn = t["align"] == "空头排列" and not t.get("above_ma60")
    hi, lo = pos is not None and pos >= 80, pos is not None and pos <= 20
    head = ("高位强势" if hi else "上升趋势") if up else ("低位弱势" if lo else "下降趋势") if dn else \
        ("区间高位" if hi else "区间低位" if lo else "区间震荡")
    tone = "up" if up else "down" if dn else "flat"

    name = d.get("main_name", "主指标")
    sig, tr = d.get("today_signals") or [], d.get("track")
    if sig:
        x = sig[-1]
        act = (f"今日{name}信号：{DIRECTION_NAMES.get(x['direction'], '')}{'开仓' if x['role'] == 'open' else '平仓'}"
               f"{'卖出' if x['side'] == 'sell' else '买入'}，明天开盘执行")
        tone = "sig"
    elif tr:
        n = f"{tr['days_used']}/{tr['max_days']} 天"
        act = (f"反T持有中（{n}）：止盈 {tr['tp']} / 止损 {tr['sl']}" if tr["state"] == "long" else
               f"正T待买回（{n}）：止盈 {tr['tp']} / 止损 {tr['sl']}")
    elif hi:
        act = "不追高；冲高乏力时可做正T" if (w or 0) >= 85 else "不追高；等顶部信号做正T"
    elif lo:
        act = "不抄底；等止跌信号再做反T" if w is not None and w <= 20 else "等底部信号做反T"
    else:
        act = "没有信号，不动"

    lines = []                 # 关键位在卡片里单独列出，这里不重复
    def short_act(a):           # “反T平仓：卖出（止盈）”→“止盈卖出”，“正T开仓：卖出”→“正T开仓卖出”
        m = re.match(r"^(正T|反T)?平仓：(卖出|买入)（(.+)）$", a)
        return f"{m.group(3)}{m.group(2)}" if m else a.replace("：", "")
    trig = [f"{SCEN_SHORT.get(x['name'], x['name'])} → {short_act(x['action'])}"
            for x in d.get("scenarios") or [] if x.get("action") and x["action"] != "无信号"]
    if d.get("scenarios"):
        lines.append("明天：" + ("；".join(trig[:2]) if trig else "各种走法都不出信号"))
    risk = []
    if chg >= 7:
        risk.append(f"今天大涨 {chg:.1f}%" + (f"、放量 {v['ratio5']} 倍" if (v.get("ratio5") or 0) >= 1.5 else "") + "，次日分歧大")
    elif chg <= -7:
        risk.append(f"今天大跌 {abs(chg):.1f}%")
    if w is not None and w >= 90:
        risk.append(f"获利盘 {w}%，获利了结压力大")
    elif w is not None and w <= 10:
        risk.append(f"获利盘仅 {w}%，上方套牢盘重")
    if not risk and v.get("hot_days", 0) >= 3:
        risk.append(f"已连续 {v['hot_days']} 天放量")
    if not risk and v.get("ratio5") is not None and v["ratio5"] <= 0.6:
        risk.append(f"明显缩量（5 日均量的 {v['ratio5']} 倍）")
    if risk:
        lines.append("；".join(risk[:2]))
    return {"head": head, "tone": tone, "act": act, "lines": lines[:3]}


def _limit_pct(symbol, name=""):
    from .moves import limit_pct
    return limit_pct(symbol, name)          # 创业板 / 科创板的 ST 也是 20%


def analysis(d):
    """各部分的一句话分析（2026-12-01 起，日报卡片右侧显示）：K线走势、位置与均线、量能、筹码、明日推演、历史参考。
    框架和原来一样，只是每部分压成一两句、带判断。只用日报里已有的数据（bars 是近 120 天日K），旧日报读取时也能现算。"""
    bars = d.get("bars") or []
    out = {}
    if len(bars) >= 25:
        o, h, l, c, a = (np.array([b[i] for b in bars], float) for i in (1, 2, 3, 4, 5))
        pc = c[-2]
        chg = c[-1] / pc - 1
        lim = _limit_pct(d["symbol"], d.get("name"))
        body, rng = abs(c[-1] - o[-1]), max(h[-1] - l[-1], 1e-9)
        up_sh, dn_sh = h[-1] - max(c[-1], o[-1]), min(c[-1], o[-1]) - l[-1]
        vr = a[-1] / a[-6:-1].mean() if a[-6:-1].mean() > 0 else 1
        vol = "放量" if vr >= 1.5 else "缩量" if vr <= 0.7 else ""
        if chg >= lim - 0.003:
            k = "涨停" + ("（一字）" if h[-1] == l[-1] else "")
        elif chg <= -lim + 0.003:
            k = "跌停" + ("（一字）" if h[-1] == l[-1] else "")
        elif body <= 0.1 * rng:
            k = "十字星"
        elif up_sh >= 2 * body and up_sh >= 0.4 * rng:
            k = "长上影线（冲高回落）"
        elif dn_sh >= 2 * body and dn_sh >= 0.4 * rng:
            k = "长下影线（探底回升）"
        else:
            size = "大" if abs(chg) >= 0.05 else "中" if abs(chg) >= 0.02 else "小"
            k = f"{size}{'阳' if c[-1] >= o[-1] else '阴'}线"
        parts = [f"今天{vol}{k}（{chg * 100:+.1f}%）"]
        if o[-1] > h[-2]:
            parts.append("跳空高开" + ("未回补" if l[-1] > h[-2] else "后回补"))
        elif o[-1] < l[-2]:
            parts.append("跳空低开" + ("未回补" if h[-1] < l[-2] else "后回补"))
        ma = {n: np.convolve(c, np.ones(n) / n, "valid") for n in (5, 10, 20, 60) if len(c) >= n + 1}
        cross_dn = [n for n, m in ma.items() if c[-2] >= m[-2] and c[-1] < m[-1]]
        cross_up = [n for n, m in ma.items() if c[-2] < m[-2] and c[-1] >= m[-1]]
        if cross_dn:
            parts.append("跌破" + "、".join(f"{n} 日线" for n in cross_dn))
        elif cross_up:
            parts.append("站上" + "、".join(f"{n} 日线" for n in cross_up))
        # 今天之前的连涨 / 连跌
        streak, i = 0, len(c) - 2
        sgn = np.sign(c[i] - c[i - 1])
        while i >= 1 and sgn != 0 and np.sign(c[i] - c[i - 1]) == sgn:
            streak += 1; i -= 1
        if streak >= 3:
            parts.append(f"此前连{'涨' if sgn > 0 else '跌'} {streak} 天")
        hh60, ll60 = h[-60:].max(), l[-60:].min()
        if h[-1] >= hh60:
            parts.append("创 60 日新高")
        elif l[-1] <= ll60:
            parts.append("创 60 日新低")
        else:
            i20 = int(np.argmax(h[-20:])); hi20 = h[-20:][i20]
            parts.append(f"距 20 日高点 {hi20:.2f}（{bars[-20 + i20][0][5:]}）{(c[-1] / hi20 - 1) * 100:+.1f}%")
        out["kline"] = "，".join(parts) + "。"

    t, p = d["trend"], d["position"]
    m = t["ma"]
    ma_txt = " / ".join(f"{n}日 {m[str(n)]}" for n in (5, 10, 20, 60) if m.get(str(n)))
    pos = p.get("pos60")
    where = "高位" if pos is not None and pos >= 80 else "低位" if pos is not None and pos <= 20 else "中部"
    out["position"] = (f"{t['align']}，{'站在' if t.get('above_ma60') else '低于'} 60 日线；均线 {ma_txt}。"
                       f"60 日区间 {p['low60']}~{p['high60']}，现价在 {f'{pos:.0f}' if pos is not None else '—'}%（{where}），"
                       f"距高点 {p['to_high']:+.1f}%、距低点 {p['to_low']:+.1f}%。")

    v = d["volume"]
    vt = f"成交 {v['amount_yi']} 亿" + (f"、换手 {v['turnover']}%" if v.get("turnover") is not None else "")
    r5 = v.get("ratio5")
    vj = ("明显放量" if r5 >= 1.5 else "温和放量" if r5 >= 1.15 else "明显缩量" if r5 <= 0.7 else "量能平稳") if r5 is not None else ""
    vt += f"，是 5 日均量的 {r5} 倍（{vj}）" if r5 is not None else ""
    if v.get("hot_days", 0) >= 2:
        vt += f"，已连续 {v['hot_days']} 天放量"
    z = (v.get("zones") or [None])[0]
    if z:
        px = d["close"]
        rel = "上方，是支撑" if px > z["high"] else "下方，是压力" if px < z["low"] else "里面，容易反复"
        vt += f"。近期放量区 {z['start'][5:]}~{z['end'][5:]}（均价 {z['vwap']}），现价在其{rel}"
    out["volume"] = vt + "。"

    ch = d.get("chip")
    if ch:
        w, ab, be = ch["winner"], ch["above10"], ch["below10"]
        j = []
        if w >= 85:
            j.append("获利盘重，冲高易遇抛压")
        elif w <= 15:
            j.append("套牢盘重，反弹有解套压力")
        if ab < be / 2:
            j.append("上方筹码少，上涨阻力小")
        elif ab > be * 1.5:
            j.append("上方筹码堆积，上涨阻力大")
        dv = ch.get("cost_dev_atr") or 0
        rel = f"现价高出 {dv} 倍 ATR" if dv >= 0 else f"现价低于成本 {abs(dv)} 倍 ATR"
        out["chip"] = (f"获利盘 {w}%，平均成本 {ch['avg_cost']}（{rel}）；"
                       f"现价上方 10% 内有 {ab}% 筹码、下方 10% 内有 {be}%" + (f"：{'；'.join(j)}" if j else "") + "。")

    sc = d.get("scenarios") or []
    if sc:
        def sa(a):
            mm = re.match(r"^(正T|反T)?平仓：(卖出|买入)（(.+)）$", a)
            return f"{mm.group(3)}{mm.group(2)}（{mm.group(1) or ''}平仓）" if mm else a.replace("：", "")
        act = [f"{SCEN_SHORT.get(x['name'], x['name'])}（收 {x['bar'][3]}，{x['chg']:+.1f}%）→ {sa(x['action'])}"
               for x in sc if x.get("action") and x["action"] != "无信号"]
        quiet = [SCEN_SHORT.get(x["name"], x["name"]) for x in sc if x.get("action") == "无信号"]
        out["scenario"] = act + ([f"{'、'.join(quiet)}：不出信号"] if quiet else [])

    hs, ev = d.get("history"), d.get("evaluation")
    lines = []
    if hs and hs.get("n", 0) >= 20 and hs.get("ret10") is not None:
        diff = hs["ret10"] - hs["all_ret10"]
        jj = "好于平常" if diff >= 1.5 else "差于平常" if diff <= -1.5 else "和平常差不多"
        ep = f"（分属约 {hs['episodes']} 段行情）" if hs.get("episodes") else ""
        few = "，段数少，参考价值有限" if hs.get("episodes") and hs["episodes"] < 5 else ""
        lines.append(f"过去相似位置的日子 {hs['n']} 天{ep}：10 天后收盘更高的占 {hs['up10']:.0f}%，平均 {hs['ret10']:+.1f}%；"
                     f"这只票平常 10 天平均 {hs['all_ret10']:+.1f}%（更高的占 {hs['all_up10']:.0f}%）：{jj}{few}")
    elif hs:
        lines.append(f"相似情形只有 {hs.get('n', 0)} 次，样本不足")
    if ev and ev.get("ann_excess") is not None:
        lines.append(f"{d.get('main_name', '主指标')}在这只票上回测 {float(ev['years']):.1f} 年，每年多降成本 {ev['ann_excess'] * 100:+.1f}%"
                     f"（约 {float(ev['rounds_py']):.0f} 对/年" + (f"，有利 {ev['winrate'] * 100:.0f}%" if ev.get("winrate") is not None else "") + "）")
    out["history"] = lines
    ctx = d.get("context")
    if ctx and len(bars) >= 25:
        out["why"] = _why(d, ctx, bars)
        out["big"] = _big(d, ctx, bars)
        out["outlook"] = _outlook(d, ctx)
        try:
            out["summary"] = summary.build(d, out["why"][0] if out["why"] else None)
        except Exception:          # noqa: BLE001
            log.exception("日总结失败 %s", d.get("symbol"))
    return out


def _lv(x):
    return f"{x['price']}（{x['name']}）"


def _why(d, ctx, bars):
    """今天为什么涨 / 跌：拆成大盘、所属概念、公告、技术位几块，给出主要原因（只说数据看得到的，不编消息）。"""
    chg = d.get("chg") or 0
    o, h, l, c = (bars[-1][i] for i in (1, 2, 3, 4))
    mk = ctx.get("market") or {}
    bench_name = next((k for k in ("创业板指", "科创50", "沪深300") if k in mk), None)
    bench = mk.get(bench_name) if bench_name else None
    cps = [x for x in ctx.get("concepts") or [] if x.get("chg") is not None]
    lead = sorted([x for x in cps if (x["chg"] > 0) == (chg >= 0) and abs(x["chg"]) >= 1],
                  key=lambda x: -abs(x["chg"]))[:3]
    lines = []
    if mk:
        lines.append("大盘：" + "、".join(f"{k} {v:+.2f}%" for k, v in mk.items()) + "。")
    est = "（概念涨跌按成分股等权估算）" if ctx.get("concept_est") else ""
    if cps:
        if lead:
            lines.append(f"所属概念里{'涨' if chg >= 0 else '跌'}得最多：" + "、".join(
                f"{x['name']} {x['chg']:+.1f}%" + ("（你在跟踪）" if x.get("tracked") else "") for x in lead) + f"。{est}")
        else:
            mx = max(cps, key=lambda x: abs(x["chg"]))
            lines.append(f"所属 {len(cps)} 个概念今天涨跌都不大（最大的 {mx['name']} {mx['chg']:+.1f}%）。{est}")
    elif ctx.get("concepts"):
        lines.append("所属概念的当天涨跌暂时取不到（东方财富连不上），没法看板块带动。")
    anns = ctx.get("anns") or []
    b = lead[0]["chg"] if lead else None
    if abs(chg) < 1.5 and (bench is None or abs(chg - bench) < 1.5):
        verdict = "小幅波动" + ("，基本跟着大盘走" if bench is not None else "")
    elif b is not None and abs(b) >= max(1.5, 0.4 * abs(chg)):
        rel = chg - b
        verdict = f"主要是板块带动（{lead[0]['name']} {b:+.1f}%）" + (
            f"，比板块{'强' if rel > 0 else '弱'} {abs(rel):.1f} 个百分点" if abs(rel) >= 1 else "，和板块同步")
        rs = lead[0].get("reason") or ""
        if rs:
            lines.append(f"它属于{lead[0]['name']}的原因（东方财富）：{rs[:60]}{'…' if len(rs) > 60 else ''}")
    elif bench is not None and (bench > 0) == (chg > 0) and abs(bench) >= max(1.5, 0.4 * abs(chg)):
        verdict = f"主要跟着大盘（{bench_name} {bench:+.2f}%）"
    elif mk or cps:
        verdict = "大盘和所属板块涨跌都不大，主要是个股自己的走势"
        verdict += "，前一交易日收盘后到今天有公告，可能和公告有关（以公告原文为准）" if anns else "，这段时间没查到公司公告，可能是资金或市场消息推动，需自己核实"
    else:
        verdict = "大盘和板块数据没取到，没法拆分原因"
    head = f"{'上涨' if chg >= 0 else '下跌'} {abs(chg):.2f}%：{verdict}。"
    for x in anns[:4]:
        lines.append(f"公告（{x['time'][5:]}）：{x['title']}" + (f"〔{x['type']}〕" if x.get("type") else ""))
    tech = []
    pl = ctx.get("prev_levels") or {}
    r1 = (pl.get("resist") or [None])[0]; s1 = (pl.get("support") or [None])[0]
    if r1 and c >= r1["price"]:
        tech.append(f"收盘站上昨天的压力位 {_lv(r1)}")
    elif r1 and h >= r1["price"]:
        tech.append(f"盘中冲到昨天的压力位 {_lv(r1)} 后回落")
    if s1 and c <= s1["price"]:
        tech.append(f"收盘跌破昨天的支撑位 {_lv(s1)}")
    elif s1 and l <= s1["price"]:
        tech.append(f"盘中跌到昨天的支撑位 {_lv(s1)} 后收回")
    vr = ctx.get("vr")
    if vr is not None and vr >= 1.5:
        tech.append(f"成交额放大到前 5 日均额的 {vr} 倍")
    elif vr is not None and vr <= 0.7:
        tech.append(f"成交额只有前 5 日均额的 {vr} 倍（缩量）")
    if tech:
        lines.append("技术面：" + "，".join(tech) + "。")
    return [head] + lines


def _big(d, ctx, bars):
    """大涨大跌重点分析：盘中走法、量能、位置。"""
    mv = ctx.get("move")
    if not mv:
        return None
    kind, chg = mv["kind"], d.get("chg") or 0
    o, h, l, c = (bars[-1][i] for i in (1, 2, 3, 4))
    pc = bars[-2][4]
    og, hi, lo = (o / pc - 1) * 100, (h / pc - 1) * 100, (l / pc - 1) * 100
    lines = []
    if kind == "涨停":
        lines.append("一字涨停，全天没打开" if h == l else f"开盘 {og:+.1f}%，盘中最低 {lo:+.1f}%，收盘封住涨停")
    elif kind == "跌停":
        lines.append("一字跌停，全天没打开" if h == l else f"开盘 {og:+.1f}%，盘中最高 {hi:+.1f}%，收盘封死跌停")
    elif kind == "冲板回落":
        lines.append(f"盘中最高 {hi:+.1f}% 摸到涨停没封住，收盘回落到 {chg:+.1f}%（从最高回落 {(1 - c / h) * 100:.1f}%）：上方抛压重")
    elif kind == "大涨":
        pos_in = (c - l) / (h - l) if h > l else 1
        lines.append(f"开盘 {og:+.1f}%，最高 {hi:+.1f}%，收盘 {chg:+.1f}%" +
                     ("，收在全天高位" if pos_in >= 0.8 else f"，冲高回落了 {(1 - c / h) * 100:.1f}%" if pos_in <= 0.5 else ""))
    else:
        pos_in = (c - l) / (h - l) if h > l else 0
        lines.append(f"开盘 {og:+.1f}%，最低 {lo:+.1f}%，收盘 {chg:+.1f}%" +
                     ("，收在全天低位" if pos_in <= 0.2 else f"，尾盘从最低收回 {(c / l - 1) * 100:.1f}%" if pos_in >= 0.5 else ""))
    v = d["volume"]
    lines.append(f"成交 {v['amount_yi']} 亿" + (f"、换手 {v['turnover']}%" if v.get("turnover") is not None else "")
                 + (f"，是前 5 日均额的 {ctx['vr']} 倍（{mv['vol']}）" if ctx.get("vr") is not None else ""))
    p = d["position"]
    lines.append(f"60 日区间{mv['pos']}（{p.get('pos60') if p.get('pos60') is not None else '—'}%），"
                 f"距 60 日高点 {p['to_high']:+.1f}%、距低点 {p['to_low']:+.1f}%")
    return {"title": f"{'大涨' if chg > 0 else '大跌'}重点：{kind} {chg:+.1f}%", "tone": "up" if chg > 0 else "down", "lines": lines}


def _outlook(d, ctx):
    """技术面看后续：同类大涨大跌之后的历史表现（全市场 + 这只票自己）、关键位、综合倾向。"""
    chg = d.get("chg") or 0
    lines, score, why = [], 0, []
    mv = ctx.get("move")
    if mv and mv.get("market") and mv.get("base"):
        m, b = mv["market"], mv["base"]
        diff = m["r5"] - b["r5"]
        judge = "之后 5 天整体偏强" if diff >= 1 else "之后 5 天整体偏弱" if diff <= -1 else "之后没有明显方向"
        unstable = m.get("r5_a") is not None and m.get("r5_b") is not None and (
            (m["r5_a"] > 0) != (m["r5_b"] > 0) or abs(m["r5_a"] - m["r5_b"]) > 3)
        lines.append(f"全市场同类情形（{mv['board']}、{mv['kind']}、{mv['vol']}、60 日{mv['pos']}）{m['n']} 次：次日平均 {m['r1']:+.1f}%"
                     f"（收涨 {m['up1']:.0f}%），5 天 {m['r5']:+.1f}%（上涨 {m['up5']:.0f}%），10 天 {m['r10']:+.1f}%；"
                     f"所有交易日 5 天平均 {b['r5']:+.1f}%：{judge}" + ("（2016–2023 和 2024 年以来差别大，参考价值有限）" if unstable else "") + "。")
        if abs(diff) >= 1 and not unstable:
            score += 1 if diff > 0 else -1
            why.append("同类历史" + ("偏强" if diff > 0 else "偏弱"))
    elif mv:
        lines.append(f"全市场同类情形（{mv['board']}、{mv['kind']}、{mv['vol']}、60 日{mv['pos']}）样本太少，没有统计。")
    own = (mv or {}).get("own") or {}
    if own.get("n", 0) >= 3:
        lines.append(f"这只票自 {own['since']} 以来 {own['n']} 次{mv['kind']}：之后 5 天平均 {own['r5']:+.1f}%（上涨 {own['up5']:.0f}%），"
                     f"10 天 {own['r10']:+.1f}%" + ("，次数少，仅供参考" if own["n"] < 8 else "") + "。")
    t, lv = d["trend"], d.get("levels") or {}
    rs, sp = lv.get("resist") or [], lv.get("support") or []
    r1, r2 = (rs + [None, None])[:2]
    s1, s2 = (sp + [None, None])[:2]
    bars = d.get("bars") or []
    c0, l0 = (bars[-1][4], bars[-1][3]) if bars else (None, None)
    pc0 = bars[-2][4] if len(bars) >= 2 else None
    if mv and chg > 0:
        tx = []
        if c0 and pc0:
            tx.append(f"短线先看明天能不能守住今天一半的涨幅（{(c0 + pc0) / 2:.2f}）")
        if s1:
            tx.append(f"明天守住 {_lv(s1)} 还是强势，收盘跌回它下方说明冲高失败")
        if r1:
            tx.append(f"上方 {_lv(r1)} 是下一个压力")
        if tx:
            lines.append("看能不能守住今天的涨幅：" + "；".join(tx) + "。")
    elif mv and chg < 0:
        tx = []
        if l0:
            tx.append(f"明天不再跌破今天最低 {l0} 算初步止跌")
        if s1:
            tx.append(f"守住 {_lv(s1)} 有望企稳" + (f"，跌破再看 {_lv(s2)}" if s2 else ""))
        if r1:
            tx.append(f"反弹先看 {_lv(r1)}（跌破的位置会变成压力）")
        if tx:
            lines.append("先看能不能止跌：" + "；".join(tx) + "。")
    else:
        tx = []
        if r1:
            tx.append(f"上方压力 {_lv(r1)}" + (f"，站上再看 {_lv(r2)}" if r2 else ""))
        if s1:
            tx.append(f"下方支撑 {_lv(s1)}" + (f"，跌破再看 {_lv(s2)}" if s2 else ""))
        if tx:
            lines.append("；".join(tx) + "。")
    if t["align"] == "多头排列":
        score += 1; why.append("均线多头")
    elif t["align"] == "空头排列":
        score -= 1; why.append("均线空头")
    hs = d.get("history") or {}
    if hs.get("n", 0) >= 20 and hs.get("ret10") is not None and hs.get("episodes", 0) >= 5:
        dd = hs["ret10"] - hs["all_ret10"]
        if abs(dd) >= 1.5:
            score += 1 if dd > 0 else -1
            why.append("相似位置历史" + ("偏强" if dd > 0 else "偏弱"))
    tilt = "偏强" if score >= 2 else "偏弱" if score <= -2 else "震荡、方向不明"
    lines.append(f"综合倾向：{tilt}" + (f"（{'、'.join(why)}）" if why else "") + "。这是按历史统计和技术位置的推演，不是预测。")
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
    try:
        d["context"] = context(symbol, d["name"], g, zones, chip)
    except Exception:              # noqa: BLE001
        log.exception("当天背景失败 %s", symbol)
    return d


def _own_moves(g, kind, lim):
    """这只票自己历史上同类大涨大跌之后 1 / 5 / 10 天的表现（不含最近 10 天）。"""
    c, h = g["close"].to_numpy(float), g["high"].to_numpy(float)
    f1, f5, f10 = [], [], []
    for i in range(1, len(c) - 10):
        if moves.kind_of(c[i - 1], h[i], c[i], lim) == kind:
            f1.append(c[i + 1] / c[i] - 1); f5.append(c[i + 5] / c[i] - 1); f10.append(c[i + 10] / c[i] - 1)
    if not f1:
        return {"n": 0}
    a1, a5, a10 = (np.array(x) for x in (f1, f5, f10))
    return {"n": len(a1), "since": str(g.date.iat[0]), "r1": _r(a1.mean() * 100), "up1": _r((a1 > 0).mean() * 100, 0),
            "r5": _r(a5.mean() * 100), "up5": _r((a5 > 0).mean() * 100, 0), "r10": _r(a10.mean() * 100), "up10": _r((a10 > 0).mean() * 100, 0)}


def context(symbol, name, g, zones, chip):
    """当天背景（生成日报时取一次存下）：大盘、所属概念涨跌（带入选理由）、公告、昨天的关键位、大涨大跌分类和历史统计。"""
    date, prev = str(g.date.iat[-1]), str(g.date.iat[-2])
    o, h, l, c, a = (g[k].to_numpy(float) for k in ("open", "high", "low", "close", "amount"))
    lim = moves.limit_pct(symbol, name)
    kind = moves.kind_of(c[-2], h[-1], c[-1], lim)
    a5 = a[-6:-1].mean() if len(a) > 6 else np.nan
    vr = a[-1] / a5 if a5 > 0 else None
    hh, ll = h[-60:].max(), l[-60:].min()
    pos = (c[-1] - ll) / (hh - ll) if hh > ll else None
    ctx = {"date": date, "lim": lim, "atr_pct": _r(float(g["atr"].iat[-1]) / c[-1] * 100, 1) if pd.notna(g["atr"].iat[-1]) else None,
           "vr": _r(vr), "kind": kind}
    g0 = g.iloc[:-1]
    ctx["prev_levels"] = key_levels(g0, volume_zones(g0), chips(g0))
    if kind:
        vb, pb = moves.vol_bucket(vr), moves.pos_bucket(pos)
        cell, base, span = moves.lookup(kind, vb, pb, lim)
        ctx["move"] = {"kind": kind, "vol": vb, "pos": pb, "board": "20cm" if lim >= 0.195 else "10cm",
                       "market": cell, "base": base, "span": span, "own": _own_moves(g, kind, lim)}
    mk = stockctx.market_line(stockctx.index_changes(date), symbol)
    if mk:
        ctx["market"] = mk
    cps = stockctx.concepts_of(symbol)
    if cps:
        chg, asof, est = stockctx.concept_changes(date, [x["code"] for x in cps])
        for x in cps:
            x["chg"] = chg.get(x["code"])
        ctx["concept_est"] = est
        tracked = set(sectors_watched())
        for x in cps:
            x["tracked"] = x["code"] in tracked
        ctx["concepts"] = cps
        ctx["concept_asof"] = asof
    since, until = stockctx.prev_trading_close(date, prev)
    anns = stockctx.announcements(symbol, since, until)
    if anns:
        ctx["anns"] = anns
    if "turnover" in g.columns:
        ctx["turn"] = {str(dd): _r(float(t) * 100, 1) for dd, t in zip(g.date.tail(25), g["turnover"].tail(25)) if pd.notna(t)}
    iname, ih = stockctx.index_history(symbol)
    if ih:
        ctx["idx_name"], ctx["idx_hist"] = iname, {k: v for k, v in ih.items() if k >= str(g.date.iat[-25])}
    for k, fn in (("intraday", lambda: stockctx.intraday(symbol, date, float(c[-2]))),
                  ("fund", lambda: stockctx.fundamentals(symbol)),
                  ("holders", lambda: stockctx.holder_changes(symbol, (dt.date.fromisoformat(date) - dt.timedelta(days=365)).isoformat())),
                  ("lifts", lambda: stockctx.lifts(symbol, date)),
                  ("anns_recent", lambda: stockctx.recent_announcements(symbol, 90, date))):
        try:
            v = fn()
        except Exception as e:      # noqa: BLE001
            log.info("背景数据 %s 没取到 %s：%s", k, symbol, e)
            v = None
        if v:
            ctx[k] = v
    return ctx


def sectors_watched():
    try:
        return [r["code"] for r in db.q("SELECT DISTINCT code FROM sector_watch")]
    except Exception:              # noqa: BLE001
        return []


def generate(symbols=None):
    """生成全部股票（默认：所有用户自选并集）的日报，按各自最后一根日K的日期存。返回 (成功数, 日期集合)。"""
    syms = symbols or store.universe()
    ok, dates = 0, set()
    try:
        stockctx.prefetch(syms)
    except Exception:              # noqa: BLE001
        log.exception("当天背景预取失败")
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
    for d in out:
        try:
            d["brief"] = brief(d)
            d["analysis"] = analysis(d)
        except Exception:          # noqa: BLE001
            log.exception("日报结论失败 %s", d.get("symbol"))
    order = {s: i for i, s in enumerate(symbols)}
    out.sort(key=lambda d: order.get(d["symbol"], 0))
    return out
