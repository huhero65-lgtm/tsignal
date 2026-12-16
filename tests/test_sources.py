"""腾讯行情解析、证券列表联想。全部离线（httpx MockTransport）。"""
import json

import httpx
import pytest

from app import datasource, instruments, market


def _tencent_handler(pages):
    """pages: {end_param: rows}；按请求里的 end 参数返回对应页。"""
    def h(req):
        param = req.url.params["param"]
        key, _day, start, end, n, fq = param.split(",")
        rows = pages[end]
        return httpx.Response(200, json={"code": 0, "data": {key: {"qfqday": rows, "qt": {key: ["1", "贵州茅台", "600519"]}}}})
    return h


def test_tencent_daily_parses_and_pages(env, monkeypatch):
    src = datasource.TencentSource()
    monkeypatch.setattr(src, "PAGE", 3)
    p1 = [["2024-01-04", "10", "11", "11.5", "9.5", "100"], ["2024-01-05", "11", "12", "12.5", "10.5", "200"],
          ["2024-01-08", "12", "11", "12.2", "10.8", "300", {"nd": "x"}]]
    p0 = [["2024-01-02", "9", "9.5", "9.8", "8.9", "50"], ["2024-01-03", "9.5", "10", "10.2", "9.4", "60"]]
    src.http = httpx.Client(transport=httpx.MockTransport(_tencent_handler({"": p1, "2024-01-03": p0})))
    df, meta = src.daily("600519.SH", "2024-01-02")
    assert meta["name"] == "贵州茅台"
    assert df.date.tolist() == ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-08"]
    r = df.iloc[2]                       # 腾讯顺序：日期、开、收、高、低、量
    assert (r.open, r.close, r.high, r.low) == (10, 11, 11.5, 9.5)
    assert r.amount == pytest.approx(100 * 100 * (10 + 11 + 11.5 + 9.5) / 4)
    assert not df.is_live.any()          # “今天”是假数据最后一天，不是这些日期


def test_tencent_marks_today_live_during_session(env, monkeypatch):
    import datetime as dt
    src = datasource.TencentSource()
    today = env["today"]
    rows = [["2000-01-04", "9", "9.5", "9.8", "8.9", "50"], [today, "9.5", "10", "10.2", "9.4", "60"]]
    src.http = httpx.Client(transport=httpx.MockTransport(_tencent_handler({"": rows})))
    d = dt.date.fromisoformat(today)
    monkeypatch.setattr(market, "now", lambda: dt.datetime.combine(d, dt.time(14, 30)))
    df, _ = src.daily("600519.SH", "2000-01-01")
    assert df.is_live.tolist() == [False, True]
    monkeypatch.setattr(market, "now", lambda: dt.datetime.combine(d, dt.time(15, 5)))
    df, _ = src.daily("600519.SH", "2000-01-01")
    assert df.is_live.tolist() == [False, False]


def test_tencent_errors_are_source_errors(env):
    src = datasource.TencentSource()
    src.http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"code": 0, "data": {}})))
    with pytest.raises(datasource.SourceError):
        src.daily("600519.SH", "2024-01-01")


def test_instruments_fetch_and_search(env, monkeypatch):
    monkeypatch.setattr(instruments, "MIN_ITEMS", 1)
    pages = {
        ("stock", 1): [{"f12": "600519", "f13": 1, "f14": "贵州茅台"}, {"f12": "600030", "f13": 1, "f14": "中信证券"},
                       {"f12": "000001", "f13": 0, "f14": "平安银行"}],
        ("stock", 2): [{"f12": "920992", "f13": 0, "f14": "中科美菱"}, {"f12": "600036", "f13": 1, "f14": "招商银行"},
                       {"f12": "300750", "f13": 0, "f14": "宁德时代"}],
        ("etf", 1): [{"f12": "510300", "f13": 1, "f14": "沪深300ETF华泰柏瑞"}, {"f12": "600519", "f13": 1, "f14": "重复"}],
    }

    def h(req):
        if "sina" in req.url.host:                       # 新浪不可用 → 改用东方财富
            return httpx.Response(503)
        kind = "etf" if "MK0021" in req.url.params["fs"] else "stock"
        pn = int(req.url.params["pn"])
        total = 6 if kind == "stock" else 2
        return httpx.Response(200, json={"data": {"total": total, "diff": pages.get((kind, pn), [])}})

    items = instruments.fetch_all(http=httpx.Client(transport=httpx.MockTransport(h)), page_size=3)
    syms = {s for s, *_ in items}
    assert {"600519.SH", "000001.SZ", "920992.BJ", "510300.SH"} <= syms and len(items) == 7
    instruments.save(items)
    s = lambda q: [x["symbol"] for x in instruments.search(q)]
    assert s("gzmt") == ["600519.SH"]                    # 拼音首字母
    assert s("茅台") == ["600519.SH"]                    # 名称
    assert s("600519") == ["600519.SH"]                  # 代码
    assert s("6005")[0] == "600519.SH"                   # 代码前缀
    assert s("sh600519") == ["600519.SH"]
    assert s("yh") == ["000001.SZ", "600036.SH"]         # 银行：多音字取 hang
    assert s("300")[0] == "300750.SZ"                    # 数字：股票在 ETF 前
    assert "510300.SH" in s("300etf")
    assert instruments.search("hs300")[0]["kind"] == "etf"
    instruments.save(items + [("300088.SZ", "300088", "长信科技", "stock"), ("600900.SH", "600900", "长江电力", "stock")])
    assert s("cxkj") == ["300088.SZ"] and s("zxkj") == ["300088.SZ"]   # 多音字两种读音都能搜到
    assert s("cjdl") == ["600900.SH"]
    assert instruments.search("cxkj")[0]["abbr"] == "cxkj"
    assert not instruments.is_stale()


