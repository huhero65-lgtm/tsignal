"""指标实盘表现（上线后 vs 回测）、信号冻结记录、量化账户对比（2026-12-16）。

为什么要单独看“上线后”：排行榜的信号是每天按固定回放起点重算的，“全部”里绝大部分是上线前的回测段。
指标的规则是在上线前的数据上定的，真正能说明问题的是上线以后（样本外）的表现是不是还和回测一样。

- 上线日：这个指标第一次出现 14:30 估算分的日子（估算只在实盘时才会写），设置 live_since 可以手动覆盖
- 回测段：上线日之前开仓的买卖对；上线后：上线日及以后开仓的买卖对。两段同一批股票、同一套规则
- 期望区间：从回测段的价差里有放回地抽“上线后的对数”那么多，重复 2000 次，平均价差的 10%–90% 分位
- 冻结记录：重放会随指标代码更新而变。sig_live 每天收盘把当天的信号原样存下，以后对照“当时说了什么”
"""
import datetime as dt
import math

import numpy as np

from indicators import INDICATORS

from . import board, db, market, params

TD_PER_YEAR = 244
MIN_LIVE = 8            # 上线后少于这么多对，不下结论


def live_since():
    rows = db.q("SELECT indicator, MIN(date) d FROM score WHERE basis='est' GROUP BY indicator")
    m = {r["indicator"]: r["d"] for r in rows if r["d"]}
    ov = db.get_setting("live_since", {}) or {}
    first = min(m.values()) if m else str(market.today())
    return {k: ov.get(k) or m.get(k) or first for k in INDICATORS}


# ---------------- 冻结记录 ----------------
def freeze(date=None):
    """收盘算分后调用：上线以来的信号存一份（已存的不动）。今天的记 live，其余（第一次冻结时的历史、后来规则改动多出来的）记 replay。"""
    date = str(date or market.today())
    since = min(live_since().values())
    cur = db.ex("INSERT OR IGNORE INTO sig_live(symbol,indicator,date,side,role,direction,pair_no,close,score,version,src,frozen_at) "
                "SELECT symbol,indicator,date,side,role,direction,pair_no,close,score,version,"
                "CASE WHEN date=? THEN 'live' ELSE 'replay' END, datetime('now','localtime') FROM signal WHERE date>=?",
                (date, since))
    return cur.rowcount


def _next_opens(symbols, since):
    out = {}
    for s in symbols:
        rows = db.q("SELECT date, open FROM bars WHERE symbol=? AND date>? ORDER BY date", (s, since))
        out[s] = ([r["date"] for r in rows], [r["open"] for r in rows])
    return out


def _px_after(opens, symbol, date):
    import bisect
    ds, os_ = opens.get(symbol, ([], []))
    i = bisect.bisect_right(ds, date)
    return os_[i] if i < len(ds) else None


def frozen_pairs(symbols, indicator, since):
    """冻结记录里的买卖对（按日期顺序，平仓配同方向最早没配上的开仓）。只算开仓是 live 的。"""
    if not symbols:
        return []
    rows = db.q(f"SELECT * FROM sig_live WHERE indicator=? AND date>=? AND symbol IN ({','.join('?' * len(symbols))}) "
                "ORDER BY symbol, date, role DESC", (indicator, since, *symbols))
    if not rows:
        return []
    opens = _next_opens({r["symbol"] for r in rows}, min(r["date"] for r in rows) if rows else since)
    out, stack = [], {}
    for r in rows:
        key = (r["symbol"], r["direction"])
        if r["role"] == "open":
            stack.setdefault(key, []).append(r)
            continue
        if not stack.get(key):
            continue
        o = stack[key].pop(0)
        if o["src"] != "live":
            continue
        a, b = _px_after(opens, r["symbol"], o["date"]), _px_after(opens, r["symbol"], r["date"])
        if a is None or b is None:
            continue
        short = o["direction"] == "short"
        out.append({"symbol": r["symbol"], "open_date": o["date"], "close_date": r["date"],
                    "spread": (a - b) / a if short else (b - a) / a})
    return out


