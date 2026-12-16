"""量化交易（热点主线做T版）：选股、限价买入、破 10 日线减半、破 20 日线清仓、分红、删除主线立即卖出、页面接口。"""
import datetime as dt
import json

import numpy as np
import pandas as pd

from test_app import app_env, client  # noqa: F401


def _setup(monkeypatch):
    from app import db, quant, store
    days = [d for d in pd.bdate_range("2026-01-05", periods=75)]
    D = [d.strftime("%Y-%m-%d") for d in days]
    rng = np.random.default_rng(1)
    rb = 0.005 + rng.normal(0, 0.003, len(D))
    board = 1000 * np.cumprod(1 + rb)
    rows_b = [("BK0001", d, x, x * 1.005, x * 0.995, x, 0, 0) for d, x in zip(D, board)]
    # A（自选）：稳步上涨，第 61 天回踩 10 日线，之后破 10 日线、破 20 日线
    a = [10 + 0.15 * i for i in range(61)] + [18.9, 19.2, 19.5, 19.8, 18.5, 18.6, 17.6, 17.5, 17.4, 17.3, 17.2, 17.1, 17.0, 16.9]
    # B（成分，跟板块同涨）：第 62 天盘中深回踩
    bpx = 20 * np.cumprod(1 + rb + rng.normal(0, 0.002, len(D)))
    # C（成分，走势和板块无关）、S3（自选，换手低）
    cpx = 15 * np.cumprod(1 + rng.normal(0.004, 0.02, len(D)))
    spx = 12 * np.cumprod(1 + rb)
    q = []
    for i, d in enumerate(D):
        lo_a = 18.4 if i == 61 else a[i] * 0.99
        q.append(("300001.SZ", d, a[i] * (1.005 if i != 61 else 19.0 / a[i]), a[i] * 1.01, lo_a, a[i], 1e7, 1e7 * a[i], a[i]))
        lo_b = bpx[i] * (0.96 if i == 62 else 0.995)
        hf = bpx[i] * (1.05 if i >= 66 else 1.0)            # 第 66 天起后复权因子跳 5%：分红
        q.append(("600002.SH", d, bpx[i], bpx[i] * 1.01, lo_b, bpx[i], 1e7, 1e7 * bpx[i], hf))
        q.append(("600003.SH", d, cpx[i], cpx[i] * 1.01, cpx[i] * 0.99, cpx[i], 1e7, 1e7 * cpx[i], cpx[i]))
        q.append(("000004.SZ", d, spx[i], spx[i] * 1.01, spx[i] * 0.99, spx[i], 1e6, 1e6 * spx[i], spx[i]))
    with db.tx() as c:
        c.executemany("INSERT INTO board_bar(code,date,open,high,low,close,vol,amount) VALUES(?,?,?,?,?,?,?,?)", rows_b)
        c.executemany("INSERT INTO q_bar(symbol,date,open,high,low,close,vol,amount,hfq) VALUES(?,?,?,?,?,?,?,?,?)", q)
        c.execute("INSERT INTO board(code,name,kind) VALUES('BK0001','测试概念','concept')")
        for s, n in (("300001.SZ", "自选甲"), ("600002.SH", "成分乙"), ("600003.SH", "成分丙"), ("000004.SZ", "自选丁")):
            c.execute("INSERT OR REPLACE INTO stocks(symbol,name) VALUES(?,?)", (s, n))
        c.execute("INSERT INTO watchlist(user_id,symbol) VALUES(1,'300001.SZ'),(1,'000004.SZ')")
        c.execute("INSERT INTO sector_watch(user_id,code,tier) VALUES(1,'BK0001',1)")

    def member_data(code, T):
        out = []
        for s, n in (("300001.SZ", "自选甲"), ("600002.SH", "成分乙"), ("600003.SH", "成分丙"), ("000004.SZ", "自选丁")):
            g = quant.bars(s, T)
            g["vol"] = g.vol / 100
            out.append((s, n, g[["date", "open", "close", "high", "low", "vol", "amount"]]))
        return out, {s: 1e8 for s, _, _ in out}
    monkeypatch.setattr(quant, "_member_data", member_data)
    state = {"T": D[0]}
    monkeypatch.setattr(store, "expected_date", lambda: dt.date.fromisoformat(state["T"]))
    return D, state


