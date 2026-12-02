# Launch checklist

This file separates what the repository can enforce from business decisions that must be completed before accepting real customers.

## Technical gate

- [ ] GitHub Actions tests, native installation job, dependency audit and CodeQL are green for the release commit.
- [ ] Production server runs a supported Debian/Ubuntu release and is fully patched.
- [ ] DNS points to the server and `opentransfer-setup-https` has completed successfully.
- [ ] `sudo opentransfer-admin doctor` exits 0.
- [ ] Administrator MFA is enabled and recovery codes are stored offline.
- [ ] A full backup has been restored successfully on a separate machine.
- [ ] Backups are copied off-host with encryption and access controls.
- [ ] Disk/CPU/RAM/service monitoring and alerts are configured outside OpenTransfer.
- [ ] Firewall exposes only the required services; the application port is not publicly exposed behind Nginx.
- [ ] A staging environment has tested the exact upgrade path used in production.

## Security gate

- [ ] Independent security review / penetration test for the intended exposure and threat model.
- [ ] Decide whether antivirus/DLP is mandatory for uploaded content; this release does not provide either.
- [ ] Review retention, public-link, upload-request and administrator policies.
- [ ] Document incident response, patch response and vulnerability intake.
- [ ] Review OWASP ASVS 5.0 requirements relevant to file handling, authentication, sessions and authorization.

## Business/legal gate

- [ ] Choose and publish the software licence/business licensing model.
- [ ] Publish real company/contact/support details and an SLA/support policy appropriate to paying customers.
- [ ] Obtain legal review of Terms, Privacy Notice, data-processing terms, cookie policy and retention rules for the countries/customers you serve.
- [ ] Decide data-controller/processor responsibilities for hosted vs self-hosted deployments.
- [ ] Create billing/subscription infrastructure if OpenTransfer will be sold as a hosted SaaS. Billing is intentionally not implemented in the application.
- [ ] Define a supported versions policy and an emergency update channel.

A checked technical list does not certify regulatory compliance or eliminate security risk.

## Gate command

Run `sudo opentransfer-release-check --production` after configuring your server, then manually complete the unautomated items above. The tool checks selected local configuration only: passing it does not prove security, compliance, or uptime.
