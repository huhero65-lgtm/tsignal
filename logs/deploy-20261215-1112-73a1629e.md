# 部署 73a1629e · 2026-12-15 11:12:26 · success

提交：板块点评数据：服务器 17:10/17:40 定时导出（收盘任务等数据会拖到 19:00、GitHub 定时常晚几小时）；加“立即取回”接口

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
67 passed, 85 warnings in 137.46s (0:02:17)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
Created symlink /etc/systemd/system/timers.target.wants/tsignal-sector-export.timer → /etc/systemd/system/tsignal-sector-export.timer.
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）
磁盘剩余 6.6G（已用 83%）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
67 passed, 85 warnings in 104.78s (0:01:44)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 73a1629e5f42cb88d277f3def0f168ac19fba9ab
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
NEXT                            LEFT LAST                         PASSED UNIT                        ACTIVATES
Tue 2026-12-15 11:13:05 CST      33s Tue 2026-12-15 11:12:05 CST 25s ago tsignal-quant-tick.timer    tsignal-quant-tick.service
Tue 2026-12-15 14:30:00 CST 3h 17min Mon 2026-12-14 14:30:00 CST 20h ago tsignal-intraday.timer      tsignal-intraday.service
Tue 2026-12-15 15:30:00 CST 4h 17min Mon 2026-12-14 15:30:00 CST 19h ago tsignal-close.timer         tsignal-close.service
Tue 2026-12-15 17:10:00 CST 5h 57min -                                 - tsignal-sector-export.timer tsignal-sector-export.service
Tue 2026-12-15 18:00:30 CST       6h Mon 2026-12-14 21:55:30 CST 13h ago tsignal-feed.timer          tsignal-feed.service

最近任务日志：
[close] 分钟线 ok 25/25 只，16000 行
板块日K失败 BK0917：东方财富不可用（kline）：RemoteProtocolError
[close] 板块 warn 0/1 个，2 个按成分股估算
东方财富日K断连，10 分钟内改用新浪 / 腾讯日K
[close] 量化交易 ok 净值 2,003 万，成交 0 笔，明日计划 2 条
[close] 双涨停 ok 净值 2,003 万，持仓 4 只；今天涨停 47 只，新连板 9，进入观察 3，买 1 笔、卖 0 笔
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[close] 板块数据导出 ok 1 个板块，已写进 Supabase
ok 
/srv/tsignal/backup/tsignal-20261214.db
2026-12-15 09:30:06 到价提醒 2 条
2026-12-15 09:30:06 quant-tick 成交 3 笔
2026-12-15 09:51:06 到价提醒 1 条

/dev/vda2        40G   31G  6.6G  83% /
Mem:            3723        1229        1658           3        1128        2493
```
