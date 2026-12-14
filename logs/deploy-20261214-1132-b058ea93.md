# 部署 b058ea93 · 2026-12-14 11:32:21 · success

提交：自选：加自选时自动查 TRS 股票限制名单并提醒；自选列表加“TRS限制”列（管理员）

## 部署输出

```
..................................................................       [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 23 warnings
tests/test_dbl.py: 3 warnings
tests/test_quant.py: 11 warnings
tests/test_restricted.py: 3 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan dependencies instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).
          
    @app.on_event("startup")

tests/test_app.py: 23 warnings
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
66 passed, 83 warnings in 127.73s (0:02:07)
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
66 passed, 83 warnings in 98.39s (0:01:38)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 b058ea93ca3c53fef6dc5d152ae7f8a1df86a58c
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
NEXT                            LEFT LAST                            PASSED UNIT                     ACTIVATES
Mon 2026-12-14 11:33:05 CST      40s Mon 2026-12-14 11:32:05 CST    19s ago tsignal-quant-tick.timer tsignal-quant-tick.service
Mon 2026-12-14 14:30:00 CST 2h 57min Fri 2026-12-11 14:30:00 CST 2 days ago tsignal-intraday.timer   tsignal-intraday.service
Mon 2026-12-14 15:30:00 CST 3h 57min Fri 2026-12-11 15:30:00 CST 2 days ago tsignal-close.timer      tsignal-close.service
Mon 2026-12-14 18:00:30 CST       6h Fri 2026-12-11 21:55:30 CST 2 days ago tsignal-feed.timer       tsignal-feed.service
Mon 2026-12-14 20:30:00 CST       8h Sun 2026-12-13 20:30:00 CST    15h ago tsignal-backup.timer     tsignal-backup.service

最近任务日志：
ok 
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：RemoteProtocolError
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[sector_export] 导出 ok 2 个板块，已写进 Supabase
ok 
/srv/tsignal/backup/tsignal-20261212.db
/srv/tsignal/backup/tsignal-20261213.db
2026-12-14 09:30:06 到价提醒 1 条

/dev/vda2        40G   31G  6.9G  82% /
Mem:            3723        1495        1363           3        1157        2227
```
