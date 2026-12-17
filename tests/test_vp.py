"""量价形态：规则本身、落库、个股详情、收盘推送里的量价提醒。"""
import numpy as np
import pandas as pd

import indicators as ind
import indicators.core as C


def _bars(n=200, seed=0):
    rng = np.random.default_rng(seed)
    c = 10 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    o = c * (1 + rng.normal(0, 0.003, n))
    h = np.maximum(o, c) * 1.01
    l = np.minimum(o, c) * 0.99
    v = np.full(n, 1e8) * (1 + rng.normal(0, 0.05, n))
    d = pd.bdate_range("2025-01-02", periods=n).strftime("%Y-%m-%d")
    return pd.DataFrame({"date": d, "open": o, "high": h, "low": l, "close": c, "amount": v})


def test_rally_end_and_climax_and_limit_consensus():
    b = _bars()
    n = len(b)
    # 最后 10 天每天涨 2.5%，最后 5 天放量 3 倍 → 放量拉升末端 + 高位天量
    for i in range(n - 10, n):
        b.loc[i, "close"] = b.close[i - 1] * 1.025
        b.loc[i, "open"] = b.close[i - 1] * 1.005
        b.loc[i, "high"] = b.close[i] * 1.005
        b.loc[i, "low"] = b.open[i] * 0.995
    b.loc[n - 5:, "amount"] = 3e8
    b.loc[n - 1, "amount"] = 6e8
    g = C.base_features(b)
    P = ind.vp_patterns(g, 0.1)
    assert P["VP_rally_end"][-1] and P["VP_climax_top"][-1]
    assert not P["VP_dump_bot"][-1] and not P["VP_box_nodrop"][-1]
    # 缩量涨停：最后一天涨停收在最高、量只有前 5 天平均的一半
    b2 = _bars(seed=1)
    b2.loc[n - 1, "close"] = round(b2.close[n - 2] * 1.1, 2)
    b2.loc[n - 1, "high"] = b2.close[n - 1]
    b2.loc[n - 1, "amount"] = 0.5e8
    P2 = ind.vp_patterns(C.base_features(b2), 0.1)
    assert P2["VP_limit_consensus"][-1]
    assert "VP_limit_consensus" not in ind.vp_patterns(C.base_features(b2))      # 不给涨跌幅就不判断
    assert set(ind.VP_INFO) >= set(P2)


def test_vp_flag_persist_api_and_push(env, monkeypatch):
    from fastapi.testclient import TestClient
    from app import auth, db, main, push, store
    store.ensure_stock("600519.SH")
    store.refresh("600519.SH")
    day = env["today"]
    db.ex("DELETE FROM vp_flag")
    db.ex("INSERT INTO vp_flag VALUES('600519.SH',?, 'VP_rally_end')", (day,))
    db.ex("INSERT INTO vp_flag VALUES('600519.SH',?, 'VP_breakout2')", (day,))      # “反了”的不提醒
    auth.create_user("lisi", "李四", "admin", "Lisi12345", must_change=False)
    uid = db.q1("SELECT id FROM users WHERE username='lisi'")["id"]
    db.ex("INSERT INTO watchlist(user_id,symbol) VALUES(?,?)", (uid, "600519.SH"))
    monkeypatch.setattr(push, "route", lambda u: ("group", None))
    payloads, _, lines = push.build_close(day)
    txt = "\n".join(lines)
    assert "量价提醒" in txt and "放量拉升末端" in txt and "后量超前量" not in txt and payloads
    # 前一个交易日已经出现过同一个形态：不重复提醒
    import datetime as dt
    from app import market
    prev = str(market.prev_trading_day(dt.date.fromisoformat(day)))
    db.ex("INSERT INTO vp_flag VALUES('600519.SH',?, 'VP_rally_end')", (prev,))
    assert "量价提醒" not in "\n".join(push.build_close(day)[2])
    c = TestClient(main.create_app())
    assert c.post("/api/auth/login", json={"username": "lisi", "password": "Lisi12345"}).status_code == 200
    vp = c.get("/api/stocks/600519.SH").json()["vp"]
    assert {x["key"] for x in vp["items"] if x["date"] == day} == {"VP_rally_end", "VP_breakout2"}
    assert vp["info"]["VP_rally_end"]["verdict"] == "成立"
    # 算分时会把这只票的形态整段重写（手工插的没了，只剩规则算出来的）
    import indicators.core as CC
    store.refresh("600519.SH")
    rows = db.q("SELECT date, key FROM vp_flag WHERE symbol='600519.SH'")
    bars = pd.DataFrame(db.q("SELECT date,open,high,low,close,amount FROM bars WHERE symbol='600519.SH' ORDER BY date"))
    P = ind.vp_patterns(CC.base_features(bars), 0.1)
    want = {(bars.date[i], k) for k, a in P.items() for i in range(max(len(bars) - 250, 0), len(bars)) if a[i]}
    assert {(r["date"], r["key"]) for r in rows} == want
