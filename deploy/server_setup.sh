#!/usr/bin/env bash
# 服务器初始化（幂等：每次部署都跑一遍，做过的步骤自动跳过）。由部署流程以 root 执行：
#   sudo bash server_setup.sh <服务器公网IP> [网站端口]
# 这台服务器上已有 quant-system（/srv/quant、8443 端口、quant-* 服务）和其他站点。
# 本脚本只新增 tsignal 自己的文件、用户、端口和服务，不读写、不修改它们。
set -euo pipefail
IP="${1:?需要服务器公网 IP}"
PORT="${2:-8444}"                  # 网站端口：80/443 属于其他站点，8443 属于 quant-system
APP_PORT=8090                      # 网站进程只监听本机
TSP_PORT="${TSP_PORT:-3018}"       # TSP 只监听本机
TSP_IMAGE="${TSP_IMAGE:-ghcr.io/shy3130/tick-stock-panel:v0.4.1}"
D=/srv/tsignal

. /etc/os-release
if [[ "$ID" != ubuntu ]] || ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
  echo "✗ 只支持 Ubuntu 22.04+ 且 Python ≥ 3.11（当前：$PRETTY_NAME）"; exit 1
fi
for p in 8443; do
  [[ "$PORT" == "$p" ]] && { echo "✗ 端口 $PORT 属于 quant-system，不能用"; exit 1; }
done

