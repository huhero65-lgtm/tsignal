"""底部放量模拟账户（app/bvol.py）：取选股 → 移除 / 指定价格立刻成交 / 次日开盘 → 破 5 日线卖（跌停不卖）→ 挂单过期 → 日K补卖。"""
import datetime as dt

import pytest

from test_app import app_env, client  # noqa: F401

S, F, G, H = "600810.SH", "002327.SZ", "603610.SH", "605268.SH"
T0, T1, T2 = "2026-12-17", "2026-12-18", "2026-12-21"


def _setup(monkeypatch):
    from app import bvol, db, feed, market, quant, quotes
    bvol.init()
    st = {"now": None, "q": {}}
    monkeypatch.setattr(market, "now", lambda: st["now"])
    monkeypatch.setattr(market, "is_trading_day", lambda d=None: (d or st["now"].date()).weekday() < 5)
    monkeypatch.setattr(quant, "fetch_bars", lambda syms, lmt=90: 0)
    monkeypatch.setattr(quotes, "get", lambda syms: {s: st["q"][s] for s in syms if s in st["q"]})
    picks = [{"date": T0, "symbol": "600810", "name": "神马股份", "rank": 1, "data": {"price": 10.2, "vr": 2.4}},
             {"date": T0, "symbol": F, "name": "富安娜", "rank": 2, "data": {}},
             {"date": T0, "symbol": G, "name": "麒盛科技", "rank": 3, "data": {}},
             {"date": T0, "symbol": H, "name": "王力安防", "rank": 4, "data": {}}]
    monkeypatch.setattr(feed, "pull_picks", lambda days=3: picks)

    def bar(sym, d, o, h, lo, c):
        db.ex("INSERT OR REPLACE INTO q_bar(symbol,date,open,high,low,close,vol,amount,hfq) VALUES(?,?,?,?,?,?,?,?,?)", (sym, d, o, h, lo, c, 1e6, 1e6 * c, c))
    for i, d in enumerate(["2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16"]):
        bar(S, d, 10, 10, 10, 10)
        bar(F, d, 20, 20, 20, 20)

    def at(day, hm):
        st["now"] = dt.datetime.fromisoformat(f"{day} {hm}:05").replace(tzinfo=market.TZ)
        return st["now"]

    def q(sym, px, pc, op=None):
        st["q"][sym] = {"price": px, "prev_close": pc, "open": op or px, "high": px, "low": px, "halted": False, "chg": px / pc - 1}
    return bvol, db, at, q, bar


