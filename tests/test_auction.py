"""竞价抢筹记录：腾讯竞价字段解析、9:15–9:26 每分钟快照、竞价指标和标记、收盘结果、首页统计。"""
import datetime as dt

import httpx

from app import auction, db, market, quotes


def _v(sym, px, prev, open_, vol_hand, amt_wan, b1p, b1v, a1p, a1v, ts, up):
    f = ["1", "名", sym[:6], str(px), str(prev), str(open_), str(vol_hand)] + ["0"] * 73
    f[9], f[10], f[19], f[20] = str(b1p), str(b1v), str(a1p), str(a1v)
    f[30], f[37], f[47], f[72] = ts, str(amt_wan), str(up), "1000000000"
    key = sym.split(".")[1].lower() + sym[:6]
    return f'v_{key}="' + "~".join(f) + '";'


def _market(day):
    """A：9:20 起撮合价 10.3 → 10.5、匹配量放大，9:25 开在 10.5（高开 5%）、竞价额 3000 万；
    B：竞价涨停 11.0，撮合后买一还挂 10 万手没成交；C：平开。"""
    def at(t):
        d = day.replace("-", "")
        hm = t.strftime("%H%M%S")
        if t < dt.time(9, 25):
            k = max(0, (t.hour * 60 + t.minute) - (9 * 60 + 20))
            a = _v("600519.SH", 10.3 + 0.04 * k, 10.0, 0, 1000 * (k + 1), 0, 10.3 + 0.04 * k, 500, 10.3 + 0.04 * k, 300, d + hm, 11.0)
            b = _v("000001.SZ", 11.0, 10.0, 0, 5000, 0, 11.0, 200000, 0, 0, d + hm, 11.0)
        else:
            a = _v("600519.SH", 10.5, 10.0, 10.5, 28571, 3000, 10.5, 800, 10.51, 400, d + hm, 11.0)
            b = _v("000001.SZ", 11.0, 10.0, 11.0, 6000, 660, 11.0, 100000, 0, 0, d + hm, 11.0)
        c = _v("300750.SZ", 20.0, 20.0, 20.0 if t >= dt.time(9, 25) else 0, 100, 20, 20.0, 10, 20.01, 10, d + hm, 24.0)
        return a + b + c
    return at


def _setup(env, monkeypatch, clock):
    for s, n in (("600519.SH", "茅台"), ("000001.SZ", "平安银行"), ("300750.SZ", "宁德时代")):
        db.ex("INSERT INTO instrument(symbol,code,name,kind) VALUES(?,?,?,'stock')", (s, s[:6], n))
    db.ex("INSERT INTO users(id,username,display_name,role,pw_hash) VALUES(9,'u','u','user','x')")
    db.ex("INSERT INTO watchlist(user_id,symbol) VALUES(9,'600519.SH')")
    day = env["today"]
    feed = _market(day)

    def handler(req):
        return httpx.Response(200, content=feed(clock["t"].time()).encode("gbk"))
    monkeypatch.setattr(quotes, "_http", httpx.Client(transport=httpx.MockTransport(handler)))
    # 昨天全市场收盘：A 成交 2 亿（竞价 3000 万 = 15%），B 1 亿
    prev = str(market.prev_trading_day(dt.date.fromisoformat(day)))
    for s, amt in (("600519.SH", 2e8), ("000001.SZ", 1e8), ("300750.SZ", 5e8)):
        db.ex("INSERT INTO auc_eod VALUES(?,?,1,1,1,1,?)", (prev, s, amt))
    return day


