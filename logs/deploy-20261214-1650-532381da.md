# 部署 532381da · 2026-12-14 16:50:48 · failure

提交：板块热点：新加板块时东方财富日K断连，用成分股日K（腾讯）等权合成历史（est=2），东方财富恢复后整段换成真数据

## 部署输出

```
...................................................................      [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 24 warnings
tests/test_dbl.py: 3 warnings
tests/test_quant.py: 11 warnings
tests/test_restricted.py: 3 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan dependencies instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).
          
    @app.on_event("startup")

tests/test_app.py: 24 warnings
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
67 passed, 85 warnings in 186.53s (0:03:06)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）
磁盘剩余 6.9G（已用 82%）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
67 passed, 85 warnings in 106.10s (0:01:46)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
收盘任务正在运行，等待中……
✗ 收盘任务 60 分钟还没结束，这次不切换
```

## 服务器状态

```
版本：b058ea93ca3c53fef6dc5d152ae7f8a1df86a58c
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                            LEFT LAST                              PASSED UNIT                     ACTIVATES
Mon 2026-12-14 18:00:30 CST  1h 9min Fri 2026-12-11 21:55:30 CST   2 days ago tsignal-feed.timer       tsignal-feed.service
Mon 2026-12-14 20:30:00 CST 3h 39min Sun 2026-12-13 20:30:00 CST      20h ago tsignal-backup.timer     tsignal-backup.service
Tue 2026-12-15 09:00:05 CST      16h Mon 2026-12-14 14:59:05 CST 1h 51min ago tsignal-quant-tick.timer tsignal-quant-tick.service
Tue 2026-12-15 14:30:00 CST      21h Mon 2026-12-14 14:30:00 CST 2h 20min ago tsignal-intraday.timer   tsignal-intraday.service
-                                  - Mon 2026-12-14 15:30:00 CST 1h 20min ago tsignal-close.timer      tsignal-close.service

最近任务日志：
/srv/tsignal/backup/tsignal-20261213.db
2026-12-14 09:30:06 到价提醒 1 条
[intraday] 交易日检查 ok 
[intraday] 取实时行情 warn 24/25，缺 1 只
[intraday] 估算分 ok 15 条预警，按现价收盘会出 11 个信号
[intraday] 推送 ok 2 条
ok 
[close] 交易日检查 ok 
[close] 等待数据 running 0/25
[close] 等待数据 running 24/25 已有当天日K
[close] 等待数据 running 24/25 已有当天日K
[close] 等待数据 running 24/25 已有当天日K
[close] 等待数据 running 24/25 已有当天日K
[close] 等待数据 running 24/25 已有当天日K
[close] 等待数据 running 24/25 已有当天日K

/dev/vda2        40G   31G  6.9G  82% /
Mem:            3723        1473        1183           3        1359        2249
```
