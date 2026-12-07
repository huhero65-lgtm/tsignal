"""盘中到价提醒（2026-12-07 起）：交易时段每分钟（量化撮合的定时器顺带调用），看自选股里正在进行的做T：

- 反T（已先买）：涨到止盈价 → 可以卖出；跌到止损价 → 止损提醒
- 正T（已先卖）：跌到回补价 → 可以买回；涨到止损价 → 止损提醒（买回认错）

只看推送的指标（设置里“推送 + 页面显示”），开仓信号当天不提醒（次日开盘才执行）。同一只票同一个价位一天只提醒一次。
只是提醒：做T的状态仍按收盘价判断，这里不改信号记录。推送：配了单独推送的直接发本人；管理员没配就进群并 @。
"""
import datetime as dt
import logging

from . import db, market, params, push, store

log = logging.getLogger("tsignal.alerts")


def _session(now):
    t = now.time()
    return dt.time(9, 30) <= t <= dt.time(11, 30) or dt.time(13, 0) <= t <= dt.time(15, 0)


def check(now=None, quotes_fn=None):
    """返回这次发出的提醒条数。"""
    now = now or market.now()
    today = now.date()
    if not market.is_trading_day(today) or not _session(now) or not params.push_switches().get("price_alert", True):
        return 0
    inds = params.push_indicators()
    if not inds:
        return 0
    qs_ = ",".join("?" * len(inds))
    tracks = db.q(f"SELECT * FROM track WHERE state IN ('short','long') AND indicator IN ({qs_}) AND sell_date < ?",
                  (*inds, str(today)))
    tracks = [t for t in tracks if t["tp_price"] or t["sl_price"]]
    if not tracks:
        return 0
    from . import quotes as tq
    qs = (quotes_fn or tq.get)(sorted({t["symbol"] for t in tracks}))
    hits = []
    for t in tracks:
        q = qs.get(t["symbol"]) or {}
        p = q.get("price")
        if not p or q.get("halted") or not str(q.get("time", "")).startswith(str(today)):
            continue
        tp, sl, short = t["tp_price"], t["sl_price"], t["state"] == "short"
        name, ind = store.name_of(t["symbol"]), params.short(t["indicator"])
        if tp and ((short and p <= tp) or (not short and p >= tp)):
            kind = "tp"
            msg = (f"{name} 跌到 {p:.2f}，到了回补价 {tp:.2f}（{ind} 正T，{t['sell_date'][5:]} 卖出）：可以买回" if short else
                   f"{name} 涨到 {p:.2f}，到了止盈价 {tp:.2f}（{ind} 反T，{t['sell_date'][5:]} 买入）：可以卖出")
        elif sl and ((short and p >= sl) or (not short and p <= sl)):
            kind = "sl"
            msg = (f"{name} 涨到 {p:.2f}，碰到止损价 {sl:.2f}（{ind} 正T，{t['sell_date'][5:]} 卖出）：考虑买回认错" if short else
                   f"{name} 跌到 {p:.2f}，碰到止损价 {sl:.2f}（{ind} 反T，{t['sell_date'][5:]} 买入）：考虑卖出止损")
        else:
            continue
        cur = db.ex("INSERT OR IGNORE INTO price_alert(date, symbol, kind, price, ts) VALUES(?,?,?,?,?)",
                    (str(today), t["symbol"], f"{t['indicator']}:{kind}", p, f"{now:%H:%M}"))
        if getattr(cur, "rowcount", 1):
            hits.append((t["symbol"], msg))
    if not hits:
        return 0
    payloads = build(hits, now)
    if payloads:
        try:
            push.send(payloads, retries=1, wait=3)
        except Exception as e:      # noqa: BLE001
            log.warning("到价提醒没发出去：%s", e)
    return len(hits)


def build(hits, now):
    """按用户分：每人只收自己自选里的票。"""
    out = []
    for u in push._users():
        rt = push.route(u)
        if rt is None:
            continue
        mine = set(push._user_symbols(u["id"]))
        lines = [m for s, m in hits if s in mine]
        if not lines:
            continue
        txt = f"**做T信号 · 盘中到价 {now:%H:%M}**\n" + "\n".join(f"> {x}" for x in lines) + "\n<font color=\"comment\">只是提醒，做T状态仍按收盘价判断</font>"
        if rt[0] == "app":
            out.append(push._md(txt, [rt[1]]))
        else:
            tag, _m = push._mention(u)
            out.append(push._md(txt + (f"\n{tag}" if tag else ""), "group"))
    return out
