# Supplier statement on development and change control

Arktos Cryosphere is developed and released by IT-Space Ltd under controlled source management.

## Development controls

- Product behaviour is specified in version-controlled functional specifications before implementation.
- Changes are implemented on version-controlled branches and committed with detailed implementation and verification information.
- Database schema changes are additive migrations designed to preserve existing data; fresh-chain migration verification is part of release verification.
- Automated regression tests cover test-management, audit, signature, operational-log, packaging and validation-support behaviour.
- Static analysis and syntax/template gates are run in the release verification workflow.
- Release packages are built from explicit inclusion policies; a package inventory, dependency manifest, outer SHA-256 checksum and per-file installation checksum manifest are generated. The supported Linux installers and the Windows controller installer copy the complete manifest-covered platform payload before installation verification is offered.
- Audit, operational-log and signature evidence functions are designed as immutable/tamper-evident records. Product interfaces do not offer edit or delete operations for those records.

## Change control and release evidence

Each release carries version/build identity, changelog entries and release artifacts. Validation-relevant changes are subject to impact classification by the customer using `release-notes-impact.md`. Installation verification, configuration baselines and post-upgrade comparisons are provided so customers can detect and document change impact on their own installations.

## Support statement

Known issues, corrections and release notes are maintained with the release. Customers remain responsible for reporting deviations through their support channel and for assessing impact before applying updates in a validated environment.

## Compliance statement

The supplier provides controls and documentation intended to support customer validation. No certification, regulatory approval or guaranteed compliance is claimed.
