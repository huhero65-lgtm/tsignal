"""接口与任务：登录、多用户隔离、自选、收盘任务推送、盘中预警。"""
import json

import pandas as pd
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def app_env(env):
    from app import auth, main
    auth.create_user("admin", "张三", "admin", "Admin1234", wecom_at="ZhangSan", must_change=False)
    auth.create_user("lisi", "李四", "user", "Lisi12345", wecom_at="13900000000", must_change=False)
    app = main.create_app()
    env["app"] = app
    return env


def client(app_env, user, pw):
    c = TestClient(app_env["app"])
    r = c.post("/api/auth/login", json={"username": user, "password": pw})
    assert r.status_code == 200, r.text
    return c


def test_login_lockout_and_pages(app_env):
    c = TestClient(app_env["app"])
    assert c.get("/index.html", follow_redirects=False).status_code == 302
    assert c.get("/login.html").status_code == 200
    for i in range(4):
        r = c.post("/api/auth/login", json={"username": "lisi", "password": "wrong"})
        assert r.status_code == 401 and "还可以再试" in r.json()["detail"]
    r = c.post("/api/auth/login", json={"username": "lisi", "password": "wrong"})
    assert "分钟后再试" in r.json()["detail"]
    r = c.post("/api/auth/login", json={"username": "lisi", "password": "Lisi12345"})
    assert r.status_code == 401        # 锁定期内正确密码也不行
    assert c.get("/api/watchlist").status_code == 401


def test_multi_user_watchlists_and_isolation(app_env):
    a = client(app_env, "admin", "Admin1234")
    b = client(app_env, "lisi", "Lisi12345")
    r = a.post("/api/watchlist", json={"code": "600519", "group": "白酒"})
    assert r.status_code == 200, r.text
    assert a.post("/api/watchlist", json={"code": "600519"}).status_code == 409
    assert b.post("/api/watchlist", json={"code": "000001"}).status_code == 200
    assert b.post("/api/watchlist", json={"code": "abc"}).status_code == 400
    wa = a.get("/api/watchlist").json()["rows"]
    wb = b.get("/api/watchlist").json()["rows"]
    assert [x["symbol"] for x in wa] == ["600519.SH"] and [x["symbol"] for x in wb] == ["000001.SZ"]
    assert wa[0]["group"] == "白酒" and wa[0]["scores"]["composite"]["score"] is not None
    # 普通用户看不到别人的股票详情，管理员可以
    assert b.get("/api/stocks/600519.SH").status_code == 404
    d = a.get("/api/stocks/000001.SZ").json()
    import indicators
    assert d["bars"] and set(d["tracks"]) == set(indicators.INDICATORS)
    # 同一只股票被两人关注：信号只有一份
    assert b.post("/api/watchlist", json={"code": "600519.SH"}).status_code == 200
    from app import db, store
    assert sorted(store.universe()) == ["000001.SZ", "600519.SH"]
    n1 = db.q1("SELECT COUNT(*) n FROM signal WHERE symbol='600519.SH'")["n"]
    assert n1 > 0
    p = b.get("/api/pairs").json()["rows"]
    assert all(x["symbol"] in ("000001.SZ", "600519.SH") for x in p)
    assert all(x["short"] in ("量价", "回归", "缠论", "形态", "背驰", "筹码") for x in p)


def test_admin_rules(app_env):
    a = client(app_env, "admin", "Admin1234")
    b = client(app_env, "lisi", "Lisi12345")
    assert b.put("/api/settings", json={"main": "chan"}).status_code == 403
    assert b.get("/api/settings").status_code == 403            # 设置与运行状态只给管理员
    assert b.get("/api/runs/today").status_code == 403
    assert b.get("/account.html").status_code == 200
    assert b.get("/api/admin/users").status_code == 403
    r = a.post("/api/admin/users", json={"username": "wangwu", "display_name": "王五"})
    pw = r.json()["initial_password"]
    w = client(app_env, "wangwu", pw)
    assert w.get("/api/me").json()["user"]["must_change_pw"] == 1
    assert w.post("/api/me/password", json={"old": pw, "new": "short"}).status_code == 400
    assert w.post("/api/me/password", json={"old": pw, "new": "NewPass123"}).status_code == 200
    me = a.get("/api/me").json()["user"]
    r = a.put(f"/api/admin/users/{me['id']}", json={"role": "user"})
    assert r.status_code == 400 and "至少" in r.json()["detail"]
    uid = b.get("/api/me").json()["user"]["id"]
    assert a.put(f"/api/admin/users/{uid}", json={"enabled": False}).status_code == 200
    assert b.get("/api/me").status_code == 401      # 停用后会话失效
    r = a.put("/api/settings", json={"thresholds": {"composite": [95, -60]}})
    assert r.status_code == 200 and r.json()["effective_from"] and r.json()["differs"]
    assert a.put("/api/settings", json={"thresholds": {"composite": [10, 20]}}).status_code == 400
    r = a.put("/api/settings", json={"modes": {"pattern": "board"}, "main": "chan"})
    assert r.json()["modes"]["pattern"] == "board" and r.json()["main"] == "chan"


def _first_signal_day(symbol, env):
    from app import db
    return db.q1("SELECT date FROM signal WHERE symbol=? ORDER BY date DESC LIMIT 1", (symbol,))["date"]


def test_close_job_pushes_per_user_with_mentions(app_env, monkeypatch):
    from app import config, db, jobs
    a = client(app_env, "admin", "Admin1234")
    b = client(app_env, "lisi", "Lisi12345")
    for code in ("600519", "000001", "600036", "000333", "601318", "000858"):
        a.post("/api/watchlist", json={"code": code})
    b.post("/api/watchlist", json={"code": "600036"})
    # 把“今天”挪到最近一个有信号的日子，验证推送内容
    day = db.q1("SELECT date, COUNT(*) n FROM signal GROUP BY date ORDER BY n DESC, date DESC LIMIT 1")["date"]
    monkeypatch.setenv("TSIGNAL_TODAY", day)
    config.reload()
    rid = jobs.run_close(wait=False)
    run = db.q1("SELECT * FROM run WHERE id=?", (rid,))
    steps = {s["step"]: s for s in db.q("SELECT * FROM run_step WHERE run_id=?", (rid,))}
    assert run["status"] in ("ok", "warn"), (run, steps)
    sent = app_env["sent"]
    assert steps["推送"]["status"] == "ok", steps["推送"]
    text = "\n".join(p["markdown"]["content"] for p in sent if p["msgtype"] == "markdown")
    assert "<@ZhangSan>" in text and "张三 的自选" in text
    assert any(w in text for w in ("卖出**", "买入**"))
    sigs = db.q("SELECT * FROM signal WHERE date=?", (day,))
    from app import params
    has_lisi = any(s["symbol"] == "600036.SH" and s["indicator"] in params.push_indicators() for s in sigs)
    if has_lisi:          # 普通用户的自选不进群（群机器人只发管理员；单独推送要配企业微信应用）
        assert "李四 的自选" not in text and not any(p["msgtype"] == "text" for p in sent)
    # 再跑一次：清单没变就不重复推送
    n = len(sent)
    rid2 = jobs.run_close(wait=False)
    st2 = db.q1("SELECT * FROM run_step WHERE run_id=? AND step='推送'", (rid2,))
    assert st2["status"] == "skipped" and len(sent) == n


def test_close_job_skips_non_trading_day(app_env, monkeypatch):
    from app import config, db, jobs
    monkeypatch.setenv("TSIGNAL_TODAY", "2024-06-01")    # 周六
    config.reload()
    rid = jobs.run_close(wait=False)
    assert db.q1("SELECT status FROM run WHERE id=?", (rid,))["status"] == "skipped"


def test_close_job_waits_and_alerts_when_no_data(app_env, monkeypatch):
    from app import config, db, jobs
    a = client(app_env, "admin", "Admin1234")
    a.post("/api/watchlist", json={"code": "600519"})
    last = app_env["today"]
    nxt = (pd.Timestamp(last) + pd.offsets.BDay(1)).strftime("%Y-%m-%d")
    monkeypatch.setenv("TSIGNAL_TODAY", nxt)              # 数据源没有这天的K线
    config.reload()
    from app import quotes      # 实时行情的日期比“今天”还新（测试里挪了日期）时，不能当成停牌跳过
    monkeypatch.setattr(quotes, "get", lambda syms: {s: {"price": 10, "time": "2099-01-01 15:00:00", "halted": False} for s in syms})
    rid = jobs.run_close(wait=False)
    assert db.q1("SELECT status FROM run WHERE id=?", (rid,))["status"] == "failed"
    assert any("任务失败" in p.get("markdown", {}).get("content", "") for p in app_env["sent"])


