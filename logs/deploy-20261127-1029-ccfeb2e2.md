# 部署 ccfeb2e2 · 2026-11-27 10:29:01 · cancelled

提交：部署：校验 SSH 私钥格式，区分登录失败和缺少 sudo 权限

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
................                                                         [100%]
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
16 passed, 1 warning in 16.62s
== 软件包（已安装的不动）
== 用户与目录
== TSP（官方镜像，固定版本，只监听本机 3018）
v0.4.1: Pulling from shy3130/tick-stock-panel
44136fa355b3: Download complete
37fb86c2a767: Pulling fs layer
28fe030e0d13: Pulling fs layer
7efbce397249: Pulling fs layer
53daecf7856e: Pulling fs layer
bbe7053e6def: Pulling fs layer
67aaccb2b562: Pulling fs layer
4814d61cd296: Pulling fs layer
a9dd173d9634: Pulling fs layer
2734043ea9fa: Pulling fs layer
416dc2301a40: Pulling fs layer
7d54834b71b8: Pulling fs layer
d97bfe7ba17a: Pulling fs layer
13d3bbd1ffac: Pulling fs layer
75c4bdc24cb4: Pulling fs layer
19fd75a34ec9: Pulling fs layer
72ba74a3f9f5: Pulling fs layer
830807da8a86: Pulling fs layer
03b98d8c166f: Pulling fs layer
757086092164: Pulling fs layer
3d56357824b2: Pulling fs layer
06d9cc555f42: Pulling fs layer
579695999be1: Pulling fs layer
3b2a687cca58: Pulling fs layer
3b57c0b291d2: Pulling fs layer
bbe7053e6def: Download complete
4814d61cd296: Download complete
28fe030e0d13: Download complete
3d56357824b2: Download complete
06d9cc555f42: Download complete
757086092164: Download complete
6ec7d523dfbc: Download complete
03b98d8c166f: Download complete
830807da8a86: Download complete
72ba74a3f9f5: Download complete
416dc2301a40: Download complete
7d54834b71b8: Download complete
d97bfe7ba17a: Download complete
13d3bbd1ffac: Download complete
2734043ea9fa: Download complete
3b2a687cca58: Download complete
579695999be1: Download complete
19fd75a34ec9: Download complete
53daecf7856e: Download complete
a9dd173d9634: Download complete
7efbce397249: Download complete
37fb86c2a767: Download complete
37fb86c2a767: Pull complete
53daecf7856e: Pull complete
bbe7053e6def: Pull complete
28fe030e0d13: Pull complete
7efbce397249: Pull complete
```

## 服务器状态

```
版本：无
tsignal-web              inactive
tsignal-intraday.timer   inactive
tsignal-close.timer      inactive
tsignal-backup.timer     inactive
TSP 容器               
网站健康检查       000
TSP Token                未配置
企业微信 Webhook     未配置

下次定时任务：
NEXT LEFT LAST PASSED UNIT ACTIVATES

0 timers listed.
Pass --all to see loaded but inactive timers, too.

最近任务日志：

/dev/vda2        40G   36G  2.6G  94% /
Mem:            3723        1325        1230           3        1428        2397
```
