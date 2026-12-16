# 部署 4c73eee1 · 2026-12-16 17:06:00 · success

提交：指标表现页（上线后 vs 回测）+ 信号冻结记录 + 量化账户对比页

- 排行榜页改为“指标表现”：按上线日（第一次出现 14:30 估算）把买卖对分成上线前回测 / 上线后两段，

## 部署输出

```
........................................................................ [ 97%]
..                                                                       [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 29 warnings
tests/test_dbl.py: 3 warnings
tests/test_quant.py: 12 warnings
tests/test_restricted.py: 3 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan dependencies instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).
          
    @app.on_event("startup")

tests/test_app.py: 29 warnings
tests/test_dbl.py: 3 warnings
tests/test_quant.py: 12 warnings
tests/test_restricted.py: 3 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5037: DeprecationWarning: 
          on_event is deprecated, use lifespan dependencies instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

tests/test_app.py::test_multi_user_watchlists_and_isolation
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_multi_user_watchlists_and_isolation 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_app.py::test_close_job_pushes_per_user_with_mentions
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_close_job_pushes_per_user_with_mentions 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_app.py::test_close_job_waits_and_alerts_when_no_data
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_close_job_waits_and_alerts_when_no_data 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_app.py::test_intraday_estimate
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_intraday_estimate 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_app.py::test_only_main_indicator_is_pushed_others_shown
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_only_main_indicator_is_pushed_others_shown 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_app.py::test_admin_recompute_without_push
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_admin_recompute_without_push 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_app.py::test_daily_report
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_daily_report 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_app.py::test_report_why_and_outlook
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_report_why_and_outlook 想联网（已拦下，当作连不上）：['datacenter-web.eastmoney.com', 'ifzq.gtimg.cn', 'np-anotice-stock.eastmoney.com', 'qt.gtimg.cn', 'web.ifzq.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_app.py::test_market_review
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_market_review 想联网（已拦下，当作连不上）：['push2ex.eastmoney.com', 'web.ifzq.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_app.py::test_feed_conf_api
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_feed_conf_api 想联网（已拦下，当作连不上）：['33.push2his.eastmoney.com', '7.push2his.eastmoney.com', 'abcdefghijklmnopqrst.supabase.co', 'push2delay.eastmoney.com', 'push2his.eastmoney.com', 'web.ifzq.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_app.py::test_close_job_does_not_wait_for_halted
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_close_job_does_not_wait_for_halted 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_app.py::test_close_and_market_jobs_are_split
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_close_and_market_jobs_are_split 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_app.py::test_perf_indicators_live_vs_backtest_and_freeze
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_perf_indicators_live_vs_backtest_and_freeze 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_quant.py::test_hs300_live_row
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_hs300_live_row 想联网（已拦下，当作连不上）：['web.ifzq.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_restricted.py::test_watchlist_tags_restricted
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_watchlist_tags_restricted 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
74 passed, 112 warnings in 70.82s (0:01:10)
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
74 passed, 112 warnings in 119.47s (0:01:59)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 有任务在写库 / 推送时等它写完再切换（最多等 30 分钟；收盘任务在等数据时不用等）
== 切换版本
✓ 已启用版本 4c73eee1dedef0eb210c59f0f5d4c8dc56d9e14d
```

## 服务器状态

```
版本：4c73eee1dedef0eb210c59f0f5d4c8dc56d9e14d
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
Wed 2026-12-16 17:10:00 CST 3min 57s Tue 2026-12-15 17:40:00 CST      23h ago tsignal-sector-export.timer tsignal-sector-export.service
Wed 2026-12-16 18:00:30 CST    54min Tue 2026-12-15 21:55:30 CST      19h ago tsignal-feed.timer          tsignal-feed.service
Wed 2026-12-16 20:30:00 CST 3h 23min Tue 2026-12-15 20:30:00 CST      20h ago tsignal-backup.timer        tsignal-backup.service
Thu 2026-12-17 09:00:05 CST      15h Wed 2026-12-16 14:59:05 CST  2h 6min ago tsignal-quant-tick.timer    tsignal-quant-tick.service
Thu 2026-12-17 14:30:00 CST      21h Wed 2026-12-16 14:30:00 CST 2h 36min ago tsignal-intraday.timer      tsignal-intraday.service

最近任务日志：
[close] 分钟线 ok 25/25 只，16000 行
[market] 交易日检查 ok 
板块日K失败 BK0655：东方财富不可用（kline）：RemoteProtocolError
板块日K失败 BK0917：东方财富不可用（kline）：RemoteProtocolError
[market] 板块 warn 0/2 个
东方财富日K断连，10 分钟内改用新浪 / 腾讯日K
[market] 量化交易 ok 净值 2,003 万，成交 0 笔，明日计划 0 条
[market] 双涨停 ok 净值 1,995 万，持仓 4 只；今天涨停 29 只，新连板 4，进入观察 1，买 0 笔、卖 2 笔
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：RemoteProtocolError
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[market] 板块数据导出 ok 2 个板块，已写进 Supabase
ok 

/dev/vda2        40G   32G  6.4G  84% /
Mem:            3723        1252        1326           3        1430        2471
```
