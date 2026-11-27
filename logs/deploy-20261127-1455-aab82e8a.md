# 部署 aab82e8a · 2026-11-27 14:55:06 · success

提交：主指标改为缠论（阈值 33 / −47），只推送缠论；量价改为页面显示

依据 docs/strategy.md 4.2：管理员自选 5 只，缠论日K双向（前后各 5% 灵敏度）前后两段都降低持仓成本，量价接近持平。

## 部署输出

```
...........................                                              [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 10 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 10 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
27 passed, 23 warnings in 24.94s
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
27 passed, 23 warnings in 29.34s
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 aab82e8a08d8c6b1cfd79981f809121ef82ae78b
```

## 服务器状态

```
版本：aab82e8a08d8c6b1cfd79981f809121ef82ae78b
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
Fri 2026-11-27 15:30:00 CST    34min -                                   - tsignal-close.timer    tsignal-close.service
Fri 2026-11-27 20:30:00 CST 5h 34min -                                   - tsignal-backup.timer   tsignal-backup.service
Mon 2026-11-30 14:30:00 CST   2 days Fri 2026-11-27 14:30:01 CST 25min ago tsignal-intraday.timer tsignal-intraday.service

3 timers listed.

最近任务日志：
[intraday] 交易日检查 ok 
[intraday] 取实时行情 ok 10/10
[intraday] 估算分 ok 0 条预警
[intraday] 推送 skipped 没有预警
ok 

/dev/vda2        40G   38G  435M  99% /
Mem:            3723        1486        1033           3        1486        2237
```
