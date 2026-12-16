# 部署 0be3d677 · 2026-12-16 16:01:52 · failure

提交：当天K线：个股页用实时行情补当天K线（浅色）；收盘等数据时停牌股不再拖住所有人、已到数据的先算

- stock.html：当天还没有正式日K（盘中或收盘任务未完成）时，按实时开高低收补一根浅色K线，悬停可看

## 部署输出

```
.....F..............................................................     [100%]
=================================== FAILURES ===================================
_________________ test_close_job_waits_and_alerts_when_no_data _________________

app_env = {'src': <conftest.FakeSource object at 0x7f15585d9100>, 'sent': [], 'today': '2022-12-30', 'app': <fastapi.applications.FastAPI object at 0x7f15585da5d0>}
monkeypatch = <_pytest.monkeypatch.MonkeyPatch object at 0x7f15585d99a0>

    def test_close_job_waits_and_alerts_when_no_data(app_env, monkeypatch):
        from app import config, db, jobs
        a = client(app_env, "admin", "Admin1234")
        a.post("/api/watchlist", json={"code": "600519"})
        last = app_env["today"]
        nxt = (pd.Timestamp(last) + pd.offsets.BDay(1)).strftime("%Y-%m-%d")
        monkeypatch.setenv("TSIGNAL_TODAY", nxt)              # 数据源没有这天的K线
        config.reload()
        rid = jobs.run_close(wait=False)
>       assert db.q1("SELECT status FROM run WHERE id=?", (rid,))["status"] == "failed"
E       AssertionError: assert 'ok' == 'failed'
E         
E         - failed
E         + ok

tests/test_app.py:149: AssertionError
----------------------------- Captured stderr call -----------------------------
[close] 交易日检查 ok 
[close] 等待数据 running 0/1
[close] 等待数据 running 0/0 已有当天日K（停牌不等：测试600519）
[close] 等待数据 ok 0/0（1 只停牌：测试600519）
[close] 算分与信号 ok 1 只
[close] 推送 skipped 今日无信号
[close] 排行榜 ok 
[close] 日报 ok 1/1 只
------------------------------ Captured log call -------------------------------
INFO     tsignal.jobs:jobs.py:32 [close] 交易日检查 ok 
INFO     tsignal.jobs:jobs.py:32 [close] 等待数据 running 0/1
INFO     tsignal.jobs:jobs.py:32 [close] 等待数据 running 0/0 已有当天日K（停牌不等：测试600519）
INFO     tsignal.jobs:jobs.py:32 [close] 等待数据 ok 0/0（1 只停牌：测试600519）
INFO     tsignal.jobs:jobs.py:32 [close] 算分与信号 ok 1 只
INFO     tsignal.jobs:jobs.py:32 [close] 推送 skipped 今日无信号
INFO     tsignal.jobs:jobs.py:32 [close] 排行榜 ok 
INFO     tsignal.jobs:jobs.py:32 [close] 日报 ok 1/1 只
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 25 warnings
tests/test_dbl.py: 3 warnings
tests/test_quant.py: 11 warnings
tests/test_restricted.py: 3 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan dependencies instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).
          
    @app.on_event("startup")

tests/test_app.py: 25 warnings
tests/test_dbl.py: 3 warnings
tests/test_quant.py: 11 warnings
tests/test_restricted.py: 3 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5037: DeprecationWarning: 
          on_event is deprecated, use lifespan dependencies instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
=========================== short test summary info ============================
FAILED tests/test_app.py::test_close_job_waits_and_alerts_when_no_data - AssertionError: assert 'ok' == 'failed'
  
  - failed
  + ok
1 failed, 67 passed, 87 warnings in 145.07s (0:02:25)
```
（取不到服务器状态）
