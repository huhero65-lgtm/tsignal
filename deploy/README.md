# 部署说明

做T信号部署在跑 quant-system 的同一台腾讯云 Ubuntu 服务器上，两套系统互不影响。

| 项目 | tsignal | quant-system（不碰） |
|---|---|---|
| 目录 | `/srv/tsignal` | `/srv/quant` |
| 系统用户 | `tsignal` | `quant` |
| 网站端口（HTTPS） | 8444 | 8443 |
| 本机端口 | 网站 8090 | 8000 |
| systemd | `tsignal-web`、`tsignal-intraday/close/backup.timer` | `quant-*` |
| Nginx 站点 | `/etc/nginx/sites-available/tsignal` | `quant` |

## 发布流程

1. 代码合入 `main`（每次推送自动跑测试）。
2. 把要上线的提交推到 `release` 分支：`git push origin main:release`。
3. GitHub Actions「部署到服务器」依次执行：
   - 测试
   - 服务器初始化（幂等）
   - 上传代码
   - 新版本目录里自检
   - 等收盘任务结束后切换
   - 健康检查，失败自动回退到上一版本
4. 部署记录写在 `deploy-log` 分支的 `latest.md`，记录里的服务器 IP 会被替换掉。

## 第一次部署

1. **配置 GitHub Secrets**：在仓库 Settings → Secrets and variables → Actions 里填写。
   - 和 quant-system 相同的三项：`SERVER_HOST`、`SERVER_USER`、`SERVER_SSH_KEY`。
   - `ADMIN_PASSWORD`：网站管理员 admin 的初始密码，至少 8 位，含字母和数字。
   - `WECOM_WEBHOOK`：企业微信群机器人地址。
2. **第一次推送 `release`**。服务器会装好网站。
   - 行情取腾讯（免 Key），股票列表取新浪（备用东方财富），部署完就能加自选。
   - 腾讯云控制台的防火墙 / 安全组要放行 TCP 8444。
   - 如果 nginx 重载被拒绝（部署会报错并打印原因），在服务器上执行 `sudo nginx -t && sudo systemctl restart nginx` 后重新部署。
3. **打开网站**：https://<服务器IP>:8444 。证书是自签的，浏览器会提示不安全，确认继续即可。
   - 用 admin 登录，在「用户管理」里建其他用户。
   - 在「设置」里填自己的企业微信成员 ID 或手机号，推送时用来 @ 你。
   - 点「发送测试消息」，确认群里收到。
4. **验证数据**：加几只自选股，看详情页 K 线和信号是否正常。第一个交易日 15:30 后到「设置与运行状态」看收盘任务的时间线。

## 定时任务

| 时间 | 任务 | 说明 |
|---|---|---|
| 工作日 11:00、14:30 | `tsignal-intraday` | 用实时价估算分数。14:30 推送企业微信，11:00 只在页面显示。允许失败，失败只记录 |
| 工作日 15:30 | `tsignal-close` | 每 15 分钟检查一次当天日 K 是否到位，最晚等到 19:00；然后算分、判定信号、推送、刷新排行榜 |
| 每天 20:30 | `tsignal-backup` | 备份数据库到 `/srv/tsignal/backup`，保留 30 天 |

另有“每日大盘复盘”（不在服务器上跑）：Claude 的定时任务“A股每日盘后复盘（邮件）”工作日 18:30 写好文章、发到邮箱后，
把全文提交到代码库的 `reviews` 分支（`reviews/YYYY-MM-DD.md`）；推送会触发工作流“同步大盘复盘”（`.github/workflows/sync-reviews.yml`），
用部署用的 SSH 密钥把文章拷到 `/srv/tsignal/reviews/`，页面 `review.html` 直接读这个目录。
漏同步时可在 GitHub 的 Actions 里手动运行该工作流（全部重拷一遍），或由管理员调用 `POST /api/admin/review` 补发一篇。
同步时，工作流还会把当天的复盘用 Chrome 渲染成手机长图（`deploy/review_image.py`），拷到服务器后启动 `tsignal-review-push`（无定时器的一次性任务），
由服务器把“标题 + 导语 + 网页链接”和长图推到企业微信群；同一天只推一次，可在设置页的推送开关里关掉。

板块热点（`sectors.html`）：用户从东方财富概念板块里下拉选择要跟踪的板块，系统按热度分成三类。收盘任务会补板块日K（步骤“板块”）。
工作流“板块数据导出”（`.github/workflows/export-sectors.yml`，交易日 17:10）在服务器上启动 `tsignal-sector-export`，
把所有人跟踪的板块数据导出到 reviews 分支的 `sectors/watch.json`；Claude 的定时任务“板块热点点评”读它、再查新闻，
写好 `sectors/YYYY-MM-DD.md` 推到 reviews 分支，由“同步大盘复盘”拷到服务器 `/srv/tsignal/reviews/sectors/`，页面顶部和每个板块的详情里显示。

非交易日任务会自动跳过，交易日历用 `chinese_calendar`。每年 12 月国务院公布次年放假安排后，升级这个依赖的版本并重新部署：改 `requirements.txt` 里的最低版本即可，部署时会自动重装依赖。

## 常用运维命令（服务器上）

```bash
systemctl status tsignal-web                          # 网站
systemctl list-timers 'tsignal-*'                     # 下次运行时间
sudo tail -f /srv/tsignal/logs/jobs.log               # 定时任务输出
sudo tail -f /srv/tsignal/logs/tsignal.log            # 应用日志
sudo systemctl start tsignal-close                    # 手动跑一次收盘任务（也可以在网页设置页点“立即重新算分”）
```

## 密钥

- 密钥只放在两处：服务器 `/srv/tsignal/secrets.env`（root，权限 600）和 GitHub Secrets。
  - 服务器文件里有：`WECOM_WEBHOOK`、`WECOM_CORP_ID`、`WECOM_AGENT_ID`、`WECOM_APP_SECRET`、`CRM_URL`、`CRM_TOKEN`（早期版本还有已不用的 `TSP_*`）。
- 企业微信推送分两条路：
  - 自建应用（`WECOM_CORP_ID` / `WECOM_AGENT_ID` / `WECOM_APP_SECRET`）：按成员账号单独发，每人只收到自己自选的信号。
    在企业微信管理后台“应用管理 → 自建”创建应用，可见范围选要接收推送的成员，并在应用的“企业可信 IP”里加上服务器公网 IP。
    用户在“我的账号”里填成员账号（UserID）；填手机号也行，系统会用应用接口换成成员账号。
  - 群机器人（`WECOM_WEBHOOK`）：只发管理员自己的信号和任务失败提醒，普通用户的自选不进群。
- 部署时 GitHub Secrets 里非空的值会合并进 `secrets.env`。空的不会覆盖服务器上已有的值。
- 代码、日志、推送消息、网页都不会出现这些值。网页只显示“已配置 / 未配置”。

## 不再使用 TSP

早期版本会在服务器上装 tick-stock-panel 容器（`tsignal-tsp`，本机 3018 端口）。现在行情直接取腾讯，部署不再安装它。旧服务器上可以手动清掉：

```bash
sudo docker rm -f tsignal-tsp
sudo docker rmi ghcr.io/shy3130/tick-stock-panel:v0.4.1 ghcr.nju.edu.cn/shy3130/tick-stock-panel:v0.4.1
sudo rm -rf /srv/tsignal/tsp-data /srv/tsignal/tsp_start.sh
```
