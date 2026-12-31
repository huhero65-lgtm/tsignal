# 部署 88f65113 · 2026-12-31 11:51:02 · success

提交：放量见顶：典型形态单独标出和记录 + 研究 4.55

Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>

## 部署输出

```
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

tests/test_app.py::test_watch_groups
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_watch_groups 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_app.py::test_quant_positions_get_daily_bars
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_quant_positions_get_daily_bars 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
    warnings.warn(f"{request.node.name} 想联网（已拦下，当作连不上）：{sorted(set(map(str, _tried)))}")

tests/test_bsdata.py::test_tmodel_features_and_train
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/numpy/lib/_function_base_impl.py:3037: RuntimeWarning: invalid value encountered in divide
    c /= stddev[:, None]

tests/test_bsdata.py::test_tmodel_features_and_train
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/numpy/lib/_function_base_impl.py:3038: RuntimeWarning: invalid value encountered in divide
    c /= stddev[None, :]

tests/test_bsdata.py::test_tresearch7_vp_on_5min
  /home/runner/work/tsignal/tsignal/app/tresearch7.py:260: ConstantInputWarning: An input array is constant; the correlation coefficient is not defined.
    ic_es = float(spearmanr(bst.predict(Xes, num_iteration=bst.best_iteration), yes).correlation)

tests/test_bsdata.py::test_tresearch7_vp_on_5min
  /home/runner/work/tsignal/tsignal/app/tresearch7.py:273: ConstantInputWarning: An input array is constant; the correlation coefficient is not defined.
    ic_te = float(spearmanr(np.concatenate(ic_te_x), np.concatenate(ic_te_y)).correlation)

tests/test_bsdata.py::test_tresearch8_day_direction
tests/test_bsdata.py::test_tresearch8_day_direction
tests/test_bsdata.py::test_tresearch8_day_direction
tests/test_bsdata.py::test_tresearch8_day_direction
tests/test_bsdata.py::test_multi_year_research
tests/test_bsdata.py::test_multi_year_research
tests/test_bsdata.py::test_multi_year_research
tests/test_bsdata.py::test_multi_year_research
  /home/runner/work/tsignal/tsignal/app/tresearch8.py:203: ConstantInputWarning: An input array is constant; the correlation coefficient is not defined.
    ic = {"early_stop": float(spearmanr(f(es), es.y).correlation), "test": float(spearmanr(f(te), te.y).correlation)}

tests/test_bsdata.py::test_multi_year_research
  /home/runner/work/tsignal/tsignal/app/tresearch7.py:340: ConstantInputWarning: An input array is constant; the correlation coefficient is not defined.
    ic_es = float(spearmanr(bst.predict(Xes, num_iteration=bst.best_iteration), yes).correlation)

tests/test_bsdata.py::test_multi_year_research
  /home/runner/work/tsignal/tsignal/app/tresearch7.py:360: ConstantInputWarning: An input array is constant; the correlation coefficient is not defined.
    ic_te = float(spearmanr(np.concatenate(px), np.concatenate(py)).correlation)

tests/test_bsdata.py::test_tresearch11_no_edge_and_no_lookahead
  /home/runner/work/tsignal/tsignal/app/tresearch11.py:119: RuntimeWarning: Mean of empty slice
    M = np.nanmean(ret, 1) if nd else None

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
155 passed, 176 warnings in 182.58s (0:03:02)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）
磁盘剩余 2.2G（已用 95%）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
155 passed, 176 warnings in 356.35s (0:05:56)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK HITHINK_FINANCE_API_KEY 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 有任务在写库 / 推送时等它写完再切换（最多等 30 分钟；收盘任务在等数据时不用等）
== 切换版本
✓ 已启用版本 88f65113573fe7ee1b2836d5dc1464c187194293
```

## 服务器状态

```
版本：88f65113573fe7ee1b2836d5dc1464c187194293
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
Thu 2026-12-31 11:51:05 CST    203ms Thu 2026-12-31 11:50:05 CST      59s ago tsignal-quant-tick.timer    tsignal-quant-tick.service
Thu 2026-12-31 14:30:00 CST 2h 38min Thu 2026-12-31 11:00:00 CST    51min ago tsignal-intraday.timer      tsignal-intraday.service
Thu 2026-12-31 15:30:00 CST 3h 38min Wed 2026-12-30 15:30:00 CST      20h ago tsignal-close.timer         tsignal-close.service
Thu 2026-12-31 15:35:00 CST 3h 43min Wed 2026-12-30 15:35:00 CST      20h ago tsignal-market.timer        tsignal-market.service
Thu 2026-12-31 17:10:00 CST 5h 18min Wed 2026-12-30 17:40:00 CST      18h ago tsignal-sector-export.timer tsignal-sector-export.service

最近任务日志：
ok 
2026-12-31 09:30:06 到价提醒 4 条
2026-12-31 09:30:06 quant-tick 成交 1 笔
2026-12-31 09:33:06 到价提醒 1 条
2026-12-31 09:39:06 到价提醒 1 条
2026-12-31 09:43:06 到价提醒 1 条
2026-12-31 09:49:06 到价提醒 1 条
[intraday] 交易日检查 ok 
[intraday] 取实时行情 ok 39/39
[intraday] 估算分 ok 27 条预警，按现价收盘会出 19 个信号
[intraday] 推送 skipped 11:00 只在页面显示，14:30 才推送
/srv/tsignal/releases/28ad68375c7671eef5985151c1b1ad104700cc8a/app/cgrade.py:50: RuntimeWarning: Mean of empty slice
  r = np.nanmean(np.where(U, np.clip(C / pc - 1, -.21, .21), np.nan)[1:], axis=1)
[intraday] 信号强弱 ok 3/3 个开仓预信号
ok 

/dev/vda2        40G   36G  2.2G  95% /
Mem:            3723        1177        1248           3        1560        2545
```
