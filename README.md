# OpenTransfer

**Your files. Your server. Your control.**

Aplicación web autoalojada de transferencia y almacenamiento de archivos. Reescritura 0.2.0: versión inicial funcional prevista para pruebas en una sola instancia. No es una suite empresarial auditada.

## Instalación nueva

Linux, Docker Engine, Docker Compose v2, OpenSSL y acceso sudo.

```bash
git clone https://github.com/DavidMartinez-cirvianum/opentransfer.git
cd opentransfer
sudo bash install.sh
```

El instalador genera el secreto, prepara directorios, pide un usuario administrador y arranca el servicio. Abre http://127.0.0.1:8080 en el host, o usa un túnel SSH. No contiene contraseñas predeterminadas. Para reiniciar una instalación existente usa `docker compose up -d --build`, no vuelvas a ejecutar el asistente de alta.

## Funciones

- Usuarios locales, roles administrador/usuario, cuotas, bloqueo de cuentas, cambio y restablecimiento de contraseña.
- MFA TOTP con clave manual y revocación de sesiones al cambiar credenciales.
- Archivos con carga, descarga, cambio de nombre, carpetas lógicas y eliminación.
- Grupos administrados y permisos de lectura/descarga por archivo. El administrador puede acceder a todos los archivos.
- Enlaces públicos revocables con caducidad, contraseña opcional y límite de descargas.
- Registro de actividad visible al administrador; endpoints /healthz y /readyz.
- SQLite en disco local y archivos en almacenamiento local o NAS montado (configura OT_STORAGE en .env y permisos UID 10001). No uses SQLite sobre NAS.
- Copia offline local: `sudo bash backup.sh`. Verifica la restauración en una instalación aislada antes de confiar en una copia.

## Seguridad y alcance

Por defecto escucha solo en localhost. Para acceso remoto, coloca un proxy inverso HTTPS y configura OT_SECURE_COOKIE=1. No publiques HTTP en Internet. El límite de subida se configura con OT_MAX_UPLOAD_MB y debe ser compatible con /tmp, espacio libre y límites del proxy. El servidor aplica permisos en cada descarga y usa nombres internos aleatorios; el almacenamiento no debe servirse directamente por otro servidor web.

Los archivos y la base de datos no están cifrados en reposo por la aplicación: usa almacenamiento cifrado si lo necesitas. Las claves TOTP y tokens se guardan en la base de datos; protege DB y backups. Los logs de auditoría no son inmutables. El límite de intentos se aplica por IP del socket (detrás de un proxy puede afectar a múltiples usuarios). Los administradores pueden restablecer MFA; el operador del host puede recuperar un administrador con `docker compose run --rm app python app.py reset-admin`. No hay códigos de recuperación automáticos.

No incluye todavía S3, LDAP/AD, SSO, antivirus, cifrado de archivos, E2EE, alta disponibilidad, carga reanudable, exportación de auditoría o actualizador automático con rollback. La cuota controla bytes persistidos, no garantiza protección frente a agotamiento de disco por subidas simultáneas. Las carpetas son etiquetas de ruta lógica, no objetos con ACL heredadas. No se han migrado instalaciones antiguas ni datos existentes. Conserva el antiguo checkout y sus datos antes de cambiar de versión.

## Pruebas

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

La suite usa una base y archivos temporales. No sustituye una auditoría de seguridad ni una prueba de despliegue. Antes de usar datos reales, ejecuta las pruebas y verifica backup/restauración, proxy y límites.