def _run(quant, D, state, i0, i1):
    out = []
    for d in D[i0:i1 + 1]:
        state["T"] = d
        out.append(quant.settle(d, fetch=False))
    return out


def test_quant_flow(app_env, monkeypatch):  # noqa: F811
    from app import db, quant
    D, state = _setup(monkeypatch)
    r = _run(quant, D, state, 60, 60)[0]
    assert r["new_lines"] == 1 and r["nav"] == 20_000_000
    ln = db.q1("SELECT * FROM q_line")
    cands = json.loads(ln["cands"])
    assert [c["symbol"] for c in cands] == ["300001.SZ", "600002.SH"]          # 自选优先，补的是走势跟板块一致的
    assert cands[0]["src"] == "自选" and cands[1]["src"] == "补充"
    info = json.loads(ln["info"])
    assert any(x["symbol"] == "000004.SZ" and "换手" in x["why"] for x in info["watch_rejected"])
    od = db.q("SELECT * FROM q_order WHERE status='open' AND side='buy'")
    assert {o["symbol"] for o in od} == {"300001.SZ", "600002.SH"} and all(o["exec_date"] == D[61] for o in od)
    lim_a = next(o for o in od if o["symbol"] == "300001.SZ")["lim_raw"]
    assert abs(lim_a - round((sum(10 + 0.15 * i for i in range(51, 61)) / 10) * 1.01, 2)) < 0.011

    _run(quant, D, state, 61, 62)
    ta = db.q1("SELECT * FROM q_trade WHERE symbol='300001.SZ' AND side='buy'")
    assert ta and ta["date"] == D[61] and abs(ta["price"] - lim_a) < 1e-6 and ta["shares"] % 100 == 0
    assert 2_300_000 < ta["amount"] <= 2_400_000                                 # 净值 12%
    assert db.q1("SELECT * FROM q_trade WHERE symbol='600002.SH' AND side='buy'")["date"] == D[62]

    _run(quant, D, state, 63, 69)
    sells = db.q("SELECT * FROM q_trade WHERE symbol='300001.SZ' AND side='sell' ORDER BY id")
    # 买入后站上 5 日线（armed），第 65 天收盘同时跌破 5 日线和 10 日线：按“破 10 日线离场”全部卖出
    assert "10 日线" in sells[0]["reason"] and sells[0]["shares"] == ta["shares"]
    assert not db.q1("SELECT 1 FROM q_pos WHERE symbol='300001.SZ'")
    assert any("分红" in (n["note"] or "") for n in db.q("SELECT note FROM q_nav"))
    # 同一天重复结算不重复记账
    n_tr = len(db.q("SELECT id FROM q_trade"))
    assert quant.settle(D[69], fetch=False).get("skipped")
    assert len(db.q("SELECT id FROM q_trade")) == n_tr

    # 删除主线：盘中按实时价立即卖出
    pos = db.q("SELECT * FROM q_pos")
    if pos:
        from app import quotes
        monkeypatch.setattr(quotes, "get", lambda syms: {s: {"price": 30.0, "prev_close": 30.5, "halted": False} for s in syms})
        assert quant.impact(1, "BK0001")
        now = dt.datetime.fromisoformat(D[70] + " 10:15:00").replace(tzinfo=quant.market.TZ)
        res = quant.on_sector_deleted(1, "BK0001", now=now)
        assert res and all(x["status"] == "sold" for x in res)
        assert not db.q("SELECT * FROM q_pos")
        assert db.q1("SELECT end_date FROM q_line")["end_date"] == D[70]
        t = db.q1("SELECT * FROM q_trade WHERE reason LIKE '%删除主线%'")
        assert t["price"] == 30.0 and t["time"] == "10:15:00"
    acc = quant.account()
    nav = db.q1("SELECT * FROM q_nav ORDER BY date DESC LIMIT 1")
    assert abs(nav["cash"] + nav["mv"] - nav["nav"]) < 1e-6 and acc["cash"] > 0


