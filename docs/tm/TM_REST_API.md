# Test Management REST API

The Test Management module exposes a JSON REST API under `/tm/api/v1`.
It implements the main specification section 7.17 contract: token-based
read/write access to projects, specifications, requirements, plans, builds,
executions and reports while preserving the fixed TM permission matrix,
project visibility, feature switches, immutable versioning and execution
history semantics.

The generated OpenAPI 3 description is available to valid token holders at:

```text
GET /tm/api/v1/openapi.json
GET /tm/api/v1/openapi.json?download=1
```

## Authentication and tokens

Use an `Authorization` bearer header:

```text
Authorization: Bearer tmak_...
```

Tokens are created by users for themselves in **Test Management → API
tokens**. Token creation requires a TM role permitted by the fixed matrix
(Administrator, Test Manager, Test Designer or Tester). Every token has:

- a user-supplied name;
- an expiry between 1 and 3650 days;
- an optional read-only flag;
- immediate revocation;
- created, expiry, last-use and revocation metadata in the token list.

The bearer secret is shown exactly once. Only its SHA-256 digest is stored,
so a lost token cannot be recovered and must be replaced. Tokens never widen
the owner's authority: every request re-evaluates the owner's current TM
access, project membership, project-specific role and module state. A
read-only token is a ceiling, not a role; writable tokens still cannot exceed
the owner's project permissions. Plan-scoped operations apply ACC-31
per-plan role overrides. When a project enables assigned-only visibility,
tester tokens see and can execute only their assigned entry/build/platform
units; unassigned execution units are indistinguishable from missing objects.

Administrators configure installation-wide API enablement, default expiry
and per-token rate limits in **Test Management → Administration → REST API
settings**. Disabling the API keeps token rows but makes API endpoints return
the consistent API-disabled error.

## Errors, pagination and filtering

Errors use one machine-readable shape:

```json
{
  "error": {
    "kind": "validation",
    "message": "title is required",
    "details": {}
  }
}
```

Important `kind` values include `auth`, `read_only`, `permission`,
`not_found`, `validation`, `conflict`, `read_only_project`,
`read_only_plan`, `closed_build`, `copy_invalid`, `preview_required`,
`rate_limited`, `api_disabled` and `module_disabled`.

Collection endpoints accept:

- `page` — one-based page number, default `1`;
- `per_page` — page size, default `50`, maximum `100`;
- endpoint-specific equality filters such as `status`, `state`, `plan_id`,
  `build_id`, `case_id`, `suite_id`, `specification_id` or `group_id`;
- text filter `q` where documented by the endpoint behaviour.

Collection responses contain `items` and a `pagination` object with `page`,
`per_page`, `total` and `pages`. Private-project non-members receive 404 for
object URLs and never see those objects in collections. Internal projects
remain read-only for non-members regardless of their default TM role.

## Audit trail and mandatory reasons

System-audit reading, seal writing and integrity-configuration endpoints
have the same administrator-only permission as the system audit screens.
Starting and reading integrity verification runs use the fixed
`audit.integrity.run` capability granted to administrators and Test Managers;
audit review, exception-resolution, export and project record-history endpoints
use the separate fixed-matrix capabilities documented below. Tokens never widen
the owner's authority. `GET /audit/events` returns the installation-wide trail
and supports text search `q` plus equality filters for
`event_code`, `project_id`, `outcome`, `source`, `request_id`, `object_type`,
`object_id` and `actor`, date bounds `from`/`to`, and normal pagination.
`sort` may be `actor`, `event`, `object`, `project`, `outcome`, `source`,
`request_id` or `date` with `direction=asc|desc`; the default is date
descending with the audit id as deterministic tie-breaker.
Responses expose the gap-free `sequence_no` when present, stable actor id and
snapshot display identity, canonical `event_code`, object/project correlation,
outcome/source, request/session/token identifiers, mandatory reason,
content reference/hash, untruncated detail, hash-chain `previous_hash` and
`record_hash`, and the `legacy_pre_chain` marker. `GET
/audit/events/{event_id}` returns one event with expanded old/new change
values. Legacy rows remain unchanged and are explicitly marked
`legacy_pre_chain:true`. Reading the audit trail through these endpoints is
itself audited; audit rows are read-only through every interface.

`GET /audit/integrity` returns chain-start state, the latest completed
verification report, latest seal and external-anchoring status. `GET
/audit/integrity/seals` paginates immutable seal records; `POST
/audit/integrity/seals` writes one on-demand database seal and appends the
same canonical seal to the configured external JSON-lines file anchor. `GET
/audit/integrity/verifications` paginates completed verification reports.
`POST /audit/integrity/verifications` starts a non-blocking background
verification and returns `202` with its id (`started:false` means an already
running verification id was returned); `GET
/audit/integrity/verifications/{run_id}` returns either the running in-process
state or the immutable completed report. Verification reports state
`verified` or the exact first failing sequence number and failure nature.
`POST /audit/integrity/config` accepts `{"external_file_path":"...",
"reason":"..."}`; the path must be empty or absolute, the reason is at least
10 characters, and the audited configuration change is atomic. The supported
product-managed external destination is the separate append-only file path;
object-locking or independent retention of that file is a deployment control,
and no object-storage or external-log-receiver integration is implied.

`GET /audit/catalogue` returns the fixed documented audit and operational
event catalogue, including operational severity guidance. `GET
/audit/reason-policies` returns the non-removable mandatory-reason baseline
and administrator additions. `POST /audit/reason-policies` accepts
`{"action":"add"|"remove", "event_code":"...", "reason":"..."}`; the reason
is at least 10 characters, removal applies only to administrator-added rows,
and the configuration change is audited atomically.

`POST /users/{user_id}/pseudonymise` is the administrator-only REST parity
for the browser lawful-erasure action. It accepts `{"reason":"..."}` with
at least 10 characters, pseudonymises every audit identity snapshot for the
user, deactivates the account and audits `user.pseudonymised` atomically.
Audit events and their future hash-chain content are never rewritten.

## Audit review, coverage, history and exports

Audit-review endpoints require the fixed audit-review capability held by
Administrators and Test Managers; exception resolution uses the corresponding
exception capability. `GET /audit/reviews` paginates reviews with an optional
`status` filter. `POST /audit/reviews` accepts `scope_start` and `scope_end`
ISO dates or datetimes plus optional `project_id`, `plan_id`, `build_id`,
`event_category`, `critical_only`, `critical_filters` and `comment`; invalid
object combinations are rejected rather than silently broadened. `GET
/audit/reviews/{review_id}` returns scope, counts, result and signature
state, and `GET /audit/reviews/{review_id}/entries` paginates the audit rows
in that scope in time order.

