# 部署 69f3a051 · 2026-12-03 10:42:11 · success

提交：量化交易：按真实交易模拟——盘中每分钟撮合限价买单（记成交时间），卖出改为次日开盘价

- quant.tick：开盘价≤限价按开盘价、盘中碰到限价按限价成交；卖单按开盘价，开盘跌停等打开后按实时价

## 部署输出

```
......................................                                   [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 16 warnings
tests/test_quant.py: 4 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 16 warnings
tests/test_quant.py: 4 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
38 passed, 43 warnings in 45.13s
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
Created symlink /etc/systemd/system/timers.target.wants/tsignal-quant-tick.timer → /etc/systemd/system/tsignal-quant-tick.timer.
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
38 passed, 43 warnings in 70.09s (0:01:10)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 69f3a0514b103cde7ca1dd849d8b8381179239c4
```

## 服务器状态

```
版本：69f3a0514b103cde7ca1dd849d8b8381179239c4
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
Thu 2026-12-03 10:43:05 CST      49s Thu 2026-12-03 10:42:05 CST 10s ago tsignal-quant-tick.timer tsignal-quant-tick.service
Thu 2026-12-03 14:30:00 CST 3h 47min Wed 2026-12-02 14:30:01 CST 20h ago tsignal-intraday.timer   tsignal-intraday.service
Thu 2026-12-03 15:30:00 CST 4h 47min Wed 2026-12-02 15:30:01 CST 19h ago tsignal-close.timer      tsignal-close.service
Thu 2026-12-03 20:30:00 CST       9h Wed 2026-12-02 20:30:01 CST 14h ago tsignal-backup.timer     tsignal-backup.service


最近任务日志：

命令行：python -m app.cli <命令>

  serve                 启动网页服务
  close [--no-wait]     15:30 收盘确认（systemd 定时器调用）
  intraday              14:30 盘中预警
  rescore               手动重算（跳过等待，有变化时发更正）
  backup                备份数据库（保留 30 天）
  push-review [日期]     推送当天（或指定日期）的大盘复盘到企业微信群（复盘同步后由 GitHub 工作流调用）
  quant-settle [日期] [--force]  量化交易（热点主线做T版）结算，默认最近一个已收盘的交易日
  export-sectors        导出跟踪的板块数据（reviews/sectors/watch.json），供 Claude 写板块点评
  create-admin          创建管理员（读环境变量 ADMIN_USERNAME / ADMIN_PASSWORD，已存在则跳过）
  add USER CODE...      给用户加自选（初始化 / 测试用）
  evaluate CODE         重跑某只股票的历史评估


/dev/vda2        40G   38G  109M 100% /
Mem:            3723        1610        1348           3        1038        2113
```