def test_quant_delete_after_close_and_api(app_env, monkeypatch):  # noqa: F811
    from app import db, quant
    D, state = _setup(monkeypatch)
    _run(quant, D, state, 60, 63)
    assert db.q("SELECT * FROM q_pos")
    # 收盘后删除：下一交易日开盘价卖出
    now = dt.datetime.fromisoformat(D[63] + " 18:00:00").replace(tzinfo=quant.market.TZ)
    res = quant.on_sector_deleted(1, "BK0001", now=now)
    assert res and all(x["status"] == "queued" and x["exec_date"] == D[64] and x["price_type"] == "open" for x in res)
    _run(quant, D, state, 64, 64)
    assert not db.q("SELECT * FROM q_pos")
    t = db.q("SELECT * FROM q_trade WHERE side='sell'")
    opens = {r["symbol"]: r["open"] for r in db.q("SELECT symbol, open FROM q_bar WHERE date=?", (D[64],))}
    assert all(abs(x["price"] - opens[x["symbol"]]) < 1e-3 for x in t)
    # 页面接口：只有管理员能看
    a = client(app_env, "admin", "Admin1234")
    v = a.get("/api/quant").json()
    assert v["account"]["name"] and v["lines"] and v["nav"] and v["trades"]
    assert client(app_env, "lisi", "Lisi12345").get("/api/quant").status_code == 403
    assert a.get("/quant.html").status_code == 200
    # 重新开始：下一次结算重新定候选
    db.ex("UPDATE q_line SET end_date=NULL")
    lid = db.q1("SELECT id FROM q_line")["id"]
    assert a.post(f"/api/quant/lines/{lid}/restart").status_code == 200
    assert db.q1("SELECT start_date FROM q_line")["start_date"] is None


def test_quant_without_back_adjusted_prices(app_env, monkeypatch):  # noqa: F811
    """后复权拿不到时：均线按不复权算，挂 limit_raw 单，照样成交，不误判除权。"""
    from app import db, quant
    D, state = _setup(monkeypatch)
    db.ex("UPDATE q_bar SET hfq=NULL WHERE symbol='300001.SZ'")
    _run(quant, D, state, 60, 62)
    o = db.q1("SELECT * FROM q_order WHERE symbol='300001.SZ' AND side='buy' ORDER BY id LIMIT 1")
    assert o["price_type"] == "limit_raw"
    t = db.q1("SELECT * FROM q_trade WHERE symbol='300001.SZ' AND side='buy'")
    assert t and abs(t["price"] - o["lim_raw"]) < 1e-6
    db.ex("UPDATE q_bar SET hfq=close*1.3 WHERE symbol='300001.SZ'")         # 后来拿到了后复权：只记下系数，不当成送转
    _run(quant, D, state, 63, 63)
    assert not any("送转" in (n["note"] or "") for n in db.q("SELECT note FROM q_nav"))
    p = db.q1("SELECT * FROM q_pos WHERE symbol='300001.SZ'")
    assert p is None or p["shares"] == t["shares"] or p["shares"] < t["shares"]