`POST /audit/reviews/{review_id}/exceptions` requires `audit_event_id` and a
non-empty `comment`, with optional `owner_username`; the audit row must be in
scope and a completed review cannot be changed. `POST
/audit/reviews/{review_id}/complete` requires `result` with one of
`reviewed_no_exceptions`, `reviewed_exceptions_noted` or
`follow_up_required`, plus the normal fresh signing proof (for a local or
directory account, write-only `signature_password`). Completion writes the
immutable `Reviewed` signature, coverage linkage and audit event atomically.
Entries generated by the signer are counted but deliberately left uncovered
for a different reviewer. `GET /audit/exceptions` paginates the register with
optional `status=open|resolved`; `POST
/audit/exceptions/{exception_id}/resolve` requires a non-empty
`resolution_comment` and fresh signing proof, then freezes the resolution.

`GET /audit/coverage` returns the uncovered-entry total, oldest uncovered row
and age, configured alarm limit, and date/project scopes that still contain
uncovered rows. `GET` and `PUT /audit/review-settings` are
administrator-only. The write accepts `procedure_reference`,
`alarm_age_days`, `critical_filters` and a mandatory `reason` of at least 10
characters; the configuration change is audited atomically.

`GET
/projects/{project_id}/records/{object_type}/{object_id}/audit-history`
is visible to project members with view rights. `object_type` is `case`,
`requirement`, `plan`, `build` or `execution` (`result` is accepted as an
execution alias). The response contains the object plus child audit rows in
time order and supports filters for `actor`, `event_code`, `outcome`,
`source`, `request_id`, `from`, `to` and `order=asc|desc`. System-level
authentication, configuration and user-management rows are not exposed by
this project-record endpoint.

`POST /audit/exports` requires the fixed audit/log export capability held by
Administrators and Test Managers. It accepts `format` (`csv`, `json` or
`pdf`), a `filters` object using the structured audit-search names and an
optional `timezone`. Small exports stream inline; large exports return `202`
with `mode:"job"` and `job_id` and use the same bounded background export
mechanism as the browser. `GET /audit/exports/{job_id}` returns job state and
`GET /audit/exports/{job_id}/download` downloads a completed unexpired file;
non-administrators can use only jobs they created. Exports beyond the hard row
cap fail loudly rather than truncating.

The JSON export is one JSON document with `export_metadata` and `rows`; the
metadata carries host system name, stable installation instance identity,
product/version, filters, generator, generation time, integrity status and row
count. CSV keeps the established spreadsheet-safe column shape. The PDF is
human-readable and repeats the same identity/filter/generation/integrity
facts in its header, with page numbers and a file hash in the
footer. Because a file cannot literally contain the hash of its own final
bytes, the printed value is the canonical SHA-256 of the deterministic PDF
with the fixed-width digest field zeroed; the footer explains that offline
verification replaces the printed 64 hex digits with zeroes in the PDF bytes
and hashes the result. The export completion audit event records the same
canonical hash.

## Operational evidence log

Operational-log event reading, seal writing, retention, legal-hold, archive
administration and external-output configuration endpoints have the same
administrator-only permission as the system operational-log screens. Starting
and reading integrity verification runs uses the fixed `audit.integrity.run`
capability held by Administrators and Test Managers; operational-log exports
use the fixed audit/log export capability held by the same two roles.
`GET /operational-log/events` returns enriched
events in reverse time order with normal pagination and supports text search
`q`, date bounds `from`/`to`, and equality filters for `severity`,
`component`, `category`, `project_id`, `execution_id`, `worker_id`,
`correlation_id` or `request_id`, `event_code` and `outcome`. Responses expose
the deterministic `event_id` (`op-<sequence>` or `op-legacy-<id>`), nullable
`sequence_no` (pre-chain legacy rows deliberately have none),
instance/product version, actor user id when known, request/correlation ids,
event code, outcome, truncation marker/full-text hash, chain hashes and complete
redacted detail payload. Operational rows are read-only through the API. The
first row of a chained category is the read-only `operational.chain_started`
event; its details JSON records the chain scope, bootstrap reason, legacy-row
count and legacy-range hash. Security-category chains are bootstrapped even
when an installation or upgrade has no historical rows, and an ordinary
category's critical-entry chain is bootstrapped before its first critical row.

`POST /operational-log/exports` accepts `format` (`csv` or `jsonl`), a
`filters` object using the same operational-event names as the event-list
endpoint (`from`/`to` are accepted as date bounds), and an optional
`timezone`. Small exports stream inline as CSV or open JSON Lines; large
exports return `202` with `mode:"job"` and `job_id`. `GET
/operational-log/exports/{job_id}` returns job state and `GET
/operational-log/exports/{job_id}/download` downloads a completed unexpired
file. Non-administrators can use only jobs they created, and exports beyond
the hard row cap fail loudly rather than truncating.

`GET /operational-log/integrity` returns the latest persisted verification
posture, latest category seals and external anchoring state without running a
potentially expensive verification synchronously. `GET
/operational-log/integrity/seals` paginates immutable per-category seals;
`POST /operational-log/integrity/seals` writes on-demand seals for every
current category chain and returns `201` (`409` when no chained records exist).
`GET /operational-log/integrity/verifications` paginates immutable completed
reports. `POST /operational-log/integrity/verifications` starts a non-blocking
verification and returns `202`; `GET
/operational-log/integrity/verifications/{run_id}` returns running in-process
state or the completed terminal report. Reports state `verified` or the exact
first failing sequence plus failure nature. Verification requires the documented
`operational.chain_started` record for each chained category, including every
security category even when otherwise empty, and does not accept an ordinary
zero-linked row as a chain head. It recomputes live or archived chain-scope
structurally unchained legacy rows against the starting record's legacy-range
hash and count; sequence- or hash-bearing rows are never legacy evidence. When
**external anchoring not configured** is reported, verification still detects
internal inconsistency but cannot prove wholesale replacement of both chain and
seal evidence; complete destruction of an ordinary-category chain before any
seal or surviving archive evidence exists is likewise indistinguishable from
that category never having seen a critical chained event. The fixed security
categories fail closed because their documented heads are required even when
otherwise empty.

