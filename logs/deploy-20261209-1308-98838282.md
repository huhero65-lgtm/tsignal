# 部署 98838282 · 2026-12-09 13:08:06 · success

提交：新增第二个量化模拟账户：双涨停（和热点主线并行）

- app/dbl.py：收盘扫描全主板涨停、跟踪连板、选股（价≤30、市值≤200亿、近1年低位、板上换手<10%）、

## 部署输出

```
........................................................                 [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 22 warnings
tests/test_dbl.py: 3 warnings
tests/test_quant.py: 11 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan dependencies instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).
          
    @app.on_event("startup")

tests/test_app.py: 22 warnings
tests/test_dbl.py: 3 warnings
tests/test_quant.py: 11 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5036: DeprecationWarning: 
          on_event is deprecated, use lifespan dependencies instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
56 passed, 75 warnings in 90.31s (0:01:30)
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
56 passed, 75 warnings in 90.61s (0:01:30)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 98838282f85fdedee798a1c4b80ff84564a211a7
```

## 服务器状态

```
版本：98838282f85fdedee798a1c4b80ff84564a211a7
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
Wed 2026-12-09 13:09:05 CST      55s Wed 2026-12-09 13:08:05 CST  4s ago tsignal-quant-tick.timer tsignal-quant-tick.service
Wed 2026-12-09 14:30:00 CST 1h 21min Tue 2026-12-08 14:30:00 CST 22h ago tsignal-intraday.timer   tsignal-intraday.service
Wed 2026-12-09 15:30:00 CST 2h 21min Tue 2026-12-08 15:30:00 CST 21h ago tsignal-close.timer      tsignal-close.service
Wed 2026-12-09 18:00:30 CST 4h 52min Tue 2026-12-08 21:55:30 CST 15h ago tsignal-feed.timer       tsignal-feed.service
Wed 2026-12-09 20:30:00 CST       7h Tue 2026-12-08 20:30:00 CST 16h ago tsignal-backup.timer     tsignal-backup.service

最近任务日志：
ok 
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

/dev/vda2        40G   30G  8.0G  79% /
Mem:            3723        1820         631           3        1576        1902
```
