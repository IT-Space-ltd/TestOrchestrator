# Release plan — 2.8.0: the four main items

Restructured 2026-11-30 per owner direction. The four main items of 2.8.0
are, in delivery order: **(R) the Test Reporting menu**, **(S) SSO and
auth**, **(U) the unified Test Tab including collections**, and **(I) CI
ingestion** — with CI running in parallel after R and S. Nothing outside
these four is added without owner approval. Precedence before everything:
the 2.7.0 baseline matrix reproduction and the downgrade guard
(evidence-integrity items, not features).

## 0. Branches, freeze, evidence discipline

Feature branches: `feature/sso-oidc`, `feature/sso-saml`, `feature/sso-ldap`,
`feature/collections`, `feature/universal-test-tab` (when started),
`feature/ci-ingestion` (when started). Mainline `feature/2.8.0-backlog`
carries Reporting and shared evidence. Every merge: alembic merge-head
revision + upgrade test on a real-shape 2.7.0 database + full serial
SQLite suite green. Evidence: rehearsal already done (ledgered); full
evidence repeated on the release candidate including tests/e2e-ui on a
fresh install with host_seed.py — every failure with a proven cause.

## 1. Item R — Test Reporting menu (nearest to done)

Implemented on the mainline (see CHANGELOG): five starter report slices
with filters/CSV, saved private filter sets, run rollups for trends,
custom report builder, PDF/DOCX/XLSX export with pinned deps, scheduled
reports with retention pruning and render-browser hardening.

Remaining slices:
- **R1: evidence closure** — verify every report type's browser tests
  exist and pass on the RC head; close any acceptance gaps found.
- **R2: performance evidence** — rollups validated against a
  large-shape seeded database (the 5000-row disclosure honesty check).
- **R3: documentation** — user manual sections verified against the
  shipped UI (screenshots current).

Dependencies: none. Effort: small — the code exists; this is proof work.
**Done definition:** report browser-test files green in the serial
suite; export round-trips (PDF/DOCX/XLSX) verified byte-nonempty with
correct MIME on the installed evidence instance; retention pruning
tested incl. the cap-pause path; no open correctness findings in the
ledger.

## 2. Item S — SSO and auth

Done so far (on branches, tests green): OIDC providers schema + flow core
(11), authlib integration with discovery/PKCE/JWKS (8), break-glass guard
(4), account linking/provisioning with takeover-negatives (5), login
routes (7); SAML validation module with 16 negative tests; ldap3 pinned.

Remaining slices:
- **S1-complete: group/role mapping with mandatory preview; lockout
  integration tests; admin UI for provider management.**
- **S2: Entra ID + Google presets** — configuration, not code.
- **S3: LDAP** — ldap3 pinned, license owner-confirmed; LDAPS/StartTLS
  only, objectGUID/entryUUID linkage, RFC 4515 escaping.
- **S4: SAML integration** — the validation module exists; remaining:
  SP metadata generation, IdP config UI, login flow wiring, the
  SLO/attribute-mapping decisions.
- **S5: hardening + acceptance** — stand-in matrix (Keycloak, OpenLDAP)
  on the VM labelled "stand-in, not live-provider accepted"; the
  tool-based layered security review (below) covering all SSO code.

Dependencies: S3 unblocked (ldap3 confirmed); S4 unblocked (signxml
chosen). Effort: S1-completion + S4 are the large remainder; S2 small;
S3/S5 medium. Cut-if-slips: S2 presets, S5 matrix breadth — never
negative tests.
**Done definition:** per-provider negative-test suites green; mapping
preview mandatory-path browser test; break-glass + lockout integration
tests pass; stand-in login demonstrated end-to-end on the VM for OIDC
and LDAP at minimum; layered security review report ledgered with
residual risk; upgrade test proving local-account coexistence.

## 3. Item U — unified Test Tab including collections

Done so far: collections schema foundation (5) + C1 service layer (10)
on `feature/collections`; UTT owner decisions recorded (U1a–U4a).

