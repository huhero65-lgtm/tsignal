# 部署 4c70c345 · 2026-12-08 15:06:17 · success

提交：量化选股：补充股改按和概念指数相关性排序（回测 4.27）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
.....................................................                    [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 22 warnings
tests/test_quant.py: 11 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 22 warnings
tests/test_quant.py: 11 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
53 passed, 69 warnings in 71.18s (0:01:11)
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
53 passed, 69 warnings in 86.40s (0:01:26)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 4c70c345030ca634e5b5c24bbefc5f7766dbf8f8
```

## 服务器状态

```
版本：4c70c345030ca634e5b5c24bbefc5f7766dbf8f8
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                            LEFT LAST                           PASSED UNIT                     ACTIVATES
Tue 2026-12-08 15:30:00 CST    23min Mon 2026-12-07 15:30:01 CST   23h ago tsignal-close.timer      tsignal-close.service
Tue 2026-12-08 18:00:30 CST 2h 54min Mon 2026-12-07 21:55:30 CST   17h ago tsignal-feed.timer       tsignal-feed.service
Tue 2026-12-08 20:30:00 CST 5h 23min Mon 2026-12-07 20:30:01 CST   18h ago tsignal-backup.timer     tsignal-backup.service
Wed 2026-12-09 09:00:05 CST      17h Tue 2026-12-08 14:59:05 CST  7min ago tsignal-quant-tick.timer tsignal-quant-tick.service
Wed 2026-12-09 14:30:00 CST      23h Tue 2026-12-08 14:30:00 CST 36min ago tsignal-intraday.timer   tsignal-intraday.service

最近任务日志：
[sector_export] 导出 ok 2 个板块，已写进 Supabase
ok 
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：RemoteProtocolError
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[sector_export] 导出 ok 2 个板块，已写进 Supabase
ok 
2026-12-08 09:30:06 到价提醒 1 条
[intraday] 交易日检查 ok 
[intraday] 取实时行情 ok 24/24
[intraday] 估算分 ok 12 条预警，按现价收盘会出 7 个信号
[intraday] 推送 ok 2 条
ok 

/dev/vda2        40G   30G  8.0G  79% /
Mem:            3723        1240         891           3        1884        2482
```