def test_quant_intraday_tick(app_env, monkeypatch):  # noqa: F811
    """盘中撮合：开盘前挂着的限价买单，盘中碰到限价按限价成交、记下时间；收盘结算不重复成交；次日卖单按开盘价成交。"""
    from app import db, quant, quotes
    D, state = _setup(monkeypatch)
    _run(quant, D, state, 60, 60)
    od = {o["symbol"]: o for o in db.q("SELECT * FROM q_order WHERE status='open' AND side='buy'")}
    la = od["300001.SZ"]["lim_raw"]
    pc = db.q1("SELECT close FROM q_bar WHERE symbol='300001.SZ' AND date=?", (D[60],))["close"]
    book = {"300001.SZ": {"price": la + 0.3, "prev_close": pc, "open": la + 0.5, "high": la + 0.8, "low": la + 0.2, "halted": False}}
    monkeypatch.setattr(quotes, "get", lambda syms: {s: book[s] for s in syms if s in book})
    t1 = dt.datetime.fromisoformat(D[61] + " 09:45:00").replace(tzinfo=quant.market.TZ)
    assert quant.tick(t1)["trades"] == 0                                    # 还没碰到限价
    book["300001.SZ"].update(price=la - 0.1, low=la - 0.2)
    t2 = dt.datetime.fromisoformat(D[61] + " 10:12:00").replace(tzinfo=quant.market.TZ)
    assert quant.tick(t2)["trades"] == 1
    t = db.q1("SELECT * FROM q_trade WHERE symbol='300001.SZ' AND side='buy'")
    assert t["time"] == "10:12:00" and abs(t["price"] - la) < 1e-6
    assert quant.tick(t2)["trades"] == 0                                    # 不重复成交
    assert db.q1("SELECT cash FROM q_account")["cash"] < 20_000_000
    lunch = dt.datetime.fromisoformat(D[61] + " 12:00:00").replace(tzinfo=quant.market.TZ)
    assert quant.tick(lunch).get("skipped")
    state["T"] = D[61]
    quant.settle(D[61], fetch=False)
    assert len(db.q("SELECT id FROM q_trade WHERE symbol='300001.SZ' AND side='buy'")) == 1
    # 次日开盘市价卖
    p = db.q1("SELECT * FROM q_pos WHERE symbol='300001.SZ'")
    db.ex("INSERT INTO q_order(account_id,plan_date,exec_date,symbol,line_id,side,kind,price_type,qty,reason) VALUES(1,?,?,?,?,'sell','all','open',?,'测试卖出')",
          (D[61], D[62], "300001.SZ", p["line_id"], p["shares"]))
    pc2 = db.q1("SELECT close FROM q_bar WHERE symbol='300001.SZ' AND date=?", (D[61],))["close"]
    book["300001.SZ"] = {"price": pc2 * 1.01, "prev_close": pc2, "open": pc2 * 0.99, "high": pc2 * 1.02, "low": pc2 * 0.98, "halted": False}
    t3 = dt.datetime.fromisoformat(D[62] + " 09:31:00").replace(tzinfo=quant.market.TZ)
    assert quant.tick(t3)["trades"] >= 1
    s = db.q1("SELECT * FROM q_trade WHERE symbol='300001.SZ' AND side='sell'")
    assert abs(s["price"] - round(pc2 * 0.99, 4)) < 1e-3 and s["time"] == "09:31:00"
    assert not db.q1("SELECT 1 FROM q_pos WHERE symbol='300001.SZ'")


def test_quant_break_ma5_half(app_env, monkeypatch):  # noqa: F811
    """破 5 日线减半：买入后先站上 5 日线，之后收盘跌破 5 日线（仍在 10 日线上方）卖一半。"""
    from app import db, quant
    D, state = _setup(monkeypatch)
    db.ex("UPDATE q_bar SET close=19.3, hfq=19.3 WHERE symbol='300001.SZ' AND date=?", (D[65],))
    _run(quant, D, state, 60, 66)
    buy = db.q1("SELECT * FROM q_trade WHERE symbol='300001.SZ' AND side='buy'")
    s = db.q1("SELECT * FROM q_trade WHERE symbol='300001.SZ' AND side='sell' ORDER BY id")
    assert s and "5 日线" in s["reason"] and s["shares"] == buy["shares"] // 2 // 100 * 100 and s["date"] == D[66]
    p = db.q1("SELECT * FROM q_pos WHERE symbol='300001.SZ'")
    assert p is None or (p["cut"] == 1 and p["armed"] == 1)