Remaining slices:
- **U1 (C1-complete): collection picker/UI wiring; run fan-out via
  unit-run machinery; ordering via parent collector tick.**
- **U2 (C2/C3): parallel mode + capacity warning; collections as
  schedule targets with overlap policy.**
- **U3 (C4): suite generalization — `suites.framework` backfill with
  ISS-025-pattern resolution-identity proof; item_id CHECK constraints.**
- **U4 (C5): plan polymorphism + real parallelism semantics with the
  A3 migration backfill.**
- **U5 (tab): tree view consuming the decisions — suite/collection run
  actions only (U1a), single payload (U4a) with a large-repo measurement
  as an acceptance item, product collections badged alongside .tsc (U2a),
  no ad-hoc multi-select (U3a).**

Dependencies: U5 tree consumes U3's framework-neutral references for
full value; U1 independently useful. Effort: U1 small-medium, U3/U4
medium (migration proofs are the cost), U5 medium. Cut-if-slips: U4
parallelism enforcement — never migration correctness proofs.
**Done definition:** collection CRUD + fan-out browser tests green;
sequential ordering proven by execution timestamps in test; migration
proof tests (backfill identity, CHECK rejection) pass on real-shape db
copies; tab tree browser test incl. keyboard/screen-reader semantics at
the existing admin standard; large-repo payload measurement ledgered.

## 4. Item I — CI ingestion (eight systems, owner-expanded 2026-11-30)

Scope: Jenkins, Azure DevOps, GitHub Actions, GitLab CI, CircleCI,
TeamCity, Bitbucket Pipelines, Harness. Design detail in
`docs/ci-ingestion-design.md` — one CI-neutral push endpoint plus an
official cross-platform ingestion client that auto-detects the CI from
environment variables and fills provenance. **Order: Jenkins first,
then Azure DevOps, then the remaining six.**

Slices:
- **I1: endpoint + client core** — ingest endpoint with `ingest` token
  scope, provenance_json schema, CI identity tuple (system, job, build,
  attempt), JUnit artifact parsing, status-only push, D8 bounds
  (HTTPS-only, archive-bomb limits, member/nesting caps, per-token rate
  limit), 14-day token expiry warning, ingestion log in System health.
  The client: single binary/python zipapp, zero deps, auto-detection.
- **I2: Jenkins** — tested snippet, env-var mapping table, failed-build
  handling (step must still run — post/always semantics), status-only
  push; real pipeline evidence on a VM Jenkins.
- **I3: Azure DevOps** — same deliverables; Runs-API-shaped payloads
  accepted alongside JUnit.
- **I4–I9: GitHub Actions, GitLab CI, CircleCI, TeamCity, Bitbucket,
  Harness** — same deliverables each; real pipelines where the CI can
  run on a VM (Jenkins, GitLab Runner); everything else labelled
  "stand-in, not live accepted".

Dependencies: none outside the repo; reuses api_tokens + the import
dedup/confirm contract. Effort: I1 medium-large (endpoint + client),
I2/I3 medium each (first-of-kind deliverable shape), I4–I9 small each
once the pattern exists — total track is the largest of the four.
Cut-if-slips: I6–I9 (TeamCity/Bitbucket/Harness/CircleCI snippets ship
as documented-but-stand-in) — never the D8 bounds or the Jenkins/ADO
live evidence.
**Done definition:** fixture-based mapping tests per CI green; Jenkins
live-pipeline ingestion demonstrated on the VM with a failing-before-
publication build visible in the ingestion log; D8 bounds tests green
(oversize, bomb, nesting, rate); client auto-detection tested per CI
env-var fixture; snippets copy-paste-verified; security review coverage
of endpoint + client ledgered.

## 4b. Item P — PostgreSQL support (fifth main item, owner 2026-11-30)

Status: **design for owner approval — nothing built.** The audit foundation
exists (`docs/postgresql-migration-audit.md`, findings 1–4 already fixed
dependency-free: JSON extraction, lock handling, URI parsing, timezone
binds). PG verification docs exist for two experimental heads. Everything
below is the design those findings imply.

