# 部署 e3155c5d · 2026-12-02 17:24:01 · success

提交：量化交易：东方财富断连时用 push2delay 和腾讯日K兜底；选股失败的主线下次结算补选；强制重算不重复计息

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
....................................                                     [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 16 warnings
tests/test_quant.py: 2 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 16 warnings
tests/test_quant.py: 2 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
36 passed, 39 warnings in 66.45s (0:01:06)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
36 passed, 39 warnings in 68.31s (0:01:08)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 e3155c5df85e80260953a5101e9a22eca1c04265
```

## 服务器状态

```
版本：e3155c5df85e80260953a5101e9a22eca1c04265
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                           LEFT LAST                              PASSED UNIT                   ACTIVATES
Wed 2026-12-02 20:30:00 CST 3h 5min Tue 2026-12-01 20:30:01 CST      20h ago tsignal-backup.timer   tsignal-backup.service
Thu 2026-12-03 14:30:00 CST     21h Wed 2026-12-02 14:30:01 CST 2h 54min ago tsignal-intraday.timer tsignal-intraday.service
Thu 2026-12-03 15:30:00 CST     22h Wed 2026-12-02 15:30:01 CST 1h 54min ago tsignal-close.timer    tsignal-close.service

3 timers listed.

最近任务日志：
[intraday] 取实时行情 ok 18/18
[intraday] 估算分 ok 22 条预警，按现价收盘会出 6 个信号
[intraday] 推送 ok 2 条
ok 
[close] 交易日检查 ok 
[close] 等待数据 running 0/18
[close] 等待数据 running 18/18 已有当天日K
[close] 等待数据 ok 18/18
[close] 算分与信号 ok 18 只
[close] 推送 skipped 今日无信号
[close] 排行榜 ok 
[close] 日报 ok 18/18 只
[close] 分钟线 ok 18/18 只，11520 行
[close] 板块 ok 2/2 个
ok 

/dev/vda2        40G   38G  212M 100% /
Mem:            3723        1906         728           3        1363        1816
```
