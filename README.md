# OpenTransfer

**Secure file workspace · Linux nativo · V1 Release Candidate `1.5.0-rc.4`**

OpenTransfer permite subir, recibir, gestionar y compartir archivos desde un servidor propio. La interfaz incluye barra lateral, carpetas, buscador, administración, políticas de seguridad, tema claro/oscuro y navegación móvil.

**Estado:** candidata para pilotos y pruebas controladas. No se presenta como SaaS alojado ni como producto empresarial auditado. Completa el [checklist de lanzamiento](docs/LAUNCH_CHECKLIST.md) antes de aceptar datos de clientes.

## Instalar en Linux sin Docker

Ubuntu/Debian con systemd, Python 3.10+ y acceso sudo:

```bash
git clone https://github.com/DavidMartinez-cirvianum/opentransfer.git
cd opentransfer
sudo bash install.sh
```

El instalador crea un usuario de sistema dedicado, entorno virtual, configuración protegida y servicio systemd. Solicita un administrador inicial. Por defecto escucha exclusivamente en `127.0.0.1:8080`. Para pruebas en una red privada puedes usar `sudo bash install.sh --bind 0.0.0.0 --port 8080`; **no publiques HTTP en Internet**.

Con el dominio configurado y puertos 80/443 disponibles, habilita HTTPS:

```bash
sudo opentransfer-setup-https files.ejemplo.com admin@ejemplo.com
```

Este asistente instala Nginx y Certbot, activa cookies seguras y restringe el backend a loopback. No configura DNS ni el firewall del proveedor.

## Funciones de la V1

| Área | Funciones |
| --- | --- |
| Cuentas | Usuarios, administradores, cuotas, bloqueo, cambios de rol y revocación de sesiones |
| MFA | TOTP mediante Google Authenticator o compatible, QR privado, recuperación y claves TOTP cifradas |
| Archivos | Subida múltiple y reanudable, SHA-256, descarga, búsqueda, favoritos, carpetas, ZIP y papelera |
| Permisos | Roles lector/editor/gestor por archivo y carpeta; herencia, usuarios y grupos |
| Enlaces | Caducidad, contraseñas y límites de descarga, revocación |
| Recepción externa | Solicitudes privadas para recibir documentos sin cuenta |
| Administración | Políticas, gestión de usuarios/grupos, registro de seguridad y auditoría CSV |
| Operaciones | systemd, salud, diagnósticos, mantenimiento, backups diarios y restauración con confirmación |
| Antivirus | Integración opcional con ClamAV y bloqueo de subidas si el escáner obligatorio falla |
| Interfaz | Responsive, modo oscuro y componentes locales sin recursos de terceros |

### Permisos

**Lector**: ver y descargar. **Editor**: también renombrar (sin mover documentos fuera de su área compartida). **Gestor**: también compartir y enviar a papelera. **Propietario**: control total. El administrador puede acceder a documentos ajenos solo si la política de instancia lo permite, aunque un administrador autorizado a modificar políticas puede volver a activar esa opción. **No es aislamiento criptográfico frente a administradores ni frente a root.**

Los permisos de versiones anteriores se conservan como lectura.

## Administración y seguridad

Configura las políticas en `/admin/settings`: MFA obligatorio, compartición, enlaces, contraseñas, plazos, límites, cuotas y acceso de administradores. Los cambios requieren confirmar la contraseña. Las rutas de disco, TLS, secretos y antivirus se configuran únicamente desde Linux en `/etc/opentransfer/instance.env` con permisos de root.

Para exigir escaneo antivirus en instalaciones nativas:

```bash
sudo opentransfer-enable-antivirus
```

El asistente comprueba que ClamAV esté operativo antes de activar `OT_AV_REQUIRED=1`. Desde entonces, fallos o detecciones bloquean la subida. Los archivos anteriores no se escanean automáticamente. Los archivos de usuario **no están cifrados en reposo por la aplicación**: usa LUKS u otro almacenamiento cifrado si lo exige tu amenaza. No hay cifrado de extremo a extremo.

## Actualización

```bash
cd opentransfer
sudo bash backup.sh
git pull --ff-only
sudo bash install.sh
```

El instalador mantiene configuración y datos y realiza migraciones aditivas. Volver al código anterior no revierte automáticamente cambios de esquema o datos: prueba la actualización en staging.