### P1. Posture: optional backend, SQLite stays the default

SQLite remains the default and the only zero-configuration backend —
the single-machine install shape is the product's core deployment.
PostgreSQL is an **optional, explicitly-configured backend** for
multi-user/heavier deployments, selected via the existing
`TO_DATABASE_URI` mechanism, now promoted to a documented installer/
first-boot choice: the installer asks "embedded SQLite (default) or
external PostgreSQL URI". No bundled PostgreSQL server — the database is
always external/customer-operated. Driver: psycopg 3
(`postgresql+psycopg`), pinned exactly with wheel hashes and license
audit like every other new dependency. Configuration surface:
`TO_DATABASE_URI` plus pool settings (`SQLALCHEMY_POOL_SIZE`,
`SQLALCHEMY_MAX_OVERFLOW`, `SQLALCHEMY_POOL_RECYCLE` ~1800s,
`SQLALCHEMY_POOL_PRE_PING` on) with owner-reviewed defaults documented
in the admin manual (sizing formula already drafted in the audit doc).

### P2. SQLite-specific code inventory (as audited)

- `extensions.py` — sqlite3 PRAGMA hook (WAL, busy_timeout), already
  type-gated; needs no change.
- `dbcompat.py` — the centralization point: `json_text` (dialect-aware
  JSON extraction), `is_lock_contention_error`, `datetime_bound`,
  `sqlite_database_path`. All product JSON/lock/datetime binds already
  route through it — this is the seam that makes the port tractable.
- `updater.py` — backup/recover paths assume file-backed SQLite
  (rejected cleanly for external DBs today — see P3).
- `migrations/versions/q7r8s9t0u1v2` — one migration with SQLite-shaped
  SQL (result import); audit required for the full chain on PG (P5).
- Log-export high-water mark (audit finding 5) — insertion-id ordering
  assumption; needs transaction-scoped snapshot semantics.
- Buildbot state database — separate SQLite, NOT audited (audit finding
  8); out of scope for item P v1, documented as remaining-SQLite.
- Tests: restore-exercising tests are `sqlite_only`-marked already.

### P3. Backup, restore, recover on PostgreSQL

Principle: the application never reimplements database-native tooling.
- **Backup**: `toctl backup` bundles instance data (evidence, certs,
  secret.key, config) as today, PLUS a `pg_dump --format=custom` of the
  application database taken through the configured URI. The dump is a
  member of the same tar; the backup manifest records backend=postgresql
  and the dump format version.
- **Restore/recover**: `toctl recover` unpacks beside the original as
  today; database restoration is `pg_restore` into an empty database —
  never over a live one. The operator provisions the empty target
  database; recover refuses if the target is non-empty (safety parity
  with the SQLite refusal-to-clobber posture).
- The in-product restore UI keeps its current honesty: on PG it already
  refuses with a pointer to native tooling; that refusal is replaced by
  the pg_dump/pg_restore flow only when the full chain including the
  non-empty-target guard is implemented and tested.
- WAL-triplet class of problems does not exist on PG; instead the
  consistency question is dump atomicity — `pg_dump` is
  transactionally consistent by construction, documented as such.

### P4. Migration of existing SQLite installs

A one-way, operator-initiated migration path `toctl migrate-to-pg
--target <uri>`: (1) preflight — target empty, version compatible,
driver reachable; (2) consistent SQLite snapshot (quiesced or
online-backup API); (3) schema creation on PG via alembic upgrade to
head — never hand-written DDL; (4) row copy in dependency order with
type adaptation (booleans, datetimes naive-UTC→timestamptz, JSON text
→ JSONB) through SQLAlchemy Core reflection-driven bulk inserts, not
raw SQL; (5) sequence resets to max(id); (6) verification — row counts
per table plus spot-checksums; report before any cutover; (7) cutover
is a config flip + restart, the SQLite file retained untouched as the
rollback position. Rollback = flip back; PG data written after cutover
does not migrate back (same honesty as the downgrade position).
Live-online migration (zero downtime) is explicitly out of scope.