def drift(symbols, indicator, since):
    """冻结时出过、现在重放里没有了的信号 / 冻结之后重放里才多出来的历史信号（规则或数据改过）。"""
    if not symbols:
        return {"gone": 0, "new": 0, "live": 0}
    ph = ",".join("?" * len(symbols))
    first = db.q1(f"SELECT MIN(date) d FROM sig_live WHERE indicator=? AND src='live' AND symbol IN ({ph})", (indicator, *symbols))["d"]
    if not first:
        return {"gone": 0, "new": 0, "live": 0, "since": None}
    gone = db.q1(f"SELECT COUNT(*) n FROM sig_live f WHERE f.indicator=? AND f.src='live' AND f.symbol IN ({ph}) AND NOT EXISTS "
                 "(SELECT 1 FROM signal s WHERE s.symbol=f.symbol AND s.indicator=f.indicator AND s.date=f.date AND s.side=f.side)",
                 (indicator, *symbols))["n"]
    new = db.q1(f"SELECT COUNT(*) n FROM sig_live f WHERE f.indicator=? AND f.src='replay' AND f.date>=? AND f.symbol IN ({ph})",
                (indicator, first, *symbols))["n"]
    live = db.q1(f"SELECT COUNT(*) n FROM sig_live WHERE indicator=? AND src='live' AND symbol IN ({ph})", (indicator, *symbols))["n"]
    return {"gone": gone, "new": new, "live": live, "since": first}


# ---------------- 上线后 vs 回测 ----------------
def _stock_years(symbols, starts, end):
    """每只股票在 [起点, end] 里的交易日数合计 / 244。starts: {symbol: 起点}。"""
    tot = 0
    for s in symbols:
        a = starts.get(s)
        if not a or a > end:
            continue
        tot += db.q1("SELECT COUNT(*) n FROM bars WHERE symbol=? AND date>=? AND date<=?", (s, a, end))["n"]
    return tot / TD_PER_YEAR


def _stats(done, stock_years):
    sp = [p["spread"] for p in done]
    n = len(sp)
    if not n:
        return {"pairs": 0, "avg": None, "median": None, "win": None, "days": None, "excess": None,
                "rounds_py": 0.0 if stock_years else None, "stock_years": round(stock_years, 2)}
    return {"pairs": n, "avg": float(np.mean(sp)), "median": float(np.median(sp)), "win": float(np.mean([x > 0 for x in sp])),
            "days": float(np.mean([p["days"] for p in done if p.get("days") is not None] or [0])),
            "excess": sum(board.SWING * (x - board.COST) for x in sp) / stock_years * 100 if stock_years else None,
            "rounds_py": n / stock_years if stock_years else None, "stock_years": round(stock_years, 2)}


def _band(bt, n, reps=2000, seed=11):
    if len(bt) < 20 or n < 1:
        return None
    rng = np.random.default_rng(seed)
    m = rng.choice(np.asarray(bt, float), size=(reps, n), replace=True).mean(axis=1)
    return [float(np.percentile(m, 10)), float(np.percentile(m, 90))]


def _verdict(live, bt, band):
    if live["pairs"] < MIN_LIVE:
        return "few", f"上线后只有 {live['pairs']} 对，至少 {MIN_LIVE} 对再看"
    if not band:
        return "na", "回测样本不够，没法比"
    if live["avg"] < band[0]:
        return "worse", "上线后平均价差低于回测 9 成的情况，规则可能在失效"
    if live["avg"] > band[1]:
        return "better", "上线后比回测还好（样本少时多半是运气）"
    return "same", "在回测的正常波动范围内"


