"""缠论信号的盘中下单位置（2026-12-24 用户：盘后推送里写时间没意义，要在盘中的图上看到下单位置）。

- 前一个交易日收盘确认的信号，今天下单：买入 = 开盘，卖出 = 10:30（tresearch13：124 只票，卖出等到 10:30 比开盘平均多卖 0.10%–0.16%，
  买入等着只会更贵；docs 4.51）。同一只同一天买卖各最多一条。
- 当天 11:00 / 14:30 的估算信号：标在算出来的那个时刻，写明“临时”，收盘确认才算数。
只看主指标（缠论）。
"""
import datetime as dt

from . import db, market, params

WHEN = {"buy": "09:30", "sell": "10:30"}


def next_day(d):
    d += dt.timedelta(days=1)
    while not market.is_trading_day(d):
        d += dt.timedelta(days=1)
    return d


def _row(x, main, d):
    from .signals import DIRECTION_NAMES, REASON_NAMES
    side = x["side"]
    return {"d": str(d), "t": WHEN[side], "side": side, "kind": "order", "sig_date": x["date"], "role": x["role"], "direction": DIRECTION_NAMES.get(x["direction"], ""),
            "reason": REASON_NAMES.get(x["reason"], "") if x["role"] == "close" else "", "name": params.signal_name(main, side), "score": x["score"], "close": x.get("close")}


def points(symbol, days):
    """图上这几天的下单位置：[{d, t, side, kind: order / est, ...}]。"""
    main, out = params.main_indicator(), []
    for d in days:
        day = dt.date.fromisoformat(d); prev = str(market.prev_trading_day(day))
        out += [_row(x, main, day) for x in db.q("SELECT * FROM signal WHERE symbol=? AND indicator=? AND date=? ORDER BY side", (symbol, main, prev))]
    if days and days[-1] == str(market.today()):
        for x in db.q("SELECT * FROM est_signal WHERE symbol=? AND indicator=? AND date=?", (symbol, main, days[-1])):
            out.append({**_row({**x, "close": None}, main, market.today()), "kind": "est", "t": (x["created_at"] or "")[11:16], "price": x["price"]})
    return out


def plan(symbols, now=None):
    """接下来要下单的：盘中 = 今天（昨天收盘的信号），收盘后 = 下一个交易日（今天收盘的信号）。"""
    now = now or market.now(); T = now.date()
    d = T if market.is_trading_day(T) and now.time() < dt.time(15, 0) else next_day(T)
    src = str(market.prev_trading_day(d)); main = params.main_indicator(); out = []
    if symbols:
        for x in db.q(f"SELECT * FROM signal WHERE indicator=? AND date=? AND symbol IN ({','.join('?' * len(symbols))}) ORDER BY side DESC, symbol", (main, src, *symbols)):
            out.append({"symbol": x["symbol"], **_row(x, main, d)})
    return {"date": str(d), "today": d == T, "from": src, "rows": out}
