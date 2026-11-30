# 部署 e3013c15 · 2026-11-30 14:33:22 · success

提交：测试：允许“筹码”指标出现在买卖对里

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
............................                                             [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 11 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 11 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
28 passed, 25 warnings in 41.93s
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
28 passed, 25 warnings in 43.78s
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 e3013c154105d75c918dda49ef2e7c5f0cc5c32d
```

## 服务器状态

```
版本：e3013c154105d75c918dda49ef2e7c5f0cc5c32d
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                            LEFT LAST                              PASSED UNIT                   ACTIVATES
Mon 2026-11-30 15:30:00 CST    56min Fri 2026-11-27 15:30:01 CST   2 days ago tsignal-close.timer    tsignal-close.service
Mon 2026-11-30 20:30:00 CST 5h 56min Sun 2026-11-29 20:30:01 CST      18h ago tsignal-backup.timer   tsignal-backup.service
Tue 2026-12-01 14:30:00 CST      23h Mon 2026-11-30 14:30:01 CST 3min 23s ago tsignal-intraday.timer tsignal-intraday.service

3 timers listed.

最近任务日志：
[close] 等待数据 running 0/10
[close] 等待数据 running 10/10 已有当天日K
[close] 等待数据 ok 10/10
[close] 算分与信号 ok 10 只
[close] 推送 skipped 今日无信号
[close] 排行榜 ok 
ok 
/srv/tsignal/backup/tsignal-20261127.db
/srv/tsignal/backup/tsignal-20261128.db
/srv/tsignal/backup/tsignal-20261129.db
[intraday] 交易日检查 ok 
[intraday] 取实时行情 ok 11/11
[intraday] 估算分 ok 15 条预警
[intraday] 推送 ok 2 条
ok 

/dev/vda2        40G   38G  126M 100% /
Mem:            3723        1541        1151           3        1308        2181
```
