# 部署 ccba4a1d · 2026-11-27 11:30:53 · success

提交：行情改用腾讯日K；添加自选支持代码/名称/拼音首字母联想

- TSP 的免费上游 TickFlow 对服务器返回 403，默认数据源改为腾讯前复权日K（免 Key，带当天实时蜡烛，自动翻页）

## 部署输出

```
.....................                                                    [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 9 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 9 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
21 passed, 21 warnings in 17.53s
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
21 passed, 21 warnings in 29.56s
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 ccba4a1df764658ba22b0e5e2e1c93d5929b633b
```

## 服务器状态

```
版本：ccba4a1df764658ba22b0e5e2e1c93d5929b633b
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               Up 35 minutes ghcr.io/shy3130/tick-stock-panel:v0.4.1
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                            LEFT LAST PASSED UNIT                   ACTIVATES
Fri 2026-11-27 14:30:00 CST 2h 59min -         - tsignal-intraday.timer tsignal-intraday.service
Fri 2026-11-27 15:30:00 CST 3h 59min -         - tsignal-close.timer    tsignal-close.service
Fri 2026-11-27 20:30:00 CST       8h -         - tsignal-backup.timer   tsignal-backup.service

3 timers listed.

最近任务日志：

/dev/vda2        40G   38G  395M  99% /
Mem:            3723        1862         826           3        1324        1860
```
