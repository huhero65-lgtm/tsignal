# 部署 741a4f99 · 2026-12-08 09:27:36 · failure

提交：复盘推送改为全文直接发群：小标题加粗、【】重点标色，超长自动拆条，末尾附网页链接

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
...................................................                      [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 22 warnings
tests/test_quant.py: 10 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 22 warnings
tests/test_quant.py: 10 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
51 passed, 67 warnings in 75.07s (0:01:15)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）
  File "/usr/lib/python3.12/tempfile.py", line 362, in _get_default_tempdir
    raise FileNotFoundError(_errno.ENOENT,
FileNotFoundError: [Errno 2] No usable temporary directory found in ['/tmp', '/var/tmp', '/usr/tmp', '/srv/tsignal/releases/741a4f99f3f3a740589168d1156f1c8de7ebfba8']
```

## 服务器状态

```
版本：76643546b8da06827e380cfae86c188207e95e2e
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                           LEFT LAST                         PASSED UNIT                     ACTIVATES
Tue 2026-12-08 09:28:05 CST     26s Tue 2026-12-08 09:27:05 CST 33s ago tsignal-quant-tick.timer tsignal-quant-tick.service
Tue 2026-12-08 14:30:00 CST 5h 2min Mon 2026-12-07 14:30:01 CST 18h ago tsignal-intraday.timer   tsignal-intraday.service
Tue 2026-12-08 15:30:00 CST      6h Mon 2026-12-07 15:30:01 CST 17h ago tsignal-close.timer      tsignal-close.service
Tue 2026-12-08 18:00:30 CST      8h Mon 2026-12-07 21:55:30 CST 11h ago tsignal-feed.timer       tsignal-feed.service
Tue 2026-12-08 20:30:00 CST     11h Mon 2026-12-07 20:30:01 CST 12h ago tsignal-backup.timer     tsignal-backup.service

最近任务日志：
ok 
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：RemoteProtocolError
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[sector_export] 导出 ok 2 个板块，已写进 Supabase
ok 
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：RemoteProtocolError
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[sector_export] 导出 ok 2 个板块，已写进 Supabase
ok 

/dev/vda2        40G   38G     0 100% /
Mem:            3723        1329         840           3        1825        2394
```
