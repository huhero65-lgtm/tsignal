# 部署 f8dbdfdd · 2026-11-27 13:31:31 · success

提交：自选、详情页、跟踪中显示实时现价（腾讯行情，交易时段每 10 秒刷新）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
..........................                                               [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 9 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 9 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
26 passed, 21 warnings in 17.30s
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
26 passed, 21 warnings in 29.42s
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 f8dbdfdd667b239a79d80f7a87b9de3aeb944027
```

## 服务器状态

```
版本：f8dbdfdd667b239a79d80f7a87b9de3aeb944027
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                            LEFT LAST PASSED UNIT                   ACTIVATES
Fri 2026-11-27 14:30:00 CST    58min -         - tsignal-intraday.timer tsignal-intraday.service
Fri 2026-11-27 15:30:00 CST 1h 58min -         - tsignal-close.timer    tsignal-close.service
Fri 2026-11-27 20:30:00 CST       6h -         - tsignal-backup.timer   tsignal-backup.service

3 timers listed.

最近任务日志：

/dev/vda2        40G   38G  443M  99% /
Mem:            3723        1516        1051           3        1438        2206
```
