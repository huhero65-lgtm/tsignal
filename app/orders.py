"""日K做T（缠论）接下来哪天、几点下单：自选页列表上方的“要下单”。

前一个交易日收盘确认的信号，下一个交易日下单：买入 = 开盘，卖出 = 10:30（tresearch13，docs 4.51）。
和分时做T（当天开、当天还原）分开：不画到分时图上（2026-12-24 用户：日K做T和分时做T别搞混）。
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
    return {"d": str(d), "t": WHEN[side], "side": side, "sig_date": x["date"], "role": x["role"], "direction": DIRECTION_NAMES.get(x["direction"], ""),
            "reason": REASON_NAMES.get(x["reason"], "") if x["role"] == "close" else "", "name": params.signal_name(main, side), "score": x["score"], "close": x.get("close")}


def plan(symbols, now=None):
    """接下来要下单的：盘中 = 今天（昨天收盘的信号），收盘后 = 下一个交易日（今天收盘的信号）。"""
    now = now or market.now(); T = now.date()
    d = T if market.is_trading_day(T) and now.time() < dt.time(15, 0) else next_day(T)
    src = str(market.prev_trading_day(d)); main = params.main_indicator(); out = []
    if symbols:
        for x in db.q(f"SELECT * FROM signal WHERE indicator=? AND date=? AND symbol IN ({','.join('?' * len(symbols))}) ORDER BY side DESC, symbol", (main, src, *symbols)):
            out.append({"symbol": x["symbol"], **_row(x, main, d)})
    return {"date": str(d), "today": d == T, "from": src, "rows": out}
