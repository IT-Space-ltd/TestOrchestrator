# Installation and operational verification

## Installation verification

1. Obtain the release through the controlled release channel and independently verify the outer installer checksum before installation.
2. Install or upgrade using the release instructions.
3. Sign in as an administrator and open **Administration → Settings → Validation**.
4. Record version, build, database type/version, runtime, enabled modules and configuration baseline hash.
5. Select **Verify installation now**.

Expected result: verification reaches `pass` when every payload file in the release manifest exists at the same relative path in the installed payload and matches its SHA-256 checksum. `fail` lists missing/mismatched files; `error` means the manifest itself is unavailable or invalid. The immutable result and pass/fail audit event are visible in the audit trail and REST API. The per-file manifest is build-generated checksum evidence, not a separately signed manifest; release-channel trust comes from independently verifying the outer package checksum obtained through the controlled release channel.

## Operational verification scripts

Execute scripts in a controlled test environment before production use. Evidence may be screenshots, generated reports, audit-event ids, export files and database-independent verification output. “Disposable database” means never perform the tamper step on production evidence.

## GX-G general rules

| Requirement | Verification script | Expected result |
|---|---|---|
| GX-G01 | Inspect the release inventory, runtime configuration and content-security policy. | Existing database/scheduler/storage/export/SSO/webhook/design-system infrastructure is reused; no new front-end library is introduced; scripts remain limited to the product origin. |
| GX-G02 | Attempt to edit or delete audit or operational-log rows through UI, REST API and product commands. | No product interface offers mutation or deletion; attempts are refused or not found. |
| GX-G03 | Inspect the shipped migration chain and perform a test upgrade. | Schema changes are migration-based and preserve existing data. |
| GX-G04 | Compare representative browser operations with the published REST/OpenAPI operations. | Equivalent functions enforce the same permissions and validation regardless of interface. |
| GX-G05 | Open audit, operational-log, alarm, review and validation pages. | Pages use the standard product design system, colours and navigation rather than a divergent interface. |

## GX-AUD

| Requirement | Verification script | Expected result |
|---|---|---|
| GX-AUD-01 | Create a normal audited change through UI or API; open the audit event. | One record contains gap-free sequence, UTC time, stable actor id, fixed event code, object type/id/project where relevant, outcome, source, request id, and session/token id. |
| GX-AUD-02 | Change multiple fields including a long value; inspect the audit detail/export. | Every changed field has old/new values; oversize content is preserved through linked storage/hash and is not truncated. |
| GX-AUD-03 | Attempt each mandatory-reason action without a reason, then with a short reason. | Every attempt is refused without a valid 10+ character reason; no business change occurs. |
| GX-AUD-04 | Change a secret and inspect audit/log records. | Only metadata/change fact is visible; no secret value appears. |
| GX-AUD-05 | Perform one UI, one API-token and one scheduler/system action. | Actor identity is individual or named system actor; API rows include token id and owning user. |
| GX-AUD-06 | Rename or pseudonymise a user with audit footprint; inspect old/new events and verification. | Stable id remains; display identity snapshots are separate; pseudonymisation is audited and chain verification passes. |
| GX-AUD-07 | Compare the generated event catalogue with observed events. | All event codes are fixed, documented and classified into the published catalogue. |
| GX-AUD-08 | Read ordinary data and then audit/log/signed-printout views. | Ordinary reads create no audit rows; audit/log/export/signed-printout reads are audited. |
| GX-AUD-09 | Perform representative actions in Drumlin and Firn. | Both write to the same installation-wide audit trail. |

## GX-ATM

| Requirement | Verification script | Expected result |
|---|---|---|
| GX-ATM-01 | In a test transaction force a business rollback after audit generation. | Neither business row nor audit row remains. |
| GX-ATM-02 | Force audit write failure in a test environment and attempt an audited action. | Action is refused clearly; business state is unchanged; audit-write alarm appears. |
| GX-ATM-03 | Break the optional external output destination and perform actions. | Business actions continue; failure is counted and visible in health. |
| GX-ATM-04 | Run the concurrent-write acceptance test or simultaneous actions. | No duplicate sequence number and no forked chain occur. |
| GX-ATM-05 | Trigger representative worker, scheduler, import/background-export work and inspect the resulting audit rows. | Background and scheduled work records the same structured audit content as interactive work, including actor/source correlation, and shares the same transactional commit behaviour. |

## GX-INT

