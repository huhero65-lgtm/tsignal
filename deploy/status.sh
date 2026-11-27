#!/usr/bin/env bash
# 服务器状态（root 执行，输出 markdown）。不输出任何密钥。
D=/srv/tsignal
echo; echo "## 服务器状态"; echo; echo '```'
echo "版本：$(cat $D/app/VERSION 2>/dev/null || echo 无)"
for u in tsignal-web tsignal-intraday.timer tsignal-close.timer tsignal-backup.timer; do
  printf '%-24s %s\n' "$u" "$(systemctl is-active $u 2>/dev/null)"
done
printf '%-24s %s\n' "TSP 容器" "$(docker ps --filter name=tsignal-tsp --format '{{.Status}} {{.Image}}' 2>/dev/null || echo 无)"
printf '%-24s %s\n' "网站健康检查" "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8090/healthz)"
printf '%-24s %s\n' "TSP Token" "$(grep -q '^TSP_TOKEN=.\+' $D/secrets.env && echo 已配置 || echo 未配置)"
printf '%-24s %s\n' "企业微信 Webhook" "$(grep -q '^WECOM_WEBHOOK=.\+' $D/secrets.env && echo 已配置 || echo 未配置)"
echo; echo "下次定时任务："; systemctl list-timers 'tsignal-*' --no-pager 2>/dev/null | head -6
echo; echo "最近任务日志："; tail -n 15 $D/logs/jobs.log 2>/dev/null
echo; df -h $D | tail -1; free -m | sed -n 2p
echo '```'
