# 部署 d3758de4 · 2026-12-20 13:25:02 · failure

提交：竞价抢筹：9:26 后取同花顺官方竞价终态存 auc_ths（核对腾讯字段）；管理员自检接口 /api/admin/auction/check

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
app/hithink.py:115: HithinkError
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

tests/test_auction.py::test_auction_run_records_and_flags
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_auction_run_records_and_flags 想联网（已拦下，当作连不上）：['fuyao.aicubes.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_auction.py::test_auction_skips_non_trading_day_and_late_start
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_auction_skips_non_trading_day_and_late_start 想联网（已拦下，当作连不上）：['fuyao.aicubes.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_auction.py::test_auction_run_with_real_clock_timezone
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_auction_run_with_real_clock_timezone 想联网（已拦下，当作连不上）：['fuyao.aicubes.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_auction.py::test_ths_final_and_check
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_ths_final_and_check 想联网（已拦下，当作连不上）：['fuyao.aicubes.cn']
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
=========================== short test summary info ============================
FAILED tests/test_auction.py::test_ths_final_and_check - app.hithink.HithinkError: 网络错误 ConnectError
1 failed, 93 passed, 146 warnings in 122.06s (0:02:02)
```
（取不到服务器状态）