`GET /operational-log/retention` returns per-category policy, effective floor,
review state, legal-hold summary, archive destination/counts and latest
archive/failure. `POST` or `PUT` on the same path accepts
`{"policies":{"system":30},"archive_path":"...","reason":"..."}`;
a category value may be a number of days or `null`/`"never"` for no automatic
removal. `audit-trail` defaults to no automatic removal but may be configured;
security operational categories enforce at least 365 days and never less than
configured finite audit-trail retention, other operational categories enforce
the product minimum of 30 days, and the mandatory reason is at least 10
characters. `POST /operational-log/retention/review`
confirms upgrade-carried settings with the same mandatory reason. `POST
/operational-log/retention/run` performs one bounded archive-first retention
pass over operational categories and the audit trail and reports
archived/removed counts or legal-hold short-circuiting.
`GET`, `POST` or `PUT /operational-log/legal-hold` reads or changes the legal
hold; writes require boolean `enabled` and a reason. `GET
/operational-log/archives` paginates verified and failed archive batches with
sequence range, exact row-id inventory, paths and SHA-256 checksums. Archives
are open JSON Lines plus manifest/checksum sidecars and are verified by
read-back before removal. Audit-trail archive rows include the immutable actor
identity snapshot and linked oversize change values so they remain readable
and hash-verifiable without the product database.

`GET /operational-log/external-output` returns structured-output health:
process write/drop counters, durable buffered count, retry state, persistent
last error and last successful delivery time/sink. Delivery is at-least-once;
receivers deduplicate on `event_id` and use `sequence_no` ordering gaps as
loss/replay detection hints.

## Server-clock monitoring

Clock-monitoring endpoints have the same administrator-only permission as
the health-page clock administration. `GET /time/status` returns the honest
state (`time not monitored` when no source is configured), canonical NTP
source, adjustable drift threshold, monitoring interval and latest check.
`POST /time/config` accepts `{"time_source":"host[:port]",
"drift_threshold_seconds":5.0, "reason":"..."}`; an empty source disables
monitoring, the threshold is bounded to 0.1–86400 seconds, and the mandatory
reason/configuration audit write is atomic. `GET /time/checks` paginates the
persisted comparisons. `POST /time/checks` performs one on-demand check and
returns `201`; with no configured source it fails honestly with
`time_not_monitored`. Check responses carry server/source UTC instants,
signed drift in seconds (positive means the source is ahead), round-trip
time, applicable threshold, status and any source error.

## Installation alarms

Alarm endpoints have the same administrator-only permission as the health-page
alarm centre. `GET /alarms` paginates current and historical alarm rows and
supports exact `state` (`active`, `acknowledged` or `resolved`) and
`condition` filters. Responses expose condition/source, state, evidence
message, raise/detection timestamps, occurrence count, acknowledgement actor,
comment and expiry, and resolution time. `POST
/alarms/{alarm_id}/acknowledge` accepts a non-empty `comment` up to 1000
characters; the state transition and immutable audit record are atomic. A
persistent condition re-raises after the configured acknowledgement period,
while acknowledged point-in-time occurrences remain resolved unless later
evidence occurs.

`GET /alarms/settings` returns the acknowledgement period, external-seal
unreachable delay, log-storage percentage threshold and unreviewed-audit age
limit. `POST` or `PUT` on the same path accepts any subset of those numeric
fields plus a mandatory `reason` of at least 10 characters; the configuration
change and audit write are atomic. `POST /alarms/evaluate` performs one
evidence-backed detection pass immediately and returns open/active plus
per-detector evaluation counts. Alarm raises write critical operational-log
entries. They are also delivered through the existing durable webhook outbox
only to enabled endpoints explicitly subscribed with the `alarm` event token;
no e-mail or new outbound channel exists.

Delete, correction, workflow-status, role/membership, module-switch,
configuration, retention, baseline-deletion and administrator-override
operations require a free-text `reason` of at least 10 characters in their
JSON body (or the documented query parameter for baseline deletion). Missing
or short reasons fail validation before the business change is attempted.


## Validation support

Validation-support endpoints have the same administrator-only permission as
**Administration → Settings → Validation**. They expose system evidence rather
than project data; private-project membership never grants access.

```text
GET  /validation/system-info
POST /validation/installation/verify
GET  /validation/installation/checks
GET  /validation/installation/checks/{check_id}
POST /validation/configuration-baselines
GET  /validation/configuration-baselines
GET  /validation/configuration-baselines/{baseline_id}
POST /validation/configuration-baselines/{baseline_id}/compare
POST /validation/configuration-baselines/compare
GET  /validation/configuration-comparisons
GET  /validation/configuration-comparisons/{comparison_id}
POST /validation/periodic-reports
GET  /validation/periodic-reports
GET  /validation/periodic-reports/{report_id}
POST /validation/periodic-reports/{report_id}/sign
GET  /validation/restore-reports
GET  /validation/restore-reports/{report_id}
GET  /validation/pack
```

`GET /validation/system-info` returns product version/build and source
revision, database type/version, schema revision, Python/runtime platform,
enabled module states and the canonical SHA-256 hash of the current
configuration baseline.

`POST /validation/installation/verify` scans every file in the build-generated
installation manifest at its installed payload-relative path, records missing
and SHA-256 mismatched files, persists the immutable result and writes the
corresponding pass/fail audit event in the same transaction. The response is
HTTP 201 with status `pass`, `fail` or `error`; `error` means the manifest is
missing, unreadable or invalid. Extra instance, log, certificate and customer
files are outside the payload manifest and are ignored deliberately.
`GET /validation/installation/checks` paginates result history; the detail
endpoint returns the complete mismatch/missing evidence lists, manifest path
and manifest SHA-256.

`POST /validation/configuration-baselines` accepts an optional `name` and
creates an immutable canonical, secret-free configuration snapshot. The list
endpoint paginates metadata. `GET /validation/configuration-baselines/{id}`
returns metadata by default; `?include_content=true` also returns the exported
JSON content needed for offline retention or later upload. Secret and
credential payload columns are never serialized. `POST
/validation/configuration-baselines/{id}/compare` compares that stored
baseline with the current configuration. `POST
/validation/configuration-baselines/compare` instead accepts
`{"baseline": <exported baseline object>, "label": "..."}` for a baseline
exported earlier or on another instance. Both comparison endpoints return HTTP
201 with every added, removed and changed scalar (`table`, row key, `field`,
baseline value and current value) and write an audited immutable comparison
record. Comparison history is paginated without the potentially large
difference arrays; detail responses include them.