### P5. Alembic on both backends

One migration tree serving both dialects: operations constrained to
portable alembic primitives; the audit's portability review of the full
chain (DateTime, booleans, constraint naming, indexes, FKs) is a
required slice, fixing dialect-specific SQL in
`q7r8s9t0u1v2` and anywhere else found. Gate: `alembic upgrade head`
from empty AND from a real-shape 2.7.0 SQLite-migrated database, on
owner-selected PostgreSQL versions (proposal: 15 and 16), plus
downgrade-by-one-step verification. New CI-ish check: migration lint
rejecting raw `op.execute` with SQLite-only SQL unless dialect-gated.

### P6. Downgrade guard on PostgreSQL

The approved downgrade guard (installer refuses or loudly requires
explicit override when binaries go backward) is backend-neutral: it
keys on the alembic version stamp versus the installing binaries'
head. On PG the stamp is read through the configured URI identically.
The guard's refuse/override contract does not change; the PG-specific
addition is that the guard must not attempt any schema write — alembic
has no downgrade path here either, documented identically.

### P7. Test matrix: full suite and e2e-ui on PostgreSQL

- Full pytest suite against PG: the suite already runs with
  `TO_DATABASE_URI` pointed at PG (experimental evidence exists on two
  heads); the `sqlite_only` marks partition the suite. PG suite runs
  inside a multipass VM with a pinned PostgreSQL server — fresh VM or
  the verify guest — with TZ-aware-read cluster fixes as they surface.
  Target: same green bar as SQLite minus the honestly-marked
  sqlite_only tests; every remaining failure categorized.
- e2e-ui: the full suite runs against a PG-backed installed instance as
  a second evidence leg of the RC matrix (same host_seed flow), not as
  a per-commit gate.
- Concurrency proofs: schedule claiming under parallel workers,
  outbox/lease behavior — the behaviors SQLite approximates with
  busy-timeouts must be demonstrated correct on PG, live.

### P8. Effort and slices

- **P-a: driver pin + pool config + installer choice** (small).
- **P-b: migration-chain portability audit + fixes** (medium — 56+
  migrations, mostly mechanical, but each needs verification).
- **P-c: full-suite-on-PG green-bar work** (medium-large, unknowable
  until first full run — the tz-aware read cluster is already known).
- **P-d: backup/restore pg_dump/pg_restore chain** (medium).
- **P-e: SQLite→PG migration tool** (medium-large — verification and
  rollback honesty are the cost).
- **P-f: log-export high-water redesign** (small-medium).
- **P-g: evidence: e2e-ui PG leg + concurrency proofs** (medium).

### P9. Risk assessment for the mid-December 2026 target

Reading "2019-12" as the 2026-12-19 window. Honest assessment: **full
item P inside 2.8.0 by that date is high-risk.** P-c is the classic
long-tail item — the PG experimental runs already showed 62+8 failures
needing categorization, and the long tail of dialect behavior (JSONB
query planning, tz edge cases, lock semantics under real concurrency)
does not compress. Recommended posture options for the owner:
(a) scope item P for 2.8.0 as P-a + P-b + P-d only — installation and
backup/restore supported, migration tool and full suite evidence slip
to 2.8.x — labelled "experimental" in-product exactly as today;
(b) full P in 2.8.0 with the release date slipping as required;
(c) full P with scope cut elsewhere (I4–I9 stand-ins are the
pre-identified slack). Recommendation: (a) — PG experimental-but-
installable in 2.8.0, supported in 2.8.x — because the four other items
are user-visible commitments already in motion.

**OWNER DECISION 2026-11-30: option (a) confirmed** — PG is experimental
but installable in 2.8.0 (slices P-a, P-b, P-d only). Full support in
2.8.x. It must not be labeled supported until backup, restore AND the
migration tool are proven — in-product labeling stays "experimental".