def test_quant_t0_t1(app_env, monkeypatch):  # noqa: F811
    """自选股（有底仓）当天买当天可卖；补进来的非自选股 T+1：当天删除主线，次日开盘才卖。"""
    from app import db, quant, quotes
    D, state = _setup(monkeypatch)
    _run(quant, D, state, 60, 60)
    od = {o["symbol"]: o for o in db.q("SELECT * FROM q_order WHERE status='open' AND side='buy'")}
    book = {}
    for s, o in od.items():
        pc = db.q1("SELECT close FROM q_bar WHERE symbol=? AND date=?", (s, D[60]))["close"]
        lim = o["lim_raw"]
        book[s] = {"price": lim, "prev_close": pc, "open": lim * 1.02, "high": lim * 1.03, "low": lim * 0.99, "halted": False}
    monkeypatch.setattr(quotes, "get", lambda syms: {s: book[s] for s in syms if s in book})
    now = dt.datetime.fromisoformat(D[61] + " 10:00:00").replace(tzinfo=quant.market.TZ)
    assert quant.tick(now)["trades"] == 2
    res = {r["symbol"]: r for r in quant.on_sector_deleted(1, "BK0001", now=now.replace(hour=14))}
    assert res["300001.SZ"]["status"] == "sold"                              # 自选股：T+0，当天卖出
    assert res["600002.SH"]["status"] == "queued" and res["600002.SH"]["exec_date"] == D[62]    # 补充股：T+1
    assert db.q1("SELECT 1 FROM q_pos WHERE symbol='600002.SH'") and not db.q1("SELECT 1 FROM q_pos WHERE symbol='300001.SZ'")


def test_sector_fallback_when_push2_down(app_env, monkeypatch):  # noqa: F811
    """东方财富 push2 断连：成分股改用数据中心 + 腾讯行情，板块行情用成分股等权估算。"""
    from app import db, quotes, sectors
    sectors._cache.clear()
    monkeypatch.setattr(sectors, "_down", {"until": 0.0})

    def boom(hosts, path, params):
        raise sectors.SectorError("东方财富不可用（clist）：RemoteProtocolError")
    monkeypatch.setattr(sectors, "_get", boom)
    monkeypatch.setattr(sectors, "_dc_members", lambda code: [("300001.SZ", "甲"), ("600002.SH", "乙"), ("000003.SZ", "丙")])
    monkeypatch.setattr(quotes, "get", lambda syms: {
        "300001.SZ": {"price": 11.0, "chg": 0.10, "amount": 1e8, "turnover": 6.0, "open": 10.2, "prev_close": 10.0},
        "600002.SH": {"price": 9.5, "chg": -0.05, "amount": 2e8, "turnover": 3.0, "open": 9.9, "prev_close": 10.0},
        "000003.SZ": {"price": 20.0, "chg": 0.02, "amount": 5e7, "turnover": 1.0}})
    db.ex("INSERT INTO board_bar(code,date,open,high,low,close) VALUES('BK0009','2020-01-02',1000,1000,1000,1000)")
    m = sectors.members("BK0009")
    assert [x["symbol"] for x in m] == ["300001.SZ", "000003.SZ", "600002.SH"] and m[0]["chg"] == 10.0
    q = sectors.quotes(["BK0009"])["BK0009"]
    assert q["est"] and q["up"] == 2 and q["down"] == 1 and q["lead_name"] == "甲" and abs(q["chg"] - (10 - 5 + 2) / 3) < 0.01
    # 开盘按成分股开盘涨跌等权（+2%、-1% → +0.5%），不编影线：最高 / 最低只在开盘和现价之间
    assert abs(q["open"] - 1005) < 0.01 and q["high"] == q["price"] and q["low"] == q["open"]