| Requirement | Verification script | Expected result |
|---|---|---|
| GX-INT-01 | Inspect several consecutive audit records. | Each record contains the previous record hash and its own canonical record hash. |
| GX-INT-02 | Change a user's display name or pseudonymise the identity snapshot in a test system, then run chain verification. | Verification still passes because record hashes cover stable ids and event content rather than mutable display names. |
| GX-INT-03 | Run an on-demand seal and inspect the resulting local/external seal evidence. | The seal holds the last sequence number, record hash, UTC timestamp and count; an unreachable external anchor does not block audit writes. |
| GX-INT-04 | Remove or leave unconfigured the external seal destination in a test system, open health and run verification. | Health honestly shows “external anchoring not configured”; internal inconsistencies are still detected, while wholesale chain replacement is documented as outside detection in that mode. |
| GX-INT-05 | Attempt update/delete directly in a disposable database. | Database barrier rejects the operation; verification/alarms identify any successful tamper. |
| GX-INT-06 | Check scheduler configuration, perform manual verification, restore/upgrade in test. | Verification runs daily/on demand and automatically after restore/upgrade in background. |
| GX-INT-07 | Induce missing record, broken link and seal mismatch in disposable copies. | Each result identifies first failing sequence and correct failure nature; critical alarm is raised. |
| GX-INT-08 | Restore a backup in test. | Audit history is unchanged; chain continues with restore evidence and automatic verification passes. |
| GX-INT-09 | Move test clock backwards or insert controlled anomaly. | Timestamp does not go backwards; clock anomaly is recorded and alarmed; sequence remains authoritative. |
| GX-INT-10 | Generate audit export. | Export states integrity status and file hash; hash is recorded in audit trail. |

## GX-TIM

| Requirement | Verification script | Expected result |
|---|---|---|
| GX-TIM-01 | Compare database timestamps and UI display. | Storage is UTC; users cannot edit event timestamps. |
| GX-TIM-02 | Open audit, log, signature and printout views in a non-UTC user zone. | Local time includes zone name and is paired with UTC; printouts show both. |
| GX-TIM-03 | Configure a reachable time source and then remove it. | Health shows measured drift with default/configured alarm threshold; without source it shows “time not monitored”. |

## GX-REV

| Requirement | Verification script | Expected result |
|---|---|---|
| GX-REV-01 | Create review with date/project/plan/build/category scopes and critical filters. | Scope lists correct entries and critical events can be filtered. |
| GX-REV-02 | Flag entries with comments. | Exceptions carry entry, comment, owner/status and are visible in the register. |
| GX-REV-03 | Complete a review. | Result is one of the defined outcomes and completion requires a “Reviewed” signature. |
| GX-REV-04 | Have the generating user attempt self-review; use a second reviewer. | Own entries cannot be signed off and remain for independent review. |
| GX-REV-05 | Open coverage and age views; configure age limit. | Unreviewed periods/scopes are listed; excessive age raises an alarm. |
| GX-REV-06 | Resolve an exception. | Resolution is audited and electronically signed; register shows status/owner/comment. |
| GX-REV-07 | Change review procedure reference/alarm/critical filters. | Settings persist and changes are audited with reason. |
| GX-REV-08 | Open plan/build screens with project option off and on. | Unreviewed counts are visible; when enabled, unsigned/unreviewed scope blocks build closure. |
| GX-REV-09 | Open record history tabs for case, requirement, plan, build and result. | Object/child entries are listed in order with filters according to view rights. |
| GX-REV-10 | Search and sort audit trail on realistic volume. | All specified fields are searchable/sortable within the performance criterion. |
| GX-REV-11 | Export PDF, CSV and JSON. | Formats succeed; PDF is human-readable with required header/footer/hash. |

## GX-SIG

| Requirement | Verification script | Expected result |
|---|---|---|
| GX-SIG-01 | Attempt signing without fresh authentication and after fresh authentication. | Unsigned action is refused; fresh authentication within five minutes succeeds. SSO unavailability is explained and refused. |
| GX-SIG-02 | Inspect a signature record. | It contains signer id/printed name, UTC date/time, meaning, optional comment, exact object type/id/version and content hash. |
| GX-SIG-03 | Review signature meanings for signable actions. | Each action uses one fixed meaning from Authored, Reviewed, Approved, Verified. |
| GX-SIG-04 | Enable each project signature option and attempt its action. | Configured actions require signature; audit review and exception resolution always do. |
| GX-SIG-05 | Sign content then attempt to change signed content. | Change creates a new version/correction as applicable; original signature remains bound and cannot be copied/moved/removed. |
| GX-SIG-06 | Open record, history, printout and export. | Signer name, date/time and meaning appear consistently. |
| GX-SIG-07 | Repeat failed signature authentication. | Failures are audited and count toward existing lockout. |
| GX-SIG-08 | Inspect signing audit events. | They contain record reference, meaning and outcome. |
| GX-SIG-09 | Correct a signed result. | Original remains immutable; correction is a new record with mandatory reason and original signature visible. |

