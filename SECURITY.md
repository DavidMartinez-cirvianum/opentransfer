# Security Policy

OpenTransfer handles authentication and private files. Please do not publish suspected vulnerabilities in a public issue.

## Reporting

Use the repository's **GitHub private security advisory** flow. Include affected version, reproduction steps and impact. Do not include real customer files, passwords, session cookies, MFA secrets or private share/request URLs.

## Supported release

Until a stable 1.0 release is declared, only the current `main`/latest release candidate receives security fixes.

## Security model

OpenTransfer stores file bytes outside the web root and performs authorization before downloads. Public share and upload-request URLs are bearer secrets: anyone who obtains an unprotected URL can use it until it expires or is revoked. HTTPS is required on untrusted networks.

The project has automated tests, dependency auditing and CodeQL, but these controls are **not a substitute for an independent security assessment**.