`POST /validation/periodic-reports` accepts `period_start` and `period_end`
as ISO dates or datetimes and generates immutable review evidence for that
period. The content lists current users/roles and audited user-role/access
changes, configuration changes, electronic-signature counts by meaning,
audit-review coverage, audit and operational-log integrity verification
history, alarms and resolution/acknowledgement details, backup/restore events
and open exceptions. Event sections are not truncated by a hidden presentation
cap; choose a review period appropriate to the installation volume. List
responses contain metadata and hashes; detail responses include the full
content. `POST /validation/periodic-reports/{id}/sign` applies the fixed
`Reviewed` meaning over the exact report id, generation timestamp and content
hash. It uses the same fresh `signature_password` or identity-provider proof
rules as other electronic signatures, accepts optional `signature_comment`,
returns HTTP 201 with immutable signature evidence, and returns 409 when the
report is already signed.

`GET /validation/restore-reports` and the detail endpoint expose restore
evidence created atomically with each successful restore: mode, actor, restore
time, backup creation time/application version/schema revision, restored and
skipped sections, warnings, and the asynchronous post-restore integrity
verification state. `verification_status` remains `pending` until the
background chain verifier attaches its terminal result; the evidence rows are
not user-editable.

`GET /validation/pack` returns the machine-readable index of shipped
validation-pack documents plus the names of the generated event-catalogue and
test-traceability documents. The browser validation page uses the same index
to produce the downloadable zip archive.

## Electronic signatures

Project detail JSON exposes the per-action signature switches in `options`
(`opt_sign_case_approval`, `opt_sign_requirement_approval`,
`opt_sign_plan_approval`, `opt_sign_plan_completion`,
`opt_sign_build_closure`, `opt_sign_baseline_creation`,
`opt_sign_result_recording` and `opt_sign_result_correction`). Project create
payloads may establish the initial flags, but later changes use the dedicated
project settings resource: `GET
/projects/{project_id}/settings/signatures` reads the fixed action catalogue,
meanings, current state and always-signed governance actions, while `PUT` on
the same URL replaces the complete set. The write body is
`{"options":{...},"reason":"..."}`; `options` is action-keyed and must
contain exactly `case_approval`, `requirement_approval`, `plan_approval`,
`plan_completion`, `build_closure`, `baseline_creation`, `result_recording`
and `result_correction` as booleans. The same project-edit permission as the
browser settings page applies to both read and write, closed or archived
projects are read-only, and the mandatory reason is audited as a settings
change with old/new values. The generic project update endpoint rejects
signature flags rather than bypassing that audited settings path.

When a flag is enabled, the corresponding write operation requires a
write-only `signature_password` or fresh identity-provider proof and accepts
an optional `signature_comment` of up to 2000 characters. The affected
operations are test-case approval through
`POST /cases/{case_id}/transition`, requirement approval through
`PATCH /requirements/{req_id}`, plan activation/completion through
`PATCH /plans/{plan_id}`, build closure through `PATCH /builds/{build_id}`,
baseline creation, result intake and result correction.

For password and directory-authenticated accounts `signature_password` is the
current account or directory password. OIDC/SAML accounts instead need the
browser signing re-authentication flow within the same session; a bearer-only
API client cannot mint that proof and receives an authentication refusal rather
than an unsigned mutation. Refusals leave the business object unchanged, are
audited, and count toward the shared login lockout. Successful responses expose
immutable `signatures` arrays on signed case/requirement versions, plans,
builds, baselines and executions. Each entry carries the signer snapshot, UTC
signing time, fixed meaning, action, comment, exact object coordinates, content
hash and authentication method; secrets are never returned.

Plans and builds do not have independent numeric content versions. Once either
object has a signature, its signed non-lifecycle content is immutable in both
browser and REST flows: plan names, descriptions, dates, owner, adoption and
platform/entry pins cannot be edited or adopted in place, and build names,
descriptions, release/version metadata, carry-forward and active flags cannot
be changed. Lifecycle state transitions remain available because the lifecycle
state is the object's version label; copying a signed plan creates a new
unsigned draft for further editing. Signed empty plans/builds cannot be
hard-deleted (`signed_record_immutable`) because that would orphan the exact
signed object evidence. The same refusal applies to hard-deleting an archived
project that contains any electronic-signature evidence, since project cascade
deletion would otherwise remove the signed records indirectly.

When plan completion or build closure creates the project's automatic
baseline and baseline creation requires a signature, the transition is refused
unless the baseline side-effect is also authenticated before mutation. A fresh
ceremony already performed for that same transition is reused for the baseline
created atomically with it; otherwise the transition needs its own signing
credentials. The baseline signature binds the baseline metadata and snapshot
checksum.

XML result imports perform the result-recording ceremony at confirmation time,
not at staging time. The optional confirm body accepts `signature_password`
and `signature_comment`; authentication failure returns 401, leaves the staged
preview reusable and writes failed-signature evidence. One successful atomic
confirmation signs every execution row created by that import. Arktos Firn
automatic result projection cannot perform a human fresh re-authentication;
when result recording requires signatures it is refused and the result must be
published through the interactive manual-publish flow. Republication never
rewrites a signed automated execution: changed authoritative source data
creates a successor row with the same automation key and an incremented
correction counter while the original row and signature remain visible; the
successor correction is audited with the authoritative-source-change reason.

A signed execution cannot be edited or deleted. `PATCH /executions/{id}` on a
signed latest execution creates a successor correction record with the
mandatory reason while the original row and signature remain visible; `DELETE`
returns 409 with kind `signed_result_immutable`. Unsigned rows retain the
existing grace-window correction semantics.

## Object surface

The API exposes versioned JSON representations of the core TM objects:

- projects: list/create/get/update/delete, including ordinary project option flags (signature requirements use their dedicated settings resource);
- specification suites: list/create/get/update/delete;
- test cases: list/create/get/update/delete with versioned content, steps and
  version-scoped keyword sets, controlled workflow transitions, typed case
  relations, eligible newest-version deletion, and word/step-level version
  comparison;
- requirement specifications, groups and requirements: list/create/read/
  update/delete with requirement versioning rules, eligible newest-version
  deletion, and word-level version comparison;
- plans and plan entries: list/create/get/update/delete, pinned-version
  entry add/remove, newest-eligible-version indicators and preview/confirm
  version adoption;
- builds: list/create/get/update/delete;
- executions: filtered project list, detail, intake, correction and
  administrator deletion;
- reports: available report list and server-computed report JSON, including
  enabled extension-contributed report kinds;
- copy operations and copy-run history/cancellation;
- scoped reusable text templates and placeholder resolution;
- in-app object watching, watched-change feed state, automatic-watching
  preference and administrator watching retention settings;
- administrator-defined code repository connections, project bindings and
  per-version test-case script links with an optional existence check;
- administrator-defined external requirement-source connections,
  specification bindings, preview-confirm synchronization runs and per-item
  synchronization logs;
