"""持仓页：持仓增删改、日内做T提示（v1 按文章逻辑：冲高量跟不上抛、缩量回踩均价线吸；结构坏 / 单边 / 昨天止损不做）、回测。"""
from app import db, intraday

def _times():
    out = []
    for start, end in (((9, 35), (11, 30)), ((13, 5), (15, 0))):
        h, m = start
        while (h, m) <= end:
            out.append(f"{h:02d}:{m:02d}")
            m += 5
            if m >= 60:
                h, m = h + 1, m - 60
    return out


def _day(day, closes, vols, opens=None):
    ts = _times()
    out, prev = [], closes[0]
    for k, t in enumerate(ts):
        c = closes[k] if k < len(closes) else closes[-1]
        o = opens[k] if opens and k < len(opens) and opens[k] is not None else prev
        v = vols[k] if k < len(vols) else vols[-1]
        out.append({"dt": f"{day} {t}", "open": o, "high": max(o, c) + 0.01, "low": min(o, c) - 0.01, "close": c, "vol": v})
        prev = c
    return out


def _history():
    """前两天：10 元上下来回 ±2%，量 1000 → 带宽 ≈ 1%。"""
    out = []
    for d in ("2026-12-16", "2026-12-17"):
        cl = [10.0 + (0.2 if (k // 6) % 2 else -0.2) for k in range(48)]
        out += _day(d, cl, [1000] * 48)
    return out


def _today_sell_then_back():
    # 0–5 平在 10.0；6–11 放量涨到 10.25；12–14 缩量继续冲到 10.33；15 冲高收阴；之后回落到 10.05，再走平
    cl = [10.0] * 6 + [10.04, 10.08, 10.12, 10.16, 10.20, 10.25] + [10.28, 10.31, 10.33, 10.32] + [10.25, 10.18, 10.12, 10.08, 10.05] + [10.05] * 23
    vol = [5000] + [1000] * 5 + [1500] * 6 + [400] * 4 + [800] * 5 + [900] * 23
    opens = [None] * 15 + [10.34]
    return _day("2026-12-18", cl, vol, opens)


def test_v1_sell_on_weak_volume_then_buy_back_at_vwap():
    m5 = _history() + _today_sell_then_back()
    h = intraday.hints(m5, day="2026-12-18", ctx={"avg_amt": 1e12})
    kinds = [x["kind"] for x in h["hints"]]
    assert kinds[:2] == ["高抛", "接回"], h["hints"]
    sell, back = h["hints"][0], h["hints"][1]
    assert sell["t"] == "10:50" and "量跟不上" in sell["reason"] and "冲高收阴" in sell["reason"]
    assert back["pnl"] > 0 and h["open"] is None
    assert len([x for x in h["hints"] if x["kind"] in ("高抛", "低吸")]) == 1      # 一天只做一轮
    assert any("这一轮已做完" in x for x in h["blocks"])


def test_v1_blocks_structure_paused_and_closed_until():
    m5 = _history() + _today_sell_then_back()
    assert intraday.hints(m5, day="2026-12-18", ctx={"broken": True})["hints"] == []
    h = intraday.hints(m5, day="2026-12-18", paused=True)
    assert h["hints"] == [] and any("停一天" in x for x in h["blocks"])
    # 盘中：10:45 之后的K线还没走完 → 还没有高抛
    assert intraday.hints(m5, day="2026-12-18", closed_until="10:45")["hints"] == []


def test_v1_no_sell_on_strong_volume_and_forced_restore():
    # 放量冲高（量是中位数 2 倍）→ 不抛
    cl = [10.0] * 6 + [10.04, 10.08, 10.12, 10.16, 10.20, 10.25, 10.28, 10.31, 10.33, 10.32] + [10.32] * 32
    vol = [5000] + [1000] * 5 + [2500] * 10 + [1000] * 32
    m5 = _history() + _day("2026-12-18", cl, vol, [None] * 15 + [10.34])
    assert not [x for x in intraday.hints(m5, day="2026-12-18")["hints"] if x["kind"] == "高抛"]
    # 抛了之后一直不回来 → 14:50 收盘前接回
    cl = [10.0] * 6 + [10.04, 10.08, 10.12, 10.16, 10.20, 10.25, 10.28, 10.31, 10.33, 10.32] + [10.32] * 32
    vol = [5000] + [1000] * 5 + [1500] * 6 + [400] * 4 + [1000] * 32
    h = intraday.hints(_history() + _day("2026-12-18", cl, vol, [None] * 15 + [10.34]), day="2026-12-18")
    assert [x["kind"] for x in h["hints"]] == ["高抛", "收盘前接回"] and h["hints"][1]["t"] == "14:50"


def test_v0_still_available_and_indicators():
    m5 = _history() + _today_sell_then_back()
    h = intraday.hints(m5, day="2026-12-18", mode="v0")
    assert h["mode"] == "v0" and isinstance(h["hints"], list)
    s = intraday.series(m5)
    assert s["day"] == "2026-12-18" and len(s["bars"]) == 48 and len(s["k"]) == 48 and abs(s["vwap"][0] - 10.0) < 1e-9


def test_holdings_api_and_intraday(env, monkeypatch):
    from fastapi.testclient import TestClient
    from app import auth, main, quotes
    auth.create_user("wang", "王", "user", "Wang12345", must_change=False)
    uid = db.q1("SELECT id FROM users WHERE username='wang'")["id"]
    db.ex("INSERT INTO bars(symbol,date,open,high,low,close,amount) VALUES('600519.SH','2026-12-17',10,10.2,9.8,10,1e8)")
    monkeypatch.setattr("app.jobs.ensure_data", lambda s: None)
    c = TestClient(main.create_app())
    assert c.post("/api/auth/login", json={"username": "wang", "password": "Wang12345"}).status_code == 200
    r = c.post("/api/holdings", json={"code": "600519", "shares": 10000, "cost": 9.5})
    assert r.status_code == 200 and r.json()["t_cap"] == 3300
    assert c.post("/api/holdings", json={"code": "600519", "shares": 100}).status_code == 409
    assert c.put("/api/holdings/600519.SH", json={"shares": 3000, "cost": 9.6, "note": "底仓"}).json()["t_cap"] == 1000
    rows = c.get("/api/holdings").json()["rows"]
    assert rows[0]["symbol"] == "600519.SH" and rows[0]["shares"] == 3000 and rows[0]["t_cap"] == 1000 and rows[0]["in_watch"] is False
    # 持仓也算“我的股票”：全体用户的更新范围包含它，自选页不显示它
    from app import store
    assert "600519.SH" in store.universe() and c.get("/api/watchlist").json()["rows"] == []
    m5 = _history() + _day("2026-12-15", [10.0] * 48, [1000] * 48) + _today_sell_then_back()
    m5.sort(key=lambda b: b["dt"])
    m1 = [dict(b) for b in m5[-48:]]
    monkeypatch.setattr(intraday, "fetch", lambda s, f: m5 if f == "m5" else m1)
    monkeypatch.setattr(quotes, "get", lambda syms: {})
    d = c.get("/api/holdings/intraday?symbol=600519.SH&freq=m1").json()
    assert d["day"] == "2026-12-18" and len(d["bars"]) == 48 and d["rules"]["trial"] and "顺势" in d["rules"]["version"]
    assert all(x["qty"] == 1000 for x in d["hints"])
    assert c.get("/api/holdings/intraday?symbol=000001.SZ").status_code == 404
    # 分时 / 60 分钟：60 分钟显示多天（这里假数据只有 m1 一天），每根K线带日期；做T提示照样按 5 分钟K
    monkeypatch.setattr(intraday, "fetch", lambda s, f: m5 if f in ("m5", "m60") else m1)
    d60 = c.get("/api/holdings/intraday?symbol=600519.SH&freq=m60").json()
    assert d60["days"][-1] == "2026-12-18" and len(d60["days"]) == 4 and d60["bars"][0]["d"] == "2026-12-15"
    assert c.get("/api/holdings/intraday?symbol=600519.SH&freq=line").json()["bars"][0]["d"] == "2026-12-18"
    assert c.get("/api/holdings/intraday?symbol=600519.SH&freq=m3").status_code == 400
    assert c.delete("/api/holdings/600519.SH").json()["ok"] and c.get("/api/holdings").json()["rows"] == []
    assert db.q1("SELECT 1 FROM holding WHERE user_id=?", (uid,)) is None


def test_backtest_on_stored_bars(env):
    m5 = _history() + _day("2026-12-15", [10.0] * 48, [1000] * 48) + _today_sell_then_back()
    m5.sort(key=lambda b: b["dt"])
    db.ex("INSERT INTO bars(symbol,date,open,high,low,close,amount) VALUES('600519.SH','2026-12-17',10,10.2,9.8,10,1e12)")
    with db.tx() as cx:
        cx.executemany("INSERT INTO minute_bar(symbol,freq,dt,open,high,low,close,vol) VALUES(?,?,?,?,?,?,?,?)",
                       [("600519.SH", "m5", b["dt"], b["open"], b["high"], b["low"], b["close"], b["vol"]) for b in m5])
    r = intraday.backtest(["600519.SH"])
    v1 = r["v1"]["summary"]
    assert v1["stock_days"] == 2 and v1["rounds"] >= 1 and v1["win_rate"] is not None and "v0" in r
    assert abs(v1["avg_stock_day_total"] - sum(x["pnl_total"] for x in r["v1"]["rows"]) / 2) < 1e-12


def test_v1_trend_down_short_until_close():
    """单边下跌日做反T：反弹量跟不上 + 收阴 → 高抛，不等反向信号，14:50 尾盘接回。关掉 trend_short 就不做。"""
    cl = [10.0 - 0.02 * k for k in range(13)] + [9.78, 9.80, 9.81, 9.80] + [9.78 - 0.009 * k for k in range(31)]
    vol = [5000] + [1500] * 12 + [500] * 4 + [1500] * 31
    m5 = _history() + _day("2026-12-18", cl, vol, [None] * 16 + [9.82])
    h = intraday.hints(m5, day="2026-12-18")
    assert [x["kind"] for x in h["hints"]] == ["高抛", "尾盘接回"], h["hints"]
    assert h["hints"][0]["trend"] and "单边下跌做反T" in h["hints"][0]["reason"] and h["hints"][1]["t"] == "14:50" and h["hints"][1]["pnl"] > 0
    assert intraday.hints(m5, day="2026-12-18", opts={"trend_short": False})["hints"] == []
    # 结构走坏：默认整天不做；broken_blocks=buy 时允许单边反T
    assert intraday.hints(m5, day="2026-12-18", ctx={"broken": True})["hints"] == []
    assert intraday.hints(m5, day="2026-12-18", ctx={"broken": True}, opts={"broken_blocks": "buy"})["hints"][0]["kind"] == "高抛"


def test_data_check_and_cross_backtest(env):
    m5 = _history() + _day("2026-12-15", [10.0] * 48, [1000] * 48) + _today_sell_then_back()
    m5.sort(key=lambda b: b["dt"])
    with db.tx() as cx:
        cx.executemany("INSERT INTO minute_bar(symbol,freq,dt,open,high,low,close,vol) VALUES(?,?,?,?,?,?,?,?)",
                       [("600519.SH", "m5", b["dt"], b["open"], b["high"], b["low"], b["close"], b["vol"]) for b in m5])
    last = _today_sell_then_back()
    db.ex("INSERT INTO bars(symbol,date,open,high,low,close,amount) VALUES(?,?,?,?,?,?,?)",
          ("600519.SH", "2026-12-18", 10, max(b["high"] for b in last), min(b["low"] for b in last), last[-1]["close"],
           sum(b["close"] * b["vol"] for b in last)))
    d = intraday.data_check(["600519.SH"])["m5"]
    assert d["stock_days"] == 4 and d["full"] == 4 and d["compared"] == 1 and d["ohlc_off_05pct"] == 0 and abs(d["amt_ratio_median"] - 1) < 1e-9
    r = intraday.cross_backtest(["600519.SH"], "m5", "kdj", "long")
    assert r["stock_days"] == 2 and r["rounds"] >= 1 and abs(r["avg_round"] - (r["avg_round_gross"] - intraday.RULES["cost"])) < 1e-12
    assert intraday.cross_backtest(["600519.SH"], "m5", "macd", "short")["side"] == "short"


def test_score_bars_top_and_event_study(env):
    m5 = _history() + _day("2026-12-15", [10.0] * 48, [1000] * 48) + _today_sell_then_back()
    m5.sort(key=lambda b: b["dt"])
    sc = intraday.score_bars(m5, "2026-12-18")
    top = max(sc["bars"], key=lambda x: x["top"])
    assert top["t"] in ("10:45", "10:50", "10:55") and top["top"] >= 4 and top["top_ok"] and any("量" in w for w in top["top_why"])
    with db.tx() as cx:
        cx.executemany("INSERT INTO minute_bar(symbol,freq,dt,open,high,low,close,vol) VALUES(?,?,?,?,?,?,?,?)",
                       [("600519.SH", "m5", b["dt"], b["open"], b["high"], b["low"], b["close"], b["vol"]) for b in m5])
    ev = intraday.event_study(["600519.SH"])
    assert ev["base"]["n"] > 0 and any(r["side"] == "见顶" and r["r60"] > 0 for r in ev["rows"])


def test_v2_obvious_top_and_exits():
    m5 = _history() + _day("2026-12-15", [10.0] * 48, [1000] * 48) + _today_sell_then_back()
    m5.sort(key=lambda b: b["dt"])
    sc = intraday.score_bars(m5, "2026-12-18")
    best = max(x["top"] for x in sc["bars"])
    hA = intraday.hints(m5, day="2026-12-18", mode="v2", opts={"exit": "A", "min_score": min(best, 5)})
    assert hA["hints"] and hA["hints"][0]["kind"] == "高抛" and hA["hints"][0]["score"] >= min(best, 5)
    assert hA["hints"][1]["kind"] in ("接回", "收盘前接回", "止损接回")
    # 门槛高于当天最高分 → 不做
    assert intraday.hints(m5, day="2026-12-18", mode="v2", opts={"min_score": best + 1})["hints"] == []
    assert intraday.hints(m5, day="2026-12-18", mode="v2", ctx={"broken": True})["hints"] == []
    r = intraday._halves([{"day": "2026-12-01", "rounds": 1, "wins": 1, "pnl_t": 0.01, "pnl_total": 0.003},
                          {"day": "2026-12-02", "rounds": 1, "wins": 0, "pnl_t": -0.01, "pnl_total": -0.003}])
    assert [x["rounds"] for x in r] == [1, 1] and r[0]["avg_round"] == 0.01


def test_v2_flip_follows_swing():
    m5 = _history() + _day("2026-12-15", [10.0] * 48, [1000] * 48) + _today_sell_then_back()
    m5.sort(key=lambda b: b["dt"])
    best = max(x["top"] for x in intraday.score_bars(m5, "2026-12-18")["bars"])
    h = intraday.hints(m5, day="2026-12-18", mode="v2", opts={"flip": True, "min_score": min(best, 4)})
    assert h["hints"][0]["kind"] in ("顺势先买", "顺势先卖") and h["hints"][-1]["kind"] in ("收盘前卖出", "收盘前接回", "止损卖出", "止损接回")



def test_forward_record_and_stats(env, monkeypatch):
    """试运行记账：收盘后按 LIVE 规则复盘当天，只统计 start 起；我的持仓单独统计。"""
    m5 = _history() + _day("2026-12-15", [10.0] * 48, [1000] * 48) + _today_sell_then_back()
    m5.sort(key=lambda b: b["dt"])
    with db.tx() as cx:
        cx.executemany("INSERT INTO minute_bar(symbol,freq,dt,open,high,low,close,vol) VALUES(?,?,?,?,?,?,?,?)",
                       [("600519.SH", "m5", b["dt"], b["open"], b["high"], b["low"], b["close"], b["vol"]) for b in m5])
    monkeypatch.setitem(intraday.LIVE, "start", "2026-12-17")
    monkeypatch.setitem(intraday.LIVE, "opts", {"flip": False, "min_score": 4, "exit": "A"})    # 让假数据出一轮
    assert intraday.record_forward("2026-12-18", ["600519.SH", "000001.SZ"]) [0] == 1
    assert intraday.record_forward("2026-12-16", ["600519.SH"])[0] == 1
    r = db.q1("SELECT * FROM t_forward WHERE date='2026-12-18'")
    st = intraday.forward_stats()
    assert st["days"] == 1 and st["stock_days"] == 1 and st["rounds"] == r["rounds"]       # 12-16 在 start 之前，不算
    assert intraday.forward_stats([])["days"] == 0 and intraday.forward_stats(["600519.SH"])["days"] == 1
    # 昨天止损过 → 有记录就按记录判断“停一天”
    db.ex("UPDATE t_forward SET kinds='高抛,止损接回' WHERE date='2026-12-18'")
    nxt = m5 + _day("2026-12-21", [10.0] * 48, [1000] * 48)
    assert intraday._paused(nxt, "2026-12-21", "600519.SH") is True


def test_v4_swing_confirmed_turns():
    """确认拐头：从波段高点回落一个带宽 → 先卖；从之后的低点反弹一个带宽 → 接回并先买；14:50 还原；一天最多两次。"""
    up_ = [10.0 + 0.04 * k for k in range(10)]               # 09:35–10:20 涨到 10.36
    down_ = [10.36 - 0.05 * k for k in range(1, 9)]          # 回落到 9.96
    up2 = [9.96 + 0.05 * k for k in range(1, 9)]             # 反弹到 10.36
    cl = up_ + down_ + up2 + [10.36] * (48 - len(up_ + down_ + up2))
    m5 = _history() + _day("2026-12-15", [10.0] * 48, [1000] * 48) + _day("2026-12-18", cl, [1000] * 48)
    m5.sort(key=lambda b: b["dt"])
    h = intraday.hints(m5, day="2026-12-18", mode="v4")
    kinds = [x["kind"] for x in h["hints"]]
    # 开盘从低点涨一个带宽 = 底已确认 → 先买；冲高回落一个带宽 = 顶已确认 → 卖出还原并先卖；再反弹确认 → 接回；两次用完不再开
    assert kinds == ["先买（底已确认）", "卖出还原", "先卖（顶已确认）", "接回"], kinds
    assert h["hints"][1]["pnl"] > 0 and h["hints"][3]["pnl"] > 0
    assert [x["kind"] for x in intraday.hints(m5, day="2026-12-18", mode="v4", opts={"max_rounds": 1})["hints"]] == ["先买（底已确认）", "卖出还原"]


def test_talerts_scan_push_once_and_status(env, monkeypatch):
    """持仓做T提示：新提示推给持有人（数量按他的可做T股数），同一条只推一次，超过 15 分钟的旧提示不推；状态接口给每行用。"""
    import datetime as dt
    from app import auth, market, push, quotes, talerts
    auth.create_user("zhao", "赵", "admin", "Zhao12345", must_change=False)
    uid = db.q1("SELECT id FROM users WHERE username='zhao'")["id"]
    db.ex("INSERT INTO holding(user_id,symbol,shares) VALUES(?,?,?)", (uid, "600519.SH", 9000))
    m5 = _history() + _day("2026-12-15", [10.0] * 48, [1000] * 48) + _today_sell_then_back()
    m5.sort(key=lambda b: b["dt"])
    monkeypatch.setattr(intraday, "fetch", lambda s, f: m5)
    monkeypatch.setattr(quotes, "get", lambda syms: {})
    monkeypatch.setitem(intraday.LIVE, "opts", {"flip": False, "min_score": 4, "exit": "A"})       # 让假数据在 10:50 左右出一条
    monkeypatch.setattr(market, "is_trading_day", lambda d: True)
    monkeypatch.setattr(push, "route", lambda u: ("group", None))
    assert talerts.scan(now=dt.datetime(2026, 12, 18, 11, 0, 5)) == 0          # 推送开关默认关（2026-12-22 用户：不用推送）
    db.put_setting("push_switches", {"t_alert": True})
    sent = []
    monkeypatch.setattr(push, "send", lambda payloads, **k: sent.extend(payloads))
    first = intraday.hints(m5, day="2026-12-18", mode="v2", opts={"flip": False, "min_score": 4, "exit": "A"})["hints"][0]
    hh, mm = map(int, first["t"].split(":"))
    at = lambda m: dt.datetime(2026, 12, 18, hh, mm, 5) + dt.timedelta(minutes=m)      # noqa: E731
    monkeypatch.setattr(market, "now", lambda: at(1))
    n = talerts.scan(now=at(1))
    assert n >= 1 and sent and "3,000 股" in sent[0]["markdown"]["content"] and first["kind"] in sent[0]["markdown"]["content"]
    assert talerts.scan(now=at(2)) == 0                      # 同一条不再推
    db.ex("DELETE FROM t_alert"); sent.clear()
    monkeypatch.setattr(market, "now", lambda: at(40))
    talerts.scan(now=at(40))
    assert not [p for p in sent if first["t"] in p["markdown"]["content"].split("\n")[1]]     # 40 分钟前的旧提示只记不推
    st = talerts.status(["600519.SH"], now=at(1))
    assert st["600519.SH"]["hints"][0]["kind"] == first["kind"]


def test_v31_market_filter_and_switch_date(monkeypatch):
    """v3.1：顺势信号还要大盘同向、个股比大盘弱 / 强；2026-12-23 起生效；取不到大盘就不提示。"""
    assert intraday.live_for("2026-12-22")["key"] == "v3" and intraday.live_for("2026-12-23")["key"] == "v31"
    cl = [10.0 - 0.02 * k for k in range(13)] + [9.78, 9.80, 9.81, 9.80] + [9.78 - 0.009 * k for k in range(31)]
    vol = [5000] + [1500] * 12 + [500] * 4 + [1500] * 31
    m5 = _history() + _day("2026-12-15", [10.0] * 48, [1000] * 48) + _day("2026-12-18", cl, vol, [None] * 16 + [9.82])
    m5.sort(key=lambda b: b["dt"])
    base = {"flip": True, "min_score": 3}
    h0 = intraday.hints(m5, day="2026-12-18", mode="v2", opts=base)
    assert h0["hints"] and h0["hints"][0]["kind"] == "顺势先卖"
    t0 = h0["hints"][0]["t"]
    times = [b["dt"][11:16] for b in m5 if b["dt"].startswith("2026-12-18")]
    falling = {t: -0.001 * k for k, t in enumerate(times)}            # 大盘一路跌，跌得比个股少
    rising = {t: 0.001 * k for k, t in enumerate(times)}
    ok = intraday.hints(m5, day="2026-12-18", mode="v2", opts=dict(base, mkt=True), ctx={"prev_close": 10.0, "mkt": falling})
    assert ok["hints"] and ok["hints"][0]["t"] == t0 and "大盘也在跌" in ok["hints"][0]["reason"]
    assert intraday.hints(m5, day="2026-12-18", mode="v2", opts=dict(base, mkt=True), ctx={"prev_close": 10.0, "mkt": rising})["hints"] == []
    none = intraday.hints(m5, day="2026-12-18", mode="v2", opts=dict(base, mkt=True), ctx={"prev_close": 10.0})
    assert none["hints"] == [] and any("大盘" in b for b in none["blocks"])


def test_order_plan_same_day(env, monkeypatch):
    """日K做T下单清单：11:00 / 14:30 预信号当天就能做；消失、收盘确认 / 没确认、收盘才出的分开标；推送把可下单的放最前。"""
    import datetime as dt
    from app import db, market, orders, push
    monkeypatch.setattr(market, "today", lambda: dt.date(2026, 12, 21))
    D, A, B, C = "2026-12-21", "600519.SH", "000001.SZ", "300674.SZ"; syms = [A, B, C]
    row = lambda s, side, p: (D, s, "chan", side, "short", "open" if side == "sell" else "close", "" if side == "sell" else "tp", 50.0, p)      # noqa: E731
    run = lambda t, task="intraday": db.ex("INSERT INTO run(date, task, status, started) VALUES(?,?,'ok',?)", (D, task, f"{D}T{t}:01"))      # noqa: E731
    assert orders.plan(syms)["rows"] == []
    am = [row(A, "sell", 10.0), row(B, "buy", 5.0)]
    with db.tx() as c:
        orders.save(c, D, "11:00", am)
    run("11:00"); p = orders.plan(syms)
    assert p["today"] and p["ran"] == ["11:00"] and {x["symbol"]: x["state"] for x in p["rows"]} == {A: "live", B: "live"} and p["rows"][0]["slots"] == {"11:00": 10.0}
    pm = [row(A, "sell", 10.2)]
    with db.tx() as c:
        orders.save(c, D, "14:30", pm)
    run("14:30"); p = orders.plan(syms); assert {x["symbol"]: x["state"] for x in p["rows"]} == {A: "live", B: "gone"} and p["rows"][0]["slots"] == {"11:00": 10.0, "14:30": 10.2}
    ins = "INSERT OR REPLACE INTO signal(symbol,date,indicator,side,pair_no,direction,role,reason,score,close) VALUES(?,?,'chan',?,1,'short','open','',55,?)"
    db.ex(ins, (A, D, "sell", 10.3)); db.ex(ins, (C, D, "sell", 20.0)); run("15:31", "close")
    assert {x["symbol"]: x["state"] for x in orders.plan(syms)["rows"]} == {A: "confirmed", B: "unconfirmed", C: "late"}
    monkeypatch.setattr(market, "today", lambda: dt.date(2026, 12, 22))
    p = orders.plan(syms); assert p["date"] == D and not p["today"]
    monkeypatch.setattr(push, "_users", lambda: [{"id": 1, "username": "a", "display_name": "a"}]); monkeypatch.setattr(push, "_user_symbols", lambda u: syms)
    got = {}
    monkeypatch.setattr(push, "_assemble", lambda per, h, f, e: got.update(lines=per[0][1], head=h, foot=f) or ([1], []))
    push.build_intraday(D, {A: [{"indicator": "chan", "kind": "sell", "score": 50, "text": "重复的"}], C: [{"indicator": "chan", "kind": "buy", "score": -36, "text": "估 -36"}]}, "14:30", pm)
    assert len(got["lines"]) == 2 and "10.20" in got["lines"][0] and "接近" in got["lines"][1] and "95%" in got["foot"][0]


def test_order_history_and_ledger(env, monkeypatch):
    """同类信号历史 + 模拟记账：当天做（没确认次日还原、收盘才出的平仓次日平）对比次日做。"""
    from app import db, orders
    S = "600519.SH"; ds = ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"]; px = [(10, 10), (11, 11), (12, 12), (11, 10), (9, 9)]
    db.ex("DELETE FROM bars WHERE symbol=?", (S,))
    for d, (o, c) in zip(ds, px):
        db.ex("INSERT INTO bars(symbol,date,open,high,low,close,amount) VALUES(?,?,?,?,?,?,1)", (S, d, o, max(o, c), min(o, c), c))
        db.ex("INSERT INTO run(date, task, status, started) VALUES(?,'intraday','ok',?)", (d, d + "T14:30:01")); db.ex("INSERT INTO run(date, task, status, started) VALUES(?,'close','ok',?)", (d, d + "T15:31:01"))
        db.ex("INSERT INTO score(symbol,date,indicator,basis,score) VALUES(?,?,'chan','est',0)", (S, d))
    def e(d, side, role, p):
        with db.tx() as c:
            orders.save(c, d, "14:30", [(d, S, "chan", side, "short", role, "", 50, p)])
    sg = lambda d, side, role, n, no: db.ex("INSERT INTO signal(symbol,date,indicator,side,pair_no,direction,role,reason,score,close,next_open) VALUES(?,?,'chan',?,?,'short',?,'',50,10,?)", (S, d, side, n, role, no))      # noqa: E731
    e(ds[0], "sell", "open", 10.5)                              # 没确认 → 次日开盘 11 还原，亏
    e(ds[2], "sell", "open", 12.5); sg(ds[2], "sell", "open", 1, 11.0)      # 确认
    sg(ds[3], "buy", "close", 1, 9.0)                          # 盘中没有、收盘才出 → 次日开盘 9 平
    L = orders.ledger([S]); r = {x["d0"]: x for x in L["rounds"]}
    assert L["start"] == ds[0] and L["A"]["n"] == 2 and L["B"]["n"] == 1 and L["open"] == 0
    assert "没确认" in r[ds[0]]["why"] and abs(r[ds[0]]["ret"] - (1 - 11 / 10.5 - .0013)) < 1e-9 and abs(r[ds[2]]["ret"] - (1 - 9 / 12.5 - .0013)) < 1e-9
    assert abs(L["B"]["avg"] - (1 - 9 / 11 - .0013)) < 1e-9
    h = orders.history([S], pool=[])[(S, "short")]; assert h["n"] == h["win"] == 1 and abs(h["avg"] - L["B"]["avg"]) < 1e-9 and orders.history([S], pool=[])[(S, "long")]["n"] == 0
    e(ds[4], "sell", "open", 9.2); sg(ds[4], "sell", "open", 2, None); assert orders.ledger([S])["open"] == 1 and orders.ledger([S])["Ao"]["n"] == 1 and orders.round_now(S, 9) is None
    db.ex("DELETE FROM score WHERE symbol=? AND date<=?", (S, ds[3])); L = orders.ledger([S]); assert L["A"]["n"] == L["B"]["n"] == 0      # 当时没算过预信号的不算
