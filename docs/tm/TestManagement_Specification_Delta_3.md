# Specification Delta 3: Audit Trail, Operational Log and Validation Support (GAMP-compatible)

Product: Arktos Cryosphere, covering both modules, Arktos Drumlin and Arktos Firn.
Audience: the developer, who has not seen any other product's source (white-room).
Priority: every requirement below is Must.

## 0. Purpose, scope and rules

Purpose. Make the audit trail and the operational log suitable for customers who validate the system under GAMP 5 and who must meet 21 CFR Part 11 and EU Annex 11. The product does not claim certification. It provides the controls and the documents that make a customer's validation straightforward.

In scope:

- Complete and attributable audit records.
- Tamper evidence and protection.
- Audit review.
- Electronic signatures.
- Operational log retention and integrity.
- Alarms.
- Time handling.
- Validation support.

Out of scope:

- Email or any other outbound notification. Alarms use the Settings health page, the operational log, and the existing webhook mechanism if an administrator configured one.
- Custom roles and a permission editor. New capabilities are added to the fixed matrix in section 9.
- Any certification claim.

Rules:

- GX-G01 Reuse existing infrastructure: database, scheduler, secrets store, storage destinations (S3 and local), export jobs, report formats, SSO and user management, webhooks, the design system. No new front-end libraries. The content security policy stays script-src 'self'.
- GX-G02 The audit trail and the operational log are read-only through every interface. No screen, API or command modifies or deletes a row.
- GX-G03 Database changes ship as migrations that preserve existing data (section 10).
- GX-G04 Every function here is also available through the REST API with identical permission checks, and the OpenAPI document is updated.
- GX-G05 The log and audit pages follow the existing design system and colours.

## 1. Audit record content (GX-AUD)

- GX-AUD-01 Every audited action produces one record containing: a gap-free sequence number; the UTC timestamp; the actor's stable user id; an event code from a fixed catalogue; the object type and object id; the project id (when relevant); outcome (success, denied or failed); source (UI, API, import, worker, scheduler or system); a request id; and a session id or API token id.
- GX-AUD-02 For changes, the record holds the changed fields, each with its old value and new value. Where the product already keeps an immutable version of the content (for example case versions), the record holds a reference and a content hash instead of a copy. Values are never truncated. A value too large for the row is stored in a linked record, and the audit row holds its hash.
- GX-AUD-03 A reason is mandatory, and the action is refused without one, for: deletions, result corrections, workflow status changes, role and membership changes, module switches, configuration changes, retention actions, baseline deletion and any administrator override. The reason is free text of at least 10 characters. Administrators may add further actions to the list in Settings, but never remove one from the mandatory list above.
- GX-AUD-04 Secret values are never stored. The record shows only that a secret changed. The existing redaction remains in force for all free text.
- GX-AUD-05 Actors are always individuals or named system actors (scheduler, worker, import job, with the initiating user id where one exists). Shared accounts are not supported. API actions record both the token id and the token owner.
- GX-AUD-06 User identity is held as a stable user id in the audit record. The display name at the time of the event is held in a separate identity table and shown next to the id. Deleting a user who appears in the trail is replaced by deactivation. Hard deletion is allowed only for a user with no audit footprint. On a lawful erasure request, an administrator can pseudonymise the identity table entry. The audit records and the hash chain are unaffected. The pseudonymisation is itself audited.
- GX-AUD-07 Event catalogue (all stable codes, documented in the validation pack). Each of the following is audited:
  - Authentication: sign-in success, failure, lockout, sign-out, session timeout, password change, SSO link and unlink.
  - Users and access: user creation, change, deactivation, role and membership changes, API token creation and revocation.
  - Settings: module switches, settings changes, secret changes, storage and destination changes, retention changes.
  - Test management objects: creation, edit, delete, status change, version creation and lock, adoption of newer versions, copy, import and export, relations, links, baselines, attachments (upload and delete).
  - Results: recording, correction, deletion, import.
  - System: backup, restore, retention sweeps, storage migration.
  - Audit system: audit configuration, integrity verification, sealing, review, export, alarm acknowledgement, signature events.
- GX-AUD-08 Plain reads of ordinary records are not audited. Reads of the audit trail, the operational log, their exports, and signed-record printouts are audited.
- GX-AUD-09 All audited actions are the product's normal behaviour in both modules. The audit trail is one trail for the whole installation.