## 5. Tool-based layered security review (owner-defined 2026-11-30)

Not an independent review and never called one. Seven elements, all
required, covering: SAML validation module, OIDC flows, LDAP bind logic,
the ingest endpoint AND the ingestion client:
1. **Threat model** — assets, actors, trust boundaries per feature;
   written before the review passes begin.
2. **Static analysis + pip-audit** — bandit/semgrep over the security
   modules; pip-audit over every new pin with advisories recorded and
   dispositioned.
3. **Standards checklists** — OWASP SAML cheat sheet, OAuth 2.0 BCP,
   LDAP injection (RFC 4515) coverage, each item conforming / n-a /
   deviation-with-rationale.
4. **Attack corpora + fuzzing** — known SAML/OIDC attack-xml corpora
   replayed against the validators; fuzz the ingest endpoint's archive
   and XML parsing.
5. **A fresh-context separate review pass** — a reviewer (human or
   agent) with no prior context on the implementation reviews the
   threat model against the code as-written, not as-intended.
6. **Dynamic stand-in checks** — Keycloak/OpenLDAP stand-ins on the VM:
   token tampering, replay, wrong-audience attempts observed failing.
7. **Report with residual risk** — findings, dispositions, what remains
   exposed and why it is acceptable; ledgered before the RC cut.

Timing: after S4/I1 land, before the RC branch — target 2026-12-19.

## 6. Order and dependencies summary

1. 2.7.0 baseline matrix reproduction + downgrade guard (evidence
   integrity — in progress).
2. R (reporting evidence closure) and S-completion — parallelizable.
3. U (collections then tab); I in parallel from I1 once S is done.
4. Security review window, then RC evidence.

Cross-item: U5 needs U3; I has no feature dependencies; S and U share
only migration-ordering concerns resolved at merge time.


### Security-review corpora inventory (updated 2026-12-01)

- `tests/test_ingest_fuzz.py` — 15 corpora cases for the ingestion
  endpoint: XML abuse (billion-laughs, XXE, deep nesting, truncated,
  non-XML, empty, huge attributes), upload-shape abuse (oversize
  metadata, non-JSON, missing parts), envelope type abuse (embedded
  NULs, negative/wrong-type attempt), auth fuzzing, rate-limit burst.
  Assertion contract: never a 500, never uncontrolled resource use —
  every input produces controlled acceptance or controlled rejection.

## Open verification gates (updated 2026-12-01, post install-arrangement batch)
- PG full-suite + schema-leak + migration-tool proofs: BLOCKED on host
  multipassd recovery (orphaned root-owned qemu/dnsmasq hold bridge
  resources; daemon restart-loops with 'dnsmasq died: port 53 in use').
  Migration-chain + TLS + backup/restore legs DONE on both lanes.
- Installed e2e-ui: arrangement must be completed per tests/e2e-ui/README
  (dispatch worker, VM-E2E project + git binding + fixture repos, worker
  fleet for the framework matrix, inventory seeding) with a preflight
  gate; chromium+firefox legs run only after preflight passes. The
  first leg's 21 failures stay UNCLASSIFIED until corrected-arrangement
  evidence establishes causes. Frozen-payload note: host_seed.py assumes
  a source layout at /opt/testorchestrator — frozen payloads have no
  importable package; the seed path needs a frozen-compatible variant.
- Fixed this batch (regression-tested): external_identities PG-fatal FK
  type; frozen toctl-web missing public HTTPS tier; frozen install
  dropping --https-port.
- Remaining 2.8.0 scope, nothing moved to 2.8.1: Azure DevOps CI (+ other
  CI systems), collections C1, OIDC S2, LDAP.
- FK-correction completeness: no additional migration needed — the defect
  could never complete on PG (transactional DDL rolls back), existing
  sqlite databases are dynamically typed and the table is empty on all
  known instances; in-place revision edit does not disturb alembic
  revision identity. Cosmetic-only divergence (VARCHAR decl in pre-fix
  sqlite files) documented in postgresql-support-policy.md.