def test_bvol_full_cycle(app_env, monkeypatch):  # noqa: F811
    bvol, db, at, q, bar = _setup(monkeypatch)
    # 14:20 还没到取选股的时间；14:26 取到 4 只（6 位代码也认）
    assert bvol.tick(at(T0, "14:20"))["pulled"] is None
    assert bvol.tick(at(T0, "14:26"))["pulled"] == {"new": 4, "today": 4}
    assert {r["symbol"] for r in db.q("SELECT symbol FROM bv_pick WHERE date=?", (T0,))} == {S, F, G, H}

    # 移除 / 恢复；移除的不能下单
    bvol.set_pick(T0, G, "remove")
    with pytest.raises(bvol.BvolError):
        bvol.place(T0, G, "open", now=at(T0, "14:30"))
    bvol.set_pick(T0, G, "restore")

    # 指定价格：现价 10.20 ≤ 10.50 → 立刻按现价成交，净值 5%
    q(S, 10.2, 10.0, 10.0)
    r = bvol.place(T0, S, "limit", 10.5, now=at(T0, "14:35"))
    assert r["filled"] == 98000 and r["order"]["status"] == "filled"
    assert db.q1("SELECT status FROM bv_pick WHERE symbol=?", (S,))["status"] == "bought"
    with pytest.raises(bvol.BvolError):
        bvol.place(T0, S, "open", now=at(T0, "14:36"))
    # 次日开盘：明天开盘才成交；涨停开盘的撤单
    o_f = bvol.place(T0, F, "open", now=at(T0, "14:40"))["order"]
    assert (o_f["start_date"], o_f["expire_date"]) == (T1, T1)
    bvol.place(T0, G, "open", now=at(T0, "14:41"))
    # 指定价格没到价：挂到下一个交易日收盘
    q(H, 6.0, 6.1)
    o_h = bvol.place(T0, H, "limit", 5.0, now=at(T0, "14:50"))["order"]
    assert o_h["status"] == "open" and (o_h["start_date"], o_h["expire_date"]) == (T0, T1)

    # 收盘结算：买入当天不卖；算出明天的破位价 = 前 4 天收盘均价
    bar(S, T0, 10.0, 10.3, 9.9, 10.2)
    bar(F, T0, 20, 20, 19.4, 19.5)
    res = bvol.settle(T0, fetch=False)
    assert res["sold"] == 0 and res["n_pos"] == 1 and res["expired"] == 0
    p = db.q1("SELECT * FROM bv_pos WHERE symbol=?", (S,))
    assert p["line_date"] == T1 and p["line"] == pytest.approx((10.2 + 10 + 10 + 10) / 4)
    assert bvol.settle(T0, fetch=False)["skipped"]

    # 第二天开盘：F 按开盘价买；G 开盘涨停撤单、选股回到待处理；S 跌停卖不出
    q(F, 20.0, 19.5, 20.0)
    q(G, 11.0, 10.0, 11.0)
    q(S, 9.18, 10.2, 9.5)
    q(H, 5.5, 6.0, 5.6)
    out = bvol.tick(at(T1, "09:31"))
    assert out["trades"] == 1
    assert db.q1("SELECT shares, buy_px FROM bv_pos WHERE symbol=?", (F,))["buy_px"] == 20.0
    assert db.q1("SELECT status, note FROM bv_order WHERE symbol=?", (G,))["status"] == "cancelled"
    assert db.q1("SELECT status FROM bv_pick WHERE symbol=?", (G,))["status"] == "new"
    assert db.q1("SELECT 1 FROM bv_pos WHERE symbol=?", (S,))           # 跌停，没卖
    assert db.q1("SELECT status FROM bv_order WHERE symbol=?", (H,))["status"] == "open"   # 5.5 > 5.0 没到价

    # 跌停打开、还在 5 日线下 → 按现价全卖
    q(S, 9.5, 10.2, 9.5)
    bvol.tick(at(T1, "10:00"))
    assert not db.q1("SELECT 1 FROM bv_pos WHERE symbol=?", (S,))
    t = db.q1("SELECT * FROM bv_trade WHERE symbol=? AND side='sell'", (S,))
    assert t["price"] == 9.5 and t["shares"] == 98000 and t["pnl"] < 0 and "跌破 5 日线" in t["reason"]

    # 收盘：H 的指定价单到期撤掉；F 今天买的不卖
    bar(F, T1, 20.0, 20.5, 19.9, 20.2)
    bar(H, T1, 5.6, 5.7, 5.4, 5.5)        # 日K最低 5.4 也没碰到 5.0
    res = bvol.settle(T1, fetch=False)
    assert res["expired"] == 1 and res["n_pos"] == 1
    assert db.q1("SELECT status FROM bv_order WHERE symbol=?", (H,))["status"] == "expired"
    assert db.q1("SELECT line FROM bv_pos WHERE symbol=?", (F,))["line"] == pytest.approx((20.2 + 19.5 + 20 + 20) / 4)

    # 第三天盘中撮合没跑：收盘按日K补卖（开盘就在破位价下面 → 按开盘价）
    bar(F, T2, 19.0, 19.3, 18.5, 18.8)
    res = bvol.settle(T2, fetch=False)
    assert res["sold"] == 1 and res["n_pos"] == 0
    t = db.q1("SELECT * FROM bv_trade WHERE symbol=? AND side='sell'", (F,))
    assert t["price"] == 19.0 and "日K补" in t["reason"]
    acc = bvol.account()
    nav = db.q1("SELECT nav FROM bv_nav WHERE date=?", (T2,))["nav"]
    assert nav == pytest.approx(acc["cash"]) and nav < 20_000_000


