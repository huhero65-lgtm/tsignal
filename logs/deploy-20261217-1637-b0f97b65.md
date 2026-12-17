# 部署 b0f97b65 · 2026-12-17 16:37:26 · success

提交：量价提醒：同一形态连续几天出现只在第一天提醒

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
........................................................................ [ 90%]
........                                                                 [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 30 warnings
tests/test_auction.py: 1 warning
tests/test_dbl.py: 3 warnings
tests/test_quant.py: 12 warnings
tests/test_restricted.py: 3 warnings
tests/test_sources.py: 1 warning
tests/test_vp.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan dependencies instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).
          
    @app.on_event("startup")

tests/test_app.py: 30 warnings
tests/test_auction.py: 1 warning
tests/test_dbl.py: 3 warnings
tests/test_quant.py: 12 warnings
tests/test_restricted.py: 3 warnings
tests/test_sources.py: 1 warning
tests/test_vp.py: 1 warning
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

tests/test_app.py::test_intraday_halted_not_missing
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_intraday_halted_not_missing 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_quant.py::test_hs300_live_row
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_hs300_live_row 想联网（已拦下，当作连不上）：['web.ifzq.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_restricted.py::test_watchlist_tags_restricted
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_watchlist_tags_restricted 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_vp.py::test_vp_flag_persist_api_and_push
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_vp_flag_persist_api_and_push 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
80 passed, 120 warnings in 104.40s (0:01:44)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）
磁盘剩余 6.1G（已用 84%）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
80 passed, 120 warnings in 126.89s (0:02:06)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 有任务在写库 / 推送时等它写完再切换（最多等 30 分钟；收盘任务在等数据时不用等）
== 切换版本
✓ 已启用版本 b0f97b65de67f8bd203223d7b0adb629d0960602
```

## 服务器状态

```
版本：b0f97b65de67f8bd203223d7b0adb629d0960602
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
Thu 2026-12-17 17:10:00 CST    32min Wed 2026-12-16 17:40:00 CST      22h ago tsignal-sector-export.timer tsignal-sector-export.service
Thu 2026-12-17 18:00:30 CST 1h 22min Wed 2026-12-16 21:55:30 CST      18h ago tsignal-feed.timer          tsignal-feed.service
Thu 2026-12-17 20:30:00 CST 3h 52min Wed 2026-12-16 20:30:00 CST      20h ago tsignal-backup.timer        tsignal-backup.service
Fri 2026-12-18 09:00:05 CST      16h Thu 2026-12-17 14:59:05 CST 1h 38min ago tsignal-quant-tick.timer    tsignal-quant-tick.service
Fri 2026-12-18 09:14:00 CST      16h -                                      - tsignal-auction.timer       tsignal-auction.service

最近任务日志：
后复权日K失败 603919.SH：腾讯日K返回空内容（按不复权处理，当天不识别除权）
后复权日K失败 603950.SH：腾讯日K返回空内容（按不复权处理，当天不识别除权）
后复权日K失败 605011.SH：腾讯日K返回空内容（按不复权处理，当天不识别除权）
后复权日K失败 605018.SH：腾讯日K返回空内容（按不复权处理，当天不识别除权）
后复权日K失败 605118.SH：腾讯日K返回空内容（按不复权处理，当天不识别除权）
后复权日K失败 605358.SH：腾讯日K返回空内容（按不复权处理，当天不识别除权）
后复权日K失败 605366.SH：腾讯日K返回空内容（按不复权处理，当天不识别除权）
[market] 双涨停 ok 净值 1,993 万，持仓 3 只；今天涨停 43 只，新连板 5，进入观察 1，买 0 笔、卖 1 笔
个股日K取不到 000409：腾讯行情连接失败：HTTPStatusError
个股日K取不到 603316：腾讯行情连接失败：HTTPStatusError
成分股失败，改用数据中心：东方财富不可用（clist）：RemoteProtocolError
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[market] 板块数据导出 ok 2 个板块，已写进 Supabase
[market] 竞价结果 ok 全市场收盘 5576 只
ok 

/dev/vda2        40G   32G  6.1G  84% /
Mem:            3723        1272        1456           3        1300        2450
```
