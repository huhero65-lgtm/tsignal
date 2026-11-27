# 部署 0493b0cc · 2026-11-27 10:32:17 · success

提交：部署：TSP 镜像改为后台下载，网站部署不再等待 ghcr.io

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
................                                                         [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
16 passed, 1 warning in 17.11s
== 软件包（已安装的不动）
== 用户与目录
== TSP（官方镜像，固定版本，只监听本机 3018）
Running as unit: tsignal-tsp-pull.service; invocation ID: 66e2c7f8ea474d81b3dde3d0ac0df0c0
TSP 镜像在后台下载，完成后自动启动。首次使用需要在 TSP 里创建开放接口 Token，见 deploy/README.md
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
Rule added
Rule added (v6)
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
16 passed, 1 warning in 28.65s
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
已创建管理员 admin
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
Created symlink /etc/systemd/system/timers.target.wants/tsignal-intraday.timer → /etc/systemd/system/tsignal-intraday.timer.
Created symlink /etc/systemd/system/timers.target.wants/tsignal-close.timer → /etc/systemd/system/tsignal-close.timer.
Created symlink /etc/systemd/system/timers.target.wants/tsignal-backup.timer → /etc/systemd/system/tsignal-backup.timer.
✓ 已启用版本 0493b0ccab208fcb22b3ad1bb02a671ffa248624
```

## 服务器状态

```
版本：0493b0ccab208fcb22b3ad1bb02a671ffa248624
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               
网站健康检查       200
TSP Token                未配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                            LEFT LAST PASSED UNIT                   ACTIVATES
Fri 2026-11-27 14:30:00 CST 3h 57min -         - tsignal-intraday.timer tsignal-intraday.service
Fri 2026-11-27 15:30:00 CST 4h 57min -         - tsignal-close.timer    tsignal-close.service
Fri 2026-11-27 20:30:00 CST       9h -         - tsignal-backup.timer   tsignal-backup.service

3 timers listed.

最近任务日志：

/dev/vda2        40G   36G  1.9G  96% /
Mem:            3723        1678         164           3        2162        2045
```
