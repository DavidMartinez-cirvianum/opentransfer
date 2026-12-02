#!/usr/bin/env bash
set -Eeuo pipefail
[[ "$(id -u)" == 0 ]] || { echo "Ejecuta: sudo opentransfer-release-check --local|--production"; exit 1; }
[[ "$#" == 1 && ( "$1" == "--local" || "$1" == "--production" ) ]] || { echo "Uso: sudo opentransfer-release-check --local|--production"; exit 1; }
MODE="$1"
CONFIG=/etc/opentransfer/instance.env
[[ -f "$CONFIG" ]] || { echo "No existe la configuración nativa."; exit 2; }
set -a
source "$CONFIG"
set +a
errors=0
warns=0
pass() { printf '[OK] %s\n' "$*"; }
fail() { printf '[ERROR] %s\n' "$*"; errors=$((errors+1)); }
warn() { printf '[PENDIENTE] %s\n' "$*"; warns=$((warns+1)); }
if systemctl is-active --quiet opentransfer.service; then pass "Servicio OpenTransfer activo"; else fail "Servicio OpenTransfer caído"; fi
if /usr/local/sbin/opentransfer-admin doctor; then pass "Integridad y almacenamiento"; else fail "Diagnóstico de datos fallido"; fi
if systemctl is-active --quiet opentransfer-maintenance.timer; then pass "Mantenimiento programado"; else fail "Falta timer de mantenimiento"; fi
if systemctl is-active --quiet opentransfer-backup.timer; then pass "Backups programados"; else fail "Falta timer de backups"; fi
if [[ "$(stat -c '%a' "$CONFIG")" == 600 ]]; then pass "Configuración protegida (0600)"; else fail "Permisos de configuración inseguros"; fi
backup="$(find /var/backups/opentransfer -maxdepth 1 -type f -name 'opentransfer-*.tar.gz' -mmin -2880 -print -quit 2>/dev/null || true)"
if [[ -n "$backup" ]] && /usr/local/sbin/opentransfer-restore --verify "$backup" >/dev/null; then
  pass "Backup reciente verificable"
else
  if [[ "$MODE" == --production ]]; then fail "No hay un backup local verificable de las últimas 48 horas"; else warn "Crea y verifica una copia de seguridad"; fi
fi
if [[ "$MODE" == --production ]]; then
  [[ "${OT_BIND:-}" == 127.0.0.1 ]] && pass "Backend protegido en loopback" || fail "No expongas directamente el backend"
  [[ "${OT_SECURE_COOKIE:-0}" == 1 ]] && pass "Cookies Secure" || fail "Falta OT_SECURE_COOKIE=1"
  [[ "${OT_TRUST_PROXY:-0}" == 1 ]] && pass "Proxy inverso configurado" || fail "Falta proxy inverso de confianza"
  [[ -n "${OT_TRUSTED_HOSTS:-}" ]] && pass "Hosts permitidos configurados" || fail "Configura OT_TRUSTED_HOSTS"
  if systemctl is-active --quiet nginx.service; then pass "Nginx activo"; else fail "Nginx/HTTPS no está activo"; fi
  if [[ "${OT_AV_REQUIRED:-0}" == 1 ]] && command -v clamdscan >/dev/null && systemctl is-active --quiet clamav-daemon.service; then
    pass "Política de antivirus obligatoria y servicio activo"
  else
    fail "Activa y verifica ClamAV antes de aceptar archivos de clientes"
  fi
  no_mfa="$(runuser -u opentransfer -- /opt/opentransfer/current/venv/bin/python -c 'import sys; sys.path.insert(0,"/opt/opentransfer/current"); from app import connect; print(connect().execute("SELECT COUNT(*) FROM users WHERE role=? AND enabled=1 AND totp IS NULL",("admin",)).fetchone()[0])' 2>/dev/null || echo ERROR)"
  [[ "$no_mfa" == 0 ]] && pass "Todos los administradores activos tienen MFA" || fail "Hay administradores sin MFA o error de lectura"
  warn "Verifica copia off-site cifrada y recuperación real (no se detecta automáticamente)"
  warn "Requiere auditoría externa, revisión RGPD y políticas de soporte antes de vender"
fi
printf '\nComprobaciones: %s error(es), %s pendiente(s). No es una certificación de seguridad.\n' "$errors" "$warns"
[[ "$errors" == 0 ]]
