# 部署 357d759b · 2026-12-01 15:36:06 · success

提交：自选日报：每只股票顶部改成一句话结论 + 最多 3 条要点，详细数据默认收起

- 结论 = 状态（高位强势 / 上升趋势 / 区间震荡 / 下降趋势 / 低位弱势等）+ 该怎么做（今日信号、进行中做T的止盈止损价、或不追高 / 不抄底 / 不动）

## 部署输出

```
...............................                                          [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 13 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 13 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
31 passed, 29 warnings in 54.50s
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
31 passed, 29 warnings in 64.24s (0:01:04)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 357d759bc8e96d5ab55ce480c273c9b122158a3f
```

## 服务器状态

```
版本：357d759bc8e96d5ab55ce480c273c9b122158a3f
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                            LEFT LAST                             PASSED UNIT                   ACTIVATES
Tue 2026-12-01 20:30:00 CST 4h 53min Mon 2026-11-30 20:30:01 CST     19h ago tsignal-backup.timer   tsignal-backup.service
Wed 2026-12-02 14:30:00 CST      22h Tue 2026-12-01 14:30:00 CST 1h 6min ago tsignal-intraday.timer tsignal-intraday.service
Wed 2026-12-02 15:30:00 CST      23h Tue 2026-12-01 15:30:01 CST    6min ago tsignal-close.timer    tsignal-close.service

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

/dev/vda2        40G   38G  144M 100% /
Mem:            3723        1392         996           3        1610        2330
```