echo "== 软件包（已安装的不动）"
export DEBIAN_FRONTEND=noninteractive
need=()
for p in python3-venv nginx rsync curl openssl; do dpkg -s "$p" >/dev/null 2>&1 || need+=("$p"); done
if ((${#need[@]})); then apt-get update -q && apt-get install -y -q "${need[@]}"; fi
if ! command -v docker >/dev/null 2>&1; then
  apt-get update -q && apt-get install -y -q docker.io && systemctl enable --now docker
fi

echo "== 用户与目录"
id tsignal >/dev/null 2>&1 || useradd --system --home-dir $D --shell /usr/sbin/nologin tsignal
mkdir -p $D/{db,logs,backup,releases,incoming,tsp-data,tls}
chown -R tsignal:tsignal $D/{db,logs,backup}
chmod 700 $D/incoming
if [[ ! -f $D/secrets.env ]]; then
  ( umask 077
    echo "# tsignal 密钥（root 600）。由部署流程从 GitHub Secrets 合并写入，不要提交到代码库。"
    echo "TSP_AUTH_PASSWORD=$(head -c 48 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 24)"
  ) > $D/secrets.env
fi
chown root:root $D/secrets.env; chmod 600 $D/secrets.env
cat > $D/tsignal.env <<C
# 非密钥配置（每次部署覆盖）
TSIGNAL_DB=$D/db/tsignal.db
TSIGNAL_LOG_DIR=$D/logs
TSIGNAL_BACKUP_DIR=$D/backup
TSIGNAL_HOST=127.0.0.1
TSIGNAL_PORT=$APP_PORT
TSIGNAL_SOURCE=tencent
TSP_BASE_URL=http://127.0.0.1:$TSP_PORT
PUBLIC_URL=https://$IP:$PORT
PYTHONUNBUFFERED=1
NUMBA_CACHE_DIR=$D/logs/.numba
C

echo "== TSP（官方镜像，固定版本，只监听本机 $TSP_PORT）"
if ! docker ps --format '{{.Names}}' | grep -qx tsignal-tsp; then
  if docker ps -a --format '{{.Names}}' | grep -qx tsignal-tsp; then
    docker start tsignal-tsp
  else
    if ss -ltn "( sport = :$TSP_PORT )" | grep -q LISTEN; then
      echo "✗ 本机 $TSP_PORT 端口已被占用：设置 TSP_PORT 换一个端口再部署"; exit 1
    fi
    # 从 ghcr.io 拉镜像在国内可能要几十分钟：放到后台临时服务里拉，部署不等它。
    # 拉完自动启动容器；进度看 journalctl -u tsignal-tsp-pull -f
    cat > $D/tsp_start.sh <<C
#!/usr/bin/env bash
set -euo pipefail
# 本机已有镜像就不下载；否则先试 ghcr.io，再试国内镜像站，每次最多 20 分钟，防止连接卡死
if ! docker image inspect "$TSP_IMAGE" >/dev/null 2>&1; then
  for src in "$TSP_IMAGE" "${TSP_IMAGE/ghcr.io/ghcr.nju.edu.cn}"; do
    if timeout 1200 docker pull "\$src"; then
      [[ "\$src" == "$TSP_IMAGE" ]] || docker tag "\$src" "$TSP_IMAGE"
      break
    fi
  done
fi
docker image inspect "$TSP_IMAGE" >/dev/null
pw=\$(grep '^TSP_AUTH_PASSWORD=' $D/secrets.env | cut -d= -f2-)
docker run -d --name tsignal-tsp --restart unless-stopped -p 127.0.0.1:$TSP_PORT:3018 \\
  -e DATA_DIR=/app/data -e TZ=Asia/Shanghai -e AUTH_PASSWORD="\$pw" -v $D/tsp-data:/app/data "$TSP_IMAGE" >/dev/null
echo "已启动 TSP（$TSP_IMAGE）"
C
    chmod 700 $D/tsp_start.sh
    if systemctl is-active -q tsignal-tsp-pull 2>/dev/null; then
      echo "TSP 镜像仍在后台下载（journalctl -u tsignal-tsp-pull -f 查看进度）"
    else
      systemctl reset-failed tsignal-tsp-pull 2>/dev/null || true
      systemd-run --unit tsignal-tsp-pull --description "下载并启动 TSP" /bin/bash $D/tsp_start.sh >/dev/null
      echo "TSP 镜像在后台下载，完成后自动启动。首次使用需要在 TSP 里创建开放接口 Token，见 deploy/README.md"
    fi
  fi
fi

echo "== 证书（自签；本系统走单独端口）"
if [[ ! -e $D/tls/fullchain.pem || ! -e $D/tls/privkey.pem ]]; then
  openssl req -x509 -newkey rsa:2048 -nodes -days 825 -subj "/CN=$IP" -addext "subjectAltName=IP:$IP" \
    -keyout $D/tls/selfsigned.key -out $D/tls/selfsigned.crt 2>/dev/null
  ln -sfn $D/tls/selfsigned.crt $D/tls/fullchain.pem
  ln -sfn $D/tls/selfsigned.key $D/tls/privkey.pem
fi

echo "== Nginx（只新增一个 $PORT 端口的站点，不改其他站点）"
cat > /etc/nginx/sites-available/tsignal <<C
map \$request_method \$tsignal_login_key { POST \$binary_remote_addr; default ""; }
limit_req_zone \$tsignal_login_key zone=tsignal_login:1m rate=10r/m;
server {
  listen $PORT ssl;
  server_name _;
  ssl_certificate $D/tls/fullchain.pem;
  ssl_certificate_key $D/tls/privkey.pem;
  ssl_protocols TLSv1.2 TLSv1.3;
  server_tokens off;
  client_max_body_size 1m;
  add_header Strict-Transport-Security "max-age=31536000" always;
  error_page 497 =301 https://\$host:$PORT\$request_uri;
  location = /api/auth/login { limit_req zone=tsignal_login burst=5 nodelay; proxy_pass http://127.0.0.1:$APP_PORT; include /etc/nginx/tsignal_proxy.conf; }
  location / { proxy_pass http://127.0.0.1:$APP_PORT; include /etc/nginx/tsignal_proxy.conf; }
}
C
cat > /etc/nginx/tsignal_proxy.conf <<'C'
proxy_set_header Host $host;
proxy_set_header X-Forwarded-For $remote_addr;
proxy_set_header X-Forwarded-Proto https;
proxy_read_timeout 180s;
C
ln -sfn /etc/nginx/sites-available/tsignal /etc/nginx/sites-enabled/tsignal
if ufw status 2>/dev/null | grep -q "Status: active" && ! ufw status | grep -q "^$PORT/tcp"; then ufw allow "$PORT/tcp" comment 'tsignal web'; fi
if nginx -t -q; then
  systemctl reload nginx
  # reload 可能被 nginx 静默拒绝（例如其他站点改了 limit_req_zone 的 key，必须完整重启才生效）
  for i in 1 2 3 4 5; do ss -ltn "( sport = :$PORT )" | grep -q LISTEN && break; sleep 1; done
  if ! ss -ltn "( sport = :$PORT )" | grep -q LISTEN; then
    echo "✗ nginx 重载后 $PORT 端口没有监听。nginx 拒绝了新配置，最近的错误："
    tail -3 /var/log/nginx/error.log || true
    echo "  这通常需要完整重启 nginx（会让本机所有站点中断约 1 秒），本脚本不自动重启。"
    echo "  请在服务器上执行：sudo nginx -t && sudo systemctl restart nginx，然后重新部署。"
    exit 1
  fi
else
  echo "✗ nginx 配置检查不通过，撤下本系统站点，其他站点不受影响"; rm -f /etc/nginx/sites-enabled/tsignal; nginx -t -q && systemctl reload nginx; exit 1
fi

echo "== systemd 服务与定时器"
unit() {   # unit <名字> <说明> <命令> [额外]
  cat > /etc/systemd/system/$1.service <<C
[Unit]
Description=$2
After=network-online.target docker.service
Wants=network-online.target
[Service]
Type=oneshot
User=tsignal
Group=tsignal
WorkingDirectory=$D/app
EnvironmentFile=$D/tsignal.env
EnvironmentFile=$D/secrets.env
ExecStart=$D/venv/bin/python -m app.cli $3
StandardOutput=append:$D/logs/jobs.log
StandardError=append:$D/logs/jobs.log
TimeoutStartSec=5h
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=$D/db $D/logs $D/backup
C
}
cat > /etc/systemd/system/tsignal-web.service <<C
[Unit]
Description=做T信号网站
After=network.target
[Service]
User=tsignal
Group=tsignal
WorkingDirectory=$D/app
EnvironmentFile=$D/tsignal.env
EnvironmentFile=$D/secrets.env
ExecStart=$D/venv/bin/python -m app.cli serve
Restart=always
RestartSec=5
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=$D/db $D/logs $D/backup
[Install]
WantedBy=multi-user.target
C
unit tsignal-intraday "做T信号 14:30 盘中预警" intraday
unit tsignal-close "做T信号 15:30 收盘确认" close
unit tsignal-backup "做T信号 数据库备份" backup
timer() {  # timer <名字> <说明> <OnCalendar>
  cat > /etc/systemd/system/$1.timer <<C
[Unit]
Description=$2
[Timer]
OnCalendar=$3
Persistent=false
AccuracySec=10s
[Install]
WantedBy=timers.target
C
}
timer tsignal-intraday "工作日 14:30 盘中预警（非交易日任务自动跳过）" "Mon..Fri 14:30"
timer tsignal-close "工作日 15:30 收盘确认（等数据最晚到 19:00）" "Mon..Fri 15:30"
timer tsignal-backup "每天 20:30 备份数据库" "*-*-* 20:30"
systemctl daemon-reload
if [[ -L $D/app ]]; then
  systemctl enable --now tsignal-intraday.timer tsignal-close.timer tsignal-backup.timer >/dev/null
fi
echo "✓ 服务器初始化完成"
