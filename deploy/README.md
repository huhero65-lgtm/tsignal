# 部署说明

做T信号部署在跑 quant-system 的同一台腾讯云 Ubuntu 服务器上，两套系统互不影响。

| 项目 | tsignal | quant-system（不碰） |
|---|---|---|
| 目录 | `/srv/tsignal` | `/srv/quant` |
| 系统用户 | `tsignal` | `quant` |
| 网站端口（HTTPS） | 8444 | 8443 |
| 本机端口 | 网站 8090，TSP 3018 | 8000 |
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
2. **第一次推送 `release`**。服务器会装好网站，并在后台下载 TSP 容器（只监听本机 3018 端口）。
   - 行情默认取腾讯（免 Key），股票列表取新浪（备用东方财富），部署完就能加自选，不需要 TSP。
   - 腾讯云控制台的防火墙 / 安全组要放行 TCP 8444。
   - 如果 nginx 重载被拒绝（部署会报错并打印原因），在服务器上执行 `sudo nginx -t && sudo systemctl restart nginx` 后重新部署。
3. **（可选）改用 TSP 行情**：在 TSP 里创建开放接口 Token，并在 `tsignal.env` 里把 `TSIGNAL_SOURCE` 改成 `tsp`。TSP 不对外开放，先从你的电脑建 SSH 隧道：
   ```bash
   ssh -L 3018:127.0.0.1:3018 ubuntu@<服务器IP>
   ```
   - 浏览器打开 http://localhost:3018 。
   - TSP 的访问密码在服务器 `/srv/tsignal/secrets.env` 的 `TSP_AUTH_PASSWORD` 里，用 `sudo cat` 查看。
   - 在「设置 → 数据源」检测数据源。免费模式即可取日 K。
   - 在「设置 → 开放接口」新建 Token，权限只勾 `read:market`。
4. **把 Token 填进 GitHub Secrets 的 `TSP_TOKEN`**，然后重新运行部署：在 Actions 页面点 Run workflow，或再推一次 `release`。
5. **打开网站**：https://<服务器IP>:8444 。证书是自签的，浏览器会提示不安全，确认继续即可。
   - 用 admin 登录，在「用户管理」里建其他用户。
   - 在「设置」里填自己的企业微信成员 ID 或手机号，推送时用来 @ 你。
   - 点「发送测试消息」，确认群里收到。
6. **验证数据**：加几只自选股，看详情页 K 线和信号是否正常。第一个交易日 15:30 后到「设置与运行状态」看收盘任务的时间线。

## 定时任务

| 时间 | 任务 | 说明 |
|---|---|---|
| 工作日 14:30 | `tsignal-intraday` | 用实时价估算分数，推送预警。允许失败，失败只记录 |
| 工作日 15:30 | `tsignal-close` | 每 15 分钟检查一次当天日 K 是否到位，最晚等到 19:00；然后算分、判定信号、推送、刷新排行榜 |
| 每天 20:30 | `tsignal-backup` | 备份数据库到 `/srv/tsignal/backup`，保留 30 天 |

非交易日任务会自动跳过，交易日历用 `chinese_calendar`。每年 12 月国务院公布次年放假安排后，升级这个依赖的版本并重新部署：改 `requirements.txt` 里的最低版本即可，部署时会自动重装依赖。

## 常用运维命令（服务器上）

```bash
systemctl status tsignal-web                          # 网站
systemctl list-timers 'tsignal-*'                     # 下次运行时间
sudo tail -f /srv/tsignal/logs/jobs.log               # 定时任务输出
sudo tail -f /srv/tsignal/logs/tsignal.log            # 应用日志
sudo systemctl start tsignal-close                    # 手动跑一次收盘任务（也可以在网页设置页点“立即重新算分”）
docker logs --tail 50 tsignal-tsp                     # TSP
```

## 密钥

- 密钥只放在两处：服务器 `/srv/tsignal/secrets.env`（root，权限 600）和 GitHub Secrets。
  - 服务器文件里有：`TSP_AUTH_PASSWORD`、`TSP_TOKEN`、`WECOM_WEBHOOK`、`CRM_URL`、`CRM_TOKEN`。
- 部署时 GitHub Secrets 里非空的值会合并进 `secrets.env`。空的不会覆盖服务器上已有的值。
- 代码、日志、推送消息、网页都不会出现这些值。网页只显示“已配置 / 未配置”。