def test_intraday_estimate(app_env, monkeypatch):
    from app import config, db, jobs, market
    a = client(app_env, "admin", "Admin1234")
    a.post("/api/watchlist", json={"code": "600519"})
    last = app_env["today"]
    nxt = (pd.Timestamp(last) + pd.offsets.BDay(1)).strftime("%Y-%m-%d")
    monkeypatch.setenv("TSIGNAL_TODAY", nxt)
    config.reload()
    src = app_env["src"]
    prev = src.bars("600519.SH").iloc[-1]
    src.live["600519.SH"] = {"date": nxt, "open": prev.close, "high": prev.close * 1.08, "low": prev.close,
                             "close": prev.close * 1.07, "amount": prev.amount}
    rid = jobs.run_intraday()
    assert db.q1("SELECT status FROM run WHERE id=?", (rid,))["status"] == "ok"
    est = db.q("SELECT * FROM score WHERE basis='est' AND date=?", (nxt,))
    import indicators
    assert len(est) == len(indicators.INDICATORS)
    # 估算不改变信号状态
    assert not db.q("SELECT * FROM signal WHERE date=?", (nxt,))
    # 14:30 估算信号：和“把估算K线接到历史后面、用同一套回放规则”得到的当天事件一致
    from app import engine, store
    bars, _, live = store.fetch("600519.SH", include_live=False)
    b = store.with_turnover("600519.SH", engine.with_estimated_today(bars, live, market.elapsed_trading_fraction()), refresh=False)
    anchor = db.q1("SELECT anchor_date FROM stocks WHERE symbol=?", ("600519.SH",))["anchor_date"]
    res = engine.compute(b, anchor)
    want = sorted((k, e.side) for k in res["events"] for e in res["events"][k] if e.date == nxt)
    got = sorted((x["indicator"], x["side"]) for x in db.q("SELECT * FROM est_signal WHERE date=?", (nxt,)))
    assert got == want, (got, want)
    ov = a.get("/api/overview").json()                  # 收盘确认之前，顶部看 14:30 估算
    assert ov["est"] and ov["est"]["date"] == nxt and ov["est"]["time"]
    n_main = sum(1 for k, _ in want if k == "chan")
    assert ov["est"]["counts"]["sell"] + ov["est"]["counts"]["buy"] == n_main == len(ov["est"]["items"])
    st = a.get("/api/signals/today").json()              # 信号中心“今日信号”：收盘前先显示 14:30 估算
    assert st.get("est") and st["date"] == nxt and st["est_time"]
    assert sorted((x["indicator"], x["side"]) for x in st["sell"] + st["buy"]) == want
    assert all(x["est"] and x["close"] for x in st["sell"] + st["buy"])
    db.ex("INSERT INTO run(date, task, status, started) VALUES(?, 'close', 'ok', datetime('now'))", (nxt,))
    assert a.get("/api/overview").json()["est"] is None    # 收盘算分完成后回到收盘确认
    assert not a.get("/api/signals/today").json().get("est")


def test_backup(app_env):
    from app import jobs
    from pathlib import Path
    p = jobs.backup()
    assert Path(p).exists() and Path(p).stat().st_size > 0


def test_unverified_and_symbols():
    from app import market
    assert market.to_symbol("600519") == "600519.SH"
    assert market.to_symbol("sz000001") == "000001.SZ"
    assert market.to_symbol("830799") == "830799.BJ"
    assert market.to_symbol("xx") is None
    assert market.unverified_reason("688981.SH") == "科创板"
    assert market.unverified_reason("600519.SH", "2001-08-27") is None
    assert market.unverified_reason("603288.SH", "2016-01-05") == "2015 年后上市"


def test_only_main_indicator_is_pushed_others_shown(app_env, monkeypatch):
    """默认只推送主指标（缠论）；其他指标页面照常显示（今日信号里有），推送里没有。"""
    from app import config, db, jobs, params
    a = client(app_env, "admin", "Admin1234")
    for code in ("600519", "000001", "600036", "000333", "601318", "000858"):
        a.post("/api/watchlist", json={"code": code})
    assert params.main_indicator() == "chan" and params.push_indicators() == ["chan"]
    assert set(params.enabled_indicators()) == set(params.INDICATORS)
    # 找一天：有非量价信号
    day = db.q1("SELECT date FROM signal WHERE indicator<>'chan' GROUP BY date ORDER BY COUNT(*) DESC LIMIT 1")["date"]
    monkeypatch.setenv("TSIGNAL_TODAY", day)
    config.reload()
    page = a.get("/api/signals/today", params={"date": day}).json()
    shown = {s["indicator"] for s in page["sell"] + page["buy"]}
    assert shown - {"chan"}, shown                      # 页面显示其他指标
    jobs.run_close(wait=False)
    text = "\n".join(p["markdown"]["content"] for p in app_env["sent"] if p["msgtype"] == "markdown")
    for k in params.INDICATORS:
        if k != "chan":
            assert params.signal_name(k, "sell") not in text and params.signal_name(k, "buy") not in text
    # 改成推送后才进推送
    assert a.put("/api/settings", json={"modes": {"composite": "on"}}).status_code == 200
    assert params.push_indicators() == ["chan", "composite"]
    assert a.put("/api/settings", json={"modes": {"composite": "bogus"}}).json()["modes"]["composite"] == "on"


def test_admin_recompute_without_push(app_env):
    a = client(app_env, "admin", "Admin1234")
    b = client(app_env, "lisi", "Lisi12345")
    a.post("/api/watchlist", json={"code": "600519"})
    n = len(app_env["sent"])
    assert b.post("/api/admin/recompute").status_code == 403
    r = a.post("/api/admin/recompute").json()
    assert r["ok"] >= 1 and not r["failed"] and len(app_env["sent"]) == n     # 不推送


def test_daily_report(app_env):
    a = client(app_env, "admin", "Admin1234")
    b = client(app_env, "lisi", "Lisi12345")
    assert a.post("/api/watchlist", json={"code": "600519"}).status_code == 200
    assert b.post("/api/watchlist", json={"code": "000001"}).status_code == 200
    assert b.get("/api/report").json()["date"] is None            # 还没生成
    assert b.post("/api/admin/report").status_code == 403         # 普通用户不能触发生成
    r = a.post("/api/admin/report").json()
    assert r["ok"] == 2
    ra, rb = a.get("/api/report").json(), b.get("/api/report").json()
    assert [x["symbol"] for x in ra["items"]] == ["600519.SH"] and [x["symbol"] for x in rb["items"]] == ["000001.SZ"]
    d = ra["items"][0]
    for k in ("trend", "position", "volume", "levels", "scores", "scenarios", "view", "bars"):
        assert k in d, k
    assert len(d["scenarios"]) == 5 and all("action" in s for s in d["scenarios"])
    assert d["view"] and len(d["bars"]) == 120
    b = d["brief"]                                                    # 顶部一句话结论：短、最多 3 条要点
    assert b["head"] and b["act"] and b["tone"] in ("up", "down", "flat", "sig") and 1 <= len(b["lines"]) <= 3
    A = d["analysis"]                                                 # 各部分一两句话的分析（含K线走势）
    assert A["kline"].startswith("今天") and "60 日区间" in A["position"] and "成交" in A["volume"] and A["scenario"]
    assert all(len(x) <= 160 for x in [A["kline"], A["position"], A["volume"]] + A["scenario"] + A["history"]), A
    assert len(b["head"]) <= 4 and all(len(x) <= 60 for x in b["lines"]), b
    assert A["why"][0].startswith(("上涨", "下跌")) and A["outlook"][-1].startswith("综合倾向")      # 今天为什么涨跌、后续怎么走
    p = a.get("/api/report/preview/600519")                           # 任意股票现算（不加自选、不保存）
    assert p.status_code == 200 and p.json()["symbol"] == "600519.SH" and "analysis" in p.json()
    assert a.get("/api/report/preview/abc").status_code == 400
    assert a.get("/report.html").status_code == 200


def test_report_why_and_outlook(app_env, monkeypatch):
    """个股分析：大盘 / 概念带动 / 公告的归因，大涨大跌的重点分析和同类历史统计。"""
    from app import report, stockctx
    a = client(app_env, "admin", "Admin1234")
    assert a.post("/api/watchlist", json={"code": "600519"}).status_code == 200
    monkeypatch.setattr(stockctx, "offline", lambda: False)
    monkeypatch.setattr(stockctx, "index_changes", lambda date: {"上证指数": 0.3, "沪深300": 0.5, "创业板指": 1.0, "科创50": 0.2})
    monkeypatch.setattr(stockctx, "concepts_of", lambda s: [{"code": "BK0001", "name": "白酒", "reason": "公司主营高端白酒"},
                                                            {"code": "BK0002", "name": "消费", "reason": ""}])
    monkeypatch.setattr(stockctx, "concept_changes", lambda date, codes=(): ({"BK0001": 4.2, "BK0002": 0.3}, None, False))
    monkeypatch.setattr(stockctx, "announcements", lambda s, a_, b_: [{"time": "2022-12-29 18:00", "title": "关于回购股份的公告", "type": "回购"}])
    d = report.build("600519.SH")
    ctx = d["context"]
    assert ctx["market"] == {"上证指数": 0.3, "沪深300": 0.5} and ctx["concepts"][0]["chg"] == 4.2 and ctx["anns"]
    # 当天改成大涨：放量涨停（10cm）
    bars = d["bars"]
    pc = bars[-2][4]
    bars[-1] = [bars[-1][0], round(pc * 1.02, 2), round(pc * 1.1, 2), round(pc * 1.01, 2), round(pc * 1.1, 2), bars[-1][5]]
    d["chg"] = 10.0
    ctx["move"] = {"kind": "涨停", "vol": "放量", "pos": "高位", "board": "10cm",
                   "market": {"n": 33909, "r1": 1.28, "up1": 53.8, "r5": 0.29, "up5": 42.3, "r10": -0.31, "up10": 39.5, "r5_a": 0.36, "r5_b": 0.13},
                   "base": {"r1": 0.02, "r5": 0.14, "r10": 0.28}, "span": "x", "own": {"n": 4, "since": "2020-01-02", "r1": 1, "up1": 50,
                                                                                          "r5": 2.0, "up5": 75, "r10": 3.0, "up10": 75}}
    A = report.analysis(d)
    assert "板块带动" in A["why"][0] and any("白酒 +4.2%" in x for x in A["why"]) and any("回购" in x for x in A["why"])
    assert A["big"]["title"].startswith("大涨重点：涨停") and A["big"]["lines"]
    assert any("全市场同类情形" in x and "33909 次" in x for x in A["outlook"]) and any("自 2020-01-02 以来 4 次涨停" in x for x in A["outlook"])
    assert A["outlook"][-1].startswith("综合倾向")
    # 板块、大盘都没动、没有公告 → 个股自身走势
    monkeypatch.setattr(stockctx, "concept_changes", lambda date, codes=(): ({"BK0001": 0.2, "BK0002": -0.1}, None, True))
    monkeypatch.setattr(stockctx, "announcements", lambda s, a_, b_: [])
    d2 = report.build("600519.SH")
    d2["chg"] = -6.0
    assert "个股自己的走势" in report.analysis(d2)["why"][0]
    assert any("成分股等权估算" in x for x in report.analysis(d2)["why"])
    # 概念涨跌估算：成分股实时涨跌等权
    from app import quotes, sectors
    monkeypatch.setattr(sectors, "_dc_members", lambda c: [(f"60000{i}.SH", "") for i in range(6)])
    monkeypatch.setattr(quotes, "get", lambda syms: {s: {"chg": 0.02, "halted": False} for s in syms})
    stockctx._cache.clear()
    assert stockctx._est_concepts(["BK0009"]) == {"BK0009": 2.0}


