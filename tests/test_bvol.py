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
    v = c.get("/api/bvol").json()
    assert v["account"]["init_cash"] == 20_000_000 and len(v["picks"]) == 4
    assert any(a["key"] == "bvol" and a["exists"] for a in c.get("/api/perf/accounts").json()["accounts"])
    c2 = client(app_env, "lisi", "Lisi12345")
    assert c2.get("/api/bvol").status_code == 403
    assert c2.post("/api/admin/bvol/pull").status_code == 403
