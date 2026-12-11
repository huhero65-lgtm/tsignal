# 部署 6e12e7c8 · 2026-12-11 21:15:49 · success

提交：龙头：连板中途直接跌停 / 大跌才按转弱算，已断板老龙头补跌只写说明；详情 10 日表格可横向滚动，不再压住右边

## 部署输出

```
.........................................................                [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 22 warnings
tests/test_dbl.py: 3 warnings
tests/test_quant.py: 11 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan dependencies instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).
          
    @app.on_event("startup")

tests/test_app.py: 22 warnings
tests/test_dbl.py: 3 warnings
tests/test_quant.py: 11 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5037: DeprecationWarning: 
          on_event is deprecated, use lifespan dependencies instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
57 passed, 75 warnings in 84.66s (0:01:24)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）
磁盘剩余 7.2G（已用 82%）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
57 passed, 75 warnings in 91.09s (0:01:31)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 6e12e7c886a77ca4d8a9073976a092b9b9660bd6
```

## 服务器状态

```
版本：6e12e7c886a77ca4d8a9073976a092b9b9660bd6
tsignal-web              active
tsignal-intraday.timer   active
tsignal-close.timer      active
tsignal-backup.timer     active
TSP 容器               
网站健康检查       200
TSP Token                已配置
企业微信 Webhook     已配置

下次定时任务：
NEXT                            LEFT LAST                              PASSED UNIT                     ACTIVATES
Fri 2026-12-11 21:20:30 CST 4min 34s Fri 2026-12-11 21:15:30 CST      25s ago tsignal-feed.timer       tsignal-feed.service
Sat 2026-12-12 20:30:00 CST      23h Fri 2026-12-11 20:30:00 CST    45min ago tsignal-backup.timer     tsignal-backup.service
Mon 2026-12-14 09:00:05 CST   2 days Fri 2026-12-11 14:59:05 CST       6h ago tsignal-quant-tick.timer tsignal-quant-tick.service
Mon 2026-12-14 14:30:00 CST   2 days Fri 2026-12-11 14:30:00 CST       6h ago tsignal-intraday.timer   tsignal-intraday.service
Mon 2026-12-14 15:30:00 CST   2 days Fri 2026-12-11 15:30:00 CST 5h 45min ago tsignal-close.timer      tsignal-close.service

最近任务日志：
板块日K BK0995 当天按成分股估算：-2.55%
[close] 板块 warn 0/2 个，2 个按成分股估算
东方财富日K断连，10 分钟内改用新浪 / 腾讯日K
[close] 量化交易 ok 净值 2,010 万，成交 0 笔，明日计划 0 条
[close] 双涨停 ok 净值 2,003 万，持仓 3 只；今天涨停 53 只，新连板 11，进入观察 3，买 1 笔、卖 0 笔
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[close] 板块数据导出 ok 2 个板块，已写进 Supabase
证券列表已更新：7328 条
[close] 证券列表 ok 7328 条
ok 
/srv/tsignal/backup/tsignal-20261211.db

/dev/vda2        40G   31G  7.2G  82% /
Mem:            3723        1128        1782           3        1105        2594
```
