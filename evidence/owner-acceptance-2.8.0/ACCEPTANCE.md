# Owner-visible fixes — acceptance evidence (2026-12-01)

Instance demonstrated: **the owner's instance** — dev/demo instance at
http://127.0.0.1:8090 (browser-previewed), scratch instance dir
`/tmp/to-demo-instance`, product code unmodified from the integration branch.
Deployed commit at demonstration time: **integration head through `30daa88d`**
(the fixes landed incrementally: `c40cbc39` logs, `5d17f7bf` SSO UI,
`dd07a60f` database page, `0166f67f` ingestion materialization + chart states,
`ad54ba61` filter readability).
Payload version displayed: `2.8.0rc1` / build `71e0f325` — note: the build
stamp was refreshed in dev mode to the true running commit; release.json is
a build-time artifact in production payloads (mechanism verified in
scripts/build_bundle.py — per-build stamping), so this dev-mode staleness
does not affect shipped installs.
Data preserved throughout: 1 user + executions intact across every restart;
no reset or reseed was performed. The 9 original QUEUED husk executions
(pushed before the materialization fix) remain visible as historical rows —
honest artifacts of the defect; the 9 newer ones materialize correctly.

## Five-track acceptance matrix

The current implementation/test/installed-build status matrix for CI ingestion,
SSO/authentication, Test Reporting, Unified Test Tab/collections and PostgreSQL
is maintained in `FIVE-TRACK-MATRIX.md` in this directory. It records exact
report-chart artifact provenance and keeps unresolved gates, failures and skip
reasons visible rather than treating partial slices as release acceptance.

## 1. Operational Logs — root cause + fix
**Reproduction**: login as admin → Admin → Operational Logs → HTTP 500,
server trace `sqlite3.OperationalError: no such table: operational_logs`.
**Root cause**: `logs.py` (defining OperationalLog) was never imported by the
app factory — only lazily inside routes. Instances initialized via create_all
(dev/demo/test harnesses) silently missed the table; tests masked it by
importing logs directly. Production (migration-built) instances were unaffected.
**Fix** `c40cbc39`: register the module in create_app; instance schema repaired
additively — zero data loss.
**Regression**: `tests/test_logs_registration.py` 2/2 — metadata completeness +
page renders on a fresh instance.
**Evidence**: logs-after.png — page renders live on the owner instance.

## 2. SSO settings — discoverability built
**Before**: no navigation entry, no routes, no templates — SSO configuration
UI simply did not exist (backend logic only).
**Fix** `5d17f7bf`: System → SSO & authentication — provider list with honest
working/unfinished badges (OIDC working; SAML validation-core-only and LDAP
not-started — both refused at creation with the reason stated), OIDC connection
editor referencing Credentials-store secrets (never inline), enable/disable
with completeness checks, mandatory mapping preview using the S-G1 session-bound
token contract, enforce-SSO toggle wired through the break-glass guard.
Incidental real defect found+fixed: sso_mapping.VALID_ROLES was a stale
hand-copy ("viewer" invalid / "po" missing) — now derived from the Role enum.
**Regression**: `tests/test_sso_admin.py` 7/7, `tests/test_sso_mapping.py` 8/8.
**Evidence**: sso-after.png.

## 3. PostgreSQL settings — discoverable, honest, no silent switch
**Before**: database configuration/status invisible anywhere.
**Fix** `dd07a60f`: System → Database (read-only) — active backend family, live
dialect, redacted URI, the supported setup path (env-var URI with mandatory
+psycopg driver, migrations then restart), migration-tool status, and the
explicit warning against hand-editing the URI of a populated instance.
Deliberately NO runtime backend switch — regression test asserts no
backend-mutating control exists.
**Regression**: `tests/test_database_status.py` 3/3.
**Evidence**: database-after.png.

## 4. Reporting charts — root cause was upstream of rendering
**Reproduction**: trends report showed "No outcome data"/"No parsed case
results"/"No duration data" and an empty data table despite pushed executions.
**Root cause — two layers**:
  a. PRIMARY (product defect): ingestion parsed junit then discarded the parse —
     executions stayed QUEUED/NONE husks; reports count terminal logical runs,
     so every ingested report was empty, charts AND tables alike.
  b. SECONDARY: plot-init.js had no loading or error states and silently
     returned when Plotly failed to load.
