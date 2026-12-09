"""双涨停模拟账户（app/dbl.py）：连板 → 选股 → 观察 → 站回 5 日线当天买 → +8% 卖一半 → 前高卖完；止损和一字跌停顺延；选股不通过。"""
import pandas as pd
import pytest

from test_app import app_env, client  # noqa: F401

S, F = "600010.SH", "600011.SH"


def _setup(monkeypatch, tail):
    """前 260 天从 12 元慢慢跌到 8 元（低位），之后按 tail 走：[(open, high, low, close, vol)]。返回日期列表和起始下标。"""
    from app import db, dbl, market, quotes
    dbl.init()
    n0 = 262
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2025-01-02", periods=n0 + len(tail))]
    rows = []
    for i in range(n0):
        c = round(12 - 4 * i / (n0 - 1), 2)
        rows.append((days[i], c, c * 1.01, c * 0.99, c, 1e6))
    for k, (o, h, lo, c, v) in enumerate(tail):
        rows.append((days[n0 + k], o, h, lo, c, v))
    state = {"i": n0 - 1}

    def bars_upto():
        return rows[:state["i"] + 1]

    def put_bar(i):
        d, o, h, lo, c, v = rows[i]
        db.ex("INSERT OR REPLACE INTO q_bar(symbol,date,open,high,low,close,vol,amount,hfq) VALUES(?,?,?,?,?,?,?,?,?)",
              (S, d, o, h, lo, c, v, v * c, c))
    for i in range(n0):
        put_bar(i)
    monkeypatch.setattr(dbl, "universe", lambda: {S: "测试甲", F: "测试乙"})
    monkeypatch.setattr(dbl, "MIN_UNI", 1)
    monkeypatch.setattr(dbl, "_fetch", lambda syms, lmt: 0)
    monkeypatch.setattr(market, "is_trading_day", lambda d=None: True)
    idx = {d: k for k, d in enumerate(days)}
    monkeypatch.setattr(market, "prev_trading_day", lambda d: pd.Timestamp(days[idx[str(d)] - 1]).date())

    def qget(syms):
        i = state["i"]
        d, o, h, lo, c, v = rows[i]
        pc = rows[i - 1][4]
        out = {S: {"price": c, "prev_close": pc, "open": o, "high": h, "low": lo, "time": d + " 15:00:00", "halted": False,
                   "float_shares": 1e8, "mcap": 10.0},
               F: {"price": 10, "prev_close": 10, "time": d + " 15:00:00", "halted": False, "float_shares": 1e8, "mcap": 50.0}}
        return {s: out[s] for s in syms if s in out}
    monkeypatch.setattr(quotes, "get", qget)

    def step():
        state["i"] += 1
        put_bar(state["i"])
        return dbl.settle(days[state["i"]])
    return days, n0, step


