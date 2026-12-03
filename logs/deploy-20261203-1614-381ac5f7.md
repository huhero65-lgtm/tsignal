# 部署 381ac5f7 · 2026-12-03 16:13:57 · success

提交：个股分析：加“今天为什么涨 / 跌”（大盘、所属概念及入选理由、公告、技术位）、大涨大跌重点分析、技术面后续推演（全市场同类历史统计 + 本股同类 + 关键位）；量化交易：后复权不同来源混用导致限价算高误成交（卡莱特），收盘补撮合和除权改用同一批数据的系数变化，加复查撤回；沪深300 日K 东方财富断连时用腾讯

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
.............................................                            [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 17 warnings
tests/test_quant.py: 10 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 17 warnings
tests/test_quant.py: 10 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
45 passed, 57 warnings in 76.05s (0:01:16)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
45 passed, 57 warnings in 78.35s (0:01:18)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 381ac5f72a0b0c1791da620f2878b0feb2991cc7
```

## 服务器状态

```
版本：381ac5f72a0b0c1791da620f2878b0feb2991cc7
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
Thu 2026-12-03 20:30:00 CST 4h 15min Wed 2026-12-02 20:30:01 CST      19h ago tsignal-backup.timer     tsignal-backup.service
Fri 2026-12-04 09:00:05 CST      16h Thu 2026-12-03 14:59:06 CST 1h 14min ago tsignal-quant-tick.timer tsignal-quant-tick.service
Fri 2026-12-04 14:30:00 CST      22h Thu 2026-12-03 14:30:01 CST 1h 44min ago tsignal-intraday.timer   tsignal-intraday.service
Fri 2026-12-04 15:30:00 CST      23h Thu 2026-12-03 15:30:01 CST    44min ago tsignal-close.timer      tsignal-close.service


最近任务日志：
[close] 交易日检查 ok 
[close] 等待数据 running 0/22
[close] 等待数据 running 22/22 已有当天日K
[close] 等待数据 ok 22/22
[close] 算分与信号 ok 22 只
[close] 推送 ok 2 条
[close] 排行榜 ok 
[close] 日报 ok 22/22 只
[close] 分钟线 ok 22/22 只，14080 行
板块日K失败 IDX000300：东方财富不可用（kline）：RemoteProtocolError
[close] 板块 ok 2/2 个
东方财富日K断连，10 分钟内改用新浪 / 腾讯日K
板块日K更新失败 IDX000300：东方财富不可用（kline）：RemoteProtocolError
[close] 量化交易 ok 净值 2,003 万，成交 1 笔，明日计划 5 条
ok 

/dev/vda2        40G   38G  163M 100% /
Mem:            3723        1522         973           3        1502        2200
```
