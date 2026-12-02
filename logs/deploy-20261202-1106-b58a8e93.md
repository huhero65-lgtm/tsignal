# 部署 b58a8e93 · 2026-12-02 11:06:44 · success

提交：板块热点：分类改为手动——添加时选择加入一类 / 二类 / 三类，表格里可随时调整；热度分保留作参考

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
..................................                                       [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 16 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 16 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
34 passed, 35 warnings in 42.64s
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
34 passed, 35 warnings in 66.59s (0:01:06)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 b58a8e93d58bc22dc7f9b8d0c08b552480eb365e
```

## 服务器状态

```
版本：b58a8e93d58bc22dc7f9b8d0c08b552480eb365e
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                            LEFT LAST                         PASSED UNIT                   ACTIVATES
Wed 2026-12-02 14:30:00 CST 3h 23min Tue 2026-12-01 14:30:00 CST 20h ago tsignal-intraday.timer tsignal-intraday.service
Wed 2026-12-02 15:30:00 CST 4h 23min Tue 2026-12-01 15:30:01 CST 19h ago tsignal-close.timer    tsignal-close.service
Wed 2026-12-02 20:30:00 CST       9h Tue 2026-12-01 20:30:01 CST 14h ago tsignal-backup.timer   tsignal-backup.service

3 timers listed.

最近任务日志：
[intraday] 取实时行情 ok 14/14
[intraday] 估算分 ok 10 条预警
[intraday] 推送 ok 2 条
ok 
[close] 交易日检查 ok 
[close] 等待数据 running 0/17
[close] 等待数据 running 17/17 已有当天日K
[close] 等待数据 ok 17/17
[close] 算分与信号 ok 17 只
[close] 推送 ok 1 条
[close] 排行榜 ok 
[close] 日报 ok 17/17 只
[close] 分钟线 ok 17/17 只，10880 行
ok 
/srv/tsignal/backup/tsignal-20261201.db

/dev/vda2        40G   38G  194M 100% /
Mem:            3723        1681        1228           3        1088        2042
```