def test_bvol_manual_sell(app_env, monkeypatch):  # noqa: F811
    """手动卖：T+1、现价全卖、指定价格卖一半（成本按比例）、次日开盘（开盘跌停撤）、日K补、破 5 日线清仓后卖单自动撤。"""
    bvol, db, at, q, bar = _setup(monkeypatch)
    bvol.tick(at(T0, "14:26"))
    q(S, 10.2, 10.0, 10.0)
    q(F, 20.0, 19.8, 19.8)
    assert bvol.place(T0, S, "limit", 10.5, now=at(T0, "14:35"))["filled"] == 98000
    nf = bvol.place(T0, F, "limit", 20.5, now=at(T0, "14:36"))["filled"]
    assert nf > 0
    # 买入当天：现价卖不了；指定价格挂到下一个交易日
    with pytest.raises(bvol.BvolError, match="T\\+1"):
        bvol.sell(S, "now", now=at(T0, "14:40"))
    with pytest.raises(bvol.BvolError, match="100"):
        bvol.sell(S, "limit", 11.0, shares=49950, now=at(T0, "14:41"))
    o = bvol.sell(S, "limit", 11.0, shares=49000, now=at(T0, "14:41"))["order"]
    assert (o["status"], o["start_date"], o["expire_date"], o["shares"]) == ("open", T1, T1, 49000)
    with pytest.raises(bvol.BvolError, match="已经有卖单"):
        bvol.sell(S, "open", now=at(T0, "14:42"))
    assert bvol.cancel_sell(o["id"])["ok"]
    with pytest.raises(bvol.BvolError):
        bvol.cancel_sell(o["id"])
    o = bvol.sell(S, "limit", 11.0, shares=49000, now=at(T0, "14:43"))["order"]
    with pytest.raises(bvol.BvolError, match="交易时间"):
        bvol.sell(F, "now", now=at(T0, "15:10"))
    bar(S, T0, 10.0, 10.3, 9.9, 10.2)
    bar(F, T0, 19.8, 20.1, 19.7, 20.0)
    assert bvol.settle(T0, fetch=False)["sold"] == 0

    # 第二天：开盘 10.5 没到 11；盘中涨到 11.2 → 按 11.00 卖 49000 股，成本扣一半
    cost0 = db.q1("SELECT cost_total FROM bv_pos WHERE symbol=?", (S,))["cost_total"]
    q(S, 10.6, 10.2, 10.5)
    q(F, 20.6, 20.0, 20.2)
    bvol.tick(at(T1, "09:31"))
    assert db.q1("SELECT status FROM bv_sell WHERE id=?", (o["id"],))["status"] == "open"
    q(S, 11.2, 10.2, 10.5)
    assert bvol.tick(at(T1, "10:30"))["trades"] == 1
    p = db.q1("SELECT * FROM bv_pos WHERE symbol=?", (S,))
    assert p["shares"] == 49000 and p["cost_total"] == pytest.approx(cost0 / 2)
    t = db.q1("SELECT * FROM bv_trade WHERE symbol=? AND side='sell'", (S,))
    amt = 49000 * 11.0
    assert t["price"] == 11.0 and t["shares"] == 49000 and "手动卖出" in t["reason"]
    assert t["pnl"] == pytest.approx(amt - bvol._fee(amt, True, True) - cost0 / 2, abs=0.01)
    assert db.q1("SELECT * FROM bv_sell WHERE id=?", (o["id"],))["fill_shares"] == 49000
    # 现价卖全部
    r = bvol.sell(F, "now", now=at(T1, "10:31"))
    assert r["filled"] == nf and r["order"]["status"] == "filled" and not db.q1("SELECT 1 FROM bv_pos WHERE symbol=?", (F,))
    # 次日开盘卖单挂着，盘中先破 5 日线 → 自动清仓，卖单自动撤
    o2 = bvol.sell(S, "open", now=at(T1, "10:32"))["order"]
    assert o2["start_date"] == T2
    q(S, 9.9, 10.2, 10.5)
    bvol.tick(at(T1, "13:05"))
    assert not db.q1("SELECT 1 FROM bv_pos WHERE symbol=?", (S,))
    assert db.q1("SELECT status, note FROM bv_sell WHERE id=?", (o2["id"],))["note"] == "持仓已经卖完"

    # G：指定价格 9.00 第三天收盘按日K补；H：次日开盘遇到开盘跌停 → 撤单
    q(G, 8.0, 8.0)
    q(H, 6.0, 6.0)
    assert bvol.place(T0, G, "limit", 8.2, now=at(T1, "10:40"))["filled"] > 0
    assert bvol.place(T0, H, "limit", 6.1, now=at(T1, "10:45"))["filled"] > 0
    og = bvol.sell(G, "limit", 9.0, now=at(T1, "14:00"))["order"]
    oh = bvol.sell(H, "open", now=at(T1, "14:01"))["order"]
    bar(G, T1, 8.0, 8.1, 7.9, 8.0)
    bar(H, T1, 6.0, 6.1, 5.9, 6.0)
    bvol.settle(T1, fetch=False)
    q(H, 5.4, 6.0, 5.4)
    bvol.tick(at(T2, "09:31"))
    assert db.q1("SELECT status, note FROM bv_sell WHERE id=?", (oh["id"],))["status"] == "cancelled"
    assert db.q1("SELECT 1 FROM bv_pos WHERE symbol=?", (H,))
    bar(G, T2, 8.5, 9.3, 8.4, 9.1)
    bar(H, T2, 5.4, 5.6, 5.4, 5.5)
    res = bvol.settle(T2, fetch=False)
    assert res["sold"] == 1 and not db.q1("SELECT 1 FROM bv_pos WHERE symbol=?", (G,))
    t = db.q1("SELECT * FROM bv_trade WHERE symbol=? AND side='sell'", (G,))
    assert t["price"] == 9.0 and "日K补" in t["reason"]
    assert db.q1("SELECT status FROM bv_sell WHERE id=?", (og["id"],))["status"] == "filled"
    v = bvol.view(live=False)
    assert len(v["sells"]) == 6 and next(x for x in v["positions"] if x["symbol"] == H)["sell"] is None


