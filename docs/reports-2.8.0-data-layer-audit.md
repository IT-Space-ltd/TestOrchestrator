# 2.8.0 Reports menu — analytics data-layer reuse audit

Backlog item: **38. Data-layer reuse check**. This audit is the required
prerequisite before implementing the Reports main menu. No product code or
dependency is changed here; export/chart dependency choices remain pending
owner approval.

**2026-12-01 implementation supersession:** the owner subsequently required
charts out of the box with no Kaleido/Chrome/Chromium or runtime browser
download. The final implementation therefore uses the existing Plotly figure
JSON with a built-in Pillow-based server-side rasterizer for PDF/DOCX and
native XLSX charts plus PNG fallback. Kaleido references below are historical
evaluation context, not current installation guidance. See
`docs/reports-export-dependency-proposal.md` for the current record.

## Existing implementation inventory

### Aggregation modules

- `testorchestrator/project_dashboard.py`
  - `summary(project_id, days, suite, state, source_ref, environment, tz)`
  - produces the current project dashboard rows: outcome trend, case-level
    pass rate, duration points, top failing cases, recent executions.
  - filters: project, period, suite, state, source ref, environment.
- `testorchestrator/analytics.py`
  - `main_analytics(user, days, tz)` for cross-project main-dashboard
    analytics.
  - `project_analytics(project_id, days, suite, state, source_ref,
    environment, tz)` for advanced project analytics.
  - shared logical-run machinery: `resolve_logical_runs`, `head_id`,
    first-attempt/final-outcome cohort handling, terminal-state policy,
    timezone-aware local-day bucketing, explicit truncation bounds.
  - advanced outputs: result-history matrix, suite-duration distribution,
    environment comparison, first-vs-final pass rate, duration regression,
    evidence freshness, queue wait/turnaround, execution activity.
- `docs/analytics-counting.md`
  - authoritative counting semantics for logical runs, retries, units,
    terminal outcomes, local-day bucketing and truncation disclosure.
- `testorchestrator/charts.py`
  - presentation-only Plotly figure builders fed by the rows above.
  - aggregation and rendering are already separated; this separation should
    be preserved.

### Routes and exports

- `/projects/<id>/dashboard` renders the project dashboard and Analytics tab.
- `/projects/<id>/analytics` returns JSON and per-chart CSV for the advanced
  analytics payload.
- CSV is currently chart-specific and project-scoped; it is not a general
  report export pipeline.
- There is no existing PDF, docx or xlsx export pipeline.

### Authorization and scoping

- Cross-project analytics use `_visible_executions(user, days)`, which first
  restricts executions to projects where `user.project_allowed(project_id)`
  is true. This is the correct pattern: scope in the query/source set, never
  post-filter after aggregation.
- Project dashboard routes resolve through `_project_or_404`, so unauthorized
  project access is indistinguishable from a missing project.
- Filter option sets are also restricted to the authorized project id.
- The future report builder must reuse these entry points or a stricter
  query-scope helper. It must never accept a project id list from the client
  without intersecting it with `current_user.project_allowed`.

## Reuse assessment

### Directly reusable without semantic changes

- Retry-chain resolution and logical-run counting:
  `resolve_logical_runs`, `head_id`, terminal-state constants.
- Local-day timezone bucketing and UTC-instant storage conventions.
- Counting policy from `docs/analytics-counting.md`.
- Existing trend rows for outcome, pass rate, duration and failure frequency.
- Advanced analytics rows for flakiness/history, duration regression,
  environment comparison and evidence freshness.
- Existing project/state/suite/source-ref/environment filter semantics.
- Existing Plotly browser rendering path.

### Reusable after refactoring, not by copying

- The current aggregations load SQLAlchemy result lists and aggregate in
  Python. That is acceptable for the dashboard bounds, but report filters
  will be combinatorial and potentially cover long time ranges. The report
  data layer should introduce a small shared query/row pipeline rather than
  copying these loops per report type.
- `_project_executions*` and `_visible_executions` should become the basis
  for a scoped execution query builder. Today they are private dashboard
  helpers and not a general reporting API.
- Chart-specific CSV shape logic in the route should not become the export
  implementation. Reports need dataset-oriented export models with stable
  column contracts and raw-data sheets/files.

### Not currently covered

- Collections and collection results — do not exist yet; depends on backlog
  item 1.
- Framework/framework-project filtering as first-class report dimensions —
  framework inventory exists, but suite generalization is backlog item 2.
- Plan, schedule, trigger, release, user and tag filters in one composable
  filter model. Some fields exist on the schema, but the dashboard only
  exposes a subset.