SAMPLE_REVIEW = """【A股复盘 2026-12-01】缩量震荡，权重护盘下的个股普跌

今天沪指小幅收涨，但上涨家数不到一半。<script>alert(1)</script>

【今天是权重护盘、个股普跌的失真行情】

▍今日盘面：指数红、个股绿
· 上证指数 +0.21%
· 中证2000 -1.05%
指数涨而涨跌幅中位数为负，**指数失真**，其中【银行】领涨。

▍数据说明
· 融资余额为T-1数据
本文为个人复盘记录，不构成投资建议。
"""


def test_market_review(app_env):
    from app import reviews
    a = client(app_env, "admin", "Admin1234")
    b = client(app_env, "lisi", "Lisi12345")
    assert b.get("/api/reviews").json() == {"dates": [], "date": None, "review": None, "market": None, "mainline": None}
    assert b.post("/api/admin/review", json={"date": "2026-12-01", "content": SAMPLE_REVIEW}).status_code == 403
    assert a.post("/api/admin/review", json={"date": "2026/12/01", "content": SAMPLE_REVIEW}).status_code == 400
    assert a.post("/api/admin/review", json={"date": "../../x", "content": SAMPLE_REVIEW}).status_code == 400
    assert a.post("/api/admin/review", json={"date": "2026-12-01", "content": "  \n "}).status_code == 400
    assert a.post("/api/admin/review", json={"date": "2026-12-01", "content": SAMPLE_REVIEW}).status_code == 200
    # 定时任务经 GitHub 同步过来的文件：标题行不带前缀；目录里的其他文件忽略
    (reviews.folder() / "2026-11-30.md").write_text("# 放量反弹，小盘领涨\n\n导语。\n", encoding="utf-8")
    (reviews.folder() / "README.md").write_text("x", encoding="utf-8")
    r = b.get("/api/reviews").json()
    assert [x["date"] for x in r["dates"]] == ["2026-12-01", "2026-11-30"]
    assert r["dates"][0]["title"] == "缩量震荡，权重护盘下的个股普跌" and r["dates"][1]["title"] == "放量反弹，小盘领涨"
    rv = r["review"]
    assert r["date"] == "2026-12-01" and rv["title"] == "缩量震荡，权重护盘下的个股普跌"
    h = rv["html"]
    assert "<script>" not in h and "&lt;script&gt;" in h               # 外部文本一律转义
    assert "<p class='key'>" in h and "<h3>今日盘面：指数红、个股绿</h3>" in h
    assert "<ul><li>上证指数 +0.21%</li><li>中证2000 -1.05%</li></ul>" in h
    assert "<b>指数失真</b>" in h and "<b class='hl'>【银行】</b>" in h
    assert "<h3 class='fine'>数据说明</h3>" in h and "<ul class='fine'>" in h and "<p class='note'>" in h
    assert b.get("/api/reviews?date=2026-11-30").json()["review"]["title"] == "放量反弹，小盘领涨"
    assert b.get("/api/reviews?date=1999-01-01").json()["date"] == "2026-12-01"   # 没有的日期回到最新一天
    assert b.get("/review.html").status_code == 200
    r = b.get("/assets/app.js")                                        # 静态文件每次确认，新版菜单立即生效
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache" and "每日大盘复盘" in r.text
    assert b.get("/assets/app.js", headers={"if-none-match": r.headers["etag"]}).status_code == 304


def test_push_routes_each_user_separately(app_env, monkeypatch):
    """群机器人只发管理员；配了企业微信应用后每人单独收到自己的（普通用户的自选不再进群）。"""
    from app import config, db, push
    admin = db.q1("SELECT * FROM users WHERE username='admin'")
    lisi = db.q1("SELECT * FROM users WHERE username='lisi'")
    per = [(admin, ["> 张三的信号"]), (lisi, ["> 李四的信号"])]
    # 1) 没配应用：只有管理员进群，李四只看网页
    pl, mob = push._assemble(per, "**头**\n", ["脚"], False)
    assert pl and all(p["_to"] == "group" for p in pl)
    txt = "\n".join(p["markdown"]["content"] for p in pl)
    assert "张三的信号" in txt and "<@ZhangSan>" in txt and "李四" not in txt and not mob
    assert push.channel_of(lisi) == "不推送（只看网页）" and push.channel_of(admin) == "群机器人"
    # 2) 配了应用：各发各的，手机号换成员账号（结果缓存），群里不再有信号
    for k, v in (("WECOM_CORP_ID", "ww1"), ("WECOM_AGENT_ID", "1000002"), ("WECOM_APP_SECRET", "s")):
        monkeypatch.setenv(k, v)
    config.reload()
    calls = []
    monkeypatch.setattr(push, "_app_call", lambda path, body: calls.append(path) or {"errcode": 0, "userid": "lisi_uid"})
    pl, mob = push._assemble(per, "**头**\n", ["脚"], False)
    by = {tuple(p["_to"]): p["markdown"]["content"] for p in pl}
    assert set(by) == {("ZhangSan",), ("lisi_uid",)} and not mob
    assert "张三的信号" in by[("ZhangSan",)] and "李四" not in by[("ZhangSan",)]
    assert "李四的信号" in by[("lisi_uid",)] and "张三" not in by[("lisi_uid",)]
    push._assemble(per, "**头**\n", ["脚"], False)
    assert calls.count("user/getuserid") == 1                         # 换过一次就记住
    sent_app = []
    monkeypatch.setattr(push, "_post_app", lambda to, body: sent_app.append((to, body)))
    push.send(pl, retries=0)
    assert len(sent_app) == 2 and all("_to" not in b for _, b in sent_app)
    # 更正也只发给相关的人；任务失败只发管理员
    cor = push.correction("2024-01-02", ["admin|> 旧"], ["admin|> 旧", "lisi|> 新"])
    assert [p["_to"] for p in cor] == [["lisi_uid"]] and "新" in cor[0]["markdown"]["content"]
    fa = push.failure_alert("测试", "原因")
    assert [p["_to"] for p in fa] == [["ZhangSan"]]


def test_review_push_once(app_env, monkeypatch):
    """大盘复盘推送：全文发群，只发群，同一天只推一次。"""
    from app import config, db, jobs, market, push, reviews
    d = str(market.today())
    reviews.save(d, SAMPLE_REVIEW)
    sent = app_env["sent"]
    jobs.run_review_push()
    assert len(sent) == 1
    md = sent[0]
    assert md["msgtype"] == "markdown" and "每日大盘复盘" in md["markdown"]["content"] and "_to" not in md
    assert "缩量震荡，权重护盘下的个股普跌" in md["markdown"]["content"] and "数据说明" in md["markdown"]["content"]
    jobs.run_review_push()                                          # 同一天不重复推
    assert len(sent) == 1
    st = db.q1("SELECT * FROM run_step WHERE run_id=(SELECT MAX(id) FROM run WHERE task='review_push') AND step='推送'")
    assert st["status"] == "skipped"