def test_search_api_uses_list_and_allows_raw_code(env):
    from fastapi.testclient import TestClient
    from app import auth, main
    auth.create_user("admin", "张三", "admin", "Admin1234", must_change=False)
    c = TestClient(main.create_app())
    assert c.post("/api/auth/login", json={"username": "admin", "password": "Admin1234"}).status_code == 200
    instruments.save([("600519.SH", "600519", "贵州茅台", "stock")])
    r = c.get("/api/search", params={"q": "gzmt"}).json()
    assert [x["symbol"] for x in r["results"]] == ["600519.SH"]
    r = c.get("/api/search", params={"q": "000002"}).json()      # 列表里没有，按代码直接给出
    assert [x["symbol"] for x in r["results"]] == ["000002.SZ"]
    assert market.to_symbol("920992") == "920992.BJ"


def test_instruments_from_sina(env, monkeypatch):
    monkeypatch.setattr(instruments, "MIN_ITEMS", 1)
    data = {("hs_a", 1): [{"symbol": "bj920000", "name": "安徽凤凰"}, {"symbol": "sh600519", "name": "贵州茅台"}],
            ("hs_a", 2): [{"symbol": "sz000001", "name": "平安银行"}],
            ("etf_hq_fund", 1): [{"symbol": "sh510300", "name": "沪深300ETF华泰柏瑞"}]}

    def h(req):
        rows = data.get((req.url.params["node"], int(req.url.params["page"])))
        return httpx.Response(200, text="null" if rows is None else json.dumps(rows, ensure_ascii=False))

    items = instruments.fetch_all(http=httpx.Client(transport=httpx.MockTransport(h)), page_size=2)
    assert sorted(s for s, *_ in items) == ["000001.SZ", "510300.SH", "600519.SH", "920000.BJ"]
    assert dict((s, k) for s, c, n, k in items)["510300.SH"] == "etf"


def test_instruments_incomplete_list_is_rejected(env):
    def h(req):
        if "sina" in req.url.host:
            return httpx.Response(200, text=json.dumps([{"symbol": "sh600519", "name": "贵州茅台"}]))
        return httpx.Response(200, json={"data": {"total": 0, "diff": []}})
    with pytest.raises(RuntimeError, match="只有"):
        instruments.fetch_all(http=httpx.Client(transport=httpx.MockTransport(h)))


def test_smartbox_parsing():
    body = r'v_hint="jj~006005~\u8bfa\u5b89~na~KJ^sh~600519~\u8d35\u5dde\u8305\u53f0~gzmt~GP-A^sz~399401~\u4e2d\u5c0f\u76d8~zxp~ZS^sh~510300~300ETF~hs300etf~ETF^hk~01797~X~dfzx~GP"'
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=body)))
    res = instruments.smartbox("x", http=http)
    assert [(x["symbol"], x["name"], x["kind"]) for x in res] == [("600519.SH", "贵州茅台", "stock"), ("510300.SH", "300ETF", "etf")]


def test_list_filter_by_code_name_abbr(env):
    instruments.save([("300088.SZ", "300088", "长信科技", "stock")])
    rows = instruments.fill_abbr([{"symbol": "300088.SZ", "name": "长信科技"}, {"symbol": "600519.SH", "name": "贵州茅台"}])
    assert rows[1]["abbr"].split("|")[0] == "gzmt"              # 不在证券列表的按名称现算
    m = lambda q: [r["symbol"] for r in rows if instruments.matches(r, q)]
    assert m("cxkj") == ["300088.SZ"] and m("zxkj") == ["300088.SZ"]
    assert m("茅台") == ["600519.SH"] and m("6005") == ["600519.SH"] and m("gz") == ["600519.SH"]
    assert m("") == ["300088.SZ", "600519.SH"]
    assert instruments.text_abbr("张三") == "zs"


