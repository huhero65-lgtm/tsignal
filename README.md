# 读书学习站（study 分支）

把交易类书籍做成可互动的网页学习版：按原书结构讲解，配真实 K 线案例，章末用“跟踪大盘”的预测题和 Claude 对练检验是否学会。第一本是《养家心法》，以后的书按同一套接口加进来。

这个分支和做T系统的 `main`、`release` 完全分开，推送它不会影响做T系统。

## 访问

- 浏览器版（部署在服务器上）：`https://<服务器IP>:8445/`，需要登录：和做T系统共用管理员账号（先登录做T系统 8444，再打开学习站），书架页列出所有书，点进去学习。
- claude.ai 版：每本书另有一个 claude.ai 页面（链接在 `site/books.json` 的 `claude` 字段），多了“和 Claude 对练”和跨设备保存预测。
- 手机对练中转：学习站自己不能请 Claude 出题。在一直开着的电脑上打开 claude.ai 版，点“在这台电脑开启中转”，手机上每章的对练框就能直接练。手机把章节和回答写进 Supabase 表 `study_relay`（每本书一行，id＝书 id），电脑端轮询这张表，用本页讲义和最新大盘自己拼出题提示，请 Claude 回答后写回；手机只传回答，不传提示词。电脑端限制每小时 40 次、每轮 16 条消息、每条回答 800 字。
- 问 Claude：每章对练框下面有提问框，可以问本章没看懂的地方，或拿具体股票按本章方法讨论（不给买卖建议）。claude.ai 版直接问；学习站经中转（`study_relay` 里 `<书id>-ask` 这一行，和对练互不影响）。学习站问到个股时，页面通过同源代理 `/_em/suggest`、`/_em/kline`（nginx 转发东方财富公开接口，同样要登录，不转发本站 cookie）取近 20 日日K；东方财富日K接口拒绝服务器访问时，改走 `/_qq/kline`（腾讯财经日K，没有成交额，换手率按流通市值/股价估算），附在问题后面。claude.ai 版取不了外部网址，改由 Supabase 数据库函数 `public.study_kline(名称或代码)` 去东方财富取（`http` 扩展，结果缓存在 `study_quote` 表 5 分钟；Supabase 在境外，到东方财富的线路时好时坏，所以每步多试几次，东方财富取不到时改用腾讯财经日K）；这个函数和缓存表只给数据库管理连接用，匿名 key 调不了。
- 自测多轮：第一轮是书里固定的 60 道基础题（按章分组，可筛“未答”“答错”）；做完点“再出 60 道新题”，Claude 按讲义分 5 批出题（每批两章、12 道，两批并行；去重后不足 54 道再给题最少的两章补一批），出过的题干以“章|题干”记在本机，出题时告诉 Claude 不要重复，页面再按相似度去重。claude.ai 版直接出；学习站经中转（`study_relay` 里 `<书id>-quiz` 这一行，手机只传出过的题干；电脑端出题时把进度写在 `result.progress`）。每轮成绩记在进度里（`quiz.history`）。

- 聊天窗口（`site/chat.js`，每页右下角“问 Claude”）：手机或电脑上打开学习站，直接和自己电脑上的 Claude Code 说话。消息经 `/_chat/` 存在做T系统的 `relay_msg` 表，电脑上运行的 `claude-bridge.py`（在聊天窗口“连接”里下载，自带配对密钥）主动来取，调用本机 `claude -p` 回答并边答边传。电脑端只放开网页搜索和打开网页。代码在 `main` 分支的 `app/relay.py`、`app/assets_bridge/`。只在和做T系统同机部署时可用；和上面的“中转”互不影响。

- 《资治通鉴》（`books/zztj/`）是阅读器，不是交易书那套章节页：`v/<卷>.json` 是 294 卷原文，`meta.json` 是导读、名篇、词典、年份索引。内容源在 `tools/zztj/`，改完跑 `python tools/zztj/build.py`（要 `opencc-python-reimplemented`）。正文来源：殆知阁标点本为底，缺字据四库胡注本和另一标点本补（`tools/zztj/text/`）；导读、白话、词典是自己写的，没有用出版社的白话译本。进度、收藏存 `study_progress` 的 `zztj:web`（`read` / `marks` 值是毫秒时间，负数 = 取消；`pos` 是读到哪一段）。页面用 `cc-ask` 事件把选中的段落交给聊天窗口。

## 目录

```
site/
  index.html              书架页：读 books.json，显示每本书的章节进度
  books.json              书单（新增一本书就在这里加一条）
  books/<书id>/
    index.html            这本书的学习页（单文件，自带样式、脚本和 K 线数据）
    book.json             这本书的元数据：章节、每章验证题、案例、过关规则
deploy/setup_site.sh      服务器配置：nginx 站点（HTTPS 8445）+ 自签证书，幂等
.github/workflows/deploy-study.yml   推送 study 分支自动部署
```

## 部署

推送 `study` 分支即自动部署（GitHub Actions「部署学习站」）。