def _fake_em(monkeypatch):
    """东方财富接口的假数据：260 个概念板块、每个 300 天日K、实时行情和成分股。"""
    import numpy as np
    import pandas as pd
    from app import sectors
    days = pd.bdate_range(end=pd.Timestamp(str(__import__("app").market.today())) - pd.Timedelta(days=1), periods=300)

    def kl(seed, drift):
        rng = np.random.default_rng(seed)
        c = 1000 * np.exp(np.cumsum(rng.normal(drift, 0.012, len(days))))
        return [f"{d:%Y-%m-%d},{x * 0.998:.2f},{x:.2f},{x * 1.01:.2f},{x * 0.99:.2f},{1e6:.0f},{1e9 * (1 + i / 300):.0f}"
                for i, (d, x) in enumerate(zip(days, c))]

    def get(hosts, path, params):
        if path.endswith("clist/get") and params["fs"].startswith("m:90"):
            allb = [{"f12": f"BK{1000 + i}", "f14": ("半导体概念" if i == 7 else f"概念{i}"), "f3": round(5 - i * 0.03, 2)} for i in range(260)]
            pn, pz = params["pn"], params["pz"]
            return {"total": 260, "diff": allb[(pn - 1) * pz: pn * pz]}
        if path.endswith("kline/get"):
            sid = params["secid"]
            return {"klines": kl(7 if sid == "90.BK1007" else 1, 0.004 if sid == "90.BK1007" else 0.0)}
        if path.endswith("ulist.np/get"):
            return {"diff": [{"f12": s.split(".")[1], "f2": 1500, "f3": 2.5, "f6": 3e9, "f15": 1510, "f16": 1460, "f17": 1465, "f18": 1463,
                              "f104": 40, "f105": 5, "f128": "龙头股", "f140": "600001", "f136": 10.0, "f62": 2e8} for s in params["secids"].split(",")]}
        if path.endswith("clist/get") and params["fs"].startswith("b:"):
            return {"diff": [{"f12": f"60000{i}", "f13": 1, "f14": f"成分{i}", "f2": 10 + i, "f3": 9 - i, "f6": 1e8 * (i + 1)} for i in range(8)]}
        raise AssertionError(path)
    monkeypatch.setattr(sectors, "_get", get)
    from app import pools, quotes
    monkeypatch.setattr(quotes, "get", lambda syms: {})        # 不连真实的腾讯行情（沪深300 盘中点位）
    # 涨停 / 跌停 / 炸板 / 昨日涨停明细：成分股 600000–600007 里两只涨停（最高 3 板）、一只跌停、一只炸板
    monkeypatch.setattr(pools, "_from_em", lambda d: {"zt": [["600000", "成分0", 3], ["600001", "成分1", 1], ["300999", "别的板块", 6]],
                                                       "dt": ["600007"], "zb": ["600002"], "yz": [["600000", 5.0], ["600003", -2.0]]})
    monkeypatch.setattr(pools, "_from_supabase", lambda d: None)
    pools._mem.clear()
    sectors._cache.clear()
    return sectors


def test_sector_hot_tracking(app_env, monkeypatch):
    """板块热点：下拉列表（只要概念板块、按涨幅排序）、添加、三类热度、详情、删除、导出给 Claude。"""
    sectors = _fake_em(monkeypatch)
    a = client(app_env, "admin", "Admin1234")
    cat = a.get("/api/sectors/catalog").json()["items"]
    assert len(cat) == 260 and cat[0]["chg"] >= cat[-1]["chg"] and any(x["name"] == "半导体概念" for x in cat)
    assert a.get("/api/sectors/catalog").json()["asof"] is None and sectors._snapshot_path().exists()   # 实时的；顺手存了快照
    assert a.post("/api/sectors", json={"code": "BK9999"}).status_code == 400
    assert a.post("/api/sectors", json={"code": "BK1007", "tier": 4}).status_code == 400
    assert a.post("/api/sectors", json={"code": "BK1007", "tier": 1}).status_code == 200
    assert a.post("/api/sectors", json={"code": "BK1007"}).status_code == 409
    assert a.post("/api/sectors", json={"code": "BK1100", "tier": 3}).status_code == 200
    assert next(x for x in a.get("/api/sectors/catalog").json()["items"] if x["code"] == "BK1007")["added"]
    r = a.get("/api/sectors").json()
    assert [x["code"] for x in r["items"]] and all(x["tier"] in (1, 2, 3) and 0 <= x["heat"] <= 100 for x in r["items"])
    assert [(x["code"], x["tier"]) for x in r["items"]] == [("BK1007", 1), ("BK1100", 3)]     # 分类是手动定的
    assert a.put("/api/sectors/BK1100", json={"tier": 2}).json()["ok"]
    assert next(x for x in a.get("/api/sectors").json()["items"] if x["code"] == "BK1100")["tier"] == 2
    hot = next(x for x in r["items"] if x["code"] == "BK1007")
    assert hot["name"] == "半导体概念" and hot["stage"] and hot["lines"] and hot["up"] == 40 and hot["lead"]["name"] == "龙头股"
    assert hot["mood"]["stage"] in sectors.STAGES and 0 <= hot["mood"]["temp"] <= 100 and hot["mood"]["zt"] == 2 and hot["mood"]["lb"] == 3
    assert len(hot["mood"]["trail"]) == sectors.MOOD_DAYS and hot["mood"]["lead"]["name"] == "成分0"
    d = a.get("/api/sectors/BK1007").json()
    m = d["mood"]["today"]
    assert (m["zt"], m["dt"], m["lb"], m["zbr"], m["prem"], m["lb_names"]) == (2, 1, 3, 33.3, 1.5, ["成分0"]) and d["mood"]["advice"]
    assert len(d["bars"]) == 120 and d["gainers"][0]["chg"] == 9 and d["active"][0]["amount"] == 8e8 and d["n_members"] == 8
    # 手动指定龙头：只能是成分股；指定后跟着它，改回自动后恢复
    assert a.put("/api/sectors/BK1007/leader", json={"leader": "999999"}).status_code == 400
    assert a.put("/api/sectors/BK9999/leader", json={"leader": "成分1"}).status_code == 404
    assert a.put("/api/sectors/BK1007/leader", json={"leader": "成分1"}).json()["code"] == "600001"
    md = a.get("/api/sectors/BK1007").json()["mood"]
    assert md["lead"]["name"] == "成分1" and md["lead"]["manual"] and md["manual"]["ok"]
    assert next(x for x in a.get("/api/sectors").json()["items"] if x["code"] == "BK1007")["mood"]["lead"]["manual"]
    # 最多 3 只：龙一、龙二、龙三；不能重复、不能超过 3 只
    assert a.put("/api/sectors/BK1007/leader", json={"leaders": ["成分1", "600001"]}).status_code == 400
    assert a.put("/api/sectors/BK1007/leader", json={"leaders": ["成分1", "成分0", "成分2", "成分3"]}).status_code == 400
    r = a.put("/api/sectors/BK1007/leader", json={"leaders": ["成分1", "600000", ""]}).json()
    assert [(x["slot"], x["code"]) for x in r["leaders"]] == [("龙一", "600001"), ("龙二", "600000")]
    md = a.get("/api/sectors/BK1007").json()["mood"]
    assert [x["name"] for x in md["leads"][:2]] == ["成分1", "成分0"] and all(x["manual"] for x in md["leads"][:2])
    assert md["manual"]["codes"] == ["600001", "600000"] and md["manual"]["ok"] == [True, True]
    assert [x["slot"] for x in md["leads"] if x] == ["龙一", "龙二"][:len([x for x in md["leads"] if x])]
    assert a.delete("/api/sectors/BK1007/leader").json()["ok"]
    md = a.get("/api/sectors/BK1007").json()["mood"]
    assert md["lead"]["name"] == "成分0" and not md["lead"].get("manual") and md["manual"] is None
    # Claude 识别的主线：从 study_market 取回后按天显示；板块名对得上的带代码，标出是否已跟踪
    from app import db as _db
    import json as _j
    assert a.get("/api/sectors").json()["claude"] == []
    _db.ex("INSERT INTO claude_mainline(date, data) VALUES(?,?)", ("2026-12-11", _j.dumps({"theme": "大消费", "stage": "发酵", "lb": 5,
           "mainlines": [{"name": "芯片", "board": "半导体概念", "lead": "电子城", "reason": "涨停多"}, {"name": "旅游", "board": "不存在"}]}, ensure_ascii=False)))
    _db.ex("INSERT INTO claude_mainline(date, data) VALUES(?,?)", ("2026-12-10", _j.dumps({"theme": "旅游"}, ensure_ascii=False)))
    c = a.get("/api/sectors").json()["claude"]
    assert [x["date"] for x in c] == ["2026-12-11", "2026-12-10"] and c[1]["theme"] == "旅游"
    assert c[0]["mainlines"][0]["code"] == "BK1007" and c[0]["mainlines"][0]["watched"] and "code" not in c[0]["mainlines"][1]
    # 别的用户看不到我的板块
    b = client(app_env, "lisi", "Lisi12345")
    assert b.get("/api/sectors").json()["items"] == []
    # 导出给 Claude 写点评
    path, n = sectors.export()
    import json
    data = json.loads(path.read_text(encoding="utf-8"))
    assert n == 2 and {(x["code"], x["tier"]) for x in data["sectors"]} == {("BK1007", 1), ("BK1100", 2)} and data["sectors"][0]["top"]
    # Claude 点评文件同步过来后，页面和详情能看到
    (sectors.notes_dir() / f"{data['date']}.md").write_text("今日板块点评\n\n▍半导体概念（一类）\n放量突破，龙头领涨。\n\n▍概念100（三类）\n继续走弱。\n", encoding="utf-8")
    assert "放量突破" in a.get("/api/sectors").json()["note"]["html"]
    assert "放量突破" in a.get("/api/sectors/BK1007").json()["note"]["html"]
    assert a.delete("/api/sectors/BK1100").json()["ok"] and len(a.get("/api/sectors").json()["items"]) == 1
    assert a.get("/sectors.html").status_code == 200


