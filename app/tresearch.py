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
    events, paths, dayinfo = [], {}, {}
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
            if len(tb) > 6 and pc:
                f6 = tb[:6]
                hi6, lo6 = max(b["high"] for b in f6), min(b["low"] for b in f6)
                amt6 = sum(b["close"] * (b["vol"] or 0) for b in f6)
                dayinfo[(s, d)] = {"gap_b": gap / band, "r30_b": (hi6 / lo6 - 1) / band if lo6 > 0 else None,
                                   "pace30": amt6 / (ctx["avg_amt"] * intraday._frac(tb[5]["dt"][11:16])) if ctx.get("avg_amt") else None,
                                   "orb_hi": hi6, "orb_lo": lo6, "band": band, "pc": pc, "up": up, "dn": dn,
                                   "blocked": bool(ctx.get("broken"))}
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
    return events, paths, dayinfo


E = {k: i for i, k in enumerate(("sym", "day", "j", "t", "side", "score", "devb", "band", "blocked", "tup", "tdown", "mkt", "m30", "ret", "gap"))}


def pnl(ev, path, exit_, cost=COST, reverse=False):
    """按卖点规则算这一轮的收益（做T那部分）；cost 默认 0.2%，gross=True 时不扣成本。"""
    closes, vwaps, times = path
    j, short, band = ev[E["j"]], (ev[E["side"]] == "sell") != reverse, ev[E["band"]]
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
        if kind == "touch" and ((short and c <= vwaps[n]) or (not short and c >= vwaps[n])):      # 高抛低吸：回到均价线就还原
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
        events, paths, _ = extract(syms, proxy)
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


# ---------------- 新方向（2026-12-22 用户：效果不行要接着优化） ----------------
# 1. 10:00 按开盘缺口、头 30 分钟振幅和量预判震荡日 / 单边日：震荡日按文章高抛低吸（回到均价线还原），单边日顺势拿到尾盘
# 2. 每只票分开：前半年看这只票高抛低吸和顺势哪个扣成本后为正，后半年按选的做
# 3. 开盘区间突破：10:00 后收盘突破头 30 分钟高点先买、跌破低点先卖，拿到尾盘（可加大盘同向）
state2 = {"running": False, "msg": "", "started": None, "finished": None}
MID = 0.0013


def _range_day(di):
    """10:00 的预判：缺口小于半个带宽、头 30 分钟振幅不到 1 个带宽、量不到平时 1.3 倍 → 震荡日。"""
    return (di.get("r30_b") is not None and abs(di["gap_b"]) < 0.5 and di["r30_b"] < 1.0 and (di["pace30"] or 0) < 1.3)


def _first(events, ok):
    """每只每天第一个满足 ok 的候选点（events 按 sym, day, j 排好）。"""
    seen, out = set(), []
    for ev in events:
        k = (ev[E["sym"]], ev[E["day"]])
        if k in seen or not ok(ev):
            continue
        seen.add(k)
        out.append(ev)
    return out


def _orb(paths, dayinfo, proxy, mkt=False):
    out = []
    for (s, d), (closes, vwaps, times) in paths.items():
        di = dayinfo.get((s, d))
        if not di or di["blocked"] or len(times) < 8:
            continue
        stop = max(intraday.RULES["stop_min"], di["band"] * intraday.RULES["stop_band"])
        end = next((n for n in range(len(times)) if times[n] >= intraday.RULES["force"]), len(times) - 1)
        for j in range(6, end):
            if times[j] >= intraday.RULES["last_open"]:
                break
            c = closes[j]
            side = "buy" if c > di["orb_hi"] else "sell" if c < di["orb_lo"] else None
            if not side or c >= di["up"] * 0.99 or c <= di["dn"] * 1.01:
                continue
            if mkt:
                m_now, m_prev = proxy.get((d, times[j])), proxy.get((d, times[max(0, j - 6)]))
                if m_now is None or m_prev is None or (side == "buy") != (m_now > m_prev):
                    continue
            g = 0.0
            for n in range(j + 1, end + 1):
                g = (closes[n] / c - 1) if side == "buy" else (c / closes[n] - 1)
                if g <= -stop:
                    break
            out.append((s, d, g))
            break
    return out


def _st(rs, split, cost=MID):
    tr = [(d, g) for _, d, g in rs if d < split]
    te = [(d, g) for _, d, g in rs if d >= split]
    return {"train": _stats(tr, cost), "test": _stats(te, cost), "train_lo": _stats(tr, 0.001), "test_lo": _stats(te, 0.001),
            "train_hi": _stats(tr, 0.0017), "test_hi": _stats(te, 0.0017)}


