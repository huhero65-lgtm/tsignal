# 部署 04668701 · 2026-12-08 13:07:39 · success

提交：缠论加“涨离10日线15%先卖”：空闲时收盘高于10日线15%开正T，回到10日线×1.01买回（12-08起生效）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
....................................................                     [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 22 warnings
tests/test_quant.py: 10 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 22 warnings
tests/test_quant.py: 10 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
52 passed, 67 warnings in 70.53s (0:01:10)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）
磁盘剩余 8.0G（已用 79%）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
52 passed, 67 warnings in 86.95s (0:01:26)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 04668701fb1b7d9b47ce272dbeb1a5dec386b812
```

## 服务器状态

```
版本：04668701fb1b7d9b47ce272dbeb1a5dec386b812
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                            LEFT LAST                         PASSED UNIT                     ACTIVATES
Tue 2026-12-08 13:08:05 CST      20s Tue 2026-12-08 13:07:05 CST 39s ago tsignal-quant-tick.timer tsignal-quant-tick.service
Tue 2026-12-08 14:30:00 CST 1h 22min Mon 2026-12-07 14:30:01 CST 22h ago tsignal-intraday.timer   tsignal-intraday.service
Tue 2026-12-08 15:30:00 CST 2h 22min Mon 2026-12-07 15:30:01 CST 21h ago tsignal-close.timer      tsignal-close.service
Tue 2026-12-08 18:00:30 CST 4h 52min Mon 2026-12-07 21:55:30 CST 15h ago tsignal-feed.timer       tsignal-feed.service
Tue 2026-12-08 20:30:00 CST       7h Mon 2026-12-07 20:30:01 CST 16h ago tsignal-backup.timer     tsignal-backup.service

最近任务日志：
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：RemoteProtocolError
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[sector_export] 导出 ok 2 个板块，已写进 Supabase
ok 
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：RemoteProtocolError
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[sector_export] 导出 ok 2 个板块，已写进 Supabase
ok 
2026-12-08 09:30:06 到价提醒 1 条

/dev/vda2        40G   30G  8.0G  79% /
Mem:            3723        1194        1003           3        1818        2529
```