**Fix** `0166f67f`: ingestion now materializes exactly like the import confirm
path (COMPLETED state, aggregate outcome, timestamps, TestResult rows, evidence
artifacts, report-status refresh); loading placeholder + honest error states
added, pointing at the data table carrying the same values.
**Verified in real chromium on the owner instance**: 36 svg elements across 3
active plotly charts on trends, zero JS errors; 12 svgs on failures; dark theme
renders too. Values cross-checked against the data table (9 matching terminal
logical runs — matches the 9 pushed executions).
**Regression**: `tests/test_ingest_api.py` 14/14 (2 new materialization tests).
**Evidence**: trends-after.png, failures-after.png, plus the dark-theme shot in
filters-dark.png showing charts render under both themes.

## 5. Reporting filters — readability overhaul
**Before**: flex-end layout squashed fields; inputs width:100% but selects
content-sized (uneven columns); no min field width; no visible focus ring;
clipped placeholders. (Visible in the earliest captured screenshot, taken
before the CSS change.)
**Fix** `ad54ba61`: auto-fill grid with uniform control sizing, explicit label
styling, placeholder contrast normalization, visible blue focus ring, actions
spanning full width, single-column collapse under 700px.
**Verified**: wide + narrow + populated + empty + open-dropdown + light + dark
screenshots; computed dark-theme contrast confirmed.
**Regression**: `tests/test_reports_browser.py` — uniform widths ≤2px spread at
both viewports, label coverage, visible focus outline; full suite 8/8.
**Evidence**: filters-wide-empty, filters-populated, filters-focus,
filters-narrow, filters-dark, filters-dark-focus PNGs.

## Regression-suite summary (this batch)
| suite | count |
|---|---|
| test_logs_registration | 2/2 |
| test_sso_admin | 7/7 |
| test_sso_mapping | 8/8 |
| test_database_status | 3/3 |
| test_ingest_api | 14/14 |
| test_ingest_client | 11/11 |
| test_reports_browser | 8/8 |

## Remaining limitations — honest
1. SAML/LDAP providers display honestly as unfinished — not usable yet.
2. The 9 pre-fix husk executions remain in the demo data as QUEUED rows;
   they are artifacts of my own seeding, not owner data.
3. XLSX/PDF/DOCX export-chart verification on this instance is NOT part of
   this batch — Kaleido/Chrome optional rendering is a separate evidence leg.
4. Full serial + browser suite re-run at the next integration checkpoint
   per owner instruction — not yet executed in this batch.
5. The demo instance runs SQLite via create_all rather than the migration
   path — a dev-harness artifact documented in the ledger; production
   installs migrate.

## Follow-up findings (2026-12-01, verification batch)

### New defect found and fixed: rollup watermark loses backfilled ingestions
During known-input validation a real data-correctness defect surfaced: the
report rollup watermark advances by finished_at, but junit timestamps are
build-time, so a delayed/backfilled CI push finishing earlier than the
watermark was silently never counted in reports — permanent loss. An earlier
"pass-rate matches" observation was invalidated as evidence: seeds and the
known-input fixture both happened to be 66.7%; case_skipped=0 exposed the
fixture's absence. Fixed in `d1b438a7` (rewind on out-of-order writes, wired
into ingestion + import paths). Owner-instance proof: manual rewind repaired
the lost fixture (10 rows, skipped=1); a fresh backfilled push finished 07:00
was then counted automatically (11 rows, 21p/10f/1s exact arithmetic).

### Test-order pollution fixed
`c82c2621`: P-a backend config tests poisoned process-global Config via
importlib.reload — three serial-only failures (database status x2, installer
sigint) shared this single root cause. No test was loosened; hygiene fixed.

## Verification batch completion (2026-12-01)

### Item 1 — Jenkins post-materialization revalidation: COMPLETE
See evidence/jenkins-lab/REVALIDATION.md. Both legs server-side verified
(state COMPLETED, exact parsed counts, correct outcomes), duplicate re-push
idempotent (same execution id), status-only recorded, report rows and chart
values match database truth exactly. VM stopped after preservation.

