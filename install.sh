#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
cd "$(dirname "$0")"
SRC="$PWD"
[[ "$(id -u)" == 0 ]] || { echo "Ejecuta: sudo bash install.sh"; exit 1; }
[[ -d /run/systemd/system ]] || { echo "Se necesita un sistema Linux con systemd activo."; exit 1; }
command -v apt-get >/dev/null || { echo "Instalador nativo compatible con Debian y Ubuntu."; exit 1; }
ROOT=/opt/opentransfer
CONFIG=/etc/opentransfer/instance.env
STATE=/var/lib/opentransfer
BIND=127.0.0.1
PORT=8080
while [[ $# -gt 0 ]]; do
  case "$1" in
    --bind) BIND="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --help) echo "Uso: sudo bash install.sh [--bind IP] [--port PUERTO]. Opciones solo en primera instalación."; exit 0 ;;
    *) echo "Opción desconocida: $1"; exit 1 ;;
  esac
done
exec 9>/run/lock/opentransfer-install.lock
flock -n 9 || { echo "Otra operación de instalación está activa."; exit 1; }
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y python3 python3-venv ca-certificates curl openssl
python3 - "$BIND" "$PORT" <<'PY'
import ipaddress,sys
assert sys.version_info >= (3,10), "Se necesita Python 3.10 o posterior"
ipaddress.IPv4Address(sys.argv[1])
assert 1024 <= int(sys.argv[2]) <= 65535, "Puerto entre 1024 y 65535"
PY
if ! id opentransfer >/dev/null 2>&1; then
  useradd --system --user-group --home-dir "$STATE" --shell /usr/sbin/nologin opentransfer
fi
install -d -m 0755 "$ROOT" "$ROOT/releases" "$STATE"
install -d -m 0700 /etc/opentransfer
install -d -o opentransfer -g opentransfer -m 0700 "$STATE/data" "$STATE/files"
if [[ ! -f "$CONFIG" ]]; then
  printf 'OT_SECRET=%s\nOT_DATA=%s/data\nOT_FILES=%s/files\nOT_BIND=%s\nOT_PORT=%s\nOT_MAX_UPLOAD_MB=1024\nOT_SECURE_COOKIE=0\n' "$(openssl rand -hex 48)" "$STATE" "$STATE" "$BIND" "$PORT" > "$CONFIG"
else
  echo "Conservando configuración existente; edita $CONFIG para cambiar IP o puerto."
