# OpenTransfer operations

## Daily checks

```bash
sudo systemctl status opentransfer
sudo opentransfer-admin doctor
sudo systemctl list-timers opentransfer-maintenance.timer
```

`doctor` checks SQLite integrity, missing stored files, active administrators and minimum free disk space. It exits non-zero on a critical condition.

## Logs

```bash
sudo journalctl -u opentransfer --since today
```

Responses include `X-Request-ID`; users can report that value for an internal error without exposing a file or session token.

## Backups

```bash
sudo bash backup.sh
```

The native backup briefly stops the service to keep SQLite and the file store consistent. It retains the newest `OT_BACKUP_KEEP` local archives (default 7). **Copy backups off the application host** and test a restore regularly. NAS/external stores require a coordinated storage snapshot.

## Maintenance

A systemd timer runs `opentransfer-admin maintain` daily. It removes expired sessions, public links and file requests and permanently purges trash older than `OT_TRASH_DAYS`.

## HTTPS

```bash
sudo opentransfer-setup-https files.example.com admin@example.com
```

DNS must already point to the server and inbound TCP 80/443 must be reachable. The helper installs Nginx + Certbot, enables HTTPS, changes the application back to loopback-only, trusts exactly one local reverse proxy and enables secure cookies.

## Incident actions

Compromised user: disable the account in Administration; its server-side sessions become unusable. Compromised administrator: use another administrator to disable it, or reset an admin locally with `sudo opentransfer-admin reset-admin`. Compromised public link/request: revoke it immediately. Host compromise: rotate `OT_SECRET`, reset credentials/MFA, invalidate external links/requests, restore from a known-good backup and investigate before returning service.

## Almacenamiento íntegro y antivirus

Archivos nuevos: SHA-256 en SQLite. El comando `doctor` valida tamaño; con `OT_CHECK_HASH=1` se valida el hash (desactivar después de una verificación grande si consume demasiado I/O). ClamAV es opcional, pero `OT_AV_REQUIRED=1` hace fallar cada subida cuando el escáner no puede comprobarla. Actívalo con `sudo opentransfer-enable-antivirus` tras instalar firmas. Para exigir escaneo retroactivo, incorpora una campaña separada de revisión del almacén: esta versión no la automatiza.

El timer `opentransfer-backup.timer` realiza backups consistentes y retenidos. Cada backup detiene temporalmente el servicio; verifica `sudo systemctl list-timers` y copia copias fuera del host. El resultado de `tar -tzf` valida integridad de la compresión, no garantiza restauración funcional: prueba una restauración aislada.

## Protección de claves TOTP

No pierdas `OT_MFA_KEY`: queda en `/etc/opentransfer/instance.env` y entra en el backup consistente. Es independiente del secreto Flask en nuevas instalaciones nativas. Nunca copies claves de producción a tickets de soporte. `doctor` informa si alguna clave TOTP cifrada no puede descifrarse. La rotación de `OT_MFA_KEY` requiere re-cifrar todos los registros antes de cambiarla; no se hace automáticamente.

## Prueba real de restauración

`sudo opentransfer-restore --verify ruta.tar.gz` solo valida el archivo y sus rutas. `sudo opentransfer-restore --apply ruta.tar.gz --confirm-overwrite` restaura únicamente tras confirmación explícita, deja los directorios previos como `*.before-restore-...` y hace un diagnóstico del servicio. No usar con NAS externo sin instantánea coordinada y plan de recuperación. Tras verificar una restauración, elimina las carpetas previas solo manualmente.

## Registros de seguridad y privacidad

Los inicios de sesión registran dirección IP; protege el acceso a la auditoría y define una política de privacidad apropiada. La política root-owned `OT_AUDIT_RETENTION_DAYS` establece la retención (30-3650 días, 365 por defecto). Su contenido no es inmutable; para entornos regulados usa exportación centralizada a un sistema externo con integridad y retención auditables.
