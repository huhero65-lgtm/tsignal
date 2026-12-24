"""持仓票日内做T提示（2026-12-21 起，v0，待验证）。

数据：腾讯 mkline 当天分钟K（1 分钟画图；5 分钟算提示，取最近 320 根 ≈ 6.7 天，前几天的K线用来让 MACD / KDJ 先跑稳）。
提示只用已经走完的 5 分钟K线算，同一根K线的结论不会变；最后一根正在走的K线只画、不参与判断。

规则（经验口径，先显示、不推送，用 backtest() 拿已存的分钟线检验）：
- 高抛（先卖后买开仓）：价格高于均价线一个“带宽”以上，且动能转弱——KDJ 高位死叉（死叉前 K ≥ 70）或 MACD 红柱开始缩短。
- 低吸（先买后卖开仓）：价格低于均价线一个带宽以上，且 KDJ 低位金叉（金叉前 K ≤ 30）或 MACD 绿柱开始缩短。
- 带宽 = max(0.6%, 前几天日内振幅中位数的 1/4)：振幅大的票要求偏离更多。
- 开了一笔之后：
  - 反方向出信号（不要求偏离均价线），且比开仓价有利 0.5% 以上 → 接回 / 卖出还原；
  - 反向走了“止损幅度”（= max(1%, 带宽 × 1.5)）→ 止损还原；
  - 14:50 还没还原 → 收盘前还原。
- 14:30 后不再开新的一笔；一天最多 3 轮；离涨停 / 跌停 1% 以内不提示（流动性和走势都特殊）。
- 数量：可做T股数 = 持仓的三分之一，按 100 股取整（api.t_cap）。

v1（2026-12-21，按用户给的文章《把做T当成一项技能反复练习》（大策）的逻辑，默认用这一版；v0 留着做对照）：
- 相对高点 = 冲到均价线上方一个带宽以上，但“量跟不上”：最近 3 根 5 分钟K在涨、平均量却低于当天 5 分钟量的中位数（缩量上涨是虚的）；
  再要一个转弱确认（KDJ 高位死叉 / MACD 红柱缩短 / 冲高收阴）。放量上涨（≥ 中位数 1.5 倍）不抛。
- 相对低点 = ①价格在均价线上方运行（当天六成以上K线收在均价线上），回踩均价线不破、缩量；或 ②跌到区间下沿（低于均价线一个带宽）、
  量缩到极致（≤ 中位数 0.6 倍），并且 KDJ 低位金叉或 MACD 绿柱缩短。放量急跌时观望。
- 不做T的日子：结构走坏（昨收在 20 日线下、20 日线向下）；平台突破日（盘中创 20 日新高且量能放大）；量能极端（成交额节奏 ≥ 平时 2.5 倍）；
  单边上涨日不高抛（会卖飞），单边下跌日不低吸（是接刀）；昨天止损过 → 今天停一天。
- 纪律：一天只做一轮（做T最忌连做）；做出去的当天必须还原（14:50 强制）；只动三分之一，不动底仓。
- 单边下跌日做反T（2026-12-21 用户补充）：当天八成K线收在均价线下、均价线在往下走时，反弹 3 根K线但量跟不上、并且出现转弱
  （收阴 / KDJ 死叉 / MACD 柱往下）→ 高抛，不等反向信号，拖到 14:50 尾盘接回；中间反弹超过止损幅度就止损接回。
"""
import datetime as dt
import logging
import threading
import time

import httpx

from . import db, market, minutes

log = logging.getLogger("tsignal.intraday")

RULES = {
    "version": "v0（均价线偏离 + KDJ / MACD 转向，待验证）",
    "band_min": 0.006, "band_amp": 0.25,          # 带宽 = max(0.6%, 日内振幅中位数 × 1/4)
    "kdj_hi": 70, "kdj_lo": 30,
    "take_min": 0.005,                            # 还原至少比开仓价有利 0.5%
    "stop_min": 0.01, "stop_band": 1.5,           # 止损 = max(1%, 带宽 × 1.5)
    "last_open": "14:30", "force": "14:50", "max_rounds": 3, "limit_gap": 0.01,
    "cost": 0.002,                                # 一来一回成本：佣金两笔 + 卖出印花税 0.05% + 滑点，按 0.2% 算
}
RULES_V1 = {
    "version": "v1（均价线 + 量能：冲高量跟不上抛、缩量回踩均价线不破吸；结构坏 / 突破日 / 单边日 / 昨天止损不做，待验证）",
    "push_bars": 3, "weak_vol": 1.0, "strong_vol": 1.5, "dry_vol": 0.6,   # 和当天 5 分钟量中位数比
    "vwap_hold": 0.002, "above_share": 0.6, "trend_share": 0.8,          # 回踩均价线 0.2% 以内不破；六成K线在上方 = 在均价线上方运行；八成 = 单边
    "crash": 1.5, "max_rounds": 1, "min_bars": 4, "ma": 20, "brk_pace": 1.5, "extreme_pace": 2.5, "trend_win": 6,
    # 2026-12-21 用户：单边下跌可以做反T——反弹量跟不上就高抛，拖到尾盘（14:50）再接回，中间只看止损
    "trend_short": True,
    "broken_blocks": "all",      # 结构走坏：all = 整天不做（文章原话）；buy = 只不低吸、允许单边反T（回测对照用）
}
TTL = 20
_cache, _lock = {}, threading.Lock()
_http = None