- immutable checksum-protected plan/specification baselines and baseline
  comparisons, with electronic-signature evidence where required;
- schema-validated XML exchange exports, two-phase XML imports and
  project-scoped foreign-XML mapping profiles;
- administrator extension discovery, health state, enablement, configuration
  references and fault-threshold management;
- administrator audit-trail reads, the fixed audit/operational event
  catalogue, administrator-added mandatory-reason policies and lawful-erasure
  audit identity pseudonymisation;
- administrator operational-log reads, integrity seals/verification,
  retention/review/archive administration, legal hold and structured-output
  health.

Requirement-specification JSON includes the portable-Markdown `scope` and
optional specification-level `acceptance_criteria` fields. Create and update
payloads accept both fields; they are optional and empty acceptance criteria
are valid.

Hard deletes enforce the same product invariants as the browser UI. For
example, projects must be archived and confirmed by code, executed or
planned cases are not hard-deleted, covered requirements are retired through
status instead, and execution deletion remains administrator-only. Closed or
archived projects and completed or archived plans are read-only.

Approved test cases and requirements beyond Draft are not silently rewritten:
updates follow the same immutable-version rules as the browser application,
including mandatory change notes where required. A test-case version with an
execution result or baseline membership is content-locked, as is a
requirement version pinned by a coverage link or contained in a baseline.
Changing locked content returns the next copy version rather
than modifying the executed or linked version; as in the browser application,
workflow status, keywords, attachments, custom-field values and review
comments are outside that content lock. Version delete endpoints return 409
when the version has results, is contained in a baseline, is linked or pinned
in a plan, or is not the newest version.

Case-version JSON carries `keyword_ids` and `keywords` for that exact version;
plan-entry JSON carries the pinned version's keyword set as
`pinned_keyword_ids` and `pinned_keywords`. Case create/update payloads accept
optional `keyword_ids` (id strings) or `keywords` (names) for the current or
newly copied version. Exact historical or locked versions can be retagged with
`PUT /cases/{case_id}/versions/{version_number}/keywords`, whose body is a
replacement set in either representation. Unknown keywords are validation
errors; unlike CSV import the API does not create project keywords implicitly.
Every replacement is audited with the version number.

Version comparison is read-only and available to the same viewers as the
browser pages, including read-only tokens:
`GET /cases/{case_id}/versions/compare` and
`GET /requirements/{req_id}/versions/compare`. Optional integer `from` and
`to` query parameters select version numbers and default to the previous and
current versions. Responses contain per-field added/removed/changed/unchanged
state, raw text, word-level diff token lists and safe escaped highlight HTML;
case comparisons additionally contain step rows matched by position and text
similarity as added, removed, changed or moved. The generated OpenAPI document
describes both operations and their query parameters.

Case relations are case-level, not version-level. Detailed case JSON contains
`relations` in both directions with inverse labels (`depends on`/`required by`,
`blocks`/`blocked by`, `duplicate of`/`has duplicate`, and symmetric
`related to`), the other case identifier/title/status and an obsolete marker.
`GET /cases/{case_id}/relations` lists the same rows. Create one with
`POST /cases/{case_id}/relations` using `relation_type` plus either
`related_case_id` or `related_case_identifier`; delete one with
`DELETE /cases/{case_id}/relations/{relation_id}` from either endpoint.
Writes require the Manage relations permission, reject self/cross-project/
duplicate relations and reject depends-on/blocks cycles with the chain in the
error details. `GET /projects/{project_id}/cases?relation_type=depends_on`
filters cases having either endpoint in that relation type.

Workflow status changes are explicit transitions rather than case fields:
`POST /cases/{case_id}/transition` accepts an `action` and optional
`comment`, validates the fixed WFL-01 state/actor table and the per-project
author-approval restriction, audits the transition, and revives an Obsolete
case as a new Draft version when that action is used. Transition comments
are stored as review comments on the resulting version. `PATCH /cases/{id}`
rejects attempted status changes and refers clients to the transition
endpoint. Project create/read/update payloads expose the per-project
`opt_review_required` and `opt_author_approval_disallowed` options; the
legacy installation-wide review-required setting remains an override for
upgraded installations.

Plan payloads expose `auto_adopt_newer_versions` (default `false`) for the
VER-26 approval-time adoption option. Detailed plan payloads include the
`newer_version_count` badge figure, and detailed plan-entry payloads include
`newest_eligible_version`, `newer_version_available` and
`pinned_version_obsolete` indicators. Version adoption itself is available at
`POST /plans/{plan_id}/adopt-versions` with the fixed-matrix
"Adopt newer versions in plans" permission (Admin/Test Manager). The request
accepts `dry_run` (default `true`), `scope` (`entry`, `selection`, `suite` or
`all`), optional `entry_ids` and optional `suite_id`. A dry run lists every
case, pinned version, eligible target version and comparison URL without
mutating the plan; `dry_run:false` is the explicit confirmation and applies
the selection atomically, preserving assignments and immutable execution
records. Confirmed responses include `adoption_run_id`; the corresponding
durable adoption-run record lists every changed entry, and the single audit
event for the operation references that run id rather than truncating large
entry lists. Read-only tokens may perform adoption dry runs but cannot
confirm adoption.

Report queries include inactive builds by default. Pass
`exclude_inactive=1` to filter them out; when no build is selected,
build-scoped reports use the most recently created active build.

## Text templates

`GET /templates` lists the templates visible to the token owner: global
templates, project templates in currently visible projects and the owner's
personal templates. Optional `scope` and `target_field` query parameters
narrow the list. A `project_id` query parameter selects that project as the
insertion context: project templates are limited to it while global and own
personal templates remain available. Responses use the standard pagination
shape.

`POST /templates` creates a template with `name`, `target_field`, `content`,
`scope`, `project_id` for project scope and optional `is_default`. Target
fields are the nine documented case, step, requirement, plan, build and
execution-note fields. Content is sanitised with the same rich-text source
rules as the browser UI. Global templates are administrator-managed, project
templates require the fixed project-template permission, and personal
templates are owned by their creator. At most one default exists per target
field within each global/project/personal ownership scope; setting a new
default clears the previous one without merging or overwriting another scope.

`GET /templates/{id}` reads one visible template; `PATCH` and `DELETE` mutate
only templates the token owner may manage. Scope and ownership are immutable.
Deleting or editing a template never rewrites text already inserted from it.
`GET /templates/{id}/resolve?project_id=...` returns the insertion text with
`{project_code}`, `{today}`, `{current_user}` and, when supplied for an
existing object, `{identifier}` resolved; unknown placeholders remain
unchanged. Template mutations are audited. Read-only tokens may list, read
and resolve templates but cannot create, update or delete them.

