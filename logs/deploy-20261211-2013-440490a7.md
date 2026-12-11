# 部署 440490a7 · 2026-12-11 20:13:33 · success

提交：板块热点：每个跟踪板块加情绪周期（冰点/启动/发酵/高潮/分歧/退潮）

- app/pools.py：每天的涨停池、跌停池、炸板池、昨日涨停表现（东方财富 push2ex，连不上时读 Supabase market_pool），存本地 market_pool 表

## 部署输出

```
.........................................................                [100%]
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
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5037: DeprecationWarning: 
          on_event is deprecated, use lifespan dependencies instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
57 passed, 75 warnings in 77.52s (0:01:17)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）
磁盘剩余 7.2G（已用 82%）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
57 passed, 75 warnings in 92.02s (0:01:32)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 440490a72ccd7d91d2a904d544e08c5ea2cc9e22
```

## 服务器状态

```
版本：440490a72ccd7d91d2a904d544e08c5ea2cc9e22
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
Fri 2026-12-11 20:15:30 CST 1min 51s Fri 2026-12-11 20:10:30 CST  3min 7s ago tsignal-feed.timer       tsignal-feed.service
Fri 2026-12-11 20:30:00 CST    16min Thu 2026-12-10 20:30:00 CST      23h ago tsignal-backup.timer     tsignal-backup.service
Mon 2026-12-14 09:00:05 CST   2 days Fri 2026-12-11 14:59:05 CST 5h 14min ago tsignal-quant-tick.timer tsignal-quant-tick.service
Mon 2026-12-14 14:30:00 CST   2 days Fri 2026-12-11 14:30:00 CST 5h 43min ago tsignal-intraday.timer   tsignal-intraday.service
Mon 2026-12-14 15:30:00 CST   2 days Fri 2026-12-11 15:30:00 CST 4h 43min ago tsignal-close.timer      tsignal-close.service

最近任务日志：
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
板块日K BK0995 当天按成分股估算：-2.55%
[close] 板块 warn 0/2 个，2 个按成分股估算
东方财富日K断连，10 分钟内改用新浪 / 腾讯日K
[close] 量化交易 ok 净值 2,010 万，成交 0 笔，明日计划 0 条
[close] 双涨停 ok 净值 2,003 万，持仓 3 只；今天涨停 53 只，新连板 11，进入观察 3，买 1 笔、卖 0 笔
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[close] 板块数据导出 ok 2 个板块，已写进 Supabase
证券列表已更新：7328 条
[close] 证券列表 ok 7328 条
ok 

/dev/vda2        40G   31G  7.2G  82% /
Mem:            3723        1120        1868           3        1028        2602
```