def test_stock_daily_summary():
    """个股日总结：急涨后放量滞涨、高位放量长阴（类似用户给的例子），分条写出原因、业绩、抛压、技术位和结论。"""
    import numpy as np
    import pandas as pd
    from app import summary
    days = [x.strftime("%Y-%m-%d") for x in pd.bdate_range("2026-06-01", periods=120)]
    c = [23.0 + 0.05 * np.sin(i) for i in range(109)] + [23.0]
    amt = [3.0] * 110
    for k, (g, a) in enumerate([(20, 8), (4, 8), (5, 9), (-2, 7), (3, 8), (1, 7), (20, 10), (5.9, 13.2), (2.1, 13.5), (-7.4, 12.7)]):
        c.append(round(c[-1] * (1 + g / 100), 2)); amt.append(a)
    bars = []
    for i, (dd, x) in enumerate(zip(days, c)):
        pc = c[i - 1] if i else x
        o = x if i < 110 else (round(pc * 0.962, 2) if i == 119 else round(pc * 1.01, 2))
        h = max(o, x) * (1.0 if i in (110, 116) else 1.005 if i != 118 else 1.036)
        lo = min(o, x) * (0.995 if i != 119 else 0.997)
        bars.append([dd, o, round(h, 2), round(lo, 2), x, amt[i]])
    turn = {dd: (5.0 if i < 110 else 12.0) for i, dd in enumerate(days)}
    turn[days[117]], turn[days[118]], turn[days[119]] = 20.0, 21.0, 19.0
    d = {"symbol": "688999.SH", "name": "测试股份", "chg": -7.4, "bars": bars, "chip": {"winner": 91.0, "avg_cost": 26.1},
         "position": {"pos60": 80}, "levels": {"resist": [{"price": 40.5, "name": "60日最高"}], "support": [{"price": 32.5, "name": "10日线"}]},
         "context": {"lim": 0.2, "turn": turn, "idx_name": "科创50", "idx_hist": {days[116]: 15.0}, "vr": 1.3, "kind": "大跌",
                     "intraday": {"open": bars[-1][1], "high": bars[-1][1], "low": bars[-1][3], "close": c[-1], "t_high": "09:30", "t_low": "14:57",
                                  "above_prev": False, "below_prev": True, "last30_rank": 2, "last30_share": 18.0, "last30_chg": -3.2,
                                  "first30_chg": -4.0, "close_at_low": True, "close_at_high": False},
                     "fund": {"period": "2026年三季报", "eps": 0.08, "np": 30813500, "np_yoy": -45.55, "pe": 320, "mcap": 140},
                     "concepts": [{"code": "BK1", "name": "先进封装", "reason": "公司提供先进封装检测设备", "chg": -3.0, "tracked": False}],
                     "holders": [{"date": "2026-09-20", "start": "2026-09-10", "holder": "某创投", "dir": "减持", "num": 400, "price": 31.0, "after_ratio": 5.0}],
                     "lifts": [], "anns_recent": [{"date": "2026-11-10", "title": "关于向特定对象发行股票申请获得上海证券交易所审核通过的公告"}]}}
    S = summary.build(d)
    titles = [x["title"] for x in S["sections"]]
    assert titles[0].startswith("两周涨了") and "获利盘太重" in titles[0], titles
    assert "前两天已经出现放量滞涨，今天是兑现" in titles, titles
    assert "业绩撑不住这个价格" in titles and "头上还压着潜在的抛压" in titles, titles
    txt = " ".join(p for x in S["sections"] for p in x["points"])
    assert "2 个20cm 涨停" in txt and "科创50涨了 15.0%" in txt and "全天一次都没回到昨天收盘" in txt and "砸到全天最低附近收盘" in txt
    assert "资金出货形态" in txt and "市盈率（TTM）约 320 倍" in txt and "减持 400 万股" in txt and "审核通过" in txt
    assert any("涨停价" in x for x in S["tech"]) and S["scenarios"] and "不太适合急着抄底" in S["conclusion"]


def test_feed_supabase_relay(app_env, monkeypatch):
    """Supabase 中转：收盘导出的板块数据写进 tsignal_watch；定时任务写的复盘 / 板块点评取回存成文件，当天复盘取到时推送一次。"""
    import dataclasses
    import json as _json
    from app import config, feed, jobs, market, reviews, sectors
    monkeypatch.setattr(config, "S", dataclasses.replace(config.S, supabase_url="https://x.supabase.co", supabase_key="pk"))
    today = str(market.today())
    sent, pushed = [], []

    class R:
        def __init__(self, code, data=None):
            self.status_code, self._d, self.text = code, data, ""

        def json(self):
            return self._d

    class C:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, path, params=None, headers=None, content=None):
            sent.append((path, _json.loads(content)))
            return R(201)

        def get(self, path, params=None):
            return R(200, [{"kind": "review", "date": today, "content": "今天的标题\n\n▍正文\n这是正文内容，足够长。"},
                           {"kind": "sector", "date": today, "content": "板块热点点评 " + today + "\n\n【判断】\n▍半导体概念（二类）\n· 走势：分歧"},
                           {"kind": "other", "date": today, "content": "忽略忽略忽略忽略忽略忽略忽略"}])
    monkeypatch.setattr(feed, "_client", lambda: C())
    monkeypatch.setattr(jobs, "run_review_push", lambda d=None: pushed.append(d))
    assert feed.push_watch({"date": today, "sectors": []}) and sent[0][0] == "/tsignal_watch" and sent[0][1]["date"] == today
    assert jobs.run_feed_pull() == 0
    assert reviews._path(today).is_file() and (sectors.notes_dir() / f"{today}.md").is_file() and pushed == [today]
    assert jobs.run_feed_pull() == 0 and pushed == [today]                      # 没变化：不重复存、不重复推
    monkeypatch.setattr(config, "S", dataclasses.replace(config.S, supabase_url="", supabase_key=""))
    assert jobs.run_feed_pull() == 0 and not feed.push_watch({"date": today})   # 没配置：什么都不做


def test_feed_conf_api(app_env):
    """管理员在网页设置 Supabase 中转：只收项目地址和公开密钥，不回显。"""
    a = client(app_env, "admin", "Admin1234")
    assert a.put("/api/admin/feed", json={"url": "https://evil.example.com", "key": "sb_publishable_x"}).status_code == 400
    assert a.put("/api/admin/feed", json={"url": "https://abcdefghijklmnopqrst.supabase.co", "key": "sb_secret_x"}).status_code == 400
    assert a.put("/api/admin/feed", json={"url": "https://abcdefghijklmnopqrst.supabase.co", "key": "sb_publishable_abc"}).json()["ok"]
    st = a.get("/api/admin/feed").json()
    assert st["configured"] and "sb_publishable_abc" not in str(st)
    assert a.post("/api/admin/feed/export").status_code == 200


def test_source_health_and_board_estimate(app_env, monkeypatch):
    """数据源健康：记状态、最差状态、提醒一天一次；板块日K取不到时收盘后按成分股估算当天（est=1），真数据回来覆盖。"""
    from app import db, health, market, push, sectors
    health._last.clear()
    health.mark("quotes", "ok")
    health._last.clear()
    health.mark("quotes", "missing", "取不到")
    health._last.clear()
    health.mark("quotes", "ok")
    r = {x["item"]: x for x in health.today()["items"]}
    assert r["quotes"]["status"] == "ok" and r["quotes"]["last_ok"] and \
        db.q1("SELECT worst FROM src_health WHERE item='quotes'")["worst"] == "missing"
    today = str(market.today())
    monkeypatch.setattr(sectors, "_expected_date", lambda: today)
    db.ex("INSERT INTO board_bar(code,date,open,high,low,close) VALUES('BK0001','2000-01-03',10,10,10,10)")
    monkeypatch.setattr(sectors, "_quotes_fallback", lambda codes: {"BK0001": {"price": 10.3, "chg": 3.0, "open": 10.1, "high": 10.3,
                                                                               "low": 10.1, "amount": 1e9}})
    assert sectors.estimate_today("BK0001", "测试")
    row = db.q1("SELECT close, est FROM board_bar WHERE code='BK0001' AND date=?", (today,))
    assert row["est"] == 1 and abs(row["close"] - 10.3) < 1e-9
    assert any(n.startswith("板块日K") and lb == "估算" for n, lb, _ in health.problems(["board_bar"]))
    sent = []
    monkeypatch.setattr(push, "admin_alert", lambda t, lines: [{"t": t}])
    monkeypatch.setattr(push, "send", lambda p, **k: sent.append(p))
    assert health.alert_once("x", "标题", ["一行"]) and not health.alert_once("x", "标题", ["一行"]) and len(sent) == 1


def test_price_alerts(app_env, monkeypatch):
    """盘中到价：反T 涨到止盈价提醒卖出、正T 跌到回补价提醒买回；同一价位一天一次；开仓当天不提醒；开关关了不提醒。"""
    import datetime as dt
    from app import alerts, db, market, params
    now = dt.datetime(2026, 12, 7, 10, 0)
    monkeypatch.setattr(market, "is_trading_day", lambda d=None: True)
    ind = params.push_indicators()[0]
    db.ex("INSERT INTO track(symbol,indicator,state,sell_date,direction,base,atr,tp_price,sl_price) VALUES(?,?,?,?,?,?,?,?,?)",
          ("600519.SH", ind, "long", "2026-12-03", "long", 100, 2, 105, 95))
    db.ex("INSERT INTO track(symbol,indicator,state,sell_date,direction,base,atr,tp_price,sl_price) VALUES(?,?,?,?,?,?,?,?,?)",
          ("000001.SZ", ind, "short", "2026-12-04", "short", 10, 0.3, 9.5, 10.5))
    db.ex("INSERT INTO track(symbol,indicator,state,sell_date,direction,base,atr,tp_price,sl_price) VALUES(?,?,?,?,?,?,?,?,?)",
          ("300750.SZ", ind, "long", "2026-12-07", "long", 200, 4, 201, 190))           # 今天开仓：不提醒
    q = {"600519.SH": {"price": 106, "time": "2026-12-07 10:00:00"}, "000001.SZ": {"price": 9.4, "time": "2026-12-07 10:00:00"},
         "300750.SZ": {"price": 205, "time": "2026-12-07 10:00:00"}}
    assert alerts.check(now, lambda syms: q) == 2
    kinds = {(r["symbol"], r["kind"].split(":")[1]) for r in db.q("SELECT * FROM price_alert")}
    assert kinds == {("600519.SH", "tp"), ("000001.SZ", "tp")}
    assert alerts.check(now, lambda syms: q) == 0                                     # 一天一次
    q["600519.SH"]["price"] = 94
    assert alerts.check(now, lambda syms: q) == 1                                     # 止损是另一个价位
    assert alerts.check(dt.datetime(2026, 12, 7, 12, 0), lambda syms: q) == 0          # 午休
    db.put_setting("push_switches", {**params.push_switches(), "price_alert": False})
    q["000001.SZ"]["price"] = 10.6
    assert alerts.check(now, lambda syms: q) == 0


