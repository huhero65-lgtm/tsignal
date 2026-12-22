# 部署 12c3da0c · 2026-12-22 16:01:15 · success

提交：日K数据源：腾讯接口出错先重试，再自动改用 BaoStock 前复权日K（添加持仓报“腾讯行情连接失败：HTTPStatusError”）；报错写明代码和 HTTP 状态；管理员诊断接口

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
tests/test_vp.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan dependencies instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).
          
    @app.on_event("startup")

tests/test_app.py: 29 warnings
tests/test_auction.py: 1 warning
tests/test_bsdata.py: 1 warning
tests/test_bvol.py: 5 warnings
tests/test_dbl.py: 3 warnings
tests/test_factors.py: 2 warnings
tests/test_hithink.py: 1 warning
tests/test_intraday.py: 1 warning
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

tests/test_bsdata.py::test_tmodel_features_and_train
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/numpy/lib/_function_base_impl.py:3037: RuntimeWarning: invalid value encountered in divide
    c /= stddev[:, None]

tests/test_bsdata.py::test_tmodel_features_and_train
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/numpy/lib/_function_base_impl.py:3038: RuntimeWarning: invalid value encountered in divide
    c /= stddev[None, :]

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

tests/test_sources.py::test_tencent_errors_are_source_errors
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_tencent_errors_are_source_errors 想联网（已拦下，当作连不上）：['public-api.baostock.com']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_vp.py::test_vp_flag_persist_api_and_push
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_vp_flag_persist_api_and_push 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
125 passed, 149 warnings in 90.73s (0:01:30)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）
磁盘剩余 4.6G（已用 88%）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
125 passed, 149 warnings in 165.47s (0:02:45)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK HITHINK_FINANCE_API_KEY 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 有任务在写库 / 推送时等它写完再切换（最多等 30 分钟；收盘任务在等数据时不用等）
== 切换版本
✓ 已启用版本 12c3da0c14afb016e957ede73a5a4f092e10d709
```

## 服务器状态

```
版本：12c3da0c14afb016e957ede73a5a4f092e10d709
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
Tue 2026-12-22 17:10:00 CST  1h 8min Mon 2026-12-21 17:40:00 CST      22h ago tsignal-sector-export.timer tsignal-sector-export.service
Tue 2026-12-22 18:00:30 CST 1h 59min Mon 2026-12-21 21:55:30 CST      18h ago tsignal-feed.timer          tsignal-feed.service
Tue 2026-12-22 20:30:00 CST 4h 28min Mon 2026-12-21 20:30:00 CST      19h ago tsignal-backup.timer        tsignal-backup.service
Wed 2026-12-23 09:00:05 CST      16h Tue 2026-12-22 14:59:05 CST  1h 2min ago tsignal-quant-tick.timer    tsignal-quant-tick.service
Wed 2026-12-23 09:14:00 CST      17h Tue 2026-12-22 09:14:00 CST       6h ago tsignal-auction.timer       tsignal-auction.service

最近任务日志：
/srv/tsignal/releases/46023b2672925ec4d6f7bb166a4bcd1b202aeec9/app/vendor/gtja191.py:776: RuntimeWarning: invalid value encountered in divide
  return (ctx.SMA((_HIGH - _LOW), 10, 2) / ctx.SMA(ctx.SMA((_HIGH - _LOW), 10, 2), 10, 2))
/srv/tsignal/releases/46023b2672925ec4d6f7bb166a4bcd1b202aeec9/app/vendor/gtja191.py:434: RuntimeWarning: invalid value encountered in divide
  return ctx.SUM((((_CLOSE - _LOW) - (_HIGH - _CLOSE)) / (_HIGH - _LOW) * ctx('VOLUME')), 20)
/srv/tsignal/releases/46023b2672925ec4d6f7bb166a4bcd1b202aeec9/app/factorlib.py:63: RuntimeWarning: Mean of empty slice
  return np.nanmean(x, axis=1)
/srv/tsignal/releases/46023b2672925ec4d6f7bb166a4bcd1b202aeec9/app/factors.py:348: RuntimeWarning: Mean of empty slice
  mret = np.nanmean(np.where(P.U, P.close / pc - 1, np.nan), axis=1)
[market] 因子分 ok 打分 4992 只（2026-12-22），日K 330 天 5583 只，当天用腾讯补
个股日K取不到 603316：腾讯行情连接失败：HTTPStatusError
成分股失败，改用数据中心：东方财富不可用（clist）：RemoteProtocolError
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[market] 板块数据导出 ok 2 个板块，已写进 Supabase
[market] 竞价结果 ok 全市场收盘 5574 只
ok 

/dev/vda2        40G   34G  4.6G  88% /
Mem:            3723         944        2052           3        1003        2778
```
