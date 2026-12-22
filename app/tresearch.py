"""日内做T买卖点优化（2026-12-22，用 BaoStock 一年 5 分钟线；用户：买卖点再优化下）。

做法（防止调参调成“刚好适合这段数据”）：
1. 一年里所有见顶 / 见底分 ≥ 3 的K线都当候选点，记下当时的环境（分数、离均价线几个带宽、大盘走向、个股相对大盘、时间、
   不做T的日子标记），以及当天之后到 14:50 的收盘价和均价线（每只每天存一份）。
2. 大盘：没有指数分钟线，用这 100 多只票同一时刻相对昨收的平均涨跌当大盘。
3. 买点（过滤）× 卖点（还原）的组合都模拟一遍：每只每天最多一轮（当天第一个过了过滤的候选点），顺势方向（见底分 → 先卖、见顶分 → 先买），
   成交价 = 出信号那根 5 分钟K的收盘价，一来一回扣 0.2%。
4. 只用前半年挑最好的组合（至少 300 轮），后半年检验；结果存 data/b5/tresearch.json。
"""
import json
import logging
import threading
from array import array

from . import intraday, market

log = logging.getLogger("tsignal.tresearch")
state = {"running": False, "msg": "", "started": None, "finished": None}
COST = intraday.RULES["cost"]
# 2026-12-22 用户账户佣金万一：一来一回固定约 0.072%（佣金两边 0.02% + 卖出印花税 0.05% + 过户费 0.002%），再加滑点
COSTS = {"0.20%（原来的假设）": 0.002, "0.17%（万一 + 滑点每边 0.05%）": 0.0017, "0.13%（万一 + 滑点每边 0.03%）": 0.0013,
         "0.10%（万一 + 滑点每边 0.015%）": 0.001}


def _days(sym):
    from . import bsdata
    return intraday.split_days(bsdata.load(sym))


def market_proxy(symbols):
    """{(day, "HH:MM"): 平均相对昨收涨跌}"""
    acc = {}
    for s in symbols:
        days = _days(s)
        ds = sorted(days)
        for k in range(1, len(ds)):
            pc = days[ds[k - 1]][-1]["close"]
            if pc <= 0:
                continue
            for b in days[ds[k]]:
                key = (ds[k], b["dt"][11:16])
                v = acc.get(key)
                r = b["close"] / pc - 1
                if v is None:
                    acc[key] = [r, 1]
                else:
                    v[0] += r; v[1] += 1
    return {k: v[0] / v[1] for k, v in acc.items() if v[1] >= 20}


def extract(symbols, proxy):
    """候选点和每只每天的走势。events：元组；paths：{(sym, day): (closes, vwaps, times)}。"""
    R1 = intraday.RULES_V1
    events, paths = [], {}
    for s in symbols:
        days = _days(s)
        ds = sorted(days)
        for k, d in enumerate(ds):
            if k < 2 or len(days[d]) < 40:
                continue
            try:
                sc = intraday.score_bars([b for x in ds[max(0, k - 6):k + 1] for b in days[x]], d)
            except Exception as e:      # noqa: BLE001
                log.info("score %s %s: %s", s, d, e)
                continue
            tb, bars, band = sc["day_bars"], sc["bars"], sc["band"]
            if not bars or not band:
                continue
            ctx = intraday.ctx_from_days(days, d)
            pc = ctx.get("prev_close") or days[ds[k - 1]][-1]["close"]
            up, dn = intraday._limits(s, pc)
            times = [x["t"] for x in bars]
            paths[(s, d)] = (array("f", [x["close"] for x in bars]), array("f", [x["vwap"] for x in bars]), times)
            above, cum = 0, 0.0
            gap = tb[0]["open"] / pc - 1 if pc else 0
            for x in bars:
                j, t, c = x["j"], x["t"], x["close"]
                above += c > x["vwap"]
                cum += c * (tb[j]["vol"] or 0)
                if j < R1["min_bars"] or t >= intraday.RULES["last_open"]:
                    continue
                cands = [sd for sd, sc_, ok in (("sell", x["bot"], x["bot_ok"]), ("buy", x["top"], x["top_ok"])) if sc_ >= 3 and ok]
                if not cands:
                    continue
                share = above / (j + 1)
                tw = R1["trend_win"]
                trend_up = j >= tw and share >= R1["trend_share"] and bars[j]["vwap"] > bars[j - tw]["vwap"]
                trend_down = j >= tw and (1 - share) >= R1["trend_share"] and bars[j]["vwap"] < bars[j - tw]["vwap"]
                pace = cum / (ctx["avg_amt"] * intraday._frac(t)) if ctx.get("avg_amt") else None
                hi_today = max(y["high"] for y in tb[:j + 1])
                blocked = bool(ctx.get("broken") or (ctx.get("hi20") and hi_today > ctx["hi20"] and pace and pace >= R1["brk_pace"])
                               or (pace and pace >= R1["extreme_pace"]) or c >= up * (1 - intraday.RULES["limit_gap"]) or c <= dn * (1 + intraday.RULES["limit_gap"]))
                m_now = proxy.get((d, t))
                m_prev = proxy.get((d, times[j - 6])) if j >= 6 else proxy.get((d, times[0]))
                m30 = (m_now - m_prev) if (m_now is not None and m_prev is not None) else None
                for sd in cands:
                    score = x["bot"] if sd == "sell" else x["top"]
                    events.append((s, d, j, t, sd, score, x["dev"] / band, band, blocked, trend_up, trend_down,
                                   m_now, m30, c / pc - 1, gap))
    return events, paths