def test_quotes_parse_and_api(env, monkeypatch):
    from app import quotes
    body = ('v_sh600519="1~贵州茅台~600519~1464.50~1469.00~1469.99~21173~1~1~1464.50~4~1~2~1~1~1~1~1~1~1~1~1~2~1~2~1~24~1~1~~'
            '20261127132757~-4.50~-0.31~1473.88~1452.99~x"; v_sz000002="51~万科A~000002~0.00~6.50~0.00~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~~'
            '20261127132757~0~0~0~0~x"; v_sz301611="51~珂玛科技~301611~78.42~78.42~0.00~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~~'
            '20261216161442~0.00~0.00~0.00~0.00~x";')
    q = quotes.parse(body)
    assert q["301611.SZ"]["halted"] and q["301611.SZ"]["price"] == 78.42       # 现价=昨收、今开 0、成交量 0 也是停牌
    assert q["600519.SH"]["price"] == 1464.5 and round(q["600519.SH"]["chg"], 5) == round(1464.5 / 1469 - 1, 5)
    assert q["600519.SH"]["time"] == "2026-11-27 13:27:57"
    assert q["000002.SZ"]["halted"] and q["000002.SZ"]["price"] == 6.5 and q["000002.SZ"]["chg"] is None
    import datetime as dt
    assert quotes.session_open(dt.datetime(2026, 11, 27, 13, 30)) and not quotes.session_open(dt.datetime(2026, 11, 27, 12, 0))
    assert not quotes.session_open(dt.datetime(2026, 11, 28, 10, 0))          # 周六


def test_minute_parse_units():
    from app import minutes
    js = {"data": {"sh603613": {"m1": [["202611301500", "16.34", "16.35", "16.36", "16.33", "534.00", {}, "0.74"]]}},
          }
    r = minutes.parse("603613.SH", "m1", js)
    assert r == [("603613.SH", "m1", "2026-11-30 15:00", 16.34, 16.36, 16.33, 16.35, 53400.0)]
    js2 = {"data": {"sh688228": {"m5": [["202611301500", "79.0", "79.1", "79.2", "78.9", "1000", {}, "1"]]}}}
    assert minutes.parse("688228.SH", "m5", js2)[0][-1] == 1000.0     # 科创板单位已是股


def test_tencent_fills_today_from_quote_after_close(env, monkeypatch):
    """备用来源：15:05 后腾讯日K还没有今天，用收盘行情补；昨收对不上（除权）、停牌、15:05 前都不补。"""
    import datetime as dt
    from app import quotes
    today = env["today"]
    d = dt.date.fromisoformat(today)
    prev = str(market.prev_trading_day(d))
    src = datasource.TencentSource()
    rows = [["2000-01-04", "9", "9.5", "9.8", "8.9", "50"], [prev, "9.5", "10", "10.2", "9.4", "60"]]
    src.http = httpx.Client(transport=httpx.MockTransport(_tencent_handler({"": rows, today: rows})))
    q = {"price": 10.5, "prev_close": 10.0, "open": 10.1, "high": 10.8, "low": 9.9, "amount": 1.2e8,
         "time": today + " 15:00:03", "halted": False}
    monkeypatch.setattr(quotes, "get", lambda syms: {s: dict(q) for s in syms})
    monkeypatch.setattr(market, "now", lambda: dt.datetime.combine(d, dt.time(15, 6)))
    df, meta = src.daily("600519.SH", "2000-01-01")
    assert meta["today_from_quote"] and df.date.tolist()[-1] == today and not df.is_live.any()
    r = df.iloc[-1]
    assert (r.open, r.high, r.low, r.close, r.amount) == (10.1, 10.8, 9.9, 10.5, 1.2e8)
    # 15:05 前不补（腾讯日K一般 15:00 后就有）
    monkeypatch.setattr(market, "now", lambda: dt.datetime.combine(d, dt.time(15, 1)))
    df, meta = src.daily("600519.SH", "2000-01-01")
    assert not meta["today_from_quote"] and df.date.tolist()[-1] == prev
    monkeypatch.setattr(market, "now", lambda: dt.datetime.combine(d, dt.time(15, 6)))
    # 昨收和日K最后收盘对不上（今天除权）不补
    q["prev_close"] = 9.0
    assert not src.daily("600519.SH", "2000-01-01")[1]["today_from_quote"]
    # 停牌不补
    q.update(prev_close=10.0, halted=True)
    assert not src.daily("600519.SH", "2000-01-01")[1]["today_from_quote"]
    # 行情还是昨天的不补
    q.update(halted=False, time=prev + " 15:00:03")
    assert not src.daily("600519.SH", "2000-01-01")[1]["today_from_quote"]
    # 指定了 end（取历史区间）不补
    q.update(time=today + " 15:00:03")
    assert not src.daily("600519.SH", "2000-01-01", today)[1].get("today_from_quote")
