"""日K做T（缠论）当天的下单清单（2026-12-24 用户：按当天 11:00 / 14:30 的预信号当天就操作，不等第二天）。

- 每场盘中预警把“按现价收盘会出的信号”存进 est_log（两场都留着；est_signal 只留最后一场）。
- 清单把两场和收盘合起来看：还在 = 可以下单；11:00 有、14:30 没了 = 消失；收盘后 = 确认 / 没确认；收盘才出的另外标出来（盘中没有机会按预信号做）。
- 125 只六年检验（docs 4.51）：预信号到收盘还在的比例 11:00 约 85%、14:30 约 95%；当天做和次日开盘做收益没有可靠差别。
和分时做T（当天开、当天还原）是两回事，不画到分时图上。
"""
from . import db, market, params

SLOTS = ("11:00", "14:30")
KEEP = {"11:00": 0.85, "14:30": 0.95}
COST = 0.0013                       # 万一佣金来回 + 印花税 + 滑点


def save(cx, date, slot, rows):
    """rows：run_intraday 的 est_sig。同一场重跑就换掉。"""
    cx.execute("DELETE FROM est_log WHERE date=? AND slot=?", (date, slot))
    cx.executemany("INSERT INTO est_log(date,symbol,indicator,side,direction,role,reason,score,price,slot,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,datetime('now','localtime'))",
                   [(*r, slot) for r in rows])


def plan(symbols):
    """{date, ran: [跑过的场次], closed, rows: [{symbol, side, state, slots: {场次: 价格}, …}]}。今天还没跑过预警时给最近一个交易日的。"""
    from .signals import DIRECTION_NAMES, REASON_NAMES
    main = params.main_indicator(); T = market.today()
    slots = lambda d: sorted({"11:00" if (r["started"] or "")[11:13] < "12" else "14:30" for r in      # noqa: E731
                              db.q("SELECT started FROM run WHERE task='intraday' AND date=? AND status='ok'", (d,))})
    d = str(T); ran = slots(d)
    if not ran:
        d = str(market.prev_trading_day(T)); ran = slots(d)
    closed = bool(db.q1("SELECT 1 x FROM run WHERE task IN ('close','rescore') AND date=? AND status='ok' LIMIT 1", (d,)))
    out = {}
    if symbols:
        ph = ",".join("?" * len(symbols))
        q = lambda sql: db.q(sql + f" AND indicator=? AND date=? AND symbol IN ({ph})", (main, d, *symbols))      # noqa: E731
        info = lambda x: {"symbol": x["symbol"], "side": x["side"], "role": x["role"], "direction": DIRECTION_NAMES.get(x["direction"], ""),      # noqa: E731
                          "reason": REASON_NAMES.get(x["reason"], "") if x["role"] == "close" else "", "slots": {}}
        logs = q("SELECT * FROM est_log WHERE 1=1")
        if not logs and ran:                                     # est_log 上线前的日子：只有最后一场
            logs = [{**x, "slot": ran[-1]} for x in q("SELECT * FROM est_signal WHERE 1=1")]
        for x in logs:
            out.setdefault((x["symbol"], x["side"]), info(x))["slots"][x["slot"]] = x["price"]
        done = {(x["symbol"], x["side"]): x for x in q("SELECT * FROM signal WHERE 1=1")} if closed else {}
        for k, r in out.items():
            r["state"] = ("confirmed" if k in done else "unconfirmed") if closed else "live" if ran and ran[-1] in r["slots"] else "gone"
        for k, x in done.items():
            if k not in out:
                out[k] = {**info(x), "state": "late", "close": x["close"]}
    order = {"live": 0, "gone": 1, "confirmed": 2, "unconfirmed": 3, "late": 4}
    return {"date": d, "today": d == str(T), "ran": ran, "closed": closed, "keep": KEEP.get(ran[-1]) if ran else None,
            "rows": sorted(out.values(), key=lambda r: (order[r["state"]], r["side"] != "sell", r["symbol"]))}


def _pairs(symbols):
    """主指标已完成的每一轮（收盘确认、次日开盘成交）：{symbol, direction, d0, d1, ret（扣成本）}。"""
    if not symbols:
        return []
    ph = ",".join("?" * len(symbols))
    rows = db.q(f"SELECT o.symbol, o.direction, o.date d0, c.date d1, o.next_open p0, c.next_open p1 FROM signal o JOIN signal c ON c.symbol=o.symbol AND c.indicator=o.indicator "
                f"AND c.pair_no=o.pair_no AND c.role='close' WHERE o.indicator=? AND o.role='open' AND o.next_open>0 AND c.next_open>0 AND o.symbol IN ({ph})", (params.main_indicator(), *symbols))
    return [{**r, "ret": (r["p1"] / r["p0"] - 1) * (-1 if r["direction"] == "short" else 1) - COST} for r in rows]


def _stat(x):
    return {"n": len(x), "win": sum(v > 0 for v in x), "avg": sum(x) / len(x) if x else None}


def history(symbols, pool=None):
    """出预信号时给参考：{(symbol, 方向): {n, win, avg, since, all: {n, win, avg}}}。这只票过去同方向每一轮的结果 + pool（全部跟踪的票）的平均。"""
    from . import store
    P = _pairs(list(dict.fromkeys([*symbols, *(pool if pool is not None else store.universe())])))
    al = {d: _stat([r["ret"] for r in P if r["direction"] == d]) for d in ("short", "long")}
    out = {}
    for s in symbols:
        for d in al:
            mine = [r for r in P if r["symbol"] == s and r["direction"] == d]
            out[(s, d)] = {**_stat([r["ret"] for r in mine]), "since": min((r["d0"] for r in mine), default=None), "all": al[d]}
    return out


