# 部署 fd1db857 · 2026-11-27 11:08:50 · success

提交：部署：TSP 镜像已存在则跳过下载，ghcr.io 超时后改用南大镜像站

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
................                                                         [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
16 passed, 1 warning in 23.75s
== 软件包（已安装的不动）
== 用户与目录
== TSP（官方镜像，固定版本，只监听本机 3018）
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
16 passed, 1 warning in 29.23s
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 fd1db857359c653904dae6d226b1092c635d3a74
```

## 服务器状态

```
版本：fd1db857359c653904dae6d226b1092c635d3a74
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               Up 13 minutes ghcr.io/shy3130/tick-stock-panel:v0.4.1
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                            LEFT LAST PASSED UNIT                   ACTIVATES
Fri 2026-11-27 14:30:00 CST 3h 21min -         - tsignal-intraday.timer tsignal-intraday.service
Fri 2026-11-27 15:30:00 CST 4h 21min -         - tsignal-close.timer    tsignal-close.service
Fri 2026-11-27 20:30:00 CST       9h -         - tsignal-backup.timer   tsignal-backup.service

3 timers listed.

最近任务日志：

/dev/vda2        40G   38G  408M  99% /
Mem:            3723        1798         568           3        1649        1924
```