def test_review_push_full_text(app_env, monkeypatch):
    """复盘推送：全文直接进群（小标题加粗、【】重点标色），太长自动拆几条，每条不超企业微信上限，最后一条带网页链接。"""
    import dataclasses
    from app import config, push, reviews
    monkeypatch.setattr(config, "S", dataclasses.replace(config.S, public_url="https://x.test"))
    body = "测试标题\n\n▍昨天对账\n上周五说偏空。\n\n▍今日方向\n【观望，把握中。】\n\n▍理由\n" + \
        "\n".join(f"· 第{i}条理由" + "很长的说明" * 40 for i in range(12))
    p = reviews._path("2026-12-07")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8")
    msgs = push.build_review("2026-12-07")
    text = "".join(m["markdown"]["content"] for m in msgs)
    assert len(msgs) >= 2 and all(len(m["markdown"]["content"].encode()) <= push.MAX_BYTES for m in msgs)
    assert "**昨天对账**" in text and '<font color="warning">【观望，把握中。】</font>' in text and "第11条理由" in text
    assert msgs[-1]["markdown"]["content"].endswith("(https://x.test/review.html?date=2026-12-07)")
    assert "（续）" in msgs[1]["markdown"]["content"]


def test_sector_mood_stages():
    """板块情绪周期：温度和阶段的边界。"""
    from app import sectors
    m = lambda zt=0, dt=0, lb=0, zbr=None, prem=None: {"zt": zt, "dt": dt, "lb": lb, "zbr": zbr, "prem": prem}
    mk = lambda zts=(), dt=0, zbr=None, yz=None, chg=None, mkt=5, lead=None: {
        "zt": len(zts), "dt": dt, "lb": max([z[1] for z in zts], default=0), "zbr": zbr, "prem": None, "chg": chg, "mkt_lb": mkt,
        "_x": {"zt": {z[0]: ("", z[1], z[2], None) for z in zts}, "yz": dict(yz or {})}, "_lead": lead or (None, None)}
    cold = sectors._temp(mk(), 50)
    assert cold < 15 and sectors._stage(cold, None, m(), 50) == "冰点"     # 没有任何涨停：只剩成交、涨跌两项的中性分
    hot_m = mk([("600001", 5, 92500), ("600002", 4, 92500), ("600003", 3, 93000), ("600004", 2, 93000), ("600005", 1, 93500), ("600006", 1, 94000)],
               zbr=10, yz={"600001": 10, "600002": 10, "600003": 10, "600004": 10, "600007": 5}, chg=4,
               lead=(None, {"code": "600001", "status": "连板", "lb": 5, "new": True}))
    hot = sectors._temp(hot_m, 50)
    assert hot >= 80 and sectors._stage(hot, 60, hot_m, 50) == "高潮" and set(hot_m["parts"]) == set(sectors.TEMP_PARTS)
    assert sectors._stage(hot - 20, hot, m(zt=3, lb=5, zbr=45, prem=1), 50) == "分歧"
    # 龙头分：连板按高度细分，是全市场最高板加分；反包、断板、大跌依次递减；连板中途倒下另扣 10
    lp = sectors._lead_pts
    assert lp(None, {"status": "连板", "lb": 5}, 8) == 20 and lp(None, {"status": "连板", "lb": 8}, 8) == 25
    assert lp(None, {"status": "连板", "lb": 2}, 8) < lp(None, {"status": "连板", "lb": 3}, 8) < lp(None, {"status": "连板", "lb": 5}, 8)
    assert lp({"status": "反包"}, None, 5) == 10 and lp({"status": "断板", "chg": 2}, None, 5) == 8 and lp({"status": "跌停"}, None, 5) == 0
    assert lp(None, None, 5) == 0
    fell = mk([("600002", 1, 93000)], lead=({"code": "600001", "status": "跌停", "fell": True, "held": False, "held_prev": True}, None))
    sectors._temp(fell, 50)
    assert fell["parts"]["龙头倒下"] == -10 and fell["parts"]["龙头"] == 0
    # 20cm 涨停算 1.5 家；昨日涨停股大面拉低接力分
    a, b = mk([("600001", 1, 93000), ("600002", 1, 93000)]), mk([("688001", 1, 93000), ("300002", 1, 93000)])
    sectors._temp(a, 50), sectors._temp(b, 50)
    assert b["parts"]["涨停"] > a["parts"]["涨停"]
    loss, good = mk(yz={"600001": -8, "600002": -6, "600003": 1}), mk(yz={"600001": 3, "600002": 2, "600003": 1})
    sectors._temp(loss, 50), sectors._temp(good, 50)
    assert good["parts"]["接力"] - loss["parts"]["接力"] > 8
    mid = mk([("600001", 2, 93000), ("600002", 1, 93000)], zbr=20, yz={"600001": 10, "600003": 2}, chg=1)
    assert sectors._stage(sectors._temp(mid, 50), 10, mid, 50) in ("启动", "发酵")
    assert sectors._stage(30, 60, m(zt=1, dt=4, lb=1, prem=-4), 50) == "退潮"
    big_drop = mk([("600001", 2, 93000), ("600002", 1, 93000)], dt=1, zbr=0, yz={"600001": 10, "600009": -2}, chg=-4.0)
    sc = sectors._temp(big_drop, 77)
    assert sc >= 15 and sectors._stage(sc, 24, big_drop, 77) == "退潮"     # 涨了两个板但板块大跌，不算启动
    # 方向：逐项和前一天比；方向明确时盖过温度差
    y = mk([("600001", 2, 93000), ("600002", 1, 93000)], zbr=40, yz={"600001": 10, "600003": 2}, chg=0.5)
    t = mk([("600001", 3, 93000), ("600002", 2, 93000), ("600004", 1, 93000), ("600005", 1, 93000)], zbr=10,
           yz={"600001": 10, "600002": 10, "600009": 1}, chg=2)
    y["zb"], t["zb"] = 2, 0
    sectors._temp(y, 50), sectors._temp(t, 50)
    dv, ch = sectors._sdir(t, y)
    assert dv > 15 and ch["涨停"] == 1 and ch["梯队"] == 1 and ch["涨跌"] == 1 and ch["晋级率"] == 1 and "龙头" not in ch
    assert sectors._sdir(y, t)[0] < -15 and sectors._sdir(t, None) == (None, {})
    assert sectors._stage(45, 50, t, 50, dv) == "发酵" and sectors._stage(45, 40, t, 50, -60) == "分歧"
    # 按顺序走，不跳
    seq = lambda raws: [st := None] and [st := sectors._next(st, r) for r in raws]
    assert seq(["冰点", "启动", "发酵", "退潮", "退潮"]) == ["冰点", "启动", "发酵", "分歧", "退潮"]
    assert seq(["高潮", "退潮", "高潮", "分歧", "退潮", "分歧", "冰点", "冰点", "启动", "退潮"]) == \
        ["高潮", "分歧", "高潮", "分歧", "退潮", "退潮", "冰点", "冰点", "启动", "冰点"]
    assert seq(["冰点", "高潮", "高潮", "高潮"]) == ["冰点", "启动", "发酵", "高潮"]
    order = sectors.STAGES
    ok_back = {("启动", "冰点"), ("分歧", "发酵"), ("分歧", "高潮")}
    for a in order:
        for raw in order:
            b = sectors._next(a, raw)
            step = (order.index(b) - order.index(a)) % 6
            assert step in (0, 1) or (a, b) in ok_back | {("发酵", "分歧"), ("退潮", "启动")}, (a, raw, b)
    # 龙头：认定、连板、跌停、换新龙头
    X = lambda zt=None, dt=(), zbx=None, yz=None: {"zt": zt or {}, "dt": set(dt), "zbx": zbx or {}, "yz": yz or {}, "chg": {}}
    L, old, ld = sectors._lead_step(None, X({"A": ("甲", 2, 93000, 1.0), "B": ("乙", 1, 92500, 2.0), "C": ("丙", 2, 94000, 3.0)}), "d1")
    assert old is None and ld["name"] == "甲" and ld["new"]                     # 同样 2 板，先封板的甲
    L, old, ld = sectors._lead_step(L, X({"A": ("甲", 3, 93000, 1.0)}), "d2")
    assert old["held"] and old["held_prev"] and ld["lb"] == 3 and L["top"] == 3
    assert sectors._decide("分歧", "分歧", old)[0] == "发酵"                    # 分歧里龙头连着两天封住 → 转一致
    L, old, ld = sectors._lead_step(L, X(dt=["A"]), "d3")
    assert old["fell"] and old["status"] == "跌停"
    assert sectors._decide("发酵", "发酵", old)[0] == "分歧" and sectors._decide("分歧", "发酵", old)[0] == "退潮"
    L, old, ld = sectors._lead_step(L, X({"B": ("乙", 2, 93000, 1.0)}, yz={"A": -3.0}), "d4")
    assert old["status"] == "调整" and old["chg"] == -3.0 and ld["name"] == "乙" and ld["new"] and ld["prev"]["name"] == "甲"
    L, old, ld = sectors._lead_step({"code": "A", "name": "甲", "since": "d1", "top": 3, "off": 1, "held": False}, X(dt=["A"]), "d5")
    assert not old["fell"] and old["bu"] and sectors._decide("冰点", "启动", old)[0] == "启动"     # 老龙头补跌不压新一波
    # 龙二、龙三：排除排在前面的龙头后认定；被排除的那只（升上去了）这一位重新认定
    L2, o2, l2 = sectors._lead_step(None, X({"A": ("甲", 3, 93000, 1.0), "B": ("乙", 2, 93000, 1.0)}), "d1", {"A"})
    assert l2["name"] == "乙"
    L2, o2, l2 = sectors._lead_step(L2, X({"B": ("乙", 3, 93000, 1.0), "C": ("丙", 2, 93000, 1.0)}), "d2", {"B"})
    assert l2["name"] == "丙" and o2 is None
    # 龙头分按龙一 17、龙二 5、龙三 3 分；龙二倒下扣 3
    three = mk([("600001", 5, 93000), ("600002", 3, 93000), ("600003", 2, 93000)])
    three["_leads"] = [(None, {"code": "600001", "status": "连板", "lb": 5}), (None, {"code": "600002", "status": "连板", "lb": 3}),
                       ({"code": "600009", "status": "跌停", "fell": True, "held": False, "held_prev": True}, None)]
    sectors._temp(three, 50)
    assert three["parts"]["龙头"] == round(17 * 23 / 25 + 5 * 13.7 / 25, 1) and three["parts"]["龙头倒下"] == -2 and three["parts"]["梯队"] == 2.9     # 600003 不是龙头，算梯队
    # 手动指定：从它这一轮连板的第一天起；没涨停过就从指定那天起
    dd = [(f"d{i}", {"_x": {"zt": z}}) for i, z in enumerate([{}, {"A": ("甲", 1, 0, 0)}, {"A": ("甲", 2, 0, 0)}, {}, {}])]
    assert sectors._manual_start(("A", "d4"), dd) == 1 and sectors._manual_start(("B", "d3"), dd) == 3
    held_once = {"name": "乙", "fell": False, "held": True, "held_prev": False, "status": "连板", "chg": None}
    assert sectors._decide("分歧", "退潮", held_once)[0] == "分歧"              # 龙头还封住，先不算退潮
    assert sectors._lim("300001") == 20 and sectors._lim("688001") == 20 and sectors._lim("600001", "*ST某某") == 5 and sectors._lim("830001") == 30