- Runner/runtime utilization and failure-kind classification need new
  explicit definitions before implementation.
- Flaky-test detection needs a documented heuristic. The existing history
  matrix exposes evidence but does not define a flaky score or threshold.
- Cross-project report builder UI, saved definitions, shared links,
  scheduled generation, background export jobs and export audit events.
- Raw execution-history export at scale, size/time limits, progress and
  cancellation.

## Data correctness rules for the Reports menu

1. **Use logical-run semantics by default.** Retry attempts must not inflate
   pass-rate, duration or trend numbers unless a report intentionally says
   “attempt-level”.
2. **Never conflate infra/no-result with test failure.** Preserve the
   existing `none`/`incomplete` distinctions until backlog item 8 adds the
   timeout terminal classification.
3. **Disclose truncation.** Existing `MAX_*` bounds are product behavior;
   report outputs must carry the same or stricter disclosure.
4. **Timezone is part of the dataset contract.** Exports must record the
   viewer/report timezone and use the same local-day bucketing as the
   on-screen preview.
5. **Preview and export must use the same immutable query snapshot inputs.**
   If data changes during a long export, the generated file must still be
   internally consistent and labeled with generated-at/filter state.
6. **Project scoping happens before aggregation.** This is an acceptance
   gate, not an optimization.

## Recommended implementation shape

Create a dedicated reporting service module rather than expanding routes:

```text
testorchestrator/reporting/
  queries.py       scoped execution/result query builders
  definitions.py   report/filter schema validation
  aggregates.py    reusable metric frames built on analytics semantics
  exports/         csv/xlsx/docx/pdf implementations after approval
  jobs.py          background generation, limits, progress, audit
```

Migration path:

1. Move/adapter the existing dashboard query semantics behind `queries.py`
   without changing dashboard output.
2. Reuse `analytics.py` row contracts where possible; do not duplicate
   retry-chain logic.
3. Add report-definition validation and a preview endpoint.
4. Add export implementations only after owner approval of dependencies.
5. Keep the existing dashboard routes working as regression coverage for
   the shared data layer.

## Historical dependency proposal for owner decision

This subsection records the pre-implementation evaluation only. It is
superseded by `docs/reports-export-dependency-proposal.md`; the shipped
implementation uses fpdf2/python-docx/openpyxl plus the built-in Pillow/DejaVu
Plotly rasterizer described there. At the time of the original audit the state
was:

- **Already present:** `plotly==7.1.0` for browser-side charts and vendored
  Plotly JS. This covers on-screen chart rendering but not server-side chart
  image generation.
- **Already present:** vendored `reporting_labs` for execution reports, not
  a general report-builder export engine.
- **Missing:** server-side chart rasterization, PDF, docx and xlsx writers.

Proposed packages, requiring explicit owner approval before use:

| Need | Candidate | Notes / risk |
|---|---|---|
| xlsx | `openpyxl` | Pure-Python, widely used; can write raw-data and summary sheets. Preferred xlsx candidate. |
| docx | `python-docx` | Pure-Python; adequate for tables/images. Requires chart images to embed. |
| PDF | `reportlab` | Programmatic server-side PDF generation with wheel availability; more layout work, but no browser print dialog. |
| PDF alternative | `weasyprint` | HTML/CSS-to-PDF, attractive layout reuse, but native/system-library packaging risk on Windows and Linux is higher. Needs explicit packaging spike before approval. |
| chart rasterization | `kaleido` | Plotly-static-image path, but ships/depends on browser-native components; packaging and security review required, especially for offline Windows installer. |
| chart fallback | server-side SVG generation from report data | Avoids Kaleido/browser dependency but duplicates chart rendering semantics and may not look identical to browser Plotly charts. |

Recommendation: approve/x spike in this order:

1. `openpyxl` for xlsx raw-data export.
2. `python-docx` for docx.
3. `reportlab` for deterministic server-side PDF.
4. evaluate chart rasterization separately. This recommendation was
   superseded: Kaleido/browser rendering was rejected for production exports,
   and the shipped implementation uses the documented Pillow/DejaVu server-side
   renderer instead of shipping a browser runtime.

## Suggested first implementation slice

After owner approval of the data-layer shape (and before export formats):

1. Extract a scoped reporting query builder with tests proving role/project
   scoping.
2. Implement one report type end-to-end: **execution summary**.
3. Support preview + CSV only, using no new dependency.
4. Add report-definition validation, escaping, audit events and large-query
   limits.
5. Use that slice as the template for trend/flaky/utilization reports.

