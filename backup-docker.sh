#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
mkdir -p backups
# SQLite + archivos requieren una instantánea consistente. Se detiene la aplicación.
# Para NAS externo, incluir también su contenido mediante una copia independiente.
if ! grep -qx 'OT_STORAGE=./files' .env; then
  echo 'Almacenamiento externo: realiza una instantánea coordinada del NAS y de data/.'
  exit 1
fi
docker compose stop app
trap 'docker compose start app' EXIT
tar -czf "backups/opentransfer-$(date -u +%Y%m%dT%H%M%SZ).tar.gz" .env data files
echo 'Backup creado; contiene secretos, conserva el archivo con acceso restringido.'
