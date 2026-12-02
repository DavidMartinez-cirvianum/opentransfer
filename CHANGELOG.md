# Changelog

## 1.5.0-rc.4
- Native Linux CLI to create regular users interactively and list user accounts.
- Password hashing, duplicate protection, default quota from policies and audit log.


## 1.5.0-rc.3
- Bind MFA enrollment to its initiating authenticated session.
- Recheck mandatory MFA policy during updates and add regression tests.


## 1.5.0-rc.2
- Private in-app security notices and per-account read state.
- Atomic TOTP recovery and MFA disabling checks.


## 1.5.0-rc.2
- Unified transfer center with quota reservations and link revocation.
- Cancel pending uploads even when new uploads are disabled.
- Recheck active session during chunk writes and clean revoked session records.


## 1.5.0-rc.1
- Individual session management and revocation.
- Mandatory MFA cannot be disabled by the user.
- Existing passwordless requests blocked by policy.
- Explicit file ACLs revoked on trash; permanent deletion restricted.
- Manage links shown for authorized editors and managers.


## 1.0.0-rc.6
- Automated native deployment checks: service, backups, TLS/proxy, MFA and antivirus.
- Browser storage fallback and empty-file handling for resumable transfers.

## 1.0.0-rc.5 — V1 release candidate
- Inherited file/folder ACL (viewer/editor/manager) and permission tests.
- Fail-closed optional ClamAV scanning and SHA-256 integrity.
- Encrypted MFA keys and server-side QR enrollment.
- Resumable authenticated chunk uploads with quota reservations.
- Verified native backups and explicit restore with rollback.
- Role changes and session revocation from administration; personal security history.


## 0.5.0 — Launch hardening

- One-use MFA recovery codes and recovery-code regeneration.
- Stronger HTTP security headers, trusted-host/proxy controls and request IDs.
- Guard against disabling the final active administrator.
- Daily maintenance timer and host-level `doctor` diagnostics.
- Nginx + Certbot HTTPS setup helper for native Linux deployments.
- Backup retention setting and stronger operations documentation.
- Updated Flask, Gunicorn and PyOTP to current releases verified during development.
- Dependency audit, CodeQL v4 and Dependabot configuration.
- Launch, operations and vulnerability-reporting documentation.

## 0.4.0

- External upload requests, direct user sharing, folders, text preview and ZIP downloads.

## 0.3.x

- Native Linux/systemd installation, sessions, trash, favorites, audit export and backup support.