This keeps the first product-code increment small while establishing the
security and counting foundations required by backlog items 32–37.

## Status update — implementation slices

Implemented on `feature/2.8.0-backlog`: the top-level Reports menu now exposes
the execution-summary report preview and CSV export using the scoped query
layer proposed above, plus a pass-rate/duration trend report with browser
Plotly charts, an accessible data table and daily-row CSV. The trend slice
uses logical-run semantics: terminal logical-role attempts in the rolling
window are grouped through the shared retry-chain resolver before metadata
filters are applied. Because the window ends at the report generation instant,
an older out-of-window chain head cannot change which in-window terminal
attempt is final; this keeps the source query bounded without weakening the
final-attempt semantics. Runs are assigned to the final resolved attempt's
finish day in the viewer's timezone, and partitioned unit-child results
contribute once to the parent logical run. Result statuses are aggregated in
one batched query after the bounded logical-run set is selected, so the rollup
does not N+1. CSV rows carry the generated-at instant, timezone, filter
snapshot and truncation metadata. A top-failing/flaky-test report is also
implemented on the same logical-run
selection layer. It collapses each case to one severity-ordered status per
logical run, ranks failures by failed/error logical-run count, and uses a
disclosed flaky heuristic: at least three executed runs, at least one pass and
one failure/error, ranked by 2*min(pass, fail)/executed. Case rankings are
capped and truncation is disclosed. Failure analysis by error kind is also
implemented: explicit `error_kind` wins, failed runs with failed/error parsed
case evidence classify as test failures, and other non-passed runs remain
honestly uncategorized rather than being folded into test failure. Schedule
reliability is also implemented on the same logical-run selection layer: rows
count final resolved outcomes per schedule and join audited
`schedule.misfire_skipped`, `schedule.overlap_skipped`,
`schedule.target_unavailable` and `schedule.fire_failed` events in the same
rolling window. Audit lookup is constrained to visible schedule IDs rather
than loading unrelated system audit rows, and zero-run schedules remain
visible so silent schedules are not hidden. Runner/runtime utilization is
also implemented as a deliberately attempt-level exception to logical-run
counting: retries and partition units consume real capacity, so terminal
attempts are counted individually. Busy time is clipped to the overlap with
the rolling report window. Runner capacity uses the dispatch ceiling
min(max_slots, license_slots) with unset licences unconstrained; runtime
capacity is capped by both its configured concurrency and the host runner
ceiling. Utilization percentages are not clipped at 100%, because over-100%
values are evidence of overlapping historical assignments or later capacity
reconfiguration. Zero-use runners/runtimes remain visible only when their
current project scopes intersect the viewer's visible projects; historical
visible executions still surface their assigned infrastructure even if the
current scope was later narrowed. Plan/suite/collection results are also
implemented on logical-run semantics. Target identity comes from immutable
execution snapshots: app suite IDs, plan IDs, or repository
binding+kind+path source-target triples, so inventory replacement does not
split repository-target history. Plan rows intentionally aggregate member
suite logical runs and are labeled as such; they are not whole-plan-run
rollups yet. Direct test/case executions are outside that target grain and
are omitted with a disclosed count rather than being folded into a suite row.
Framework comparison is also implemented on terminal logical-run semantics.
Framework attribution uses the immutable repository source target; app-side
and legacy KRE suites are Katalon, native collection operations are excluded
as inventory maintenance, and ambiguous legacy rows remain in an explicit
`unknown` bucket rather than being guessed into a framework. Parsed case
pass-rates exclude skipped cases and partitioned unit-child results contribute
once to the parent logical run. An Admin-only audit/compliance report is
also implemented: event-type aggregates are computed over the full selected
window while detailed rows are bounded and truncation is disclosed. The route
is explicitly Admin-gated because audit evidence is global rather than
project-scoped; non-admin users neither see the report option nor can query it
directly. Detailed audit text uses the already-redacted persisted audit fields
and CSV output preserves spreadsheet-formula escaping. Release traceability
is also implemented for the link model that actually exists: release items
are matched to immutable execution `source_target` triples by
project+binding+kind+path. Stored discovered-item links win; missing links
are inferred only when exactly one current inventory candidate exists, and
ambiguous same-path bindings are never conflated. Evidence uses terminal
logical-run semantics with retries counted once. The report explicitly does
not claim requirement/issue traceability because the product has no
requirement/issue-link model yet. Saved definitions, scheduled generation,
share links, whole-plan-run rollups, PDF/docx/xlsx and the remaining report
types remain open backlog work. A first saved-filter-set slice is also
implemented: filter sets are private to the owning user, server-side key and
size whitelisting prevents arbitrary filter payloads, apply/delete enforce
ownership, and save/delete actions are audited. The Reports filter bar now
exposes the existing composable suite, runner and schedule filters instead of
leaving them query-string-only. Suite/schedule choices are constrained to
visible projects; runner choices use the same effective project-scope rule as
utilization reporting. Release, created-by user and exact commit-SHA filters
also compose through both the raw execution-summary query and logical-run
reports (the logical-run path applies them to the final resolved attempt).
Custom from/to date ranges are also implemented: both dates are required,
they are interpreted as local calendar days in the viewer's timezone, valid
ranges override the rolling day preset up to a bounded 366-day span, and the
same bounds apply to execution-created-at, logical-run finish, utilization,
schedule-event, and audit-event windows. Framework and framework-project
filters are also implemented on immutable snapshot attribution. Framework
matching mirrors framework-comparison semantics (repository framework wins,
app/legacy suite targets are Katalon, otherwise unknown); framework-project
matching uses the framework-project ID now stored in new execution snapshots.
Older rows without that immutable ID are not guessed through replaceable
inventory rows because overlapping roots could otherwise be conflated.
Trigger-origin filtering is implemented behind an explicit
`executions.trigger_origin` column (`manual`, `schedule`, `api`, `unknown`).
Manual schedule run-now rows keep `schedule_id` as a link but are classified
as manual; scheduler fires are classified as schedule; API creation and API
retries are classified as api; direct UI launches and UI retries are manual.
Legacy rows deliberately remain `unknown` because both `schedule_id` and
`created_by` were ambiguous historical evidence, so no backfill guesses are
made. The Reports filter applies identically to raw execution-summary rows
and final logical runs. Tag filters are also implemented: new repository
executions snapshot the source item's tag text at creation, filtering uses
case-insensitive whole-token matching after comma/semicolon normalization,
multiple entered tags use AND semantics, LIKE metacharacters are escaped,
and legacy rows without immutable snapshot tags do not match because mutable
inventory rows are not re-read. Side-by-side comparison is implemented as a
report type over two independently supplied filter query strings. Both sets
use terminal logical-run semantics and identical metrics (run outcomes/rates,
parsed case outcomes/rates, average and median duration); deltas are B−A,
CSV export includes both filter snapshots, unknown keys are ignored through
the same whitelist, and each set is independently constrained by the viewer's
visible-project scope. Execution-summary previews and CSV rows explicitly
disclose unknown trigger attribution and missing immutable tag snapshots;
unknown is a selectable explicit bucket, never silently folded into manual.
Plan, repository-collection and runtime filters are now first-class. Plan
membership is read from the immutable execution snapshot rather than a new
schema column; collection selection encodes the durable binding/path identity
and matches the immutable snapshot binding/kind/path triple rather than
mutable inventory rows; runtime filtering uses the execution's frozen
runtime assignment. The comparison builder no longer exposes raw query
strings: users edit structured dimension/value rows, keys are whitelisted
server-side, value suggestions are supplied for visible dimensions, at most
16 rows per side are read, and legacy opaque comparison links are only a
backward-compatible fallback. Reusable saved report definitions are now
implemented as a separate authorization-aware surface rather than stretching
private filter sets: definitions store a whitelisted report type and filter
configuration as portable text JSON, are private by default, or are shared
with all signed-in users (never anonymous). The UI separates My reports from
Shared reports and supports open, rename/edit metadata, duplicate/save-a-copy,
update filters, and delete. Only the owner and Admins can edit or delete the
original. Viewer project scope is enforced when the definition runs, so a
shared definition cannot expose hidden projects; unsupported stored filters
are dropped and disclosed. Create, publish, edit, delete, and definition
export actions are audited. Existing private filter-set rows are copied into
private definitions by migration `c5d6e7f8a9b0`; the legacy table is retained
as the additive pre-migration backup copy. Comparison definitions round-trip
structured A/B filter rows. Scheduled generation and expiring share links
remain later authorization-sensitive slices. Export-format dependency evaluation and the final rendering contract are
documented in `docs/reports-export-dependency-proposal.md`: fpdf2,
python-docx, openpyxl, Pillow, pinned hashes, licenses, installer impact,
security controls, and the built-in no-browser Plotly rasterizer.


