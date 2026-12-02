# OpenTransfer

**Your files. Your server. Your control.**

Aplicación web autoalojada de transferencia y almacenamiento de archivos. Versión 1.0.0-rc.6 · **Launch Candidate**: versión inicial funcional prevista para pruebas en una sola instancia. No es una suite empresarial auditada.

## Instalación nativa (recomendada)

Ubuntu/Debian con systemd activo, acceso sudo e Internet para instalar dependencias. No requiere Docker.

```bash
git clone https://github.com/DavidMartinez-cirvianum/opentransfer.git
cd opentransfer
sudo bash install.sh
```

El instalador instala Python y dependencias, crea un usuario de sistema sin login, genera un secreto y solicita las credenciales del administrador. Por defecto escucha en http://127.0.0.1:8080. Para pruebas en una LAN de confianza, en la primera instalación puedes usar `sudo bash install.sh --bind 0.0.0.0 --port 8080` y acceder mediante la IP del servidor. HTTP transmite credenciales sin cifrar: para producción usa un proxy HTTPS y activa OT_SECURE_COOKIE=1.

### Administración de Linux

- Código: /opt/opentransfer/current (releases separados).
- Configuración: /etc/opentransfer/instance.env (root, 0600).
- Base SQLite: /var/lib/opentransfer/data.
- Archivos: /var/lib/opentransfer/files.
- Servicio: `sudo systemctl status opentransfer`, `sudo systemctl restart opentransfer`, `sudo journalctl -u opentransfer -f`.
- Recuperar administrador: `sudo opentransfer-admin reset-admin`.
- Cambiar IP, puerto o almacenamiento: edita instance.env como root y reinicia el servicio. OT_FILES puede apuntar a un NAS montado con permisos para el usuario opentransfer; asegúrate de que esté montado antes de iniciar el servicio. Mantén OT_DATA en disco local.

### Actualizar instalación nativa

```bash
sudo bash backup.sh
git pull --ff-only
sudo bash install.sh
```

Se mantienen configuración, administrador, base de datos y archivos. Los releases anteriores quedan en /opt/opentransfer/releases. Si falla la comprobación HTTP de arranque, el instalador intenta volver al código anterior; no revierte cambios de datos. El backup offline se guarda en /var/backups/opentransfer. Verifica la restauración en un entorno separado.

### Docker (opcional)

Si prefieres Docker Compose, ejecuta `sudo bash install-docker.sh`. Para actualizar una instalación Docker existente usa `sudo bash backup-docker.sh`, `git pull --ff-only` y `sudo docker compose up -d --build`. No ejecutes el instalador nativo sobre una instalación Docker esperando que migre sus datos.

## Funciones

- Usuarios locales, roles administrador/usuario, cuotas, bloqueo de cuentas, cambio y restablecimiento de contraseña.
- MFA TOTP con clave manual y revocación de sesiones al cambiar credenciales.
- Archivos con carga, descarga, cambio de nombre, carpetas lógicas y eliminación.
- Grupos administrados y permisos de lectura/descarga por archivo. El administrador puede acceder a todos los archivos.
- Enlaces públicos revocables con caducidad, contraseña opcional y límite de descargas.
- Registro de actividad visible al administrador; endpoints /healthz y /readyz.
- SQLite en disco local y archivos en almacenamiento local o NAS montado (configura OT_FILES en la instalación nativa, u OT_STORAGE y UID 10001 en Docker). No uses SQLite sobre NAS.
- Copia offline local: `sudo bash backup.sh`. Verifica la restauración en una instalación aislada antes de confiar en una copia.

## Launch Candidate 0.5.0

Esta versión incorpora recuperación de MFA, mantenimiento automático, diagnóstico operativo, hardening HTTP/systemd, HTTPS asistido con Nginx + Certbot y controles CI de dependencias/código. Consulta [docs/LAUNCH_CHECKLIST.md](docs/LAUNCH_CHECKLIST.md) antes de aceptar datos de clientes y [docs/OPERATIONS.md](docs/OPERATIONS.md) para operación diaria.

```bash
sudo opentransfer-admin doctor
sudo opentransfer-setup-https files.example.com admin@example.com
```

OpenTransfer aplica controles inspirados en las áreas de autenticación, sesión, autorización y manejo de archivos de OWASP ASVS 5.0, pero **no declara certificación ASVS ni seguridad empresarial auditada**.

## Novedades 0.4.0

- Solicitudes de archivos a usuarios externos, con contraseña opcional, caducidad, límite acumulado de bytes y revocación. Los archivos entran en la cuota del propietario.
- Compartición directa con usuarios locales; los permisos se verifican en el servidor.
- Carpetas vacías persistentes, selección múltiple y descarga ZIP de hasta 50 archivos (máximo 512 MiB).
- Vista previa de texto de hasta 256 KiB, escapada como texto incluso para HTML/JS; otros tipos requieren descarga.
- Progreso de envío, copia de enlaces y navegación mejorada. El navegador puede requerir HTTPS para acceso al portapapeles.
- Esquema SQLite ampliado sin borrar tablas existentes. Al restaurar desde papelera no se restauran permisos revocados.
- Las solicitudes externas no sustituyen antivirus ni DLP. Configura límites de solicitudes en el proxy y evita registrar las URLs privadas. No hay reanudación de subidas; el progreso indica transferencia al servidor, no confirmación de persistencia.

