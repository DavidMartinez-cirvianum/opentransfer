#!/usr/bin/env bash
set -Eeuo pipefail
[[ "$(id -u)" == 0 ]] || { echo "Ejecuta con sudo."; exit 1; }
[[ -f /etc/opentransfer/instance.env ]] || { echo "Primero instala OpenTransfer."; exit 1; }
source /etc/opentransfer/instance.env
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y clamav-daemon clamav-freshclam clamdscan
usermod -aG clamav opentransfer
systemctl enable --now clamav-freshclam.service || true
systemctl enable --now clamav-daemon.service
testfile="$(mktemp "$OT_FILES/.av-test.XXXXXXXX")"
trap 'rm -f -- "$testfile"' EXIT
chown opentransfer:opentransfer "$testfile"
printf "OpenTransfer antivirus test file\n" > "$testfile"
if ! runuser -u opentransfer -- clamdscan --fdpass --no-summary --stdout -- "$testfile"; then
  echo "El escáner no está listo. Comprueba ClamAV, firmas y permisos del socket. No se ha activado OT_AV_REQUIRED."
  exit 1
fi
if grep -q "^OT_AV_REQUIRED=" /etc/opentransfer/instance.env; then
  sed -i "s/^OT_AV_REQUIRED=.*/OT_AV_REQUIRED=1/" /etc/opentransfer/instance.env
else printf "OT_AV_REQUIRED=1\n" >> /etc/opentransfer/instance.env; fi
systemctl restart opentransfer.service
echo "Antivirus obligatorio activado. Si ClamAV falla, las subidas serán rechazadas."
