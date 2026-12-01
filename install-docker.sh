#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
command -v docker >/dev/null
docker compose version >/dev/null
command -v openssl >/dev/null
if [[ ! -f .env ]]; then
  umask 077
  printf 'OT_SECRET=%s\nOT_BIND=127.0.0.1\nOT_PORT=8080\nOT_STORAGE=./files\nOT_MAX_UPLOAD_MB=1024\nOT_SECURE_COOKIE=0\n' "$(openssl rand -hex 48)" > .env
fi
mkdir -p data files
if [[ "$(id -u)" -eq 0 ]]; then
  chown 10001:10001 data files
else
  sudo chown 10001:10001 data files
fi
chmod 600 .env
docker compose build
docker compose run --rm app python app.py init
docker compose up -d
docker compose ps
echo 'OpenTransfer: http://127.0.0.1:8080 (configurable en .env)'
