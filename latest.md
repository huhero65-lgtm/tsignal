# 部署 bebeadcd · 2026-12-20 11:57:08 · success

提交：因子分上线（只标注，不拦截）：同花顺全市场日K → 49 个因子 → LightGBM 打分

- app/factors.py：同花顺日K数据包（本地没有 / 落后 7 个交易日以上下 10 年全量，平时下 10 日增量）+ 复权事件包，

## 部署输出

```
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 29 warnings
tests/test_auction.py: 1 warning
tests/test_bvol.py: 5 warnings
tests/test_dbl.py: 3 warnings
tests/test_factors.py: 2 warnings
tests/test_hithink.py: 1 warning
tests/test_quant.py: 12 warnings
tests/test_restricted.py: 3 warnings
tests/test_sources.py: 1 warning
tests/test_vp.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan dependencies instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).
          
    @app.on_event("startup")

tests/test_app.py: 29 warnings
tests/test_auction.py: 1 warning
tests/test_bvol.py: 5 warnings
tests/test_dbl.py: 3 warnings
tests/test_factors.py: 2 warnings
tests/test_hithink.py: 1 warning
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

tests/test_factors.py::test_refresh_panel_and_score
tests/test_factors.py::test_daily_tag_track_and_api
  /home/runner/work/tsignal/tsignal/app/factors.py:245: RuntimeWarning: Mean of empty slice
    bc = 1000 * np.cumprod(1 + np.nan_to_num(np.nanmean(r, axis=1)))

tests/test_factors.py::test_refresh_panel_and_score
tests/test_factors.py::test_daily_tag_track_and_api
  /home/runner/work/tsignal/tsignal/app/factors.py:246: RuntimeWarning: Mean of empty slice
    bo = np.r_[1000, bc[:-1]] * (1 + np.nan_to_num(np.nanmean(on, axis=1)))

tests/test_factors.py::test_refresh_panel_and_score
tests/test_factors.py::test_daily_tag_track_and_api
  /home/runner/work/tsignal/tsignal/app/factorlib.py:63: RuntimeWarning: Mean of empty slice
    return np.nanmean(x, axis=1)

tests/test_factors.py::test_daily_tag_track_and_api
tests/test_factors.py::test_daily_tag_track_and_api
  /home/runner/work/tsignal/tsignal/app/factors.py:348: RuntimeWarning: Mean of empty slice
    mret = np.nanmean(np.where(P.U, P.close / pc - 1, np.nan), axis=1)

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
93 passed, 142 warnings in 115.10s (0:01:55)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）
磁盘剩余 5.2G（已用 87%）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
93 passed, 142 warnings in 154.48s (0:02:34)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK HITHINK_FINANCE_API_KEY 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 有任务在写库 / 推送时等它写完再切换（最多等 30 分钟；收盘任务在等数据时不用等）
== 切换版本
✓ 已启用版本 bebeadcd0d3bfce89200728ab41993441c0ac3cf
```

## 服务器状态

```
版本：bebeadcd0d3bfce89200728ab41993441c0ac3cf
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                            LEFT LAST                               PASSED UNIT                        ACTIVATES
Sun 2026-12-20 20:30:00 CST       8h Sat 2026-12-19 20:30:00 CST       15h ago tsignal-backup.timer        tsignal-backup.service
Mon 2026-12-21 09:00:05 CST      21h Fri 2026-12-18 14:59:05 CST 1 day 20h ago tsignal-quant-tick.timer    tsignal-quant-tick.service
Mon 2026-12-21 09:14:00 CST      21h Fri 2026-12-18 09:14:00 CST    2 days ago tsignal-auction.timer       tsignal-auction.service
Mon 2026-12-21 14:30:00 CST 1 day 2h Fri 2026-12-18 14:30:00 CST 1 day 21h ago tsignal-intraday.timer      tsignal-intraday.service
Mon 2026-12-21 15:30:00 CST 1 day 3h Fri 2026-12-18 15:30:00 CST 1 day 20h ago tsignal-close.timer         tsignal-close.service

最近任务日志：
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
skipped 非交易日
/srv/tsignal/backup/tsignal-20261219.db

/dev/vda2        40G   33G  5.2G  87% /
Mem:            3723        1279         744           3        1968        2443
```