## GX-LOG

| Requirement | Verification script | Expected result |
|---|---|---|
| GX-LOG-01 | Create representative operational entries. | Entries contain instance id, product version, event code, outcome, request id and actor when known; truncation is marked and hashed. |
| GX-LOG-02 | Create entries in chained categories and critical severity. | They participate in the operational hash chain and verification. |
| GX-LOG-03 | Review category retention as a new install. | Default is 365 days; security categories cannot go below floor or below audit retention; audit trail defaults to no automatic removal. |
| GX-LOG-04 | Upgrade a database with legacy retention in test. | Existing setting is retained; warning persists until reviewed/confirmed with reason. |
| GX-LOG-05 | Run retention with archive destination. | Entries are exported, checksum-verified by read-back, then removed; audit records counts/range/archive reference. |
| GX-LOG-06 | Open archive outside the product. | JSON-lines content and manifest/checksums are readable without proprietary tooling. |
| GX-LOG-07 | Inspect external structured output. | Sequence numbers reveal gaps. |
| GX-LOG-08 | Stop receiver, generate entries, restart receiver. | Entries buffer/retry; undelivered count and last success are visible. |
| GX-LOG-09 | Review generated catalogue. | Stable codes and severity guidance are published in this pack. |

## GX-ALM

| Requirement | Verification script | Expected result |
|---|---|---|
| GX-ALM-01 | Induce each alarm class in a test system where practical. | Alarm state appears for audit write/integrity/seal/anchor/clock/storage/output/archive/unreviewed-age conditions. |
| GX-ALM-02 | Observe administrator health page and banner. | Alarm is visible in both, writes critical operational log and uses configured webhook only. |
| GX-ALM-03 | Acknowledge with and without comment; wait beyond acknowledgement period. | Comment is mandatory; acknowledgement is audited; persistent condition re-raises. |

## GX-MIG

| Requirement | Verification script | Expected result |
|---|---|---|
| GX-MIG-01 | Upgrade a disposable pre-chain database. | Existing audit rows are unchanged and marked legacy; a starting record seals the legacy range. |
| GX-MIG-02 | Inspect chained operational-log categories after same upgrade. | Legacy rows receive equivalent treatment. |
| GX-MIG-03 | Open UI and exports containing legacy rows. | Rows show visible “legacy, pre-chain” marker. |
| GX-MIG-04 | Review `docs/tm/evidence/delta3-scale-performance.json` and the acceptance matrix; where customer scale or infrastructure differs materially, rehearse migration on a disposable customer copy containing at least 5,000,000 audit rows. | Release evidence attaches a measured migration of 5,000,000 generated pre-chain rows on a real pre-upgrade schema: the measured upgrade completed in 216.7 seconds, within the administrator-visible 15-minute reference window, marked all rows legacy and passed post-upgrade verification. Customer-specific infrastructure still requires local operational confirmation. |

## GX-VAL

| Requirement | Verification script | Expected result |
|---|---|---|
| GX-VAL-01 | Open the downloaded validation pack. | All listed documents, event catalogue and test traceability are present. |
| GX-VAL-02 | Open `alcoa-plus.md`. | One-page ALCOA+ mapping covers attributable, legible, contemporaneous, original, accurate, complete, consistent, enduring and available. |
| GX-VAL-03 | Open Settings → Validation. | Version/build, database type/version, runtime version, enabled modules and configuration baseline hash are shown. |
| GX-VAL-04 | Run installation verification. | Installed package files are checked against the release manifest; pass/fail detail is persisted and audited. |
| GX-VAL-05 | Export baseline, change configuration or upgrade, compare. | Comparison lists every added/removed/changed configuration value and is audited. |
| GX-VAL-06 | Generate and print a periodic review report; sign it. | Required sections are present, printable and signature evidence appears. |
| GX-VAL-07 | Restore a backup in test. | Restore evidence report states what/when/who and automatic verification result. |
| GX-VAL-08 | Inspect generated test traceability. | Automated GX tests are listed by requirement id. |