- 默认部署到做T系统那台服务器，用已有的 `SERVER_HOST`、`SERVER_USER`、`SERVER_SSH_KEY`，不用另外配置。
- 想放到另一台服务器（例如阿里云），在仓库 Settings → Secrets and variables → Actions 里加 `STUDY_HOST`、`STUDY_USER`、`STUDY_SSH_KEY`，下次推送就会部署到那台。
- 云服务器的安全组 / 防火墙要放行 TCP 8445。
- 登录：
  - 和做T系统在同一台服务器（默认）：共用做T系统的管理员账号。nginx 用 `auth_request` 问做T系统 `/api/admin/users`，已用管理员登录就放行；没登录显示“请先登录做T系统”，普通用户显示“只有管理员能访问”。做T的登录 cookie 对同一 IP 的各个端口都有效，所以登录一次两边通用。
  - 部署到没有做T系统的服务器：改用 Secrets 里的 `STUDY_LOGIN_USER`（账号）和 `STUDY_LOGIN_PASSWORD`（密码，至少 8 位）。都没设置时站点保持锁住，谁都打不开。
- 服务器上只动 `/srv/study` 和 `/etc/nginx/conf.d/study.conf`。
- 国内服务器访问不了谷歌字体，工作流会检查并拒绝含 `fonts.googleapis.com` 的页面。

## 数据接口（Supabase 项目 crwltenijjuiknnrlllu）

### study_market：共享的每日大盘数据（各本书都能读）

每个交易日 18:30 的复盘定时任务写入一行，主键 `date`，`data` 是 JSON：

| 字段 | 含义 |
|---|---|
| `date` | 日期 YYYY-MM-DD |
| `sh` | 上证涨跌幅 % |
| `amt` | 两市成交额（亿元） |
| `zt` / `dt` | 涨停家数 / 跌停家数 |
| `zbr` | 炸板率 % |
| `lb` / `lbNames` | 最高连板数 / 达到最高板的股票名称 |
| `prem` | 昨日涨停股今日平均涨跌幅 % |
| `ztList` | 当日全部涨停股名称（拿不到完整名单就没有这个字段） |
| `stage` | 情绪阶段：冰点／启动／发酵／高潮／分歧／退潮 |
| `theme` / `note` | 主线题材 / 定阶段的一句话理由 |

浏览器读取：`GET /rest/v1/study_market?select=date,data&order=date.desc`（匿名只读）。新书需要别的每日数据时，往 `data` 里加字段，旧页面会忽略不认识的字段。

### study_progress：学习进度（Claude 据此跟进）

主键 `id` = `<书id>:<来源>`，来源是 `me`（claude.ai 版写入）或 `web`（浏览器版写入）。`data` 至少包含：

```json
{
  "book": "yangjia",
  "updated": "2026-12-09T12:00:00Z",
  "done":   ["xu", "c1"],
  "quiz":   {"answered": 10, "correct": 8, "total": 10},
  "verify": {"c1": {"verified": 5, "hits": 4, "pending": 1, "status": "学会了"}},
  "coach":  {"c5": {"level": "掌握", "weak": "高潮日判断", "at": "2026-12-09", "n": 2}},
  "recent": [{"ch": "c1", "base": "2026-12-09", "pick": "收涨", "result": "wait"}]
}
```

匿名用户只能读写 `*:web` 行；`*:me` 行只有服务端（Claude 的连接器）能读写。

## 手机访问

同一个地址电脑和手机都能用，页面按屏幕宽度自动排版。手机上先在同一个浏览器里登录做T系统（8444），再打开学习站；可以用浏览器的“添加到主屏幕”生成图标。微信内置浏览器不接受自签证书，请用 Safari 或 Chrome 打开。

## 新增一本书

1. 复制 `site/books/yangjia/` 为 `site/books/<新书id>/`（id 用小写字母、数字、连字符）。
2. 改学习页里的 `BOOK = {id, title}`（claude.ai 版源文件改好后，用 `python3 deploy/build_book.py <源文件> site/books/<书id>/index.html` 生成学习站版本：去掉谷歌字体、加上手机图标标签），再替换章节内容、案例数据（`KD`、`CASES`）、每章验证题（`QV`）和对练用的章节标题（`CHT`）。验证题的判分函数只读 `study_market` 的字段。
3. 写 `book.json`，并在 `site/books.json` 里加一条。
4. 推送 `study` 分支，自动上线；需要对练的话，再让 Claude 发布一个 claude.ai 版，把链接填进 `books.json` 的 `claude` 字段。

## 大盘数据什么时候更新

工作日北京时间 15:05、15:35、17:00，Supabase 的定时任务（pg_cron：study-market-1505/1535/1700）调用数据库函数 `public.study_market_fetch()`，从东方财富公开接口取当天的涨停池、跌停池、炸板池、昨日涨停表现和指数成交，写进 `study_market`（只写数字，合并更新）。休市日函数自己跳过。情绪阶段 `stage`、主线 `theme`、说明 `note` 仍由晚上的复盘任务写。这两个函数只给数据库管理连接用，匿名 key 调不了。