def test_auction_run_records_and_flags(env, monkeypatch):
    clock = {"t": None}
    day = _setup(env, monkeypatch, clock)
    d = dt.date.fromisoformat(day)
    clock["t"] = dt.datetime.combine(d, dt.time(9, 14, 0))

    def sleep(sec):
        clock["t"] += dt.timedelta(seconds=sec)
    monkeypatch.setattr(market, "now", lambda: clock["t"])
    rid = auction.run(now=lambda: clock["t"], sleep=sleep)
    run = db.q1("SELECT * FROM run WHERE id=?", (rid,))
    assert run["status"] == "ok", (run, db.q("SELECT * FROM run_step WHERE run_id=?", (rid,)))
    n_ts = lambda s: db.q1("SELECT COUNT(DISTINCT ts) n FROM auc_tick WHERE date=? AND symbol=?", (day, s))["n"]   # noqa: E731
    assert n_ts("300750.SZ") == 12                      # 全市场：9:15–9:26 每分钟
    assert n_ts("600519.SH") == 12 + 5 * 3              # 自选股：9:20–9:24 每分钟多拍 3 次
    assert db.q1("SELECT COUNT(*) n FROM auc_raw WHERE date=? AND symbol='600519.SH'", (day,))["n"] == 27   # 自选股存原始字段
    rows = {r["symbol"]: r for r in auction.day_rows(day)}
    a, b, c = rows["600519.SH"], rows["000001.SZ"], rows["300750.SZ"]
    assert abs(a["gap"] - 0.05) < 1e-9 and abs(a["amt"] - 3e7) < 1 and abs(a["ratio"] - 0.15) < 1e-9
    assert a["px920"] == 10.3 and abs(a["vol_grow"] - 28.571) < 1e-9 and a["tier"] == "强", a
    assert a["imb924"] == 200 * 100 and a["tier_v0"] == "强" and a["score"] >= 80 and any("未匹配买单增加" in x for x in a["reasons"])
    assert b["tier"] == "涨停抢筹" and abs(b["seal"] - 1e5 * 100 * 11.0) < 1
    assert c["tier"] is None
    # 首页统计：只算我的自选
    s = auction.summary(["600519.SH"])
    assert s["n"] == 1 and s["items"][0]["tier"] == "强"
    v = auction.view(["600519.SH"])
    assert [r["symbol"] for r in v["mine"]] == ["600519.SH"] and [r["symbol"] for r in v["limit"]] == ["000001.SZ"]
    assert len(v["mine"][0]["ticks"]) == 26 and v["mine"][0]["ticks"][-1][0] == "09:25:05"
    # 收盘结果：A 收 10.29（开盘买亏 2%）
    clock["t"] = dt.datetime.combine(d, dt.time(15, 36))
    db.ex("INSERT INTO auc_eod VALUES(?,?,?,?,?,?,?)", (day, "600519.SH", 10.5, 10.29, 10.8, 10.2, 5e8))
    a = {r["symbol"]: r for r in auction.day_rows(day)}["600519.SH"]
    assert abs(a["ret_oc"] - (10.29 / 10.5 - 1)) < 1e-9
    st = auction.stats()
    assert st["days"] == 1 and st["rows"][0]["tier"] == "强" and st["rows"][0]["n"] == 1


def test_auction_skips_non_trading_day_and_late_start(env, monkeypatch):
    clock = {"t": None}
    day = _setup(env, monkeypatch, clock)
    d = dt.date.fromisoformat(day)
    clock["t"] = dt.datetime.combine(d, dt.time(9, 24, 30))       # 9:24:30 才启动：前面的分钟不补

    def sleep(sec):
        clock["t"] += dt.timedelta(seconds=sec)
    monkeypatch.setattr(market, "now", lambda: clock["t"])
    auction.run(now=lambda: clock["t"], sleep=sleep)
    assert db.q1("SELECT COUNT(DISTINCT ts) n FROM auc_tick WHERE date=? AND symbol='300750.SZ'", (day,))["n"] == 3   # 9:24、9:25、9:26
    monkeypatch.setattr(market, "is_trading_day", lambda x: False)
    rid = auction.run(now=lambda: clock["t"], sleep=sleep)
    assert db.q1("SELECT status FROM run WHERE id=?", (rid,))["status"] == "skipped"


def test_auction_run_with_real_clock_timezone(env, monkeypatch):
    """线上 market.now() 带时区（2026-12-18 首日因比较带 / 不带时区的时间报 TypeError 没记上）。"""
    clock = {"t": None}
    day = _setup(env, monkeypatch, clock)
    d = dt.date.fromisoformat(day)
    clock["t"] = dt.datetime.combine(d, dt.time(9, 24, 30), tzinfo=market.TZ)

    def sleep(sec):
        clock["t"] += dt.timedelta(seconds=sec)
    monkeypatch.setattr(market, "now", lambda: clock["t"])
    rid = auction.run(sleep=sleep)
    assert db.q1("SELECT status FROM run WHERE id=?", (rid,))["status"] == "ok"
    assert db.q1("SELECT COUNT(DISTINCT ts) n FROM auc_tick WHERE date=? AND symbol='300750.SZ'", (day,))["n"] == 3


def test_auction_eod_and_api(env, monkeypatch):
    from fastapi.testclient import TestClient
    from app import auth, main
    clock = {"t": None}
    day = _setup(env, monkeypatch, clock)
    clock["t"] = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(15, 0, 3))
    n, bad = auction.eod(day)
    assert n == 3 and bad == 0
    r = db.q1("SELECT * FROM auc_eod WHERE date=? AND symbol='600519.SH'", (day,))
    assert r["close"] == 10.5 and r["amt"] == 3e7
    auth.create_user("lisi", "李四", "user", "Lisi12345", must_change=False)
    c = TestClient(main.create_app())
    assert c.post("/api/auth/login", json={"username": "lisi", "password": "Lisi12345"}).status_code == 200
    assert c.get("/api/auction/summary").json()["n"] == 0
    assert c.get("/api/auction").status_code == 200
    assert c.get("/auction.html").status_code == 200


