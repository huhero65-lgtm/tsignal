import json
"""BaoStock 5 分钟历史线：解析、存 parquet、中证 500 抽样、后台下载（假的 bs 模块，不联网）、用这份数据回测。"""
from app import bsdata, intraday


class _RS:
    def __init__(self, rows, code="0"):
        self.rows, self.error_code, self.error_msg, self.i = rows, code, "", -1

    def next(self):
        self.i += 1
        return self.i < len(self.rows)

    def get_row_data(self):
        return self.rows[self.i]


class _BS:
    def __init__(self, bars):
        self.bars, self.calls = bars, []

    def login(self):
        return _RS([])

    def logout(self):
        pass

    def query_zz500_stocks(self, date=""):
        return _RS([["2026-12-01", f"sz.{300000 + k:06d}", "x"] for k in range(10)])

    def query_history_k_data_plus(self, code, fields, start_date=None, end_date=None, frequency="d", adjustflag="3"):
        self.calls.append((code, frequency, adjustflag))
        return _RS(self.bars)


def _raw(day, closes, vols):
    out, t = [], []
    for start, end in (((9, 35), (11, 30)), ((13, 5), (15, 0))):
        h, m = start
        while (h, m) <= end:
            t.append(f"{h:02d}{m:02d}")
            m += 5
            if m >= 60:
                h, m = h + 1, m - 60
    prev = closes[0]
    for k, hm in enumerate(t):
        c = closes[min(k, len(closes) - 1)]
        out.append([day, day.replace("-", "") + hm + "00000", str(prev), str(max(prev, c) + 0.01), str(min(prev, c) - 0.01), str(c),
                    str(vols[min(k, len(vols) - 1)]), str(c * vols[min(k, len(vols) - 1)])])
        prev = c
    return out


def test_parse_and_codes():
    assert bsdata.code_of("600519.SH") == "sh.600519" and bsdata.symbol_of("sz.300386") == "300386.SZ"
    r = bsdata.parse_rows([["2026-12-18", "20261218093500000", "10", "10.2", "9.9", "10.1", "12300", "124230"], ["2026-12-18", "x", "", "", "", "", "", ""]])
    assert r == [{"dt": "2026-12-18 09:35", "open": 10.0, "high": 10.2, "low": 9.9, "close": 10.1, "vol": 12300.0, "amt": 124230.0}]


