# 部署 eb98ce91 · 2026-12-12 10:54:48 · success

提交：每日大盘复盘开头加大盘情绪（温度、情绪周期、七项和前一天比）和当日热点主线，从板块热点页搬过来；企业微信复盘推送开头也带上

## 部署输出

```
..........................................................               [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 23 warnings
tests/test_dbl.py: 3 warnings
tests/test_quant.py: 11 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan dependencies instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).
          
    @app.on_event("startup")

tests/test_app.py: 23 warnings
tests/test_dbl.py: 3 warnings
tests/test_quant.py: 11 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5037: DeprecationWarning: 
          on_event is deprecated, use lifespan dependencies instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
58 passed, 77 warnings in 156.05s (0:02:36)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）
磁盘剩余 7.3G（已用 81%）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
58 passed, 77 warnings in 93.81s (0:01:33)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 eb98ce914667467b2bbb1733959cb0eb5b2b0766
```

## 服务器状态

```
版本：eb98ce914667467b2bbb1733959cb0eb5b2b0766
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                             LEFT LAST                         PASSED UNIT                     ACTIVATES
Sat 2026-12-12 20:30:00 CST        9h Fri 2026-12-11 20:30:00 CST 14h ago tsignal-backup.timer     tsignal-backup.service
Mon 2026-12-14 09:00:05 CST 1 day 22h Fri 2026-12-11 14:59:05 CST 19h ago tsignal-quant-tick.timer tsignal-quant-tick.service
Mon 2026-12-14 14:30:00 CST    2 days Fri 2026-12-11 14:30:00 CST 20h ago tsignal-intraday.timer   tsignal-intraday.service
Mon 2026-12-14 15:30:00 CST    2 days Fri 2026-12-11 15:30:00 CST 19h ago tsignal-close.timer      tsignal-close.service
Mon 2026-12-14 18:00:30 CST    2 days Fri 2026-12-11 21:55:30 CST 12h ago tsignal-feed.timer       tsignal-feed.service

最近任务日志：
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[sector_export] 导出 ok 2 个板块，已写进 Supabase
ok 
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：RemoteProtocolError
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[sector_export] 导出 ok 2 个板块，已写进 Supabase
ok 

/dev/vda2        40G   31G  7.3G  81% /
Mem:            3723        1167         872           3        1976        2555
```