## Watching changes

Watching is personal and strictly in-app: the API never sends email or any
other outbound notification. `POST /watches` accepts `object_type` (`case`,
`requirement` or `requirement_specification`) and `object_id`, creates or
reactivates at most one watch per user/object, and returns 201 for a new or
reactivated watch and 200 when the watch already existed. `GET /watches`
lists the token owner's currently visible active watches with pagination and
an optional `object_type` filter; `GET`/`DELETE /watches/{watch_id}` read or
stop one owned watch. Objects in private projects invisible to the token
owner are indistinguishable from missing objects, and each user may watch at
most 1,000 objects.

`GET /watched-changes` returns the newest-first personal feed with pagination
and optional `object_type`, `object` (identifier/title/id text), `object_id`,
`event_type` and boolean `unread` filters. Feed event types are
`new_version`, `status_change`, `link`, `unlink`, `coverage_change`,
`review_comment`, `relation_change` and `removal`; object metadata is copied
onto entries so removals remain explainable. The feed is rechecked against
the owner's current project view rights on every request, includes entries
only while the corresponding watch is active, and never widens private-project
visibility. `GET /watched-changes/unread-count` returns the same visible
unread count shown in browser navigation. Unread entries can be marked read
with `POST /watched-changes/{entry_id}/read`, or in bulk with
`POST /watched-changes/read-all`; the bulk endpoint accepts an optional JSON
object using the same filter fields.

`GET`/`PUT /watching/preferences` read and set the token owner's off-by-default
`auto_watch` preference. When enabled, the user automatically watches objects
they create or become owner of, without reactivating a watch the user
deliberately removed. Administrator tokens can read and update the feed
retention through `GET`/`PUT /watching/settings` (`retention_days`, 1-3650,
default 90); expired rows are removed by the existing worker scheduler.
Watch, unwatch, read-state, preference and settings mutations are audited.
Read-only tokens may list watches and feed entries but cannot mutate them.

## Baselines

`GET /projects/{project_id}/baselines` lists visible immutable baselines with
optional `kind=plan|specification` filtering and normal pagination. `POST` on
the same URL creates one baseline and requires the Test Manager/administrator
baseline-creation permission. The body requires `kind` and `name`; plan
baselines also require a visible `plan_id`, while specification baselines
capture the whole project specification. When baseline creation requires a
signature, the body additionally requires `signature_password` and accepts
`signature_comment`. Responses expose metadata only: creator, timestamp,
automatic/manual provenance, storage mode, compressed payload size, SHA-256
checksum, exact-version count and immutable signature evidence. The payload
itself is not mutable or exposed as editable JSON.

`GET /baselines/{baseline_id}` reads one baseline descriptor. `DELETE` on the
same URL is administrator-only and requires a non-empty audited `reason`
(query parameter or JSON field). Automatic baselines are additionally
protected while the project's automatic-baseline option remains enabled;
disable that rule before deletion. There is deliberately no update endpoint.

`GET /projects/{project_id}/baseline-comparisons` compares two immutable
baselines of the same kind or one baseline against `current`. Required query
parameters are `left` and `right`, each a baseline id or `current`; `kind` is
`plan` or `specification` and defaults to `specification`. For plan
comparisons, `plan_id` selects the visible current-state plan when it cannot
be inferred from a selected baseline. The response contains added, removed
and changed rows for entries, exact versions, statuses, results, assignments
and coverage plus summary counts. Version-change rows include metadata that
identifies the object and endpoint versions for the normal version-comparison
API. At least one side must be immutable, the sides must differ, and plan
baselines from different plans cannot be compared.

Read-only tokens may list, read and compare baselines within their owner's
visibility but cannot create or delete them. Creation and deletion are
audited; deletion reasons are retained in the audit event.

## Code repository links

`GET /repository-connections` lists the administrator-defined reusable
repository connections (GitHub, GitLab, Bitbucket or generic Git web URLs);
`POST` creates one and `GET`/`PATCH /repository-connections/{id}` read or
update it. Connection administration requires the fixed administrator-only
connection permission regardless of token writability. Connections may
reuse an existing Arktos Firn repository binding through `firn_binding_id`;
credentials are referenced through the credential store by name and are
never returned in API JSON. `POST /repository-connections/{id}/test` runs
the bounded connectivity test with the ITG-06 credential, TLS-verification,
timeout and private-target-refusal rules.

`GET /projects/{project_id}/repository-connections` lists the connections
bound to a project; `POST` binds a connection (`connection_id`) and
`DELETE /projects/{project_id}/repository-connections/{binding_id}`
unbinds it. Binding and unbinding require the Test Manager/administrator
binding permission and never delete already-created versioned script links;
inactive connections cannot be newly bound.

Script links belong to exact case versions. Case-version JSON carries a
`script_links` array with connection, path, ref type (`branch`, `tag` or
`commit`), ref value, computed repository file `url`, optional Firn
object-link provenance and the cached existence-check state.
`GET /cases/{case_id}/versions/{version_number}/script-links` lists one
version's links, `POST` on the same URL adds one link, `PUT` atomically
replaces the whole set from a `script_links` array, and `DELETE` on
`.../script-links/{link_id}` removes one link. Writes validate the bound
connection, normalized safe relative paths and ref syntax and reject exact
duplicates. Like other locked content, writing through any of these
endpoints on an executed or otherwise locked version copies the case to the
next version instead of mutating history: the write then requires a
`change_note` and the response carries `copied_to_version`. Case
create/update payloads also accept a `script_links` array in the same
representation. `POST .../script-links/{link_id}/check` runs the optional
bounded existence check, caches its state and returns the updated link.
Read-only tokens may list and read script links and run no mutations.

## External requirement sources

`GET /requirement-source-connections` lists the administrator-defined
reusable requirement-source connections; `POST` creates one and
`GET`/`PATCH /requirement-source-connections/{id}` read or update it.
Connection administration requires the fixed administrator-only connection
permission regardless of token writability. Supported source types are
Jira, GitHub Issues, GitLab Issues, Redmine and generic HTTP/JSON.
Connections store only credential-store reference names, never secret
material. Generic sources use an administrator-supplied
list URL template and JSON field mapping. `POST
/requirement-source-connections/{id}/test` runs the bounded connectivity
check with the ITG-06 credential resolution, TLS-verification, timeout and
private-target-refusal rules.

