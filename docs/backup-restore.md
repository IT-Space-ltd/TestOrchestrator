# Backup & Restore — format, cryptography, scope, and restore contract

The System → Backup & restore flow writes one encrypted `.tobackup` container.
Format **v2** covers the restorable product configuration **and the Arktos
Drumlin/Test Management database content** (the `tm_*` table set). It is still
not a whole-instance evidence archive: Orchestrator execution evidence, audit
history, validation evidence, logs and host-specific files remain outside the
format for the reasons listed below.

## File format

`arktos-cryosphere-settings-<app_version>-<YYYYMMDDTHHMMSSZ>.tobackup`

```
TOBK | uint32le header_len | header_json | AES-256-GCM ciphertext
```

The filename is only a convenience. Restore accepts both this renamed pattern
and pre-rename `testorchestrator-settings-*.tobackup` files; the `TOBK` magic
header is intentionally stable.

- `header_json` (plaintext): `format_version`, `app_version`, `db_revision`,
  `platform`, `created_utc`, `kdf` (scrypt salt/n/r/p/length), `cipher` and
  `nonce`. The header is bound to the ciphertext as GCM **additional
  authenticated data** — any edit fails the authentication tag.
- The payload is one JSON document inside the AEAD envelope:
  - `manifest`: format/app versions, database revision, platform, timestamp,
    per-section row counts and SHA-256 checksums, per-file SHA-256 checksums,
    Test Management file metadata/checksums, storage coverage warnings and
    the exclusion list with reasons;
  - `sections`: row dictionaries for restorable configuration tables and every
    `tm_*` Test Management table in foreign-key-safe order;
  - `files`: `secret.key` only;
  - `tm_files`: checksummed bytes for live Test Management attachments,
    generated documents and object-stored baselines that use the **default
    local product-data destination**. Entry keys are server-generated object
    identities, never user filenames.
- No tar/zip container is used: there is no archive extraction surface and
  therefore no traversal/symlink/bomb class from member extraction. Section,
  file and TM-file entry names are validated against the expected shapes.
- Bounds: 64 MiB archive, 64 MiB plaintext payload, 64 KiB header and
  100,000 rows per section. These are hard fail-closed limits. They are
  intended for configuration plus normal Drumlin content including small
  local evidence objects, not for replacing object-store or filesystem backup
  of large evidence sets.

## Cryptography

- KDF: **scrypt**, N=2^15, r=8, p=1, length=32; parameters are stored in the
  header.
- Cipher: **AES-256-GCM** with a random 16-byte salt and 12-byte nonce per
  backup.
- No custom cryptography; both primitives come from the maintained
  `cryptography` package already used by the product.
- Passphrase: user-supplied, minimum 12 characters, never stored, logged or
  audited. **A lost passphrase cannot be recovered.** Anyone holding both the
  file and passphrase can read the included secrets; protect the pair like a
  live credential.
- `instance/secret.key` travels only inside the encrypted payload, so restored
  encrypted credentials can be read on the target host without a separate key
  channel.

## Included scope

### Product configuration

`settings`, `users`, Orchestrator projects/runners/runtime connections/git
bindings/suites/plans/releases/schedules and `secret_refs`, plus the
`secret.key` file. This is the original format-v1 configuration scope.

### Test Management content

Format v2 dynamically enumerates every mapped `tm_*` table instead of relying
on a hand-maintained partial list. This includes, among others:

- module settings;
- projects, memberships, plan restrictions, keywords, platforms, inventory,
  custom fields and text templates;
- suites, cases, immutable case versions, steps, case relations and review
  comments;
- requirement specifications, groups, requirements, immutable versions,
  relations and coverage links;
- plans, entries, builds, milestones, assignments and execution/step result
  records, including their exact ingestion sequence values;
- attachments metadata, generated-document metadata, baselines and baseline
  membership;
- copy/adoption/report/filter/watch state, XML mapping/import state, issue and
  repository links, external requirement-source state, Link Bridge rows and
  automated result-intake ledgers;
- storage migration/deletion state so an interrupted storage-maintenance
  position is not silently invented or discarded.

Object identifiers are restored unchanged. Consequently object-scoped audit
records, electronic signatures, Link Bridge references and result provenance
that remain on the instance still point at the same restored objects. Central
audit/validation evidence tables themselves are not rewritten or moved by this
restore format.

### Test Management file bytes

Bytes are embedded for live files whose metadata records the default local
product-data destination (`local`): attachments, generated documents and
object-stored baselines. Each object is size- and SHA-256-verified when the
backup is created, again when the archive is decrypted, and after the restored
file is written. Missing or corrupt local bytes make backup creation fail
loudly rather than producing metadata-only loss.

Files on separately configured mounted, local-artifact-store, S3-compatible,
GCS or Azure destinations are **not embedded**. Their database metadata and
destination identity are restored, and the manifest/UI warn the administrator
to protect those destinations with filesystem backup, object versioning or
replication. Credential values are never placed in the manifest; only the
existing credential-reference names and non-secret destination configuration
are recorded.

## Excluded scope