## 2. Atomicity and failure behaviour (GX-ATM)

- GX-ATM-01 The audit record is written in the same database transaction as the change it describes. They both commit or both roll back.
- GX-ATM-02 If the audit record cannot be written, the action is refused with a clear message and the change does not happen. An alarm is raised (section 7).
- GX-ATM-03 The optional structured output to an external destination remains best-effort. Its failure never blocks an action. It is counted, shown in health, and handled by GX-LOG-08.
- GX-ATM-04 The sequence numbering is unambiguous under concurrent writes. Two simultaneous actions can never receive the same number or fork the chain (section 3).
- GX-ATM-05 Background and scheduled work records the same audit entries as interactive work.

## 3. Integrity and tamper evidence (GX-INT)

- GX-INT-01 Every audit record carries a SHA-256 hash computed over a canonical form of its content plus the hash of the previous record. The first record of the chain is a documented starting record.
- GX-INT-02 The hash covers the stable ids and event content, not the display names (GX-AUD-06).
- GX-INT-03 The system writes a seal record daily and on demand. A seal holds the last sequence number, its hash, a timestamp and a count. Seals are also written to an external location configured by an administrator: object storage with object lock where available, a separate file path, or an external log receiver.
- GX-INT-04 If no external seal destination is configured, the health page shows "external anchoring not configured". Verification then still detects internal inconsistency, but not a wholesale replacement of the chain.
- GX-INT-05 The database blocks changes to audit tables. On SQLite, triggers reject updates and deletes. On PostgreSQL, the application's database role has no update or delete right on the audit tables, and triggers reject them as a second barrier. The only removal path is the archive procedure in GX-LOG-05.
- GX-INT-06 An integrity verification recomputes the chain and checks the seals. It runs on a schedule (default daily), on demand by an authorised user, and automatically after every restore and upgrade. It runs in the background without blocking users.
- GX-INT-07 The result states verified, or lists exactly the first failing sequence number and the nature of the failure (changed content, missing record, broken link or seal mismatch). A failure raises a critical alarm.
- GX-INT-08 A backup restore never rewrites audit history (existing behaviour stays). After a restore, the chain continues with a restore event and an automatic verification.
- GX-INT-09 A timestamp never goes backwards. If the server clock is earlier than the last recorded timestamp, the system records a clock anomaly event, keeps the sequence number as the authoritative order, and raises an alarm.
- GX-INT-10 Each audit export states the integrity status at the time of generation and carries a hash of the file, which is recorded in the audit trail.

## 4. Time (GX-TIM)

- GX-TIM-01 All timestamps are stored in UTC from the server clock. Users never set or edit them.
- GX-TIM-02 Screens and exports show local time with the time zone name next to UTC. Printouts show both.
- GX-TIM-03 The health page compares the server clock with a configurable time source and shows the drift. The default alarm threshold is 5 seconds and is adjustable. If no time source is configured, it shows "time not monitored".

## 5. Audit review (GX-REV)

- GX-REV-01 An authorised reviewer creates a review for a scope: a date range, optionally narrowed to a project, plan, build or event category. The review lists the entries in scope with a "critical events" filter (deletions, role and membership changes, result corrections, configuration changes, module switches, failed and locked sign-ins, audit exports, restores, retention actions, administrator overrides).
- GX-REV-02 The reviewer can flag individual entries as exceptions with a comment. The result of a review is one of: reviewed, no exceptions; reviewed, exceptions noted; or follow-up required.
- GX-REV-03 A review is completed with an electronic signature (section 6), meaning "Reviewed". A completed review cannot be edited.
- GX-REV-04 A reviewer cannot sign off entries that they themselves generated. Such entries stay open until another authorised reviewer covers them.
- GX-REV-05 The system tracks coverage. It lists periods and scopes not yet reviewed, and shows the age of the oldest unreviewed entry. An alarm is raised when that age exceeds a configurable limit (default 35 days).
- GX-REV-06 An exceptions register lists flagged entries with status (open, resolved), owner and resolution comment. Resolution is audited and signed.
- GX-REV-07 A review settings page holds the procedure reference text (for example an SOP number), the alarm age limit, and the saved critical-event filters. Changes are audited with a reason.
- GX-REV-08 Plan and build screens show the count of unreviewed audit entries for that plan's period. A project option, off by default, requires a completed review before a build can be closed. When off, the count is informational only.
- GX-REV-09 Every test case, requirement, plan, build and result has a "history of this record" tab. It lists all audit entries for the object and its children (versions, steps, links) in time order, with filters. It is visible to project members with view rights. System-level audit data (authentication, configuration, user management) stays with the capabilities in section 9.
- GX-REV-10 The audit trail can be searched and sorted by actor, event, object, project, outcome, source, request id and date. A search never takes more than 5 seconds on a trail of 5 million entries.
- GX-REV-11 Audit exports are available as PDF, CSV and JSON through the existing export mechanism. The PDF is human-readable. It has a header (system name, product and version, filters used, who generated it, when, integrity status) and a footer with page numbers and the file hash.