fi
ensure_config() { grep -q "^$1=" "$CONFIG" || printf '%s=%s\n' "$1" "$2" >> "$CONFIG"; }
ensure_config OT_SESSION_HOURS 8
ensure_config OT_TRASH_DAYS 30
ensure_config OT_AUDIT_RETENTION_DAYS 365
ensure_config OT_TRUST_PROXY 0
ensure_config OT_TRUSTED_HOSTS ""
ensure_config OT_BACKUP_KEEP 7
ensure_config OT_WORKERS 2
ensure_config OT_MFA_KEY "$(openssl rand -hex 48)"
ensure_config OT_AV_REQUIRED 0
ensure_config OT_CHECK_HASH 0
chown root:root "$CONFIG"
chmod 600 "$CONFIG"
set -a
# Archivo de configuración local administrado exclusivamente por root.
source "$CONFIG"
set +a
[[ "$OT_DATA" == "$STATE/data" ]] || { echo "OT_DATA debe permanecer en $STATE/data"; exit 1; }
[[ "$OT_FILES" == /* && -d "$OT_FILES" ]] || { echo "OT_FILES debe ser un directorio absoluto existente."; exit 1; }
runuser -u opentransfer -- test -w "$OT_FILES" || { echo "El usuario opentransfer no puede escribir en OT_FILES."; exit 1; }
python3 - "$OT_BIND" "$OT_PORT" <<'PY'
import ipaddress,sys
ipaddress.IPv4Address(sys.argv[1])
assert 1024 <= int(sys.argv[2]) <= 65535
PY
CHECK_IP="$OT_BIND"
[[ "$CHECK_IP" != 0.0.0.0 ]] || CHECK_IP=127.0.0.1
VERSION="$(cat VERSION)"
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-rc\.[0-9]+)?$ ]] || exit 1
RELEASE="$(mktemp -d "$ROOT/releases/$VERSION.XXXXXXXX")"
chmod 755 "$RELEASE"
install -m 0644 app.py restore_backup.py requirements.txt VERSION "$RELEASE/"
cp -r templates static "$RELEASE/"
chmod -R a+rX "$RELEASE/templates" "$RELEASE/static"
python3 -m venv "$RELEASE/venv"
"$RELEASE/venv/bin/python" -m pip install --disable-pip-version-check -r "$RELEASE/requirements.txt"
chmod -R a+rX "$RELEASE/venv"
OLD="$(readlink "$ROOT/current" || true)"
# No reinitialize or overwrite administrator credentials on upgrades.
if ! runuser -u opentransfer -- "$RELEASE/venv/bin/python" -c 'import os,sqlite3; from pathlib import Path; p=Path(os.environ["OT_DATA"])/"opentransfer.db"; assert p.is_file(); db=sqlite3.connect(p); assert db.execute("SELECT 1 FROM users LIMIT 1").fetchone()' 2>/dev/null; then
  runuser -u opentransfer -- "$RELEASE/venv/bin/python" "$RELEASE/app.py" init
fi
if [[ -n "$OLD" ]]; then
  echo "Actualizando código; se conservan los datos. Realiza una copia previa."
fi
install -m 0644 deploy/opentransfer.service /etc/systemd/system/opentransfer.service
install -m 0644 deploy/opentransfer-maintenance.service /etc/systemd/system/opentransfer-maintenance.service
install -m 0644 deploy/opentransfer-maintenance.timer /etc/systemd/system/opentransfer-maintenance.timer
install -m 0644 deploy/opentransfer-backup.service /etc/systemd/system/opentransfer-backup.service
install -m 0644 deploy/opentransfer-backup.timer /etc/systemd/system/opentransfer-backup.timer
install -m 0755 deploy/opentransfer-admin /usr/local/sbin/opentransfer-admin
install -m 0755 setup-https.sh /usr/local/sbin/opentransfer-setup-https
install -m 0755 backup.sh /usr/local/sbin/opentransfer-backup
install -m 0755 enable-antivirus.sh /usr/local/sbin/opentransfer-enable-antivirus
install -m 0755 deploy/opentransfer-restore /usr/local/sbin/opentransfer-restore
install -m 0755 release-check.sh /usr/local/sbin/opentransfer-release-check
switch_release() {
  ln -s "$1" "$ROOT/current.next"
  mv -Tf "$ROOT/current.next" "$ROOT/current"
}
rm -f "$ROOT/current.next"
switch_release "$RELEASE"
systemctl daemon-reload
systemctl enable --now opentransfer-maintenance.timer
systemctl enable --now opentransfer-backup.timer
ok=0
if systemctl enable opentransfer.service && systemctl restart opentransfer.service; then
  for ((i=0;i<30;i++)); do
    if curl --noproxy '*' -fsS --max-time 2 "http://$CHECK_IP:$OT_PORT/readyz" >/dev/null; then ok=1; break; fi
    sleep 1
  done
fi
if [[ "$ok" != 1 ]]; then
  echo "Error al arrancar. Consulta journalctl -u opentransfer."
  if [[ -n "$OLD" ]]; then
    switch_release "$OLD"
    systemctl restart opentransfer.service || true
    echo "Se restauró el enlace al código anterior; los datos no se revierten."
  else
    systemctl stop opentransfer.service || true
  fi
  exit 1
fi
echo "OpenTransfer $VERSION activo en http://$CHECK_IP:$OT_PORT"
/usr/local/sbin/opentransfer-admin doctor
echo "Servicio: systemctl status opentransfer | Configuración: $CONFIG"
echo "HTTPS: sudo opentransfer-setup-https archivos.tudominio.com admin@tudominio.com"
if [[ "$OT_BIND" != 127.0.0.1 && "$OT_SECURE_COOKIE" != 1 ]]; then
  echo "AVISO: HTTP sin cifrado. Usa una red de confianza para pruebas; configura HTTPS antes de producción."
fi
