# Known issues and operational caveats

## Known issues

No unresolved product defect specific to the validation-support functions is known at the time this document is generated for the release branch. The authoritative current list is the release issue tracker and `CHANGELOG.md`; the customer validation team should review both for the exact build being installed.

## Operational caveats

- Installation verification covers files listed in the release installation manifest at their installed payload-relative paths. Instance data, logs, certificates, backups, generated virtualenvs and customer-created files are intentionally outside the payload manifest.
- The per-file installation manifest is build-generated checksum evidence, not a separately signed manifest. Verify the outer release-package checksum through the controlled release channel before installation.
- A missing or invalid manifest produces an `error` verification result, not a pass.
- `GX-MIG-04` scale migration evidence is explicitly marked `pending-scale-evidence` until the measured 5,000,000-row final-acceptance rehearsal is attached; do not treat that requirement as closed from the small automated regression suite alone.
- The product does not claim certification and does not replace customer validation, procedural controls or infrastructure qualification.
- External dependencies (SSO provider, time source, archive destination, object storage, webhooks and database service) require customer-side operational verification.
- Alarm visibility is in-product plus explicitly configured webhooks; no e-mail channel is added by the product.
- Scale/performance acceptance evidence is produced in the final acceptance pass for each release. Customer infrastructure can require a local performance rehearsal.
