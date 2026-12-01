# 部署 e416d9de · 2026-12-01 14:50:51 · success

提交：新增“每日大盘复盘”菜单：盘后复盘定时任务的文章经 reviews 分支同步到服务器后在系统里查看

- app/reviews.py：读 /srv/tsignal/reviews/YYYY-MM-DD.md，取标题，把约定排版（▍小标题、【】重点句、· 清单、数据说明小字）转成 HTML，外部文本一律转义

## 部署输出

```
...............................                                          [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 13 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 13 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
31 passed, 29 warnings in 48.00s
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
31 passed, 29 warnings in 62.59s (0:01:02)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 e416d9dee2b786c703932ab9bb1c83470826fb16
```

## 服务器状态

```
版本：e416d9dee2b786c703932ab9bb1c83470826fb16
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                            LEFT LAST                           PASSED UNIT                   ACTIVATES
Tue 2026-12-01 15:30:00 CST    39min Mon 2026-11-30 15:30:01 CST   23h ago tsignal-close.timer    tsignal-close.service
Tue 2026-12-01 20:30:00 CST 5h 39min Mon 2026-11-30 20:30:01 CST   18h ago tsignal-backup.timer   tsignal-backup.service
Wed 2026-12-02 14:30:00 CST      23h Tue 2026-12-01 14:30:00 CST 20min ago tsignal-intraday.timer tsignal-intraday.service

3 timers listed.

最近任务日志：
ok 
[close] 交易日检查 ok 
[close] 等待数据 running 0/11
[close] 等待数据 running 11/11 已有当天日K
[close] 等待数据 ok 11/11
[close] 算分与信号 ok 11 只
[close] 推送 ok 2 条
[close] 排行榜 ok 
ok 
/srv/tsignal/backup/tsignal-20261130.db
[intraday] 交易日检查 ok 
[intraday] 取实时行情 ok 14/14
[intraday] 估算分 ok 10 条预警
[intraday] 推送 ok 2 条
ok 

/dev/vda2        40G   38G  155M 100% /
Mem:            3723        1374        1026           3        1597        2348
```