## Saved-report migration consistency and operations plan

Database/environment inventory for the corrected `c5d6e7f8a9b0` shape:

- Local development `instance/testorchestrator.db`: inspected read-only;
  Alembic revision `s9t0u1v2w3x4`, no `report_definitions` table. It never
  applied either c5 shape.
- Local empty `instance/app.db`: zero bytes; not a database.
- Pytest databases: temporary SQLite databases; migration tests create and
  dispose of them inside pytest temporary directories.
- 2.7.0 Linux/Windows acceptance guests: ran released 2.7.0 artifacts before
  the 2.8.0 saved-report migration existed. They are not 2.8.0 development
  databases. The hypervisor socket is not accessible from this session, so
  they could not be re-inspected live; no 2.8.0 branch artifact was installed
  on them.
- No other persistent `.db` file was found in the repository checkout.

Because the intermediate project-scoped c5 file was pushed briefly on the
unreleased branch, migration files must not be rewritten again. Implemented
safeguard: a startup consistency check (not a schema change) refuses application
startup when `report_definitions` contains the obsolete
`project_id` column. The message must tell the operator to restore the
pre-upgrade backup or export/recreate definitions, and must not silently
drop or reinterpret project-shared rows. A corrective migration cannot safely
infer intent for rows created under that hours-old unreleased shape.