`GET /projects/{project_id}/requirement-specifications/{specification_id}/requirement-sources`
lists the source bindings for one requirement specification; `POST` on the
same URL creates one from `connection_id`, a source `query`, optional
`field_mapping_json`, `active` and `schedule_interval_minutes`. `PATCH
/projects/{project_id}/requirement-source-bindings/{binding_id}` updates the
connection, query, mapping, active flag, unattended mode or schedule.
Binding operations require the Test Manager/administrator binding
permission. Changing the binding connection, query or mapping — or a
remote-result-defining connection field such as type, base URL, credential
reference, list template or connection mapping — makes preview mandatory
again, disables unattended mode and invalidates not-yet-confirmed previews
for that source shape.

`POST /projects/{project_id}/requirement-source-bindings/{binding_id}/sync`
starts an on-demand one-way synchronization and returns the run with
per-item outcomes. A source result at the 500-item safety ceiling fails the
run instead of treating a truncated page as complete; narrow the query.
While preview is required, the response is a preview run
(HTTP 202) and nothing is imported yet. `GET
/projects/{project_id}/requirement-source-runs` lists run logs and `GET
/projects/{project_id}/requirement-source-runs/{run_id}` reads one run,
including item outcome (`create`, `change`, `obsolete`, `unchanged` or
`error`), external identifier/URL, changed fields and message. `POST
/projects/{project_id}/requirement-source-runs/{run_id}/confirm`
atomically applies a non-stale preview; its optional `unattended` boolean
records the explicit choice to allow later automatic application. Bindings
in unattended mode apply successful on-demand and scheduled runs without a
further confirmation step.

Applying a run creates or updates requirement versions in the bound
specification, marks remotely closed requirements Obsolete and never deletes
missing or closed source items. Detailed requirement JSON exposes an
`external_source` object with binding, connection, external identifier,
back-link and last-run metadata. Local edits of mastered content fields,
moves out of the bound specification, hard deletion and version deletion
return the `source_mastered` conflict. Scheduled synchronization is
performed by the existing worker using the binding interval, bounded
batching and failure backoff.
Read-only tokens may read connection, binding and run state within their
owner's existing permissions but cannot mutate or confirm synchronization.

## XML exchange

The XML exchange surface is additive to the existing JSON and CSV exchange.
It requires the fixed-matrix **XML import and export** capability
(Administrator or Test Manager). Read-only tokens may download exports, read
the schema and inspect saved profiles or import sessions, but cannot create
or mutate profiles, stage imports or confirm them. Closed/archived projects
remain read-only.

`GET /projects/{project_id}/xml-export` returns one base64-encoded export
payload with filename, media type, byte size and SHA-256 digest. Query
parameters:

- `kind`: `project` (default), `specification`, `requirements`, `plans` or
  `results`;
- `attachments`: `embedded` (default), `archive` or `none`.

Embedded attachments produce an XML document with base64 payload elements.
Archive mode produces a zip containing `exchange.xml` plus files under
`attachments/`; the XML references those archive members and carries size
and SHA-256 metadata. `none` omits attachment payload references. Exported
documents include suites/cases with versions, steps, per-version keywords,
custom fields, requirement links, case relations, script links and
attachments; requirement specifications with scope, acceptance criteria,
specification attachments, groups, versions and links; plans with pinned
entries, platforms, builds, assignments and milestones; and execution results
depending on the selected kind.

`GET /xml-exchange/schema` returns the published versioned XSD as a JSON
string. Every XML root carries `version="1"`; imports are validated against
the schema and validation errors report line and element where the parser
provides them. Parsing rejects document type definitions, external entities,
entity expansion, over-large documents, excessive nesting depth, excessive
element counts and unsafe zip members.

Imports are explicitly two-phase and atomic per run:

```text
POST /projects/{project_id}/xml-imports
POST /xml-imports/{session_id}/confirm
GET  /xml-imports/{session_id}
```

The create body is:

```json
{
  "filename": "exchange.xml",
  "content_base64": "base64 XML or zip bytes",
  "policy": "rename",
  "unmatched_policy": "report",
  "mapping_profile_id": null
}
```

`policy` is `skip`, `create-new-version` or `rename`. Staging only validates
and previews; it does not mutate project content. The response is a session
with a two-hour expiry, computed per-object preview rows and the detected
format. Confirming a live preview applies the whole import in one
transaction. The optional confirmation JSON body may carry
`signature_password` and `signature_comment`; result-bearing imports require
those fresh credentials when the project's result-recording signature option
is enabled. A signing refusal does not consume or fail the preview, so the
caller can retry with correct credentials. On failure no partial project
objects remain. Attachment bytes
written before an import-time validation or storage error are removed on a
best-effort basis; object storage cannot participate in the database
transaction, so bytes orphaned by an abrupt post-write database failure can
remain as unmatched candidates in the storage integrity report. The session
is marked `failed` with the reason. Terminal sessions cannot be confirmed
again. The final report lists created, changed, reused, skipped, warning
and unmatched rows with source and regenerated target identifiers.

Result rows are matched by case identifier plus plan, build and optional
platform names. Their source `executed_at` timestamp is preserved and their
origin is `import`; unmatched rows are either skipped or reported according
to `unmatched_policy` (`skip` or `report`). Imported attachments pass the
normal type/size validation and are written to the project's active storage
destination. Identifiers are always regenerated by the target project and
consistently remapped through relations, links, pinned versions and results.

XML exchange is project-content exchange, not a whole-installation backup.
Users, repository connections, global custom-field definitions and Arktos
Firn discovered inventory are installation-level reference data. Missing
users drop affected assignments with warnings; missing or inactive
repository connections drop affected script links with warnings. Script
links otherwise carry their repository/path/ref content. An exported
`automation-item` reference is installation-local: the current importer
does not recreate the link-layer object row, imports the repository/path/ref
portion, and reports a warning. Result imports are additive history rather
than idempotent upserts; importing the same results document twice creates
a second set of immutable execution records.

Foreign XML from other tools can be transformed through project-scoped
mapping profiles:

```text
POST   /projects/{project_id}/xml-mapping-profiles
GET    /projects/{project_id}/xml-mapping-profiles
GET    /xml-mapping-profiles/{profile_id}
PATCH  /xml-mapping-profiles/{profile_id}
DELETE /xml-mapping-profiles/{profile_id}
```

A profile has `name`, `target_type` (`cases`, `requirements` or `results`),
`item_element`, `mapping_json` and optional `description`. `item_element` is
the repeated foreign item and mapping values are deliberately restricted
element/attribute paths such as `title`, `meta/@id` or `steps`; arbitrary
XPath expressions are never executed. Required mappings are `title` for
cases and requirements and `case_identifier`, `plan` and `build` for
results. Pass the profile id while staging an import to transform the
foreign document into the canonical schema before validation and preview.