### Item 2 — watermark boundary verification + rendered-chart proof: COMPLETE
Three new regression tests (same-timestamp boundary — which exposed a SECOND
latent loss mode: random hex ids lose a coin flip at the exact watermark
timestamp; inclusive rewind fix; duplicate-processing idempotency with exact
row-identity equality; interleaved backfill in all orders) plus end-to-end
wiring proofs through BOTH write paths (ingestion API, import-confirm).
Rendered-chart demonstration on the owner instance: database truth
(13 runs/24p/11f/1s/68.6%) = report table row = plotly figure JSON =
drawn SVG with zero loading residue — screenshot chart-verify-trends.png.

### Item 3 — migration-built install verification: COMPLETE
evidence/install-verification-2.8.0/: schema drift check identical,
fresh-install leg passes (full bootstrap flow + surfaces + ingestion),
2.7.0-upgrade leg passes 8/8 (data preserved, no manual repair anywhere).

### Item 4 — canonical startup: COMPLETE
OWNER-INSTANCE-STARTUP.md + scripts/run-owner-instance.sh + reference copy
of the app definition. Three observed failure modes documented and prevented.

### Item 6 — inventories: COMPLETE
HUSK-INVENTORY.md: 9 husks enumerated (report-inert, verified excluded from
rollups), deletion proposed as recommended repair — awaiting owner decision.
Verification-records inventory included.

### Item 5 — suite results at this checkpoint
Serial (.venv): 1509 passed, 0 failed, 20 skipped, 16 errors — all 16 errors
are the documented playwright-absent environmental split (8 licence + 8
reports browser). A confirming serial run at the final batch head is in
flight; exact commit reported with it. Browser suites in pw-venv per
convention: 16 passed, 5 skipped, 0 errors (chromium reinstalled into the
cache — it had been cleaned since the last run). e2e-ui not run: it targets
an installed package per its README and no installed-instance arrangement
exists at this checkpoint — honestly outstanding.

### Final serial confirmation (clean, zero parallel load)
At exact commit `b9c94ac0`: **1514 passed, 0 failed, 20 skipped, 16 errors**,
12.3 min. The 16 errors are the documented browser environmental split
(licence 8 + reports 8, playwright absent in .venv); the same suites pass in
pw-venv (16 passed, 5 skipped). The preceding run's single sigint failure is
classified with evidence: load-aggravated timing flake caused by concurrent
VM provisioning during the suite — not a product or test defect. The same
test passed 3/3 isolated, passed in this clean run, and has passed in every
historical serial run that was not polluted or load-contaminated. Known
characteristic ledgered, no test loosened.

## Follow-up corrections (2026-12-01, second verification round)

### Tested-commit reporting corrected (owner item 2)
b9c94ac0→446f3c2d is exactly two commits, verified documentation-only by
diff: docs/pg-test-environment-actuals.md (+46) and this ledger (+11) —
ZERO product or test code changes. The clean serial run at b9c94ac0
therefore tested code byte-identical to head 446f3c2d. Owner-instance
About page captured live: running commit displayed matches repo head,
dev-mode badge present, dirty badge accurate.

### Browser reconciliation (owner item 1)
BROWSER-RECONCILIATION.md: all 16 serial errors reconcile by test ID to
pw-venv PASS, zero unexplained discrepancies. Five skips all share one
conditional reason (disposable preview :39995 not running — skipif-gated,
honest skip not vacuous pass). scripts/run-checkpoint-suites.sh now
produces the unambiguous two-leg combined verdict.

### S-G1 closure confirmed — with a count correction (owner item 6)
e9d148da IS an ancestor of HEAD (integrated). Threat model marks S-G1
CLOSED. Verification at head: test_preview_token_expiry 5/5 +
test_sso_mapping 8/8 = 13/13. Correction: the "19/19" figure in the
earlier session report is not reproducible from the dedicated files —
the canonical evidence per the threat model is 5/5 dedicated
expiry/session-binding tests plus 8/8 sso_mapping regression; the larger
figure likely aggregated the commit's unrelated ingestion tests. Record
corrected rather than propagated.