Downgrade behavior: downgrading `c5d6e7f8a9b0` to `b4c5d6e7f8a9` drops the
whole `report_definitions` table, private and shared definitions alike. Rows
copied from legacy `saved_report_filters` remain preserved in that legacy
backup table, but definitions created or edited after the migration are lost
unless exported/backed up first. This must be called out before any downgrade.

PostgreSQL verification plan (no installation performed here): use a disposable
PostgreSQL instance with an empty database and trusted test credentials;
set `SQLALCHEMY_DATABASE_URI`/`DATABASE_URL` to it in an isolated instance;
run `flask db upgrade` from the released 2.7.0 head through head, insert a
legacy saved-filter row before c5, verify the folded definition and portable
text JSON, run `tests/test_reports_menu.py` against that database, then
`flask db downgrade` to `b4c5d6e7f8a9` and verify table removal/legacy backup
retention. Also verify index creation, Unicode names/descriptions, comparison
configs, duplicate owner/name constraint behavior, and timezone-aware
timestamps. This requires a PostgreSQL environment chosen by the owner.

Expiring share links are implemented as signed-in-user grants rather than
anonymous public URLs. Tokens are random 256-bit URL-safe values; only their
SHA-256 hashes are persisted. Links expire after a bounded 1-hour to 90-day
lifetime, can be revoked, record use count/last access, and audit create,
access, denial, and revocation. Opening a link does not bypass project scope:
the authenticated recipient's visible projects are applied when the report
runs. Deleting a definition explicitly removes its dependent grants.

Scheduled report generation supports CSV and native-chart XLSX.
Schedules are durable DB rows fired by the existing worker tick with
atomic next-run claims; output rows record success/failure, row count, error,
and completion time. Generation evaluates the definition owner's current
project scope. Downloads are restricted to the owner and Admins because the
file contains owner-scoped results; sharing a definition or link does not
share prior generated files. Scheduled PDF/DOCX embed charts rendered server-side from the same Plotly
figure definitions; rendering failure marks the run failed rather than
producing a chartless fallback. Scheduled XLSX uses native charts where
representable and the same server-rendered PNG fallback otherwise.

## 2.8.0 migration chain proof

Chain from the 2.7.0 head:

- `p5c6d7e8f9a0` ← `o4b5c6d7e8f9` — API token expiry
- `a3b4c5d6e7f8` ← `p5c6d7e8f9a0` — private saved report filters
- `b4c5d6e7f8a9` ← `a3b4c5d6e7f8` — execution trigger origin
- `c5d6e7f8a9b0` ← `b4c5d6e7f8a9` — report definitions
- `e5f6a7b8c9d0` ← `c5d6e7f8a9b0` — report share links
- `f6a7b8c9d0e1` ← `e5f6a7b8c9d0` — report schedules/runs

There is intentionally no new `d…` revision between c5 and e5: the initially
chosen `d5e6f7a8b9c0` collided with the pre-existing migration
`d5e6f7a8b9c0_runner_agent_capabilities.py`; the uncommitted new file was
renamed before push. Revision letters are identifiers, not sequence
requirements. Static analysis of the migration tree shows the single head
`f6a7b8c9d0e1`.

Scheduled-report semantics are now explicit: generation uses the definition
owner's current scope at fire time; lost project access naturally yields a
smaller/empty scoped result, while a disabled owner produces a durable
failed run. Generated CSV files are retained for the newest ten runs per
schedule and capped at 256 MiB total. Expiry removes files but preserves
metadata/audit history. CSV output uses the same spreadsheet-formula
escaping as on-demand export.