def test_hs300_live_row(app_env, monkeypatch):  # noqa: F811
    """盘中把沪深300 实时点位拼成今天一行（板块今日强弱和今天的沪深300比）；开盘前腾讯给的还是昨天的点位，不拼。"""
    from app import db, market, quotes, sectors
    monkeypatch.setattr(market, "is_trading_day", lambda d=None: True)
    today = str(market.today())

    def boom(*a):
        raise sectors.SectorError("down")
    monkeypatch.setattr(sectors, "_get", boom)
    db.ex("INSERT INTO board_bar(code,date,open,high,low,close) VALUES(?,?,?,?,?,?)", (sectors.HS300, "2020-01-02", 4000, 4000, 4000, 4000))
    monkeypatch.setattr(quotes, "get", lambda syms: {"000300.SH": {"price": 4040.0, "time": today + " 10:00:00", "halted": False}})
    hs = sectors.hs300()
    assert str(hs.date.iat[-1]) == today and hs.close.iat[-1] == 4040.0
    assert str(sectors.hs300(live=False).date.iat[-1]) == "2020-01-02"
    monkeypatch.setattr(quotes, "get", lambda syms: {"000300.SH": {"price": 4000.0, "time": "2020-01-02 15:00:00", "halted": False}})
    assert str(sectors.hs300().date.iat[-1]) == "2020-01-02"


def test_catalog_snapshot_when_push2_down(app_env, monkeypatch):  # noqa: F811
    """加板块的下拉列表：东方财富连不上时按最近一份涨跌快照排序（写明是什么时候的），新概念也补进库里能搜到。"""
    import json
    from app import sectors
    sectors._cache.clear()

    def boom(hosts, path, params):
        raise sectors.SectorError("东方财富不可用（clist）：RemoteProtocolError")
    monkeypatch.setattr(sectors, "_get", boom)
    f = sectors._snapshot_path()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"at": "2026-12-03 11:35", "items": [{"code": f"BK{1000 + i}", "name": f"快照概念{i}", "chg": i / 10}
                                                                for i in range(250)]}, ensure_ascii=False), encoding="utf-8")
    meta = {}
    items = sectors.catalog(None, meta)
    assert meta["asof"] == "2026-12-03 11:35" and len(items) == 250 and items[0]["code"] == "BK1249" and items[0]["chg"] == 24.9
    assert any(x["code"] == "BK1240" for x in sectors.search("快照概念240"))


def test_quant_mixed_hfq_sources(app_env, monkeypatch):  # noqa: F811
    """东方财富和腾讯的后复权基数不同：挂单后换了来源，收盘补撮合不能拿挂单时的后复权限价换算（2026-12-03 卡莱特误成交）；
    混着存的系数不连贯时均线退回不复权；复查能撤回误成交。"""
    from app import db, quant
    D, state = _setup(monkeypatch)
    db.ex("UPDATE q_bar SET hfq=close*1.2 WHERE symbol='300001.SZ'")          # 挂单时的来源：系数 1.2
    _run(quant, D, state, 60, 60)
    o = db.q1("SELECT * FROM q_order WHERE symbol='300001.SZ' AND side='buy' AND status='open'")
    assert o["price_type"] == "limit"
    lim = o["lim_raw"]
    # 第二天整批换成另一来源（系数 0.9），当天最低价没碰到限价；旧算法限价会被算高 1/3、按开盘价误成交
    db.ex("UPDATE q_bar SET hfq=close*0.9 WHERE symbol='300001.SZ'")
    db.ex("UPDATE q_bar SET open=?, low=?, high=? WHERE symbol='300001.SZ' AND date=?", (lim + 0.5, lim + 0.3, lim + 0.9, D[61]))
    _run(quant, D, state, 61, 61)
    assert not db.q1("SELECT 1 FROM q_trade WHERE symbol='300001.SZ'")
    assert "没碰到限价" in db.q1("SELECT note FROM q_order WHERE id=?", (o["id"],))["note"]
    # 混着存：前面的系数 1.2、当天 0.9 → 系数变化不合理，均线退回不复权
    db.ex("UPDATE q_bar SET hfq=close*1.2 WHERE symbol='300001.SZ' AND date<?", (D[61],))
    assert quant._adj_change("300001.SZ", D[60], D[61]) is None
    g = quant.bars("300001.SZ", D[61])
    assert not quant._factor_ok(g) and quant._basis(g)[1] == 1.0
    # 复查：手工造一笔“误成交”，复查撤回
    acc = quant.account()
    db.ex("UPDATE q_order SET status='filled' WHERE id=?", (o["id"],))
    db.ex("INSERT INTO q_trade(account_id,date,time,symbol,line_id,side,shares,price,amount,fee) VALUES(?,?,?,?,?,?,?,?,?,?)",
          (acc["id"], D[61], "", "300001.SZ", o["line_id"], "buy", 1000, lim + 0.5, 1000 * (lim + 0.5), 5.0))
    db.ex("INSERT INTO q_pos(account_id,symbol,line_id,shares,cost_total,buy_date,buy_px) VALUES(?,?,?,?,?,?,?)",
          (acc["id"], "300001.SZ", o["line_id"], 1000, 1000 * (lim + 0.5) + 5, D[61], lim + 0.5))
    db.ex("UPDATE q_account SET cash=cash-? WHERE id=?", (1000 * (lim + 0.5) + 5, acc["id"]))
    cash0 = quant.account()["cash"]
    assert quant.recheck_buys(D[61]) == ["300001.SZ"]
    assert not db.q1("SELECT 1 FROM q_pos WHERE symbol='300001.SZ'") and not db.q1("SELECT 1 FROM q_trade WHERE symbol='300001.SZ'")
    assert abs(quant.account()["cash"] - cash0 - (1000 * (lim + 0.5) + 5)) < 1e-6
    assert db.q1("SELECT status FROM q_order WHERE id=?", (o["id"],))["status"] == "expired"
    assert db.q1("SELECT COUNT(*) n FROM q_order WHERE plan_date=? AND status='open'", (D[61],))["n"] >= 1     # 重新生成了次日计划


