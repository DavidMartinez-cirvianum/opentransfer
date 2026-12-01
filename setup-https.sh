#!/usr/bin/env bash
set -Eeuo pipefail
[[ "$(id -u)" == 0 ]] || { echo "Ejecuta: sudo opentransfer-setup-https dominio email"; exit 1; }
[[ "$#" == 2 ]] || { echo "Uso: sudo opentransfer-setup-https archivos.ejemplo.com admin@ejemplo.com"; exit 1; }
DOMAIN="$1"; EMAIL="$2"; CONFIG=/etc/opentransfer/instance.env
[[ "$DOMAIN" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ && "$DOMAIN" == *.* ]] || { echo "Dominio inválido."; exit 1; }
[[ "$EMAIL" =~ ^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$ ]] || { echo "Email inválido."; exit 1; }
[[ -f "$CONFIG" ]] || { echo "Instala OpenTransfer primero."; exit 1; }
source "$CONFIG"
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y nginx certbot python3-certbot-nginx
cat > /etc/nginx/sites-available/opentransfer <<EOF
server {
    listen 80;
    listen [::]:80;
    server_name $DOMAIN;
    client_max_body_size ${OT_MAX_UPLOAD_MB}m;
    location / {
        proxy_pass http://127.0.0.1:${OT_PORT};
        proxy_http_version 1.1;
        proxy_request_buffering off;
        proxy_buffering off;
        proxy_read_timeout 610s;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Port $server_port;
    }
}
EOF
ln -sfn /etc/nginx/sites-available/opentransfer /etc/nginx/sites-enabled/opentransfer
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl enable --now nginx
echo "Certbot necesita que $DOMAIN apunte a este servidor y que los puertos 80/443 sean accesibles."
certbot --nginx -d "$DOMAIN" --redirect --agree-tos --no-eff-email -m "$EMAIL"
set_key() {
  local key="$1" value="$2"
  if grep -q "^${key}=" "$CONFIG"; then sed -i "s|^${key}=.*|${key}=${value}|" "$CONFIG"; else printf '%s=%s\n' "$key" "$value" >> "$CONFIG"; fi
}
set_key OT_BIND 127.0.0.1
set_key OT_TRUST_PROXY 1
set_key OT_SECURE_COOKIE 1
set_key OT_TRUSTED_HOSTS "$DOMAIN"
systemctl restart opentransfer
curl --fail --max-time 10 "https://$DOMAIN/readyz" >/dev/null
echo "HTTPS activo: https://$DOMAIN"
