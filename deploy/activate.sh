#!/usr/bin/env bash
# 启用一个新版本（root 执行）：装依赖 → 新版本目录里跑测试 → 合并密钥 → 建管理员 → 等正在写库的任务写完 → 切换 → 健康检查，失败自动回退。
#   sudo bash /srv/tsignal/releases/<版本>/deploy/activate.sh <版本>
set -euo pipefail
SHA="${1:?需要版本号}"
D=/srv/tsignal
R=$D/releases/$SHA
PIP_INDEX="https://mirrors.cloud.tencent.com/pypi/simple"

echo "$SHA" > $R/VERSION
echo "== 依赖"
[[ -x $D/venv/bin/python ]] || python3 -m venv $D/venv
h=$(sha256sum $R/requirements.txt | cut -c1-16)
if [[ "$(cat $D/venv/.req 2>/dev/null || true)" != "$h" ]]; then
  $D/venv/bin/pip install -q --upgrade pip -i "$PIP_INDEX"
  $D/venv/bin/pip install -q -i "$PIP_INDEX" -r $R/requirements.txt
  echo "$h" > $D/venv/.req
fi

echo "== 自检（新版本目录里跑测试，用临时库，不碰正式数据）"
rm -rf /tmp/pytest-of-tsignal /tmp/tsignal-numba          # 只清本系统自检留下的临时文件
df -h / | tail -1 | awk '{print "磁盘剩余 " $4 "（已用 " $5 "）"}'
chmod -R a+rX $R
cd $R
sudo -u tsignal env HOME=/tmp NUMBA_CACHE_DIR=/tmp/tsignal-numba $D/venv/bin/python -m pytest -q -p no:cacheprovider tests 2>&1 | tail -3
rc=${PIPESTATUS[0]}; rm -rf /tmp/pytest-of-tsignal
[[ $rc -eq 0 ]] || { echo "✗ 自检未通过，保持当前版本"; exit 1; }

echo "== 密钥（来自 GitHub Secrets，合并进 secrets.env）"
if [[ -f $D/incoming/.secrets ]]; then
  tmp=$(mktemp); cp $D/secrets.env "$tmp"
  while IFS= read -r line; do
    [[ "$line" =~ ^([A-Z_]+)=(.*)$ ]] || continue
    k="${BASH_REMATCH[1]}"
    case "$k" in TSP_TOKEN|WECOM_WEBHOOK|WECOM_CORP_ID|WECOM_AGENT_ID|WECOM_APP_SECRET|CRM_URL|CRM_TOKEN|SUPABASE_URL|SUPABASE_KEY|HITHINK_FINANCE_API_KEY) ;; *) continue ;; esac
    grep -v "^$k=" "$tmp" > "$tmp.n" || true; mv "$tmp.n" "$tmp"
    printf '%s\n' "$line" >> "$tmp"
  done < $D/incoming/.secrets
  install -m 600 -o root -g root "$tmp" $D/secrets.env; rm -f "$tmp"
  shred -u $D/incoming/.secrets 2>/dev/null || rm -f $D/incoming/.secrets
  echo "已更新：$(grep -oE '^(TSP_TOKEN|WECOM_WEBHOOK|WECOM_CORP_ID|WECOM_AGENT_ID|WECOM_APP_SECRET|CRM_URL|CRM_TOKEN|SUPABASE_URL|SUPABASE_KEY|HITHINK_FINANCE_API_KEY)=' $D/secrets.env | tr -d '=' | tr '\n' ' ')"
fi

echo "== 管理员（只在没有任何用户时创建）"
if [[ -f $D/incoming/.admin_pw ]]; then
  (cd $R && sudo -u tsignal env $(grep -v '^#' $D/tsignal.env | xargs) ADMIN_USERNAME=admin \
     ADMIN_PASSWORD="$(cat $D/incoming/.admin_pw)" $D/venv/bin/python -m app.cli create-admin) \
    || echo "✗ 管理员没有建成（密码至少 8 位且含字母和数字），修改 ADMIN_PASSWORD 后再部署"
  shred -u $D/incoming/.admin_pw 2>/dev/null || rm -f $D/incoming/.admin_pw
fi

echo "== 有任务在写库 / 推送时等它写完再切换（最多等 30 分钟；收盘任务在等数据时不用等）"
B=$D/db/job.busy
for i in $(seq 1 90); do
  [[ -f $B ]] || break
  pid=$(cut -d' ' -f1 "$B" 2>/dev/null)
  if [[ -z "$pid" ]] || ! kill -0 "$pid" 2>/dev/null; then rm -f "$B"; break; fi
  [[ $i == 1 ]] && echo "任务正在写库（$(cut -d' ' -f2- "$B")），等待中……"
  sleep 20
done
[[ -f $B ]] && { echo "✗ 任务 30 分钟还没写完（$(cat "$B")），这次不切换"; exit 1; }

echo "== 切换版本"
prev=""
if [[ -L $D/app ]]; then prev=$(readlink -f $D/app 2>/dev/null || true); fi
[[ "$prev" == "$R" ]] && prev=""
ln -sfn $R $D/app.new && mv -Tf $D/app.new $D/app
systemctl daemon-reload
systemctl enable tsignal-web >/dev/null 2>&1 || true
systemctl restart tsignal-web
code=000
for i in $(seq 1 30); do
  code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8090/healthz || true)
  [[ "$code" == 200 ]] && break
  sleep 2
done
if [[ "$code" != 200 ]]; then
  echo "✗ 新版本网站启动失败（HTTP $code），回到上一版本"
  journalctl -u tsignal-web -n 30 --no-pager || true
  if [[ -n "$prev" && -d "$prev" ]]; then
    ln -sfn "$prev" $D/app.new && mv -Tf $D/app.new $D/app; systemctl restart tsignal-web
  else
    systemctl stop tsignal-web; rm -f $D/app
  fi
  exit 1
fi
systemctl enable --now tsignal-intraday.timer tsignal-close.timer tsignal-market.timer tsignal-auction.timer tsignal-backup.timer >/dev/null
# 收盘任务还在等数据（没有写库标记）：旧进程还是旧代码，重启一下用新版本接着等（新版本开头会把旧记录标成“被接替”）
if [[ $(systemctl is-active tsignal-close 2>/dev/null) =~ ^(active|activating)$ && ! -f $B ]]; then
  echo "收盘任务正在等数据，用新版本重新开始"
  systemctl restart --no-block tsignal-close
fi
echo "$SHA $(date '+%F %T')" >> $D/releases/history.txt
ls -1dt $D/releases/*/ | tail -n +6 | { grep -v "$(readlink -f $D/app)" || true; } | xargs -r rm -rf
echo "✓ 已启用版本 $SHA"
