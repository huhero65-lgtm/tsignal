# 部署 76835d75 · 2026-12-01 17:27:19 · success

提交：自选日报：恢复各部分分析（K线走势、位置与均线、量能、筹码、明日推演、历史参考），每部分压成一两句带判断；修复弹窗内容被裁掉、滚不动

- 新增K线走势：今天的K线形态（大阳/大阴/长上影/长下影/十字星/涨跌停、放量缩量）、跳空、站上或跌破哪条均线、此前连涨连跌、60 日新高新低或距 20 日高点

## 部署输出

```
.................................                                        [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 15 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 15 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
33 passed, 33 warnings in 63.84s (0:01:03)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
33 passed, 33 warnings in 63.35s (0:01:03)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 76835d75b231b0f87e73e23fa95def9e0884e666
```

## 服务器状态

```
版本：76835d75b231b0f87e73e23fa95def9e0884e666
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
Tue 2026-12-01 20:30:00 CST 3h 2min Mon 2026-11-30 20:30:01 CST      20h ago tsignal-backup.timer   tsignal-backup.service
Wed 2026-12-02 14:30:00 CST     21h Tue 2026-12-01 14:30:00 CST 2h 57min ago tsignal-intraday.timer tsignal-intraday.service
Wed 2026-12-02 15:30:00 CST     22h Tue 2026-12-01 15:30:01 CST 1h 57min ago tsignal-close.timer    tsignal-close.service

3 timers listed.

最近任务日志：
[intraday] 交易日检查 ok 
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

/dev/vda2        40G   38G  163M 100% /
Mem:            3723        1413         942           3        1643        2309
```