Excluded items remain listed in the manifest with reasons:

- Orchestrator `executions`, `test_results` and `artifacts` — immutable
  evidence/run history stays with the instance and is not rewritten by a
  configuration restore;
- `outbox_events`, Orchestrator import sessions and resource reservations —
  live process state;
- active bearer credentials — Orchestrator API tokens are revoked and submit
  tokens removed on restore. Test Management token rows may remain as revoked
  history rows, but every TM token is also marked revoked; no token is
  resurrected as usable;
- audit events, seals, integrity runs and validation evidence — immutable
  instance history is never rewritten by restore. The restore itself writes a
  new audit event and restore-validation report;
- TLS certificate files, exports, logs, session data, locks, temporary files
  and the live SQLite database file — host-specific or regenerated;
- repository-discovered items — re-synced from repository bindings after
  restore.

## Restore semantics and compatibility

- Two modes only: **Restore into a fresh installation** and **Replace current
  configuration**. There is no merge mode.
- Staged flow: upload → decrypt+validate → preview → confirm → apply →
  report. Only the encrypted container is staged (`0600` file in a `0700`
  directory, 30-minute lifetime); plaintext never touches disk.
- Apply is row-level in one database transaction. Child rows are deleted
  before parents and parents are inserted before children across the combined
  configuration/Test Management graph. Any failure rolls the database back
  atomically.
- Format v2 archives must contain the complete current `tm_*` section set.
  A partial TM payload is refused before mutation rather than producing a
  half-restored module.
- Format v1 archives predate Test Management backup coverage and remain
  restorable. On a fresh installation their TM sections are simply empty. In
  replace mode, existing TM rows on the target instance are carried forward
  unchanged because a v1 archive cannot authoritatively represent them. If
  those rows are incompatible with the incoming user/configuration identity,
  the restore fails safely and rolls back rather than deleting them.
- Older backups restore through row/column filtering: unknown columns are
  dropped and newly introduced columns keep their model defaults. Backups
  with a newer format version are refused with an “upgrade first” error.
- `replace` mode refuses while executions are active and first writes an
  encrypted pre-restore safety backup in `<instance>/backups/`.
- Maintenance mode blocks scheduled/dispatched work while restore is in
  progress.
- Post-restore normalization in the same transaction:
  - every restored login session is revoked;
  - Orchestrator and Test Management API tokens are revoked;
  - submit tokens and resource reservations are removed;
  - runners are marked unknown/pending verification rather than healthy;
  - past-due schedules are re-armed or disabled instead of catch-up firing;
  - at least one active Administrator must exist in the payload;
  - the restore and its validation evidence are audited as new rows.
- Local TM file bytes are written after their metadata rows have been
  validated and before the database commit. All entries are decoded and
  checksum/size-validated before the first write. Filesystems cannot join
  the database transaction, so a rare I/O or commit failure can leave orphan
  bytes for the normal storage orphan check to report; it cannot leave
  committed metadata pointing at bytes that failed verification. Object keys
  are immutable and content-identical, so applying the same archive
  repeatedly is idempotent.

## Authorization

- Backup/restore actions are Administrator-only except for the documented
  fresh-install local recovery path.
- Recent re-authentication (five-minute window) is required. Sensitive forms
  accept the administrator password inline and then use the short window.
- A fresh installation can be restored with the one-time local setup token in
  `<instance>/.restore-setup-token` (`0600`, one-hour lifetime, consumed on
  use). There is no unauthenticated network restore endpoint.
- Break-glass recovery remains a reinstall with a bootstrap administrator if
  no usable backup/passphrase pair exists.

## Operational limitations to understand

- Restore is supported only for the SQLite backend. On PostgreSQL use
  database-native backup/restore (`pg_dump`/`pg_restore`); the application
  refuses row-level restore rather than risking partial application.
- The bounded JSON format is not a replacement for filesystem/object-store
  backup of large evidence. If the payload exceeds the documented bound,
  backup creation fails explicitly; it never silently drops sections or files.
- Host paths, ports, TLS files, approved storage roots, service accounts and
  mount availability can differ on the target machine. Review network,
  certificate and storage settings and re-run connection checks after every
  restore.
- Files on non-default destinations are metadata-only in this archive as
  described above. Restoring their rows does not fabricate missing objects.

## Verification status

Focused regression coverage in `tests/test_tm_backup_restore.py` exercises:

- presence of every mapped TM table and module settings in the encrypted
  payload;
- exact round-trip of a seeded project/suite/case/version/step/plan/build/
  execution graph, including immutable execution sequence values and
  parent-before-child ordering inside a deliberately child-first suite tree;
- round-trip of local attachment metadata and bytes with checksum validation;
- refusal of format-v2 payloads with a missing TM table section or missing
  local file object;
- restore of a pre-fix format-v1-shaped payload on a fresh installation;
- replace-mode carry-forward of existing TM rows for pre-fix payloads.

The older settings-backup acceptance tests continue to cover authorization,
re-authentication, tamper detection, staging expiry, revocation, rollback and
backend refusal.