def _client():
    global _http
    if _http is None:
        _http = httpx.Client(timeout=10, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"})
    return _http


def fetch(symbol, freq):
    """腾讯 mkline 最近 320 根分钟K：[{dt, open, high, low, close, vol}]，按时间排。20 秒缓存。"""
    key = (symbol, freq)
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < TTL:
            return hit[1]
    code, ex = symbol.split(".")
    r = _client().get(minutes.URL, params={"param": f"{ex.lower()}{code},{freq},,320"})
    r.raise_for_status()
    rows = [dict(dt=x[2], open=x[3], high=x[4], low=x[5], close=x[6], vol=x[7]) for x in minutes.parse(symbol, freq, r.json())]
    rows.sort(key=lambda b: b["dt"])
    with _lock:
        _cache[key] = (now, rows)
    return rows


def stored(symbol, freq, start=None, end=None):
    """库里存的分钟K（回测用）。freq = b5 时读 BaoStock 一年 5 分钟线（data/b5，app/bsdata.py）。"""
    if freq == "b5":
        from . import bsdata
        rows = bsdata.load(symbol)
        return [r for r in rows if (not start or r["dt"] >= start) and (not end or r["dt"][:10] <= end)]
    q, a = "SELECT dt, open, high, low, close, vol FROM minute_bar WHERE symbol=? AND freq=?", [symbol, freq]
    if start:
        q += " AND dt>=?"
        a.append(start)
    if end:
        q += " AND dt<=?"
        a.append(end + " 99")
    return [dict(r) for r in db.q(q + " ORDER BY dt", a)]


# ---------------- 指标 ----------------
def ema(xs, n):
    out, k, e = [], 2 / (n + 1), None
    for x in xs:
        e = x if e is None else e + k * (x - e)
        out.append(e)
    return out


def macd(closes, f=12, s=26, sig=9):
    dif = [a - b for a, b in zip(ema(closes, f), ema(closes, s))]
    dea = ema(dif, sig)
    return dif, dea, [2 * (a - b) for a, b in zip(dif, dea)]


def kdj(bars, n=9):
    k, d, K, D, J = 50.0, 50.0, [], [], []
    for i in range(len(bars)):
        w = bars[max(0, i - n + 1):i + 1]
        hi, lo = max(b["high"] for b in w), min(b["low"] for b in w)
        rsv = (bars[i]["close"] - lo) / (hi - lo) * 100 if hi > lo else 50.0
        k = 2 / 3 * k + rsv / 3
        d = 2 / 3 * d + k / 3
        K.append(k); D.append(d); J.append(3 * k - 2 * d)
    return K, D, J


def vwap(bars):
    """当天均价线（成交额 / 成交量，用收盘价近似每根K线的成交均价）。bars 只放当天的。"""
    out, pv, v = [], 0.0, 0.0
    for b in bars:
        pv += b["close"] * (b["vol"] or 0)
        v += b["vol"] or 0
        out.append(pv / v if v else b["close"])
    return out


def split_days(bars):
    days = {}
    for b in bars:
        days.setdefault(b["dt"][:10], []).append(b)
    return days


def band_of(prev_days):
    """带宽：前几天日内振幅（最高 / 最低 − 1）中位数的 1/4，至少 0.6%。"""
    amps = sorted(max(b["high"] for b in bs) / min(b["low"] for b in bs) - 1 for bs in prev_days if bs and min(b["low"] for b in bs) > 0)
    med = amps[len(amps) // 2] if amps else 0
    return max(RULES["band_min"], med * RULES["band_amp"]), med


# ---------------- 提示 ----------------
def hints(m5, day=None, prev_close=None, up=None, down=None, closed_until=None, mode="v1", ctx=None, paused=False, opts=None):
    """mode：v1（默认，均价线 + 量能，按文章逻辑）/ v0（均价线偏离 + KDJ / MACD）。"""
    if mode == "v0":
        return dict(hints_v0(m5, day, prev_close, up, down, closed_until), mode="v0", blocks=[])
    if mode == "v2":
        return hints_v2(m5, day, up, down, closed_until, ctx or {}, paused, opts)
    if mode == "v4":
        return swing_hints(m5, day, up, down, closed_until, opts)
    return hints_v1(m5, day, up, down, closed_until, ctx or {}, paused, opts)


def daily_ctx(symbol, day):
    """日线背景：昨收、20 日线结构、20 日最高、近 5 天平均成交额（算量能节奏）。只用 day 之前的日K。"""
    rows = db.q("SELECT date, high, close, amount FROM bars WHERE symbol=? AND date<? ORDER BY date DESC LIMIT 25", (symbol, day))
    if not rows:
        return {}
    cl = [r["close"] for r in rows]
    n = RULES_V1["ma"]
    ma = sum(cl[:n]) / n if len(cl) >= n else None
    ma_prev = sum(cl[5:5 + n]) / n if len(cl) >= 5 + n else None
    amts = [r["amount"] for r in rows[:5] if r["amount"]]
    return {"prev_close": cl[0], "ma20": ma, "broken": bool(ma and ma_prev and cl[0] < ma and ma < ma_prev),
            "hi20": max(r["high"] for r in rows[:n]) if len(rows) >= 5 else None, "avg_amt": sum(amts) / len(amts) if amts else None}


def ctx_from_days(days, day):
    """和 daily_ctx 一样的日线背景，但直接从分钟K按天汇总（BaoStock 回测用：一年里很多票不在日K库里）。"""
    ds = [d for d in sorted(days) if d < day][-25:][::-1]
    if not ds:
        return {}
    cl = [days[d][-1]["close"] for d in ds]
    hi = [max(b["high"] for b in days[d]) for d in ds]
    amts = [sum(b["close"] * (b["vol"] or 0) for b in days[d]) for d in ds[:5]]
    n = RULES_V1["ma"]
    ma = sum(cl[:n]) / n if len(cl) >= n else None
    ma_prev = sum(cl[5:5 + n]) / n if len(cl) >= 5 + n else None
    return {"prev_close": cl[0], "ma20": ma, "broken": bool(ma and ma_prev and cl[0] < ma and ma < ma_prev),
            "hi20": max(hi[:n]) if len(hi) >= 5 else None, "avg_amt": sum(amts) / len(amts) if amts else None}


def _frac(t):
    h, m = int(t[:2]), int(t[3:5])
    return market.elapsed_trading_fraction(dt.datetime(2000, 1, 3, h, m))


def hints_v1(m5, day=None, up=None, down=None, closed_until=None, ctx=None, paused=False, opts=None):
    """v1：按文章《把做T当成一项技能反复练习》的逻辑（见模块说明）。返回结构和 v0 一样，另加 blocks（当前不做T / 不做某一边的原因）。"""
    R0, R = RULES, dict(RULES_V1, **(opts or {}))
    ctx = ctx or {}
    empty = {"hints": [], "open": None, "band": None, "amp": None, "mode": "v1", "blocks": []}
    if not m5:
        return empty
    days = split_days(m5)
    day = day or max(days)
    prev_days = [days[d] for d in sorted(days) if d < day][-5:]
    band, amp = band_of(prev_days)
    hist_bars = [b for d in sorted(days) if d <= day for b in days[d]]
    closes = [b["close"] for b in hist_bars]
    _, _, mh = macd(closes)
    K, D, _ = kdj(hist_bars)
    today = [i for i, b in enumerate(hist_bars) if b["dt"][:10] == day]
    if not today:
        return dict(empty, band=band, amp=amp)
    tb = [hist_bars[i] for i in today]
    vw = vwap(tb)
    stop = max(R0["stop_min"], band * R0["stop_band"])
    out, pos, rounds, blocks, cum_amt, above = [], None, 0, [], 0.0, 0
    side_block = {"sell": None, "buy": None}
    broken_all = ctx.get("broken") and R["broken_blocks"] == "all"
    day_block = "结构走坏（昨收在 20 日线下、20 日线向下），停做T" if broken_all else ("昨天止损过，今天停一天" if paused else None)
    for j, i in enumerate(today):
        b = hist_bars[i]
        t = b["dt"][11:16]
        if closed_until and t > closed_until:
            break
        c, v = b["close"], b["vol"] or 0
        cum_amt += c * v
        above += c > vw[j]
        vols = sorted((x["vol"] or 0) for x in tb[1:j + 1]) or [v]
        med = vols[len(vols) // 2] or 1
        dev = c / vw[j] - 1
        rising = j >= R["push_bars"] and c > tb[j - R["push_bars"]]["close"]
        falling = j >= R["push_bars"] and c < tb[j - R["push_bars"]]["close"]
        push_vol = sum((x["vol"] or 0) for x in tb[max(0, j - R["push_bars"] + 1):j + 1]) / min(R["push_bars"], j + 1)
        weak_push = rising and push_vol < R["weak_vol"] * med
        strong_push = rising and push_vol >= R["strong_vol"] * med
        dead = i >= 1 and K[i - 1] >= D[i - 1] and K[i] < D[i] and K[i - 1] >= R0["kdj_hi"]
        gold = i >= 1 and K[i - 1] <= D[i - 1] and K[i] > D[i] and K[i - 1] <= R0["kdj_lo"]
        red_shrink = i >= 2 and mh[i - 1] > 0 and mh[i] < mh[i - 1] and mh[i - 1] >= mh[i - 2]
        green_shrink = i >= 2 and mh[i - 1] < 0 and mh[i] > mh[i - 1] and mh[i - 1] <= mh[i - 2]
        turn = [x for x, ok in (("KDJ 高位死叉", dead), ("MACD 红柱缩短", red_shrink), ("冲高收阴", c < b["open"])) if ok]
        base = [x for x, ok in (("KDJ 低位金叉", gold), ("MACD 绿柱缩短", green_shrink)) if ok]
        share = above / (j + 1)
        hold_vwap = share >= R["above_share"] and b["low"] <= vw[j] * (1 + R["vwap_hold"]) and c >= vw[j] and v <= med
        dry_bottom = dev <= -band and v <= R["dry_vol"] * med and bool(base)
        crash = falling and tb[j - R["push_bars"]]["close"] / c - 1 >= R["crash"] * band and push_vol >= R["strong_vol"] * med
        tw = R["trend_win"]
        trend_up = j >= tw and share >= R["trend_share"] and vw[j] > vw[j - tw]
        trend_down = j >= tw and (1 - share) >= R["trend_share"] and vw[j] < vw[j - tw]
        pace = cum_amt / (ctx["avg_amt"] * _frac(t)) if ctx.get("avg_amt") else None
        hi_today = max(x["high"] for x in tb[:j + 1])
        blocks = [x for x in (
            day_block,
            "平台突破日（创 20 日新高且放量），突破当天不做T" if ctx.get("hi20") and hi_today > ctx["hi20"] and pace and pace >= R["brk_pace"] else None,
            f"量能极端（成交额是平时同一时刻的 {pace:.1f} 倍），不做T" if pace and pace >= R["extreme_pace"] else None,
            "离涨停 / 跌停不到 1%，不做T" if (up and c >= up * (1 - R0["limit_gap"])) or (down and c <= down * (1 + R0["limit_gap"])) else None,
        ) if x]
        side_block = {"sell": "单边上涨，不高抛（会卖飞）" if trend_up else None,
                      "buy": ("单边下跌，不低吸（是接刀）" + ("；可做反T：反弹量跟不上就抛、尾盘接回" if R["trend_short"] else "")) if trend_down
                      else ("放量急跌，先观望" if crash else ("结构走坏，不低吸" if ctx.get("broken") else None))}
        weak_rebound = rising and push_vol < R["weak_vol"] * med
        turn_any = [x for x, ok in (("收阴", c < b["open"]), ("KDJ 死叉", i >= 1 and K[i - 1] >= D[i - 1] and K[i] < D[i]),
                                    ("MACD 柱往下", i >= 1 and mh[i] < mh[i - 1])) if ok]
        if pos:
            short = pos["side"] == "sell"
            gain = (pos["price"] / c - 1) if short else (c / pos["price"] - 1)
            kind = None
            if gain <= -stop:
                kind, reason = ("止损接回" if short else "止损卖出"), f"反向走了 {-gain * 100:.1f}%（止损 {stop * 100:.1f}%）"
            elif t >= R0["force"]:
                if pos.get("trend"):
                    kind, reason = "尾盘接回", f"单边下跌反T按计划尾盘接回，比抛出价{'低' if gain >= 0 else '高'} {abs(gain) * 100:.1f}%"
                else:
                    kind, reason = ("收盘前接回" if short else "收盘前卖出"), "14:50 还没还原，按现价还原仓位（当天必须接回）"
            elif pos.get("trend"):
                pass                    # 单边反T：不等反向信号，拖到尾盘
            elif gain >= R0["take_min"]:
                if short and (c <= vw[j] * 1.001 or hold_vwap or dry_bottom or base):
                    kind = "接回"
                    reason = ("回到均价线" if c <= vw[j] * 1.001 else "缩量回踩均价线不破" if hold_vwap else "、".join(base) or "量缩到极致") + f"，比抛出价低 {gain * 100:.1f}%"
                elif not short and (weak_push or turn):
                    kind = "卖出还原"
                    reason = ("冲高量跟不上" if weak_push else "、".join(turn)) + f"，比买入价高 {gain * 100:.1f}%"
            if kind:
                out.append({"t": t, "kind": kind, "side": "buy" if short else "sell", "price": c, "reason": reason,
                            "pnl": gain - R0["cost"], "open_t": pos["t"], "open_price": pos["price"]})
                pos = None
            continue
        if blocks or t >= R0["last_open"] or rounds >= R["max_rounds"] or j < R["min_bars"]:
            continue
        if R["trend_short"] and trend_down and weak_rebound and turn_any:
            pos = {"t": t, "side": "sell", "price": c, "trend": True}
            out.append({"t": t, "kind": "高抛", "side": "sell", "price": c, "trend": True,
                        "reason": f"单边下跌做反T：反弹 3 根K线但量跟不上（平均量是当天中位数的 {push_vol / med:.1f} 倍），{'、'.join(turn_any)}；尾盘接回"})
            rounds += 1
        elif dev >= band and weak_push and turn and not strong_push and not side_block["sell"]:
            pos = {"t": t, "side": "sell", "price": c}
            out.append({"t": t, "kind": "高抛", "side": "sell", "price": c,
                        "reason": f"高于均价线 {dev * 100:.1f}%，冲高量跟不上（近 3 根平均量是当天中位数的 {push_vol / med:.1f} 倍），{'、'.join(turn)}"})
            rounds += 1
        elif (hold_vwap or dry_bottom) and not side_block["buy"]:
            pos = {"t": t, "side": "buy", "price": c}
            why = "在均价线上方运行，缩量回踩均价线不破" if hold_vwap else f"跌到区间下沿（低于均价线 {-dev * 100:.1f}%），量缩到极致，{'、'.join(base)}"
            out.append({"t": t, "kind": "低吸", "side": "buy", "price": c, "reason": why})
            rounds += 1
    last_side = [x for x in (side_block["sell"], side_block["buy"]) if x]
    opened = None
    if pos:
        short = pos["side"] == "sell"
        opened = dict(pos, take=None if pos.get("trend") else pos["price"] * (1 - R0["take_min"] if short else 1 + R0["take_min"]),
                      stop=pos["price"] * (1 + stop if short else 1 - stop))
    if rounds >= R["max_rounds"] and not pos and out:
        blocks = blocks + ["今天这一轮已做完（做T最忌连做）"]
    return {"hints": out, "open": opened, "band": band, "amp": amp, "stop": stop, "mode": "v1", "blocks": blocks + last_side}


def hints_v0(m5, day=None, prev_close=None, up=None, down=None, closed_until=None):
    """按 5 分钟K给某一天的做T提示。m5 = 含前几天的 5 分钟K（让指标先跑稳）；day 默认最后一天。
    closed_until：这个时刻（HH:MM）之后的K线还没走完，不参与判断（盘中用）。
    返回 {hints:[…], open: 还没还原的一笔或 None, band, amp}。每条提示：{t, kind, side, price, reason, pnl}。
    kind：高抛 / 低吸（开一笔）、接回 / 卖出还原（赚钱还原）、止损接回 / 止损卖出、收盘前接回 / 收盘前卖出。"""
    if not m5:
        return {"hints": [], "open": None, "band": None, "amp": None}
    days = split_days(m5)
    day = day or max(days)
    prev_days = [days[d] for d in sorted(days) if d < day][-5:]
    band, amp = band_of(prev_days)
    hist_bars = [b for d in sorted(days) if d <= day for b in days[d]]
    closes = [b["close"] for b in hist_bars]
    dif, dea, mh = macd(closes)
    K, D, _ = kdj(hist_bars)
    today = [i for i, b in enumerate(hist_bars) if b["dt"][:10] == day]
    if not today:
        return {"hints": [], "open": None, "band": band, "amp": amp}
    vw = vwap([hist_bars[i] for i in today])
    stop = max(RULES["stop_min"], band * RULES["stop_band"])
    out, pos, rounds = [], None, 0
    for j, i in enumerate(today):
        b = hist_bars[i]
        t = b["dt"][11:16]
        if closed_until and t > closed_until:
            break
        c = b["close"]
        near_limit = (up and c >= up * (1 - RULES["limit_gap"])) or (down and c <= down * (1 + RULES["limit_gap"]))
        dead = i >= 1 and K[i - 1] >= D[i - 1] and K[i] < D[i]
        gold = i >= 1 and K[i - 1] <= D[i - 1] and K[i] > D[i]
        red_shrink = i >= 2 and mh[i - 1] > 0 and mh[i] < mh[i - 1] and mh[i - 1] >= mh[i - 2]
        green_shrink = i >= 2 and mh[i - 1] < 0 and mh[i] > mh[i - 1] and mh[i - 1] <= mh[i - 2]
        top = (dead and K[i - 1] >= RULES["kdj_hi"]) or red_shrink
        bottom = (gold and K[i - 1] <= RULES["kdj_lo"]) or green_shrink
        why_top = "、".join(x for x in (("KDJ 高位死叉" if dead and K[i - 1] >= RULES["kdj_hi"] else ""), ("MACD 红柱缩短" if red_shrink else "")) if x)
        why_bot = "、".join(x for x in (("KDJ 低位金叉" if gold and K[i - 1] <= RULES["kdj_lo"] else ""), ("MACD 绿柱缩短" if green_shrink else "")) if x)
        dev = c / vw[j] - 1
        if pos:
            short = pos["side"] == "sell"          # 先卖后买：等接回
            gain = (pos["price"] / c - 1) if short else (c / pos["price"] - 1)
            kind = None
            if gain <= -stop:
                kind, reason = ("止损接回" if short else "止损卖出"), f"反向走了 {-gain * 100:.1f}%（止损 {stop * 100:.1f}%）"
            elif t >= RULES["force"]:
                kind, reason = ("收盘前接回" if short else "收盘前卖出"), "14:50 还没还原，按现价还原仓位"
            elif gain >= RULES["take_min"] and (bottom if short else top):
                kind, reason = ("接回" if short else "卖出还原"), (why_bot if short else why_top) + f"，比开仓价有利 {gain * 100:.1f}%"
            if kind:
                out.append({"t": t, "kind": kind, "side": "buy" if short else "sell", "price": c, "reason": reason,
                            "pnl": gain - RULES["cost"], "open_t": pos["t"], "open_price": pos["price"]})
                pos = None
            continue
        if near_limit or t >= RULES["last_open"] or rounds >= RULES["max_rounds"]:
            continue
        if dev >= band and top:
            pos = {"t": t, "side": "sell", "price": c}
            out.append({"t": t, "kind": "高抛", "side": "sell", "price": c,
                        "reason": f"高于均价线 {dev * 100:.1f}%（带宽 {band * 100:.1f}%），{why_top}"})
            rounds += 1
        elif dev <= -band and bottom:
            pos = {"t": t, "side": "buy", "price": c}
            out.append({"t": t, "kind": "低吸", "side": "buy", "price": c,
                        "reason": f"低于均价线 {-dev * 100:.1f}%（带宽 {band * 100:.1f}%），{why_bot}"})
            rounds += 1
    opened = None
    if pos:
        short = pos["side"] == "sell"
        opened = dict(pos, take=pos["price"] * (1 - RULES["take_min"] if short else 1 + RULES["take_min"]),
                      stop=pos["price"] * (1 + stop if short else 1 - stop))
    return {"hints": out, "open": opened, "band": band, "amp": amp, "stop": stop}


SHOW_DAYS = {"line": 1, "m1": 1, "m5": 3, "m15": 5, "m30": 10, "m60": 20}     # 画图显示几天（5 分钟 3 天：2026-12-23 用户）


def series(bars, ndays=1, daily_macd=False):
    """画图用：最近 ndays 天的 K 线、均价线（每天重新算）、成交量、MACD、KDJ（bars 含更早的，用来让指标先跑稳）。
    daily_macd：分时 / 1 分钟按看盘软件的分时口径，MACD 每天从开盘重新算（2026-12-23 起，和顶背离判断一致）。"""
    if not bars:
        return {"day": None, "bars": []}
    days = split_days(bars)
    day = max(days)
    show = set(sorted(days)[-ndays:])
    closes = [b["close"] for b in bars]
    if daily_macd:
        from .topdiv import daily_macd as _dm
        dif, dea = _dm(bars)
        mh = [2 * (a - b) for a, b in zip(dif, dea)]
    else:
        dif, dea, mh = macd(closes)
    K, D, J = kdj(bars)
    idx = [i for i, b in enumerate(bars) if b["dt"][:10] in show]
    tb = [bars[i] for i in idx]
    vw = []
    for d in sorted(show):
        vw += vwap([b for b in tb if b["dt"][:10] == d])
    r = lambda x: round(x, 4)      # noqa: E731
    return {"day": day, "days": sorted(show),
            "bars": [dict(d=b["dt"][:10], t=b["dt"][11:16], o=b["open"], h=b["high"], l=b["low"], c=b["close"], v=b["vol"]) for b in tb],
            "vwap": [r(x) for x in vw], "dif": [r(dif[i]) for i in idx], "dea": [r(dea[i]) for i in idx], "hist": [r(mh[i]) for i in idx],
            "k": [round(K[i], 2) for i in idx], "d": [round(D[i], 2) for i in idx], "j": [round(J[i], 2) for i in idx]}


def _closed_until(day):
    """盘中最后一根 5 分钟K还没走完：只用它之前的。收盘后 / 不是今天 → None（全部算）。"""
    now = market.now()
    if str(now.date()) != day or now.time() >= dt.time(15, 0):
        return None
    m = now.hour * 60 + now.minute
    end = m - m % 5                  # 正在走的这根 5 分钟K的结束时刻是 end + 5，之前结束的都算走完
    return f"{end // 60:02d}:{end % 60:02d}"


FREQS = ("line", "m1", "m5", "m15", "m30", "m60")

# 持仓页现在用的做T提示（2026-12-21 用户同意：换成顺势版试运行，只统计 2026-12-22 起的结果，攒够 20 个交易日再决定）
LIVE = {
    "mode": "v2", "opts": {"flip": True, "min_score": 5}, "key": "v3",
    "version": "v3 顺势（试运行）：见底分 ≥ 5 = 下跌波段还在走 → 先卖、尾盘接回；见顶分 ≥ 5 = 上涨波段还在走 → 先买、尾盘卖出；"
               "中间只看止损，14:50 一定还原；结构走坏 / 突破日 / 量能极端 / 昨天止损不做；一天最多一轮",
    "start": "2026-12-22", "need_days": 20,
}
# 2026-12-23 起：加大盘过滤（用户佣金万一；一年回测按成本 0.13% 算前半年 +0.03%、后半年 +0.17%，现在的版本是 −0.01% / +0.13%）
MKT_INDEX = "000852.SH"          # 大盘用中证 1000（回测里用的是 125 只票的平均走势，中小盘为主）
LIVE_V31 = {
    "mode": "v2", "opts": {"flip": True, "min_score": 5, "mkt": True}, "key": "v31", "from": "2026-12-23",
    "version": "v3.1 顺势 + 大盘过滤（试运行，2026-12-23 起）：见底分 ≥ 5 且大盘（中证1000）近 30 分钟也在跌、个股比大盘弱 → 先卖、尾盘接回；"
               "见顶分 ≥ 5 且大盘也在涨、个股比大盘强 → 先买、尾盘卖出；中间只看止损，14:50 一定还原；结构走坏 / 突破日 / 量能极端 / 昨天止损不做；一天最多一轮",
}
LIVE_KEYS = ("v3", "v31")


def live_for(day):
    """某一天用的做T提示规则。"""
    return LIVE_V31 if day and day >= LIVE_V31["from"] else LIVE


def market_series(day):
    """大盘（中证1000）当天每根 5 分钟K相对昨收的涨跌：{"HH:MM": 涨跌}。取不到返回 {}。"""
    try:
        bars = fetch(MKT_INDEX, "m5")
    except Exception as e:      # noqa: BLE001
        log.info("大盘分钟线取不到：%s", e)
        return {}
    days = split_days(bars)
    ds = sorted(d for d in days if d < day)
    if day not in days or not ds:
        return {}
    pc = days[ds[-1]][-1]["close"]
    return {b["dt"][11:16]: b["close"] / pc - 1 for b in days[day]} if pc else {}


def market_line(freq, days):
    """分时图上叠加的大盘线（中证1000），和图上同样的周期、同样几天；加每天第一次“大盘转弱”
    （9:45–14:00，走完的 5 分钟K创当天新低、低于当天均值、30 分钟在跌；app/tresearch11.py 的 low）。"""
    f = "m1" if freq == "line" else freq
    by = split_days(fetch(MKT_INDEX, f))
    ds, out, marks = sorted(by), [], []
    for d in days:
        if d not in by:
            continue
        prev = [x for x in ds if x < d]
        pc = by[prev[-1]][-1]["close"] if prev else None
        out += [{"d": d, "t": b["dt"][11:16], "v": b["close"], "chg": round(b["close"] / pc - 1, 5) if pc else None} for b in by[d]]
    m5 = split_days(fetch(MKT_INDEX, "m5"))
    for d in days if freq in ("line", "m1", "m5") else []:
        cu, c = _closed_until(d), []
        for b in m5.get(d, []):
            t = b["dt"][11:16]
            if cu and t > cu:
                break
            c.append(b["close"])
            if "09:45" <= t <= "14:00" and len(c) > 6 and c[-1] <= min(c) and c[-1] < sum(c) / len(c) and c[-1] < c[-7]:
                marks.append({"d": d, "t": t, "v": b["close"]})
                break
    return {"ok": True, "name": "中证1000", "series": out, "marks": marks}


def live_ctx(symbol, day, ctx=None):
    """规则要用的日线背景；新规则还要大盘走势。"""
    ctx = dict(ctx if ctx is not None else daily_ctx(symbol, day))
    if live_for(day)["opts"].get("mkt"):
        ctx["mkt"] = market_series(day)
    return ctx


def view(symbol, freq="m1", t_cap=0, quote=None):
    """持仓页一只股票：分时 / 1、5、15、30、60 分钟K（freq 画图）+ 5 分钟做T提示。"""
    m5 = fetch(symbol, "m5")
    show = m5 if freq == "m5" else fetch(symbol, "m1" if freq == "line" else freq)
    q = quote or {}
    prev = q.get("prev_close")
    up = dn = None
    if prev:
        lim = 0.2 if symbol[:3] in ("300", "301", "688", "689") else 0.1
        up, dn = round(prev * (1 + lim), 2), round(prev * (1 - lim), 2)
    s = series(show, SHOW_DAYS.get(freq, 1), daily_macd=freq in ("line", "m1"))
    day = max(split_days(m5)) if m5 else s["day"]
    ctx = live_ctx(symbol, day) if day else {}
    L = live_for(day)
    h = hints(m5, day=day, prev_close=prev, up=up, down=dn, closed_until=_closed_until(day) if day else None,
              ctx=ctx, paused=_paused(m5, day, symbol), mode=L["mode"], opts=L["opts"])
    for x in h["hints"]:
        x["qty"] = t_cap
    return {"symbol": symbol, "freq": freq, **s, **h, "t_cap": t_cap, "prev_close": prev,
            "ctx": {k: v for k, v in ctx.items() if k != "mkt"},
            "rules": {**RULES, **RULES_V1, "version": L["version"], "trial": True, "start": LIVE["start"]}}


def _limits(symbol, prev):
    lim = 0.2 if symbol[:3] in ("300", "301", "688", "689") else 0.1
    return round(prev * (1 + lim), 2), round(prev * (1 - lim), 2)


def _paused(m5, day, symbol):
    """昨天（m5 里 day 之前的最后一天）按现在的规则（LIVE）做T止损过 → 今天停一天。有试运行记录就用记录。"""
    ds = sorted(d for d in split_days(m5) if d < day) if day else []
    if not ds:
        return False
    y = ds[-1]
    rec = db.q1(f"SELECT kinds FROM t_forward WHERE date=? AND symbol=? AND model IN ({','.join('?' * len(LIVE_KEYS))})", (y, symbol, *LIVE_KEYS))
    if rec:
        return "止损" in (rec["kinds"] or "")
    ctx = daily_ctx(symbol, y)
    up, dn = _limits(symbol, ctx["prev_close"]) if ctx.get("prev_close") else (None, None)
    L = live_for(y)
    if L["opts"].get("mkt"):
        ctx = dict(ctx, mkt=market_series(y))
    h = hints([b for b in m5 if b["dt"][:10] <= y], day=y, up=up, down=dn, ctx=ctx, mode=L["mode"], opts=L["opts"])
    return any(x["kind"].startswith("止损") for x in h["hints"])


# ---------------- 试运行记账（2026-12-22 起每天收盘后记，只算没见过的日子） ----------------
def record_forward(day, symbols):
    """收盘任务调用：用库里刚存的 5 分钟K，按现在的规则（LIVE）复盘当天每只股票的做T提示，记到 t_forward。返回 (只数, 做了几轮)。"""
    import json
    n_sym, n_rounds = 0, 0
    mkt_cache = {"mkt": market_series(day)} if live_for(day)["opts"].get("mkt") else {}
    for s in symbols:
        m5 = [b for b in stored(s, "m5") if b["dt"][:10] <= day]
        days = split_days(m5)
        if day not in days or len(days[day]) < 40:
            continue
        ctx = dict(daily_ctx(s, day), **mkt_cache)       # 大盘走势一天只取一次
        up, dn = _limits(s, ctx["prev_close"]) if ctx.get("prev_close") else (None, None)
        win = [b for d in sorted(days)[-7:] for b in days[d]]
        L = live_for(day)
        h = hints(win, day=day, up=up, down=dn, ctx=ctx, paused=_paused(win, day, s), mode=L["mode"], opts=L["opts"])
        closes = [x for x in h["hints"] if "pnl" in x]
        db.ex("INSERT OR REPLACE INTO t_forward(date,symbol,model,rounds,pnl_t,wins,kinds,hints) VALUES(?,?,?,?,?,?,?,?)",
              (day, s, L["key"], len(closes), sum(x["pnl"] for x in closes), sum(1 for x in closes if x["pnl"] > 0),
               ",".join(x["kind"] for x in h["hints"]), json.dumps(h["hints"], ensure_ascii=False)))
        n_sym += 1
        n_rounds += len(closes)
    return n_sym, n_rounds


def forward_stats(symbols=None, t_share=1 / 3):
    """试运行成绩：只算 LIVE['start'] 起。symbols 给了就只算这些股票（比如我的持仓）。"""
    q, a = f"SELECT * FROM t_forward WHERE model IN ({','.join('?' * len(LIVE_KEYS))}) AND date>=?", [*LIVE_KEYS, LIVE["start"]]
    if symbols is not None:
        if not symbols:
            return {"start": LIVE["start"], "need_days": LIVE["need_days"], "days": 0, "rounds": 0}
        q += f" AND symbol IN ({','.join('?' * len(symbols))})"
        a += list(symbols)
    rows = db.q(q + " ORDER BY date", a)
    n = sum(r["rounds"] for r in rows)
    by_day = {}
    for r in rows:
        by_day.setdefault(r["date"], []).append(t_share * (r["pnl_t"] or 0))
    da = [sum(v) / len(v) for v in by_day.values()]
    return {"start": LIVE["start"], "need_days": LIVE["need_days"], "version": live_for(str(market.today()))["version"],
            "days": len(by_day), "stock_days": len(rows), "traded": sum(1 for r in rows if r["rounds"]), "rounds": n,
            "win_rate": sum(r["wins"] for r in rows) / n if n else None,
            "avg_round": sum(r["pnl_t"] or 0 for r in rows) / n if n else None,
            "avg_day_total": sum(da) / len(da) if da else None,
            "worst_stock_day_total": min((t_share * (r["pnl_t"] or 0) for r in rows if r["rounds"]), default=None),
            "last": [{"date": d, "avg_total": sum(v) / len(v)} for d, v in sorted(by_day.items())][-10:]}


# ---------------- 回测 ----------------
VARIANTS = {
    "v1": ("v1", None, "现在的规则（文章逻辑 + 单边下跌反T）"),
    "v1_no_trend": ("v1", {"trend_short": False}, "对照：单边日不做（加反T之前）"),
    "v1_broken_buy": ("v1", {"broken_blocks": "buy"}, "变体：结构走坏只不低吸、允许单边反T"),
    "v0": ("v0", None, "对照：只看 KDJ / MACD"),
    "v2_A5": ("v2", {"exit": "A", "min_score": 5}, "v2 明显见顶见底 ≥ 5 分，回到均价线还原"),
    "v2_A6": ("v2", {"exit": "A", "min_score": 6}, "v2 明显见顶见底 ≥ 6 分，回到均价线还原"),
    "v2_B5": ("v2", {"exit": "B", "min_score": 5}, "v2 明显见顶见底 ≥ 5 分，拿到反向信号（≥ 4 分）"),
    "v2_B6": ("v2", {"exit": "B", "min_score": 6}, "v2 明显见顶见底 ≥ 6 分，拿到反向信号（≥ 4 分）"),
    "v2_F3": ("v2", {"flip": True, "min_score": 3}, "对照：把见顶 / 见底当波段延续（顺势），≥ 3 分，拿到 14:50"),
    "v2_F4": ("v2", {"flip": True, "min_score": 4}, "对照：同上，≥ 4 分"),
    "v2_F5": ("v2", {"flip": True, "min_score": 5}, "对照：同上，≥ 5 分"),
    "v4_S1": ("v4", {}, "确认拐头的波段做T：回落 / 反弹 1 个带宽确认，一天最多两次"),
    "v4_S2": ("v4", {"exhaust": True}, "同上 + 拐头前的高 / 低点要有衰竭迹象（量能）"),
    "v4_S3": ("v4", {"exhaust": True, "vwap": True}, "同上 + 确认时收在均价线另一侧"),
    # 1 分钟版：按“几根K线”算的参数换成同样的时长
    "v1_m1": ("v1", {"push_bars": 5, "min_bars": 15, "trend_win": 30, "_freq": "m1"}, "同一套规则按 1 分钟K算"),
}


def backtest(symbols, t_share=1 / 3, variants=None, freq="m5"):
    """几版规则都跑一遍，方便对比。freq：m5（腾讯，存了 20 来天）/ b5（BaoStock 一年）。"""
    out = {}
    for k in variants or VARIANTS:
        mode, opts, label = VARIANTS[k]
        out[k] = _backtest(symbols, t_share, mode, {x: y for x, y in (opts or {}).items() if x != "_freq"} or None,
                           (opts or {}).get("_freq", freq))
        out[k]["summary"]["label"] = label
    return out


def _backtest(symbols, t_share=1 / 3, mode="v1", opts=None, freq="m5"):
    """用库里存的 5 分钟K，逐只、逐天按提示规则做T（成交价 = 提示那根K线的收盘价，成本按 RULES['cost'] 一来一回扣）。
    返回每只股票每天的结果，以及汇总：每天在总仓位上的净收益（= 做T仓位占比 × 每轮净收益之和）、胜率、最差一天。"""
    per, prev_stop, errors = [], {}, []
    need = 200 if freq == "m1" else 40
    for s in symbols:
        m5 = stored(s, freq)
        days = split_days(m5)
        ds = sorted(days)
        for k, d in enumerate(ds):
            if k < 2:                     # 前两天只让指标跑稳、算带宽
                continue
            bs = days[d]
            if len(bs) < need:            # 当天K线不全（存的时候只拿到一部分）
                continue
            prev_close = days[ds[k - 1]][-1]["close"]
            up, dn = _limits(s, prev_close)
            win = [b for x in ds[max(0, k - 6):k + 1] for b in days[x]]
            try:
                ctx = (ctx_from_days(days, d) if freq == "b5" else daily_ctx(s, d)) if mode in ("v1", "v2") else None
                paused = mode in ("v1", "v2") and bool(prev_stop.get((s, ds[k - 1])))
                h = hints(win, day=d, prev_close=prev_close, up=up, down=dn, mode=mode, ctx=ctx, paused=paused, opts=opts)
            except Exception as e:      # noqa: BLE001  单只单天出错记下来，不让整个回测停掉
                import traceback
                tb_ = traceback.extract_tb(e.__traceback__)[-1]
                errors.append(f"{s} {d}：{type(e).__name__} {e}（{tb_.name}:{tb_.lineno}）"[:160])
                continue
            prev_stop[(s, d)] = any(x["kind"].startswith("止损") for x in h["hints"])
            rounds = [x for x in h["hints"] if "pnl" in x]
            amp = max(b["high"] for b in bs) / min(b["low"] for b in bs) - 1
            per.append({"symbol": s, "day": d, "amp": amp, "band": h["band"], "rounds": len(rounds),
                        "pnl_t": sum(x["pnl"] for x in rounds), "pnl_total": t_share * sum(x["pnl"] for x in rounds),
                        "wins": sum(1 for x in rounds if x["pnl"] > 0),
                        "kinds": [x["kind"] for x in rounds], "open_left": bool(h["open"]), "blocks": h.get("blocks", [])})
    rs = [x for x in per]
    allr = sum(x["rounds"] for x in rs)
    by_day = {}
    for x in rs:
        by_day.setdefault(x["day"], []).append(x["pnl_total"])
    day_avg = {d: sum(v) / len(v) for d, v in by_day.items()}
    amps = sorted(x["amp"] for x in rs)
    kinds = {}
    for x in rs:
        for k in x["kinds"]:
            kinds[k] = kinds.get(k, 0) + 1
    summary = {
        "stock_days": len(rs), "days": len(by_day), "symbols": len({x["symbol"] for x in rs}),
        "amp_median": amps[len(amps) // 2] if amps else None, "amp_below_cost": sum(1 for a in amps if a < RULES["cost"] * 2) / len(amps) if amps else None,
        "rounds": allr, "rounds_per_stock_day": allr / len(rs) if rs else None,
        "win_rate": sum(x["wins"] for x in rs) / allr if allr else None,
        "avg_round": sum(x["pnl_t"] for x in rs) / allr if allr else None,
        "avg_stock_day_total": sum(x["pnl_total"] for x in rs) / len(rs) if rs else None,
        "avg_day_total": sum(day_avg.values()) / len(day_avg) if day_avg else None,
        "worst_stock_day_total": min((x["pnl_total"] for x in rs), default=None),
        "worst_day_avg": min(day_avg.values(), default=None), "best_day_avg": max(day_avg.values(), default=None),
        "kinds": kinds, "cost": RULES["cost"], "t_share": t_share, "version": (RULES_V1 if mode == "v1" else RULES)["version"],
        "no_trade_days": sum(1 for x in rs if not x["rounds"]),
        "errors": len(errors), "error_samples": errors[:5],
        "halves": _halves(rs),
    }
    return {"summary": summary, "by_day": [{"day": d, "avg_total": v, "n": len(by_day[d])} for d, v in sorted(day_avg.items())], "rows": per}


# ---------------- 数据核对、单纯金叉 / 死叉回测（2026-12-21 用户问：KDJ / MACD 金叉买死叉卖是不是数据有问题） ----------------
def data_check(symbols):
    """存下来的分钟K逐天核对：根数够不够（5 分钟 48 根、1 分钟 240 根左右），当天最高 / 最低 / 收盘和日K对不对得上，
    成交量 × 价格和日K成交额差多少。返回汇总和最不对劲的几条。"""
    rows = []
    for s in symbols:
        daily = {r["date"]: r for r in db.q("SELECT * FROM bars WHERE symbol=?", (s,))}
        for freq, need in (("m5", 48), ("m1", 240)):
            for d, bs in split_days(stored(s, freq)).items():
                k = daily.get(d)
                hi, lo, cl = max(b["high"] for b in bs), min(b["low"] for b in bs), bs[-1]["close"]
                amt = sum(b["close"] * (b["vol"] or 0) for b in bs)
                rows.append({"symbol": s, "freq": freq, "day": d, "n": len(bs), "need": need,
                             "close_diff": cl / k["close"] - 1 if k and k["close"] else None,
                             "high_diff": hi / k["high"] - 1 if k and k["high"] else None,
                             "low_diff": lo / k["low"] - 1 if k and k["low"] else None,
                             "amt_ratio": amt / k["amount"] if k and k["amount"] else None})
    out = {}
    for freq in ("m5", "m1"):
        rs = [r for r in rows if r["freq"] == freq]
        full = [r for r in rs if r["n"] >= r["need"] - 1]
        cmp_ = [r for r in full if r["close_diff"] is not None]
        bad = [r for r in cmp_ if max(abs(r["close_diff"]), abs(r["high_diff"]), abs(r["low_diff"])) > 0.005]
        ratios = sorted(r["amt_ratio"] for r in cmp_ if r["amt_ratio"])
        out[freq] = {"stock_days": len(rs), "full": len(full), "partial": len(rs) - len(full),
                     "days": sorted({r["day"] for r in rs})[:1] + sorted({r["day"] for r in rs})[-1:],
                     "compared": len(cmp_), "ohlc_off_05pct": len(bad),
                     "amt_ratio_median": ratios[len(ratios) // 2] if ratios else None,
                     "worst": sorted(bad, key=lambda r: -max(abs(r["close_diff"]), abs(r["high_diff"]), abs(r["low_diff"])))[:5]}
    return out


def cross_backtest(symbols, freq="m5", ind="kdj", side="long", t_share=1 / 3):
    """单纯的金叉 / 死叉做T：side=long 先买后卖（金叉买、死叉卖），short 先卖后买（死叉卖、金叉买回）；
    一天可以做多轮，14:30 后不开新的，14:50 还没还原就按收盘前那根还原。成交价 = 出信号那根K线的收盘价，一来一回扣 RULES['cost']。"""
    per = []
    for s in symbols:
        bars = stored(s, freq)
        if len(bars) < 100:
            continue
        if ind == "kdj":
            a, b, _ = kdj(bars)
        else:
            a, b, _ = macd([x["close"] for x in bars])
        days = sorted(split_days(bars))[2:]          # 前两天让指标跑稳
        keep = set(days)
        pos, cur, day_pnl = None, None, {}
        for i in range(1, len(bars)):
            x = bars[i]
            d, t = x["dt"][:10], x["dt"][11:16]
            if d not in keep:
                continue
            if d != cur:
                cur, pos = d, None
                day_pnl[d] = []
            gold = a[i - 1] <= b[i - 1] and a[i] > b[i]
            dead = a[i - 1] >= b[i - 1] and a[i] < b[i]
            c = x["close"]
            if pos is not None:
                exit_ = (dead if side == "long" else gold) or t >= RULES["force"]
                if exit_:
                    g = (c / pos - 1) if side == "long" else (pos / c - 1)
                    day_pnl[d].append(g - RULES["cost"])
                    pos = None
                continue
            if t < RULES["last_open"] and (gold if side == "long" else dead):
                pos = c
        for d, ps in day_pnl.items():
            per.append({"symbol": s, "day": d, "rounds": len(ps), "pnl_t": sum(ps), "pnl_total": t_share * sum(ps),
                        "wins": sum(1 for p in ps if p > 0), "gross": sum(p + RULES["cost"] for p in ps)})
    n = sum(r["rounds"] for r in per)
    by_day = {}
    for r in per:
        by_day.setdefault(r["day"], []).append(r["pnl_total"])
    da = [sum(v) / len(v) for v in by_day.values()]
    return {"freq": freq, "ind": ind, "side": side, "stock_days": len(per), "days": len(by_day), "rounds": n,
            "rounds_per_stock_day": n / len(per) if per else None, "win_rate": sum(r["wins"] for r in per) / n if n else None,
            "avg_round": sum(r["pnl_t"] for r in per) / n if n else None,
            "avg_round_gross": sum(r["gross"] for r in per) / n if n else None,
            "avg_day_total": sum(da) / len(da) if da else None, "worst_stock_day_total": min((r["pnl_total"] for r in per), default=None),
            "best_day": max(da, default=None), "worst_day": min(da, default=None)}


# ---------------- v2：只在“明显见顶 / 见底”时做（2026-12-21 用户：按文章思路，不用每天做，信号明确才做） ----------------
RULES_V2 = {
    "version": "v2（明显见顶 / 见底才做：偏离均价线 + 量价背离 + MACD 背离 + KDJ 高低位交叉 + 冲高回落 / 探底回升，打分够高才提示）",
    "min_score": 5, "div_vol": 0.7, "peak_skip": 2, "peak_gap": 4, "retest": 0.002,
}


def score_bars(m5, day=None):
    """当天每根（走完的）5 分钟K的见顶分、见底分（0–7）和明细。只用这根及以前的K线。
    见顶：偏离均价线 ≥ 1 个带宽 +1、≥ 1.5 个 +2；冲到前高附近（≥ 前高 − 0.2%）且这一波量 ≤ 前一波 0.7 倍（量价背离）+2，
          否则这一波量低于当天中位数（量跟不上）+1；MACD DIF 比前高时低（顶背离）+1；KDJ 高位死叉 +1；顶分型确认或冲高回落（上影线过半）+1。
    见底对称：偏离 ≤ −1 / −1.5 个带宽；跌到前低附近且这一波量 ≤ 前一波 0.7 倍（下跌缩量）+2，或量缩到中位数 0.6 倍以下 +1；
          MACD 底背离 +1；KDJ 低位金叉 +1；底分型确认或探底回升（下影线过半）+1。
    （K线形态那一项：2026-12-21 起用缠论顶 / 底分型确认，没形成分型时看上 / 下影线过半。）"""
    R = RULES_V2
    days = split_days(m5)
    day = day or max(days)
    prev_days = [days[d] for d in sorted(days) if d < day][-5:]
    band, amp = band_of(prev_days)
    hist_bars = [b for d in sorted(days) if d <= day for b in days[d]]
    dif, _, _ = macd([b["close"] for b in hist_bars])
    K, D, _ = kdj(hist_bars)
    idx = [i for i, b in enumerate(hist_bars) if b["dt"][:10] == day]
    tb = [hist_bars[i] for i in idx]
    vw = vwap(tb)
    out = []
    for j, i in enumerate(idx):
        b = tb[j]
        c, hi, lo, op = b["close"], b["high"], b["low"], b["open"]
        rng = (hi - lo) or 1e-9
        vols = sorted((x["vol"] or 0) for x in tb[1:j + 1]) or [b["vol"] or 0]
        med = vols[len(vols) // 2] or 1
        push = lambda k: sum((x["vol"] or 0) for x in tb[max(0, k - 2):k + 1]) / min(3, k + 1)      # noqa: E731
        dev = c / vw[j] - 1
        top, bot, tw, bw = 0, 0, [], []
        # 偏离均价线
        if dev >= 1.5 * band:
            top += 2; tw.append(f"高于均价线 {dev * 100:.1f}%（≥ 1.5 个带宽）")
        elif dev >= band:
            top += 1; tw.append(f"高于均价线 {dev * 100:.1f}%")
        if dev <= -1.5 * band:
            bot += 2; bw.append(f"低于均价线 {-dev * 100:.1f}%（≥ 1.5 个带宽）")
        elif dev <= -band:
            bot += 1; bw.append(f"低于均价线 {-dev * 100:.1f}%")
        # 前高 / 前低（开盘头两根不算，至少隔 4 根）
        lo_k, hi_k = R["peak_skip"], j - R["peak_gap"]
        pk = max(range(lo_k, hi_k + 1), key=lambda k: tb[k]["high"]) if hi_k >= lo_k else None
        tr = min(range(lo_k, hi_k + 1), key=lambda k: tb[k]["low"]) if hi_k >= lo_k else None
        now_push = push(j)
        if pk is not None and hi >= tb[pk]["high"] * (1 - R["retest"]) and now_push <= R["div_vol"] * push(pk):
            top += 2; tw.append(f"冲到前高附近，这一波量只有前一波的 {now_push / max(push(pk), 1):.0%}（量价背离）")
        elif j >= 3 and c > tb[j - 3]["close"] and now_push < med:
            top += 1; tw.append("冲高量跟不上")
        if tr is not None and lo <= tb[tr]["low"] * (1 + R["retest"]) and now_push <= R["div_vol"] * push(tr):
            bot += 2; bw.append(f"跌到前低附近，这一波量只有前一波的 {now_push / max(push(tr), 1):.0%}（下跌缩量）")
        elif (b["vol"] or 0) <= RULES_V1["dry_vol"] * med and j >= 3:
            bot += 1; bw.append("量缩到极致")
        if pk is not None and hi >= tb[pk]["high"] * (1 - R["retest"]) and dif[i] < dif[idx[pk]]:
            top += 1; tw.append("MACD 顶背离")
        if tr is not None and lo <= tb[tr]["low"] * (1 + R["retest"]) and dif[i] > dif[idx[tr]]:
            bot += 1; bw.append("MACD 底背离")
        if i >= 1 and K[i - 1] >= D[i - 1] and K[i] < D[i] and K[i - 1] >= RULES["kdj_hi"]:
            top += 1; tw.append("KDJ 高位死叉")
        if i >= 1 and K[i - 1] <= D[i - 1] and K[i] > D[i] and K[i - 1] <= RULES["kdj_lo"]:
            bot += 1; bw.append("KDJ 低位金叉")
        # K线形态：缠论顶 / 底分型确认（前一根的高点、低点都比两边高 / 低，这根走完就确认）；没有分型再看冲高回落 / 探底回升
        if j >= 2:
            a0, a1 = tb[j - 2], tb[j - 1]
            top_fx = a1["high"] > a0["high"] and a1["high"] > hi and a1["low"] > a0["low"] and a1["low"] > lo
            bot_fx = a1["low"] < a0["low"] and a1["low"] < lo and a1["high"] < a0["high"] and a1["high"] < hi
        else:
            top_fx = bot_fx = False
        if top_fx or (hi - max(c, op)) / rng >= 0.5:
            top += 1; tw.append("顶分型确认" if top_fx else "冲高回落")
        if bot_fx or (min(c, op) - lo) / rng >= 0.5:
            bot += 1; bw.append("底分型确认" if bot_fx else "探底回升")
        out.append({"j": j, "t": b["dt"][11:16], "close": c, "vwap": vw[j], "dev": dev, "band": band, "amp": amp,
                    "top": top, "bot": bot, "top_why": tw, "bot_why": bw,
                    "top_ok": dev >= band and any("量" in x for x in tw), "bot_ok": dev <= -band and any("量" in x for x in bw)})
    return {"bars": out, "day_bars": tb, "band": band, "amp": amp}


def event_study(symbols, min_score=3):
    """见顶分 / 见底分越高，之后是不是越容易反转：每个分数档统计之后 30 分钟、60 分钟、到 14:50 的涨跌
    （见顶看跌了多少、见底看涨了多少，正数 = 方向对），以及方向对的比例。每只股票每天每个方向只取当天第一次达到这个分数的K线。"""
    acc, base = {}, {"n": 0, "r60": 0.0, "rc": 0.0}
    for s in symbols:
        m5 = stored(s, "m5")
        days = split_days(m5)
        ds = sorted(days)
        for k, d in enumerate(ds):
            if k < 2 or len(days[d]) < 40:
                continue
            sc = score_bars([b for x in ds[max(0, k - 6):k + 1] for b in days[x]], d)
            tb = sc["day_bars"]
            idx_force = next((n for n, b in enumerate(tb) if b["dt"][11:16] >= RULES["force"]), len(tb) - 1)
            for x in sc["bars"]:        # 对照：所有K线之后 60 分钟、到 14:50 的平均涨跌（不分方向）
                if RULES_V1["min_bars"] <= x["j"] and x["t"] < RULES["last_open"]:
                    base["n"] += 1
                    base["r60"] += tb[min(x["j"] + 12, len(tb) - 1)]["close"] / x["close"] - 1
                    base["rc"] += tb[idx_force]["close"] / x["close"] - 1
            seen = set()
            for x in sc["bars"]:
                if x["t"] >= RULES["last_open"] or x["j"] < RULES_V1["min_bars"]:
                    continue
                for side in ("top", "bot"):
                    v = x[side]
                    if v < min_score or not x[side + "_ok"]:
                        continue
                    key = (side, v)
                    if key in seen:
                        continue
                    seen.add(key)
                    j, c = x["j"], x["close"]
                    sign = -1 if side == "top" else 1
                    f = lambda n: sign * (tb[min(j + n, len(tb) - 1)]["close"] / c - 1)      # noqa: E731
                    rc = sign * (tb[idx_force]["close"] / c - 1)
                    g = acc.setdefault((side, v), {"n": 0, "r30": 0.0, "r60": 0.0, "rc": 0.0, "hit60": 0, "hitc": 0})
                    g["n"] += 1; g["r30"] += f(6); g["r60"] += f(12); g["rc"] += rc
                    g["hit60"] += f(12) > 0; g["hitc"] += rc > 0
    rows = []
    for (side, v), g in sorted(acc.items()):
        n = g["n"]
        rows.append({"side": "见顶" if side == "top" else "见底", "score": v, "n": n, "r30": g["r30"] / n, "r60": g["r60"] / n,
                     "r_close": g["rc"] / n, "hit60": g["hit60"] / n, "hit_close": g["hitc"] / n})
    bn = base["n"] or 1
    return {"rows": rows, "base": {"n": base["n"], "r60": base["r60"] / bn, "r_close": base["rc"] / bn}}


def hints_v2(m5, day=None, up=None, down=None, closed_until=None, ctx=None, paused=False, opts=None):
    """v2：只在明显见顶 / 见底时做。见顶 → 先卖后买，见底 → 先买后卖；一天最多一轮。
    opts：min_score（门槛，默认 5）、exit（A = 回到均价线或出现反向信号（≥ 3 分）且已有 0.5% 利润就还原；
          B = 拿到反向信号（≥ 4 分）才还原）、opp（B 的反向信号分数）。都有止损和 14:50 强制还原。
    不做的日子同 v1（结构走坏、突破日、量能极端、昨天止损）；单边日只做顺势那一边（单边下跌只高抛、单边上涨只低吸）。"""
    R0, R1 = RULES, RULES_V1
    o = dict({"min_score": RULES_V2["min_score"], "exit": "B", "opp": 4, "flip": False}, **(opts or {}))
    # flip（2026-12-21 事件研究后加的对照）：把“见顶 / 见底”当成波段还在延续——见底分高 → 先卖后买、见顶分高 → 先买后卖，拿到 14:50（只有止损）
    ctx = ctx or {}
    if not m5:
        return {"hints": [], "open": None, "band": None, "amp": None, "mode": "v2", "blocks": []}
    sc = score_bars(m5, day)
    tb, band = sc["day_bars"], sc["band"]
    stop = max(R0["stop_min"], band * R0["stop_band"])
    out, pos, rounds, blocks, cum_amt, above = [], None, 0, [], 0.0, 0
    day_block = ("结构走坏（昨收在 20 日线下、20 日线向下），停做T" if ctx.get("broken") else
                 "昨天止损过，今天停一天" if paused else None)
    for x in sc["bars"]:
        j, t, c = x["j"], x["t"], x["close"]
        if closed_until and t > closed_until:
            break
        b = tb[j]
        cum_amt += c * (b["vol"] or 0)
        above += c > x["vwap"]
        share = above / (j + 1)
        tw = R1["trend_win"]
        vws = [y["vwap"] for y in sc["bars"][:j + 1]]
        trend_up = j >= tw and share >= R1["trend_share"] and vws[j] > vws[j - tw]
        trend_down = j >= tw and (1 - share) >= R1["trend_share"] and vws[j] < vws[j - tw]
        pace = cum_amt / (ctx["avg_amt"] * _frac(t)) if ctx.get("avg_amt") else None
        hi_today = max(y["high"] for y in tb[:j + 1])
        blocks = [y for y in (
            day_block,
            "平台突破日（创 20 日新高且放量），突破当天不做T" if ctx.get("hi20") and hi_today > ctx["hi20"] and pace and pace >= R1["brk_pace"] else None,
            f"量能极端（成交额是平时同一时刻的 {pace:.1f} 倍），不做T" if pace and pace >= R1["extreme_pace"] else None,
            "离涨停 / 跌停不到 1%，不做T" if (up and c >= up * (1 - R0["limit_gap"])) or (down and c <= down * (1 + R0["limit_gap"])) else None,
        ) if y]
        side_block = {"sell": "单边上涨，不高抛（会卖飞）" if trend_up else None, "buy": "单边下跌，不低吸（是接刀）" if trend_down else None}
        if pos:
            short = pos["side"] == "sell"
            gain = (pos["price"] / c - 1) if short else (c / pos["price"] - 1)
            opp = x["bot"] if short else x["top"]
            why = x["bot_why"] if short else x["top_why"]
            kind = None
            if gain <= -stop:
                kind, reason = ("止损接回" if short else "止损卖出"), f"反向走了 {-gain * 100:.1f}%（止损 {stop * 100:.1f}%）"
            elif t >= R0["force"]:
                kind, reason = ("收盘前接回" if short else "收盘前卖出"), f"14:50 按计划还原，{'赚' if gain >= 0 else '亏'} {abs(gain) * 100:.1f}%"
            elif o["flip"]:
                pass
            elif o["exit"] == "A" and gain >= R0["take_min"] and ((c <= x["vwap"] * 1.001) if short else (c >= x["vwap"] * 0.999)):
                kind, reason = ("接回" if short else "卖出还原"), f"回到均价线，赚 {gain * 100:.1f}%"
            elif o["exit"] == "A" and gain >= R0["take_min"] and opp >= 3:
                kind, reason = ("接回" if short else "卖出还原"), f"出现{'见底' if short else '见顶'}迹象（{opp} 分：{'、'.join(why)}），赚 {gain * 100:.1f}%"
            elif o["exit"] == "B" and opp >= o["opp"]:
                kind, reason = ("接回" if short else "卖出还原"), f"出现{'见底' if short else '见顶'}信号（{opp} 分：{'、'.join(why)}），{'赚' if gain >= 0 else '亏'} {abs(gain) * 100:.1f}%"
            if kind:
                out.append({"t": t, "kind": kind, "side": "buy" if short else "sell", "price": c, "reason": reason,
                            "pnl": gain - R0["cost"], "open_t": pos["t"], "open_price": pos["price"]})
                pos = None
            continue
        if blocks or t >= R0["last_open"] or rounds >= R1["max_rounds"] or j < R1["min_bars"]:
            continue
        if o["flip"]:
            mok = {"sell": True, "buy": True}
            if o.get("mkt"):
                mk = ctx.get("mkt") or {}
                times = [y["t"] for y in sc["bars"]]
                m_now, m_prev = mk.get(t), mk.get(times[max(0, j - 6)])
                pc = ctx.get("prev_close")
                if m_now is None or m_prev is None or not pc:
                    mok = {"sell": False, "buy": False}
                else:
                    r_ = c / pc - 1
                    mok = {"sell": m_now - m_prev < 0 and r_ < m_now, "buy": m_now - m_prev > 0 and r_ > m_now}
            if x["bot"] >= o["min_score"] and x["bot_ok"] and not side_block["sell"] and not trend_up and mok["sell"]:
                pos = {"t": t, "side": "sell", "price": c, "score": x["bot"]}
                out.append({"t": t, "kind": "顺势先卖", "side": "sell", "price": c, "score": x["bot"],
                            "reason": f"下跌波段还在走（{x['bot']} 分：{'、'.join(x['bot_why'])}）" + ("，大盘也在跌、个股比大盘弱" if o.get("mkt") else "") + "，先卖、尾盘接回"})
                rounds += 1
            elif x["top"] >= o["min_score"] and x["top_ok"] and not side_block["buy"] and not trend_down and mok["buy"]:
                pos = {"t": t, "side": "buy", "price": c, "score": x["top"]}
                out.append({"t": t, "kind": "顺势先买", "side": "buy", "price": c, "score": x["top"],
                            "reason": f"上涨波段还在走（{x['top']} 分：{'、'.join(x['top_why'])}）" + ("，大盘也在涨、个股比大盘强" if o.get("mkt") else "") + "，先买、尾盘卖出"})
                rounds += 1
            continue
        if x["top"] >= o["min_score"] and x["top_ok"] and not side_block["sell"]:
            pos = {"t": t, "side": "sell", "price": c, "score": x["top"]}
            out.append({"t": t, "kind": "高抛", "side": "sell", "price": c, "score": x["top"],
                        "reason": f"明显见顶（{x['top']} 分）：{'、'.join(x['top_why'])}" + ("；单边下跌，顺势拿到尾盘或见底信号" if trend_down else "")})
            rounds += 1
        elif x["bot"] >= o["min_score"] and x["bot_ok"] and not side_block["buy"]:
            pos = {"t": t, "side": "buy", "price": c, "score": x["bot"]}
            out.append({"t": t, "kind": "低吸", "side": "buy", "price": c, "score": x["bot"],
                        "reason": f"明显见底（{x['bot']} 分）：{'、'.join(x['bot_why'])}" + ("；单边上涨，顺势拿到尾盘或见顶信号" if trend_up else "")})
            rounds += 1
    opened = None
    if pos:
        short = pos["side"] == "sell"
        opened = dict(pos, take=None, stop=pos["price"] * (1 + stop if short else 1 - stop))
    if rounds >= R1["max_rounds"] and not pos and out:
        blocks = blocks + ["今天这一轮已做完（做T最忌连做）"]
    if o.get("flip") and o.get("mkt") and not ctx.get("mkt"):
        blocks = blocks + ["取不到大盘（中证1000）分钟线，先不提示"]
    return {"hints": out, "open": opened, "band": band, "amp": sc["amp"], "stop": stop, "mode": "v2",
            "blocks": blocks + [y for y in (side_block["sell"], side_block["buy"]) if y] if sc["bars"] else blocks}


def _halves(rs):
    """前一半交易日 / 后一半交易日分开看（防止只是碰巧在某几天好）。"""
    ds = sorted({x["day"] for x in rs})
    if len(ds) < 2:
        return []
    cut = ds[len(ds) // 2]
    out = []
    for name, part in (("前半段", [x for x in rs if x["day"] < cut]), ("后半段", [x for x in rs if x["day"] >= cut])):
        n = sum(x["rounds"] for x in part)
        days = {}
        for x in part:
            days.setdefault(x["day"], []).append(x["pnl_total"])
        out.append({"name": name, "from": min(days) if days else None, "to": max(days) if days else None, "rounds": n,
                    "win_rate": sum(x["wins"] for x in part) / n if n else None,
                    "avg_round": sum(x["pnl_t"] for x in part) / n if n else None,
                    "avg_day_total": sum(sum(v) / len(v) for v in days.values()) / len(days) if days else None})
    return out


# ---------------- v4：确认拐头的波段做T（2026-12-21：一天最多一两次，只在明显的顶底做） ----------------
def swing_hints(m5, day=None, up=None, down=None, closed_until=None, opts=None):
    """价格从当天的波段高点回落 th（= 带宽 × th_mult）才算“顶已出来、下跌波段开始”→ 先卖；从波段低点反弹 th 算“底已出来”→ 先买。
    反方向再确认时还原（并可按新方向开下一笔），一天最多 max_rounds 次开仓；start 前、last_open 后不开新的，14:50 一定还原。
    exhaust：拐头前那个高点 / 低点附近（前后各一根）要有衰竭迹象（见顶 / 见底分 ≥ 3 且含量能项）才算“明显”；
    vwap：确认时还要收在均价线另一侧（顶 → 收在均价线下，底 → 收在均价线上）。"""
    o = dict({"th_mult": 1.0, "exhaust": False, "vwap": False, "max_rounds": 2, "start": "09:45", "last_open": "14:00"}, **(opts or {}))
    empty = {"hints": [], "open": None, "band": None, "amp": None, "mode": "v4", "blocks": []}
    if not m5:
        return empty
    sc = score_bars(m5, day)
    bars, tb, band = sc["bars"], sc["day_bars"], sc["band"]
    if not bars:
        return dict(empty, band=band, amp=sc["amp"])
    th = band * o["th_mult"]
    out, pos, rounds = [], None, 0
    hi_j = lo_j = 0
    trend = None                     # None：还没确认过；"up" / "down"：当前波段方向
    def tired(side, e):
        rng = range(max(0, e - 1), min(len(bars), e + 2))
        return any(bars[k][side] >= 3 and any("量" in w for w in bars[k][side + "_why"]) for k in rng)
    for x in bars:
        j, t, c = x["j"], x["t"], x["close"]
        if closed_until and t > closed_until:
            break
        if tb[j]["close"] >= tb[hi_j]["close"]:
            hi_j = j
        if tb[j]["close"] <= tb[lo_j]["close"]:
            lo_j = j
        sig = None
        if trend != "down" and c <= tb[hi_j]["close"] * (1 - th):
            sig, ext = "top", hi_j
        elif trend != "up" and c >= tb[lo_j]["close"] * (1 + th):
            sig, ext = "bot", lo_j
        if sig:
            trend = "down" if sig == "top" else "up"
            # 新波段从这里开始重新找高 / 低点
            hi_j = lo_j = j
        # 还原：反方向确认 / 14:50
        if pos:
            short = pos["side"] == "sell"
            gain = (pos["price"] / c - 1) if short else (c / pos["price"] - 1)
            kind = None
            if t >= RULES["force"]:
                kind, reason = ("收盘前接回" if short else "收盘前卖出"), f"14:50 还原，{'赚' if gain >= 0 else '亏'} {abs(gain) * 100:.1f}%"
            elif (sig == "bot" and short) or (sig == "top" and not short):
                kind, reason = ("接回" if short else "卖出还原"), f"{'底' if short else '顶'}已确认（从波段{'低' if short else '高'}点{'反弹' if short else '回落'} {th * 100:.1f}%），{'赚' if gain >= 0 else '亏'} {abs(gain) * 100:.1f}%"
            if kind:
                out.append({"t": t, "kind": kind, "side": "buy" if short else "sell", "price": c, "reason": reason,
                            "pnl": gain - RULES["cost"], "open_t": pos["t"], "open_price": pos["price"]})
                pos = None
        if not sig or pos or rounds >= o["max_rounds"] or t < o["start"] or t >= o["last_open"]:
            continue
        side = "top" if sig == "top" else "bot"
        if near := ((up and c >= up * (1 - RULES["limit_gap"])) or (down and c <= down * (1 + RULES["limit_gap"]))):
            continue
        if o["exhaust"] and not tired(side, ext):
            continue
        if o["vwap"] and ((side == "top" and c >= x["vwap"]) or (side == "bot" and c <= x["vwap"])):
            continue
        why = bars[ext][side + "_why"]
        if side == "top":
            pos = {"t": t, "side": "sell", "price": c}
            out.append({"t": t, "kind": "先卖（顶已确认）", "side": "sell", "price": c,
                        "reason": f"从 {bars[ext]['t']} 的波段高点 {tb[ext]['close']:.2f} 回落 {th * 100:.1f}%，下跌波段开始" + (f"；高点处：{'、'.join(why)}" if why else "")})
        else:
            pos = {"t": t, "side": "buy", "price": c}
            out.append({"t": t, "kind": "先买（底已确认）", "side": "buy", "price": c,
                        "reason": f"从 {bars[ext]['t']} 的波段低点 {tb[ext]['close']:.2f} 反弹 {th * 100:.1f}%，上涨波段开始" + (f"；低点处：{'、'.join(why)}" if why else "")})
        rounds += 1
    opened = None
    if pos:
        short = pos["side"] == "sell"
        opened = dict(pos, take=None, stop=None)
    return {"hints": out, "open": opened, "band": band, "amp": sc["amp"], "th": th, "mode": "v4", "blocks": []}
