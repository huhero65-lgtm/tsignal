# 部署 e9c2c61b · 2026-12-23 16:47:14 · success

提交：自选分组：新建 / 改名 / 删除 / 排序，分组标签切换，列表里直接改股票分组；持仓分钟图切换周期：本页缓存 + 加载提示 + 只画最后点的周期 + 预取分时 / 5 分钟和上下一只；强弱分结果 60 秒缓存；网站服务 KillMode=process（部署不杀研究 / 下载子进程）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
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

tests/test_app.py::test_watch_groups
  /home/runner/work/tsignal/tsignal/tests/conftest.py:47: UserWarning: test_watch_groups 想联网（已拦下，当作连不上）：['qt.gtimg.cn']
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
136 passed, 164 warnings in 190.60s (0:03:10)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）
磁盘剩余 4.4G（已用 89%）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
136 passed, 164 warnings in 279.63s (0:04:39)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK HITHINK_FINANCE_API_KEY 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 有任务在写库 / 推送时等它写完再切换（最多等 30 分钟；收盘任务在等数据时不用等）
== 切换版本
✓ 已启用版本 e9c2c61b4c9b73378b8ded87efdf83889009151a
```

## 服务器状态

```
版本：e9c2c61b4c9b73378b8ded87efdf83889009151a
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
Wed 2026-12-23 17:10:00 CST    22min Tue 2026-12-22 17:40:00 CST      23h ago tsignal-sector-export.timer tsignal-sector-export.service
Wed 2026-12-23 18:00:30 CST 1h 13min Tue 2026-12-22 21:55:30 CST      18h ago tsignal-feed.timer          tsignal-feed.service
Wed 2026-12-23 20:30:00 CST 3h 42min Tue 2026-12-22 20:30:00 CST      20h ago tsignal-backup.timer        tsignal-backup.service
Thu 2026-12-24 09:00:05 CST      16h Wed 2026-12-23 14:59:05 CST 1h 48min ago tsignal-quant-tick.timer    tsignal-quant-tick.service
Thu 2026-12-24 09:14:00 CST      16h Wed 2026-12-23 09:14:00 CST       7h ago tsignal-auction.timer       tsignal-auction.service

最近任务日志：
/srv/tsignal/releases/8b5a8918b57343c94fa40afc655fdd99a5f5a296/app/factors.py:348: RuntimeWarning: Mean of empty slice
  mret = np.nanmean(np.where(P.U, P.close / pc - 1, np.nan), axis=1)
[market] 因子分 ok 打分 4991 只（2026-12-23），日K 330 天 5583 只，当天用腾讯补
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：RemoteProtocolError
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[market] 板块数据导出 ok 4 个板块，已写进 Supabase
[market] 竞价结果 ok 全市场收盘 5573 只
warn 

/dev/vda2        40G   34G  4.4G  89% /
Mem:            3723        1376        1265           3        1345        2347
```
