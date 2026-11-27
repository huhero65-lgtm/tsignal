"""信号排行榜：各指标实盘的买卖对成绩，与同频随机买卖对照。"""
import datetime as dt
import math

import numpy as np

from indicators import INDICATORS

from . import db, market, params

SWING = 0.25           # 机动仓比例：持仓的 25%（用户：10 万股里拿两三万股反复做）
COST = 0.002           # 一轮往返成本：佣金×2 + 印花税 + 滑点×2 + 过户费，约 0.2%
# 回测参考（双向做T、一轮最长 15 天、线上阈值；管理员自选 5 只 2024-01~2026-11，research/exp_watch5.py）
OOS = {"composite": 0.12, "chan": 4.32}       # 缠论按 33 / −47                                                        # 年降成本 %
BT_ROUNDS = {"composite": 14.1, "meanrev": 13.6, "chan": 10.7, "pattern": 6.4, "chan2": 4.0}    # 每只每年对数
PERIODS = {"all": None, "3m": 91, "1y": 365}


def pairs(symbols=None, since=None, indicator=None, until=None):
    """买卖对：开仓信号 + 对应的平仓信号。正T 开仓是卖出、平仓是买回；反T 开仓是买入、平仓是卖出。
    为了页面统一，每对都给出 sell_* / buy_*（卖出那一边、买入那一边），以及 open_* / close_*。"""
    sql = ("SELECT o.symbol, o.indicator, o.pair_no, o.direction, o.side open_side, o.date open_date, o.next_open open_px, "
           "o.score open_score, o.close open_close, c.date close_date, c.next_open close_px, c.close close_close, "
           "c.reason, c.score close_score, "
           "(SELECT COUNT(*) FROM bars x WHERE x.symbol=o.symbol AND x.date>o.date AND x.date<=COALESCE(c.date,'9999')) days "
           "FROM signal o LEFT JOIN signal c ON c.symbol=o.symbol AND c.indicator=o.indicator AND c.pair_no=o.pair_no "
           "AND c.role='close' WHERE o.role='open'")
    args = []
    if since:
        sql += " AND o.date>=?"; args.append(since)
    if until:
        sql += " AND o.date<=?"; args.append(until)
    if indicator:
        sql += " AND o.indicator=?"; args.append(indicator)
    if symbols is not None:
        if not symbols:
            return []
        sql += f" AND o.symbol IN ({','.join('?' * len(symbols))})"; args += list(symbols)
    sql += " ORDER BY o.date DESC"
    out = []
    for r in db.q(sql, args):
        short = (r["direction"] or "short") == "short"
        r["direction"] = "short" if short else "long"
        r["direction_name"] = "正T" if short else "反T"
        sell, buy = ("open", "close") if short else ("close", "open")
        for side, src in (("sell", sell), ("buy", buy)):
            r[f"{side}_date"], r[f"{side}_px"], r[f"{side}_close"] = r[f"{src}_date"], r[f"{src}_px"], r[f"{src}_close"]
        done = r["close_date"] is not None and r["close_px"] is not None and r["open_px"] is not None
        r["status"] = "done" if done else ("pending_open" if r["close_date"] else "tracking")
        if done:
            r["spread"] = (r["sell_px"] - r["buy_px"]) / (r["sell_px"] if short else r["buy_px"])
        else:
            r["spread"] = None
        out.append(r)
    return out


def _random_spreads(symbol_pairs, reps=20, seed=7):
    """同一批股票、同样数量、同样方向和持续天数的随机做T。symbol_pairs: [(symbol, [(天数, 方向)], since)]。"""
    rng = np.random.default_rng(seed)
    per_rep = [[] for _ in range(reps)]
    for sym, durs, since in symbol_pairs:
        o = np.array([r["open"] for r in db.q("SELECT open FROM bars WHERE symbol=? AND date>=? ORDER BY date",
                                               (sym, since or "1900-01-01"))], float)
        if len(o) < 30:
            continue
        for rep in range(reps):
            for d, direction in durs:
                d = max(int(d), 1)
                if len(o) - d - 2 <= 0:
                    continue
                s = rng.integers(0, len(o) - d - 2)
                a, b = o[s + 1], o[s + 1 + d]
                per_rep[rep].append((a - b) / a if direction == "short" else (b - a) / a)
    return [float(np.mean(x)) if x else None for x in per_rep]


def leaderboard(symbols=None, period="all"):
    days = PERIODS.get(period)
    since = str(market.today() - dt.timedelta(days=days)) if days else None
    main = params.main_indicator()
    md = params.modes()
    rows = []
    syms = symbols if symbols is not None else [r["symbol"] for r in db.q("SELECT DISTINCT symbol FROM signal")]
    span = db.q1(f"SELECT MIN(date) a, MAX(date) b FROM bars WHERE symbol IN ({','.join('?' * len(syms))})"
                 + (" AND date>=?" if since else ""), (*syms, *( [since] if since else []))) if syms else None
    years = 0.0
    if span and span["a"]:
        d0 = max(dt.date.fromisoformat(span["a"]), dt.date.fromisoformat(since) if since else dt.date.min)
        years = max((dt.date.fromisoformat(span["b"]) - d0).days / 365.25, 1 / 52)
    stock_years = years * max(len(syms), 1)
    for k in INDICATORS:
        ps = pairs(syms, since, k)
        done = [p for p in ps if p["status"] == "done"]
        spreads = [p["spread"] for p in done]
        avg = float(np.mean(spreads)) if spreads else None
        win = float(np.mean([s > 0 for s in spreads])) if spreads else None
        excess = sum(SWING * (s - COST) for s in spreads) / stock_years * 100 if spreads and stock_years else None
        by_sym = {}
        for p in done:
            by_sym.setdefault(p["symbol"], []).append((p["days"], p["direction"]))
        rnd = [x for x in _random_spreads([(s, d, since) for s, d in by_sym.items()]) if x is not None]
        rnd_excess = (sum(SWING * (r - COST) for r in rnd) / len(rnd) * len(spreads) / stock_years * 100
                      if rnd and stock_years else None)
        freq = len(ps) / stock_years if stock_years else None
        rows.append({
            "indicator": k, "short": params.short(k), "name": params.full_name(k),
            "status": "主指标" if k == main else ("对照" if k == "meanrev" else "观察"),
            "mode": md[k], "pairs": len(done), "open_pairs": len(ps) - len(done),
            "avg_spread": avg, "win_ratio": win, "excess": excess, "random_excess": rnd_excess,
            "progress": min(len(done), 100), "oos": OOS.get(k),
            "freq_py": freq, "bt_rounds_py": BT_ROUNDS.get(k),
            "freq_alert": bool(freq and BT_ROUNDS.get(k) and len(ps) >= 10 and
                               not (0.5 <= freq / BT_ROUNDS[k] <= 2)),
        })
    rows.sort(key=lambda r: (-(r["excess"] if r["excess"] is not None else -1e9)))
    return {"period": period, "since": since, "stocks": len(syms), "years": round(years, 2), "rows": rows,
            "main_pairs": next((r["pairs"] for r in rows if r["indicator"] == main), 0)}


def refresh_cache():
    for p in PERIODS:
        db.put_cache(f"board:all:{p}", leaderboard(None, p))
