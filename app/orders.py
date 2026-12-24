"""日K做T（缠论）当天的下单清单（2026-12-24 用户：按当天 11:00 / 14:30 的预信号当天就操作，不等第二天）。

- 每场盘中预警把“按现价收盘会出的信号”存进 est_log（两场都留着；est_signal 只留最后一场）。
- 清单把两场和收盘合起来看：还在 = 可以下单；11:00 有、14:30 没了 = 消失；收盘后 = 确认 / 没确认；收盘才出的另外标出来（盘中没有机会按预信号做）。
- 125 只六年检验（docs 4.51）：预信号到收盘还在的比例 11:00 约 85%、14:30 约 95%；当天做和次日开盘做收益没有可靠差别。
和分时做T（当天开、当天还原）是两回事，不画到分时图上。
"""
from . import db, market, params

SLOTS = ("11:00", "14:30")
KEEP = {"11:00": 0.85, "14:30": 0.95}


def save(cx, date, slot, rows):
    """rows：run_intraday 的 est_sig。同一场重跑就换掉。"""
    cx.execute("DELETE FROM est_log WHERE date=? AND slot=?", (date, slot))
    cx.executemany("INSERT INTO est_log(date,symbol,indicator,side,direction,role,reason,score,price,slot,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,datetime('now','localtime'))",
                   [(*r, slot) for r in rows])


def vanished(date, slot, est_sig):
    """14:30 时：11:00 有、现在没了的预信号 [(symbol, indicator, side, price)]。"""
    if slot != "14:30":
        return []
    now = {(r[1], r[2], r[3]) for r in est_sig}
    return [(r["symbol"], r["indicator"], r["side"], r["price"]) for r in db.q("SELECT * FROM est_log WHERE date=? AND slot='11:00'", (date,))
            if (r["symbol"], r["indicator"], r["side"]) not in now]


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
