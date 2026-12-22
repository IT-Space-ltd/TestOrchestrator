# Intended use and operational environment

## Intended use

Arktos Cryosphere is a test-management and test-orchestration product used by trained quality, verification and engineering personnel to plan, specify, execute, record, review and report software-testing work. Arktos Drumlin is the test-management module; Arktos Firn is the orchestration module.

The audit-trail, operational-log, electronic-signature and validation-support functions are intended to preserve attributable, contemporaneous, tamper-evident records of product actions and technical operation so a customer can use those records in its own validated process. They support, but do not replace, customer procedures required by GAMP 5, 21 CFR Part 11 or EU Annex 11.

## Operational boundaries

- The product is operated by the customer or its hosting organization on controlled infrastructure.
- Administrators control user accounts, fixed role assignment, project membership, module switches, retention, backup/restore, storage destinations and audit-review settings.
- Shared accounts are outside the intended use. API tokens identify their owning user and token.
- The server clock must be controlled and synchronized by the operating organization; the product monitors configured drift but does not discipline the clock.
- Audit and operational-log data are read-only through product interfaces. Direct database manipulation is outside intended use and is detected by integrity verification.
- Backup files are encrypted, but anyone possessing both the file and passphrase can read its contents. Backup custody is an operational control.
- External object storage, webhooks, time sources, SSO providers and database infrastructure are customer-controlled dependencies.
- The product does not send e-mail or other outbound notifications. Alarms are visible in the application and may use explicitly configured webhooks.

## Functional specification

The authoritative functional specification is `docs/tm/TestManagement_Functional_Specification.md`; Delta-3 security/evidence requirements are `docs/tm/TestManagement_Specification_Delta_3.md`. The installed validation page exposes the release version and build so the exact specification revision can be correlated with release notes and source-control release identity.

## Records in scope

Validation-relevant records include audit events, linked oversize audit values, actor identity snapshots, seals and integrity-verification results, operational logs and archives, electronic signatures, audit reviews and exceptions, configuration baselines/comparisons, installation-verification results, periodic review reports and restore evidence reports.