def test_dbl_full_cycle(app_env, monkeypatch):  # noqa: F811
    from app import db, dbl
    # 起涨点 8.00；两个涨停 8.80、9.68；结束日 9.30（最高 9.90 = 前高）；回调到 8.10（≤ 8.12 进入买入区）；
    # 收盘 8.80 站回 5 日线 → 当天买；次日最高 9.60 ≥ 9.504 卖一半；再次日最高 10.0 ≥ 前高 9.90 卖完
    tail = [(8.0, 8.8, 7.95, 8.80, 3e6), (8.9, 9.68, 8.9, 9.68, 4e6), (9.7, 9.90, 9.20, 9.30, 6e6),
            (9.2, 9.25, 8.95, 9.00, 2e6), (9.0, 9.0, 8.55, 8.60, 2e6), (8.6, 8.62, 8.10, 8.15, 2e6),
            (8.2, 8.85, 8.15, 8.80, 3e6), (9.0, 9.60, 8.95, 9.50, 3e6), (9.6, 10.0, 9.55, 9.95, 3e6)]
    days, n0, step = _setup(monkeypatch, tail)
    r = step()                                                   # 第一个涨停
    assert r["ups"] == 1 and r["new"] == 0
    r = step()                                                   # 第二个涨停：开始跟踪
    assert r["new"] == 1 and db.q1("SELECT status FROM dbl_setup")["status"] == "boarding"
    r = step()                                                   # 连板结束：通过选股，进入观察
    st = db.q1("SELECT * FROM dbl_setup")
    assert r["watch_new"] == 1 and st["status"] == "watch" and abs(st["p0"] - 8.0) < 1e-9 and st["boards"] == 2
    assert st["to_max"] == pytest.approx(4.0) and st["pos250"] <= 0.30
    step(); step()
    r = step()                                                   # 回到 8.12 以内
    assert db.q1("SELECT near FROM dbl_setup")["near"] == 1 and r["bought"] == 0
    r = step()                                                   # 站回 5 日线：当天收盘买
    pos = db.q1("SELECT * FROM dbl_pos")
    assert r["bought"] == 1 and pos["buy_px"] == pytest.approx(8.80) and pos["hi"] == pytest.approx(9.90)
    assert pos["shares"] == int(20_000_000 * 0.10 / (8.80 * 1.0004) / 100) * 100
    step()                                                       # +8% 卖一半，剩下保本
    pos2 = db.q1("SELECT * FROM dbl_pos")
    assert pos2["t1"] == 1 and pos2["shares"] == pos["shares"] - int(pos["shares"] / 2 / 100) * 100
    sells = db.q("SELECT * FROM dbl_trade WHERE side='sell'")
    assert len(sells) == 1 and sells[0]["price"] == pytest.approx(8.80 * 1.08)
    step()                                                       # 碰到前高卖完
    assert db.q1("SELECT COUNT(*) n FROM dbl_pos")["n"] == 0
    last = db.q("SELECT * FROM dbl_trade WHERE side='sell' ORDER BY id")[-1]
    assert last["price"] == pytest.approx(9.90) and "前高" in last["reason"]
    v = dbl.view()
    assert v["account"]["ret"] > 0 and v["account"]["closed"] == 1 and v["account"]["wins"] == 1
    assert db.q1("SELECT status FROM dbl_setup")["status"] == "bought"
    assert dbl.settle(days[n0 + len(tail) - 1]).get("skipped")      # 同一天不重复结算


def test_dbl_stop_limit_down_and_reject(app_env, monkeypatch):  # noqa: F811
    from app import db, dbl
    # 买入后第二天一字跌停（卖不出，顺延），第三天开盘 7.60 卖出
    tail = [(8.0, 8.8, 7.95, 8.80, 3e6), (8.9, 9.68, 8.9, 9.68, 4e6), (9.7, 9.90, 9.20, 9.30, 6e6),
            (9.2, 9.25, 8.95, 9.00, 2e6), (9.0, 9.0, 8.55, 8.60, 2e6), (8.6, 8.62, 8.10, 8.15, 2e6),
            (8.2, 8.85, 8.15, 8.80, 3e6), (7.92, 7.92, 7.92, 7.92, 1e6), (7.60, 7.80, 7.50, 7.70, 3e6)]
    days, n0, step = _setup(monkeypatch, tail)
    for _ in range(7):
        step()
    assert db.q1("SELECT COUNT(*) n FROM dbl_pos")["n"] == 1
    step()                                                       # 一字跌停：顺延
    assert db.q1("SELECT pend FROM dbl_pos")["pend"] == 1
    step()
    assert db.q1("SELECT COUNT(*) n FROM dbl_pos")["n"] == 0
    t = db.q("SELECT * FROM dbl_trade WHERE side='sell'")[-1]
    assert t["price"] == pytest.approx(7.60) and "顺延" in t["reason"] and t["pnl"] < 0
    # 选股不通过：起涨价 > 30 元
    bs = [{"date": f"d{i}", "open": 40, "high": 40, "low": 40, "close": 40, "vol": 1e6, "hfq": 40} for i in range(260)]
    bs += [{"date": "x1", "open": 44, "high": 44, "low": 44, "close": 44, "vol": 1e6, "hfq": 44},
           {"date": "x2", "open": 48.4, "high": 48.4, "low": 48.4, "close": 48.4, "vol": 1e6, "hfq": 48.4},
           {"date": "x3", "open": 47, "high": 47, "low": 46, "close": 46, "vol": 1e6, "hfq": 46}]
    ok, f, why = dbl.evaluate({"d1": "x1"}, bs, {"float_shares": 1e8, "mcap": 50})
    assert not ok and "30 元" in why


def test_dbl_api(app_env, monkeypatch):  # noqa: F811
    c = client(app_env, "admin", "Admin1234")
    r = c.get("/api/dbl")
    assert r.status_code == 200 and r.json()["account"] is None and r.json()["params"]["stop"] == 0.08
    assert c.get("/dbl.html").status_code == 200
    c2 = client(app_env, "lisi", "Lisi12345")
    assert c2.get("/api/dbl").status_code == 403
