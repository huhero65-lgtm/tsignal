# 部署 6ac0aa89 · 2026-12-07 16:39:38 · success

提交：每日大盘复盘：一键复制标题、复制正文（公众号格式，样式写进标签，粘贴到公众号编辑器保留排版）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
................................................                         [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 19 warnings
tests/test_quant.py: 10 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 19 warnings
tests/test_quant.py: 10 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
48 passed, 61 warnings in 60.20s (0:01:00)
== 软件包（已安装的不动）
== 用户与目录
== 证书（自签；本系统走单独端口）
== Nginx（只新增一个 8444 端口的站点，不改其他站点）
== systemd 服务与定时器
✓ 服务器初始化完成
== 依赖
== 自检（新版本目录里跑测试，用临时库，不碰正式数据）

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
48 passed, 61 warnings in 79.98s (0:01:19)
== 密钥（来自 GitHub Secrets，合并进 secrets.env）
已更新：TSP_TOKEN WECOM_WEBHOOK 
== 管理员（只在没有任何用户时创建）
管理员 admin 已存在，跳过
== 等收盘任务跑完再切换（最多等 60 分钟）
== 切换版本
✓ 已启用版本 6ac0aa89dc7e97861bc70fea72d8e6a925554395
```

## 服务器状态

```
版本：6ac0aa89dc7e97861bc70fea72d8e6a925554395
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
Mon 2026-12-07 18:00:30 CST 1h 20min Fri 2026-12-04 21:55:30 CST   2 days ago tsignal-feed.timer       tsignal-feed.service
Mon 2026-12-07 20:30:00 CST 3h 50min Sun 2026-12-06 20:30:01 CST      20h ago tsignal-backup.timer     tsignal-backup.service
Tue 2026-12-08 09:00:05 CST      16h Mon 2026-12-07 14:59:06 CST 1h 40min ago tsignal-quant-tick.timer tsignal-quant-tick.service
Tue 2026-12-08 14:30:00 CST      21h Mon 2026-12-07 14:30:01 CST  2h 9min ago tsignal-intraday.timer   tsignal-intraday.service
Tue 2026-12-08 15:30:00 CST      22h Mon 2026-12-07 15:30:01 CST  1h 9min ago tsignal-close.timer      tsignal-close.service

最近任务日志：
板块日K失败 BK0995：东方财富不可用（kline）：RemoteProtocolError
[close] 板块 warn 0/2 个
板块日K更新失败 BK0995：东方财富不可用（kline）：RemoteProtocolError
板块日K更新失败 BK0917：东方财富不可用（kline）：RemoteProtocolError
东方财富日K断连，10 分钟内改用新浪 / 腾讯日K
后复权系数不连贯（混了不同来源），按不复权算
后复权系数不连贯（混了不同来源），按不复权算
[close] 量化交易 ok 净值 2,000 万，成交 0 笔，明日计划 3 条
板块行情失败，改用成分股估算：东方财富不可用（ulist.np）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
成分股失败，改用数据中心：东方财富不可用（clist）：最近断连，暂用备用数据
[close] 板块数据导出 ok 2 个板块，已写进 Supabase
ok 

/dev/vda2        40G   38G  114M 100% /
Mem:            3723        1352         946           3        1696        2370
```
