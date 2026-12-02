#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
[[ "$(id -u)" == 0 ]] || { echo "Ejecuta con sudo."; exit 1; }
CONFIG=/etc/opentransfer/instance.env
STATE=/var/lib/opentransfer
[[ -f "$CONFIG" ]] || { echo "No hay instalación nativa; para Docker usa backup-docker.sh"; exit 1; }
exec 9>/run/lock/opentransfer-install.lock
flock -n 9 || { echo "Otra operación está activa."; exit 1; }
source "$CONFIG"
[[ "$OT_DATA" == "$STATE/data" && "$OT_FILES" == "$STATE/files" ]] || { echo "Almacenamiento externo: realiza una instantánea coordinada con el NAS."; exit 1; }
install -d -m 0700 /var/backups/opentransfer
was_active=0
if systemctl is-active --quiet opentransfer.service; then was_active=1; fi
restart() { if [[ "$was_active" == 1 ]]; then systemctl start opentransfer.service; fi; }
trap restart EXIT
systemctl stop opentransfer.service
target="/var/backups/opentransfer/opentransfer-$(date -u +%Y%m%dT%H%M%SZ).tar.gz"
tmp="$(mktemp /var/backups/opentransfer/.backup.XXXXXXXX)"
if tar -czf "$tmp" -C / etc/opentransfer var/lib/opentransfer/data var/lib/opentransfer/files && tar -tzf "$tmp" >/dev/null; then
  mv "$tmp" "$target"
else
  rm -f "$tmp"
  exit 1
fi
keep="${OT_BACKUP_KEEP:-7}"
if [[ "$keep" =~ ^[0-9]+$ && "$keep" -gt 0 ]]; then
  mapfile -t old < <(find /var/backups/opentransfer -maxdepth 1 -type f -name 'opentransfer-*.tar.gz' -printf '%T@ %p\n' | sort -nr | awk 'NR>'"$keep"'{print $2}')
  (("${#old[@]}")) && rm -f -- "${old[@]}"
fi
echo "Copia: $target (contiene secretos; protege su acceso y copia una versión fuera del servidor)."
