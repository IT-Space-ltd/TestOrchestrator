# External logging — vendor-neutral collector integration

Arktos Cryosphere produces structured events for both log categories:

```
Structured application events
    ├── Local storage + Admin pages (authoritative)
    ├── CSV export          (Admin → Audit Trail / Operational Logs)
    └── Optional JSON output (NDJSON file / stdout)
            → Customer-managed collector → customer's log server
```

The database remains the **authoritative** store. JSON output is an
opt-in copy; a sink failure is counted, persisted in the bounded
store-and-forward retry buffer and stdlib-logged, never raised into `emit()`
and never allowed
to weaken audit persistence or test dispatch.

## 1. Event schema — `to.log.event/1.0`

One line = one event = one JSON object (`logschema.py`).

| Field | Meaning |
|---|---|
| `schema_version` | `to.log.event/1.0`. Additive fields may appear in patch releases — ignore unknown keys. Removing/retyping a field bumps the version. |
| `event_id` | Unique per event. Chained database rows use `audit-<sequence>`/`op-<sequence>`; pre-chain rows use `audit-legacy-<id>`/`op-legacy-<id>`. Preserved end-to-end — **deduplicate on this**. |
| `timestamp_utc` | Event time, ISO-8601, explicit `Z`. |
| `sequence_no` | Stable database sequence number for post-upgrade rows, when one exists. Receivers can use per-type ordering gaps as loss/replay detection hints; legacy pre-chain rows deliberately have no sequence number. |
| `timestamp_local`, `timezone` | Additive export convenience fields: compact local time with numeric offset plus the requester's selected zone name. Canonical filtering/parsing remains `timestamp_utc`. |
| `log_type` | `audit` \| `operational` — always distinguishable. |
| `severity` | `debug` `info` `warning` `error` `critical` (audit = `info`). |
| `category` | Category within the type's vocabulary (operational: system/dispatch/execution/report/worker/auth/config/storage/audit-system; audit: `audit`). |
| `event_name` | Fixed catalogue event code (audit rows and enriched operational rows) or `""` for unmodelled compatibility events. |
| `message` | Human summary — redacted before persistence. |
| `outcome` | `success`/`failed`/`denied`/`""` — blank when not modelled. |
| `component` | Emitting component (portal, scheduler, dispatch, …). |
| `host`, `instance`, `revision` | Hostname, instance-dir name, deployed git head / build stamp. |
| `actor_id`, `actor_name` | Accountable actor when the source row has one. |
| `project_id`, `execution_id`, `parent_execution_id`, `unit_id`, `attempt_id`, `target_id`, `buildbot_id`, `request_id` | Correlation identifiers — emitted only when present; never invented. |
| `trace_id`, `span_id` | Optional — only when a caller already holds tracing context. |
| `details` | Structured object. Secret-keyed values are redacted. Request bodies and execution environments are **not** included. |

The shape is straightforward to map to OpenTelemetry (timestamp,
severity, attributes, trace/span). It is **not** OTLP — do not feed it
to an OTLP parser.

Operational hash chains begin with the fixed catalogue event
`operational.chain_started`. That event is chain evidence, not an error or
operator action: it precedes the first chained row in the authentication,
configuration, storage and audit-system categories, and the first
critical-severity chained row in any other operational category. Its raw
details JSON records the chain scope, bootstrap reason, legacy-row count and
legacy-range hash. Those values are load-bearing evidence: operational-chain
verification requires this documented starting record rather than an ordinary
zero-linked row. Each authentication, configuration, storage and audit-system
chain must have its documented head even when the category is otherwise empty;
archive evidence can supply that head after legitimate archive-first removal.
Verification recomputes every chain-scope structurally unchained pre-chain row,
whether still live or already archived, against the starting record's count and
legacy-range hash. Rows carrying a sequence number or chain-hash metadata are
never eligible as unchained legacy evidence. Forward the starting record like
any other event and deduplicate it by `event_id`; legacy rows before the chain
remain explicitly marked pre-chain.

Two integrity limits are deliberate and must remain visible to operators. If
**external anchoring not configured** is shown, database-only verification still
detects internal inconsistency but cannot prove a wholesale replacement of both
chain and seal evidence. Also, complete destruction of an ordinary-category
chain before any seal or surviving archive evidence exists is indistinguishable
from that category never having seen a critical chained event; the four fixed
security categories do not have this gap because verification requires their
documented heads even when they are otherwise empty. Configure the external
seal anchor and write periodic seals when wholesale-replacement or total-loss
detection is required.