def running(symbol):
    """正在进行的那一轮的开仓信号（平仓预信号用来算这一轮到现在赚多少）。"""
    r = db.q1("SELECT * FROM signal WHERE symbol=? AND indicator=? AND role='open' ORDER BY date DESC LIMIT 1", (symbol, params.main_indicator()))
    return r if r and r["next_open"] else None


def round_now(symbol, price):
    r = running(symbol)
    return None if not r or not price else (price / r["next_open"] - 1) * (-1 if r["direction"] == "short" else 1) - COST


def ledger(symbols):
    """模拟记账（2026-12-24 用户同意）：两种做法，同样的票、同样的日子。每次现算，不占表。
    A 当天做 = 14:30 预信号按当时价格成交；开仓的收盘没确认 → 次日开盘还原；平仓的盘中没预信号、收盘才出 → 次日开盘平。收盘才出的开仓不做。
    B 次日做 = 收盘确认、次日开盘成交。
    两边只算当时真的算过 14:30 预信号的票和日子（后来才加进自选的，补算出来的旧信号不算，不然是事后挑的）；进行中的也给出目前平均，免得只看见先赚了平掉的。"""
    main = params.main_indicator()
    ph = ",".join("?" * len(symbols)) or "''"
    est = {}
    for r in db.q(f"SELECT * FROM est_signal WHERE indicator=? AND symbol IN ({ph}) AND substr(created_at,12,2)>='14'", (main, *symbols)):
        est[(r["symbol"], r["date"])] = r
    for r in db.q(f"SELECT * FROM est_log WHERE indicator=? AND symbol IN ({ph}) AND slot='14:30'", (main, *symbols)):
        est[(r["symbol"], r["date"])] = r
    runs = sorted({r["date"] for r in db.q("SELECT DISTINCT date FROM run WHERE task='intraday' AND status='ok' AND substr(started,12,2)>='14'")})
    if not runs:
        return {"start": None, "A": _stat([]), "B": _stat([]), "rounds": []}
    start = runs[0]; sig = {}
    for r in db.q(f"SELECT * FROM signal WHERE indicator=? AND date>=? AND symbol IN ({ph})", (main, start, *symbols)):
        sig[(r["symbol"], r["date"])] = r
    cover = {(r["symbol"], r["date"]) for r in db.q(f"SELECT symbol, date FROM score WHERE basis='est' AND indicator=? AND date>=? AND symbol IN ({ph})", (main, start, *symbols))}
    done = {r["date"] for r in db.q("SELECT DISTINCT date FROM run WHERE task IN ('close','rescore') AND status='ok' AND date>=?", (start,))}
    rounds, b, bo = [], [], []
    for s in symbols:
        days = db.q("SELECT date, open, close FROM bars WHERE symbol=? AND date>=? ORDER BY date", (s, start)); pos = None; todo = None; bp = None; btodo = None
        sgn = lambda d: -1 if d == "short" else 1      # noqa: E731
        def shut(day, px, why):
            rounds.append({"symbol": s, "direction": pos["direction"], "d0": pos["d"], "p0": pos["p"], "d1": day, "p1": px, "why": why, "ret": (px / pos["p"] - 1) * sgn(pos["direction"]) - COST})
        for x in days:
            d = x["date"]; e, c = est.get((s, d)), sig.get((s, d))
            if todo and pos:
                shut(d, x["open"], todo); pos = None
            todo = None
            if btodo:
                if btodo["role"] == "open":
                    bp = {"direction": btodo["direction"], "p": x["open"]}
                elif bp:
                    b.append((x["open"] / bp["p"] - 1) * sgn(bp["direction"]) - COST); bp = None
            btodo = c if c and (c["role"] == "close" or (s, d) in cover) else None
            if pos and e and e["role"] == "close" and e["direction"] == pos["direction"]:
                shut(d, e["price"], "14:30 平仓"); pos = None
            elif pos and c and c["role"] == "close" and c["direction"] == pos["direction"]:
                todo = "收盘才出平仓，次日开盘平"
            elif not pos and e and e["role"] == "open" and (s, d) in cover:
                pos = {"direction": e["direction"], "d": d, "p": e["price"]}
                if d in done and not (c and c["role"] == "open" and c["side"] == e["side"]):
                    todo = "收盘没确认，次日开盘还原"
        if bp and days:
            bo.append((days[-1]["close"] / bp["p"] - 1) * sgn(bp["direction"]) - COST)
        if pos and days:
            px = days[-1]["close"]
            rounds.append({"symbol": s, "direction": pos["direction"], "d0": pos["d"], "p0": pos["p"], "d1": None, "p1": px, "why": "进行中", "ret": (px / pos["p"] - 1) * sgn(pos["direction"]) - COST})
    fin = [r["ret"] for r in rounds if r["d1"]]
    return {"start": start, "A": _stat(fin), "B": _stat(b), "open": sum(1 for r in rounds if not r["d1"]), "Ao": _stat([r["ret"] for r in rounds if not r["d1"]]), "Bo": _stat(bo), "rounds": sorted(rounds, key=lambda r: (r["d1"] or "9", r["d0"]), reverse=True)}
