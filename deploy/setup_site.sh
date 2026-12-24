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
  IP=$(curl -s --max-time 5 https://api.ipify.org || true)
  [[ "$IP" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || IP=$(hostname -I | awk '{print $1}')
  openssl req -x509 -newkey rsa:2048 -nodes -days 825 -subj "/CN=$IP" -addext "subjectAltName=IP:$IP" \
    -keyout "$D/tls/key.pem" -out "$D/tls/cert.pem" 2>/dev/null
  chmod 600 "$D/tls/key.pem"
fi

# 登录验证，两种方式：
#  1) 同机有做T系统（本机 8090 端口在运行）：共用做T系统的管理员账号。nginx 每次请求先问做T系统
#     这个浏览器是否已用管理员登录（做T的登录 cookie 对同一 IP 的各端口都有效），没登录就显示“请先登录做T系统”。
#  2) 没有做T系统的服务器：用 GitHub Secrets 里的 STUDY_LOGIN_USER / STUDY_LOGIN_PASSWORD（部署流程写入 $D/htpasswd）；
#     还没设置时生成一个谁也不知道的随机账号，学习站保持锁住。
TS_APP=127.0.0.1:8090
if [ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://$TS_APP/healthz)" = 200 ] && nginx -V 2>&1 | grep -q http_auth_request_module; then
  MODE=shared
  AUTH_BLOCK="  location = /_tsauth {
    internal;
    proxy_pass http://$TS_APP/api/admin/users;
    proxy_pass_request_body off;
    proxy_set_header Content-Length \"\";
    proxy_set_header Cookie \$http_cookie;
    proxy_set_header Host \$host;
    proxy_connect_timeout 5s;
    proxy_read_timeout 10s;
  }
  location ^~ /_auth/ { try_files \$uri =404; add_header Cache-Control \"no-store\"; }
  error_page 401 /_auth/login.html;
  error_page 403 /_auth/denied.html;
  error_page 500 502 503 504 /_auth/down.html;"
  GUARD="auth_request /_tsauth;"
  echo "登录方式：共用做T系统的管理员账号"
else
  MODE=basic
  NGX_GROUP=$(id -gn www-data 2>/dev/null || id -gn nginx 2>/dev/null || echo root)
  if [ ! -s "$D/htpasswd" ]; then
    printf 'locked:%s\n' "$(openssl rand -hex 24 | openssl passwd -apr1 -stdin)" > "$D/htpasswd"
    echo "⚠ 还没有设置登录账号：学习站已锁住。在 GitHub Secrets 设置 STUDY_LOGIN_USER 和 STUDY_LOGIN_PASSWORD 后重新部署。"
  fi
  chown root:"$NGX_GROUP" "$D/htpasswd"; chmod 640 "$D/htpasswd"
  AUTH_BLOCK="  auth_basic \"读书学习站\";
  auth_basic_user_file $D/htpasswd;"
  GUARD=""
  echo "登录方式：学习站自己的账号密码（GitHub Secrets）"
fi

# 个股行情代理：学习页“问 Claude”取个股日K（东方财富公开接口；东方财富拒绝时用腾讯财经日K）。和页面同源、同样要登录；不把本站 cookie 转出去。
# 用运行时解析（resolver + 变量），nginx -t 不依赖外网 DNS。
RESOLVER=$(awk '/^nameserver/{print $2}' /etc/resolv.conf 2>/dev/null | grep -v ':' | head -2 | tr '\n' ' ')
[ -n "$RESOLVER" ] || RESOLVER="119.29.29.29 223.5.5.5"
EMP="resolver $RESOLVER valid=300s ipv6=off; resolver_timeout 5s; proxy_ssl_server_name on; proxy_set_header Cookie \"\"; proxy_set_header Authorization \"\"; proxy_set_header Referer \"https://quote.eastmoney.com/\"; proxy_hide_header Set-Cookie; proxy_connect_timeout 5s; proxy_read_timeout 10s; add_header Cache-Control \"no-store\";"
EM_BLOCK="  location = /_em/kline { $GUARD set \$emh push2his.eastmoney.com; proxy_pass https://\$emh/api/qt/stock/kline/get\$is_args\$args; proxy_set_header Host \$emh; proxy_ssl_name \$emh; $EMP }
  location = /_em/suggest { $GUARD set \$emh searchapi.eastmoney.com; proxy_pass https://\$emh/api/suggest/get\$is_args\$args; proxy_set_header Host \$emh; proxy_ssl_name \$emh; $EMP }
  location = /_qq/kline { $GUARD set \$qqh web.ifzq.gtimg.cn; proxy_pass https://\$qqh/appstock/app/fqkline/get\$is_args\$args; proxy_set_header Host \$qqh; proxy_ssl_name \$qqh; $EMP }"

# 聊天窗口（site/chat.js）：和用户自己电脑上的 Claude 说话。/_chat/ 转到做T系统的 /api/relay/（那边再按管理员登录校验一次）；
# 电脑端专用的 dev/ 接口不从这里走。脚本由 nginx 加到每个页面，书的页面文件不用改。
CHAT_BLOCK=""; CHAT_SUB=""
if [ "$MODE" = shared ]; then
  CHAT_BLOCK="  location ^~ /_chat/dev/ { return 404; }
  location ^~ /_chat/ { $GUARD proxy_pass http://$TS_APP/api/relay/; proxy_set_header Host \$host; proxy_set_header Cookie \$http_cookie; proxy_set_header Authorization \"\"; proxy_buffering off; proxy_read_timeout 30s; proxy_intercept_errors off; client_max_body_size 128k; add_header Cache-Control \"no-store\"; }"
  if nginx -V 2>&1 | grep -q http_sub_module; then
    CHAT_SUB="sub_filter '</head>' '<script src=\"/chat.js\" defer></script></head>'; sub_filter_once on;"
  else echo "注意：nginx 没有 sub 模块，聊天按钮不会出现在页面上"; fi
fi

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
$AUTH_BLOCK
  location ~ ^/(manifest\.webmanifest|icon-(192|512)\.png|apple-touch-icon\.png)$ { auth_basic off; try_files \$uri =404; add_header Cache-Control "public, max-age=86400"; }
  location ~ /\. { deny all; }
$EM_BLOCK
$CHAT_BLOCK
  location / { $GUARD $CHAT_SUB try_files \$uri \$uri/ =404; add_header Cache-Control "no-cache"; }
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
