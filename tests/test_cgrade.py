"""信号强弱：盘中拼当天大盘、旧数据不标、存取、记账统计。用假数据，不联网。"""
import datetime as dt

import numpy as np
import pandas as pd
import pytest

from test_app import app_env  # noqa: F401


def test_cgrade(app_env, monkeypatch):  # noqa: F811
    from app import cgrade, db, factors, market, quotes
    D = "2026-12-21"; days = [str(d.date()) for d in pd.bdate_range(end="2026-12-18", periods=200)]; N = 40
    monkeypatch.setattr(market, "prev_trading_day", lambda d, n=1: dt.date(2026, 12, 18)); monkeypatch.setattr(cgrade, "MIN_STOCKS", 30)
    C = np.cumprod(1 + np.random.default_rng(0).normal(0, .02, (200, N)), axis=0) * 10; syms = np.array([f"{600000 + j}.SH" for j in range(N)])

    class P:
        def __init__(self, upto=None):
            self.dates, self.syms, self.close, self.U, self.T, self.N = np.array(days), syms, C, np.ones((200, N), bool), 200, N
    monkeypatch.setattr(factors, "FxPanel", P)
    q = lambda chg: {s: {"price": 10 * (1 + chg), "prev_close": 10.0, "time": D + " 14:30:00", "halted": False} for s in syms}      # noqa: E731
    monkeypatch.setattr(quotes, "get", lambda x: q(-.05)); dn = cgrade.market_now(D, True)
    monkeypatch.setattr(quotes, "get", lambda x: q(.05)); up = cgrade.market_now(D, True)
    assert dn["mkt_ma20"] < up["mkt_ma20"] and dn["breadth"] < up["breadth"] and abs((1 + up["mkt_r5"]) / (1 + dn["mkt_r5"]) - 1.05 / .95) < 1e-9
    with pytest.raises(ValueError):                             # 本地日K没有这一天：收盘口径不标
        cgrade.market_now(D, False)
    c = C[:, 0]; b = pd.DataFrame({"date": days, "open": c, "high": c * 1.01, "low": c * .99, "close": c, "amount": 1e8})
    assert cgrade.record(D, "14:30", [("600000.SH", "buy", -50.0, b), ("600001.SH", "sell", 55.0, b.tail(50))]) == 1      # 日K太短的不标
    g = cgrade.of(D); assert list(g) == [("600000.SH", "buy")] and g[("600000.SH", "buy")]["grade"] in cgrade.GRADES
    t = cgrade.track([{"symbol": "600000.SH", "d0": D, "direction": "long", "ret": .02}, {"symbol": "600001.SH", "d0": D, "direction": "short", "ret": .5}])
    assert t["n"] == 1 and t["equal"] == t["sized"] == .02 and cgrade.track([]) is None
    monkeypatch.setattr(quotes, "get", lambda x: {}); n = db.q1("SELECT COUNT(*) n FROM chan_grade")["n"]
    with pytest.raises(ValueError):                             # 没行情：不标，也不动已有的
        cgrade.record(D, "14:30", [("600000.SH", "buy", -50.0, b)])
    assert db.q1("SELECT COUNT(*) n FROM chan_grade")["n"] == n