def indicators(symbols=None):
    since_map = live_since()
    today = str(market.today())
    syms = symbols if symbols is not None else [r["symbol"] for r in db.q("SELECT DISTINCT symbol FROM signal")]
    main, md = params.main_indicator(), params.modes()
    # 每只股票回放起点：最早一条信号的日期（各指标共用同一个回放起点）
    first = {r["symbol"]: r["d"] for r in db.q("SELECT symbol, MIN(date) d FROM signal GROUP BY symbol")}
    rows, series = [], {}
    for k in INDICATORS:
        L = since_map[k]
        before = str(dt.date.fromisoformat(L) - dt.timedelta(days=1))
        bt_all = board.pairs(syms, None, k, before)
        bt_ps = [p for p in bt_all if p["status"] == "done"]
        lv_all = board.pairs(syms, L, k)
        lv_ps = [p for p in lv_all if p["status"] == "done"]
        bt = _stats(bt_ps, _stock_years(syms, first, before))
        if bt["stock_years"]:
            bt["rounds_py"] = len(bt_all) / bt["stock_years"]
        lv = _stats(lv_ps, _stock_years(syms, {s: L for s in syms}, today))
        lv["open_pairs"] = len(lv_all) - len(lv_ps)
        sy = lv["stock_years"]
        if sy:      # 频率按开过仓的对数算（上线时间短，很多还没平仓，只数平仓的会偏低）
            lv["rounds_py"] = len(lv_all) / sy
        band = _band([p["spread"] for p in bt_ps], lv["pairs"])
        code, why = _verdict(lv, bt, band)
        by_sym = {}
        for p in lv_ps:
            by_sym.setdefault(p["symbol"], []).append((p["days"], p["direction"]))
        rnd = [x for x in board._random_spreads([(s, d, L) for s, d in by_sym.items()]) if x is not None]
        freq_off = bool(len(lv_all) >= MIN_LIVE and bt["rounds_py"] and lv["rounds_py"] is not None
                        and not (0.5 <= lv["rounds_py"] / bt["rounds_py"] <= 2))
        fz = frozen_pairs(syms, k, L)
        rows.append({
            "indicator": k, "short": params.short(k), "name": params.full_name(k), "main": k == main, "mode": md[k],
            "live_since": L, "bt": bt, "live": lv, "band": band, "verdict": code, "why": why,
            "random_avg": float(np.mean(rnd)) if rnd else None, "freq_off": freq_off,
            "frozen": {"pairs": len(fz), "avg": float(np.mean([p["spread"] for p in fz])) if fz else None, **drift(syms, k, L)},
        })
        cum, pts = 0.0, []
        for i, p in enumerate(sorted(lv_ps, key=lambda p: (p["close_date"], p["open_date"]))):
            cum += p["spread"]
            pts.append({"date": p["close_date"], "cum": cum, "exp": (i + 1) * bt["avg"] if bt["avg"] is not None else None})
        series[k] = pts
    rows.sort(key=lambda r: (not r["main"], list(INDICATORS).index(r["indicator"])))
    return {"stocks": len(syms), "today": today, "rows": rows, "series": series, "min_live": MIN_LIVE}


def refresh_cache():
    db.put_cache("perf:all", indicators(None))


# ---------------- 量化账户对比 ----------------
def episodes(trades):
    """把成交记录切成一段段持仓：从空仓买入开始，到卖完为止。返回 [{symbol, start, end, cost, pnl, ret, days}]。"""
    held, cur, out = {}, {}, []
    for t in trades:
        s = t["symbol"]
        if t["side"] == "buy":
            if held.get(s, 0) <= 0:
                cur[s] = {"symbol": s, "start": t["date"], "cost": 0.0, "pnl": 0.0}
                held[s] = 0
            held[s] += t["shares"]
            cur[s]["cost"] += t["amount"] + t["fee"]
        elif t["side"] == "sell" and s in cur:
            held[s] = held.get(s, 0) - t["shares"]
            cur[s]["pnl"] += t["pnl"]
            if held[s] <= 0:
                e = cur.pop(s)
                e["end"] = t["date"]
                e["ret"] = e["pnl"] / e["cost"] if e["cost"] else None
                out.append(e)
    return out


def _hs300(start, end):
    rows = db.q("SELECT date, close FROM board_bar WHERE code=? AND date>=? AND date<=? ORDER BY date", (board_code(), start, end))
    return [(r["date"], r["close"]) for r in rows]


def board_code():
    from . import sectors
    return sectors.HS300


def _name(symbol):
    for sql in ("SELECT name FROM stocks WHERE symbol=?", "SELECT name FROM instrument WHERE symbol=?"):
        try:
            r = db.q1(sql, (symbol,))
        except Exception:       # noqa: BLE001
            r = None
        if r and r["name"]:
            return r["name"]
    return market.code_of(symbol)