## 6. Electronic signatures (GX-SIG)

- GX-SIG-01 A signature requires re-authentication at the moment of signing, with both identity and secret. Local accounts re-enter their password. SSO accounts complete a fresh login at the identity provider (maximum authentication age of 5 minutes). If the identity provider cannot force a fresh login, signing is unavailable for that user and the screen says why. The signed action is then refused rather than performed unsigned.
- GX-SIG-02 A signature record contains: the signer's user id and printed name at the time, UTC date and time, the meaning, an optional comment, and the exact record signed (type, id, version) with a hash of its content.
- GX-SIG-03 Meanings: Authored, Reviewed, Approved, Verified. Each signed action uses one fixed meaning.
- GX-SIG-04 Actions that can require a signature: approval of a test case version; approval of a requirement version; plan activation and completion; build close; baseline creation; recording or sign-off of a test result; audit review completion; exception resolution. A project option per action turns the requirement on. Audit review completion and exception resolution always require one.
- GX-SIG-05 A signature is bound to the signed content. Any later change to the content creates a new version (version integrity rules apply), and the signature stays with the old version. The signature cannot be copied, moved or removed.
- GX-SIG-06 The signature (name, date and time, meaning) is shown on the record, in the history tab and on every printout and export of the signed record.
- GX-SIG-07 Failed signature attempts count toward the existing lockout. They are audited.
- GX-SIG-08 Signing events are audited with the record reference, meaning and outcome.
- GX-SIG-09 Recording a result is never altered after signing. A correction creates a new record with a mandatory reason (GX-AUD-03). The original and its signature remain visible.

## 7. Operational log (GX-LOG)

- GX-LOG-01 Each entry adds: product instance id, product version, event code, outcome, request id, and the actor's user id when known. The message keeps up to 4,000 characters. If shortened, the entry is marked as truncated and holds a hash of the full text.
- GX-LOG-02 The categories auth, config, storage and audit-system, and every entry of critical severity, are written into a hash chain with the same rules as GX-INT-01, GX-INT-03 and GX-INT-06.
- GX-LOG-03 Retention is set per category. The default for new installations is 365 days. The security categories (auth, config, storage, audit-system) have a floor of 365 days that cannot be lowered, and cannot be shorter than the configured audit retention. The audit trail itself defaults to no automatic removal.
- GX-LOG-04 An installation upgraded from an earlier version keeps its configured retention. The health page shows a warning until an administrator reviews and confirms the retention settings (audited with a reason).
- GX-LOG-05 Before any entries are removed, the system exports them to the configured archive destination with a checksum, verifies the archive by reading it back, and only then removes the entries. The removal records counts, the sequence range and the archive reference in the audit trail. A legal hold flag, set by an administrator with a reason, blocks all removal.
- GX-LOG-06 The archive format is open and readable without the product (JSON lines with a manifest and checksums).
- GX-LOG-07 The external structured output carries the sequence number so a receiver can detect gaps.
- GX-LOG-08 The system keeps a store-and-forward buffer for the external output and retries after an outage. It counts the entries that could not be delivered, and shows the count and last success time on the health page.
- GX-LOG-09 A stable event-code catalogue applies to both logs, with severity guidance. The catalogue is published in the validation pack.

## 8. Alarms (GX-ALM)

- GX-ALM-01 Alarm conditions: an audit write failure; an integrity verification failure; a seal failure; an external seal destination unreachable for longer than a set time (default 24 hours); clock drift over the threshold; a clock anomaly; log storage nearly full; the external log output failing; an archive or retention action failing; and unreviewed audit entries older than the limit (GX-REV-05).
- GX-ALM-02 An alarm appears on the Settings health page and as a banner for administrators. It writes a critical entry in the operational log and, if configured, goes out through the existing webhooks.
- GX-ALM-03 Acknowledging an alarm needs a comment and is audited. A condition that persists raises the alarm again after the acknowledgement period.