## Novedades 0.3.0

- Carga múltiple (hasta 50 archivos por solicitud; límite total OT_MAX_UPLOAD_MB), favoritos, filtros, ordenación y paginación.
- Papelera con restauración y borrado permanente. Los archivos eliminados conservan su cuota; mover a papelera revoca enlaces y permisos de grupo. Restaurarlos no reactiva esos permisos.
- Sesiones registradas en SQLite y revocación del token al salir. Las sesiones de 0.2 se invalidan al actualizar. Desde Cuenta se pueden cerrar todas las sesiones.
- Panel con estadísticas de almacenamiento y exportación CSV de auditoría.
- Se desactiva el access log de Gunicorn para no registrar enlaces privados en URLs. Configura también el proxy para no registrar tokens.

Las nuevas tablas de 0.3 se crean sin eliminar las anteriores.

## Seguridad y alcance

Por defecto escucha solo en localhost. Para acceso remoto, coloca un proxy inverso HTTPS y configura OT_SECURE_COOKIE=1. No publiques HTTP en Internet. El límite de subida se configura con OT_MAX_UPLOAD_MB y debe ser compatible con /tmp, espacio libre y límites del proxy. El servidor aplica permisos en cada descarga y usa nombres internos aleatorios; el almacenamiento no debe servirse directamente por otro servidor web.

Los archivos y la base de datos no están cifrados en reposo por la aplicación: usa almacenamiento cifrado si lo necesitas. Las claves TOTP y tokens se guardan en la base de datos; protege DB y backups. Los logs de auditoría no son inmutables. El límite de intentos se aplica por IP del socket (detrás de un proxy puede afectar a múltiples usuarios). Los administradores pueden restablecer MFA; el operador del host puede recuperar un administrador con `sudo opentransfer-admin reset-admin` (nativo) o `docker compose run --rm app python app.py reset-admin` (Docker). No hay códigos de recuperación automáticos.

No incluye todavía S3, LDAP/AD, SSO, antivirus, cifrado de archivos, E2EE, alta disponibilidad, carga reanudable, rollback automático de datos. La cuota controla bytes persistidos, no garantiza protección frente a agotamiento de disco por subidas simultáneas. Las carpetas son etiquetas de ruta lógica, no objetos con ACL heredadas. No se han migrado instalaciones antiguas ni datos existentes. Conserva el antiguo checkout y sus datos antes de cambiar de versión.

## Pruebas

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

La suite usa una base y archivos temporales. No sustituye una auditoría de seguridad ni una prueba de despliegue. Antes de usar datos reales, ejecuta las pruebas y verifica backup/restauración, proxy y límites.

## Estado de lanzamiento

El repositorio incluye `SECURITY.md`, `CHANGELOG.md`, una guía operativa y un checklist de lanzamiento. Antes de vender el producto debes completar los puntos externos del checklist: dominio/HTTPS, backups off-host probados, monitorización, revisión de seguridad independiente, licencia comercial/open-source y revisión legal aplicable.

## Configuración de seguridad y MFA (0.6)

Administradores: `/admin/settings` contiene políticas persistentes en SQLite, auditadas y aplicadas por el servidor; exige reintroducir la contraseña. Pueden configurar MFA obligatorio, compartición, enlaces públicos, contraseña obligatoria, solicitudes externas, cuotas iniciales, duración de enlaces y límites de subida, además del nombre del espacio. El puerto, HTTPS y las claves continúan siendo configuración del servidor Linux.

Cada usuario puede vincular Google Authenticator, Microsoft Authenticator o apps TOTP compatibles desde `/account` escaneando un QR generado localmente. Los códigos tienen 6 dígitos; no son notificaciones push.

## Interfaz 0.6 — diseño de espacio de trabajo

Nueva experiencia de navegación, inspirada en los principios de diseño de herramientas de escritura modernas: fondo cálido, tipografía serena, jerarquía clara, botones discretos, tarjetas y vistas adaptables. Incluye barras laterales, búsqueda, indicadores de cuota, vistas de permisos, centro de seguridad, formulario de MFA mediante QR local y panel de políticas. No depende de CDN, fuentes externas ni servicios de terceros.

Tema claro y oscuro configurable por usuario en el navegador (localStorage). La aplicación no incorpora JavaScript remoto. La interfaz oculta acciones deshabilitadas cuando es posible; la autorización real se valida siempre en el backend.

La opción de acceso a archivos ajenos también se aplica a la papelera. Los permisos revocados se pueden quitar aunque la creación de nuevas comparticiones esté desactivada.

## ACL de archivos y carpetas (v1)

