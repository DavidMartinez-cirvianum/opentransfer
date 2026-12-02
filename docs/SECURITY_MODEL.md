# V1 — Modelo de seguridad

OpenTransfer es autoalojado y de instancia única. Las operaciones de acceso, edición, compartición y borrado verifican permisos en el backend. ACL de usuario/grupo por archivo o carpeta: lector, editor, gestor y propietario, con herencia por prefijo exacto de carpetas. Los grants legados se mantienen como lectores.

**Límite de confianza:** un administrador autorizado para cambiar `admin_file_access` puede modificar esa política; root puede leer discos o bases. No se ofrece aislamiento criptográfico frente a administradores.

La sesión usa cookie HttpOnly/SameSite, Secure con HTTPS, y un identificador de sesión revocable en SQLite. TOTP está cifrado mediante Fernet con `OT_MFA_KEY` (o fallback de `OT_SECRET`), y las claves de enrolamiento temporal también están cifradas en la base. Los códigos de recuperación están autenticados mediante HMAC y son de un solo uso. Proteger el backup es imprescindible porque contiene las claves.

Los archivos se guardan bajo identificadores aleatorios fuera de la raíz web. Las descargas usan MIME binario; la vista previa solo muestra texto escapado. Nuevas cargas registran SHA-256. Si se activa ClamAV obligatorio, todo error del antivirus bloquea el almacenamiento definitivo; no se reanalizan archivos antiguos automáticamente.

Enlaces públicos y solicitudes externas usan tokens aleatorios: cualquiera con un token sin contraseña puede acceder hasta su caducidad o revocación. Usa HTTPS y desactiva logging de URLs con tokens en proxies.

SQLite debe estar en almacenamiento local. Los backups offline causan una ventana de mantenimiento; la auditoría en SQLite es mutable para root. Configura cifrado de disco, logs externos protegidos, backups off-site y vigilancia del host cuando sean necesarios.

**Tests, dependencias auditadas y CodeQL no son una certificación ni un pentest.**

## 1.5

El alta temporal de MFA está asociada a la sesión iniciadora. Las sesiones individuales se revocan mediante contraseña; los hashes de sesión no son tokens de acceso. Los permisos directos se eliminan al enviar a papelera y solo propietario/administrador autorizado puede borrar definitivamente. Los permisos heredados se reaplican al restaurar.