E = {k: i for i, k in enumerate(("sym", "day", "j", "t", "side", "score", "devb", "band", "blocked", "tup", "tdown", "mkt", "m30", "ret", "gap"))}


def pnl(ev, path, exit_, cost=COST):
    """按卖点规则算这一轮的收益（做T那部分）；cost 默认 0.2%，gross=True 时不扣成本。"""
    closes, vwaps, times = path
    j, short, band = ev[E["j"]], ev[E["side"]] == "sell", ev[E["band"]]
    p0 = closes[j]
    stop = max(intraday.RULES["stop_min"], band * intraday.RULES["stop_band"])
    best = 0.0
    kind, arg = exit_
    end = next((n for n in range(j + 1, len(times)) if times[n] >= intraday.RULES["force"]), len(times) - 1)
    for n in range(j + 1, end + 1):
        c = closes[n]
        g = (p0 / c - 1) if short else (c / p0 - 1)
        best = max(best, g)
        if g <= -stop or n == end:
            return g - cost
        if kind == "tp" and g >= arg * band:
            return g - cost
        if kind == "trail" and best >= band and g <= best * arg:
            return g - cost
        if kind == "time" and n - j >= arg:
            return g - cost
        if kind == "vwap" and ((short and c > vwaps[n]) or (not short and c < vwaps[n])) and n - j >= 2:
            return g - cost
    return 0.0 - cost


FILTERS = {
    "s5": lambda e: e[E["score"]] >= 5,
    "s4": lambda e: e[E["score"]] >= 4,
}
MODS = {
    "": lambda e: True,
    "+大盘同向": lambda e: e[E["m30"]] is not None and ((e[E["side"]] == "sell" and e[E["m30"]] < 0) or (e[E["side"]] == "buy" and e[E["m30"]] > 0)),
    "+比大盘弱/强": lambda e: e[E["mkt"]] is not None and ((e[E["side"]] == "sell" and e[E["ret"]] < e[E["mkt"]]) or (e[E["side"]] == "buy" and e[E["ret"]] > e[E["mkt"]])),
    "+大盘同向+比大盘弱/强": lambda e: MODS["+大盘同向"](e) and MODS["+比大盘弱/强"](e),
    "+只做上午": lambda e: e[E["t"]] < "11:31",
    "+只做下午": lambda e: e[E["t"]] >= "13:00",
}
EXITS = {
    "拿到尾盘（现在）": ("close", None),
    "赚 1 个带宽就走": ("tp", 1.0), "赚 1.5 个带宽就走": ("tp", 1.5), "赚 2 个带宽就走": ("tp", 2.0),
    "浮盈回吐一半就走": ("trail", 0.5),
    "拿 60 分钟": ("time", 12), "拿 120 分钟": ("time", 24),
    "反穿均价线就走": ("vwap", None),
}