Los permisos por archivo y carpeta son **Lector** (visualizar/descargar), **Editor** (además renombrar) y **Gestor** (además compartir/eliminar). Los permisos de carpetas se heredan a las subcarpetas, con opción de compartir con usuarios o grupos desde `/folders/permissions?folder=...`. La autorización se comprueba en el backend para descargas, cambios, eliminaciones y enlaces. El propietario conserva control total; un administrador tiene acceso a documentos ajenos solo si está permitido por la política de la instancia. Los permisos legados de 0.6 siguen dando acceso de lectura para conservar compatibilidad.

## V1 — Integridad y antivirus

A partir de `1.0.0-rc.1`, las subidas nuevas registran su checksum SHA-256. Los archivos heredados mantienen el hash vacío hasta reprocesarlos. `sudo opentransfer-admin doctor` verifica al menos el tamaño; para leer y verificar hashes de todos los archivos habilita `OT_CHECK_HASH=1` en la configuración del servicio y ejecútalo (puede consumir mucho I/O).

Para activar el escaneo **obligatorio** de todos los archivos nuevos con ClamAV en instalaciones nativas, ejecuta `sudo opentransfer-enable-antivirus`. Requiere firmas descargadas y el servicio clamd operativo. Cuando `OT_AV_REQUIRED=1`, un archivo infectado o un error del escáner impide que se guarde la subida (fail-closed). Esto no es una certificación antivirus; no descarga ni revisa automáticamente archivos anteriores.

La instalación nativa configura un timer de **backup diario offline** (detiene momentáneamente el servicio); conserva un máximo de `OT_BACKUP_KEEP` archivos. No es una copia externa: transfiere backups cifrados fuera del servidor y prueba restauraciones.

## MFA protegido (rc.2)

Las nuevas claves TOTP se cifran con Fernet (cifrado autenticado) en la base de datos. El secreto de enrolamiento se conserva en SQLite solo 10 minutos, no en la cookie Flask, y se elimina al completar el proceso. `opentransfer-admin maintain` migra claves TOTP anteriores que estuvieran en claro. El instalador nativo genera `OT_MFA_KEY` en la configuración root-owned; en Docker sin `OT_MFA_KEY` se usa una clave derivada de `OT_SECRET` (conserva esa clave: perderla impide descifrar MFA).

El cifrado protege contra un robo de **solo la base de datos**, no contra la toma del servidor o del proceso de aplicación. Las contraseñas siguen almacenadas con hash y los códigos de recuperación se guardan mediante HMAC de un solo uso.

## Subidas reanudables (rc.3)

La interfaz divide archivos de más de 8 MiB en fragmentos de 2 MiB y guarda un identificador de sesión localmente, de modo que puedes volver a seleccionar el mismo archivo en el mismo navegador para reanudarlo tras una interrupción. Los endpoints internos `POST /uploads/start`, `GET /uploads/<id>/status`, `POST /uploads/<id>/chunk` y `POST /uploads/<id>/cancel` están vinculados al usuario autenticado, respetan CSRF, límites de almacenamiento, cuota reservada y políticas, e impiden sobrescribir offsets arbitrarios. Los archivos temporales se guardan en `.staging` fuera del directorio web, no están disponibles para descargar y caducan tras 24 horas.

No es una sincronización automática ni permite reanudar solicitudes públicas sin cuenta. Los archivos seleccionados de menos de 8 MiB siguen utilizando la subida directa.

## Restauración segura y comprobable (rc.4)

```bash
sudo opentransfer-restore --verify /var/backups/opentransfer/ARCHIVO.tar.gz
sudo opentransfer-restore --apply /var/backups/opentransfer/ARCHIVO.tar.gz --confirm-overwrite
```

La restauración **no es automática**: requiere confirmación explícita, valida rutas y tipos de entradas del tar, extrae primero a una ubicación temporal, detiene el servicio, conserva los directorios anteriores para rollback local y verifica `doctor` al reiniciar. Restaurar sobreescribe la configuración y los datos actuales con los del backup, incluyendo las claves de MFA y los secretos de sesión; úsalo primero en staging. No restaures archivos de origen no confiable.

## Administración reforzada (rc.5)

Administración permite cambiar el rol de un usuario entre usuario y administrador con confirmación de contraseña (nunca el rol propio) y revocar sus sesiones. Los cambios de rol invalidan sesiones existentes. En «Mi seguridad» se muestra actividad reciente (últimos 25 eventos propios, incluidos IP de login); los registros de auditoría se conservan por defecto 365 días, configurable solo por root mediante `OT_AUDIT_RETENTION_DAYS` (mínimo 30).

## Comprobación para piloto/producción (rc.6)

```bash
sudo opentransfer-release-check --local
sudo opentransfer-release-check --production
```

El modo `--production` comprueba servicio, datos, backups locales recientes, cifrado HTTPS en el proxy, cookies, hosts confiables, antivirus operativo y MFA de administradores. **No comprueba** copias externas, recuperación ante desastres, seguridad de una configuración Nginx personalizada, escaneo retroactivo ni cumplimiento legal. Los errores devuelven exit code distinto de cero; los pendientes requieren revisión humana.

La imagen Docker alternativa también dispone de prueba de arranque real; Linux con systemd sigue siendo el método recomendado. En Docker establece OT_MFA_KEY opcional de 32+ caracteres para separar la clave TOTP del secreto de sesión.
