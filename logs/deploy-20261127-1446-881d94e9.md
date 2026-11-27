# 部署 881d94e9 · 2026-11-27 14:46:53 · failure

提交：信号改为双向做T：正T（先卖后买）+ 反T（先买后卖），严格成对；一轮最长 15 个交易日

- 状态机：空闲 / 正T 等买回 / 反T 等卖出，一次只做一对，平仓当天不开新的一对

## 部署输出

```
...........................                                              [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 10 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 10 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
27 passed, 23 warnings in 16.52s
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）
ERROR tests/test_signals.py
!!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
1 warning, 1 error in 0.80s
```

## 服务器状态

```
版本：1e82a6ec8b0ab250e18eb16c0c44f0d74d2a62cc
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                            LEFT LAST                           PASSED UNIT                   ACTIVATES
Fri 2026-11-27 15:30:00 CST    43min -                                   - tsignal-close.timer    tsignal-close.service
Fri 2026-11-27 20:30:00 CST 5h 43min -                                   - tsignal-backup.timer   tsignal-backup.service
Mon 2026-11-30 14:30:00 CST   2 days Fri 2026-11-27 14:30:01 CST 16min ago tsignal-intraday.timer tsignal-intraday.service

3 timers listed.

最近任务日志：
[intraday] 交易日检查 ok 
[intraday] 取实时行情 ok 10/10
[intraday] 估算分 ok 0 条预警
[intraday] 推送 skipped 没有预警
ok 

/dev/vda2        40G   38G  440M  99% /
Mem:            3723        1521        1005           3        1478        2201
```