def _r(**k):
    base = dict(open=10.5, prev=10.0, amt=3e7, prev_amt=2e8, up=11.0, b1p=10.5, b1v=800, a1p=10.51, a1v=400,
                px920=10.3, vol920=1e5, vol=5e5, px_pre_max=10.3, imb920=2e4, imb924=5e4)
    base.update(k)
    return base


def test_imb_reads_both_auction_layouts():
    # 买一量 = 卖一量 = 匹配量，未匹配的放在买二 / 卖二
    assert auction._imb(dict(b1p=10, a1p=10, b1v=500, a1v=500, b2v=300, a2v=0)) == 30000
    assert auction._imb(dict(b1p=10, a1p=10, b1v=500, a1v=500, b2v=0, a2v=120)) == -12000
    # 买一量 − 卖一量 = 未匹配
    assert auction._imb(dict(b1p=10, a1p=10, b1v=800, a1v=500, b2v=0, a2v=0)) == 30000
    # 不是竞价状态
    assert auction._imb(dict(b1p=10, a1p=10.01, b1v=800, a1v=500)) is None


def test_classify_v1_strong_weak_fake():
    t, why, reasons, sc = auction.classify(_r())
    assert t == "强" and sc >= 80
    # 抬价但未匹配买单在减少：被吃掉、没人接着买 → 弱（v0 仍算强）
    r = _r(imb920=5e4, imb924=1e4)
    assert auction.classify(r)[0] == "弱" and auction.classify_v0(r)[0] == "强"
    # 未匹配的是卖单 → 弱
    assert auction.classify(_r(imb924=-3e4))[0] == "弱"
    # 9:20 后撮合价走低 → 弱
    assert auction.classify(_r(px920=10.7))[0] == "弱"
    # 9:20 前冲到 10.9（比开盘高 3.8%）又回落 → 降一档
    t, why, reasons, _ = auction.classify(_r(px_pre_max=10.9))
    assert t == "中" and "虚拉" in why and any("9:20 前冲高" in x for x in reasons)
    # 匹配量放大不够 1.5 倍 → 中
    assert auction.classify(_r(vol=1.2e5))[0] == "中"
    # 没有未匹配量：退回 v0
    t, why, _, _ = auction.classify(_r(imb920=None, imb924=None))
    assert t == "强" and "v0" in why
    # 门槛没过（高开 0.5%）：不标记，但仍给理由和分数
    t, _, reasons, sc = auction.classify(_r(open=10.05, px920=10.0))
    assert t is None and reasons and sc is not None


def test_ths_final_and_check(env, monkeypatch):
    """同花顺官方竞价终态：没配钥匙跳过；配了就分批取（每批最多 100 只）、没准备好隔一会儿再试；自检接口能看到。"""
    from app import auction, config, db, hithink
    day = env["today"]
    assert auction.ths_final(day, ["600519.SH"]) == (0, "没有配置同花顺 API Key")
    monkeypatch.setattr(config, "S", config.S.__class__(**{**config.S.__dict__, "hithink_key": "K"}))
    calls = []

    def get(path, params):
        calls.append(params["thscodes"].count(",") + 1)
        if len(calls) == 1:
            return {"data_status": "live", "item": []}
        return {"data_status": "final", "auction_phase": "closed",
                "item": [{"thscode": s, "auction_price": 10.0, "auction_pct": 1.2, "auction_volume": 1000, "auction_amount": 1e6,
                          "auction_unmatched": 50, "pre_close_price": 9.88} for s in params["thscodes"].split(",")]}
    monkeypatch.setattr(hithink, "get", get)
    syms = [f"{600000 + i:06d}.SH" for i in range(150)] + ["830001.BJ"]
    waits = []
    n, why = auction.ths_final(day, syms, sleep=waits.append)
    assert n == 150 and why == "" and calls == [100, 100, 50] and waits == [30]
    r = db.q1("SELECT * FROM auc_ths WHERE date=? AND symbol='600000.SH'", (day,))
    assert r["amt"] == 1e6 and r["unmatched"] == 50
    c = auction.check(["600000.SH"])
    assert c["tables"]["auc_ths"]["rows"] == 150 and c["ths"]["n"] == 1 and "next_run" in c



def test_ths_final_gives_up_and_recompute(env, monkeypatch):
    """同花顺一直没数据：整次最多等 3 回就放弃，不会每批都等；补算接口用已存快照重算指标。"""
    from app import auction, config, hithink
    monkeypatch.setattr(config, "S", config.S.__class__(**{**config.S.__dict__, "hithink_key": "K"}))
    monkeypatch.setattr(hithink, "get", lambda path, params: {"data_status": "final", "item": []})
    waits = []
    n, _ = auction.ths_final(env["today"], [f"{600000 + i:06d}.SH" for i in range(450)], sleep=waits.append)
    assert n == 0 and len(waits) == 3
    assert auction.recompute("2001-01-02")["ok"] is False