## Stable external result-intake contract

Automation tools and third-party runners submit manual or external results
with:

```text
POST /tm/api/v1/plans/{plan_id}/executions
Content-Type: application/json
Authorization: Bearer tmak_...
```

Required fields:

```json
{
  "case_id": "case object id",
  "build_id": "build object id",
  "status": "passed"
}
```

Optional fields:

```json
{
  "platform_id": "platform object id, must belong to the plan",
  "inventory_item_id": "active inventory item object id",
  "origin": "manual or automated (default manual)",
  "executed_at": "ISO-8601 timestamp",
  "duration_seconds": 42,
  "notes": "runner/output summary",
  "steps": [
    {"position": 0, "status": "passed", "actual": "step output"}
  ]
}
```

`status` and step statuses are `passed`, `failed`, `blocked` or `skipped`.
The case must be an active pinned entry in the plan and the build must be
open. Inventory and platform references are validated against the project,
plan and enabled feature switches. When result recording requires a signature,
include `signature_password` and optionally `signature_comment` as described in
the electronic-signature section; the response then includes the bound
signature evidence.

When the project option `opt_enforce_dependencies` is enabled, result intake
is blocked with `dependency_blocked` while any direct depends-on case is not
Passed in the same build and platform. The error details name the blocking
cases and current results. Admin/Test Manager token owners may set
`dependency_override` to `true` with a mandatory
`dependency_override_comment`; the override is audited. Project create/read/
update payloads expose the enforcement option with the other project flags.

Every successful call appends one immutable execution record. Re-execution
does not overwrite history; the product's latest-result and precedence rules
calculate the effective result. Execution responses expose the source
`executed_at` timestamp, the immutable system ingestion time `recorded_at`
and a strictly increasing `sequence`. Result ordering is recorded time then
sequence everywhere; corrections increment the correction counter without
moving the record. Imported or intake results keep their source
`executed_at` value but never jump ahead of records ingested later.
`PATCH /executions/{id}` is not general editing: it is the audited EXE-08
correction path and is limited to the latest execution, the owning executor
inside the correction grace period or users with correction rights for
others. Administrator-only deletion is audited with the deleted row's
before-state. Report responses carry a `result_definition` label naming the
shared counting definition used by that report.

## Copying with mandatory dry run

Delta CPY-13 exposes the same copy engine used by the browser wizard:

```text
POST /tm/api/v1/projects/{source_project_id}/copy
```

Request shape:

```json
{
  "kind": "specification",
  "dry_run": true,
  "selection": {
    "suite_ids": [],
    "case_ids": []
  },
  "options": {
    "target_project_id": "target project id"
  }
}
```

`kind` is one of:

- `specification` — `selection.suite_ids` and/or `selection.case_ids`;
- `requirements` — `selection.specification_ids`, `selection.group_ids`
  and/or `selection.requirement_ids`;
- `plan` — `selection.plan_id`.

Copy options are the engine options documented in the generated OpenAPI and
copy UI, including target containers, origin retention, version/status mode,
attachment and keyword handling, custom-field enablement, already-copied and
name-conflict policy, invalid-object policy, optional project-template copying
(`copy_templates`) and plan-copy content options. Copied project templates reuse
same-named target templates and never overwrite an existing target default.

A dry run never changes source or target data. It returns the calculated
copy tree, per-object `copied`/`reused`/`skipped`/`dropped` outcomes,
dependency notes, counts and validation errors. When the plan is valid it
also returns a stateless `confirm_token`:

```json
{
  "dry_run": true,
  "preview": {
    "valid": true,
    "confirm_token": "...",
    "counts": {},
    "case_items": []
  }
}
```

To execute, repeat the identical kind, source, target, selection and options
with `dry_run:false` and the returned token. The token is an HMAC over the
exact request payload, so clients cannot skip the preview or alter the
operation after previewing it. Large confirmed operations are queued for the
same worker as browser copies and return HTTP 202 with a queued copy run;
smaller operations execute atomically and return HTTP 201 with the completed
copy run. Atomic failure creates no partial target objects.

Copy reports are available at `GET /copy-runs` and
`GET /copy-runs/{id}`. Queued or running operations can be cancelled with
`POST /copy-runs/{id}/cancel` by the creator or a target-project manager.
Cancellation of a running worker is rollback-before-commit, preserving the
no-partial-result invariant.

Read-only tokens may perform copy dry runs but cannot confirm copies.

## Extension management

Delta PLG exposes administrator-only management of server-installed Python
extension packages. The API never uploads, downloads or installs extension
code; installation remains a server package-management operation.

```text
GET /tm/api/v1/extensions
GET /tm/api/v1/extensions/{key}
POST /tm/api/v1/extensions/{key}/state
PUT /tm/api/v1/extensions/{key}/configuration
GET /tm/api/v1/extension-management/failure-threshold
PUT /tm/api/v1/extension-management/failure-threshold
```

List/detail responses include the package/distribution identity, version,
author, compatible-version expression, requested capabilities, unsigned or
unverified-signature label, installed/enabled state, incompatibility reason,
failure count and last safe error summary. Detail responses also include the
declared settings schema and current non-secret configuration values.

`POST /extensions/{key}/state` takes `{"enabled": true|false}` and applies
without a server restart. Enabling an incompatible extension returns HTTP 409
with the refusal reason. `PUT /extensions/{key}/configuration` takes a
`values` object for declared setting keys. `secret_ref` settings contain only
the name of an existing credentials-store reference; plaintext secrets are
never accepted or returned. Unknown setting keys are validation errors.
Configuration and state transitions are audited.

The failure threshold is an integer from 1 to 20 (default 3). Consecutive
extension invocation faults are logged and surfaced in the extension entry;
at the threshold the extension is automatically disabled and a system audit
event is recorded. Core object pages, reports and import/export operations
continue without the failed contribution.

Enabled extension report kinds appear in the report list and are computed by
the normal report endpoint. Extension import/export formats, issue tracker
types and requirement source types similarly appear only while their package
is enabled and compatible.

## Module and feature switches

When the entire Test Management module is switched off, `/tm/api/v1` answers
HTTP 403 with `error.kind = "module_disabled"`; no TM data is exposed. When
a per-project feature such as requirements, inventory or link reporting is
off, affected object endpoints and report kinds behave as though the feature
does not exist (normally 404) while stored data remains intact. This is the
API equivalent of the browser OFF-02/STA-02 behaviour.
