"""信号排行榜：各指标实盘的买卖对成绩，与同频随机买卖对照。"""
import datetime as dt
import math

import numpy as np

from indicators import INDICATORS

from . import db, market, params

SWING = 0.4            # 机动仓比例（回测口径）
COST = 0.002           # 一轮往返成本：佣金×2 + 印花税 + 滑点×2 + 过户费，约 0.2%
OOS = {"composite": 0.35, "meanrev": 0.32, "chan": 0.16, "pattern": -0.05, "chan2": 0.39}     # 回测样本外年化超额 %
BT_ROUNDS = {"composite": 4.1, "meanrev": 3.9, "chan": 2.1, "pattern": 0.4, "chan2": 1.6}    # 回测每年轮数
PERIODS = {"all": None, "3m": 91, "1y": 365}


def pairs(symbols=None, since=None, indicator=None, until=None):
    sql = ("SELECT s.symbol, s.indicator, s.pair_no, s.date sell_date, s.next_open sell_px, s.score sell_score, "
           "s.close sell_close, b.date buy_date, b.next_open buy_px, b.close buy_close, b.reason, b.score buy_score, "
           "(SELECT COUNT(*) FROM bars x WHERE x.symbol=s.symbol AND x.date>s.date AND x.date<=COALESCE(b.date,'9999')) days "
           "FROM signal s LEFT JOIN signal b ON b.symbol=s.symbol AND b.indicator=s.indicator AND b.pair_no=s.pair_no "
           "AND b.side='buy' WHERE s.side='sell'")
    args = []
    if since:
        sql += " AND s.date>=?"; args.append(since)
    if until:
        sql += " AND s.date<=?"; args.append(until)
    if indicator:
        sql += " AND s.indicator=?"; args.append(indicator)
    if symbols is not None:
        if not symbols:
            return []
        sql += f" AND s.symbol IN ({','.join('?' * len(symbols))})"; args += list(symbols)
    sql += " ORDER BY s.date DESC"
    out = []
    for r in db.q(sql, args):
        done = r["buy_date"] is not None and r["buy_px"] is not None and r["sell_px"] is not None
        r["status"] = "done" if done else ("pending_open" if r["buy_date"] else "tracking")
        r["spread"] = (r["sell_px"] - r["buy_px"]) / r["sell_px"] if done else None
        out.append(r)
    return out


def _random_spreads(symbol_pairs, reps=20, seed=7):
    """同一批股票、同样数量和持续天数的随机卖出买回。返回每次重复的平均每对价差列表。"""
    rng = np.random.default_rng(seed)
    per_rep = [[] for _ in range(reps)]
    for sym, durs, since in symbol_pairs:
        o = np.array([r["open"] for r in db.q("SELECT open FROM bars WHERE symbol=? AND date>=? ORDER BY date",
                                               (sym, since or "1900-01-01"))], float)
        if len(o) < 30:
            continue
        for rep in range(reps):
            for d in durs:
                d = max(int(d), 1)
                if len(o) - d - 2 <= 0:
                    continue
                s = rng.integers(0, len(o) - d - 2)
                a, b = o[s + 1], o[s + 1 + d]
                per_rep[rep].append((a - b) / a)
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
            by_sym.setdefault(p["symbol"], []).append(p["days"])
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
