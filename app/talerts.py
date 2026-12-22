"""持仓做T提示的盘中提醒（2026-12-22 起，用户要求：提示出来要提醒操作员，不能只在页面上）。

交易时段每分钟（量化撮合的定时器顺带调用）：对所有用户的持仓票，按持仓页现在用的规则（intraday.LIVE，只用走完的 5 分钟K）算当天的做T提示，
新出现的提示推给持有这只票的人（配了单独推送发本人；管理员没配就进群并 @），数量按这个人的可做T股数。
同一条提示（日期、股票、K线时间、类型）只推一次，记在 t_alert；超过 15 分钟的旧提示只记不推（重启或部署后不补发过时的提醒）。
"""
import datetime as dt
import logging

from . import db, intraday, market, params, push, store

log = logging.getLogger("tsignal.talerts")
FRESH_MIN = 15


def _session(now):
    t = now.time()
    return dt.time(9, 30) <= t <= dt.time(11, 31) or dt.time(13, 0) <= t <= dt.time(15, 0)


def compute(symbol, now=None, quote=None):
    """这只票今天到现在的做T提示（和持仓页一样的规则）；当天还没有分钟K返回 None。"""
    from . import quotes
    now = now or market.now()
    day = str(now.date())
    m5 = intraday.fetch(symbol, "m5")
    if day not in intraday.split_days(m5):
        return None
    q = quote if quote is not None else (quotes.get([symbol]).get(symbol) or {})
    prev = q.get("prev_close")
    up, dn = intraday._limits(symbol, prev) if prev else (None, None)
    L = intraday.live_for(day)
    return intraday.hints(m5, day=day, up=up, down=dn, closed_until=intraday._closed_until(day),
                          ctx=intraday.live_ctx(symbol, day), paused=intraday._paused(m5, day, symbol),
                          mode=L["mode"], opts=L["opts"])


def _age_min(t, now):
    h, m = int(t[:2]), int(t[3:5])
    return now.hour * 60 + now.minute - (h * 60 + m)


def scan(now=None, send=True):
    """返回这次推出去的提示条数。"""
    now = now or market.now()
    today = str(now.date())
    if not market.is_trading_day(now.date()) or not _session(now) or not params.push_switches().get("t_alert", True):
        return 0
    holds = db.q("SELECT h.* FROM holding h JOIN users u ON u.id=h.user_id WHERE u.enabled=1")
    if not holds:
        return 0
    fresh = {}
    for sym in sorted({h["symbol"] for h in holds}):
        try:
            res = compute(sym, now)
        except Exception as e:      # noqa: BLE001
            log.info("做T提示没算出来 %s：%s", sym, e)
            continue
        for x in (res or {}).get("hints", []):
            cur = db.ex("INSERT OR IGNORE INTO t_alert(date, symbol, t, kind, side, price, reason, created_at) VALUES(?,?,?,?,?,?,?,?)",
                        (today, sym, x["t"], x["kind"], x["side"], x["price"], x["reason"], f"{now:%H:%M:%S}"))
            if getattr(cur, "rowcount", 1) and _age_min(x["t"], now) <= FRESH_MIN:
                fresh.setdefault(sym, []).append(dict(x, open=res.get("open")))
    if not fresh:
        return 0
    payloads = build(fresh, holds, now)
    if payloads and send:
        try:
            push.send(payloads, retries=1, wait=3)
            for sym, xs in fresh.items():
                for x in xs:
                    db.ex("UPDATE t_alert SET pushed_at=? WHERE date=? AND symbol=? AND t=? AND kind=?", (f"{now:%H:%M:%S}", today, sym, x["t"], x["kind"]))
        except Exception as e:      # noqa: BLE001
            log.warning("做T提示没推出去：%s", e)
    return sum(len(v) for v in fresh.values())


def line(sym, x, shares):
    from .api import t_cap
    qty = t_cap(sym, shares)
    name = store.name_of(sym)
    head = f"**{name}** {sym.split('.')[0]}　{x['t']}　**{x['kind']}**"
    if "pnl" in x:
        body = f"{'买回' if x['side'] == 'buy' else '卖出'} {qty:,} 股 @ {x['price']:.2f}，这一轮{'赚' if x['pnl'] >= 0 else '亏'} {abs(x['pnl']) * 100:.1f}%（已扣成本）"
    else:
        o = x.get("open") or {}
        tail = f"止损 {'≥' if x['side'] == 'sell' else '≤'} {o['stop']:.2f}，" if o.get("stop") else ""
        body = f"{'卖出' if x['side'] == 'sell' else '买入'} {qty:,} 股 @ {x['price']:.2f}；{tail}14:50 前{'接回' if x['side'] == 'sell' else '卖出'}"
    return f"{head}\n> {body}\n> <font color=\"comment\">{x['reason']}</font>"


def build(fresh, holds, now):
    """按用户分：每人只收自己持仓里的票，数量按自己的可做T股数。"""
    out = []
    by_user = {}
    for h in holds:
        by_user.setdefault(h["user_id"], {})[h["symbol"]] = h["shares"]
    for u in push._users():
        mine = by_user.get(u["id"])
        if not mine:
            continue
        rt = push.route(u)
        if rt is None:
            continue
        lines = [line(s, x, mine[s]) for s, xs in fresh.items() if s in mine for x in xs]
        if not lines:
            continue
        txt = (f"**做T提示 · 持仓 {now:%H:%M}**\n" + "\n".join(lines)
               + f"\n<font color=\"comment\">{intraday.live_for(str(now.date()))['version'].split('：')[0]}，仅供参考</font>")
        if rt[0] == "app":
            out.append(push._md(txt, [rt[1]]))
        else:
            tag, _m = push._mention(u)
            out.append(push._md(txt + (f"\n{tag}" if tag else ""), "group"))
    return out


def status(symbols, now=None):
    """持仓页每行的做T状态：今天的提示、还没还原的那一笔、现在不做的原因。"""
    from . import quotes
    now = now or market.now()
    qs = quotes.get(list(symbols)) if symbols else {}
    out = {}
    for s in symbols:
        try:
            r = compute(s, now, quote=qs.get(s) or {})
        except Exception as e:      # noqa: BLE001
            out[s] = {"error": type(e).__name__}
            continue
        if r is None:
            out[s] = {"hints": [], "open": None, "blocks": []}
            continue
        out[s] = {"hints": r["hints"], "open": r["open"], "blocks": [b for b in r.get("blocks", []) if b]}
    return out
