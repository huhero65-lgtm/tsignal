# 部署 9cd997c2 · 2026-12-04 11:45:36 · success

提交：复盘 / 板块点评改走 Supabase 中转：定时任务没有 GitHub 权限，改为任务写进 Supabase、服务器每 5 分钟（18:00–22:00）取回存文件并推送；收盘任务把跟踪板块数据写进 Supabase 给板块点评用；管理员可在接口设置中转地址和公开密钥

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
................................................                         [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 19 warnings
tests/test_quant.py: 10 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 19 warnings
tests/test_quant.py: 10 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
48 passed, 61 warnings in 69.16s (0:01:09)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
Created symlink /etc/systemd/system/timers.target.wants/tsignal-feed.timer → /etc/systemd/system/tsignal-feed.timer.
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
48 passed, 61 warnings in 80.58s (0:01:20)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 9cd997c26178cc16fe88e5a517bb1180806acdfb
```

## 服务器状态

```
版本：9cd997c26178cc16fe88e5a517bb1180806acdfb
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                            LEFT LAST                         PASSED UNIT                     ACTIVATES
Fri 2026-12-04 11:46:05 CST      23s Fri 2026-12-04 11:45:06 CST 35s ago tsignal-quant-tick.timer tsignal-quant-tick.service
Fri 2026-12-04 14:30:00 CST 2h 44min Thu 2026-12-03 14:30:01 CST 21h ago tsignal-intraday.timer   tsignal-intraday.service
Fri 2026-12-04 15:30:00 CST 3h 44min Thu 2026-12-03 15:30:01 CST 20h ago tsignal-close.timer      tsignal-close.service
Fri 2026-12-04 18:00:30 CST       6h -                                 - tsignal-feed.timer       tsignal-feed.service
Fri 2026-12-04 20:30:00 CST       8h Thu 2026-12-03 20:30:01 CST 15h ago tsignal-backup.timer     tsignal-backup.service

最近任务日志：
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：RemoteProtocolError
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[sector_export] 导出 ok 2 个板块
ok 
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：RemoteProtocolError
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[sector_export] 导出 ok 2 个板块
ok 
/srv/tsignal/backup/tsignal-20261203.db

/dev/vda2        40G   38G   74M 100% /
Mem:            3723        1370        1571           3        1052        2352
```