def test_select_fill_by_corr(app_env, monkeypatch):  # noqa: F811
    """补充股按和概念指数的相关性排（4.27）：涨得更猛但相关性低的排在后面。"""
    from app import quant
    D = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-01-05", periods=80)]
    rng = np.random.default_rng(3)
    rb = rng.normal(0.002, 0.01, len(D))
    board = pd.Series(1000 * np.cumprod(1 + rb), index=D)

    def mk(r):
        px = 10 * np.cumprod(1 + r)
        return pd.DataFrame({"date": D, "open": px, "close": px, "high": px * 1.01, "low": px * 0.99,
                             "vol": np.full(len(D), 1e6), "amount": 1e6 * px})
    hi_corr = mk(rb + rng.normal(0, 0.002, len(D)))                       # 跟板块走
    hot = mk(rb + 0.01 + rng.normal(0, 0.011, len(D)))                    # 涨得猛，相关性低一些
    monkeypatch.setattr(quant, "_member_data", lambda code, T: ([("600010.SH", "跟板块", hi_corr), ("600011.SH", "涨得猛", hot)],
                                                               {"600010.SH": 1e7, "600011.SH": 1e7}))
    monkeypatch.setattr(quant, "board_closes", lambda code, T: board)
    picks, info = quant.select("BK0001", D[-1], 1, set())
    assert [p["symbol"] for p in picks] == ["600010.SH", "600011.SH"]
    assert picks[0]["corr"] > picks[1]["corr"] >= 0.5 and picks[1]["r20"] > picks[0]["r20"]


def test_board_snapshot_counts_bar_already_fetched(app_env, monkeypatch):  # noqa: F811
    """收盘后东方财富断连：今天这根板块日K之前已经取到了（打开页面时补的），快照不算缺。"""
    from app import db, sectors
    day = str(sectors._expected_date())
    db.ex("INSERT INTO board_bar(code,date,open,high,low,close,vol,amount,est) VALUES('BK0001',?,1,1,1,1,0,0,0)", (day,))
    monkeypatch.setattr(sectors, "all_watched", lambda: ["BK0001"])
    monkeypatch.setattr(sectors, "mood", lambda c: None)

    def boom(code, lmt=60):
        raise sectors.SectorError("东方财富不可用（kline）：RemoteProtocolError")
    monkeypatch.setattr(sectors, "fetch_bars", boom)
    assert sectors.snapshot() == (1, 1)
