#!/usr/bin/env bash
# 学习站服务器配置（幂等，每次部署都跑；由部署流程以 root 执行）。
# 只新增一个 nginx 站点（HTTPS 8445 端口，静态文件 /srv/study/site），不改服务器上的其他站点。
set -euo pipefail
PORT=8445
D=/srv/study
mkdir -p "$D/site" "$D/tls"

if ! command -v nginx >/dev/null 2>&1; then
  if command -v apt-get >/dev/null 2>&1; then apt-get update -q && apt-get install -y -q nginx
  else yum install -y nginx; fi
fi

# 证书：同一台机器上有做T网站的证书就直接复用（浏览器对这台服务器只需确认一次）；
# 没有就生成自签证书（浏览器会提示不安全，确认继续即可）。
if [ -s /srv/tsignal/tls/fullchain.pem ] && [ -s /srv/tsignal/tls/privkey.pem ]; then
  CRT=/srv/tsignal/tls/fullchain.pem; KEY=/srv/tsignal/tls/privkey.pem
else
  CRT="$D/tls/cert.pem"; KEY="$D/tls/key.pem"
fi
if [ "$CRT" = "$D/tls/cert.pem" ] && [ ! -s "$D/tls/cert.pem" ]; then
  IP=$(curl -s --max-time 5 https://api.ipify.org || hostname -I | awk '{print $1}')
  openssl req -x509 -newkey rsa:2048 -nodes -days 825 -subj "/CN=$IP" -addext "subjectAltName=IP:$IP" \
    -keyout "$D/tls/key.pem" -out "$D/tls/cert.pem" 2>/dev/null
  chmod 600 "$D/tls/key.pem"
fi

# 登录验证：账号密码由部署流程从 GitHub Secrets 写入 $D/htpasswd。
# 还没设置时生成一个谁也不知道的随机账号，学习站保持锁住（宁可进不去，也不对外公开）。
NGX_GROUP=$(id -gn www-data 2>/dev/null || id -gn nginx 2>/dev/null || echo root)
if [ ! -s "$D/htpasswd" ]; then
  printf 'locked:%s\n' "$(openssl rand -hex 24 | openssl passwd -apr1 -stdin)" > "$D/htpasswd"
  echo "⚠ 还没有设置登录账号：学习站已锁住。在 GitHub Secrets 设置 STUDY_LOGIN_USER 和 STUDY_LOGIN_PASSWORD 后重新部署。"
fi
chown root:"$NGX_GROUP" "$D/htpasswd"; chmod 640 "$D/htpasswd"

CONF=/etc/nginx/conf.d/study.conf
cat > "$CONF" <<C
server {
  listen $PORT ssl;
  server_name _;
  ssl_certificate $CRT;
  ssl_certificate_key $KEY;
  ssl_protocols TLSv1.2 TLSv1.3;
  server_tokens off;
  root $D/site;
  index index.html;
  charset utf-8;
  error_page 497 =301 https://\$host:$PORT\$request_uri;
  auth_basic "读书学习站";
  auth_basic_user_file $D/htpasswd;
  location ~ /\. { deny all; }
  location = /htpasswd { deny all; }
  location / { try_files \$uri \$uri/ =404; add_header Cache-Control "no-cache"; }
  gzip on;
  gzip_types text/css application/javascript application/json;
}
C

if nginx -t -q 2>/dev/null; then
  systemctl reload nginx 2>/dev/null || nginx -s reload
  sleep 1
  if ss -ltn 2>/dev/null | grep -q ":$PORT "; then echo "学习站已上线：https://<服务器IP>:$PORT/"
  else echo "注意：nginx 重载后 $PORT 端口没有监听，最近的错误："; tail -3 /var/log/nginx/error.log || true
       echo "需要在服务器上执行：sudo nginx -t && sudo systemctl restart nginx"; exit 1; fi
else
  echo "✗ nginx 配置检查不通过，撤下学习站，其他站点不受影响"; nginx -t || true
  rm -f "$CONF"; nginx -t -q && (systemctl reload nginx || nginx -s reload); exit 1
fi

if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
  ufw allow "$PORT/tcp" >/dev/null && echo "已在本机防火墙放行 $PORT"
fi