def test_market_mood(app_env, monkeypatch):
    """大盘情绪：七项温度、和前一天比的方向、按顺序走的阶段。"""
    import datetime as dt
    from app import marketmood as mm, pools
    days = [str(dt.date(2026, 11, 2) + dt.timedelta(days=i)) for i in range(60)]
    days = [d for d in days if dt.date.fromisoformat(d).weekday() < 5][:30]
    vols = {d: (1000.0, 3000.0 + i) for i, d in enumerate(days)}
    monkeypatch.setattr(mm, "_vols", lambda: vols)
    monkeypatch.setattr(mm, "_breadth", lambda d, p: p.get("mk"))
    mm._mem.clear()

    def pool(zt, dt_, zb, lb, yz_prem, promo, big=0, up=None):
        z = [[f"6{i:05d}", f"股{i}", lb if i == 0 else 1, 93000, 1.0] for i in range(zt)]
        yz = [[f"6{i:05d}" if i < promo else f"7{i:05d}", -6.0 if i < big else yz_prem] for i in range(40)]
        out = {"v": 2, "zt": z, "dt": [f"8{i:05d}" for i in range(dt_)], "zb": [f"9{i:05d}" for i in range(zb)], "yz": yz}
        if up is not None:
            out["mk"] = {"up": up, "flat": 100, "down": 5000 - up}
        return out
    seq = [pool(30, 30, 30, 2, -3, 2, 15), pool(25, 40, 25, 2, -4, 1, 20), pool(60, 5, 15, 3, 2, 10, up=3500),
           pool(110, 2, 15, 5, 4, 14, up=4000), pool(160, 0, 10, 7, 6, 16, up=4200), pool(70, 15, 40, 4, 0, 4, 10, up=2000)]
    use = {d: p for d, p in zip([d for d in days if d >= "2026-11-23"][:len(seq)], seq)}
    monkeypatch.setattr(pools, "get", lambda d: use.get(d))
    r = mm.mood()
    st = [h["stage"] for h in r["hist"]]
    assert st[0] in ("冰点", "退潮") and st[2] == "启动" and st[-1] == "分歧", st
    assert "高潮" in st or "发酵" in st
    h = r["hist"]
    assert h[2]["dir"] > 15 and h[-1]["dir"] < -15 and h[-1]["ch"]["涨停"] == -1 and h[2]["ch"]["跌停"] == 1
    assert set(h[3]["parts"]) == {"涨停", "高度", "接力", "炸板", "成交", "涨跌", "跌停"} and h[0]["parts"]["跌停"] < 0
    assert h[1]["up"] is None and h[1]["parts"]["涨跌"] == 7.5 and h[3]["up"] == 78.4
    assert r["advice"] and r["trail"][-1][1] == r["stage"]
    # 复盘页按文章日期看那一天的大盘情绪（和它前一天比）
    d3 = h[3]["date"]
    r3 = mm.mood(d3)
    assert r3["date"] == d3 and r3["today"]["temp"] == h[3]["temp"] and r3["prev"]["date"] == h[2]["date"]
    assert mm.mood("2026-11-01")["error"]
    # 推送开头带上大盘情绪
    from app import push
    head = push.review_head(d3)
    assert f"大盘情绪：{h[3]['stage']} {h[3]['temp']}°" in head and "涨停 110" in head


def test_new_sector_synth_when_em_kline_down(app_env, monkeypatch):
    """新加的板块库里没日K、东方财富日K又断连：用成分股日K等权合成（est=1），能正常添加；东方财富恢复后整段换成真数据。"""
    import pandas as pd
    from app import datasource, db, market, sectors
    sectors_ = _fake_em(monkeypatch)
    real_get = sectors_._get

    def down(hosts, path, params):
        if path.endswith("kline/get") and params["secid"].startswith("90."):
            raise sectors.SectorError("东方财富不可用（kline）：RemoteProtocolError")
        return real_get(hosts, path, params)
    monkeypatch.setattr(sectors, "_get", down)
    monkeypatch.setattr(sectors, "_dc_members", lambda c: [(f"60000{i}.SH", f"成分{i}") for i in range(6)])
    days = [str(d.date()) for d in pd.bdate_range(end=pd.Timestamp(sectors._expected_date()), periods=120)]

    class Src:
        def daily(self, sym, start, end=None):
            k = int(sym[5])
            c = [10 * (1 + 0.001 * (k + 1)) ** i for i in range(len(days))]
            df = pd.DataFrame({"date": days, "open": c, "high": [x * 1.01 for x in c], "low": [x * 0.99 for x in c], "close": c, "amount": 1e8})
            df["is_live"] = False
            return df[df.date >= start].reset_index(drop=True), {}
    monkeypatch.setattr(datasource, "_SRC", Src())
    from app import quant

    def no_direct(*a, **k):
        raise quant.QuantError("新浪日K为空")
    monkeypatch.setattr(quant, "_fallback_kline", no_direct)       # 新浪 / 腾讯直连取不到，退到主数据源
    a = client(app_env, "admin", "Admin1234")
    a.get("/api/sectors/catalog")
    r = a.post("/api/sectors", json={"code": "BK1003", "tier": 2})
    assert r.status_code == 200, r.text
    n = db.q1("SELECT COUNT(*) n, MIN(est) e FROM board_bar WHERE code='BK1003'")
    assert n["n"] >= 100 and n["e"] == 2
    last2 = db.q("SELECT close FROM board_bar WHERE code='BK1003' ORDER BY date DESC LIMIT 2")
    assert last2[0]["close"] > last2[1]["close"]            # 成分股都在涨，合成的板块也在涨
    assert a.get("/api/sectors/BK1003").status_code == 200
    # 东方财富恢复：收盘取 60 天时发现前面是合成的，整段换成真数据
    monkeypatch.setattr(sectors, "_get", real_get)
    sectors.fetch_bars("BK1003", lmt=60)
    assert db.q1("SELECT COUNT(*) n FROM board_bar WHERE code='BK1003' AND est>0")["n"] == 0, db.q("SELECT date, est FROM board_bar WHERE code='BK1003' ORDER BY date DESC LIMIT 3")
    assert market  # noqa


def test_close_job_does_not_wait_for_halted(app_env, monkeypatch):
    """收盘等数据：当天停牌 / 没成交的股票不等（以前一只停牌会让所有人等到 19:00）；有数据的先算。"""
    from app import config, db, jobs, quotes
    a = client(app_env, "admin", "Admin1234")
    for code in ("600519", "000001"):
        a.post("/api/watchlist", json={"code": code})
    day = app_env["today"]
    monkeypatch.setenv("TSIGNAL_TODAY", day)
    config.reload()
    real = jobs._has_final_bar
    monkeypatch.setattr(jobs, "_has_final_bar", lambda s, d: "none" if s == "000001.SZ" else real(s, d))
    monkeypatch.setattr(quotes, "get", lambda syms: {s: {"price": 10, "time": day + " 15:00:00", "halted": s == "000001.SZ"} for s in syms})
    slept = []
    monkeypatch.setattr(jobs.time, "sleep", lambda x: slept.append(x))
    rid = jobs.run_close(wait=True, deadline=(23, 59), interval=1)
    st = db.q1("SELECT * FROM run_step WHERE run_id=? AND step='等待数据'", (rid,))
    assert not slept and st["status"] == "ok" and "停牌" in st["note"], st


