# OpenTransfer V1 — Verificación de lanzamiento

**Versión: 1.5.0-rc.3, release candidate para piloto controlado.**

## Entregado y comprobable en el repositorio

- Cuentas/MFA TOTP, recuperación, sesiones revocables y claves TOTP cifradas
- ACL lector/editor/gestor por archivo y carpeta con herencia
- Subidas normales y reanudables, cuotas, SHA-256 y ClamAV opcional
- Enlaces, solicitudes, administración y auditoría
- Instalación Linux systemd, proxy HTTPS asistido, timer de backup/mantenimiento
- Restauración explícita de archivos con validación y reversión del directorio
- Pruebas en GitHub Actions y comando `opentransfer-release-check`

## Bloqueadores que requieren trabajo externo

- Dominio, DNS, firewall y HTTPS en servidor propio
- ClamAV habilitado, firmas actualizadas y política exigida
- Backup cifrado fuera del host y restauración probada en otra máquina
- Monitorización externa de CPU, RAM, disco, disponibilidad y alertas
- Pentest independiente, threat model y revisión de seguridad
- Revisión jurídica/RGPD, licencia, política de soporte y SLA
- Pruebas de carga con usuarios reales, planes de incidencia y actualizaciones

## No implementado en la primera RC

Passkeys, push MFA, SMTP, SSO/LDAP/AD, S3 nativo, API estable, versiones, alta disponibilidad y cifrado E2EE.

**No anunciar preparación empresarial certificada sin completar los bloqueadores.**