## 2. Optional JSON output

Disabled until configured. Enable via Admin-managed settings or env:

| Setting | Env | Default | Meaning |
|---|---|---|---|
| `logs_json_enabled` | `TO_LOGS_JSON_ENABLED` | off | Write NDJSON to a rotating file. |
| `logs_json_dir` | `TO_LOGS_JSON_DIR` | `<instance>/logs` | Output directory. |
| `logs_json_max_bytes` | — | 10 MiB | Rotate `events.jsonl` past this. |
| `logs_json_max_files` | — | 5 | Rotated files kept (disk bound). |
| `logs_json_buffer_max_events` | — | 10000 | Maximum undelivered events retained in the retry buffer. |
| `logs_stdout_enabled` | `TO_LOGS_STDOUT_ENABLED` | off | Also write each line to stdout (container/systemd collection). |

- Active file: `events.jsonl`; rotated:
  `events-<UTCts>-<ns>-<pid>-<seq>.jsonl` (nanosecond + sequence suffix
  — two rotations inside one second cannot collide and clobber a file).
- **Multi-process**: each line is one O_APPEND write — atomic across
  processes. Concurrent rotation may yield one extra rotated file —
  bounded by `max_files`.
- **Per-file bound**: a file rotates once it reaches `max_bytes`; a
  single event larger than the cap is still written whole, so a file
  may exceed `max_bytes` by at most one record.
- **Store-and-forward/health**: an ordinary sink failure stores the complete
  NDJSON payload in the database-backed retry buffer with exponential backoff;
  the worker retries it and removes it only after delivery. Once buffered,
  retry after sink recovery is at-least-once because a sink may have partially
  written before failing — consumers deduplicate on `event_id`.
  `log_output.status()` reports the current buffered count and configured
  buffer limit, process counters (`written`/`forwarded`/`dropped`/
  `overflow_dropped`/`rotated`), the durable last-success time/sink and the
  persistent last error. The health page shows buffer count, last success and
  delivery errors. The retry buffer is capped to prevent a prolonged outage
  from exhausting database storage. Once full, the newest external-copy events
  are dropped and counted separately as `overflow_dropped`; the authoritative
  database rows remain intact. Failure of the durable buffer itself is also
  counted as `dropped`. Delivery failures go to the stdlib logger — never
  through `emit()`, which is what prevents recursive logging-failure loops.
- **Delivery guarantees — precisely**: best-effort, with at-least-once retry
  while retry-buffer capacity remains. Sink write failures are buffered and
  retried up to the configured retry-buffer cap; duplicates are possible
  after partial sink writes or collector checkpoint loss, so downstream
  consumers must deduplicate on `event_id`. A file rotated/deleted before the
  collector read it is still not detectable downstream by itself; bound
  rotation generously and use `sequence_no` ordering plus the authoritative
  database/archive recovery path.
  Our example config does not add a dedup stage.
- **Raw framework stdout/stderr is not forwarded** here. Execution
  output stays in the run's evidence download; enabling `logs_stdout_*`
  forwards only the structured schema events. Forwarding raw test
  output is a separate future opt-in — it carries volume and
  sensitivity risks (tests print secrets) and is off by design.

## 3. Reference collector

`deploy/otel-collector.example.yaml` — file_log receiver → JSON parse →
timestamp/severity mapping → batch → your exporter. Requires
opentelemetry-collector-contrib.

**Verified against the real distribution (otelcol-contrib v0.165.0)** —
the shipped config, unmodified except test paths: `timestamp_utc` parsed
to the record timestamp, `severity` mapped (`warning`→`Warn(13)`,
`info`→`Info(9)`), and `event_id` + all correlation fields preserved as
log attributes. Restart/checkpoint behavior, measured:

- Events appended to a file the receiver already tracks are recovered
  from the file_storage checkpoint after a collector restart.
- A **new** file created while the collector is down starts at `end` —
  content already in it is skipped (that's the documented
  "rotated-before-read is lost" gap; the DB is the recovery path).