def _account_stats(key, name, page, acc, navs, trades, positions):
    if not acc:
        return {"key": key, "name": name, "page": page, "exists": False}
    init = float(acc["init_cash"])
    vals = [init] + [float(r["nav"]) for r in navs]
    peak, mdd = vals[0], 0.0
    for v in vals:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1)
    rets = np.diff(vals) / np.array(vals[:-1]) if len(vals) > 1 else np.array([])
    last = navs[-1] if navs else None
    start = acc["start_date"]
    base_d = db.q1("SELECT MAX(date) d FROM board_bar WHERE code=? AND date<?", (board_code(), start))["d"]
    hs = _hs300(base_d or start, last["date"] if last else start)
    hs_ret = hs[-1][1] / hs[0][1] - 1 if len(hs) >= 2 and last else None
    eps = episodes(trades)
    wins = [e for e in eps if e["pnl"] > 0]
    gain, loss = sum(e["pnl"] for e in wins), -sum(e["pnl"] for e in eps if e["pnl"] <= 0)
    nav = float(last["nav"]) if last else init
    td = len(navs)
    return {
        "key": key, "name": name, "page": page, "exists": True, "start": start, "init": init, "nav": nav,
        "date": last["date"] if last else None, "days": td, "ret": nav / init - 1,
        "ann": (nav / init) ** (TD_PER_YEAR / td) - 1 if td >= 60 else None,
        "mdd": mdd, "vol": float(np.std(rets) * math.sqrt(TD_PER_YEAR)) if len(rets) >= 20 else None,
        "best_day": float(rets.max()) if len(rets) else None, "worst_day": float(rets.min()) if len(rets) else None,
        "day_ret": float(rets[-1]) if len(rets) else None,
        "exposure": float(np.mean([r["mv"] / r["nav"] for r in navs if r["nav"]])) if navs else None,
        "n_pos": len(positions), "mv": float(last["mv"]) if last else 0.0, "cash": float(last["cash"]) if last else init,
        "buys": sum(1 for t in trades if t["side"] == "buy"), "sells": sum(1 for t in trades if t["side"] == "sell"),
        "fees": sum(t["fee"] for t in trades),
        "closed": len(eps), "win": len(wins) / len(eps) if eps else None,
        "avg_ret": float(np.mean([e["ret"] for e in eps if e["ret"] is not None])) if eps else None,
        "pf": gain / loss if loss > 0 else None, "realized": sum(e["pnl"] for e in eps),
        "hs300_ret": hs_ret, "excess": nav / init - 1 - hs_ret if hs_ret is not None else None,
        "series": [{"date": r["date"], "v": float(r["nav"]) / init} for r in navs],
        "recent": [{"symbol": e["symbol"], "name": _name(e["symbol"]), "start": e["start"], "end": e["end"], "ret": e["ret"], "pnl": e["pnl"]}
                   for e in sorted(eps, key=lambda e: e["end"], reverse=True)[:8]],
    }


def accounts():
    out = []
    qa = db.q1("SELECT * FROM q_account ORDER BY id LIMIT 1")
    if qa:
        navs = db.q("SELECT date, nav, cash, mv, n_pos FROM q_nav WHERE account_id=? ORDER BY date", (qa["id"],))
        trades = db.q("SELECT date, symbol, side, shares, amount, fee, pnl FROM q_trade WHERE account_id=? ORDER BY date, id", (qa["id"],))
        pos = db.q("SELECT symbol FROM q_pos WHERE account_id=?", (qa["id"],))
    else:
        navs, trades, pos = [], [], []
    out.append(_account_stats("quant", "热点主线", "quant.html", qa, navs, trades, pos))
    try:
        da = db.q1("SELECT * FROM dbl_account ORDER BY id LIMIT 1")
        navs = db.q("SELECT date, nav, cash, mv, n_pos FROM dbl_nav ORDER BY date") if da else []
        trades = db.q("SELECT date, symbol, side, shares, amount, fee, pnl FROM dbl_trade ORDER BY date, id") if da else []
        pos = db.q("SELECT symbol FROM dbl_pos") if da else []
    except Exception:       # noqa: BLE001  双涨停表还没建（没打开过双涨停）
        da, navs, trades, pos = None, [], [], []
    out.append(_account_stats("dbl", "双涨停", "dbl.html", da, navs, trades, pos))
    try:
        ba = db.q1("SELECT * FROM bv_account ORDER BY id LIMIT 1")
        navs = db.q("SELECT date, nav, cash, mv, n_pos FROM bv_nav ORDER BY date") if ba else []
        trades = db.q("SELECT date, symbol, side, shares, amount, fee, pnl FROM bv_trade ORDER BY date, id") if ba else []
        pos = db.q("SELECT symbol FROM bv_pos") if ba else []
    except Exception:       # noqa: BLE001  底部放量表还没建
        ba, navs, trades, pos = None, [], [], []
    out.append(_account_stats("bvol", "底部放量", "bvol.html", ba, navs, trades, pos))
    starts = [a["start"] for a in out if a.get("exists")]
    hs = []
    if starts:
        s0 = min(starts)
        base_d = db.q1("SELECT MAX(date) d FROM board_bar WHERE code=? AND date<?", (board_code(), s0))["d"]
        hs = [{"date": d, "close": c} for d, c in _hs300(base_d or s0, str(market.today()))]
    return {"accounts": out, "hs300": hs, "today": str(market.today())}