## 9. Permissions added to the fixed matrix

| Capability | Admin | Test Manager | Test Designer | Tester | Viewer |
|---|---|---|---|---|---|
| View the system audit trail and operational log | yes | – | – | – | – |
| View the history of a record | yes | yes | yes | yes | yes (with view rights) |
| Run integrity verification | yes | yes | – | – | – |
| Perform audit review and sign it | yes | yes | – | – | – |
| Resolve exceptions | yes | yes | – | – | – |
| Export audit and log data | yes | yes | – | – | – |
| Change audit, retention, seal and alarm settings | yes | – | – | – | – |
| Apply or release a legal hold | yes | – | – | – | – |
| Sign (per the action's own rights) | yes | yes | yes | yes | – |

No role can edit or delete audit or log data.

## 10. Migration (GX-MIG)

- GX-MIG-01 Existing audit entries are kept unchanged and marked as legacy entries (without old values, new values, reasons or hashes). A starting record seals the legacy range with a hash over its content, and the chain begins after it.
- GX-MIG-02 Existing operational log entries are treated the same way for the chained categories.
- GX-MIG-03 Legacy entries display with a visible "legacy, pre-chain" marker in the UI and in exports.
- GX-MIG-04 The migration is tested on a database of at least 5 million audit rows and completes without blocking users for more than the stated maintenance window shown to the administrator beforehand.

## 11. Validation support (GX-VAL)

- GX-VAL-01 Each release ships a validation pack containing: the intended-use statement and functional specification; a risk assessment pre-filled for the audit, signature and log functions; installation verification and operational verification scripts for every GX requirement, with expected results; a traceability matrix from requirements to tests; release notes with a change-impact classification; a known-issues list; a list of third-party components; a supplier statement on development and change control; and the event catalogue.
- GX-VAL-02 The pack includes a one-page mapping of ALCOA+ to product features: attributable (user id, token id), legible (printable exports), contemporaneous (server UTC time), original (immutable originals, versions), accurate (validation and tests), complete (no truncation), consistent (UTC, one catalogue), enduring (retention, archive), available (search, export).
- GX-VAL-03 The product has a system information page showing: product version and build, database type and version, runtime version, enabled modules, and a configuration baseline hash.
- GX-VAL-04 Installation verification checks the package's checksums against the release manifest and reports pass or fail. The result is written to the audit trail.
- GX-VAL-05 A configuration baseline can be exported. After an upgrade, the system compares the current configuration with a chosen baseline and lists every difference. The comparison is audited.
- GX-VAL-06 A periodic review report for a chosen period lists: users and roles and their changes; configuration changes; signature counts; audit review coverage; integrity verification history; alarms and how they were resolved; backup and restore events; open exceptions. It is printable and can be signed.
- GX-VAL-07 After every restore, the system runs integrity verification and produces a restore evidence report (what was restored, when, by whom, the verification result).
- GX-VAL-08 The automated tests covering the GX requirements are part of every release, and the pack lists them by requirement id.

## 12. Acceptance criteria

1. Changing, deleting or inserting a row directly in the audit table (outside the application) is detected by verification, which reports the first failing sequence number (GX-INT-05, GX-INT-07).
2. Two simultaneous audited actions never produce a duplicate sequence number or a forked chain (GX-ATM-04).
3. If the audit write is forced to fail, the action is refused and nothing changes (GX-ATM-02).
4. A restore leaves audit history intact, and automatic verification passes (GX-INT-08).
5. Every mandatory-reason action is refused without a reason (GX-AUD-03).
6. A signature can only be applied after a fresh authentication and shows name, time and meaning on printouts (GX-SIG-01, GX-SIG-06).
7. A reviewer cannot sign off their own entries, and coverage gaps are listed (GX-REV-04, GX-REV-05).
8. Retention cannot be set below the floor, and entries are not removed before a verified archive exists (GX-LOG-03, GX-LOG-05).
9. A legacy database upgrades with all old entries preserved and marked (GX-MIG-01, GX-MIG-03).
10. Pseudonymising a user does not break verification (GX-AUD-06).
11. Audit writing adds no more than 50 ms at the 95th percentile per audited action. Verification of 1 million rows completes in the background in under 10 minutes without slowing user actions noticeably.
