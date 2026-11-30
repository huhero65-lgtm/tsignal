# 部署 e83cef85 · 2026-11-30 14:26:51 · failure

提交：新增“缠论×筹码”指标（只显示、上排行榜）与个股筹码分布卡片；流通股本存库并估算换手率

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
.F..........................                                             [100%]
=================================== FAILURES ===================================
___________________ test_multi_user_watchlists_and_isolation ___________________

app_env = {'src': <conftest.FakeSource object at 0x7ff06b125cd0>, 'sent': [], 'today': '2022-12-30', 'app': <fastapi.applications.FastAPI object at 0x7ff06b126090>}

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
>       assert all(x["short"] in ("量价", "回归", "缠论", "形态", "背驰") for x in p)
E       assert False
E        +  where False = all(<generator object test_multi_user_watchlists_and_isolation.<locals>.<genexpr> at 0x7ff063a7a810>)

tests/test_app.py:65: AssertionError
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 11 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 11 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
=========================== short test summary info ============================
FAILED tests/test_app.py::test_multi_user_watchlists_and_isolation - assert False
 +  where False = all(<generator object test_multi_user_watchlists_and_isolation.<locals>.<genexpr> at 0x7ff063a7a810>)
1 failed, 27 passed, 25 warnings in 43.56s
```
（取不到服务器状态）