def test_bvol_api(app_env, monkeypatch):  # noqa: F811
    bvol, db, at, q, bar = _setup(monkeypatch)
    at(T0, "14:30")
    c = client(app_env, "admin", "Admin1234")
    r = c.get("/api/bvol")
    assert r.status_code == 200 and r.json()["account"] is None and r.json()["params"]["slot"] == 0.05
    assert c.get("/bvol.html").status_code == 200
    r = c.post("/api/admin/bvol/pull")
    assert r.status_code == 200 and r.json()["new"] == 4
    assert c.post("/api/admin/bvol/pick", json={"date": T0, "symbol": F, "action": "remove"}).json()["ok"]
    r = c.post("/api/admin/bvol/order", json={"date": T0, "symbol": F, "kind": "open"})
    assert r.status_code == 400 and "移除" in r.json()["detail"]
    r = c.post("/api/admin/bvol/order", json={"date": T0, "symbol": G, "kind": "open"})
    assert r.status_code == 200 and r.json()["order"]["start_date"] == T1
    oid = r.json()["order"]["id"]
    assert c.post("/api/admin/bvol/cancel", json={"id": oid}).json()["ok"]
    assert c.post("/api/admin/bvol/cancel", json={"id": oid}).status_code == 400
    r = c.post("/api/admin/bvol/sell", json={"symbol": S, "kind": "now"})
    assert r.status_code == 400 and "没有持有" in r.json()["detail"]
    assert c.post("/api/admin/bvol/sell_cancel", json={"id": 999}).status_code == 400
    v = c.get("/api/bvol").json()
    assert v["account"]["init_cash"] == 20_000_000 and len(v["picks"]) == 4 and v["sells"] == []
    c2 = client(app_env, "lisi", "Lisi12345")
    assert c2.get("/api/bvol").status_code == 403
    assert c2.post("/api/admin/bvol/pull").status_code == 403
    assert c2.post("/api/admin/bvol/sell", json={"symbol": S, "kind": "now"}).status_code == 403