def run2():
    from . import bsdata
    state2.update(running=True, msg="算大盘", started=market.now().isoformat(timespec="seconds"), finished=None)
    try:
        syms = bsdata.symbols()
        proxy = market_proxy(syms)
        state2["msg"] = "找候选点"
        events, paths, dayinfo = extract(syms, proxy)
        events.sort(key=lambda e: (e[E["sym"]], e[E["day"]], e[E["j"]]))
        days = sorted({d for _, d in paths})
        split = days[len(days) // 2]
        after10 = lambda e: e[E["j"]] >= 6      # noqa: E731
        notblk = lambda e: not e[E["blocked"]]   # noqa: E731
        rng = lambda e: _range_day(dayinfo.get((e[E["sym"]], e[E["day"]]), {}))      # noqa: E731
        res = {}
        # 高抛低吸（文章）= 候选点反过来做：见顶分高先卖、见底分高先买，回到均价线还原
        def contra(ok):
            return [(e[E["sym"]], e[E["day"]], pnl(e, paths[(e[E["sym"]], e[E["day"]])], ("touch", None), 0.0, reverse=True)) for e in _first(events, ok)]
        def follow(ok):
            return [(e[E["sym"]], e[E["day"]], pnl(e, paths[(e[E["sym"]], e[E["day"]])], ("close", None), 0.0)) for e in _first(events, ok)]
        base_c = lambda e: notblk(e) and after10(e) and e[E["score"]] >= 4      # noqa: E731
        base_f = lambda e: notblk(e) and after10(e) and e[E["score"]] >= 5 and not ((e[E["side"]] == "sell" and e[E["tup"]]) or (e[E["side"]] == "buy" and e[E["tdown"]]))  # noqa: E731
        c_all, c_rng, c_trd = contra(base_c), contra(lambda e: base_c(e) and rng(e)), contra(lambda e: base_c(e) and not rng(e))
        f_all, f_rng, f_trd = follow(base_f), follow(lambda e: base_f(e) and rng(e)), follow(lambda e: base_f(e) and not rng(e))
        res["高抛低吸（文章，4 分，回到均价线还原）·所有日子"] = _st(c_all, split)
        res["高抛低吸·只在预判震荡日"] = _st(c_rng, split)
        res["高抛低吸·只在预判单边日（对照）"] = _st(c_trd, split)
        res["顺势（5 分，拿到尾盘）·所有日子"] = _st(f_all, split)
        res["顺势·只在预判单边日"] = _st(f_trd, split)
        res["顺势·只在预判震荡日（对照）"] = _st(f_rng, split)
        mix = {(s_, d_): g for s_, d_, g in c_rng}
        for s_, d_, g in f_trd:
            mix.setdefault((s_, d_), g)
        res["组合：震荡日高抛低吸 + 单边日顺势"] = _st([(s_, d_, g) for (s_, d_), g in mix.items()], split)
        res["开盘区间突破（10:00 后，拿到尾盘）"] = _st(_orb(paths, dayinfo, proxy), split)
        res["开盘区间突破 + 大盘同向"] = _st(_orb(paths, dayinfo, proxy, mkt=True), split)
        # 每只票分开定做法（前半年选，后半年验）
        per = {}
        for name, rs in (("高抛低吸", c_all), ("顺势", f_all), ("开盘突破", _orb(paths, dayinfo, proxy, mkt=True))):
            for s_, d_, g in rs:
                per.setdefault(s_, {}).setdefault(name, []).append((d_, g))
        chosen, test_rs, picks = {}, [], {"高抛低吸": 0, "顺势": 0, "开盘突破": 0, "不做": 0}
        for s_, modes in per.items():
            best, bv = None, 0.0
            for name, rs in modes.items():
                tr = [g for d_, g in rs if d_ < split]
                if len(tr) >= 15:
                    v = sum(tr) / len(tr) - MID
                    if v > bv:
                        best, bv = name, v
            chosen[s_] = {"mode": best or "不做", "train_avg": bv if best else None}
            picks[best or "不做"] += 1
            if best:
                test_rs += [(s_, d_, g) for d_, g in modes[best] if d_ >= split]
        res["每只票分开定做法（前半年选、后半年验）"] = {"test": _stats([(d_, g) for _, d_, g in test_rs], MID),
                                               "test_lo": _stats([(d_, g) for _, d_, g in test_rs], 0.001),
                                               "test_hi": _stats([(d_, g) for _, d_, g in test_rs], 0.0017), "picks": picks}
        from . import store
        mine = {}
        have = set(syms)
        for s_ in store.universe():
            if s_ in have:
                mine[s_] = {"name": store.name_of(s_), "chosen": chosen.get(s_, {"mode": "不做", "train_avg": None}),
                            "modes": {n: {"train": _stats([(d_, g) for d_, g in rs if d_ < split], MID),
                                          "test": _stats([(d_, g) for d_, g in rs if d_ >= split], MID)} for n, rs in per.get(s_, {}).items()}}
        rd = sum(1 for k in paths if _range_day(dayinfo.get(k, {})))
        out = {"meta": {"symbols": len(syms), "stock_days": len(paths), "split": split, "range_days": rd, "cost_mid": MID,
                        "at": market.now().isoformat(timespec="seconds")}, "results": res, "mine": mine}
        (bsdata.folder() / "tresearch2.json").write_text(json.dumps(out, ensure_ascii=False))
        state2["msg"] = "完成"
    except Exception as e:      # noqa: BLE001
        log.exception("新方向研究失败")
        state2["msg"] = f"失败：{type(e).__name__} {e}"[:200]
    finally:
        state2.update(running=False, finished=market.now().isoformat(timespec="seconds"))


def start2():
    if state2["running"]:
        return {"ok": False, "msg": "已经在跑了"}
    threading.Thread(target=run2, daemon=True).start()
    return {"ok": True, "msg": "开始（大约 3–5 分钟）"}


def result2():
    from . import bsdata
    p = bsdata.folder() / "tresearch2.json"
    return {"state": state2, "result": json.loads(p.read_text()) if p.exists() else None}


# ---------------- MACD 金叉死叉（2026-12-22 用户：MACD 金叉死叉看图大体能看出顶底） ----------------
# 测：5 分钟 MACD 金叉先买、死叉先卖（下一个反向交叉还原，最晚 14:50，有止损），以及
#     + 30 / 60 分钟 MACD 定方向（大周期红柱只做金叉、绿柱只做死叉）、+ 高位死叉 / 低位金叉（死叉在零轴上、金叉在零轴下）；
# 同时量滞后：死叉出现时价格已经离前面的高点多远、金叉时离低点多远，以及交叉之后到下一个反向交叉又走了多少。
state3 = {"running": False, "msg": "", "started": None, "finished": None}


def _agg(bars, n):
    """5 分钟K合成 n×5 分钟K（按天内顺序每 n 根一组）。返回 [(最后一根的 dt, close)]。"""
    out = []
    for d, bs in sorted(intraday.split_days(bars).items()):
        for k in range(0, len(bs), n):
            g = bs[k:k + n]
            out.append((g[-1]["dt"], g[-1]["close"]))
    return out


def run3():
    from . import bsdata
    state3.update(running=True, msg="计算", started=market.now().isoformat(timespec="seconds"), finished=None)
    try:
        syms = bsdata.symbols()
        variants = {"5 分钟金叉买 / 死叉卖": {}, "+ 30 分钟定方向": {"tf": 6}, "+ 60 分钟定方向": {"tf": 12},
                    "+ 高位死叉 / 低位金叉": {"zero": True}, "+ 30 分钟定方向 + 高位死叉 / 低位金叉": {"tf": 6, "zero": True}}
        res = {k: [] for k in variants}
        lag_top, lag_bot, after_dead, after_gold = [], [], [], []
        alld = set()
        for s in syms:
            bars = bsdata.load(s)
            if len(bars) < 500:
                continue
            closes = [b["close"] for b in bars]
            dif, dea, hist = intraday.macd(closes)
            big = {}
            for tf in (6, 12):
                ag = _agg(bars, tf)
                _, _, h2 = intraday.macd([c for _, c in ag])
                big[tf] = {dt_: h2[n] for n, (dt_, _) in enumerate(ag)}
            days = intraday.split_days(bars)
            ds = sorted(days)
            # 每根 5 分钟K对应的“最近一根走完的大周期柱”
            last_big = {6: None, 12: None}
            bigv = {6: [], 12: []}
            for b in bars:
                for tf in (6, 12):
                    if b["dt"] in big[tf]:
                        last_big[tf] = big[tf][b["dt"]]
                    bigv[tf].append(last_big[tf])
            idx_of_day = {}
            for n, b in enumerate(bars):
                idx_of_day.setdefault(b["dt"][:10], []).append(n)
            # 滞后统计（全天连续）
            ext_hi, ext_lo, last_cross = closes[0], closes[0], None
            for n in range(1, len(bars)):
                c = closes[n]
                ext_hi, ext_lo = max(ext_hi, c), min(ext_lo, c)
                dead = dif[n - 1] >= dea[n - 1] and dif[n] < dea[n]
                gold = dif[n - 1] <= dea[n - 1] and dif[n] > dea[n]
                if dead or gold:
                    if last_cross is not None:
                        pn, pk = last_cross
                        (after_gold if pk == "gold" else after_dead).append((c / closes[pn] - 1) if pk == "gold" else (closes[pn] / c - 1))
                    if dead:
                        lag_top.append(ext_hi / c - 1)
                    else:
                        lag_bot.append(c / ext_lo - 1)
                    last_cross = (n, "dead" if dead else "gold")
                    ext_hi = ext_lo = c
            for k, d in enumerate(ds):
                if k < 3 or len(days[d]) < 40:
                    continue
                alld.add(d)
                ids = idx_of_day[d]
                band, _ = intraday.band_of([days[x] for x in ds[max(0, k - 5):k]])
                stop = max(intraday.RULES["stop_min"], band * intraday.RULES["stop_band"])
                times = [bars[n]["dt"][11:16] for n in ids]
                end = next((m for m, t in enumerate(times) if t >= intraday.RULES["force"]), len(times) - 1)
                for name, o in variants.items():
                    pos, rounds = None, 0
                    for m in range(1, end + 1):
                        n = ids[m]
                        t, c = times[m], closes[n]
                        dead = dif[n - 1] >= dea[n - 1] and dif[n] < dea[n]
                        gold = dif[n - 1] <= dea[n - 1] and dif[n] > dea[n]
                        if pos:
                            side, p0 = pos
                            g = (c / p0 - 1) if side == "buy" else (p0 / c - 1)
                            if g <= -stop or m == end or (side == "buy" and dead) or (side == "sell" and gold):
                                res[name].append((d, g))
                                pos = None
                            else:
                                continue
                        if rounds >= 2 or t < "09:45" or t >= intraday.RULES["last_open"]:
                            continue
                        side = "buy" if gold else "sell" if dead else None
                        if not side:
                            continue
                        if o.get("tf"):
                            hv = bigv[o["tf"]][n]
                            if hv is None or (side == "buy" and hv <= 0) or (side == "sell" and hv >= 0):
                                continue
                        if o.get("zero") and ((side == "buy" and dif[n] >= 0) or (side == "sell" and dif[n] <= 0)):
                            continue
                        pos, rounds = (side, c), rounds + 1
        days = sorted(alld)
        split = days[len(days) // 2]
        out = {"meta": {"symbols": len(syms), "split": split, "at": market.now().isoformat(timespec="seconds")}, "results": {}}
        for name, rs in res.items():
            tr = [x for x in rs if x[0] < split]
            te = [x for x in rs if x[0] >= split]
            out["results"][name] = {"per_stock_day": len(rs) / max(1, len(days) * len(syms)),
                                    **{f"{p}_{ck}": _stats(x, c) for p, x in (("train", tr), ("test", te)) for ck, c in (("lo", 0.001), ("mid", MID), ("hi", 0.0017))}}
        med = lambda xs: sorted(xs)[len(xs) // 2] if xs else None      # noqa: E731
        avg = lambda xs: sum(xs) / len(xs) if xs else None      # noqa: E731
        out["lag"] = {"dead_from_high_avg": avg(lag_top), "dead_from_high_med": med(lag_top), "gold_from_low_avg": avg(lag_bot),
                      "gold_from_low_med": med(lag_bot), "after_dead_avg": avg(after_dead), "after_gold_avg": avg(after_gold),
                      "after_dead_win": sum(1 for x in after_dead if x > 0) / len(after_dead) if after_dead else None,
                      "after_gold_win": sum(1 for x in after_gold if x > 0) / len(after_gold) if after_gold else None, "n": len(lag_top) + len(lag_bot)}
        (bsdata.folder() / "tresearch3.json").write_text(json.dumps(out, ensure_ascii=False))
        state3["msg"] = "完成"
    except Exception as e:      # noqa: BLE001
        log.exception("MACD 研究失败")
        state3["msg"] = f"失败：{type(e).__name__} {e}"[:200]
    finally:
        state3.update(running=False, finished=market.now().isoformat(timespec="seconds"))


def start3():
    if state3["running"]:
        return {"ok": False, "msg": "已经在跑了"}
    threading.Thread(target=run3, daemon=True).start()
    return {"ok": True, "msg": "开始（大约 3 分钟）"}


def result3():
    from . import bsdata
    p = bsdata.folder() / "tresearch3.json"
    return {"state": state3, "result": json.loads(p.read_text()) if p.exists() else None}


# ---------------- 高抛 / 低吸参考线（压力 / 支撑）检验和改进（2026-12-22 用户：结合偏离均价线和量能把两根线做得更准） ----------------
# A. 线画得更准：10:00 用开盘缺口、头 30 分钟振幅、量能节奏预测“今天的振幅”（对数线性回归，前半年拟合、后半年检验），
#    和“前 5 天振幅中位数”比误差。
# B. 碰到线时判断：10:00 后价格第一次碰到压力线（今日最低 ×（1+振幅））/ 支撑线（今日最高 ÷（1+振幅）），
#    按偏离均价线（以振幅为单位）和量能（最近 3 根平均量 / 当天中位数）分组，看之后是回头还是突破；
#    在线上挂单做T（碰到压力线卖、碰到支撑线买），回到均价线或 14:50 还原，突破线再走 1/3 个振幅止损。
state4 = {"running": False, "msg": "", "started": None, "finished": None}


def _fit(rows):
    """最小二乘 y = a + b·x1 + c·x2 + d·x3。rows = [(x1, x2, x3, y)]。"""
    import numpy as np
    if len(rows) < 50:
        return None
    A = np.array([[1.0, r[0], r[1], r[2]] for r in rows])
    y = np.array([r[3] for r in rows])
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    return coef.tolist()


def run4():
    import math
    from . import bsdata
    state4.update(running=True, msg="计算", started=market.now().isoformat(timespec="seconds"), finished=None)
    try:
        syms = bsdata.symbols()
        days_all, amp_rows, sd = set(), [], []          # sd：每只每天的数据（第二遍用）
        for s in syms:
            days = intraday.split_days(bsdata.load(s))
            ds = sorted(days)
            for k, d in enumerate(ds):
                if k < 6 or len(days[d]) < 40:
                    continue
                tb = days[d]
                _, amp = intraday.band_of([days[x] for x in ds[k - 5:k]])
                if not amp:
                    continue
                pc = days[ds[k - 1]][-1]["close"]
                ctx = intraday.ctx_from_days(days, d)
                f6 = tb[:6]
                hi6, lo6 = max(b["high"] for b in f6), min(b["low"] for b in f6)
                amt6 = sum(b["close"] * (b["vol"] or 0) for b in f6)
                pace = amt6 / (ctx["avg_amt"] * intraday._frac(f6[-1]["dt"][11:16])) if ctx.get("avg_amt") else 1.0
                r30 = hi6 / lo6 - 1 if lo6 > 0 else amp
                gap = abs(tb[0]["open"] / pc - 1) if pc else 0
                act = max(b["high"] for b in tb) / min(b["low"] for b in tb) - 1
                x = (math.log(max(r30, 1e-4) / amp), math.log(max(pace, 0.05)), gap / amp)
                amp_rows.append((d, x, math.log(max(act, 1e-4) / amp)))
                sd.append((s, d, tb, amp, x))
                days_all.add(d)
        days_sorted = sorted(days_all)
        split = days_sorted[len(days_sorted) // 2]
        coef = _fit([(x[0], x[1], x[2], y) for d, x, y in amp_rows if d < split])
        pred = lambda x: coef[0] + coef[1] * x[0] + coef[2] * x[1] + coef[3] * x[2] if coef else 0.0      # noqa: E731
        def err(part):
            rs = [(abs(y), abs(y - pred(x))) for d, x, y in amp_rows if (d < split) == (part == "train")]
            n = len(rs) or 1
            return {"n": len(rs), "baseline_mae": sum(a for a, _ in rs) / n, "model_mae": sum(b for _, b in rs) / n}
        out = {"meta": {"symbols": len(syms), "stock_days": len(sd), "split": split, "at": market.now().isoformat(timespec="seconds")},
               "amp_model": {"coef": coef, "train": err("train"), "test": err("test"),
                             "note": "误差是 |ln(实际振幅 / 预测振幅)|，越小越准；baseline = 直接用前 5 天中位数"}}
        # B. 碰线事件
        ev = {"base": [], "model": []}
        for s, d, tb, amp, x in sd:
            for which, A in (("base", amp), ("model", amp * math.exp(pred(x)))):
                cum_pv = cum_v = 0.0
                hi = lo = None
                vols = []
                done = {"hi": False, "lo": False}
                end = next((n for n, b in enumerate(tb) if b["dt"][11:16] >= intraday.RULES["force"]), len(tb) - 1)
                vw = []
                for n, b in enumerate(tb):
                    cum_pv += b["close"] * (b["vol"] or 0)
                    cum_v += b["vol"] or 0
                    vw.append(cum_pv / cum_v if cum_v else b["close"])
                for n, b in enumerate(tb):
                    t = b["dt"][11:16]
                    if n >= 6 and t < intraday.RULES["last_open"] and hi is not None:
                        line_hi, line_lo = lo * (1 + A), hi / (1 + A)
                        med = sorted(vols)[len(vols) // 2] if vols else 1
                        p3 = sum(v for v in (vols[-2:] + [b["vol"] or 0])) / 3
                        vr = p3 / med if med else 1
                        for side, hit, line in (("hi", b["high"] >= line_hi, line_hi), ("lo", b["low"] <= line_lo, line_lo)):
                            if done[side] or not hit:
                                continue
                            done[side] = True
                            dev = (line / vw[n - 1] - 1) / A        # 碰线时离均价线多远（以振幅为单位）
                            short = side == "hi"
                            stop = line * (1 + A / 3) if short else line / (1 + A / 3)
                            g = None
                            for m in range(n, end + 1):
                                c = tb[m]["close"]
                                if m > n and ((short and c >= stop) or (not short and c <= stop)):
                                    g = (line / c - 1) if short else (c / line - 1)
                                    break
                                if m > n and ((short and c <= vw[m]) or (not short and c >= vw[m])):
                                    g = (line / c - 1) if short else (c / line - 1)
                                    break
                                if m == end:
                                    g = (line / c - 1) if short else (c / line - 1)
                            c60 = tb[min(n + 12, end)]["close"]
                            rev = (c60 < line) if short else (c60 > line)
                            ev[which].append((d, side, dev, vr, g, rev))
                    hi = b["high"] if hi is None else max(hi, b["high"])
                    lo = b["low"] if lo is None else min(lo, b["low"])
                    vols.append(b["vol"] or 0)
        def bucket(e):
            dv = abs(e[2])
            db = "偏离小（< 1/4 振幅）" if dv < 0.25 else "偏离中（1/4–1/2）" if dv < 0.5 else "偏离大（> 1/2 振幅）"
            vb = "缩量（< 0.8 倍）" if e[3] < 0.8 else "放量（> 1.5 倍）" if e[3] > 1.5 else "平量"
            return db, vb
        res = {}
        for which, es in ev.items():
            tab = {}
            for e in es:
                key = ("压力线" if e[1] == "hi" else "支撑线",) + bucket(e)
                g = tab.setdefault(" · ".join(key), {"train": [], "test": []})
                g["train" if e[0] < split else "test"].append(e)
            rows = []
            for k_, g in sorted(tab.items()):
                row = {"group": k_}
                for part in ("train", "test"):
                    xs = g[part]
                    n = len(xs)
                    row[part] = {"n": n, "rev60": sum(1 for e in xs if e[5]) / n if n else None,
                                 "gross": sum(e[4] for e in xs) / n if n else None,
                                 "net_mid": sum(e[4] for e in xs) / n - MID if n else None,
                                 "net_lo": sum(e[4] for e in xs) / n - 0.001 if n else None}
                rows.append(row)
            allp = {}
            for part in ("train", "test"):
                xs = [e for e in es if (e[0] < split) == (part == "train")]
                n = len(xs)
                allp[part] = {"n": n, "rev60": sum(1 for e in xs if e[5]) / n if n else None,
                              "gross": sum(e[4] for e in xs) / n if n else None}
            res[which] = {"all": allp, "groups": rows}
        out["touch"] = res
        (bsdata.folder() / "tresearch4.json").write_text(json.dumps(out, ensure_ascii=False))
        state4["msg"] = "完成"
    except Exception as e:      # noqa: BLE001
        log.exception("参考线研究失败")
        state4["msg"] = f"失败：{type(e).__name__} {e}"[:200]
    finally:
        state4.update(running=False, finished=market.now().isoformat(timespec="seconds"))


def start4():
    if state4["running"]:
        return {"ok": False, "msg": "已经在跑了"}
    threading.Thread(target=run4, daemon=True).start()
    return {"ok": True, "msg": "开始（大约 3 分钟）"}


def result4():
    from . import bsdata
    p = bsdata.folder() / "tresearch4.json"
    return {"state": state4, "result": json.loads(p.read_text()) if p.exists() else None}


# ---------------- 缠论（系统的日K缠论分）用到 5 分钟K上（2026-12-22 用户问） ----------------
# 用 indicators.core 的 base_features + score_chan（分型 × 60 根区间位置 + 二 / 三类买卖点）和 score_chan2（笔结束 + 背驰），
# 把每根 5 分钟K当成一根K线算分；阈值用日K的（缠论 ±40、背驰 ±50）。
# 逆着做：分 ≥ 阈值（顶）先卖、≤ −阈值（底）先买，反向信号或 14:50 还原；顺着做：反过来、拿到 14:50。都有止损，一天最多两轮。
state5 = {"running": False, "msg": "", "started": None, "finished": None}


def run5():
    import pandas as pd
    from indicators import core
    from . import bsdata
    state5.update(running=True, msg="计算", started=market.now().isoformat(timespec="seconds"), finished=None)
    try:
        syms = bsdata.symbols()
        # (指标, 顺着做?, 日线区域)：日线区域 bot = 前一天收盘时日K缠论分 ≤ −40（底部区域）只做先买后卖；top 同理只做先卖后买（区间套）
        V = {"缠论分 · 逆着做（顶卖底买）": ("chan", False, None), "缠论分 · 顺着做": ("chan", True, None),
             "背驰分 · 逆着做": ("chan2", False, None), "背驰分 · 顺着做": ("chan2", True, None),
             "区间套 · 日线底部区域 + 5 分钟底分型先买后卖": ("chan", False, "bot"),
             "区间套 · 日线顶部区域 + 5 分钟顶分型先卖后买": ("chan", False, "top")}
        BASE = {"对照 · 日线底部区域 10:00 买 14:50 卖": "bot", "对照 · 日线顶部区域 10:00 卖 14:50 买": "top"}
        res = {k: [] for k in list(V) + list(BASE)}
        alld = set()
        zone_days = {"bot": 0, "top": 0}
        for s in syms:
            bars = bsdata.load(s)
            if len(bars) < 600:
                continue
            df = pd.DataFrame({"date": [b["dt"] for b in bars], "open": [b["open"] for b in bars], "high": [b["high"] for b in bars],
                               "low": [b["low"] for b in bars], "close": [b["close"] for b in bars],
                               "amount": [b["close"] * (b["vol"] or 0) for b in bars]})
            g = core.base_features(df)
            sc = {"chan": core.score_chan(g), "chan2": core.score_chan2(g)}
            # 日线：用 5 分钟K合成日K，算系统的日K缠论分（不复权数据，除权日会有一点偏差）
            dd = (df.assign(day=df.date.str[:10]).groupby("day")
                  .agg(open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"), amount=("amount", "sum"))
                  .reset_index().rename(columns={"day": "date"}))
            gd = core.base_features(dd)
            dsc = dict(zip(gd["date"], core.score_chan(gd)))
            days = intraday.split_days(bars)
            ds = sorted(days)
            idx = {}
            for n, b in enumerate(bars):
                idx.setdefault(b["dt"][:10], []).append(n)
            closes = [b["close"] for b in bars]
            for k, d in enumerate(ds):
                if k < 3 or len(days[d]) < 40:
                    continue
                alld.add(d)
                ids = idx[d]
                band, _ = intraday.band_of([days[x] for x in ds[max(0, k - 5):k]])
                stop = max(intraday.RULES["stop_min"], band * intraday.RULES["stop_band"])
                times = [bars[n]["dt"][11:16] for n in ids]
                end = next((m for m, t in enumerate(times) if t >= intraday.RULES["force"]), len(times) - 1)
                zs = dsc.get(ds[k - 1], 0) or 0
                zone = "bot" if zs <= -40 else "top" if zs >= 40 else None
                if zone:
                    zone_days[zone] += 1
                for name, zb in BASE.items():
                    if zone == zb:
                        m0 = next((m for m, t in enumerate(times) if t >= "10:00"), None)
                        if m0 is not None and m0 < end:
                            p0, p1 = closes[ids[m0]], closes[ids[end]]
                            res[name].append((d, p1 / p0 - 1 if zb == "bot" else p0 / p1 - 1))
                for name, (ind, flip, zr) in V.items():
                    if zr and zone != zr:
                        continue
                    S_, B_ = core.THRESHOLDS[ind]
                    arr = sc[ind]
                    pos, rounds = None, 0
                    for m in range(end + 1):
                        n = ids[m]
                        t, c, v = times[m], closes[n], arr[n]
                        top = v == v and v >= S_
                        bot = v == v and v <= B_
                        if pos:
                            side, p0 = pos
                            g_ = (c / p0 - 1) if side == "buy" else (p0 / c - 1)
                            opp = (side == "buy" and (bot if flip else top)) or (side == "sell" and (top if flip else bot))
                            if g_ <= -stop or m == end or (opp and not flip):
                                res[name].append((d, g_))
                                pos = None
                            else:
                                continue
                        if rounds >= 2 or t < "09:45" or t >= intraday.RULES["last_open"]:
                            continue
                        side = None
                        if top:
                            side = "buy" if flip else "sell"
                        elif bot:
                            side = "sell" if flip else "buy"
                        if side and zr and side != ("buy" if zr == "bot" else "sell"):
                            side = None
                        if side:
                            pos, rounds = (side, c), rounds + 1
        days = sorted(alld)
        split = days[len(days) // 2]
        out = {"meta": {"symbols": len(syms), "split": split, "zone_days": zone_days, "at": market.now().isoformat(timespec="seconds")}, "results": {}}
        for name, rs in res.items():
            tr = [x for x in rs if x[0] < split]
            te = [x for x in rs if x[0] >= split]
            out["results"][name] = {"per_stock_day": len(rs) / max(1, len(days) * len(syms)),
                                    **{f"{p}_{ck}": _stats(x, c) for p, x in (("train", tr), ("test", te)) for ck, c in (("lo", 0.001), ("mid", MID), ("hi", 0.0017))}}
        (bsdata.folder() / "tresearch5.json").write_text(json.dumps(out, ensure_ascii=False))
        state5["msg"] = "完成"
    except Exception as e:      # noqa: BLE001
        log.exception("缠论 5 分钟研究失败")
        state5["msg"] = f"失败：{type(e).__name__} {e}"[:200]
    finally:
        state5.update(running=False, finished=market.now().isoformat(timespec="seconds"))


def start5():
    if state5["running"]:
        return {"ok": False, "msg": "已经在跑了"}
    threading.Thread(target=run5, daemon=True).start()
    return {"ok": True, "msg": "开始（大约 3 分钟）"}


def result5():
    from . import bsdata
    p = bsdata.folder() / "tresearch5.json"
    return {"state": state5, "result": json.loads(p.read_text()) if p.exists() else None}


# ---------------- 固定的高抛 / 低吸线（2026-12-22 用户：线会变就没参考价值，要开盘后定下来、一天不动、能提前挂单） ----------------
# 比较几种“定了就不变”的画法和现在跟着最高 / 最低移动的画法（都从 10:00 后开始算碰线）：
#   精度：线和 10:00 后实际最高 / 最低差多少；碰到率；碰到后一小时回头的比例；
#   挂单做T：两条线同时挂单，先碰到哪条就在那条线成交开仓，碰到另一条线还原，碰不到 14:50 还原（成交价按线价，偏保守）。
state6 = {"running": False, "msg": "", "started": None, "finished": None}


def run6():
    import math
    import statistics as st
    from . import bsdata, tscore
    state6.update(running=True, msg="计算", started=market.now().isoformat(timespec="seconds"), finished=None)
    try:
        coef = tscore.amp_coef()
        syms = bsdata.symbols()
        V = ["开盘就定：开盘价 ± 半个平常振幅", "10:00 定：头半小时最低 ×（1+预计振幅）/ 最高 ÷（1+预计振幅）",
             "10:00 定：均价线 ± 半个预计振幅", "10:00 定：头半小时中点 ± 半个预计振幅", "现在的：跟着当天最高 / 最低移动"]
        rec = {v: [] for v in V}           # (day, hi_err, lo_err, hi_touch, lo_touch, hi_rev, lo_rev, trade_gross or None)
        grp = []                           # 选中的画法（10:00 均价线）碰线时：(day, side, 偏离档, 量能档, 一小时后收益)
        alld = set()
        for s in syms:
            days = intraday.split_days(bsdata.load(s))
            ds = sorted(days)
            for k, d in enumerate(ds):
                if k < 6 or len(days[d]) < 40:
                    continue
                tb = days[d]
                _, amp = intraday.band_of([days[x] for x in ds[k - 5:k]])
                if not amp:
                    continue
                pc = days[ds[k - 1]][-1]["close"]
                ctx = intraday.ctx_from_days(days, d)
                A, _ = tscore.predicted_amp(tb[:6], amp, pc, ctx.get("avg_amt"), coef)
                times = [b["dt"][11:16] for b in tb]
                end = next((m for m, t in enumerate(times) if t >= intraday.RULES["force"]), len(tb) - 1)
                if end <= 7:
                    continue
                alld.add(d)
                f6 = tb[:6]
                hi6, lo6 = max(b["high"] for b in f6), min(b["low"] for b in f6)
                pv = sum(b["close"] * (b["vol"] or 0) for b in f6); vv = sum((b["vol"] or 0) for b in f6)
                vw = pv / vv if vv else f6[-1]["close"]
                o = tb[0]["open"]
                fixed = {V[0]: (o * (1 + amp / 2), o / (1 + amp / 2)), V[1]: (lo6 * (1 + A), hi6 / (1 + A)),
                         V[2]: (vw * (1 + A / 2), vw / (1 + A / 2)), V[3]: ((hi6 * lo6) ** 0.5 * (1 + A / 2), (hi6 * lo6) ** 0.5 / (1 + A / 2))}
                act_hi = max(b["high"] for b in tb[6:]); act_lo = min(b["low"] for b in tb[6:])
                cvw, cp, cv = [], 0.0, 0.0
                for b in tb:
                    cp += b["close"] * (b["vol"] or 0); cv += b["vol"] or 0
                    cvw.append(cp / cv if cv else b["close"])
                vols = [b["vol"] or 0 for b in tb]
                for v in V:
                    # 每根K线时刻的线价（固定的不变；移动的用这根之前的最高 / 最低）
                    lines = []
                    rh, rl = hi6, lo6
                    for m in range(6, end + 1):
                        if v in fixed:
                            lines.append(fixed[v])
                        else:
                            lines.append((rl * (1 + A), rh / (1 + A)))
                        rh = max(rh, tb[m]["high"]); rl = min(rl, tb[m]["low"])
                    last_hs, last_lb = lines[-1]
                    hi_err = abs(math.log(fixed[v][0] / act_hi)) if v in fixed else abs(math.log(last_hs / act_hi))
                    lo_err = abs(math.log(fixed[v][1] / act_lo)) if v in fixed else abs(math.log(last_lb / act_lo))
                    ht = lt = None
                    for i, m in enumerate(range(6, end + 1)):
                        hs, lb = lines[i]
                        if ht is None and tb[m]["high"] >= hs:
                            ht = (m, hs)
                        if lt is None and tb[m]["low"] <= lb:
                            lt = (m, lb)
                    rev = lambda t, side: None if t is None else (      # noqa: E731
                        (t[1] / tb[min(t[0] + 12, end)]["close"] - 1) if side == "hi" else (tb[min(t[0] + 12, end)]["close"] / t[1] - 1))
                    # 挂单做T：先碰到的一边开仓，碰到另一条线（之后的 K 线）还原，否则 14:50
                    trade = None
                    first = min([x for x in (("hi", ht), ("lo", lt)) if x[1]], key=lambda x: x[1][0], default=None)
                    if first and not (ht and lt and ht[0] == lt[0]):
                        side, (m0, p0) = first
                        p1 = tb[end]["close"]
                        for i, m in enumerate(range(m0 + 1, end + 1)):
                            hs, lb = lines[m - 6]
                            if side == "hi" and tb[m]["low"] <= lb:
                                p1 = lb; break
                            if side == "lo" and tb[m]["high"] >= hs:
                                p1 = hs; break
                        trade = p0 / p1 - 1 if side == "hi" else p1 / p0 - 1
                    rec[v].append((d, hi_err, lo_err, ht is not None, lt is not None, rev(ht, "hi"), rev(lt, "lo"), trade))
                    if v == V[2]:
                        for side, t in (("hi", ht), ("lo", lt)):
                            if t is None:
                                continue
                            m = t[0]
                            pv = sorted(vols[:m]); med = pv[len(pv) // 2] or 1
                            vr = (vols[m - 2] + vols[m - 1] + vols[m]) / 3 / med
                            dv = abs((t[1] / cvw[m - 1] - 1) / A)
                            db = "偏离小（< 1/4 振幅）" if dv < 0.25 else "偏离中（1/4–1/2）" if dv < 0.5 else "偏离大（> 1/2 振幅）"
                            vb = "缩量（< 0.8 倍）" if vr < 0.8 else "放量（> 1.5 倍）" if vr > 1.5 else "平量"
                            grp.append((d, side, db, vb, rev(t, side)))
        days_sorted = sorted(alld)
        split = days_sorted[len(days_sorted) // 2]
        out = {"meta": {"symbols": len(syms), "split": split, "at": market.now().isoformat(timespec="seconds"), "coef": coef}, "results": {}}
        for v, rs in rec.items():
            o2 = {}
            for part in ("train", "test"):
                x = [r for r in rs if (r[0] < split) == (part == "train")]
                if not x:
                    continue
                hr = [r[5] for r in x if r[5] is not None]; lr = [r[6] for r in x if r[6] is not None]
                tr = [(r[0], r[7]) for r in x if r[7] is not None]
                o2[part] = {"n": len(x), "hi_err_med": st.median(r[1] for r in x), "lo_err_med": st.median(r[2] for r in x),
                            "hi_touch": sum(r[3] for r in x) / len(x), "lo_touch": sum(r[4] for r in x) / len(x),
                            "hi_rev60": sum(1 for g in hr if g > 0) / len(hr) if hr else None, "hi_gross60": sum(hr) / len(hr) if hr else None,
                            "lo_rev60": sum(1 for g in lr if g > 0) / len(lr) if lr else None, "lo_gross60": sum(lr) / len(lr) if lr else None,
                            "trade": _stats(tr, MID)}
            out["results"][v] = o2
        gs = {}
        for d, side, db, vb, g in grp:
            gs.setdefault((("压力线" if side == "hi" else "支撑线"), db, vb), []).append((d, g))
        out["groups"] = [{"group": " · ".join(k), **{p: {"n": len(x), "rev60": sum(1 for _, g in x if g > 0) / len(x), "gross": sum(g for _, g in x) / len(x)}
                                                      for p, x in (("train", [y for y in v if y[0] < split]), ("test", [y for y in v if y[0] >= split])) if x}}
                         for k, v in sorted(gs.items())]
        (bsdata.folder() / "tresearch6.json").write_text(json.dumps(out, ensure_ascii=False))
        state6["msg"] = "完成"
    except Exception as e:      # noqa: BLE001
        log.exception("固定参考线研究失败")
        state6["msg"] = f"失败：{type(e).__name__} {e}"[:200]
    finally:
        state6.update(running=False, finished=market.now().isoformat(timespec="seconds"))


def start6():
    if state6["running"]:
        return {"ok": False, "msg": "已经在跑了"}
    threading.Thread(target=run6, daemon=True).start()
    return {"ok": True, "msg": "开始（大约 1 分钟）"}


def result6():
    from . import bsdata
    p = bsdata.folder() / "tresearch6.json"
    return {"state": state6, "result": json.loads(p.read_text()) if p.exists() else None}