def simulate(events, paths, filt, exit_):
    """每只每天最多一轮：当天第一个过了过滤（且没被“不做T的日子 / 逆势”挡住）的候选点。返回 [(day, pnl)]。"""
    out, used = [], set()
    for ev in events:                                   # events 已按 sym, day, j 排好
        key = (ev[E["sym"]], ev[E["day"]])
        if key in used or ev[E["blocked"]]:
            continue
        if (ev[E["side"]] == "sell" and ev[E["tup"]]) or (ev[E["side"]] == "buy" and ev[E["tdown"]]):
            continue
        if not filt(ev):
            continue
        used.add(key)
        out.append((ev[E["day"]], pnl(ev, paths[key], exit_, 0.0)))
    return out


def _stats(rs, cost=COST):
    """rs 是不扣成本的 [(day, 收益)]；按 cost 扣完再统计。"""
    n = len(rs)
    if not n:
        return {"rounds": 0}
    by_m = {}
    for d, p in rs:
        by_m.setdefault(d[:7], []).append(p - cost)
    return {"rounds": n, "win_rate": sum(1 for _, p in rs if p - cost > 0) / n, "avg_round": sum(p for _, p in rs) / n - cost,
            "gross": sum(p for _, p in rs) / n,
            "months_pos": sum(1 for v in by_m.values() if sum(v) > 0), "months": len(by_m)}


def run():
    from . import bsdata
    state.update(running=True, msg="算大盘", started=market.now().isoformat(timespec="seconds"), finished=None)
    try:
        syms = bsdata.symbols()
        proxy = market_proxy(syms)
        state["msg"] = "找候选点"
        events, paths = extract(syms, proxy)
        events.sort(key=lambda e: (e[E["sym"]], e[E["day"]], e[E["j"]]))
        days = sorted({e[E["day"]] for e in events})
        split = days[len(days) // 2]
        n_sd = len(paths)
        state["msg"] = f"模拟组合（{len(events)} 个候选点）"
        rows = []
        for fk, f in FILTERS.items():
            for mk, m in MODS.items():
                filt = (lambda f, m: lambda e: f(e) and m(e))(f, m)
                for ek, ex in EXITS.items():
                    rs = simulate(events, paths, filt, ex)
                    tr = [x for x in rs if x[0] < split]
                    te = [x for x in rs if x[0] >= split]
                    rows.append({"buy": f"{fk}{mk}", "exit": ek, "train": _stats(tr), "test": _stats(te), "all": _stats(rs),
                                 "per_stock_day": len(rs) / n_sd if n_sd else None,
                                 "by_cost": {ck: {"train": _stats(tr, c), "test": _stats(te, c), "all": _stats(rs, c)} for ck, c in COSTS.items()}})
        ok = [r for r in rows if r["train"]["rounds"] >= 300]
        ok.sort(key=lambda r: -r["train"]["avg_round"])
        best = ok[0] if ok else None
        mid = "0.13%（万一 + 滑点每边 0.03%）"
        best_mid = max(ok, key=lambda r: r["by_cost"][mid]["train"]["avg_round"]) if ok else None
        cur = next((r for r in rows if r["buy"] == "s5" and r["exit"] == "拿到尾盘（现在）"), None)
        out = {"meta": {"symbols": len(syms), "stock_days": n_sd, "events": len(events), "split": split,
                        "from": days[0] if days else None, "to": days[-1] if days else None, "cost": COST,
                        "at": market.now().isoformat(timespec="seconds")},
               "current": cur, "best_on_train": best, "best_on_train_mid_cost": best_mid, "top_train": ok[:12], "rows": rows}
        (bsdata.folder() / "tresearch.json").write_text(json.dumps(out, ensure_ascii=False))
        state["msg"] = f"完成：{len(events)} 个候选点、{len(rows)} 个组合"
    except Exception as e:      # noqa: BLE001
        log.exception("买卖点优化失败")
        state["msg"] = f"失败：{type(e).__name__} {e}"[:200]
    finally:
        state.update(running=False, finished=market.now().isoformat(timespec="seconds"))


def start():
    if state["running"]:
        return {"ok": False, "msg": "已经在跑了"}
    threading.Thread(target=run, daemon=True).start()
    return {"ok": True, "msg": "开始（大约 5–10 分钟）"}


def result():
    from . import bsdata
    p = bsdata.folder() / "tresearch.json"
    return {"state": state, "result": json.loads(p.read_text()) if p.exists() else None}