def test_close_and_market_jobs_are_split(app_env, monkeypatch):
    """收盘任务只管自选股（等数据、算分、推送、日报）；板块 / 量化结算在 15:35 的市场任务里，不等自选股数据。
    算分写库时有忙碌标记（部署只等这一段），任务结束标记删除。"""
    import os
    from app import config, db, jobs, store
    a = client(app_env, "admin", "Admin1234")
    a.post("/api/watchlist", json={"code": "600519"})
    monkeypatch.setenv("TSIGNAL_TODAY", app_env["today"])
    config.reload()
    seen = []
    real = store.refresh
    monkeypatch.setattr(store, "refresh", lambda s, **k: (seen.append(os.path.exists(jobs._busy_path())), real(s, **k))[1])
    rid = jobs.run_close(wait=False)
    steps = {r["step"] for r in db.q("SELECT step FROM run_step WHERE run_id=?", (rid,))}
    assert "算分与信号" in steps and not steps & {"量化交易", "双涨停", "板块", "证券列表", "板块数据导出"}, steps
    assert seen and all(seen) and not os.path.exists(jobs._busy_path())
    mid = jobs.run_market()
    run = db.q1("SELECT * FROM run WHERE id=?", (mid,))
    assert run["task"] == "market" and run["status"] == "ok", run
    assert not os.path.exists(jobs._busy_path())


def test_restarted_job_takes_over_and_market_runs_once(app_env, monkeypatch):
    """部署后重启的收盘任务把旧的 running 记录标成“被接替”；市场任务一天只跑一次（force 除外）。"""
    from app import config, db, jobs
    monkeypatch.setenv("TSIGNAL_TODAY", app_env["today"])
    config.reload()
    old = jobs.Run("close")
    new = jobs.Run("close")
    assert db.q1("SELECT status FROM run WHERE id=?", (old.id,))["status"] == "skipped"
    assert db.q1("SELECT status FROM run WHERE id=?", (new.id,))["status"] == "running"
    a = jobs.run_market()
    assert jobs.run_market() == a
    assert jobs.run_market(force=True) != a


def test_perf_indicators_live_vs_backtest_and_freeze(app_env, monkeypatch):
    """指标表现：按上线日分成回测 / 上线后两段；收盘冻结当天信号，已冻结的不再变；规则改了能看出漂移。"""
    from app import config, db, jobs, perf
    a = client(app_env, "admin", "Admin1234")
    for code in ("600519", "000001", "300750"):
        a.post("/api/watchlist", json={"code": code})
    monkeypatch.setenv("TSIGNAL_TODAY", app_env["today"])
    config.reload()
    jobs.run_close(wait=False)
    dates = app_env["src"].bars("600519.SH").date
    L = dates.iloc[-120]
    db.put_setting("live_since", {k: L for k in ("chan", "composite", "meanrev", "pattern", "chan2", "chanchip")})
    r = a.get("/api/perf/indicators?scope=mine").json()
    row = next(x for x in r["rows"] if x["indicator"] == "chan")
    assert row["main"] and row["live_since"] == L and row["bt"]["pairs"] > 0
    allp = a.get("/api/leaderboard?period=all&scope=mine").json()
    assert row["bt"]["pairs"] + row["live"]["pairs"] <= next(x for x in allp["rows"] if x["indicator"] == "chan")["pairs"]
    assert row["verdict"] in ("few", "same", "worse", "better", "na")
    # 冻结：上线以来的信号都存下，今天的记 live；再跑不重复
    assert db.q1("SELECT COUNT(*) n FROM sig_live")["n"] > 0          # 收盘任务冻结过（当时上线日还是今天）
    assert perf.freeze() > 0 and perf.freeze() == 0                      # 上线日提前后补上之前的；再跑不重复
    # 冻结后“规则改了”：删掉一条冻结的 live 信号在重放里的对应，漂移里能数出来
    db.ex("UPDATE sig_live SET src='live' WHERE rowid IN (SELECT rowid FROM sig_live WHERE indicator='chan' ORDER BY date DESC LIMIT 1)")
    f = db.q1("SELECT * FROM sig_live WHERE indicator='chan' AND src='live' ORDER BY date DESC LIMIT 1")
    db.ex("DELETE FROM signal WHERE symbol=? AND indicator='chan' AND date=? AND side=?", (f["symbol"], f["date"], f["side"]))
    d = perf.drift(["600519.SH", "000001.SZ", "300750.SZ"], "chan", L)
    assert d["gone"] >= 1 and d["live"] >= 1
    assert a.get("/board.html").status_code == 200


def test_intraday_halted_not_missing(app_env, monkeypatch):
    """14:30：没有实时K线但行情显示今天停牌的，算停牌不算缺。"""
    from app import config, db, jobs, quotes
    a = client(app_env, "admin", "Admin1234")
    a.post("/api/watchlist", json={"code": "600519"})
    a.post("/api/watchlist", json={"code": "000001"})
    last = app_env["today"]
    nxt = (pd.Timestamp(last) + pd.offsets.BDay(1)).strftime("%Y-%m-%d")
    monkeypatch.setenv("TSIGNAL_TODAY", nxt)
    config.reload()
    src = app_env["src"]
    prev = src.bars("600519.SH").iloc[-1]
    src.live["600519.SH"] = {"date": nxt, "open": prev.close, "high": prev.close, "low": prev.close, "close": prev.close, "amount": prev.amount}
    monkeypatch.setattr(quotes, "get", lambda syms: {s: {"halted": True, "time": nxt + " 14:30:00"} for s in syms})
    rid = jobs.run_intraday()
    st = db.q1("SELECT status, note FROM run_step WHERE run_id=? AND step='取实时行情'", (rid,))
    assert st["status"] == "ok" and "1/1" in st["note"] and "停牌" in st["note"], st


def test_intraday_two_slots():
    """盘中预警一天两场：11:00 和 14:30，推送各记各的（互不挡）。"""
    import datetime as dt
    from app import jobs
    assert jobs.intraday_slot(dt.datetime(2026, 12, 23, 11, 0, 3)) == ("11:00", "intraday_am")
    assert jobs.intraday_slot(dt.datetime(2026, 12, 23, 14, 30, 2)) == ("14:30", "intraday")
    import inspect
    from app import push
    assert "slot" in inspect.signature(push.build_intraday).parameters


def test_watch_groups(app_env):
    a = client(app_env, "admin", "Admin1234")
    assert a.post("/api/watch-groups", json={"name": "半导体"}).status_code == 200
    assert a.post("/api/watch-groups", json={"name": "半导体"}).status_code == 409
    assert a.post("/api/watch-groups", json={"name": "未分组"}).status_code == 400
    assert a.post("/api/watch-groups", json={"name": "  "}).status_code == 400
    a.post("/api/watch-groups", json={"name": "观察"})
    a.post("/api/watchlist", json={"code": "600519", "group": "半导体"})
    a.post("/api/watchlist", json={"code": "000001"})
    g = a.get("/api/watch-groups").json()
    assert [x["name"] for x in g["groups"]] == ["半导体", "观察"] and g["groups"][0]["count"] == 1 and g["ungrouped"] == 1 and g["total"] == 2
    assert a.put("/api/watchlist/000001.SZ", json={"group": "新组"}).json()["ok"]          # 放进不存在的组：自动建
    assert "新组" in [x["name"] for x in a.get("/api/watch-groups").json()["groups"]]
    assert a.put("/api/watch-groups/半导体", json={"name": "芯片"}).json()["name"] == "芯片"
    rows = {r["symbol"]: r for r in a.get("/api/watchlist").json()["rows"]}
    assert rows["600519.SH"]["group"] == "芯片"
    assert a.put("/api/watch-groups", json={"names": ["新组", "芯片", "观察"]}).json()["ok"]
    assert [x["name"] for x in a.get("/api/watch-groups").json()["groups"]] == ["新组", "芯片", "观察"]
    assert a.delete("/api/watch-groups/芯片").json()["moved"] == 1
    rows = {r["symbol"]: r for r in a.get("/api/watchlist").json()["rows"]}
    assert rows["600519.SH"]["group"] == ""
    assert a.put("/api/watchlist/300750.SZ", json={"group": "x"}).status_code == 404


def test_quant_positions_get_daily_bars(app_env):
    """量化模拟账户的持仓股（不在任何人的自选 / 持仓里）也补日K、进 universe，个股详情页能打开。"""
    from app import db, jobs, store
    a = client(app_env, "admin", "Admin1234")
    db.ex("INSERT INTO q_pos(account_id, symbol, shares, cost_total, buy_date, buy_px) VALUES(1, '000001.SZ', 1000, 10000, '2026-12-22', 10)")
    assert "000001.SZ" in store.quant_symbols()
    assert "000001.SZ" not in store.universe()                       # 还没补日K
    assert a.get("/api/stocks/000001.SZ").status_code == 404
    r = a.post("/api/admin/quant/ensure-bars").json()
    assert r["added"] == ["000001.SZ"] and not r["failed"]
    assert "000001.SZ" in store.universe()
    assert db.q1("SELECT COUNT(*) n FROM bars WHERE symbol='000001.SZ'")["n"] > 100
    d = a.get("/api/stocks/000001.SZ").json()
    assert d["bars"] and d["scores"]
    assert jobs.ensure_quant_data()["added"] == []                    # 已补过：不重复