- Live appends to a discovered file are picked up continuously.
- The config provides **no deduplication** — downstream consumers
  deduplicate on `event_id`. (The unit-suite "test collector" fixture
  verifies our producer contract; it does not stand in for these
  real-collector results.)

The collector needs **read-only** access to the output directory.
Permissions on the log server itself are administered there —
Arktos Cryosphere project membership does **not** propagate to external
systems.

## 4. CSV export

Admin → Audit Trail / Admin → Operational Logs → **Export CSV** exports
**all records matching the current filters** (time range, search,
category, severity, actor, project, execution, correlation — as
applicable), not just the rendered page. Scope + matching count are
shown on the page; large exports run as background jobs whose status
page shows filters, cutoff, row count, and expiry.

- Fixed `cutoff_utc` captured at request time — rows arriving
  mid-export are excluded; ordering is `occurred_at DESC, id DESC`.
- UTF-8 (BOM) CSV with headers; timestamps explicit UTC. Commas,
  quotes, Unicode and multiline values are quoted; cells beginning
  `= + - @ <tab> <CR>` are additionally `'`‑prefixed — spreadsheet
  formula injection protection beyond ordinary quoting.
- Limits: `logs_export_inline_max` (10 000) streams inline; above that
  a background job writes a `0600` file under `<instance>/log-exports`,
  downloadable for `logs_export_ttl_minutes` (60 min) by an
  Administrator (role re-checked at download). Above
  `logs_export_max_rows` (250 000) the request is **refused** — narrow
  the filters; exports never silently truncate.
- File protection: the `0600` mode is the Linux mechanism, verified by
  test. On Windows the export directory sits under the instance dir,
  which is protected by the service-account ACL the installer applies —
  the Windows W-matrix check verifies export-file ACLs on the real host
  (the Linux `0600` test is not counted as Windows evidence).
- Every request, completion/failure and download is audited with
  filters, count, actor and export id — not exported contents.

Columns: `event_id, timestamp_utc, log_type, severity, category,
event_name, actor_id, actor_name, project_id, execution_id,
parent_execution_id, unit_id, attempt_id, target_id, request_id,
outcome, message, details_json, timestamp_local, timezone` — adjusted by
category (fields a log type does not model are empty). `timestamp_local`
is the compact local rendering with numeric offset and `timezone` is the
requester's selected zone name. They remain trailing additive convenience
columns so the established positional schema stays stable while every row
carries both the canonical UTC instant and its requester-local
representation.

## 5. Security & privacy

- Secrets are redacted **before persistence** (`logs.redact`), so local
  rows, CSV and JSON all share the same redaction: passwords, tokens,
  API keys, private/signing/licence keys, client secrets, credentials,
  authorization/cookie/bearer values — including quoted/JSON-embedded
  keys and `Bearer <token>` free text. `details` objects are redacted by
  key recursively.
- **Limit**: redaction is pattern-based. It covers the key names and
  shapes listed above; a secret stored under an unrecognized key name,
  or in a format the patterns do not recognize, is not guaranteed to be
  caught. Do not log credential values at all where avoidable —
  redaction is a safety net, not a substitute.
- Personal data: audit rows carry `actor_name`; operational rows carry
  project/execution identifiers and, when known, the actor user id.
  Operational-log retention is configured per category. New installations
  default to 365 days; authentication, configuration, storage and audit-system
  categories cannot be lowered below 365 days and cannot be shorter than
  configured finite audit-trail retention. The audit trail itself defaults to
  no automatic removal but can be given a finite retention by an administrator.
  Removal is archive-first for operational rows and audit rows alike: rows are
  written to the configured open JSON-lines archive with a manifest and SHA-256
  checksums, verified by reading the archive back, and only then deleted through
  the database-mediated archive-permit path; an administrator legal hold blocks
  all removal. The former `logs_max_rows` count-based hard cap is intentionally
  retired rather than carried forward: count-based deletion could not satisfy
  archive-first, per-category evidence retention. Exported CSVs expire per
  `logs_export_ttl_minutes`; forwarded copies follow the customer's
  log-server retention, administered separately.
- Global Audit Trail / Operational Logs views and exports are
  Administrator-only; backend queries, export creation, job status and
  downloads are all authorized. An export never exposes more than its
  authorized source query. Role revocation prevents subsequent export
  access (including downloads of previously created jobs).
