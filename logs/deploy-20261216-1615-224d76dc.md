# 部署 224d76dc · 2026-12-16 16:15:35 · cancelled

提交：停牌判断：只认当天的停牌，或最新行情还停在以前的日子（GitHub 上有真实行情时测试误判）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
....................................................................     [100%]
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
68 passed, 87 warnings in 139.27s (0:02:19)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）
磁盘剩余 6.4G（已用 84%）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
68 passed, 87 warnings in 121.67s (0:02:01)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
收盘任务正在运行，等待中……
```

## 服务器状态

```
版本：73a1629e5f42cb88d277f3def0f168ac19fba9ab
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                            LEFT LAST                              PASSED UNIT                        ACTIVATES
Wed 2026-12-16 17:10:00 CST    54min Tue 2026-12-15 17:40:00 CST      22h ago tsignal-sector-export.timer tsignal-sector-export.service
Wed 2026-12-16 18:00:30 CST 1h 44min Tue 2026-12-15 21:55:30 CST      18h ago tsignal-feed.timer          tsignal-feed.service
Wed 2026-12-16 20:30:00 CST 4h 14min Tue 2026-12-15 20:30:00 CST      19h ago tsignal-backup.timer        tsignal-backup.service
Thu 2026-12-17 09:00:05 CST      16h Wed 2026-12-16 14:59:05 CST 1h 16min ago tsignal-quant-tick.timer    tsignal-quant-tick.service
Thu 2026-12-17 14:30:00 CST      22h Wed 2026-12-16 14:30:00 CST 1h 45min ago tsignal-intraday.timer      tsignal-intraday.service

最近任务日志：
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[sector_export] 导出 ok 2 个板块，已写进 Supabase
ok 
[intraday] 交易日检查 ok 
[intraday] 取实时行情 warn 24/25，缺 1 只
[intraday] 估算分 ok 13 条预警，按现价收盘会出 7 个信号
[intraday] 推送 ok 2 条
ok 
[close] 交易日检查 ok 
[close] 等待数据 running 0/25
[close] 等待数据 running 24/25 已有当天日K
[close] 等待数据 running 24/25 已有当天日K
[close] 等待数据 running 24/25 已有当天日K
[close] 等待数据 running 24/25 已有当天日K

/dev/vda2        40G   32G  6.4G  84% /
Mem:            3723        1380        1224           3        1404        2342
```