def test_download_backtest(env, monkeypatch):
    from app import store
    monkeypatch.setattr(store, "universe", lambda: ["600519.SH"])
    raw = []
    for d in ("2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"):
        raw += _raw(d, [10.0 + (0.2 if (k // 6) % 2 else -0.2) for k in range(48)], [1000] * 48)
    cl = [10.0] * 6 + [10.04, 10.08, 10.12, 10.16, 10.20, 10.25] + [10.28, 10.31, 10.33, 10.32] + [10.25, 10.18, 10.12, 10.08, 10.05] + [10.05] * 23
    raw += _raw("2026-12-18", cl, [5000] + [1000] * 5 + [1500] * 6 + [400] * 4 + [800] * 5 + [900] * 23)
    fake = _BS(raw)
    st = bsdata.download(days=30, extra=3, bs=fake, sleep=lambda s: None)
    assert st["done"] == 4 and not st["errors"] and fake.calls[0] == ("sh.600519", "5", "3") and len(bsdata.symbols()) == 4
    bars = intraday.stored("600519.SH", "b5")
    assert len(bars) == 5 * 48 and bars[0]["dt"] == "2026-12-14 09:35"
    days = intraday.split_days(bars)
    ctx = intraday.ctx_from_days(days, "2026-12-18")
    assert ctx["prev_close"] == days["2026-12-17"][-1]["close"] and ctx["avg_amt"] > 0
    res = intraday.backtest(["600519.SH"], variants=["v1", "v4_S1"], freq="b5")
    assert res["v1"]["summary"]["stock_days"] == 3 and "halves" in res["v1"]["summary"]
    bsdata.run_backtest(variants=["v1", "v4_S3"])
    out = bsdata.backtest_result()
    assert out["result"]["_meta"]["symbols"] == 4 and "v1" in out["result"] and out["state"]["msg"].startswith("完成")


def test_zero_price_rows_dropped_and_errors_kept(env, monkeypatch):
    r = bsdata.parse_rows([["2026-12-18", "20261218093500000", "0.0000", "0.0000", "0.0000", "0.0000", "0", "0"]])
    assert r == []
    import pandas as pd
    pd.DataFrame([{"dt": "2026-12-18 09:35", "open": 0.0, "high": 0.0, "low": 0.0, "close": 0.0, "vol": 0.0, "amt": 0.0}]).to_parquet(bsdata.folder() / "000001.SZ.parquet")
    assert bsdata.load("000001.SZ") == []
    # 单天出错不停：让 hints 抛错，回测照样跑完并记下错误
    raw = []
    for d in ("2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"):
        raw += _raw(d, [10.0] * 48, [1000] * 48)
    bsdata.save("600519.SH", bsdata.parse_rows(raw))
    monkeypatch.setattr(intraday, "hints", lambda *a, **k: 1 / 0)
    s = intraday.backtest(["600519.SH"], variants=["v1"], freq="b5")["v1"]["summary"]
    assert s["errors"] == 2 and "ZeroDivisionError" in s["error_samples"][0]


def test_holdings_backtest_endpoint(env):
    from fastapi.testclient import TestClient
    from app import auth, main
    auth.create_user("li", "李", "user", "Li123456x", must_change=False)
    c = TestClient(main.create_app())
    assert c.post("/api/auth/login", json={"username": "li", "password": "Li123456x"}).status_code == 200
    assert c.get("/api/holdings/backtest").json()["rows"] == []
    raw = []
    for d in ("2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"):
        raw += _raw(d, [10.0 + (0.2 if (k // 6) % 2 else -0.2) for k in range(48)], [1000] * 48)
    bsdata.save("600519.SH", bsdata.parse_rows(raw))
    bsdata.run_backtest(variants=["v1", "v2_F5"])
    rows = c.get("/api/holdings/backtest").json()["rows"]
    assert {r["key"] for r in rows} == {"v1", "v2_F5"} and [r for r in rows if r["live"]][0]["key"] == "v2_F5"


def test_tresearch_runs_on_b5(env, monkeypatch):
    """买卖点优化：候选点 + 大盘代理 + 组合模拟，前后半段分开统计。"""
    from app import tresearch
    for i, sym in enumerate(("600519.SH", "000001.SZ")):
        raw = []
        for d in ("2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"):
            raw += _raw(d, [10.0 + (0.2 if (k // 6) % 2 else -0.2) for k in range(48)], [1000] * 48)
        cl = [10.0 - 0.02 * k for k in range(13)] + [9.78, 9.80, 9.81, 9.80] + [9.78 - 0.009 * k for k in range(31)]
        raw += _raw("2026-12-18", cl, [5000] + [1500] * 12 + [500] * 4 + [1500] * 31)
        bsdata.save(sym, bsdata.parse_rows(raw))
    tresearch.run()
    out = tresearch.result()
    assert out["state"]["msg"].startswith("完成"), out["state"]
    r = out["result"]
    assert r["meta"]["symbols"] == 2 and r["meta"]["events"] >= 1 and len(r["rows"]) == len(tresearch.FILTERS) * len(tresearch.MODS) * len(tresearch.EXITS)
    ev = ("X", "d", 0, "10:00", "sell", 5, -1.5, 0.01, False, False, False, None, None, 0, 0)
    path = (array_f([10.0, 9.9, 9.8, 9.7]), array_f([10.0] * 4), ["10:00", "10:05", "10:10", "14:50"])
    assert abs(tresearch.pnl(ev, path, ("close", None)) - (10.0 / 9.7 - 1 - tresearch.COST)) < 1e-6
    assert abs(tresearch.pnl(ev, path, ("tp", 1.0)) - (10.0 / 9.9 - 1 - tresearch.COST)) < 1e-6


def array_f(xs):
    from array import array
    return array("f", xs)


def test_tresearch2_runs(env, monkeypatch):
    from app import store, tresearch
    monkeypatch.setattr(store, "universe", lambda: ["600519.SH"])
    for sym in ("600519.SH", "000001.SZ"):
        raw = []
        for d in ("2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"):
            raw += _raw(d, [10.0 + (0.2 if (k // 6) % 2 else -0.2) for k in range(48)], [1000] * 48)
        cl = [10.0 - 0.02 * k for k in range(13)] + [9.78, 9.80, 9.81, 9.80] + [9.78 - 0.009 * k for k in range(31)]
        raw += _raw("2026-12-18", cl, [5000] + [1500] * 12 + [500] * 4 + [1500] * 31)
        bsdata.save(sym, bsdata.parse_rows(raw))
    tresearch.run2()
    out = tresearch.result2()
    assert out["state"]["msg"] == "完成", out["state"]
    r = out["result"]
    assert "开盘区间突破（10:00 后，拿到尾盘）" in r["results"] and "600519.SH" in r["mine"] and r["meta"]["stock_days"] >= 1


def test_tmodel_features_and_train(env, monkeypatch):
    """评分模型：特征只用当时以前的数据、数量和名字对得上；小数据上能训练并出检验结果。"""
    import random
    from app import tmodel
    random.seed(1)
    days = [f"2026-11-{d:02d}" for d in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 16, 17, 18, 19, 20, 23, 24, 25, 26, 27)] + \
           [f"2026-12-{d:02d}" for d in (1, 2, 3, 4, 7, 8, 9, 10, 11, 14, 15, 16, 17, 18, 21, 22, 23, 24, 25, 28)]
    for sym in ("600519.SH", "000001.SZ", "300386.SZ"):
        raw, px = [], 10.0
        for d in days:
            cl = []
            for k in range(48):
                px *= 1 + random.gauss(0, 0.004)
                cl.append(round(px, 2))
            raw += _raw(d, cl, [random.randint(500, 3000) for _ in range(48)])
        bsdata.save(sym, bsdata.parse_rows(raw))
    rows = tmodel.day_features([b for b in intraday.stored("600519.SH", "b5") if b["dt"][:10] <= days[5]], days[5], {"prev_close": 10.0})
    assert rows and all(len(f) == len(tmodel.FEATURES) for _, _, _, f in rows)
    monkeypatch.setattr(tmodel, "H", 6)
    tmodel.run()
    out = tmodel.result()
    assert out["state"]["msg"] == "完成", out["state"]
    r = out["result"]
    assert r["meta"]["rows"] > 1000 and len(r["deciles_test"]) == 10 and "前后各 2%" in r["trades"]
    tmodel.run("v2")
    r2 = tmodel.result("v2")["result"]
    assert r2["meta"]["target"] == "excess" and "mkt" not in r2["meta"]["features"] and r2.get("ic_test_excess")
    assert len(r2["pred_quantiles"]) == 101
    # 实时打分：用存下来的模型给最后一天打分、出参考价
    from app import tscore
    monkeypatch.setattr(intraday, "market_series", lambda day: {})
    m5 = intraday.stored("600519.SH", "b5")
    v = tscore.live("600519.SH", m5=m5, closed_until="")
    assert v["ok"] and v["series"] and -100 <= v["latest"]["score"] <= 100 and v["refs"]["high_sell"] > v["refs"]["vwap10"] > v["refs"]["low_buy"]
    assert v["refs"]["fixed"]


def test_tresearch3_macd(env):
    import random
    from app import tresearch
    random.seed(2)
    days = [f"2026-11-{d:02d}" for d in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 16, 17)]
    for sym in ("600519.SH",):
        raw, px = [], 10.0
        for d in days:
            cl = []
            for k in range(48):
                px *= 1 + random.gauss(0, 0.004)
                cl.append(round(px, 2))
            raw += _raw(d, cl, [1000] * 48)
        bsdata.save(sym, bsdata.parse_rows(raw))
    tresearch.run3()
    out = tresearch.result3()
    assert out["state"]["msg"] == "完成", out["state"]
    r = out["result"]
    assert "+ 30 分钟定方向" in r["results"] and r["lag"]["n"] > 0 and r["lag"]["dead_from_high_avg"] >= 0


def test_tresearch4_lines(env):
    import random
    from app import tresearch
    random.seed(3)
    days = [f"2026-11-{d:02d}" for d in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 16, 17, 18, 19, 20, 23)]
    for sym in ("600519.SH", "000001.SZ"):
        raw, px = [], 10.0
        for d in days:
            cl = []
            for k in range(48):
                px *= 1 + random.gauss(0, 0.005)
                cl.append(round(px, 2))
            raw += _raw(d, cl, [random.randint(500, 3000) for _ in range(48)])
        bsdata.save(sym, bsdata.parse_rows(raw))
    tresearch.run4()
    out = tresearch.result4()
    assert out["state"]["msg"] == "完成", out["state"]
    r = out["result"]
    assert r["amp_model"]["train"]["n"] > 0 and "base" in r["touch"] and r["touch"]["base"]["groups"]


def test_tresearch5_chan_on_5min(env):
    import random
    from app import tresearch
    random.seed(4)
    days = [f"2026-11-{d:02d}" for d in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 16, 17, 18, 19, 20, 23)]
    raw, px = [], 10.0
    for d in days:
        cl = []
        for k in range(48):
            px *= 1 + random.gauss(0, 0.005)
            cl.append(round(px, 2))
        raw += _raw(d, cl, [random.randint(500, 3000) for _ in range(48)])
    bsdata.save("600519.SH", bsdata.parse_rows(raw))
    tresearch.run5()
    out = tresearch.result5()
    assert out["state"]["msg"] == "完成", out["state"]
    assert "缠论分 · 逆着做（顶卖底买）" in out["result"]["results"]
    assert "区间套 · 日线底部区域 + 5 分钟底分型先买后卖" in out["result"]["results"]


def test_tscore_predicted_amp_and_touch_note():
    from app import tscore
    bars = [{"dt": f"2026-12-22 {9 + (35 + 5 * k) // 60:02d}:{(35 + 5 * k) % 60:02d}", "open": 10, "high": 10.3, "low": 9.9, "close": 10.1, "vol": 1000} for k in range(6)]
    a, adj = tscore.predicted_amp(bars, 0.04, 10.0, 1e6, [0.0, 1.0, 0.0, 0.0])
    assert adj and abs(a - (10.3 / 9.9 - 1)) < 1e-9          # 系数 b=1 时预计振幅 = 头 30 分钟振幅
    assert tscore.predicted_amp(bars[:3], 0.04, 10.0, 1e6, [0, 1, 0, 0]) == (0.04, False)
    assert tscore.touch_note("hi", 0.3, 0.6)[0] == "good"
    assert tscore.touch_note("hi", 0.3, 2.0)[:2] == ("bad", "放量冲线")
    assert tscore.touch_note("hi", 0.7, 0.6)[:2] == ("bad", "猛冲到线")
    assert tscore.touch_note("lo", -0.7, 0.5)[0] == "bad"
    assert tscore.touch_note("lo", -0.3, 2.0)[0] == "mid"


def test_tresearch6_fixed_lines(env):
    import random
    from app import tresearch
    random.seed(6)
    days = [f"2026-11-{d:02d}" for d in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 16, 17, 18, 19, 20, 23)]
    raw, px = [], 10.0
    for d in days:
        cl = []
        for k in range(48):
            px *= 1 + random.gauss(0, 0.006)
            cl.append(round(px, 2))
        raw += _raw(d, cl, [random.randint(500, 3000) for _ in range(48)])
    bsdata.save("600519.SH", bsdata.parse_rows(raw))
    tresearch.run6()
    out = tresearch.result6()
    assert out["state"]["msg"] == "完成", out["state"]
    assert len(out["result"]["results"]) == 5
    assert "groups" in out["result"]


def test_tresearch7_vp_on_5min(env):
    import datetime as _dt
    import random
    from app import tresearch7
    random.seed(7)
    d0, days = _dt.date(2026, 6, 1), []
    while len(days) < 60:
        if d0.weekday() < 5:
            days.append(d0.isoformat())
        d0 += _dt.timedelta(days=1)
    for sym in ("600519.SH", "000001.SZ"):
        raw, px = [], 10.0
        for d in days:
            cl = []
            for k in range(48):
                px *= 1 + random.gauss(0, 0.004)
                cl.append(round(px, 2))
            raw += _raw(d, cl, [random.randint(500, 3000) for _ in range(48)])
        bsdata.save(sym, bsdata.parse_rows(raw))
    tresearch7.run()
    out = tresearch7.status()
    assert out["state"]["msg"] == "完成", out["state"]
    names = [r["name"] for r in out["result"]["results"]]
    assert any(n.startswith("A ") for n in names) and any(n.startswith("B ") for n in names)
    assert "NaN" not in json.dumps(out["result"])


def test_vp5_compute_on_m5():
    import random
    from app import vp5
    random.seed(5)
    m5, px = [], 20.0
    for d in ("2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23"):
        for k in range(48):
            mm = 9 * 60 + 35 + 5 * k + (90 if k >= 24 else 0)
            o = px; px *= 1 + random.gauss(0, 0.006)
            m5.append({"dt": f"{d} {mm // 60:02d}:{mm % 60:02d}", "open": o, "high": max(o, px) * 1.002, "low": min(o, px) * 0.998,
                       "close": px, "vol": random.randint(1000, 9000)})
    v = vp5.compute("600519.SH", m5=m5, closed_until="")
    assert v["ok"] and v["day"] == "2026-12-23" and len(v["series"]) > 40
    assert sorted({x["d"] for x in v["series"]}) == ["2026-12-21", "2026-12-22", "2026-12-23"]      # 最近 3 天
    assert v["thresholds"] == [88, -60] and v["rounds"] <= 2
    for p in v["pairs"]:
        assert p["t1"] > p["t0"] and p["d"] in ("2026-12-21", "2026-12-22", "2026-12-23")
    # 只用走完的K线
    v2 = vp5.compute("600519.SH", m5=m5, closed_until="10:30")
    assert all(x["t"] <= "10:30" for x in v2["series"] if x["d"] == "2026-12-23")


def test_tresearch8_day_direction(env):
    import datetime as _dt
    import random
    from app import tresearch8
    random.seed(8)
    d0, days = _dt.date(2026, 3, 2), []
    while len(days) < 100:
        if d0.weekday() < 5:
            days.append(d0.isoformat())
        d0 += _dt.timedelta(days=1)
    for sym in ("600519.SH", "000001.SZ", "300750.SZ"):
        raw, px = [], 10.0
        for d in days:
            cl = []
            for k in range(48):
                px *= 1 + random.gauss(0, 0.004)
                cl.append(round(px, 2))
            raw += _raw(d, cl, [random.randint(500, 3000) for _ in range(48)])
        bsdata.save(sym, bsdata.parse_rows(raw))
    tresearch8.run()
    out = tresearch8.status()
    assert out["state"]["msg"] == "完成", out["state"]
    r = out["result"]
    assert {x["dec"] for x in r["results"]} == {"10:00", "10:30"} and "passed" in r["meta"]
    assert "NaN" not in json.dumps(r)


def test_b5hist_probe_and_download(env, monkeypatch):
    from app import b5hist, config
    monkeypatch.setenv("TSIGNAL_TODAY", "2026-12-23")
    config.reload()

    class BSRange(_BS):
        def query_history_k_data_plus(self, code, fields, start_date=None, end_date=None, frequency="d", adjustflag="3"):
            self.calls.append((code, start_date, end_date))
            return _RS([r for r in self.bars if start_date <= r[0] <= end_date])

    raw = []
    for d in ("2025-12-29", "2025-12-30", "2025-12-31", "2026-01-05", "2026-01-06", "2026-07-06"):
        raw += _raw(d, [10.0 + 0.01 * k for k in range(48)], [1000] * 48)
    bsdata.save("600519.SH", bsdata.parse_rows(raw[:48]))          # 研究用的股票列表来自 data/b5
    fake = BSRange(raw)
    pr = b5hist.probe(bs=fake)
    assert pr["ok"] and pr["earliest"] == "2026-01" and pr["disk_free_gb"] > 0
    b5hist.download("2025-12-29", bs=fake, sleep=lambda s: None)
    st = b5hist.status()
    assert not st["running"] and st["done"] == 1 and st["files"] == 1 and not st["errors"], st
    rows = bsdata.load("600519.SH", "b5h")
    assert len(rows) == 6 * 48 and rows[0]["dt"].startswith("2025-12-29")          # 跨年分段取、不重复
    assert len({r["dt"] for r in rows}) == len(rows)
    b5hist.download("2025-12-29", bs=fake, sleep=lambda s: None)          # 已经覆盖：跳过
    assert b5hist.status()["skipped"] == 1


def test_multi_year_research(env):
    import datetime as _dt
    import random
    from app import tresearch7, tresearch8
    random.seed(9)
    d0, days = _dt.date(2025, 3, 3), []
    while len(days) < 330:
        if d0.weekday() < 5:
            days.append(d0.isoformat())
        d0 += _dt.timedelta(days=1)
    for sym in ("600519.SH", "000001.SZ"):
        raw, px = [], 10.0
        for d in days:
            cl = []
            for k in range(48):
                px *= 1 + random.gauss(0, 0.004)
                cl.append(round(px, 2))
            raw += _raw(d, cl, [random.randint(500, 3000) for _ in range(48)])
        rows = bsdata.parse_rows(raw)
        bsdata.save(sym, rows[:2000])                 # 研究股票列表来自 data/b5
        bsdata.save(sym, rows, "b5h")
    tresearch7.run_multi("b5h")
    out = tresearch7.status("b5h")
    assert out["state"]["msg"] == "完成", out["state"]
    assert out["result"]["meta"]["split"] == days[-242] and len(out["result"]["results"]) == 4
    tresearch8.SRC = "b5h"
    tresearch8.run()
    r8 = tresearch8.status("b5h")
    assert r8["state"]["msg"] == "完成", r8["state"]
    assert r8["result"]["meta"]["split"] == days[-242]
    tresearch8.SRC = "b5"


def test_b5hist_relogin_after_network_error(env, monkeypatch):
    from app import b5hist, config
    monkeypatch.setenv("TSIGNAL_TODAY", "2026-01-10")
    config.reload()

    class Flaky(_BS):
        logins = 0
        fails = 2

        def login(self):
            Flaky.logins += 1
            return _RS([])

        def query_history_k_data_plus(self, code, fields, start_date=None, end_date=None, frequency="d", adjustflag="3"):
            if Flaky.fails > 0:
                Flaky.fails -= 1
                r = _RS([]); r.error_code, r.error_msg = "10002007", "网络接收错误。"
                return r
            return _RS([x for x in self.bars if start_date <= x[0] <= end_date])

    raw = _raw("2026-01-05", [10.0] * 48, [1000] * 48)
    bsdata.save("600519.SH", bsdata.parse_rows(raw))
    b5hist.download("2026-01-01", bs=Flaky(raw), sleep=lambda s: None)
    st = b5hist.status()
    assert not st["errors"] and st["files"] == 1 and Flaky.logins >= 3, st


def test_tresearch9_divergence_scan():
    """人工做一天：10:00 前冲高（DIF 大），10:40 再创一点新高但很慢（DIF 小）→ 顶背离；之后回落死叉。"""
    from app import intraday, tresearch9
    cl = [10 + 0.06 * k for k in range(8)] + [10.42 - 0.03 * k for k in range(6)] + [10.27 + 0.02 * k for k in range(9)] + \
         [10.43 - 0.03 * k for k in range(25)]
    n = len(cl)
    times = []
    for start, end in (((9, 35), (11, 30)), ((13, 5), (15, 0))):
        hh, mm = start
        while (hh, mm) <= end:
            times.append(f"{hh:02d}:{mm:02d}")
            mm += 5
            if mm >= 60:
                hh, mm = hh + 1, mm - 60
    times = times[:n]
    import numpy as np
    pre = [10.0] * 60
    c = np.array(pre + cl); o = np.r_[c[0], c[:-1]]; h = np.maximum(o, c) + 0.005; l = np.minimum(o, c) - 0.005
    a, b, _ = intraday.macd(list(c))
    ids = list(range(60, 60 + n))
    hits = tresearch9.scan_day(o, h, l, c, np.array(a), np.array(b), ids, times, 0.02, 2, 3, 6, 12)
    assert "V1" in hits and "V2" in hits and hits["V2"] > hits["V1"] - 1


def test_tresearch9_run_b5(env):
    import datetime as _dt
    import random
    from app import tresearch9
    random.seed(19)
    d0, days = _dt.date(2026, 6, 1), []
    while len(days) < 40:
        if d0.weekday() < 5:
            days.append(d0.isoformat())
        d0 += _dt.timedelta(days=1)
    raw, px = [], 10.0
    for d in days:
        cl = []
        for k in range(48):
            px *= 1 + random.gauss(0, 0.005)
            cl.append(round(px, 2))
        raw += _raw(d, cl, [random.randint(500, 3000) for _ in range(48)])
    bsdata.save("600519.SH", bsdata.parse_rows(raw))
    tresearch9.SRC = "b5"
    tresearch9.run()
    out = tresearch9.status("b5")
    assert out["state"]["msg"] == "完成", out["state"]
    assert set(out["result"]["results"]) == {"V0", "V1", "V2", "V3", "B1", "O1", "O2", "K1", "K2"} and "NaN" not in json.dumps(out["result"])
    tresearch9.SRC = "b5h"


def test_topdiv_compute_m5():
    from app import topdiv
    times = []
    for start, end in (((9, 35), (11, 30)), ((13, 5), (15, 0))):
        hh, mm = start
        while (hh, mm) <= end:
            times.append(f"{hh:02d}:{mm:02d}")
            mm += 5
            if mm >= 60:
                hh, mm = hh + 1, mm - 60
    m5 = []
    for d in ("2026-12-17", "2026-12-18", "2026-12-21", "2026-12-22"):
        for k, t in enumerate(times):
            p = 10 + 0.02 * ((k % 6) - 3)
            m5.append({"dt": f"{d} {t}", "open": p, "high": p + 0.01, "low": p - 0.01, "close": p, "vol": 1000})
    cl = [10 + 0.06 * k for k in range(8)] + [10.42 - 0.03 * k for k in range(6)] + [10.27 + 0.02 * k for k in range(9)] + \
         [10.43 - 0.03 * k for k in range(25)]
    prev = 10.0
    for k, t in enumerate(times):
        c = cl[k] if k < len(cl) else cl[-1]
        m5.append({"dt": f"2026-12-23 {t}", "open": prev, "high": max(prev, c) + 0.005, "low": min(prev, c) - 0.005, "close": c,
                   "vol": 3000 if k < 8 else 1000})
        prev = c
    r = topdiv.compute("600519.SH", "m5", m5=m5, closed_until="")
    ev = [e for e in r["events"] if e["d"] == "2026-12-23"]
    assert r["ok"] and {e["var"] for e in ev} >= {"V0", "V2"}, r
    e0 = [e for e in ev if e["var"] == "V0"][0]
    assert e0["dif_ratio"] < 0.9 and e0["p2"]["price"] >= e0["p1"]["price"] * 0.999 and e0["vol_ratio"] < 1
    inv = [{**b, "open": 100 / b["open"], "high": 100 / b["low"], "low": 100 / b["high"], "close": 100 / b["close"]} for b in m5]
    bt = [e for e in topdiv.compute("600519.SH", "m5", m5=inv, closed_until="")["events"] if e["side"] == "bottom" and e["d"] == "2026-12-23"]
    assert {e["var"] for e in bt} >= {"V0"} and bt[0]["p1"]["dif"] < 0      # 倒过来就是底背离
    assert topdiv.compute("600519.SH", "m30")["ok"] is False


def test_tresearch10_no_lookahead_and_run(env):
    import datetime as _dt
    import numpy as np
    from app import tresearch10 as T
    rng = np.random.default_rng(3)
    d0, days = _dt.date(2023, 7, 3), []
    while len(days) < 480:
        if d0.weekday() < 5:
            days.append(d0.isoformat())
        d0 += _dt.timedelta(days=1)
    for sym in ("600519.SH", "000001.SZ", "300750.SZ"):
        rows, px = [], 20.0
        for d in days:
            for t in T.SLOTS:
                o = px; px = px * (1 + rng.normal(0, 0.003))
                rows.append({"dt": f"{d} {t}", "open": o, "high": max(o, px) * 1.001, "low": min(o, px) * 0.999, "close": px, "vol": float(rng.integers(500, 5000))})
        bsdata.save(sym, rows, "b5h")
    T.run()
    r = T.status()
    assert r["state"]["msg"] == "完成", r["state"]
    for k in ("top", "bottom"):
        s = r["result"][k]["rules"]["touch E1"]["train"]
        assert s["n"] > 100 and abs(s["edge"]) < 0.003          # 随机游走：没有优势
    # 特征不偷看：截掉后面的K线，已有的不变
    b = bsdata.load("600519.SH", "b5h")[:48 * 12]
    o, h, l, c, v = (np.array([x[k] for x in b], float) for k in ("open", "high", "low", "close", "vol"))
    slot = np.tile(np.arange(48), 12)

    def go(n):
        nd = -(-n // 48); d0 = np.array([48 * k for k in range(nd)] + [n])
        dif = T._ema(c[:n], 12) - T._ema(c[:n], 26); K, D = T._kd(h[:n], l[:n], c[:n])
        return T._scan(o[:n], h[:n], l[:n], c[:n], v[:n], slot[:n], d0, np.full(nd, .01), nd, dif, T._ema(dif, 9), K, D, np.full(nd, 20.), np.zeros(nd))
    F, G = go(576)
    for n in (500, 520, 541):
        f, g = go(n)
        assert np.array_equal(F[:n], f, equal_nan=True) and np.array_equal(G[:n], g)


def test_tresearch11_no_edge_and_no_lookahead():
    """看大盘做T：随机游走上扣成本不该赚钱；进场只用当时及以前的大盘。"""
    import numpy as np
    from app import tresearch11 as t11
    from app.tresearch10 import SLOTS
    rng = np.random.default_rng(3); days = [f"{y}-{m:02d}-{d:02d}" for y in (2022, 2024, 2025) for m in range(1, 13) for d in range(1, 21)]
    mk = rng.normal(0, .0012, (len(days), 48))
    def load(sym):
        r = np.random.default_rng(int(sym)); p = 20.0; out = []
        for i, d in enumerate(days):
            for k, t in enumerate(SLOTS):
                o = p; p = o * (1 + mk[i, k] + r.normal(0, .002)); out.append({"dt": f"{d} {t}:00", "open": o, "high": max(o, p) * 1.0005, "low": min(o, p) * .9995, "close": p})
        return out
    res = t11.study(*t11.panel([str(i) for i in range(31)], load))
    assert set(res["best"]) == {"先卖", "先买"}
    for b in res["best"].values():
        assert not b["pass"] and abs(b["test"]["gross"]) < .003
    m = np.cumsum(mk[0]) * 3
    for rn, x in t11.SELL + t11.BUY:
        s = t11.entry(m, rn, x)
        if s >= 0:
            z = m.copy(); z[s + 1:] = 9
            assert t11.entry(z, rn, x) == s


def test_tresearch12_live_matches_study_and_no_edge(tmp_path, monkeypatch):
    """大盘转弱 + 顶部模型：特征不看后面；随机游走不达标；模拟跟踪算出来的和回测同一套。"""
    import numpy as np
    from app import tresearch12 as t12
    from app.tresearch10 import SLOTS
    rng = np.random.default_rng(4); days = [f"{y}-{m:02d}-{d:02d}" for y in (2022, 2024, 2025) for m in range(1, 13) for d in range(1, 13)]
    mk = rng.normal(0, .0012, (len(days), 48))
    def load(sym):
        r = np.random.default_rng(int(sym)); p = 20.0; out = []
        for i, d in enumerate(days):
            for k, t in enumerate(SLOTS):
                o = p; p = o * (1 + mk[i, k] + r.normal(0, .002))
                out.append({"dt": f"{d} {t}:00", "open": o, "high": max(o, p) * 1.0005, "low": min(o, p) * .9995, "close": p, "vol": 1000 + r.integers(500)})
        return out
    res, bst = t12.study([str(i) for i in range(31)], load, None, params={"min_data_in_leaf": 200})
    assert res["best"]["model"] == "B" and not res["best"]["pass"]
    for d in range(3):
        m = np.cumsum(mk[d]); g, f = t12.market_day(m); g2, f2 = t12.market_day(np.where(np.arange(48) <= 20, m, np.nan))
        assert (g[:21] == g2[:21]).all() and np.allclose(f[:21], f2[:21], equal_nan=True) and not g2[21:].any()
    b = load("1"); x = t12.prep(b); y = t12.prep(b[:48 * 30 + 25])
    F = t12.features(x, np.zeros(len(b)))[:48 * 30 + 25]; F2 = t12.features(y, np.zeros(48 * 30 + 25))
    assert np.allclose(F, F2, equal_nan=True)
    m = {t: float(v) for t, v in zip(SLOTS, np.linspace(.01, -.02, 48))}
    s = t12.signal(b[:48 * 9], days[8], m, {"model": "B", "th": -9, "gate": "any"}, bst)
    assert s and "09:45" <= s["t"] <= "14:00" and abs(s["ret"]) < .1


def test_tresearch13_scores_match_and_random_no_edge():
    """缠论下单时间：估算分用完整K线算 = 线上缠论分；回放和线上 replay 一致；随机游走上不达标。"""
    import numpy as np
    import pandas as pd
    import indicators as ind
    from app import params, signals, tresearch13 as t13
    from app.tresearch10 import SLOTS
    days = [str(d.date()) for d in pd.bdate_range("2021-06-01", "2026-06-30")]
    def make(seed):
        r = np.random.default_rng(seed); e = r.normal(0, .003, (len(days), 48)); lp = np.cumsum(e.ravel()).reshape(e.shape)
        c = 20 * np.exp(lp); o = np.r_[20.0, c.ravel()[:-1]].reshape(e.shape); h = np.maximum(o, c) * 1.0005; l = np.minimum(o, c) * .9995
        bars = [{"dt": f"{d} {t}:00", "open": o[i, k], "high": h[i, k], "low": l[i, k], "close": c[i, k], "vol": 1000} for i, d in enumerate(days) for k, t in enumerate(SLOTS)]
        return pd.DataFrame({"date": days, "open": o[:, 0], "high": h.max(1), "low": l.min(1), "close": c[:, -1], "amount": 1e8}), bars
    items = [(str(i), *make(i), i % 2 == 0) for i in range(8)]
    g = ind.compute_all(items[0][1]); h, l, c, a = (g[k].to_numpy(float) for k in ("high", "low", "close", "atr"))
    s, ea = t13.est_scores(h, l, c, a, h, l, c)
    assert np.allclose(s[62:], g["score_chan"].to_numpy()[62:]) and np.allclose(ea[62:], a[62:])
    o = g["open"].to_numpy(float); Q = params.BASE; sell, bot = Q["thresholds"]["chan"]
    P = {**Q}
    ev, _ = signals.replay(days, o, c, a, g["score_chan"].to_numpy(float), "x_chan", lambda d: {**P, "thresholds": {"x_chan": [sell, bot]}}, 80)
    x = t13.pairs(c, g["score_chan"].to_numpy(float), a, np.r_[o[1:], np.nan], 80, float(sell), float(bot), float(Q["tp_atr"]), float(Q["sl_atr"]), int(Q["max_days"]))
    assert [e.idx for e in ev if e.role == "open"][:len(x[0])] == x[0].tolist() and [e.idx for e in ev if e.role == "close"][:len(x[1])] == x[1].tolist()
    res = t13.study(items)
    assert res["meta"]["events"] > 100 and abs(res["next_day"]["10:00 价"]["train"]["mean"]) < .003
    assert not res.get("best", {}).get("pass")


def test_tresearch14_no_lookahead_and_random_no_edge():
    """四大战法：标记不看后面；每条都会出现；随机游走上不达标。"""
    import numpy as np
    import pandas as pd
    from app import tresearch14 as t14
    from app.tresearch10 import SLOTS
    days = [str(d.date()) for y in ("2022", "2024", "2025") for d in pd.bdate_range(f"{y}-01-01", f"{y}-12-31")[:200]]
    def load(sym):
        r = np.random.default_rng(int(sym)); p = 20.0; out = []
        for d in days:
            for t in SLOTS:
                o = p; p = o * (1 + r.normal(0, .004)); out.append({"dt": f"{d} {t}:00", "open": o, "high": max(o, p) * (1 + abs(r.normal(0, .001))), "low": min(o, p) * (1 - abs(r.normal(0, .001))), "close": p, "vol": 1000 * r.uniform(.3, 2)})
        return out
    b = load("1"); n = 48 * 60 + 30
    for side in (-1, 1):
        G, G2 = t14.marks(t14.prep(b), side), t14.marks(t14.prep(b[:n]), side)
        assert (G[:n] == G2).all() and np.delete(G[:, :12], 1, 1).any(0).all()      # 震荡市偏离很少见，随机数据里不一定有
    res = t14.study([str(i) for i in range(20)], load)
    for k in ("先卖", "先买"):
        assert not res[k]["best"]["pass"] and abs(res[k]["rules"]["rsi E3"]["train"]["edge"]) < .003 and abs(res[k]["rules"]["dev E4"]["train"]["edge"]) < .003


def test_tresearch15_no_lookahead_and_random_no_edge():
    """Gemini 三套：信号不看后面；随机游走上扣成本后不赚。"""
    import numpy as np
    import pandas as pd
    from app import tresearch15 as t15
    from app.tresearch10 import SLOTS
    days = [str(d.date()) for y in ("2022", "2024", "2025") for d in pd.bdate_range(f"{y}-01-01", f"{y}-12-31")[:200]]
    def load(sym):
        r = np.random.default_rng(int(sym)); p = 20.0; out = []
        for d in days:
            for t in SLOTS:
                o = p; p = o * (1 + r.normal(0, .0065)); out.append({"dt": f"{d} {t}:00", "open": o, "high": max(o, p) * (1 + abs(r.normal(0, .001))), "low": min(o, p) * (1 - abs(r.normal(0, .001))), "close": p, "vol": 1000 * r.uniform(.3, 2)})
        return out
    res = t15.study([str(i) for i in range(30)], load)
    for k, v in res["rules"].items():
        assert v["all"]["n"] >= 30 and not v["pass"] and abs(v["all"]["gross"]) < 4 * .03 / v["all"]["n"] ** .5 + .001, (k, v["all"])
    r = np.random.default_rng(1); seen = 0
    for _ in range(3000):
        c = 20 * np.exp(np.cumsum(r.normal(0, .0065, 48))); o = np.r_[20, c[:-1]]; h = np.maximum(o, c) * 1.001; l = np.minimum(o, c) * .999; v = r.uniform(300, 2000, 48); hh = np.cumsum(r.normal(0, 1, 48))
        s, _, _ = t15.day_run(o, h, l, c, v, hh, 20.0, 19.0, np.zeros(48))
        for j in range(6):
            if s[j] >= 0 and s[j] < 45:
                k = s[j] + 2; f = lambda x: np.r_[x[:k], x[k:][::-1] * 1.05]      # noqa: E731
                s2, _, _ = t15.day_run(f(o), f(h), f(l), f(c), f(v), f(hh), 20.0, 19.0, np.zeros(48))
                if j < 4:
                    assert s2[j] == s[j]; seen += 1
    assert seen > 100


def test_tresearch16_finds_planted_overnight_drop():
    """隔夜规律：造一段每晚跌 0.5% 的行情，应当挑出“隔夜先卖”；没有规律时不达标。"""
    import numpy as np
    import pandas as pd
    from app import tresearch16 as t16
    from app.tresearch10 import SLOTS
    days = [str(d.date()) for y in ("2022", "2024", "2025") for d in pd.bdate_range(f"{y}-01-01", f"{y}-12-31")[:200]]
    def loader(drop):
        def load(sym):
            r = np.random.default_rng(int(sym)); p = 20.0; out = []
            for d in days:
                p *= 1 - drop + r.normal(0, .004)
                for t in SLOTS:
                    o = p; p = o * (1 + r.normal(drop / 48, .002)); out.append({"dt": f"{d} {t}:00", "open": o, "high": max(o, p) * 1.0005, "low": min(o, p) * .9995, "close": p, "vol": 1000})
            return out
        return load
    a = t16.study([str(i) for i in range(30)], loader(.005)); b = t16.study([str(i) for i in range(30)], loader(0))
    assert a["best"]["name"].startswith(("隔夜 14:50→次日开盘 · 先卖", "9:35→14:50 · 先买")) and a["best"]["pass"] and not b["best"]["pass"]
    assert abs(a["rules"]["隔夜 14:50→次日开盘 · 先卖 · 全部"]["test"]["gross"] - .005) < .001