## Operación

```bash
sudo systemctl status opentransfer
sudo journalctl -u opentransfer -f
sudo opentransfer-admin doctor
sudo opentransfer-admin maintain
sudo opentransfer-release-check --local
sudo opentransfer-release-check --production
```

Comprobar una copia y restaurarla **solo tras confirmar que quieres sobreescribir datos**:

```bash
sudo opentransfer-restore --verify /var/backups/opentransfer/ARCHIVO.tar.gz
sudo opentransfer-restore --apply /var/backups/opentransfer/ARCHIVO.tar.gz --confirm-overwrite
```

Backups consistentes locales se programan diariamente y detienen brevemente el servicio. **Copia backups cifrados fuera del servidor y prueba una recuperación aislada**. Las instalaciones con NAS externo necesitan snapshots coordinadas y no usan el backup/restaurador locales sin adaptación. SQLite debe mantenerse en disco local.

Rutas: código `/opt/opentransfer/current`; configuración `/etc/opentransfer/instance.env`; base `/var/lib/opentransfer/data`; archivos `/var/lib/opentransfer/files`; backups `/var/backups/opentransfer`.

Docker Compose sigue disponible como alternativa, pero Linux nativo es la vía principal.

## Pruebas

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

GitHub Actions ejecuta tests, auditoría de dependencias, CodeQL, sintaxis Python/Shell/JS, instalación Linux nativa, backups, restauración y arranque del contenedor alternativo.

## Limitaciones importantes

Esta versión no incluye passkeys/WebAuthn, avisos push de Google Authenticator, alertas SMTP, LDAP/AD/OIDC, API pública estable, cifrado E2EE, S3 nativo, edición colaborativa, versionado, alta disponibilidad ni antivirus activo por defecto. TOTP genera códigos, no notificaciones push. Las cuotas no impiden todo consumo temporal de disco en cargas concurrentes. La subida reanudable requiere sesión autenticada y volver a seleccionar el archivo en el mismo navegador.

**Antes de comercializar:** realiza un pentest independiente, revisión RGPD y contratos, elige licencia y política de soporte, configura monitorización externa, backups off-site y DNS/TLS en un servidor real. Ver [Modelo de seguridad](docs/SECURITY_MODEL.md), [Operaciones](docs/OPERATIONS.md) y [Puerta de lanzamiento](docs/V1_RELEASE_GATE.md).

## Cambios 1.5

Sesiones individuales con fecha, IP y navegador, revocación por sesión con contraseña y aislamiento por usuario. El MFA obligatorio no se puede desactivar desde la cuenta. Las solicitudes antiguas sin contraseña se bloquean al exigir contraseña. Los gestores no pueden borrar definitivamente archivos ajenos; los permisos explícitos se eliminan al enviar a papelera. Las ACL heredadas vuelven a aplicarse al restaurar.

El centro `/transfers` reúne subidas pendientes, cuota reservada, enlaces y solicitudes propios. Permite cancelar cargas aunque se bloqueen nuevas subidas y revocar enlaces propios. Los gestores de archivos ajenos conservan la gestión desde la ficha individual.

### Avisos privados (1.5 RC2)

La bandeja Avisos registra inicios de sesión, revocaciones, cambios de contraseña, MFA y roles. Cada cuenta puede consultar y marcar únicamente sus propios avisos. Retención de 90 días y 200 eventos por usuario; no envía correo ni push.

El alta de MFA queda vinculada a la sesión que la inició; los QR no se comparten entre sesiones y se invalidan altas temporales anteriores al actualizar. Las claves ya activadas se conservan. Se comprueba de forma atómica el consumo del código en operaciones de recuperación y desactivación.

### Crear usuarios desde la terminal Linux (1.5 RC4)

```bash
sudo opentransfer-admin create-user
sudo opentransfer-admin list-users
```

El primer comando solicita nombre y contraseña dos veces sin mostrarla, crea una cuenta con rol `user` y la cuota inicial configurada en Administración → Configuración, usando un hash de contraseña, auditoría y comprobación de duplicados. Para otorgar permisos de administrador o cambiar roles usa el panel `/admin`. No hace falta crear un usuario Linux del sistema con `useradd`.
