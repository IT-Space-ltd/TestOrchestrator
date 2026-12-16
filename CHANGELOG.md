# Changelog

## [2.9.0] — unreleased

### Added
- **Test Management Delta-1 final acceptance hardening (§6.2 criteria
  1-31, CPY-47, OPT-04, SPEC-13, UIX-07..11/23).** The final acceptance
  pass closes the remaining copy and UI release-gate gaps and adds a
  traceability matrix in `docs/tm/DELTA1-ACCEPTANCE-MATRIX.md` plus the
  more detailed evidence map in `docs/tm/DELTA1-ACCEPTANCE-COVERAGE.md`.
  The matrix maps every Delta acceptance criterion to focused regression
  coverage or generated review evidence and records the limits of that
  evidence explicitly instead of treating visual or browser measurements
  as ordinary unit-test assertions.

  Automation-link copying now follows CPY-47 end to end. Specification,
  requirement-covering-case and plan copy wizards expose an explicit
  automation-link choice defaulting to **drop and report**. Even when the
  choice is enabled, links are recreated only inside an active shared
  Test Orchestrator project bridge; different or missing bridges, broken
  source links, disabled automation support and inactive bridges are
  dropped with explanatory preview/report rows. Successfully copied case
  links are independent `TMObjectLink` rows on the target-side bridge,
  reuse an existing equivalent target link instead of duplicating it, and
  write Link Bridge history. A focused `tests/test_tm_copy_automation_links.py`
  module covers the default drop, explicit shared-bridge copy and
  different-Orchestrator-project refusal. The Link Bridge project panel
  also now uses the actual orchestrator-project access helper rather than
  an incompatible project-object predicate.

  OPT-04 copy semantics are completed for prioritization data. When a
  plan is copied into a target project whose prioritization option is off,
  entry urgency is not carried even if the copy-urgency option is on, and
  priority-class milestone goals are removed while the milestone shell and
  overall goal remain. Both effects are visible in the dry-run preview and
  final copy report. Execution re-evaluates the target option so a queued
  plan copy cannot smuggle hidden priority data after the target option is
  changed. Existing custom-field, coverage-link, platform, assignment and
  automation-link drop/report behavior is indexed with this coverage in
  the acceptance matrix.

  The specification screen now implements SPEC-13 bulk operations on
  ticked cases: change importance, status, execution type or owner,
  add/remove a keyword, move to another suite/root, or delete. The shared
  CSP-safe script keeps a count-aware selection bar and confirmation text
  in sync without inline handlers. The server revalidates every selected
  case, keyword and target suite in the current project, applies the
  operation in one transaction and audits the operation and count. Bulk
  delete refuses the whole operation atomically when a non-administrator
  selects a planned or executed case; allowed hard deletion tombstones
  attachment bytes through the storage-deletion queue and now also removes
  case-owned keyword, coverage, review-comment and custom-field rows
  rather than leaving orphaned associations. Automation-link rows are
  intentionally left to Link Bridge health/history because they are
  resolution-checked references rather than hard object foreign keys.

  Requirements now use the same wide two-pane tree/detail composition as
  the specification tree: specifications, nested groups and requirements
  render as a keyboard-navigable ARIA tree with direct/subtree counts,
  client-side filtering and filter-safe object selection. The detail pane
  shows specification statistics, group counts/direct requirements, or a
  requirement summary with immutable version data, coverage count and
  typed relations, with links to the full detail/edit/copy workflows.
  Specification tree loading eager-loads versions for the large-tree path;
  the 5,000-case evidence capture records DOM ready about 1.47 seconds,
  tree ready about 1.54 seconds, collapse about 27 ms and expand about
  154 ms in the seeded Chromium environment. This is stored as release
  evidence rather than a flaky wall-clock test assertion.

  The shared workspace shell now distinguishes the Test Management
  workspace in the sidebar brand without redundant identity text, marks
  the active top-level navigation entry with `aria-current`, and exposes
  the visible project tabs in a collapsible **Current project** sidebar
  group on project-scoped pages. Equivalent active-state coverage was
  added to the Orchestrator workspace navigation. Result-status chips now
  combine text and symbols in both workspaces: TM passed/failed/blocked/
  skipped/not-run chips and Orchestrator outcome badges share token-based
  pill styling and symbolic prefixes so color is not the sole status
  encoder. Theme support remains explicit light/dark plus system
  resolution through `prefers-color-scheme`.

  Release-review evidence generation is reproducible through
  `Manuals-Doc/capture/capture_tm_acceptance.py` and
  `Manuals-Doc/capture/measure_tm_spec_tree_performance.py`. The committed
  evidence set contains 80 chromium frames (5 roles × light/dark × 8
  principal screens), a hash manifest/README and the 5,000-case tree
  measurement under `evidence/acceptance-2.9.0/`. The User and
  Administrator Manuals are now 2.9.0 manuals: the user manual documents
  the Test Management workspace, project/role model, specification and
  requirement trees, bulk operations, planning/milestones/assignment,
  keyboard-driven execution, attachments/evidence, reports/charts,
  copying, automation links, search/API and accessibility; the
  administrator manual documents rollout order, fixed permission
  boundaries, module settings, storage migration/outage behavior, copy
  jobs, REST API tokens, tracker/automation integration, backup/restore,
  monitoring and security notes. No schema migration is required.

  Implementation-phase focused checks passed under the memory cap:
  `tests/test_tm_copy_automation_links.py` 3 passed,
  `tests/test_tm_final_acceptance.py` 6 passed,
  `tests/test_tm_specification.py` 13 passed,
  `tests/test_tm_plan_copy.py` 16 passed,
  `tests/test_tm_template_lint.py` 3 passed,
  `tests/test_tm_ui_spec_dashboard.py` 6 passed,
  `tests/test_tm_ui_execution.py` 5 passed, and
  `tests/test_tm_link_bridge.py` 11 passed. Changed Python files and both
  evidence-capture scripts compile. External heavyweight verification on
  2026-12-16 passed all gates: Python compilation, Jinja template parsing,
  fresh-database Alembic migration chain, and the memory-capped TM/module/
  workspace regression core with 331 passed in 258.66 seconds (391 warnings
  only; deprecation and test-collection notices).

  Caveats: screenshots are seeded disposable-instance evidence for human
  release review, not pixel-perfect regression baselines; system-theme
  evidence is the shared resolution
  mechanism plus explicit light/dark captures; browser interaction timing
  is recorded evidence rather than a pass/fail performance assertion; and
  criterion 27's final visual sameness judgment remains a human release
  review decision backed by the shared design system and screenshot set.

- **Test Management REP-36 report charts and REP-41 optional Home-page
  widgets.** The plan report menu now includes a Charts report with six
  permission-scoped views: an overall-status pie chart, stacked status bars
  by keyword, executing tester and top-level suite, a burn-up of first
  execution over time, and a milestone completion-versus-goal chart. The
  aggregations reuse the established latest-effective result semantics and
  platform execution units rather than introducing a second counting rule;
  multi-keyword cases intentionally contribute to each keyword, grouped
  tables disclose the same numbers as their charts, and the burn-up counts
  one unit per case and required platform in the selected build. Milestone
  bars use the shared MIL completion calculation, including priority-class
  scopes when those goals exist. Chart data remains available as ordinary
  report tables and through the flattened CSV/document export rows, so the
  information does not depend on JavaScript or image rendering.

  Browser charts use the already vendored Plotly assets (ARC-03), loaded
  only for the Charts report through the shared base template rather than
  inline template scripts. Every chart also has a server-rendered PNG
  download URL which recomputes the same permission-, project- and
  build-scoped figure and returns it with attachment/no-store headers. The
  existing Pillow rasterizer now supports single-trace pie figures in
  addition to bar, scatter, heatmap and box figures, validates the same
  trace/point bounds, preserves per-slice semantic colours with a per-slice
  fallback palette, renders an explicit no-data image for empty pies, and
  continues to reject mixed, oversized, malformed or unsupported figures
  instead of silently omitting them.

  REP-41 adds administrator-controlled global switches for optional tester
  metrics and plan metrics widgets. The tester widget shows the signed-in
  user's assigned, open, completed and overdue assignment counts, status
  totals and nearest open assignments; the plan widget shows latest-build
  progress, pass rate and status counts for active plans visible in the
  user's home-page projects. Both widgets re-evaluate project visibility,
  private-project membership and ACC-30 selected-plan visibility on every
  request, and the settings form is system-admin only and audited. No
  schema migration is needed because the switches use the existing TM
  module-setting store.

  External verification passed on 2026-12-16: all changed Python files
  compile, the TM templates parse, a fresh database applies the complete
  migration chain, and the memory-capped TM/module/workspace regression
  core passes 318 tests in 242.68 seconds (376 warnings; deprecation and
  test-collection notices, no failures). Focused coverage includes the 3
  template-lint tests and 12 home/chart tests covering chart rendering and
  aggregation, latest-result replacement, platform-unit burn-up, milestone
  values, CSV and all six PNG exports, pie raster colours/full-circle
  rendering, widget toggles/empty states, administrator gating/audit, and
  private-project/selected-plan hiding. Browser Plotly behaviour is
  verified by markup/asset contracts rather than a browser runner; the PNG
  downloads are deterministic server-side Pillow rasterizations of the same
  figure JSON rather than browser pixel captures, and the burn-up table is
  sparse at first-execution dates rather than filling empty calendar days.

- **Test Management advanced case-search completion and CF-07 custom-field
  filtering (delta SRC-03/CF-07).** The global case search now exposes and
  combines the complete Delta criterion set: identifier substring, exact
  current-version number, text in title/summary/preconditions/postconditions/
  steps, comma-separated keywords with strict any/all semantics, requirement
  identifier, status, importance, execution type, owner, custom-field value
  and origin reference. Origin matching covers the copied project code,
  copied identifier/version, copy date and copying user, while the quick
  search continues to span identifiers, content and origin provenance. All
  criteria are whitelisted, size-limited and AND-combined, results remain
  restricted to currently visible projects, and saved filter payloads store
  criteria only so loading them re-evaluates current permissions and data.
  A new additive `u4v5w6x7y8z9` migration introduces personal and
  project-shared saved search filters with ownership, project anchoring,
  audit events, safe malformed-JSON handling, project-deletion cleanup and
  read-only-project protection; shared filters are visible only through the
  anchored project's visibility gate and can be deleted by their owner or a
  project editor.

  CF-07 filtering now uses one shared exact-value predicate in search, the
  specification tree, plan-entry building and REP-34 query metrics. Values
  can be constrained to one enabled case field or matched across any enabled
  case field; multiselect values compare discrete comma-separated items
  rather than substrings, and effective default values are honoured when no
  explicit value row exists. Disabled project options, retired/unenabled
  fields and invalid field selections match nothing rather than exposing
  hidden values as a filtering oracle. The specification tree preserves the
  custom-field filter in deep links and selections. Plan-entry building uses
  the same filtered candidate set for the visible list, direct case
  submissions and recursive suite bulk-adds, preventing filtered-out cases
  from entering a plan through a selected suite or crafted form values.
  REP-34 saved report filter sets can store and reload the custom-field
  criteria through the existing preset mechanism.

  Implementation-phase checks passed under the memory cap: the focused
  `tests/test_tm_search_criteria.py` file passes 8 tests covering every
  saved criterion, custom-field search/tree/plan/report behavior, shared
  filter visibility, multiselect discreteness, effective defaults and the
  disabled-option oracle guard; `tests/test_tm_plans.py` passes 7 tests,
  `tests/test_tm_reports.py` passes 5 tests, `tests/test_tm_keywords.py`
  passes 7 tests, template lint passes 3 tests, and all changed Python
  files compile. External finalize verification also passed under the
  memory cap: changed-Python compilation, TM Jinja template parsing, the
  fresh-database Alembic migration chain and the TM/module/workspace
  regression core pass with 306 tests in 230.39 seconds (349 warnings only,
  pre-existing deprecations/collection notices). Search criteria combine
  conjunctively; the keyword any/all selector applies within the keyword
  criterion rather than exposing a nested boolean-expression builder.

- **Test Management two-pane specification tree, project dashboard and
  copy-wizard composition (delta D20 phase 3, UIX-09/12/17/19/20,
  PRJ-10, MIL-06).** The specification screen now uses the wide two-pane
  pattern instead of a stack of suite cards: nested suites and root-level
  cases render in an ARIA tree with expand/collapse controls, keyboard
  navigation, direct and child-inclusive case counts, filtered totals and
  root cases in the same hierarchy. Server-side text/status/type/
  importance/keyword filtering keeps matching cases visible together with
  their ancestor suites, while a client-side tree filter gives immediate
  narrowing without another request. Selecting a suite or case opens a
  detail pane whose links preserve the active filters; suites show origin,
  rich description/details, attachments and their direct cases, and cases
  show identity, status, origin, summary, preconditions and steps with an
  Open full detail action. Create-suite/create-case, edit-or-move-suite
  and delete-suite forms are modal dialogs rendered by the server and
  operated by the shared CSP-safe script — no inline handlers — with
  Escape/backdrop close, focus trapping and focus return. The shared tree
  script is loaded only for project-scoped TM pages and now lets link
  rows activate normally with Enter while retaining arrow-key expansion.

  The project overview is now a real PRJ-10 dashboard rather than a
  placeholder. Metric tiles show total cases, approved cases, active
  plans, latest-build pass rate, open blockers and requirement coverage;
  token-based progress visualisations cover case status distribution,
  recent build pass-rate trend, requirement coverage, milestone state and
  per-plan progress. Tables summarise visible plan progress/open builds
  and the latest execution records with manual/automated origin chips.
  MIL-06 milestone chips link to their plans, expose state labels in text
  and are backed by the milestone table. Linked-project automation health
  includes active/broken/detached object-link counts, the latest finished
  Orchestrator execution outcome/time and linked release names/statuses
  when the user may access the counterpart project. Dashboard aggregation
  uses latest-effective execution semantics and a new bulk-loading helper
  for effective build results, avoiding per-case execution queries while
  preserving EXE-20/EXE-21 precedence.

  Specification, requirement and test-plan copy workflows now share a
  six-step visual indicator (select, target, options, preview, progress,
  report) with `aria-current="step"` across wizard, preview and report
  pages. Dry-run previews state clearly that nothing will change yet,
  keep the predicted counts per object type and decorate conflict,
  skipped and dropped outcomes/dependencies with warning chips. Copy
  reports show the same step context plus an accessible job-progress bar
  with work-item counts, percentage, live worker message and CSV download;
  copy history rows use the same compact progress visual. No schema
  migration is required.

  Implementation-phase checks passed under the memory cap:
  `tests/test_tm_ui_spec_dashboard.py` 6 passed (tree/count/detail/
  filtering/dialog-script contract, dashboard metrics/milestones/latest
  executions, copy steps/preview/report/history), template lint 3 passed,
  specification regression 10 passed, projects 11 passed, execution 8
  passed, delta execution view 8 passed, plans 7 passed, rich text 7
  passed, attachments 8 passed, copy engine 10 passed, cross-project copy
  13 passed, plan copy 15 passed and Link Bridge 11 passed; changed
  Python files compile and a direct Jinja parse accepted all TM
  templates.

  Final external verification on 2026-12-16 passed Python compilation of
  the changed files, parsing of all TM Jinja templates, the fresh-database
  alembic migration chain, and the memory-capped TM/module/workspace
  regression core: 298 passed in 231.35 seconds. The 333 warnings were
  the pre-existing SQLAlchemy/OpenSSL deprecations and test-collection
  notices. Finalize review corrected the detail pane's nested-suite
  subtree count and put the dashboard on the same wide content layout as
  the Test Orchestrator dashboard; because those small corrections
  post-dated the heavyweight run, they were re-verified with py_compile,
  focused Jinja parses, tests/test_tm_ui_spec_dashboard.py (6 passed in
  3.95s), and the template-lint plus specification regression pair
  (13 passed in 6.78s). Caveats: browser behaviour is covered by
  markup/script contract tests rather than a browser runner; the dashboard
  is navigation-refreshed rather than live-polled, and its trend/status
  visualisations are semantic progress bars in this phase while chart-asset
  integration remains later work; bulk specification
  operations, requirements-tree composition, role/theme render matrices
  and screenshot acceptance remain later Delta/final-acceptance work.

- **Test Management unified project navigation and keyboard-operable
  two-pane execution screen (delta D20 phase 2, UIX-01/02/06/10/15/19,
  EXE-01/02/10).** Every project-scoped Test Management page now renders the
  same project header instead of ad-hoc back links: the project code and name
  with lifecycle status, a `nav` tab bar labelled "Project areas" whose active
  tab is exposed through `aria-current="page"`, and a breadcrumb trail of
  project → area → object → page computed centrally. A context processor in
  `tm/routes.py` maps every TM endpoint with a `project_id` to its area —
  Overview, Specification, Requirements, Plans, Executions, Reports,
  Keywords, Platforms, Inventory, Members and Settings — honouring project
  options (areas hidden when the option is off), while the fixed permission
  matrix continues to gate the actions those areas expose. Feature templates
  can no longer drift back to divergent navigation because the shell is
  rendered once in `base.html`; roughly forty project templates had their
  legacy `← back` links removed.

  Three new project-level landing pages back tabs that previously had no
  sensible target: `/projects/<id>/executions` is an execution launchpad
  listing visible plans with their current build and direct Open
  execution/Workload actions, `/projects/<id>/reports` indexes plan reports,
  requirement coverage and generated documents, and
  `/projects/<id>/settings` consolidates project facts, edit/lifecycle
  administration, custom fields, inventory, copy history and Orchestrator
  links behind the existing capabilities. Visibility and lifecycle rules are
  unchanged — private-project non-members still receive 404 and closed or
  archived projects stay read-only.

  The execution screen was recomposed as the EXE-01/02 two-pane layout: a
  scrollable case list on the left (selection checkboxes, keyword, effective
  result chip and per-entry `aria-current` state) and a sticky run panel on
  the right showing the selected case's immutable content, steps, execution
  history for the context, notes textarea and large Passed/Failed/Blocked/
  Skipped result buttons. Deep links carry `?case=<id>` so any entry is
  directly addressable, and filter state is preserved across navigation.
  EXE-10 keyboard operation is implemented without inline handlers in the
  shared CSP-safe script: ArrowUp/ArrowDown move through the entry list,
  `p`/`f`/`b`/`s` activate the matching result button, `n` jumps to the
  next not-run case and `?` toggles the keyboard help panel; shortcuts are
  ignored while typing in inputs or editable content. After saving, the
  server computes the next not-run case in plan order (wrapping once,
  honouring ACC-32 assigned-only visibility so restricted testers are never
  moved to unassigned entries) and selects it, so a tester can execute an
  entire plan without touching the mouse. Notes are autosaved as
  best-effort local drafts keyed per case/build/platform, restored after
  accidental navigation, and cleared only when the server confirms a save
  through a redirect marker — validation errors never erase typed work.
  Bulk execution keeps its confirm-audited flow with a live selection-count
  bar. New token-based stylesheet sections cover the project header,
  breadcrumbs, execution layout/list/run panel and responsive collapse.

  Implementation-phase focused checks passed under the memory cap:
  `py_compile` of changed Python modules; a direct Jinja parse accepted all
  138 templates; the new `tests/test_tm_ui_execution.py` passed 5 tests
  (unified header/active tab/no-back-links across ten area pages,
  breadcrumbs on object pages, two-pane and keyboard contract markers,
  record-and-advance flow); regressions passed sequentially —
  `tests/test_tm_template_lint.py` 3 passed, `tests/test_tm_execution.py` 8
  passed, `tests/test_tm_delta_execution_view.py` 8 passed,
  `tests/test_tm_requirements.py` 15 passed, `tests/test_tm_reports.py` 5
  passed and `tests/test_tm_copy_engine.py` 10 passed. The first external
  verification run caught that replacing the old project tab bar had dropped
  the visible Generated documents entry point; the repair restored a Project
  outputs section on the overview linking to generated documents and the new
  Reports area. Final external verification on 2026-12-16 passed Python
  compilation of the changed Python files, parsing of all TM Jinja templates,
  the fresh-database alembic migration chain, and the memory-capped
  TM/module/workspace regression core: 292 passed in 220.92 seconds. The 333
  warnings were the pre-existing SQLAlchemy/OpenSSL deprecations and
  test-collection notices. Remaining D20 work: two-pane specification tree
  and dashboard composition (T19), role/theme rendering and the UIX-23/24
  screenshot acceptance sets; keyboard behaviour itself is exercised through
  markup contract tests rather than a browser runner.

- **Test Management template conformance lint and the first Delta D20 UI
  correction pass (UIX-23, UIX-15, finding F1/F6).** The new focused
  `tests/test_tm_template_lint.py` acceptance suite statically inspects every
  Test Management template against the bundled stylesheet: literal and
  conditional class tokens must exist in `app.css`; the finite dynamic class
  families used for milestone states, priority classes and
  execution result chips/rows are reviewed explicitly and every expansion must
  exist; unbounded Jinja class expressions fail rather than silently bypassing
  the lint. A second acceptance check rejects inline event handlers, inline
  styles and inline scripts across TM templates, including attributes split
  across lines, and a behaviour-contract check verifies that the shared
  CSP-safe script implements the replacement data-attribute mechanisms. The
  inspected set also covers the TM-specific management-link partial embedded
  in Orchestrator project pages; its legacy link-state badges now use the
  same finite success/warning vocabulary.

  The template vocabulary now follows the existing design system instead of
  accumulating undefined compatibility names: `btn-primary`, `btn-secondary`,
  `btn-danger` and `btn-sm` became the existing `button primary/secondary/
  danger sm` modifiers, TM tables use `data-table`, inline action forms use
  the standard `inline` class, and the old `badge-pass`/`badge-danger` names
  became the existing `badge success`/`badge danger` semantics. The small
  component vocabulary that TM legitimately needed is now defined once in the
  stylesheet with design tokens — monospace identifiers, page header rows,
  card and form grids with width variants, project link tabs, warning/default
  flash variants, attachment panels, choice rows, compact/uppercase inputs,
  muted and alert rows, depth indentation, export bars, printable documents,
  diff blocks and execution rich/step input layout. Print table rules cover
  the standard `data-table` as well as the legacy Orchestrator table class.
  No schema migration or runtime dependency was needed.

  All sixteen inline event handlers were replaced with CSP-safe declarative
  behaviour: destructive/audited forms use the existing `data-confirm`
  helper, automatic report/report-member/plan-urgency submission uses the new
  delegated `data-submit-on-change` handler with `requestSubmit` fallback,
  and browser printing uses delegated `data-print`. All thirty-four inline
  style attributes were replaced with the reusable classes or `data-depth`
  indentation selectors above. Result-chip macros no longer accept arbitrary
  caller-supplied class expressions; the one earlier-build modifier is an
  explicit finite conditional class. Implementation-phase focused checks
  passed: `py_compile` of the new test module; a direct Jinja parse check
  accepted all 66 linted templates; `tests/test_tm_template_lint.py` 3
  passed in 0.14 seconds; representative regressions passed sequentially
  under the memory cap — `tests/test_tm_projects.py` 11 passed,
  `tests/test_tm_specification.py` 10 passed, `tests/test_tm_execution.py` 8
  passed, `tests/test_tm_reports.py` 5 passed,
  `tests/test_tm_delta_execution_view.py` 8 passed,
  `tests/test_tm_storage_destinations.py` 11 passed and
  `tests/test_tm_link_bridge.py` 11 passed. Final external verification on
  2026-12-16 passed Python compilation, TM Jinja parsing, the fresh-database
  alembic migration chain and the memory-capped TM/module/workspace
  regression core: 287 passed in 205.90 seconds. The 324 warnings were the
  pre-existing SQLAlchemy/OpenSSL deprecations and test-collection notices.
  Role/theme rendering and the screenshot acceptance portions of UIX-23
  remain part of the later D20/final acceptance work.

- **Test Management issue tracker integration with administrator-managed
  reusable connections, execution issue linking/creation, outage-tolerant
  synchronisation and linked-issue reports (main spec §7.13 ISS-01..07,
  EXE-12, REP-03/10/35/37).** The additive `t2u3v4w5x6y7` migration
  introduces issue tracker connections and local issue-link rows plus the
  nullable project connection assignment. Administrators can configure any
  number of named connections in Test Management administration, choose the
  version-1 link-only or generic REST/webhook adapter type, set base and
  issue/create/lookup URL patterns, and configure JSON field mappings.
  Credentials are selected only by reference name from the existing protected
  credential store; secret values are never accepted, rendered, copied into
  TM settings, audit rows or operational logs. Connections can be deactivated
  without deleting project assignments or historical links.

  A project can assign at most one active connection while the existing
  per-project Issue tracker option controls whether the area exists at all.
  Switching the option off hides linking actions and REP-37 without deleting
  links or assignments, and closed/archived projects remain read-only. The
  fixed `issues.link` matrix capability is enforced for every mutating link
  action with ACC-31 plan-role overrides, private-project non-members and
  plan-restricted members still receive 404, assigned-only tester restrictions
  are applied
  to execution deep links and execution-provenanced link display, and
  unlink/retry actions use same-application return targets.

  From a Failed or Blocked execution, permitted users can link an existing
  issue by external ID or, when the REST connection has a create endpoint,
  create a new remote issue. Creation is pre-filled from the immutable case
  version and execution context — case title, steps, actual-result notes,
  build, platform and an external back-link — while remaining editable before
  submission. Link rows are execution-provenanced local metadata and never
  alter immutable result history; duplicate execution/connection/external-ID
  combinations are rejected atomically, unlinking affects only the local
  association, and administrator deletion of an execution removes its local
  link rows before the execution row.

  The link-only adapter builds safe browser URLs from the configured pattern.
  The generic REST adapter resolves credential references at call time as
  Basic (`user:password`) or bearer authentication, uses bounded timeouts,
  validates rendered http(s) URLs, maps configurable creation payloads and
  dotted response paths, and exposes a Python adapter registration interface
  for future tracker-specific plugins. Lookup synchronisation stores the
  remote summary/status/display URL when available. Tracker outages never
  enter the result-recording path: failed lookups leave the local link stored
  with a visible synchronisation warning, write redacted operational-log
  events correlated to project/execution, and explicit retry actions update
  the attempt counter and log successful recovery. Remote creation failure is
  reported without creating a misleading local link.

  Linked issue ID, summary and tracker status are rendered in execution
  history, case detail, REP-03 failed/blocked rows, REP-10 execution history
  and the REP-35 full-test matrix, including generated/exported report rows.
  The new REP-37 Issues per case report lists each plan case with the count
  and deduplicated list of linked issues provenanced to that plan, is hidden
  when the project option is off, participates in the normal REP-20 export
  formats and is exposed through the existing permission-checked report JSON
  API. External verification passed on 2026-12-16: Python compilation of all
  changed Python files, TM Jinja template parsing, a fresh-database alembic
  migration chain, and the memory-capped TM/module/workspace regression core
  (284 passed in 211.96 seconds; warnings were pre-existing deprecations and
  test-collection notices). Finalize review then confined case-detail issue
  management controls to the execution surface so aggregate case rows cannot
  offer actions whose exact ACC-31/32 plan permission is different; focused
  re-verification passed with Python compilation, Jinja parsing and
  `tests/test_tm_issue_tracker.py` (10 passed in 9.18 seconds, 30 warnings).

- **Test Management REST API with self-service expiring tokens, stable
  external result intake, generated OpenAPI and mandatory-dry-run copying
  (main spec §7.17 API-01..06, delta CPY-13).** The additive
  `o7p8q9r0s1t2` migration introduces TM-specific API token rows separate
  from the existing Test Orchestrator CI/CD credentials. Users permitted by
  the fixed TM matrix create tokens only for themselves, choose expiry and
  an optional read-only ceiling, see the bearer secret exactly once, and can
  inspect created/expiry/last-use/revocation metadata or revoke tokens
  immediately. Only SHA-256 digests are stored; token administration and mutating API operations are audited.
  Administrators control installation-wide API enablement, default token
  expiry and the per-token rate limit from new TM REST API settings, while
  token owners can reach self-service management from the TM home page.

  The JSON-only `/tm/api/v1` surface is bearer authenticated and CSRF
  exempt, and every request re-evaluates the owning user's current TM
  access, private/internal project visibility, membership role, per-plan
  role overrides, assigned-only tester visibility and module state rather
  than widening authority through the credential. It exposes
  read/write access to projects, specification suites and versioned test
  cases, requirement specifications/groups/versioned requirements, plans,
  pinned plan entries, builds, immutable executions, server-computed reports
  and copy-run history. Validation, filtering, page/per-page pagination and
  one consistent `{error:{kind,message,details}}` response shape apply across
  the surface; rate limiting is per token. Writes retain browser invariants:
  project delete requires archival and the project code, closed projects and
  completed/archived plans are read-only, approved/versioned content follows
  immutable-version and change-note rules, result corrections use the EXE-08
  permission/grace logic, and hard deletes remain blocked where execution,
  coverage or history exists. Private-project non-members receive 404 and
  internal-project non-members remain read-only. Disabled module or project
  feature endpoints return the API's JSON module-disabled/not-found behavior
  rather than HTML or leaked data.

  `POST /plans/{plan_id}/executions` is the documented stable integration
  contract for automation tools and third-party runners. It validates the
  pinned case, open build, plan platform and active inventory item, accepts
  manual/automated origin, ISO timestamp, duration, notes and step results,
  and always appends an immutable execution record so latest-result and
  precedence semantics remain server-side. `PATCH` on an execution is only
  the audited correction path, not general mutable execution content.

  Copying is available through `POST /projects/{id}/copy` for specification,
  requirement and plan copy kinds. A `dry_run:true` call invokes the same
  dependency/conflict/already-copied planner as the wizard without changing
  either project and returns the outcome tree, counts, errors and a stateless
  HMAC confirm token. A mutating call must repeat the identical selection
  and options with that token, preserving mandatory-preview discipline in a
  stateless API. Small confirmed operations execute atomically in-process;
  operations above the existing threshold enter the same worker-backed queue,
  report progress and support creator/target-manager cancellation with
  rollback-before-commit. Read-only tokens may preview but never confirm.
  Copy reports remain available through permission-aware API history/detail
  endpoints.

  `/openapi.json` generates a downloadable OpenAPI 3 description from the
  registered routes and documents bearer authentication, errors, pagination
  and the result-intake schema; `docs/tm/TM_REST_API.md` is the product
  integration guide. External heavyweight verification passed on the
  implementation tree: Python compilation of the new/changed files, Jinja
  template parsing, the fresh-database alembic migration chain and the
  memory-capped TM regression core (274 tests passed in 196.44 seconds;
  warnings were pre-existing datetime/dependency deprecations). Finalize
  review additionally gated the TM home-page API-token link so it renders
  only for users whose fixed-matrix capability permits token ownership
  while the API is enabled; focused memory-capped re-runs passed
  (`tests/test_workspaces.py` 16 passed in 10.02 seconds,
  `tests/test_tm_api.py` 7 passed in 5.32 seconds).

- **Test Management attachment/generated-document storage destinations:
  existing local/mounted/S3-compatible backends, resumable checksum-verified
  migration, outage-safe deletion and health/backup visibility (delta D19,
  STO-01..13).** The additive `n6o7p8q9r0s1` migration records the storage
  destination on every attachment and retained generated document, tracks
  one-shot generated-file deletion, and adds durable storage migration,
  migration-item and byte-deletion tables. Existing rows receive the
  additive `local` server default, preserving the previous product-data
  directory location without rewriting files. TM still stores only metadata
  in its own schema; file bytes now go through the existing Test
  Orchestrator artifact-store backends, configuration rows, credential
  references and connection-test evidence rather than a parallel TM storage
  engine. Credential values are never copied into TM settings, logs or the
  backup manifest.

  Administrators get a Test Management storage-settings page with separate
  system-wide attachment and generated-document destinations. The default
  remains local product data; generated documents default to the attachment
  destination. Only existing, non-retired destinations that have passed
  their connection test are selectable, while every file row stores the
  destination that actually holds its bytes so changing the setting affects
  new files only and historical downloads remain routed to the old
  destination. Uploads, generated reports, copied automation evidence and
  copied project attachments write only to the configured destination —
  there is no silent local fallback. Storage keys are server-generated,
  project-grouped and filename-independent (`project/tm/object` before any
  destination prefix); downloads continue through the existing permission
  checks and never use public or pre-signed URLs. Upload validation and
  size/type policy still run before writing, and request-path backend I/O
  is bounded by the shared storage timeout pool.

  Storage outages now have explicit semantics: uploads and generation fail
  with a retry hint, downloads/thumbnails return a clear temporary-
  unavailability response, missing objects remain ordinary 404s, and
  unreachable stores are operationally logged and surfaced in System →
  Health instead of being misread as absent files. Copying between projects
  creates independent objects at the currently configured destination. It
  uses server-side copies where the backend supports them and bounded
  temporary-file streaming otherwise; either path verifies size/checksum,
  rollback compensation deletes through the correct destination, and
  unavailable source files are dropped into the copy report rather than
  silently shared or misrepresented. Result-intake key-artifact copying uses
  the same validated/checksummed attachment path.

  The optional migration job is queued and executed by the existing worker
  in bounded batches without starving execution dispatch. It can move
  attachments and, at administrator choice, retained generated documents;
  every item is copied, read back and checksum/size-verified before its
  metadata destination is switched. Old-copy removal happens only when the
  administrator selected remove-after-verification and only after that
  commit. Interrupted jobs resume from durable per-item state, explicit
  resume retries failed/skipped files without recopying verified files,
  cancellation stops at file boundaries, and the detail page exposes
  progress, per-item source/target keys, checksums, errors and final JSON
  counts. Direct attachment deletion, specification/project deletion and
  one-shot generated-document cleanup use durable retryable byte-deletion
  state or cleanup passes; failures stay visible in operational logs and
  health instead of being ignored. Readiness/maintenance now reports both
  records missing files and unmatched TM-shaped file candidates, while
  deliberately retained migration sources and queued deletions are explained
  rather than false-positive orphans; unmatched keys on shared object stores
  are never auto-deleted.

  Backup/restore pages and the encrypted backup manifest record non-secret
  destination configuration and credential reference names. When an
  external object-store destination is configured, the UI and manifest warn
  clearly that object bytes are outside the archive and bucket versioning or
  replication remains the administrator's responsibility. The backup
  container remains the existing bounded settings format: it records the
  configuration but does not embed attachment/document object bytes for any
  destination, so local/mounted byte protection remains the responsibility
  of instance or mounted-storage backup rather than the settings archive.
  Switching either module off leaves stored objects untouched; the worker
  does not process TM migration/deletion work while the TM module is
  disabled.

  External verification on 2026-12-16 passed before a finalize-only
  module-visibility correction: Python compilation passed for the changed
  migration, storage backends/services/jobs/routes, attachment, document,
  copy, intake,
  dispatcher, evidence, backup and focused test modules; every Test
  Management template parsed as Jinja; the additive migration chain applied
  cleanly on a fresh database; and the memory-capped TM regression core
  passed 266 tests in 186.42 seconds (285 warnings only), including the 11
  focused storage-destination tests. Earlier sequential implementation
  checks also passed `tests/test_tm_storage_destinations.py` (11),
  `tests/test_tm_attachments.py` (8), `tests/test_tm_copy_engine.py` (10),
  `tests/test_tm_documents.py` (8), `tests/test_tm_result_intake.py` (12),
  and `tests/test_tm_projects.py` (11). Caveats: S3-compatible behavior is
  covered with the focused in-process fake client rather than a live bucket
  or mounted-share outage; migration progress uses the existing worker
  sweep rather than a separate daemon; execution-evidence retention remains
  an operator-invoked Test Management pruning pass rather than being merged
  into the per-Orchestrator-project retention sweep; evidence-retention
  deletion failures remain eligible for the next operator-invoked pruning
  pass; and the settings backup does not embed object bytes as described
  above. The finalize-only correction hid and server-side gated the TM
  storage settings/health surfaces while the TM module is off (OFF-01 /
  INF-18); after it, py_compile passed for `system/routes.py` and
  `tests/test_modules.py`, and `tests/test_modules.py` passed 14 tests in
  7.84 seconds with the settings and health pages rendered in both module
  states.

- **Test Management ↔ Test Orchestrator Link Bridge phase 2: automated
  result intake, precedence resolution, evidence provenance, REP-12
  automation coverage and REP-13 release readiness (main spec §8.5/§8.6,
  LNK-15, LNK-27, LNK-32/34/35, LNK-40..49, EXE-21, SYN-06, STA-02).**
  The additive `m5n6o7p8q9r0` migration adds automation provenance to TM
  execution records and creates durable `tm_result_intake_runs` /
  `tm_result_intake_items` ledger tables. Intake runs retain mode, actor,
  status, target plan/build, error text and projected/updated/skipped/
  unmapped/error counts; item rows retain the exact Test Orchestrator
  execution/result identity, discovered inventory identity, management
  case/execution projection, action, message and metadata payload. The
  uniqueness key uses an empty-string sentinel for unmapped rows because
  SQL NULLs do not deduplicate portably. Cross-workspace execution and
  result identifiers remain typed references without hard foreign keys,
  so retention and module state on either side still cannot cascade into
  the other workspace.

  Manual publish is available from the linked Orchestrator execution page
  and from the TM result-intake page. The user chooses a finished terminal
  execution plus a plan/build target, sees which parsed results map to
  which management cases, and only then publishes. Publication validates
  the active project pair, execution module settings, open/active build
  state and target consistency, then projects TO results into automated
  TM execution records. Projection identity is the stable logical result
  triple (case reference, class/name and iteration), not the mutable
  per-attempt database row, so a late retry updates the existing
  projection instead of duplicating it. Default mode projects only the
  final attempt while retaining attempt history in provenance; the
  per-link project-every-attempt switch writes separate attempt records
  and final-attempt ordering still selects the final row as effective.
  TO passed/failed/error/skipped/cancelled/timeout statuses map according
  to LNK-42, including the configurable error-to-blocked-or-failed switch;
  unknown statuses intentionally produce no TM record. Projected records
  carry the TO execution identifier, logical result key, attempt, times,
  duration, runtime/target, deep links to the execution, report and
  artifact archive, and the triggering-user-or-Orchestrator attribution
  selected in link settings. When copy-key-artifacts is enabled,
  result-mapped log/screenshot/video/HAR artifacts are copied into the
  existing checksum-verified, permission-checked TM attachment storage,
  subject to the existing TM attachment type/size policy;
  copy failures are recorded as metadata but never suppress the
  authoritative automated result, and artifact filenames carry the source
  artifact id so republication does not duplicate evidence. Multi-platform
  plans store copied-evidence references per platform execution row.

  Unmapped results never block intake. The durable intake item is visible
  in the run detail and offers one-click remediation: link the confidently
  identified Orchestrator inventory item to an existing management case or
  create a draft automated management case, add it to the target plan when
  needed, create the validated object link and republish the same intake
  idempotently. The original unmapped projection row is consumed rather
  than left as a duplicate, while historical runs remain inspectable.
  Failed or partial intakes can be retried from the run detail; retry is a
  republication of the original execution/target and therefore updates
  current rows instead of appending duplicates. Intake publication,
  remediation and retry write audit and operational-log entries.

  Automatic mode is handled by the existing sequential worker loop as a
  bounded event-equivalent sweep. For active project links whose execution
  mode is automatic, terminal non-parent executions in the linked
  Orchestrator project are matched to an active release↔build bridge; the
  first writable linked build is preferred, while a closed/inactive target
  records an honest failed intake instead of silently dropping the event.
  A durable automatic-run marker prevents repeated worker ticks from
  projecting the same execution twice; manual publish/retry remains the
  explicit repair path after users fix links or targets. Worker failures
  roll back without starving ordinary execution dispatch.

  EXE-21 result precedence is now real configuration rather than a fixed
  latest-only rule. The installation project-options page provides the
  default latest/manual/automated/worst rule, and an active project bridge
  can override it in link settings. Effective-result selection first
  collapses immutable history to the latest row per origin, so manual or
  automated preference compares current facts rather than stale superseded
  attempts. Worst-wins ranks failed, blocked, skipped and passed in that
  order. The shared effective-result helper is used by execution views,
  existing reports, assignments, requirement/milestone rollups and the new
  readiness logic, keeping precedence consistent instead of implementing
  a one-off report-only rule.

  REP-12 automation coverage is available only for automation-enabled
  linked projects and reports active case automation links over the
  eligible non-obsolete case denominator, excluding cases explicitly
  flagged not automatable. Rows show linked automation paths, latest
  automated TM-side result and coverage percentage; CSV/export content is
  server-computed like other reports. REP-13 release readiness groups all
  active release↔build links by Orchestrator release and presents manual
  and automated sides without copying manual results into Orchestrator
  history. The manual side counts linked build execution units by manual
  origin only; the automated side collapses repeated executions/retries
  to effective TO results for terminal executions assigned to the linked
  release. The advisory verdict supports all-must-pass, independent
  manual/automated percentage thresholds, manual-only and automated-only
  rules. The report exposes failed/blocked open blockers, uncovered or
  not-passing requirements, and link-based manual-only/automated-only gap
  lists so asymmetric automation and plan coverage is visible. The
  Orchestrator release page shows a compact read-through readiness panel
  and a link to the full TM report when the user can view the linked
  management project.

  STA-02 and SYN-06 remain hard boundaries in the new link, intake and
  report surfaces: link reports disappear from menus and answer 404 for
  manual-only projects, disabled object types or either module being off;
  counterpart execution/test/release identities are replaced by
  permission placeholders there when the user lacks access to the linked
  Orchestrator project, including CSV/export rows; TO panels likewise
  appear only when the user can view the TM counterpart.

  External verification on 2026-12-16 passed without finalize-phase code
  corrections: Python compilation of the changed migration, service,
  route, report, dispatcher and test modules; Jinja parsing of the TM and
  changed portal templates; a fresh-database alembic migration chain; and
  the memory-capped TM regression core, 255 passed in 182.71 seconds
  (283 warnings only: existing datetime/WTForms deprecations plus the
  known pytest collection warning for the imported TO `TestResult`
  model). Caveats: automatic intake is the worker sweep described above
  rather than a direct synchronous execution-completion callback or the
  final internal-event design; LNK-42 uses the fixed baseline mapping
  with the configurable error-to-blocked-or-failed switch, not yet a
  fully editable status-mapping table; attempt history and provenance are
  stored with projected records, but the ordinary TM execution-history UI
  does not yet render the full structured automation payload; REP-13 is
  scoped to executions assigned to the release and uses link-based gap
  lists, while exact mutable ReleaseItem suite/collection membership
  filtering and release-scope-versus-plan-scope comparison remain
  acceptance-hardening work; copied evidence is limited to artifacts
  already mapped by Test Orchestrator to the projected result; advanced
  auto-match assistants, searchable multi-select pickers, release-status
  propagation and combined progress synchronization remain later work
  outside this vertical slice.

- **Test Management ↔ Test Orchestrator Link Bridge phase 1: reversible
  project links, typed object links, permission-aware panels and link health
  (main spec §8, LNK-01..07, LNK-10..15, parts of LNK-20/60..64, SYN-01/03/06,
  STA-01..05).** The additive `l3m4n5o6p7q8` migration introduces
  `tm_project_links`, `tm_object_links` and append-only `tm_link_events`.
  Project links are optional one-to-one bridges, carry their state, actor,
  timestamps, detach metadata and JSON link settings, and remain stored when
  either module is switched off. Object links are typed references with
  Active/Broken/Detached state, reason, ignore marker, verification time and
  history. There are deliberately no hard foreign keys from these rows into
  Orchestrator object tables; the TM-side service resolves typed IDs through
  the existing models at display and verification time, so deletion,
  retention and module state on either side can never cascade into the other
  workspace or silently drop link history.

  Project bridging is available in both directions required for this slice:
  an unlinked automation-enabled TM project can select an accessible
  Orchestrator project, while an Orchestrator project can link an existing
  management project or create a pre-filled management project with the default requirement
  specification and the creator as Test Manager. The service validates
  current Orchestrator project access, rejects read-only projects and keeps
  creation inside an explicit user action. Nullable unique active-key columns
  also enforce one active claim per management or Orchestrator project at the
  database level without relying on non-portable partial indexes; project
  pickers hide already-linked counterparts and route-level integrity handling
  reports concurrent duplicate attempts as an already-linked validation error.
  Unlinking requires typing the
  exact number of object links that will become detached; no management or
  Orchestrator object is deleted. Re-linking the same project pair can either
  start fresh or restore detached object links after re-verifying that both
  endpoints still exist and still belong to that pair. Link settings cover
  the release/plan/case/execution type switches, manual/automatic modes,
  result precedence, automated-result user mapping, release verdict rule,
  error-status mapping and key-artifact copying option so phase-2 intake can
  consume durable configuration without another schema migration.

  The first object-link vertical slice covers TM Build ↔ TO Release, TM Plan
  ↔ TO Plan, TM Test Case ↔ discovered automated test, and TM Suite ↔ TO
  suite/collection/repository structure. Every create operation validates
  the object types and the exact linked project pair (LNK-14), rejects
  duplicates and disabled object types, and leaves a per-link history event.
  Suite/structure links enforce the specification's one-to-one cardinality on
  either side, while release, plan and automation mappings remain
  many-capable. Linking a manual management case does not silently change its execution
  type; the decision required by LNK-23 remains with the user and a visible
  history hint is recorded instead. Automation link rows read live
  Orchestrator display data rather than copying it: the TM case panel shows
  the discovered path plus the latest direct execution outcome and finish
  time where available, with Open-in-Orchestrator navigation. Detached links
  are retained and visible as history rather than removed.

  Link panels are now present on the project dashboards and the linkable
  detail pages included in this slice: TM project, case and plan pages, and
  TO project, release, suite, collection and discovered-test pages. Panels
  appear only while both modules are enabled and the TM project opted into
  automation support. Users without access to the counterpart workspace or
  project see explicit permission placeholders instead of counterpart names
  or errors; object pickers likewise disappear when the user's Orchestrator
  project access is revoked. The central TM Links page exposes object-link
  creation, settings, detached history, link events, and the LNK-63
  unlinked-object inventories for management cases without automation links
  and Orchestrator tests without management cases. The fixed TM permission
  matrix is unchanged: visibility remains project-scoped and link mutation
  requires Admin/Test Manager plus an editable project; changing mirrored
  link settings additionally requires current access to the linked
  Orchestrator counterpart.

  Link health is an explicit state-repair surface rather than a silent
  cleanup job. A per-project Check now action verifies every non-detached
  object link for missing counterparts, obsolete management cases and
  objects outside the project pair; broken links carry the reason and can
  become active again when a later verification succeeds. Ignoring a known
  break acknowledges it without deleting it: the row remains inspectable and
  can be unignored, while dashboard broken counts show only unignored breaks.
  The health page lists broken rows with their visible reason, shows verification time and
  detached history, and provides bulk re-verify, ignore/unignore and unlink
  actions under the existing permission checks. Project/object creation,
  settings changes, breaks, restores, unlinks and health checks write TM
  link history, audit events and operational-log entries. External
  verification passed on 2026-12-16 before two finalize-only
  template corrections: Python compilation of the changed link,
  portal-route, migration and test files; parsing of all TM Jinja templates;
  a fresh-database alembic migration chain; and the TM regression core with
  243 tests passed in 169.97 seconds (256 warnings only, deprecations). The
  finalize corrections fixed the detached-link timestamp display and removed
  an overclaim that a scheduled health-check job already exists; after them,
  TM and portal Jinja parsing passed and `tests/test_tm_link_bridge.py`
  passed 11 tests in 7.31 seconds (14 warnings only). Result-projection
  links, automated result intake, precedence application, automation
  coverage metrics, release-readiness rollups and scheduled/event-driven
  synchronisation remain the explicitly sequenced phase-2/T13 or later work;
  advanced automation creation, searchable/multi-select picker and
  auto-match assistant workflows are likewise outside this vertical slice.

- **Document generation and REP-20 output formats: specification documents,
  branded report exports, Office/PDF/mailable output and worker-backed large
  artifacts (delta 1 — D12, DOC-01..03, REP-20).** Test specification
  documents can now be generated for the whole project or for selected
  suites; selecting a suite includes its descendant suites and cases. The
  generation form exposes the required content options independently: summary,
  preconditions, steps, expected results, postconditions, keywords,
  requirement coverage references, enabled specification-visible custom
  fields, suite/case/step attachment lists and copy-origin references, plus a
  table-of-contents switch and English, German or Hungarian document headings.
  Requirement specification documents use the same export machinery, carry
  their scope, grouped requirement content, revision-aware coverage links and
  relations, and remain available from the existing printable-document entry
  points. Structured content is built once in a format-neutral representation
  so all formats present the same data; Markdown rich text continues through
  the centralized safe renderer rather than introducing a second HTML path.

  Every report on the plan report page can now be exported as single-file
  HTML, PDF print layout, CSV, Excel workbook, Word document or mailable
  HTML. Exports preserve the currently applied report criteria, including
  the expanded criteria of a saved REP-34 filter set. Legacy GET CSV links
  remain synchronous for compatibility, are audited like every other export,
  and create a retained artifact only when keep-generated-documents is on.
  Other formats are POST-only so crawlers cannot create persistent artifacts
  or background jobs. CSV output remains the machine-readable row format and
  is formula-injection guarded; Excel output likewise guards formula-leading
  text while preserving real numeric cell types. Word output uses print
  margins and landscape orientation for wide tables, Excel workbooks include
  metadata/data sheets, freeze panes and filters, and PDF output uses the
  validated packaged DejaVu fonts, dynamic portrait/landscape orientation,
  repeating table headings and wrapping cells rather than silently truncating
  content. Mailable HTML uses inline table/text styling and no scripts. No
  new third-party dependency was introduced: the implementation reuses the
  already pinned and vendored fpdf2, python-docx and openpyxl packages, so
  the INF-04 justification is dependency reuse rather than a new package
  approval.

  Administrator document settings now provide company name, copyright text,
  confidentiality statement, the background threshold and the
  keep-generated-documents retention switch. Branding appears in the headers
  and footers of generated document formats and report exports, and the
  browser report/requirement-document print views carry the same print-only
  markings. Raw CSV intentionally remains free of print furniture because it
  has no header/footer representation and must stay machine-readable.
  Generated downloads are attachment-only, no-store, nosniff responses; HTML
  downloads additionally receive a restrictive content-security policy.
  Filenames are normalized, document checksums and sizes are recorded, and
  downloads remain permission-checked rather than public storage links.

  Large outputs are queued through the existing worker loop using the
  additive `a4b5c6d7e8f9` migration and `tm_generated_documents` table. The
  worker atomically claims queued rows, pauses them while the Test Management
  module is switched off, revalidates the creator's current project and plan
  visibility before rebuilding the payload, writes generated bytes
  crash-safely, records failures without starving execution dispatch and
  logs operational errors. A project-level generated-document list and detail
  page expose status, format, size, checksum, retention and permission-scoped
  download. When retention is off, worker temporary files are removed after
  the first successful download and the artifact enters a terminal
  downloaded state; when retention is on, synchronous and worker artifacts
  remain downloadable repeatedly. Document generation, queueing, completion,
  export, download and settings changes write audit entries. External
  verification on 2026-12-16 passed on the implementation tree before the
  finalize-only legacy-CSV audit correction: Python compilation of the
  changed files, Jinja template parsing, a fresh-database alembic migration
  chain, and the TM regression core with 232 passed in 156.08 seconds (242
  warnings only, including the 8 focused document tests). After that small
  correction, `py_compile` of `report_routes.py` and the document tests
  passed again and `tests/test_tm_documents.py` passed 8 tests in 5.91
  seconds (16 warnings only). Storage currently uses the same
  permission-checked local instance baseline as the attachment slice;
  selection of existing local/mounted/S3 storage destinations and the
  resumable migration facility remain the explicitly sequenced D19/T14 work.

- **Reports and metrics additions: grouped metrics, configurable query
  metrics with saved filter sets, full-build matrix and milestone reporting
  (delta 1 — D11, REP-30..35, REP-38, REP-22 filter presets, EXE-33).** The
  plan report menu now includes dedicated REP-30..35 server-computed reports
  alongside the existing milestone report. Metrics by top-level suite roll
  child-suite cases up to their root suite while keeping suite-less cases
  explicit; keyword metrics group cases by every assigned keyword and state
  that multi-keyword cases contribute to each group; tester/owner metrics
  separate the executing tester from the case owner; build metrics show one
  column per build with count/total/percentage cells. All grouped metrics use
  immutable latest-wins execution records for the exact case, build and
  platform combination, exclude inactive builds by default unless the report
  option includes them, and state the counting rule on the page. Where a plan
  has platforms the report counts one transparent execution unit per required
  platform rather than inventing an undefined cross-platform aggregate.

  REP-34 is now a configurable query-metrics report with composable keyword,
  case-owner, executing-tester, suite-branch (including descendants), build,
  platform, priority-class and enabled case-custom-field/value filters. It
  returns both status counts with percentages and a permission-scoped result
  list containing identifier, title, suite, owner, priority, result, tester,
  keywords and notes. Saved filter sets are project-scoped named presets
  backed by the additive `f0a1b2c3d4e5` migration and the new
  `tm_report_filters` table. Presets store only whitelisted filter criteria,
  never report results; loading one re-computes against current data and
  project/plan visibility. Because they are shared project configuration,
  creation, update and deletion require the existing Admin/Test-Manager
  plan-configuration capability, while users who may view the report can
  load them; save/delete operations are audited and protected by CSRF tokens.

  REP-35 now renders a full test report matrix of every non-detached plan
  case against every included build. Each cell shows the latest result per
  platform, executor and notes from only the effective execution record;
  superseded executions remain visible in execution history but never affect
  matrix metrics. The matrix includes a linked-issues column so the later
  issue-tracker slice (T16) can populate links without changing report
  structure; until that integration exists the column renders an explicit
  empty state rather than fabricating issue data. The report and all new
  metric tables remain browser-viewable, printable through the existing print
  action and CSV-exportable, and report CSV output now applies the same
  spreadsheet formula-injection guard as execution exports. Build filter
  values are validated as plan-scoped and inactive builds cannot be read
  through crafted report URLs unless inclusion was explicitly requested.

  The REP-38 milestone report remains integrated in the same report menu and
  is covered by the focused report tests: it displays each milestone goal's
  state and backing completion numbers for the selected build. Focused
  implementation feedback passed for `tests/test_tm_delta_reports.py`
  (7 tests), `tests/test_tm_reports.py`, `tests/test_tm_coverage_reports.py`,
  `tests/test_tm_delta_milestones.py` and
  `tests/test_tm_delta_builds_time.py`. Final external verification on
  2026-12-16 passed Python compilation of the changed files, Jinja template
  parsing, a fresh-database alembic migration chain and the TM regression
  core: 224 passed in 149.66 seconds (226 warnings only), including the 7
  focused delta-report tests. Remaining explicit boundaries: charts
  are T21, generated Office/PDF document formats are T11 output-format
  work, issue linking and REP-37 depend on T16, and scheduled e-mail delivery
  of presets remains the optional later scheduling facility.

- **Copy engine phase 3: test-plan content modes, empty-shell builds,
  milestones, copy history, background jobs and cancellation (delta 1 —
  D1/D16 phase 3, CPY-20..24, CPY-43, CPY-48, CPY-50..53, CPY-80..87,
  PLAN-05, REP-42).** Test plans can now be copied within the same project
  or to another Active project through the same mandatory wizard sequence
  used by specification and requirement copies: selection, target project
  and location, options, dry-run preview, explicit confirmation and stored
  result report. The plan list and plan detail page provide the push entry,
  the target-side pull entry can preselect a target project, and target
  choices remain limited to projects where the user has Test Manager
  plan-create rights while source access stays read-only. The wizard offers
  the three required content modes: **plan only** (attributes, custom-field
  values, attachments, platforms and milestones without cases), **plan with
  its test cases**, and **plan mapped to existing test cases**. New plans
  always receive a fresh target identifier, Draft status and an origin
  reference unless origin retention is disabled; origin provenance is shown
  on the plan detail page. Results, executions, step results, execution
  attachments, issue links and build comparisons are never copied, so every
  copied entry starts as Not run.

  Content mode b copies only the cases actually pinned in the source plan —
  not whole source suites — into the target specification. The user chooses
  between recreating just the required source suite chain beneath the chosen
  target suite (the default) or placing all copied cases flat in that suite.
  Latest-only copies contain the pinned source version as new version 1;
  full-history copies retain source version numbers. In both modes the new
  plan pins the version corresponding to the source-plan pin rather than the
  latest case version, including when an earlier copy is reused. Cases carry
  the phase-1/2 specification data, execution type and not-automatable
  flags; no Test Orchestrator automation is started. Content mode c creates
  no cases: entries are mapped to earlier copies identified by origin
  reference, or optionally to one unambiguous exact-title target case, and
  entries without a defensible case/version mapping are dropped and listed
  in the preview and report. Obsolete plan cases and superseded pinned
  case versions are allowed, visibly flagged, and can be excluded by option.

  Plan-copy options cover entry execution order and urgency (both default
  on), assignments (default off), empty-shell builds (default off),
  platforms (default on) and milestones (default on) with an optional whole
  day shift. Build shells copy only names, descriptions and release dates
  and are recreated Open/Active. Platforms are matched by name, created by
  default or dropped by option and are reported when the target project has
  platforms disabled. Assignments are copied only when their entry and
  build shell exist in the new plan and the assignee is a target-project
  member with execution rights; otherwise they are dropped with precise
  reasons. Copied plans keep planned dates, description, owner when the
  owner is available in the target, valid enabled custom-field values and
  independent plan attachments with Markdown references remapped. The
  preview is built by the same planner consumed by execution, including
  assignment/entry drop reasons and reused-case pinned-version validation.

  Copy reports are now a copy-history view for each project, restricted
  according to the delta permission matrix (Admin, Test Manager and Test
  Designer; creators retain access to their own job reports). Queued,
  running, completed, failed and cancelled operations show direction,
  status, counts, options, mapping rows, CSV download and progress. The
  additive `e9f0a1b2c3d4` migration extends copy runs with a durable
  selection/options payload, progress fields and cancellation state.
  Operations larger than the administrator-configured background threshold
  (default 200 objects, bounded by the existing maximum-operation setting)
  are queued on the existing worker loop rather than a new scheduler; the
  worker atomically claims one job, rebuilds the dry-run plan from current
  data, revalidates permissions and executes the normal single-transaction
  copy. Progress is visible as work-item counts through an instance-local
  sidecar while the atomic database transaction is still uncommitted, then
  the durable row is marked completed. Queued jobs can be cancelled before
  the worker claims them. Running jobs can be signalled by the creator or a
  target-project manager through a database flag plus a marker file that remains
  visible while SQLite is write-locked; cancellation is checked during item
  copying and again before commit, rolls back every database object,
  discards copied attachment bytes and leaves no partial result. Queued and
  running cancellations and execution failures are written to the
  operational log. REST API dry-run copying remains the later API slice
  (T15), and automation-link copying remains constrained by the later
  Orchestrator link bridge; execution type itself is copied and no automated
  run is ever started.

- **Copy engine phase 2: cross-project suites/cases and requirement copying
  with dependency matching (delta 1 — D1 phase 2, CPY-01, CPY-10/11,
  CPY-20..22, CPY-30..42, CPY-44..46, CPY-48, CPY-50..52, CPY-54,
  CPY-60..75).** Suite and test-case copies can now target any Active
  project visible to the signed-in user for which they have
  specification-create rights; requirement copies use requirement-management
  rights, users without the target capability receive 403 before any object
  or copy-run row is created, and closed or otherwise inactive targets are
  refused. Source projects remain read-only inputs. The target-project
  selector loads real target suite/specification/group locations, while the
  target-side “Copy from another project…” pull entry points open a readable
  source project's specification or requirement tree with the target
  preselected. Copy entry points are shown only when the user holds the
  matching create capability in at least one Active possible target project.
  The specification and requirement source browsers support text, status and
  keyword filters before items are ticked. Cross-project copies now default
  to resetting object status to Draft (within-project copies still default
  to keeping status), allocate fresh target identifiers, store the immutable
  origin reference unless disabled, and retain the phase-1 mandatory dry-run
  preview, explicit confirmation, per-run already-copied policy, name-conflict
  policy, latest-only or full-version-history modes, copy-valid-items versus
  atomic all-or-nothing mode, stored mapping report, CSV export, audit entries
  for both sides of a cross-project operation and immediate visibility in the
  target trees.

  Cross-project dependency matching is data-driven and reported item by item:
  keywords are matched by name in the target project, created by default or
  dropped by option; custom-field values are copied only when the target
  project uses custom fields and the field is valid and enabled there, with
  the Admin/Test-Manager-only option able to enable missing fields during the
  atomic operation; attachments are revalidated against the target settings
  and copied as independent files with Markdown `attachment:<id>` references
  remapped; requirement-coverage links outside the copied object set are
  dropped and reported by default or reused only when the exact-title target
  match is unambiguous. Users preserved as requirement owners are mapped only
  when that username is a member of the target project — otherwise the owner
  is dropped in the report and the copying user becomes owner as required.
  Platform matching is a plan-copy-only dependency (CPY-43) and therefore
  remains with the later plan-copy slice; plan-entry mapping likewise remains
  there. Opt-in automation-link copying remains tied to the later link-bridge
  slice because Test Orchestrator object links do not exist yet; automation
  links are therefore never carried by this phase, while execution type and
  the not-automatable flag are copied.

  Requirement copying is now a first-class wizard and engine operation
  (CPY-70..75). One or more requirement specifications, groups or individual
  requirements can be selected; specifications and groups include all their
  children. Copied specifications keep title, scope, type, status option and
  order; groups keep hierarchy, name and order; requirements keep title,
  description, type, status option, priority, owner subject to target
  membership, external reference, custom-field values, keywords, attachments,
  order and either latest-only or full version history. Target locations may
  be an existing target specification or group, or the project root, where
  loose content is placed in the target's first/default specification or a
  structural default specification is created as part of the same atomic run.
  The requirement tree now offers copy actions for specifications, groups and
  individual requirements (including ungrouped requirements) and displays
  read-only provenance for copied groups, which have no separate detail page.
  Already-copied specifications, groups, requirements and covering cases are
  detected through origin references and are reused by default, including on
  repeated composite copies, so structures, typed relations and coverage links
  do not duplicate. Requirement relations are re-created when both endpoints
  belong to the same operation, symmetric existing target relations are
  reused, and outside endpoints are dropped with precise report notes unless
  the exact-title option yields one unambiguous target requirement. The
  “copy covering test cases too” option copies every covering case into a
  chosen target suite or into a newly created suite named after the source
  requirement specification, then re-creates coverage links among objects of
  the same run; execution results and result-derived coverage are never
  copied. The composite requirement+case operation executes in one database
  transaction, and attachment bytes written before a failure are discarded
  with the rollback.

  The additive `d8e9f0a1b2c3` migration adds nullable origin-reference columns
  for requirement groups, an ordered-tree position for requirements, and the
  missing keyword-to-requirement association table. Requirement keyword
  assignment is now available on the requirement detail page, and keyword
  usage counts, merge and deletion handle both case and requirement
  associations so copied keyword data remains consistent. Plan-copy content
  modes a/b/c, empty-shell builds, milestones, platform matching, the enhanced
  copy-history view and background execution/cancellation above the configured
  threshold remain the separately queued D1 phase-3 slice (T09). REST API
  dry-run copying remains the later API row (T15), and the complete
  origin-reference search-criteria/saved-filter work remains T20; the current
  free-text case search already includes copied-case origin fields.

- **Copy engine phase 1: specification copy wizard, dry-run preview,
  provenance and copy reports (delta 1 — D1/D16 phase 1, CPY-20..22,
  CPY-30..46, CPY-50..52, CPY-54, CPY-60..65).** Test suites and test cases can
  now be copied within a project through a server-rendered wizard with the
  required sequence of selection, target location, options, mandatory
  dry-run preview, explicit confirmation and a stored result report. The
  specification tree and case detail page expose “Copy to…” only to users
  with specification-create rights; the target must be the same Active
  project in this phase, source objects are never modified, and closed or
  otherwise inactive targets are refused. Copying a suite preserves its
  descendant suite hierarchy, ordering and contained cases, with optional
  keyword/status filtering, suite-structure-only copies, root or suite
  target locations and an optional wrapper suite. Mixed selections of
  suites and individual cases are supported, and a within-project case
  copy defaults to the source suite as required by the replacement for
  the former duplicate action. Copied cases carry title, summary,
  preconditions, postconditions, ordered steps and expected results,
  importance, execution type, estimated duration, not-automatable flag
  and reason, keywords, enabled valid custom-field values and independent
  attachment copies; review comments and execution/results data are never
  copied. Markdown `attachment:<id>` image references are remapped to the
  new attachment ids so inline images remain object-scoped and
  permission-checked. Case copies support latest-version-only mode (the
  default, starting at version 1 with a change note naming the source) or
  full-version-history mode retaining version numbers, plus keep-status
  or reset-to-Draft choices; the copying user becomes owner and version
  author unless preservation of original author names is selected.

  The dry-run planner is the same engine consumed by confirmation, so the
  preview counts per object type and outcome match the stored outcome for
  deterministic inputs. It shows target name conflicts before copying and
  applies the chosen rule — the default `(copy)` suffix, skip, or allow
  duplicate names — while reserving names created earlier in the same run.
  Copies receive fresh target identifiers and immutable origin references
  containing source project code, source identifier or stable suite key,
  source version, copy timestamp, copying user and copy-run reference.
  Origin information is read-only on detail/tree pages, included in
  global search, and never implies live synchronisation. A second copy of
  the same source detects earlier copies through those origin references
  and defaults to reuse rather than creating duplicates; copy-again and
  skip are explicit per-run options. Keyword dependencies are matched by
  name and can be created or dropped with report notes, custom-field
  values are copied only when valid and enabled in the target (with
  project-option and validation failures reported as drops). The option
  that enables missing custom fields in the target project is shown only
  to Admin/Test Manager users and is enforced again server-side; other
  users receive the drop-and-report behaviour. Attachments are
  revalidated and stored as independent files or listed as skipped,
  and requirement coverage links are dropped by default unless the
  exact-title matching option finds one unambiguous target requirement.
  Operations are transactional in the default atomic mode: a mid-copy
  failure rolls back every created database object and removes any bytes
  already written for copied attachments, while the separate
  copy-valid-items mode permits intentional skips. The setting-backed
  `copy.max_objects` ceiling rejects oversized selections before work
  starts and the configured default name-conflict rule is honoured (the
  administrator-facing settings editor remains the later D17 slice);
  large-background-job execution and cancellation remain the D1
  phase-3 slice.

  The additive `c7d8e9f0a1b2` migration introduces `tm_copy_runs` and
  `tm_copy_items` plus nullable origin-reference columns on suites,
  cases, requirement specifications, requirements and plans for the later
  copy phases. Every completed immediate operation stores its
  source/target, structured options, counts and mapping table of source
  identifier to new identifier; failed atomic operations store the
  source/target, options and error state while their rolled-back item
  rows remain empty by design. The report is visible in the project's
  copy-report list, downloadable as formula-injection-safe CSV, and
  successful operations are audited; failures are also written to the
  operational log without leaving partial target objects. Cross-project
  dependency matching, requirement copy and the
  test-plan content modes/history/background-job execution remain the
  separately queued D1 phases 2 and 3 rather than being implied by this
  phase-1 engine slice.

- **Markdown rich text with live server-rendered preview (delta 1 — D15 /
  RTE-01..03, SEC-02, UIX-15).** Test Management now uses the product-owner
  selected Markdown-plus-preview option for rich text rather than adding a
  browser editor dependency. A central server-side renderer supports a small
  formatting subset — headings, paragraphs, unordered and ordered lists,
  block quotes, fenced code blocks, horizontal rules, emphasis, strong
  emphasis, strikethrough, inline code and links — and deliberately escapes
  raw HTML instead of ever treating it as markup. Link targets are limited
  to `http`, `https`, `mailto`, same-application absolute paths and anchors;
  `javascript:` and other active or unknown schemes degrade to inert visible
  text. Model validation canonicalises stored Markdown line endings and
  removes control characters without mutating printable source, keeping the
  stored format portable while the rendering boundary remains sanitised.
  Editable rich-text fields — suite descriptions/details, case summary,
  preconditions, postconditions and step action/expected text, requirement
  descriptions, requirement-specification scope, project, plan, milestone
  and build descriptions — now include a debounced live preview. The preview
  is produced by the authenticated `/tm/rich-text-preview` endpoint with the
  same renderer used for persisted display, so there is no second client-side
  Markdown implementation and no inline script; the shared deferred script
  only posts the textarea source and inserts the server-generated fragment.
  Inline images use an explicit `attachment:<id>` reference and render only
  when the reference names a stored image attachment of the exact object
  whose text is being rendered; foreign-object and external image URLs do
  not render. Image bytes and thumbnails continue to pass through the
  existing permission-checked attachment routes, and image attachment
  panels show the Markdown reference users can copy. The same rendering is
  applied on project, specification, case, plan, build, milestone,
  requirement and requirement-specification pages, in the manual execution
  view and run panel, in printable execution output and in the printable
  requirement-specification document, with compact inline rendering where a
  full block layout would break tables or dashboards. Presentation uses the
  existing design tokens and stylesheet, works in light and dark themes, and
  introduces no new runtime dependency or schema migration.

- **Execution view additions (delta 1 — D10 / EXE-01, EXE-30..32).** The
  manual execution view is now grouped as a suite tree with rolled-up
  per-suite counters and a current-build counter bar for Passed, Failed,
  Blocked, Skipped and Not run. Statuses are rendered as text chips with
  distinct symbols as well as colour, so they remain recognisable without
  colour; the same chips are used in the table, history, counters and
  printable output. Platformed plans now treat the platform selector as a
  real execution filter and default to the first plan platform instead of
  accidentally reading the null-platform result bucket. The filter bar
  covers the existing text, status, importance and suite criteria plus the
  delta-required identifier search, assignee (including “unassigned”),
  keyword, calculated priority class, cross-build latest result and
  inventory item. Filtering respects the fixed project/plan visibility and
  assigned-only Tester rules before counters or exports are produced.
  EXE-31 adds the opt-in “show latest result from earlier builds” display:
  the latest effective result from any earlier build for the selected
  platform is batch-loaded, shown as a distinct double-bordered “Earlier
  build · not counted” chip, and is never included in current-build
  counters. Build carry-forward display from BLD-03 remains available for
  builds that explicitly use it. EXE-32 adds a print-oriented HTML execution
  list and a CSV export, both honouring the active execution-view filters;
  CSV cells are formula-injection guarded. Every row also links to a
  single-case last-result print/export page in HTML or CSV containing the
  latest cross-build result for the selected platform, its result build,
  executor, origin, timestamp, duration, inventory item, notes and
  step-level actual results. Execution-list CSV rows carry both the
  selected-build result and the separate cross-build and earlier-build
  latest values so the semantics stay explicit. No schema migration
  is required because these additions use the existing execution,
  assignment, keyword, platform and inventory data.

- **Test Management attachments and evidence retention (main spec §7.12 —
  ATT-01..06, delta ATT-01).** Files can now be attached to suites, test
  cases, individual steps, requirements, plans, builds, executions and
  execution steps. Attachment panels are rendered directly on the
  specification tree, case, requirement, plan and execution pages, and a
  per-object attachment manager lists filename, detected type, size,
  SHA-256 checksum, uploader, timestamp and optional description. Bytes
  are stored outside the web root in the instance directory's local TM
  attachment store while metadata lives in the new additive
  `tm_attachments` table; the storage-path indirection and checksums are
  ready for the later D19 storage-destination migration work. Uploads are
  streamed to a temporary file with a configurable maximum size, checked
  by server-side content sniffing rather than client MIME type or file
  extension alone, recognize common image, document, text, archive and
  Office container signatures, and are hard-blocked when they are
  executable files or active browser content even if the configured
  allow-list is loosened, with common executable and script extensions
  hard-blocked as well. Administrators can configure allowed MIME types
  or wildcards, maximum size and the separate execution-evidence retention
  period on a TM attachment settings page; changes are audited. Write
  access follows the fixed permission matrix for the owning object —
  specification objects use specification/requirement edit rights, plans
  and builds use plan edit rights, and execution evidence uses execute
  rights — while read access follows project visibility and private
  projects remain invisible as 404 to non-members. Plan-scoped
  attachments enforce ACC-30 plan restrictions and ACC-31 per-plan role
  overrides, and execution evidence is hidden from Tester-role users for
  unassigned executions when the assigned-only project option is on.
  Testers may remove only evidence they uploaded themselves; Test
  Managers and administrators may moderate evidence. Images render as
  safe inline thumbnails, downloads are always delivered as attachments with
  `X-Content-Type-Options: nosniff`, and no upload is served from a
  static/public path. Manual deletion removes both metadata and bytes and
  is audited. Attachments are deliberately not database-cascaded when a
  case, step, requirement, suite, plan, build or execution target is
  deleted, so evidence referenced by immutable execution history remains
  available to project members. When evidence retention is configured,
  the settings page shows how much old execution evidence is eligible and
  an explicitly confirmed pruning action removes only the bytes while
  preserving metadata with the required “evidence removed by retention
  policy” marker; downloads of pruned evidence answer 410 and pruning is
  audited.

- **Requirement specifications, relations and revisioned coverage
  (delta 1 — D8 / REQ-01, REQ-09..12).** The requirement area is now a
  three-level tree: document-like requirement specifications (title,
  scope description, type, status), optional nested groups, and
  requirements. New projects receive a default “Requirements”
  specification automatically; upgraded projects receive one through
  the additive migration, which also attaches every existing group and
  requirement to it. Specifications can be created and edited by Test
  Designers and above, are shown as separate tree sections, and offer a
  statistics page with counts by status, covered/uncovered/not-testable
  totals, testable coverage percentage, and latest-execution-based
  covered-by-executed/passed counts. A printable HTML requirement
  specification document renders the hierarchy, requirement content,
  typed relations, covering cases and revision staleness. Requirements
  keep the Valid and Not testable statuses; Not testable remains
  visible as its own count while staying outside coverage metrics
  (REQ-10). REQ-11 adds typed same-project relations — parent/child,
  depends on, blocks, related and duplicate — validated against self
  and duplicate relations, audited, editable by Test Designer and
  above, and displayed with directionally correct labels on both
  endpoints. REQ-12 completes requirement revisioning: Draft and
  unused requirements may edit in place, while Valid or coverage-used
  requirements create immutable revisions with mandatory change notes;
  a comparison page shows field-level unified diffs between revisions.
  Coverage links now pin the requirement revision current when the link
  is created from either side or by automatic placeholder generation;
  existing links migrate to the then-current revision. Requirement and
  case detail pages, the coverage view, coverage report, traceability
  matrix, CSV export rows and the printable document flag outdated
  coverage explicitly as “covered at revision X, current revision Y”.
  The requirement tree and generation workflow are organized by
  specification and preserve the specification/group/requirement
  structure needed by the later copy engine.

- **Test environment inventory (delta 1 — D6 / INV-01..04).** Projects
  with the Inventory option enabled now have a test-environment item
  inventory for hosts, devices and other execution environments. Items
  carry a project-unique required name, address, purpose, hardware
  description, notes capped at 2,000 characters, an owning user and an
  active flag. Test Managers and administrators can create, edit,
  deactivate/reactivate and delete items through the new project
  inventory page; all project members may browse it, server-side sorting
  is available on the inventory columns, and every mutation is audited.
  The project option hides the inventory area and run-on selectors
  without deleting data, exactly like the other OPT-01 feature switches.
  Execution recording — both the per-case run panel and bulk execution —
  can optionally reference an active item as “run on”; foreign, missing,
  inactive or disabled-option references are rejected server-side. The
  reference is immutable execution history and is shown with the recent
  execution history in the execution view. Referenced items cannot be
  deleted and must be deactivated instead, preserving the historical
  execution record. The execution-history report has a Run on column and
  CSV field, can filter executions by inventory item (including “no
  inventory item”), and can group result counts by item. Inventory items
  are project-local and are not copied between projects; the additive
  migration creates the inventory table and the nullable execution
  reference.

- **Test plan milestones (delta 1 — D2 / MIL-01..06).** Test plans now
  support any number of milestones with name, ISO target date, optional
  description, percentage goals and a selectable goal basis — *executed*
  (any result other than Not run) or *passed*. The form adapts to the
  project's Prioritization option: one overall goal when it is off,
  separate High/Medium/Low priority goals when it is on. Test Managers
  and administrators (including per-plan manager overrides) can create,
  edit and delete milestones; every mutation is audited and invalid
  names, dates or percentages are rejected server-side. Milestone
  completion is computed from latest-wins effective results in the
  selected build, detached entries are excluded, and platformed entries
  count only when every required platform run satisfies the basis. The
  plan detail page has a build selector and the milestone report shows
  Reached / On track / At risk / Missed with the underlying done/total
  and percent/goal numbers; At risk uses the required simple linear
  projection. The report is CSV-exportable like the other plan reports.
  Compact milestone chips also appear on the plan overview and project
  dashboard, milestones are carried into plan copies without copying
  results, and the additive migration chain revision identifiers were
  corrected so the TM migrations no longer collide with earlier
  orchestrator revisions.

- **Plan-level access and visibility (delta 1 — D5).** ACC-30: a member's
  access can be restricted to selected plans — others are invisible in
  lists and at route level (404, like private projects). ACC-31: per-plan
  role overrides — the effective role in a plan is the override when set,
  else the project role. ACC-32: new project option "Testers see only
  executions assigned to them" filters the execution view for Tester-role
  users only. ACC-33: managed by owner/Test Manager on the members page
  (per-member plan access dialog with plan checkboxes and role override
  selects), audited. Enforcement is centralized in the plan lookup so
  every plan-scoped route — detail, execution, reports, builds — is
  covered at once.

- **Project options and prioritization (delta 1 — D4 + D3).** Each
  project now carries eight feature switches (OPT-01): Requirements,
  Prioritization, Automation support, Platforms, Custom fields,
  Assignments, Issue tracker, Inventory — set at creation, changeable by
  the project owner or Test Manager in the project form, hiding their
  areas without deleting anything (OPT-03, enforced in navigation and
  at route level). Administrator-configurable defaults for new projects
  (OPT-02) and priority class limits (PRI-02) live on a new TM settings
  page. When Prioritization is on, plan entries carry urgency
  (low/medium/high, inline-editable per entry plus a bulk action) and
  the calculated priority — importance × urgency, 1–9, classed by the
  configured limits — is displayed in the plan and the execution view
  (PRI-03); changing limits recalculates display without touching
  stored data. Existing projects migrate with every option ON so no
  feature disappears on upgrade.

- **Custom field enhancements (delta 1 — D7 / CF-01/02/03).** Field
  definitions gain validation settings (regex pattern, min/max length
  for text, min/max for numbers and ISO dates, possible-values
  enforcement for select types) and visibility flags (show in
  specification, show in execution, editable during execution).
  Single-line text is capped at 255 characters, text areas at a
  configurable limit defaulting to 4,000 — enforced wherever values are
  saved. Fields hidden from the specification disappear from case pages;
  execution-type fields render in the run panel, editable when flagged,
  with values stored on the execution record. Invalid values reject the
  whole save with a clear message.

- **Test case additions (delta 1 — D9).** SPEC-40: test cases have a
  versioned **postconditions / cleanup** field next to preconditions —
  editable in the case form, shown on the case page and in the execution
  screen, and round-tripping through CSV export/import (both create and
  update paths). SPEC-41: suites have a long-form **details** field in
  addition to the description, editable from the suite actions and shown
  in the tree. SPEC-42: obsolete cases can no longer be added to plans
  (they keep their history and remain in existing plans and reports).
  SRC-03 first cut: the TM search is now a combinable criteria panel —
  free text additionally covers postconditions and step content, plus
  filters for status, importance, execution type, owner, keywords
  (any/all) and requirement identifier. ATT-01 (suite attachments) is
  deferred until the attachments area itself exists.

- **Builds: active/inactive flag (delta 1 — D13 / BLD-01, BLD-06).**
  Builds now carry an Active flag independent of the Open/Closed state.
  Inactive builds are hidden from the execution view's selection list
  (deep links still work) and are excluded from reports — including
  execution history — unless the new "include inactive builds" report
  option is checked. All data is kept and builds can be reactivated at
  any time; both directions are audited.

- **Time summaries (delta 1 — D14 / TIM-01..03).** New report REP-39
  "Time summary" shows estimated vs. actual execution time plus the
  remaining estimated time of not-run entries per suite, tester and
  build. Actual time comes from the duration already recorded on
  executions; billing-level time tracking stays out of scope.

- **Module registry (spec §3.4/§6, foundation of the Test Management
  module):** the product now consists of exactly two switchable modules —
  Test Orchestrator and Test Management — governed by a central registry
  that is the single source of truth for navigation, route access and
  module state. New System → Modules page (administrator-only) with
  per-module state toggles, data summaries, confirmation dialogs stating
  consequences, audit trail entries, and server-side validation. The last
  active module cannot be switched off. Switching Test Orchestrator off
  while executions are active requires an explicit finish/cancel choice
  (OFF-08). Endpoints of a disabled module answer a clear "module
  disabled" response (HTML page or JSON) rather than crashing; navigation
  entries of a disabled module are not rendered; module state is shown on
  the System health panel and takes effect without restart. Test
  Orchestrator defaults on, Test Management defaults off — upgraded
  installations see no functional or visual change (CMP-01). No data is
  ever deleted by a module switch.

- **Workspaces and workspace switch (spec §4.1):** persistent segmented
  workspace switch in a new top bar with Test Management / Test
  Orchestrator options, rendered only when both modules are on and the
  user may enter both workspaces (WS-02/WS-06) — otherwise the product
  looks exactly as before. Each workspace has its own left navigation
  and visual identity; deep links always land in the correct workspace
  regardless of the remembered one (WS-07). The last used workspace is
  remembered per user and restored at sign-in (WS-03), with a system
  default workspace setting and per-user override. Sign-in lands in the
  user's effective default workspace. The Test Management workspace
  shell (home, projects list) is in place behind the module toggle and
  per-user access enforcement.
- **User record workspace fields (spec §7.2.2):** users gain Test
  Management access (default No for existing users), Test Orchestrator
  access (default Yes), a Test Management role (Test Manager / Test
  Designer / Tester / Viewer, derived from the system role when unset —
  existing Admins and Test Managers map to TM Test Manager
  automatically), default workspace and assignment notification
  preference. The existing user edit page gains a clearly separated
  Test Management section shown only when the module is on (ACC-06);
  edits are validated server-side, audited, and cannot remove a user's
  access to both workspaces at once. Migration is additive on both
  database engines; authentication, SSO and user lifecycle are
  unchanged.

- **Test Management projects and membership (spec §7.1/§7.2):** TM
  projects can be created directly in the Test Management workspace
  without any automation information (PRJ-01) — name, unique short
  code (format-validated, immutable once identifiers exist),
  description, visibility, dates and owner. Full lifecycle: Active /
  On hold / Closed (read-only) / Archived (hidden, restorable), with
  permanent deletion restricted to administrators on archived projects
  after typing the project code (PRJ-03/PRJ-09, audited). Project
  visibility Private (members only) or Internal (read-only for all TM
  users) is enforced server-side — invisible projects are
  indistinguishable from missing ones (ACC-05). Membership management
  with per-project role overrides (ACC-01/04): project owners and Test
  Managers manage members without system-administrator rights, the
  fixed permission matrix (§12) is enforced centrally, and human
  readable identifiers allocate monotonically per project and are never
  reused (ID-01). TM home lists the user's projects; the project
  dashboard shell is in place for the specification/execution areas.

- **Test specification (spec §7.3):** the nestable suite tree (unlimited
  depth, ordered, per-suite case counts) with create/rename/move/
  reparent (cycle-safe) and delete — non-empty suites require explicit
  delete-with-contents confirmation. Test cases carry immutable
  system-generated identifiers, title, summary, preconditions, ordered
  steps with action/expected pairs (row editor plus bulk paste of
  tab/pipe-separated rows, SPEC-11), importance, execution type
  (manual/automated/both), status values ready for the depth-phase
  review workflow, owner, estimate and the not-automatable flag with
  mandatory reason (LNK-27). Immutable versioning is live: editing an
  approved case requires a change note and creates a new version while
  the previous version is kept read-only (VER-01/02); drafts edit in
  place. The tree filters by text/identifier, status, execution type
  and importance (SPEC-04). Delete protection hook for executed/planned
  cases is in place and activates automatically when execution areas
  land (SPEC-30).

- **Keywords (spec §7.5):** per-project keyword management — create,
  rename (all uses follow automatically), merge and delete with the
  usage count shown; deleting a keyword in use requires explicit
  confirmation to strip it from all cases. Keywords assign to test
  cases as a checked set on the case page (KW-02) and filter the
  specification tree (SPEC-04). Keyword names are unique per project.

- **Test Management search (spec §7.16 basics):** global TM search page
  in the workspace navigation matching identifiers exactly/substring and
  titles, summaries and preconditions case-insensitively across all
  projects the user may see (SRC-01/04); scoped search inside a
  specification tree is the tree filter. Results link directly to the
  cases.

- **Platforms (spec §7.7):** per-project execution targets (operating
  systems, browsers, devices) with create/rename/deactivate; deletion
  is blocked once a plan uses the platform — it may be deactivated
  instead (PLAT-04). Plans select zero or more platforms; every plan
  entry will be executed once per platform when execution lands
  (PLAT-02).

- **Test plans (spec §7.8):** plans belong to one project with
  immutable identifiers, name/description/status (Draft, Active,
  Completed, Archived), planned dates and owner. Cases are added from
  the specification tree by selecting suites or cases with
  text/status/importance/keyword filters — adding a suite includes all
  filtered cases beneath it — and case versions are pinned at addition
  time (PLAN-02, VER-04). Entries carry execution order (reorderable)
  and optional urgency (PLAN-03). Removal is blocked once executions
  exist unless a Test Manager chooses remove-and-keep-history-as-
  detached — the hook activates automatically when execution lands
  (PLAN-04). Plan copy offers cases-only, cases+builds and
  cases+builds+assignments modes; results are never copied (PLAN-05).
  Completing a plan makes it read-only; reopening requires Test
  Manager rights and is audited (PLAN-06). Per-plan progress counts
  (not run/passed/failed/blocked/skipped) render on the plan page,
  driven by executions when the execution area lands (PLAN-07).

- **Builds (spec §7.9):** builds belong to one plan with unique names,
  description, release date, product version label and Open/Closed
  state (BLD-01). Only Open builds will accept executions; closing
  locks results, reopening requires Test Manager rights and is audited
  (BLD-02). New builds can carry forward the last result per case as
  the informational previous result — meaningful only once a prior
  build exists (BLD-03).

- Permission matrix extended: platform management restricted to
  Admins and Test Managers; plan editing follows PLAN rights
  (admin/test_manager), with test designers explicitly verified unable
  to create or edit plans.

- **Manual execution (spec §7.10):** the execution view per plan shows
  entries for the chosen build and platform with effective-result
  badges, filters (text, result) and execution history (EXE-01). The
  run panel renders title, preconditions and steps, previous result
  (BLD-03 carry-forward), and records results with executor, timestamp,
  build, platform, pinned case version, duration and notes (EXE-02/05).
  Step-level results with actual-result notes are recorded per step
  (EXE-04). Re-execution appends a new record — the latest is always
  the effective result and history is kept (EXE-07/20). Correcting
  one's own latest result inside the 30-minute grace window updates in
  place and is audited with old and new values (EXE-08); after the
  window a new record is created. Bulk execution sets one result for
  several cases with a mandatory note, one record per case (EXE-06).
  Only Open builds accept executions; closed builds reject with a clear
  message (BLD-02). Entry removal now activates its execution guard —
  plain removal is blocked once executions exist and Test Managers may
  detach with history (PLAN-04). Plan progress counts are driven by
  real execution data (PLAN-07).

- **Assignments (spec §7.11):** Test Managers assign plan entries to
  users per build and platform from the execution screen — single or
  selection — restricted to users with execution rights in the project
  (ASG-01). Reassigning replaces the row and unassigning is possible
  any time; all assignment changes are audited (ASG-05). Optional due
  dates highlight overdue rows (ASG-06). The "My executions" page in
  the TM navigation lists everything assigned to the signed-in user
  across projects, filterable by plan and result, with direct links
  into the execution screen (ASG-03). The per-plan workload report
  shows assigned/completed/remaining per user plus estimated remaining
  time when case estimates exist (ASG-04). Plan copy in full mode
  carries assignments to the copy, matching builds by name (PLAN-05).

- **TM reports (spec §7.14, first wave):** per-plan reports computed
  on the server in Python (REP-23) and viewable in the browser with
  CSV export and print support (REP-20): plan status with counts and
  percentages overall, per suite and per tester (REP-01); test case
  overview with latest result per build (REP-02); failed/blocked cases
  with notes (REP-03); not-run cases as remaining work (REP-04); build
  comparison with differences and regressions highlighted (REP-05,
  BLD-04); platform matrix cases × platforms (REP-08, PLAT-03); full
  execution history with versions, origin labels and notes (REP-10).
  Reports respect project visibility and membership through the
  existing sight gates (REP-21). Requirements coverage, traceability,
  automation coverage and release readiness arrive with requirements
  and the link bridge.

- **Import and export (spec §7.15, core):** CSV export of a project's
  test cases (suite-filterable) with identifiers, suites, steps and
  metadata — doubling as the downloadable spreadsheet template
  (IMP-01/08). CSV import follows the product's result-import pattern:
  upload → preview showing exactly what will be created, updated or
  skipped plus row errors → explicit confirm (IMP-02). Duplicates
  policy per run: create new, update existing by identifier (creating
  a new immutable version, VER-compliant) or skip existing (IMP-03).
  Import is atomic per run — any failure rolls everything back
  (IMP-04). The generic-column format keeps the product vendor-neutral
  (IMP-09). The versioned JSON/XML exchange format, results migration
  with source labelling (IMP-06) and background jobs for large imports
  (IMP-05) land in a later phase.

- **Requirements (spec §7.4):** the requirement tree with groups and
  nestable containers (REQ-01). Requirements carry immutable
  identifiers, type (Functional/Non-functional/Constraint/Interface/
  Other), status (Draft/Valid/Implemented/Not testable/Obsolete),
  priority, owner and external reference (REQ-02). Versioning mirrors
  test cases (REQ-03): drafts edit in place, anything past Draft
  requires a change note and creates a new immutable version with full
  history. Traceability works from both sides — assign cases from the
  requirement or requirements from the case — including whole-suite
  bulk assignment (REQ-04); the case page gained a Requirements
  section (REQ-06). Coverage views show per-requirement linked cases
  with latest results against a selected plan and build, project
  counts of covered/uncovered/not-testable and a filterable uncovered
  list (REQ-05). Optional automatic generation creates one placeholder
  Draft case per selected requirement, pre-linked (REQ-07).

- **Review workflow (spec §7.3.4):** controlled status transitions on
  test cases — Draft → Ready for review → In review → Approved or
  Rework, Approved → Obsolete, any → Future, with revive — enforced
  server-side per TM role (REV-01). Transition rules are
  administrator-configurable in the new review settings page
  (per-transition role lists stored as a module-level override); the
  default matrix lets designers submit and run reviews while approval
  and obsolescence stay with managers. Review comments are stored with
  the case version and shown on the case page (REV-02). The optional
  "only Approved cases may be added to a plan" setting is enforced in
  plan building (REV-03). Transition actions render on the case page
  according to the viewer's role and the case's current status; every
  transition is audited.

- **Coverage reports (spec §7.14 REP-06/07):** requirements coverage
  and the traceability matrix are now report kinds on the plan reports
  page, reusing the coverage engine — per-requirement linked cases
  with worst-result rollup against the selected build, project
  covered/uncovered/not-testable counts, and the full requirements ×
  cases matrix with per-case results. Both export to CSV like every
  other report.

- **Custom fields (spec §7.6):** administrators define system-level
  custom fields with name, label, type, applies-to object types,
  required flag, display order and optional default (CF-01) in all ten
  spec types — text, multi-line, number, decimal, date, checkbox,
  single/multi-select, e-mail, URL (CF-02). Fields enable per project
  from the project settings tab (CF-04) and render on test cases with
  typed inputs, required enforcement and number/decimal validation
  (CF-03 case object; other object types follow). Type changes are
  blocked once values exist — the field is retired instead and stays
  visible in history with values kept (CF-05). Also fixed: the review
  workflow settings page now routes correctly (it shared a latent
  double-prefix path bug with the new settings pages).

## [2.8.2] — 2026-12-11

### Changed
- Opened the 2.8.2 maintenance line and updated packaged release
  metadata so regression artifacts identify themselves as 2.8.2 rather
  than the published 2.8.1 release.
- Administration navigation restructured: the former flat settings
  entries (Health & services, Network & certificates, Database, Users,
  SSO & authentication, Workers & runtimes, Infrastructure, Credentials,
  Reconciliation, Backup & restore) are now a nested Settings submenu
  under Administration with cookie-based open-state persistence, matching
  the task-oriented Settings hub.
- Settings hub gained Database and SSO & authentication cards so every
  2.8.x feature area is reachable from the hub; the KRE card and page
  were renamed to "Workers & Test Framework Runtimes" reflecting the
  multi-framework runtime support.
- Project CI Integrations moved from a standalone page into a proper
  in-page project tab, consistent with the other project tabs; the
  standalone URL still works as a deep link and all management actions
  return to the project tab.
- Save-report form restyled to the design system: single aligned row
  with grid layout, consistent control sizing, and the visibility choice
  reduced to Private/Public labels.

### Fixed
- Malformed markup in the navigation template that broke the Settings
  submenu expansion in browsers (unclosed tags inside the workers menu
  entry corrupted the DOM around the submenu).
- Dashboard live updates and charts were broken since 2.8.1: the
  SonarLint refactor renamed the snapshot keys to series/duration_series
  while the route and the live-poll client still read the old names, so
  first-paint charts rendered empty and every poll threw internally,
  pinning the "stale — reconnecting" badge — regression test added.
- The infrastructure page introduction still described KRE-only
  registration; it now reflects the multi-framework runtimes the page
  manages, consistent with the rename.
- Project tab bar could wrap CI Integrations onto a broken-looking
  second row at common widths; tab padding tightened so all ten tabs
  fit in one row.
- Dashboard period selector rendered as a native unstyled control —
  now uses the same border/radius/padding/focus treatment as every
  other dropdown in the app.
- Settings submenu arrow never changed direction: the open-state rotation
  selector used a descendant combinator, so the outer Administration
  open-state forced the nested arrow rotated regardless of its own state;
  now scoped to each submenu's own summary.

## [2.8.1] — 2026-12-10

### Changed
- Opened the 2.8.1 maintenance line and updated packaged release
  metadata so regression artifacts identify themselves as 2.8.1 rather
  than the published 2.8.0 release.
- Restyled the login page as a modern split-panel layout in IT-Space
  colours: the enlarged form sits in a focused left panel with shorter,
  more legible username/password inputs and a larger sign-in action, while
  the right panel presents the TestOrchestrator name above the IT-Space
  logo rather than the banner artwork. Large Full HD viewports use a
  proportionally larger card, typography, controls, and logo rather than
  leaving a small fixed-size dialog in the centre. The existing mosaic
  background, enterprise SSO entries, and unsupported-version notice remain
  intact. The login page now uses the same versioned stylesheet URL as the
  authenticated shell so the redesign is not hidden by a stale cache. No
  third-party social-buttons, signup copy, or password-recovery copy were
  introduced.
- Documentation maintenance pass: the User Manual gained a full
  "Pushing test results from CI systems" section (the eight supported CI
  systems, one-time token disclosure, the zero-dependency ingestion
  client, idempotent push semantics, rotation, and the rejection table),
  the Admin Manual gained the matching "CI result-ingestion operations"
  section (endpoint exposure, token lifecycle, server-side guardrails,
  audit monitoring, network/certificate requirements), the runtime-wizard
  reference now documents the KRE licensing fields including the Katalon
  organization ID, and the object-storage chapter records the 2.8.1
  MinIO end-to-end validation. The login-page screenshots were
  re-captured from the live final build so the manuals show the 2.8.1
  split-panel design rather than the pre-redesign centered card.
- Refreshed pinned Linux runtime wheels after the dependency review:
  SQLAlchemy 2.1.10, cryptography 51.0.1, idna 3.21, packaging 26.4,
  boto3/botocore 1.44.21, narwhals 2.31.0, psycopg/psycopg-binary 3.3.10,
  paramiko 5.1.0, bcrypt 5.1.0, invoke 3.0.3, and PyNaCl 1.6.2. The offline
  worker pip bootstrap wheel was advanced to pip 26.3. python-dateutil 4.0.0
  was reviewed but cannot be advanced with the current AWS stack because
  botocore 1.44.21 still declares `python-dateutil<3.0.0`; it remains pinned
  at 2.9.0.post0 to keep the dependency closure resolvable.
- Updated the vendored reporting-labs package from 0.1.14 to the upstream
  0.1.17 wheel. The update carries the upstream report-comparison fixes and
  Behave support while preserving the offline vendoring model and verbatim
  MIT licence; installer payload validation, packaging references, and
  version assertions now require 0.1.17.
- SonarLint maintainability cleanup across production and test code:
  duplicated exception classes and redundant branches removed, modern
  type-annotation/container constructs used where equivalent, unused
  locals/imports/assignments removed, non-idiomatic parameter names
  corrected, route HTTP methods made explicit,
  nested conditionals replaced with explicit control flow, repeated string
  literals consolidated into named constants, cognitively complex
  orchestration/parsing/reporting functions decomposed into focused helpers,
  and repeated manual global-state restoration in tests replaced with
  pytest-managed patching.
- Continued cognitive-complexity remediation in the execution and reporting
  core: webhook delivery now isolates deadline/redirect/socket handling in a
  dedicated finite-state helper, evidence collection separates log mirroring,
  native inventory ingestion, manifest insertion, conflict handling, durable
  storage, and report refresh, schedule firing separates atomic claiming,
  misfire/overlap policy, and target dispatch, and plan stop-on-failure
  enforcement separates run grouping, latest-entry selection, and sibling
  cancellation. Application bootstrap, project dashboard analytics,
  traceability reporting, discovery inventory scanning, and execution
  launch preparation were likewise split into focused verification,
  preparation, invocation, and persistence helpers. Project detail and
  execution-history aggregation were separated into test-inventory,
  release-progress, dashboard-summary, schedule-choice, and filter-cohort
  helpers; schedule creation now separates target validation, framework
  compatibility, foreign-field rejection, run-config construction, and
  persistence. Artifact download was separated into local/durable
  resolution, bounded mounted-store verification, checksum enforcement, and
  response selection; artifact-store form parsing was separated by local,
  Amazon S3, Azure Blob, Google Cloud Storage interoperability, and manual
  S3-compatible provider. Native inventory reconciliation now separates
  trust validation, path rebasing, row merging, and retirement; Debian git
  dependency closure resolution separates architecture-aware alternative
  selection from recursive dependency walking; main-dashboard analytics
  separates project outcome, timing, and activity-matrix aggregation. The
  SSH execution dispatcher now separates workdir preparation, free-space
  validation, input/license
  staging, credential wrapping, run-script rendering, reconnect handling,
  cancellation, and terminal exit interpretation.
  Frozen-package installation now separates port/service preflight,
  payload copying, environment persistence, migration execution, unit
  staging/enablement, and install-specific readiness verification.
  Execution-list filtering now separates search, enum, scalar, role/origin,
  and activity-bucket filtering; schedule target/reference validation and
  framework-specific run-config construction are likewise isolated.
  Application startup now isolates legacy-schema guarding, restore-token/
  maintenance cleanup, licence routes, and session-versioned user loading.
- Continued the second-phase SonarLint decomposition: Linux installer
  orchestration now separates argument parsing, downgrade guarding,
  licence seeding, payload staging, Buildbot provisioning, service-unit
  staging, migration, and readiness reporting; operational CLI
  registration separates seed-user, Buildbot-configuration, diagnostic,
  rollback, bootstrap-password, and git-restore implementations from
  Click wiring. The local execution state machine now isolates dispatch
  prechecks, workspace preparation, KRE option gating, license staging,
  invocation, and terminal classification; evidence collection isolates
  log mirroring, native-ingest, per-artifact insertion, conflict
  reporting, durable storage, and report refresh; result normalization
  isolates report parsing/deduplication, result insertion, outcome
  derivation, termination/unparsable-evidence handling, and content
  fingerprinting. Dependency-preparation contract tests were retargeted
  from the former submission monolith to the extracted Node dependency
  validation/audit helpers without weakening the asserted behavior.
- Completed the Buildbot execution-path cognitive-complexity decomposition:
  framework submission is separated into framework validation, native script
  collection, Node/Python-family/gTest/Postman/Bruno/KRE execution-spec
  construction, SSH versus Buildbot-worker credential staging, live
  buildrequest adoption, and final submission. Buildbot collection is
  separated into buildrequest lookup, live build reconciliation, evidence
  ingestion, retry/re-drive recovery, finalize/log interpretation, native
  report ingestion, and retention cleanup while preserving reconcile-before-
  submit, monorepo path rebasing, credential secrecy, and idempotency
  semantics.

### Fixed
- Corrected KRE online/private licensing for organization-assigned
  licenses: runtime connections now carry an optional numeric Katalon
  organization ID and dispatch emits the documented `-orgID=<id>`
  argument. Katalon requires this value for organization-assigned
  licenses; without it, real KRE activations could fail with
  "Failed to activate with API key" / "Failed to get organization or
  project info" even when the API key itself was valid. The value is
  validated as numeric configuration (not a secret), editable in the
  runtime UI, covered by a database migration, and empty by default so
  existing user-assigned licenses keep the previous invocation.
- Corrected Katalon suite and suite-collection selector serialization for
  Windows-controller-to-POSIX-SSH execution. Inventory discovered on Windows
  naturally stores backslash-separated paths, but the agentless SSH runtime
  untars and executes the project on a POSIX filesystem; dispatch now
  normalizes only the KRE selector to forward slashes for SSH while leaving
  Windows worker invocation unchanged. Previously KRE started and activated
  correctly on the remote host but aborted before execution with
  `InvalidConsoleArgumentException: Test suite 'Test Suites\\TS1' not found`.
- Corrected result normalization for Katalon test-suite collections.
  KRE writes the same member-suite execution both into the collection
  aggregate JUnit report and into the member-suite detail report; those
  files are separate artifacts but not separate test executions. Live
  ingestion now parses suite identity metadata and removes only exact
  aggregate/detail duplicates when suite id/name, timestamp, host, test
  occurrence, status, duration, and message all match. Timestamp-less
  shard/unit reports remain distinct, and divergent rows are preserved
  rather than allowing deduplication to hide a failure. This prevents
  collection executions and reporting metrics from double-counting
  Katalon test cases while retaining complete evidence artifacts.
- Made the release build hermetic against upstream pip bootstrap
  republication: `bootstrap.pypa.io/get-pip.py` is a moving target that
  PyPA regenerates on every pip release, so the pinned download in
  `assets.json` began failing checksum verification the moment pip 26.3.1
  was published upstream. The pinned bootstrap (sha256 unchanged,
  verified byte-identical against the original pin) is now vendored at
  `3rdparty/get-pip.py` and every build consumer stages the vendored copy
  with pin verification instead of fetching the moving URL.
- Corrected execution producer-framework attribution: executions created
  for framework-project items and native collection operations now record
  their actual framework (pytest, robot, cypress, and so on) in the
  execution `framework` column instead of the legacy static `katalon`
  default. The column feeds webhook `framework` payload fields, the
  execution-history framework filter and filter choices, and the gate
  that restricts Katalon premature-termination log scanning to genuine
  KRE runs — all of which misattributed non-KRE executions before.
  KRE suite and repository-targeted executions are unchanged, and
  regression coverage now pins suite/item/collection attribution.
- Corrected Windows GoogleTest execution in monorepo framework projects:
  the staged Python run driver is now referenced relative to the framework
  project working directory instead of being invoked as if it were inside
  that directory. Previously a Windows worker running a project such as
  `gtest/` failed before the test binary started with
  `.to_gtest_run.py` not found; regression coverage now pins the
  `../.to_gtest_run.py` source-root reference.
- Corrected cross-platform Node toolchain path derivation for agentless
  SSH: the configured `npx` sibling `node`/`npm` paths now use the target
  platform's path syntax rather than the controller's. Previously a Windows
  controller dispatching to a POSIX SSH runner rewrote
  `/home/.../bin/npm` with backslashes, so Playwright/Cypress/Jest dependency
  preparation never started remotely; regression coverage pins both POSIX
  and Windows target shapes.
- Corrected the KRE browser token for Chromium Edge: selecting Edge now
  emits KRE's documented current-browser value `Edge Chromium` instead of
  the legacy `Edge` token, which current KRE rejects before execution. The
  legacy identifier remains explicitly Windows-only, and regression coverage
  pins the emitted command-line token.
- Corrected native framework collection across monorepo and agentless-SSH
  layouts: Node native collection now executes the collector with the node
  binary sibling of the configured npx (while dependency preparation uses
  the sibling npm), SSH node collection passes that node executable to the
  remote dispatcher instead of invoking the collector through npx, and
  gTest native collection now runs from the framework project root on both
  worker and SSH transports so project-relative executable globs resolve.
- Corrected native-collection report ingestion for agentless SSH evidence:
  collect.json is now accepted both at the worker artifact root and in the
  preserved remote `proj/src/<framework>/Reports` layout instead of being
  reported missing solely because of transport-specific artifact paths.
- Corrected Behave native collection parsing for current Behave output:
  the collector accepts the runner banner before the JSON document and the
  top-level feature-array schema, so valid collections are authoritative
  instead of empty untrusted inventory.
- Corrected Robot native collection path identity: Robot's absolute source
  paths are normalized to framework-project-relative portable paths before
  inventory reconciliation, preventing duplicate native rows that could not
  match statically discovered tests.
- Corrected native-collection outcome honesty: a collect.json lacking
  authoritative completion evidence still preserves inventory but now marks
  the collection operation incomplete with an explicit untrusted-result
  reason instead of presenting the partial collection as passed.
- Corrected framework monorepo execution during installed acceptance:
  Node framework dispatch now honors the documented FrameworkProject
  `project_root` when selecting the npm-ci/working directory (while keeping
  the legacy first-test-root fallback), Cypress `force sequential` is treated
  as serial rather than rejected as parallelism, and gTest local/SSH/Windows
  execution now runs from the framework project root so executables in
  `project_root/build` are found instead of being sought at the checkout root.
- Corrected Linux installer in-place upgrade/re-run ordering: managed
  testorchestrator services are stopped before the HTTPS-port preflight, so
  the service belonging to the installation being upgraded no longer makes
  every rerun fail as a port conflict. Unrelated port occupants still cause
  the installer to refuse the installation.
- Restored the execution-summary report query accidentally dropped during
  reporting cleanup. The Reports menu, comparison rows, CSV/export generation,
  saved reports, scheduled reports, sharing, and report browser routes now
  resolve the execution-summary contract again; the full reports-menu and
  comparison-filter regression files pass.
- Updated the Windows packaging pin assertion for the reviewed narwhals
  2.31.0 wheel so dependency packaging evidence matches the actual pinned
  offline dependency closure.
- Updated SSH key-loading compatibility for paramiko 5.x by removing use of
  the removed legacy DSA/DSS key class; supported Ed25519/RSA/ECDSA keys
  continue to load, and the live in-process SSH dispatch/check regression
  suite passes against paramiko 5.1.0.
- Corrected SSH dispatcher shell rendering to stringify environment,
  dependency-step, and executable argument values before `shlex.quote`; numeric
  or boolean values in a valid JSON run specification no longer raise `TypeError`
  or prevent remote run staging.
- Corrected PostgreSQL fresh/pre-migration login recovery: missing-table probes
  now recognize PostgreSQL SQLSTATE 42P01 precisely, roll back the invalidated
  transaction before subsequent recovery-path queries, and do not mask partial-
  schema column errors as missing tables. `/login` remains usable as the recovery
  path on an unmigrated PostgreSQL instance instead of failing with
  `InFailedSqlTransaction`.
- Hardened the self-extracting Linux installer against an interruption race:
  cleanup/trap handling is now armed before payload extraction and installer
  child startup, and tolerates a signal arriving before the child PID exists.
  A Ctrl-C/TERM landing in that narrow startup window can no longer leave the
  wrapper waiting for the full installer lifetime without cleanup.
- Corrected the SAML flow verification data to use the product's canonical
  32-character hexadecimal provider IDs; PostgreSQL's enforcing `varchar(32)`
  contract exposed that the tests were creating non-canonical hyphenated UUID
  strings even though SQLite accepted them.
- Corrected schedule target choices to use the same lowercase `repo:`/`plan:`
  prefixes accepted by the schedule target parser; mixed-case choice values
  could otherwise make valid repository or plan targets fail form validation.
- Corrected static-analysis correctness findings in execution, import,
  discovery, reporting, SSO, migration, installer, and packaging paths:
  invariant conditions, identical branches, dead assignments, imprecise
  exception handling, incorrect type annotations, accidental tuple
  unpacking in loops, redundant exception classes, and ambiguous regular
  expressions.
- Hardened service/install readiness: the HTTPS probe now verifies the
  endpoint through the generated local CA when present (or normal system
  trust otherwise) instead of disabling certificate and hostname
  validation. An incomplete installer payload that cannot create the
  application virtual environment now fails instead of continuing with a
  warning.
- Replaced insecure/plaintext or weak defaults identified by the scan:
  the Ubuntu git package mirror uses HTTPS, seeded runner workspaces no
  longer default to world-writable `/tmp`, and browser automation uses an
  explicit secure headless default.
- PostgreSQL migration/import internals: restored required source-URI
  binding in the copy path, removed false unused-code findings without
  changing migration semantics, simplified bounded revision parsing, and
  retained content-integrity checking behavior.
- Import/discovery robustness: import failure naming no longer shadows
  Python's built-in `ImportError`, Bruno metadata parsing avoids
  backtracking-prone regular expressions, and framework discovery source
  attribution is explicit rather than nested conditional expressions.
- Test-suite reliability: composite assertions were split so failures
  identify the actual mismatch; exception assertions now contain only the
  invocation expected to raise; monkeypatch/scoped patching is used for
  environment, module, class, and path mutation; and installer/discovery/
  reporting regressions introduced during cleanup were corrected.

## [2.8.0] — 2026-12-08

Note: early 2.8.0 development commits accidentally used `(2.0)` in their
commit-message prefixes. History is not rewritten; `feat(2.8.0)` /
`fix(2.8.0)` are used from the correction point forward. Branch, docs, and
release references were checked for the wrong `2.0-backlog`/`2.0` naming and
no such release-specific references remained in the tree.

### Added
- Fixed native-framework inventory reconciliation gap (defect #12): rows validated by native collection whose backing test disappears now become non-selectable with a removal annotation instead of staying apparently executable indefinitely; returning tests resurrect. Static preview candidates remain untouched. Regression-covered on SQLite and PostgreSQL.
- SAML 2.0 service-provider login (S4 agreed design, epic item 17):
  production wiring of the previously shipped validation module —
  provider configuration (IdP SSO URL, SP entity id, IdP signing
  certificate), SP-initiated AuthnRequest generation (HTTP-Redirect
  binding, unsigned per v1 decision), assertion consumer service
  consuming responses exclusively through the signxml validation core
  with InResponseTo enforcement, SP metadata endpoint, admin UI.
  IdP-initiated unsolicited responses are structurally rejected;
  first-login provisioning is least-privilege (tester) with linkage
  through the existing external-identity architecture.

- Collection execution selection + result navigation (U1 agreed
  design): running a product collection creates ONE logical run — a
  durable aggregator parent plus one unit child per member, fanned out
  through the existing unit-run machinery in a single atomic
  transaction. Sequential ordering is a hard guarantee via the parent
  collector tick: members beyond the first are held (seq_hold) and
  released exactly when all lower-order members are terminal —
  ordering, not fail-stop; member failure surfaces in the parent
  outcome rollup. Cancellation propagates parent-to-children through
  the existing machinery; held children are invisible to dispatch and
  redrive until released. Each execution links to its collection; the
  collection detail page lists member executions linking to standard
  execution detail views.


- Unified Test Tab: product collections are first-class tree citizens.
  Collections render as distinct tree nodes (separate from repo-sourced
  `.tsc` items), with portal CRUD over `collections_svc` — create,
  detail, membership add/remove, neighbor-swap reorder, delete — all
  project-scoped with server-side role enforcement (read-only roles
  denied at the POST boundary, not just in rendered UI). Run actions
  on suite/collection tree nodes post through the standard
  `run_discovered` pipeline — the tree is a launcher, not a second
  execution path.
- **Run-from-tree on the unified Test Tab (U1a).** Suite-level and
  collection-level nodes in the repository inventory tree now expose a
  Run action that posts through the standard discovered-item execution
  pipeline — identical validation, permissions and dispatch path as the
  run form. Non-selectable candidate suites never offer the action, and
  roles without launch permission never see it. The tree remains a
  launcher, not a new execution path.

- **SSO & authentication admin UI** — full provider management surface
  with honest working/unfinished provider badges, session-aware preview.
  (5d17f7bf)

- **System → Database status page** — active backend, redacted URI,
  migration/restart requirements; deliberately no runtime backend
  switcher. (dd07a60f)

- **Reports: chart loading/error/empty states** and filter-bar
  readability overhaul (uniform grid, visible focus ring, verified
  light/dark/narrow). (0166f67f, ad54ba61)

- **About page shows running commit and dev-mode/dirty badges** for
  truthful deployed identity. (8d6acf43)

- **SSO administration pages aligned with the design system** — standard
  field/button/card/table structure replaces the inconsistent raw layout.

- **Reports filter UI modernization** — the 15 lower-frequency filters move
  into a grouped, collapsible More filters panel (auto-opened with an active
  count when any are applied), explanatory filtering semantics collapse into
  a help disclosure, report metric cards render as a compact strip, and wide
  report content owns horizontal scrolling on narrow screens instead of
  pushing the whole document sideways.

- **Administration navigation is a persistent accordion** — the former Admin
  section is renamed Administration, closed by default instead of forced open
  on every page load, carries a visible expand/collapse indicator, and remembers
  the user's open/closed choice across navigation.

- **Reports export charts are included out of the box** — immediate and
  scheduled PDF/DOCX now embed charts rasterized server-side from the same
  Plotly figure definitions shown in the Reports UI, using the already-approved
  Pillow/DejaVu export assets rather than Kaleido, Chrome, Chromium, a runtime
  browser download, or browser-submitted images. XLSX retains native workbook
  charts where representable and uses keyed server-rendered PNGs for other
  figure types; CSV remains data-only. Every chart slot is represented, empty
  scopes receive a distinct no-data state, and rendering failure aborts the
  immediate export or marks the scheduled run failed rather than silently
  producing a chartless report. The optional Kaleido wheel payload/installer
  and the System health “Scheduled report chart rendering” section were removed.

- **PostgreSQL administrator UI workflow: configure, initialize, migrate,
  activate.** System → Database now provides the three-stage administrator
  workflow required for 2.8.0: PostgreSQL connection configuration with TLS
  modes (password stored in the Fernet secret store, redacted everywhere),
  Test Connection with actionable feedback, and table initialization through
  the real Alembic migration chain — never create_all. Populated, unmanaged,
  or incompatible-revision targets are refused rather than overwritten. After
  initialization, a separate Migrate SQLite Data to PostgreSQL button copies
  every table in dependency order inside a single PostgreSQL transaction with
  per-table progress, row-count verification, and integer-sequence
  realignment; the copy enters maintenance mode first so workers, scheduled
  jobs and ingestion cannot write during cutover, and the SQLite source is
  preserved untouched. Failure rolls back the transaction, keeps sanitized
  diagnostics (never the password), and defines the retry path: an empty
  rolled-back target can be re-initialized and retried, while a partial or
  uninspectable target is preserved for manual review with maintenance held —
  never silently cleaned or reused. Crash recovery classifies interrupted
  migrations by comparing source/target row counts. Explicit activation is a
  separate confirmed step that stages the restart-bound database.uri (mode
  0600) and pending marker; the next process start completes activation on
  PostgreSQL and lifts maintenance automatically, and abandonment is always
  available before restart. The toctl CLI migration command uses the same
  pgmigrate implementation as the UI.

- **SSO: Users → Add from connected directory (SCIM 2.0 discovery).**
  Administrator-only directory import: provider selection distinguishing
  login connectivity from directory/provisioning connectivity (an
  unconfigured directory is never rendered as an empty directory),
  paginated user search, individual/multiple selection, a preview
  classifying every entry (importable / already-imported / blocked),
  application-role and project-membership assignment before confirmation,
  and explicit confirm. Identity binding is the provider subject attribute
  (configurable, default externalId) — never email; local username
  collisions block rather than merge; already-linked subjects cannot be
  re-imported. The confirm step re-verifies every selected subject against
  the directory server-side — posted attributes are never trusted.
  Imported users sign in through their linked provider onto the same
  account (no duplicate provisioning), are editable through Users like any
  account, and every import writes an audit record. Providers with
  group-to-role mapping rules display the explicit interaction warning:
  login-time mapping re-evaluation is IdP-authoritative and overwrites the
  import-time role for matching users.

- **PostgreSQL migration safety: operation-bound interruption recovery.**
  Row-count equality alone can never prove an interrupted migration's
  target is the same operation's committed product — an unrelated database
  can coincide in counts. The copy now writes a unique per-operation
  marker into the target inside the same transaction; crash recovery
  requires the marker match before a count-matching target can become
  activation-ready. Markerless/mismatched same-count targets are preserved
  untouched with maintenance held and activation impossible.

- **LDAP / Active Directory client and directory import integration.**
  ldap3/pyasn1 dependencies consolidated from feature/sso-ldap commits
  0b77bc53 + 66e726b3 (exact pins, license texts, notices, LGPL
  corresponding source). New read-only LDAP client: TLS-protected
  service-account search normalizing entries into the same shape the SCIM
  import workflow consumes — directory_type "ldap" now flows through the
  same Users → Add from connected directory search/preview/assignment/
  confirmation/audit path rather than a second import experience.
  Authentication performs service-account lookup then a user bind;
  ambiguous/unknown users, empty passwords and entries without the stable
  subject attribute (objectGUID/entryUUID) are refused. Contract-tested
  against a fake connection layer; live-server and login-UI verification
  remain open.

- **LDAP / Active Directory login workflow and identity proofs.** Providers
  of type ldap are now creatable and configurable: server URL, base DN,
  service bind DN, username attribute, StartTLS preference — bind password
  only in the secret store. The real login route /login/sso/ldap/<id>
  performs service-account lookup then user bind over TLS, enforces
  exactly-one-user, empty-password rejection and stable-subject presence,
  and resolves identity through the same (issuer, subject) binding as
  directory import — imported users land on their imported account with no
  duplicate provisioning. objectGUID normalization (bytes / brace-string /
  plain) is shared identically by import and login. Correlation-change
  protection: when a directory username already carries a binding for the
  same issuer with a different subject, login is refused with an
  actionable error rather than duplicating the person; the admin edit form
  likewise refuses subject-attribute changes while bindings exist without
  explicit acknowledgment. Group-to-role mapping rules evaluate at login
  from memberOf with documented IdP-authoritative overwrite and deny
  support. Login-route proofs cover first-login provisioning, repeat-login
  stability, directory renames with stable subject, wrong/empty-password
  refusal, unknown-user refusal, assigned project access after login, and
  mapping overwrite/deny — fake-directory contract evidence, not
  live-provider acceptance.

- **OIDC S2: Entra ID and Google presets.** Preset selection now validates
  the issuer shape at save time — google accepts only
  https://accounts.google.com, entra requires the tenant-GUID v2.0 issuer
  form — with configuration guidance (redirect URI registration) shown in
  the provider form. Mis-typed issuers are caught at configuration time
  rather than at first login.

- **Frozen build: SSO dependencies included + fresh-instance login fix.**
  The PyInstaller spec previously shipped no SSO dependencies at all —
  ldap3, pyasn1, authlib, joserfc and signxml are now collected. Frozen
  verification: ldap3 executes inside the frozen installation (real socket
  proof), the LDAP login page renders, and /login no longer 500s on
  unmigrated instances (the provider query tolerates the missing table —
  login is the recovery path and must always render).

- **Project → Settings → CI Integrations.** Named, project-bound ingestion
  connections for all eight CI systems (Jenkins, Azure DevOps, GitHub
  Actions, GitLab CI, CircleCI, TeamCity, Bitbucket Pipelines, Harness).
  Management is restricted to Administrators and project-assigned Test
  Managers, enforced server-side on every route. Each connection owns
  exactly one ingest-scope credential locked to the project: cross-project
  submission is denied and audited, wrong-system metadata is rejected,
  rotation revokes the old credential instantly, deletion revokes the
  credential. Copyable pipeline snippets per system demonstrate pushing
  results even when the test step fails. Ingestion status (last verdict,
  job, build) is visible per connection. New migration i6c7d8e9f0a1
  (single head verified).

- **CI integration usability closure.** Pipeline snippets rewritten to the
  distributed client's real contract (`--token-file`, positional results,
  auto-detection with overrides); the zero-dependency client is now served
  from the installation at /system/integrations/client and shipped in the
  frozen payload. Proven end-to-end: connection created in the UI, token
  written to file, the actual client run as a subprocess against a live
  server — execution materializes, receipt status lands on the owning
  connection. Failed-test uploads succeed with client exit reflecting the
  upload only; snippets preserve the pipeline's own pass/fail. Receipt
  attribution is bound to the authenticated credential, never to
  client-declared metadata. Authorization policy demonstrated: Admin
  manages any project (membership ignored through role), Test Manager
  only assigned projects — for listing, viewing, rotation and deletion.

- **Login exception precision.** /login degrades to an empty provider list
  ONLY for the missing-table shape of unmigrated instances; live database
  failures surface loudly instead of hiding every SSO user's login path.

- **SSO: OpenID Connect login (S1, feature branch `feature/sso-oidc`).**
  OIDC provider configuration with discovery, mandatory PKCE/state/nonce,
  JWKS-verified ID tokens, subject-identifier account linking with explicit
  operator confirmation for takeover-sensitive cases, break-glass local-login
  guard (cannot lock yourself out), and login initiation/callback routes with
  the full validation chain. authlib 1.9.10 + joserfc 1.8.0 pinned exactly
  with license texts in the third-party notices.

- **SSO: SAML service-provider validation module (feature branch
  `feature/sso-saml`).** signxml-based validation with a 16-test negative
  suite covering signature wrapping, parser differentials, replay,
  wrong audience/destination/recipient, InResponseTo misuse, expiry,
  unsigned assertions, XXE, and fail-closed encrypted assertions.
  signxml 5.3.1 pinned exactly with license texts.

- **SSO: LDAP authentication dependency pinning (feature branch
  `feature/sso-ldap`).** ldap3 2.9.1 + pyasn1 0.5.1 pinned exactly with
  wheel SHA-256s and LGPL-3.0/BSD-2 license texts in the notices;
  distributed as loose replaceable files.

- **Collections (C1, feature branch `feature/collections`).** Collection
  schema foundation with CHECK constraints plus the service layer:
  validation, CRUD, and content-hash versioning.

- Backup/restore backend guard: restore now refuses on non-SQLite backends
  with a clear message pointing at database-native tooling (pg_dump), instead
  of risking a partially-applied transaction on foreign-key-enforcing
  databases. Backup creation remains available on every backend. Restore-
  exercising tests are marked `sqlite_only` in PostgreSQL verification mode.

- **Generated scheduled-report retention pruning (owner-approved policy).**
  The worker tick now prunes generated report files with admin-configurable
  limits: newest 30 files kept per schedule, files older than 90 days
  pruned (0 disables age pruning), and a 2 GiB total disk cap that — when
  reached — pauses new scheduled generation with a System-health warning
  and an audited cap event instead of deleting files to make room. Pruning
  touches only generated files and their run rows, never definitions or
  schedules; every deletion is audited with the schedule, file name, and
  reason (count/age); overlapping ticks cannot double-delete because each
  expiry is atomically claimed first, and a failed file delete releases the
  claim with a visible error without aborting the rest. Limits are editable
  in Admin → Reporting with the current disk use shown; System health shows
  use-versus-cap and the capped warning. Downloading a pruned file now
  returns a clear explanation pointing back to the schedule instead of a
  bare 404.

- **Reports main menu — starter report slices.** A new
  top-level Reports page provides a project-scoped execution-summary preview
  with period/state/outcome/environment/source-ref filters, aggregate outcome
  cards, a disclosed 5000-row limit, and CSV export. A second report type,
  pass-rate and duration trends, adds browser-rendered Plotly charts, a data
  table, and daily-row CSV export using the same scoped query layer. Trends use
  logical-run semantics so retries cannot inflate counts. A third report type
  ranks top-failing test cases and flaky candidates; the flaky heuristic is
  disclosed inline (at least three executed logical runs with both pass and
  failure/error evidence, ranked by a balanced-instability score). A fourth
  report type breaks non-passed logical runs down by explicit error kind,
  test-failure evidence, or an honestly uncategorized bucket. A fifth report
  type summarizes schedule reliability from final logical-run outcomes plus
  audited misfire, overlap-skip, target-unavailable and fire-failure events;
  zero-run schedules remain visible so silent schedules are not hidden. A
  sixth report type summarizes runner/runtime utilization using terminal
  execution attempts rather than logical runs because retries and partition
  units consume real capacity; busy time is clipped to the report window and
  capacity percentages use the configured dispatch ceilings without clipping
  over-100% evidence. A seventh report type groups results by plan,
  app-side suite, repository suite, or repository collection using immutable
  snapshot target identity; plan rows are explicitly member-execution rollups
  rather than whole-plan-run outcomes, and direct test/case targets are
  omitted and disclosed instead of being folded into a suite row. An eighth
  report type compares frameworks by terminal logical-run outcomes, parsed
  case pass rates (skipped excluded), duration, and project coverage; native
  collection operations are excluded as inventory maintenance and ambiguous
  legacy rows remain in an explicit unknown bucket rather than being guessed.
  A ninth Admin-only report summarizes global audit/compliance evidence with
  full-window event-type aggregates, actor/export counts, bounded detailed
  audit rows, chart, and CSV export; non-admin users cannot select or query it.
  Release traceability links visible release scope items to exact immutable
  binding/kind/path source targets and terminal logical-run evidence; ambiguous
  same-path bindings are never conflated, and the report explicitly does not
  claim requirement/issue traceability because no such link model exists yet.
  CSV rows carry the generated-at instant, viewer timezone, filter snapshot,
  and
  truncation metadata. The query layer is scoped to the signed-in user's
  visible projects before filtering; CSV export is audited and
  spreadsheet-formula-leading text is escaped.

- **Reports saved filter sets — first private slice.** Signed-in users can
  save the currently applied Reports filters under a private per-user name,
  apply them later, and delete them. The filter bar now also exposes the
  already composable suite, runner, and schedule filters; suite/schedule
  choices are project-scoped and runner choices are limited to runners whose
  current project scope can run at least one visible project. Release,
  created-by user, and exact commit-SHA filters are also exposed and compose
  through both raw execution-summary queries and logical-run reports. Custom
  from/to date ranges use the viewer's local calendar days, override the
  rolling day preset when both dates are valid, and apply consistently to
  execution, logical-run, utilization, schedule-event, and audit windows.
  Framework and framework-project filters use immutable execution snapshot
  attribution; app-side/legacy suite targets remain Katalon, unattributed rows
  stay explicitly unknown, and new repository executions snapshot the
  framework-project ID rather than guessing overlapping historical roots.
  Trigger-origin filtering uses the new explicit execution field: UI launches
  and retries are manual, scheduler fires are schedule, API creation/retries
  are api, and ambiguous historical rows remain unknown instead of being
  guessed from overloaded schedule links or actor names. A side-by-side
  comparison report measures two independently specified filter query strings
  as terminal logical-run sets, with run/case rates, durations, deltas, CSV
  export, unknown-key rejection, and project scoping enforced separately for
  each set. The execution-summary preview and CSV explicitly disclose rows in
  the unknown trigger bucket and repository-target rows that lack immutable
  tag snapshots; unknown remains a first-class filter option rather than being
  folded into manual. Plan, repository-collection, and runtime filters are
  first-class composable dimensions: plan membership and collection identity
  use immutable execution snapshots (collection binding/kind/path rather than
  mutable inventory rows), while runtime uses the frozen execution assignment.
  Side-by-side comparison now uses a structured visual filter-row builder with
  server-side key whitelisting and value suggestions instead of exposing raw
  query strings; legacy comparison links remain accepted as a compatibility
  fallback. Reusable saved report definitions can now be saved from the
  current report configuration, including comparison sets and custom-builder
  selections; definitions are private by default or shared with all signed-in
  users (never anonymous).
  The Reports UI separates My reports from Shared reports and supports open,
  rename/edit, duplicate/save-a-copy, update filters, and delete. Only the
  owner and Admins can edit or delete the original; viewer project scope is
  enforced at run time, dropped unsupported filters are disclosed, and create,
  publish, edit, delete, and definition export actions are audited. The
  earlier private filter-set rows are folded into private definitions by the
  migration while their legacy table remains as an additive backup copy.
  Expiring report share links are signed-in-user grants (never anonymous):
  only the token hash is stored, links expire after 1 hour–90 days, can be
  revoked, enforce the viewer's runtime project scope, and audit create,
  access, denial, and revocation. Saved definitions can also have CSV or native-chart XLSX
  background schedules; generation uses the definition owner's project scope,
  stores durable success/failure rows, provides owner/Admin-only downloads,
  and audits create/generate/download/delete events. A
  startup consistency guard refuses the obsolete short-lived project-scoped
  definition shape with a clear recovery message rather than silently
  reinterpreting it. Tag filters match
  whole immutable inventory-tag tokens captured in execution snapshots (all
  entered tags must match); mutable inventory rows are never re-read and
  legacy rows without snapshot tags remain unmatched rather than guessed.
  Filter keys and value sizes are
  server-side whitelisted, ownership is enforced on apply/delete, and save /
  delete actions are audited. Scheduled reports generate CSV, XLSX, PDF, or
  DOCX files. Scheduled XLSX uses native Excel charts where representable
  plus server-rendered PNG fallback otherwise; scheduled PDF/DOCX embed charts
  rendered server-side from the same Plotly definitions. Rendering failure is
  explicit rather than a chartless fallback.

- **Report run rollups for trend performance (backlog item 47).** A derived
  `report_run_rollups` table now stores one row per resolved logical run —
  final-attempt instant, outcome, duration, framework attribution, and
  pre-aggregated case counts including partition units — refreshed
  incrementally by the worker tick from a monotonic watermark with full
  retry-chain invalidation. The pass-rate/duration trend report uses it when
  every active filter is rollup-compatible and falls back to live chain
  resolution otherwise; viewer-timezone day bucketing, window semantics,
  capping, and truncation are unchanged and exact-output parity is pinned by
  tests. No execution history is deleted: retention pruning remains an
  owner-approved design decision, documented with connection-pooling
  guidance in the PostgreSQL audit document.

- **Schedule picker fed from the same inventory (Unified Test tab item 51).**
  The schedule target selector is fed from the same discovered-inventory rows
  as the Test tab tree, and the selectability semantics now travel with it:
  discovery candidates the tree badges as "not selectable" are visible in the
  picker with the same badge but cannot be added, add-all skips them, and the
  server rejects framework-project candidates at schedule creation/edit time
  with a clear error instead of failing later when the schedule fires
  (mirroring the dispatch gate). Legacy path-executed Katalon items are not
  gated, matching dispatch behavior. A pre-existing edit-schedule attribute
  error on the repository-target path was fixed; failed edits roll back
  without partial changes.

- **Custom report builder.** Signed-in users can compose a custom report from
  up to eight selectable chart, table, and summary sections sourced from the
  existing scoped reports. Selections are stored in saved-report definitions,
  survive sharing and scheduling, and are evaluated with the viewer/owner's
  current project scope. Audit-event sections are Admin-only and are dropped
  with disclosure for non-admin viewers. The composite CSV uses a controlled
  `section` column and remains the canonical numeric source for preview,
  PDF, DOCX, XLSX, and scheduled output; Plotly figure definitions are reused
  rather than reimplemented.


### Fixed
- Runtime creation silently coerced postman/bruno runtimes to KRE: the
  form-based registration path never persisted `runtime_kind`, so every
  non-KRE runtime created through it dispatched as katalon. Registration
  now carries the correct persisted kind; regression-covered live through
  the product endpoint. (7991eadc)

- Postman/Bruno executions could not find their collections: discovery
  scopes item paths to the framework project root, but the execution
  spec ran the engine in the bare checkout root — newman/bru exited
  "file not found" before writing any report (live failure bb:358). The
  exec workdir on both worker and SSH paths is now rebased to the
  framework project root, matching the discovery contract. The same
  commit fixes the native-collect `results_code` NameError that dropped
  collection results. (d9c6255b)

- Postman engine selection was ignored at dispatch: the runtime's
  configured engine (newman vs Postman CLI) was never read, so
  postman-cli runtimes were invoked with newman argv (`run` instead of
  `collection run`) and failed immediately. The engine is now resolved
  from the runtime configuration; regression-covered. (06022761)

- SSH report collection silently produced nothing for KRE: the remote
  report directory was never pre-created, and KRE does not create a
  missing `-reportFolder` — katalonc falls back to the project-internal
  Reports tree, so collection walked an empty directory and the run
  honestly reported incomplete with exit 0. The SSH dispatcher now
  pre-creates the resolved report directory; the pre-existing test that
  masked this defect (its fake runner created the directory itself) is
  covered by a faithful regression. (10df1283)

- SSH remote execution enforced no locale: a bare SSH session carries
  none, and Java runners then treat non-ASCII fixture paths as
  unmappable — Eclipse's project scan dies with `InvalidPathException`
  and the suite silently never runs (stall at 0/2, exit 0, results=0).
  Remote execution now exports `C.UTF-8` unless the spec overrides it.
  (ee0bdd14)

- LDAP connections did not validate server certificates: ldap3's
  `Tls()` default is `validate=CERT_NONE`, so ldaps binds accepted any
  certificate — a credential-carrying channel open to interception.
  (10df1283, superseded by the bonsai migration below)

- **Directory client migrated from ldap3 to bonsai** (owner-directed):
  beyond the CERT_NONE default, ldap3 2.9.1's vendored `match_hostname`
  backport fails IP-SAN verification entirely, and python-ldap has no
  Windows support. bonsai uses the platform-native LDAP/TLS stack
  (OpenLDAP on Linux, WinLDAP on Windows), validates certificates and
  hostnames correctly by default — including IP SANs — and ships
  win_amd64 wheels. Verified against the live acceptance fixture:
  strict-validated bind+search, wrong-password rejection,
  untrusted-certificate rejection, and product provider save/login.
  `pyasn1` (previously ldap3-only) is dropped; the offline vendored
  wheel set carries bonsai with its license notice. (65bf6c89)

- Installer downgrade guard now assesses the database actually in use.
  On PostgreSQL-backed installs the guard previously inspected only the
  legacy SQLite artifact — when absent, the verdict read as FRESH and
  the install proceeded with the active database never checked, so an
  older payload could be approved over newer data. `database.uri` now
  drives backend selection: PostgreSQL takes precedence, the stamp is
  read live through the pre-replacement payload's driver before any
  mutation, an unreachable or unverifiable active database refuses the
  install rather than falling back to the stale artifact, and
  diagnostics name the backend and reason without credentials. SQLite
  behavior is unchanged.

- Dispatch enforcement for removed inventory: items marked
  removed-from-source by discovery reconciliation (selectable=False) are
  now rejected with a defined, actionable error at every dispatch layer —
  collection validation, single-item dispatch gate, and create_execution
  — for legacy suite/collection kinds too, which previously bypassed all
  selectable enforcement and could attempt stale execution. Membership
  and ordering remain preserved; restoring the file resurrects the item.

- Installer: `web.env` regeneration now preserves operator-added
  environment lines (e.g. `SSL_CERT_FILE`/`REQUESTS_CA_BUNDLE` for custom
  CA trust) across reinstall/upgrade, and preserves the previously
  provisioned `TO_BUILDBOT_PB_PORT` first-boot seed instead of rewriting
  it to the hardcoded default — the generated file no longer contradicts
  the provisioned master. Installer-generated keys (paths, ports passed
  as arguments, endpoint wiring) still refresh to the current invocation;
  `TO_SECRET_KEY`/`TO_INSTALL_ID` preservation is unchanged. Acceptance
  findings: custom CA trust silently disappeared on reinstall; PB port
  reverted to 9989 despite the master being provisioned on another port.

- Discovery reconciliation (acceptance defect #10): re-syncing a
  repository no longer blanket-deletes the binding's discovered
  inventory. Unchanged items keep their row identity so collection
  membership, ordering and references survive re-discovery; new items
  are added without duplication; items removed from the source follow
  an explicit policy — collection-referenced rows are preserved but
  marked non-selectable (never apparently executable) and resurrect
  automatically if the source file returns, unreferenced rows are
  deleted. Katalon `.prj` discovery is now scoped to its own inventory
  and no longer wipes other frameworks' items; the framework-project
  discovery path applies the same removal policy. Failed discovery
  rolls the poisoned transaction back before recording status, so a
  database-level failure can no longer conceal itself behind a
  successful-looking sync.

- Corresponding-sources archive accuracy: `build_corresponding_sources`
  previously inferred the paramiko sdist version from the already-staged
  wheel and silently fell back to PyPI *latest* when wheels were not yet
  staged — ordering-dependent between the Linux and Windows builds, which
  shipped archives naming different paramiko versions (3.5.1 vs 5.1.0)
  under the same filename. Resolution is now pinned to the authoritative
  requirement (`paramiko==3.5.1`). The bundled third-party compliance
  document was stale in the same way: it carried a 2.5.0 header, listed
  paramiko 2.12.0, and omitted ldap3 entirely despite shipping its source
  archive; it now accurately reflects the shipped set (paramiko 3.5.1,
  ldap3 2.9.1 LGPL-3.0-only, fpdf2) under the correct product version.

- Windows release-build dependency reproducibility: Plotly's runtime
  transitives `narwhals` and `packaging` are now pinned explicitly in
  `requirements.txt` at the same versions carried by the vendored offline
  Linux wheelset. Windows packaging downloads requirements directly; leaving
  those transitives implicit allowed a newly published upstream wheel to
  alter executable installer content between otherwise identical release
  builds. A packaging regression now keeps the direct-download and offline
  dependency inputs aligned.

- Filter-bar readability at narrow viewports: the advanced-filters grid
  (`.adv-fields`) never collapsed to a single column below the 700px
  breakpoint while the primary filter bar did, leaving advanced controls
  at multi-column half width. The collapse rule now follows the base rule
  in source order — at equal specificity the later declaration wins, which
  is why an earlier-placed media query could never take effect.

- Delete confirmations on the CI-integration and collection danger-zone
  forms work again: both templates used inline `onsubmit` handlers that
  the Content-Security-Policy (`script-src 'self'`) blocks, so the
  confirmation silently never fired. Both now use the established
  `data-confirm` delegation. Found by the 2.8.0 acceptance campaign's
  template-CSP regression.

- The `kre-exec` CLI resolves its work directory from the application's
  instance path instead of the import-time constant — invocation evidence
  now lands in the correct instance in any environment that remaps the
  instance directory at runtime.

- Result-ingest safety: junit documents beyond the explicit 256 MiB
  supported parse bound are rejected as unsupported input and surfaced
  through the unparsable-evidence machinery (would-be PASSED downgrades
  to INCOMPLETE) instead of risking one heartbeatless blocking parse
  outliving the collection lease or exhausting memory.

- **Collection lease renewal now covers the normalize stage.** A report
  large enough for result insertion to outlast the 60-second collection
  lease no longer risks being redriven mid-pass while its collector is
  alive: the lease is renewed time-gated inside the insertion loop.
  Because each renewal commits, an interrupted normalize can now leave a
  committed partial result batch by design — replay reprocesses the
  remainder through the conflict-tolerant insertion path without
  duplication.

- **Re-collection content conflicts prevent a misleading pass.** When
  re-collection encounters result content that conflicts with rows
  already stored under the same identity, a would-be PASSED outcome is
  downgraded to INCOMPLETE with explicit error text, rather than
  reporting a green execution over inconsistent evidence.

- **Concurrent or replayed collection no longer duplicates artifacts
  and results.** When two dispatch worker processes scanned the same
  dispatched execution in the same tick window, both entered
  collection and every non-manifest artifact and parsed test result
  was persisted twice — inflating result counts and every downstream
  comparison and trend value. Collection ownership is now claimed by
  an atomic state transition, and artifact/result insertion is
  conflict-tolerant over new uniqueness constraints; reprocessing
  after an interruption no longer duplicates committed data. Exact
  duplicate rows already stored are reduced to one copy by the
  database migration — this removal does NOT repair previously stored
  inflated aggregates: report/chart rollup values recorded during the
  defect window are derived historical data and are not rewritten.

- **Stable report-source identity for parsed results.** Result
  occurrence numbering is now per report file with the source report
  path recorded on every row (`source_rel`), so a case's identity no
  longer depends on artifact discovery order, collection restarts or
  partial commits of other reports. Identical case names in different
  reports survive as distinct rows by construction, while replay of
  the same reports reproduces the same identity and cannot duplicate.

- **Abandoned collection claims are recovered.** A collector that
  dies after winning the collection claim no longer strands the
  execution: once its lease expires (lease expiry is the death
  signal — a live collector renews its lease through the pipeline and
  is never redriven merely for being slow), the execution is re-driven
  for collection with a bounded restart count; repeated crashes
  resolve to an auditable UNKNOWN rather than an infinite loop.
  Cancellation requests survive the re-drive.

- **Divergent re-collection is surfaced, never silently discarded.**
  When a replayed or concurrent collection pass encounters a stored
  artifact or result row whose meaningful content DIFFERS from what
  the pass just produced (the report changed between passes), the
  original stored evidence is kept and the conflict is surfaced in the
  execution error text and audit log — only exact-content replays are
  benignly skipped.

- **Cancellation requested during collection is honored.** A cancel
  that landed while the collection pipeline was already running was
  consumed by the pipeline's own state transitions and silently lost —
  the execution completed as if never cancelled. The terminal
  classification now re-reads the durable cancel intent, so a cancel
  during collection governs the terminal state; evidence collected up
  to that point is preserved.

- **Migration refuses to adjudicate conflicting historical records.**
  The idempotency migration collapses only byte-identical duplicate
  rows. Rows that share the new uniqueness key but differ in outcome,
  duration, error text or artifact metadata are evidence of genuinely
  different collection passes — the migration REFUSES with actionable
  diagnostics (execution id, path, row counts) instead of silently
  keeping one copy. Recovery: the diagnostics identify the affected
  executions; all rows are preserved untouched, so evidence can be
  exported from the artifact store first. Resolution then requires
  operator adjudication of the named duplicate rows at the database
  level (there is no product execution-deletion workflow today — that
  gap is recorded openly here rather than papered over), after which
  the migration can be re-run; the refusal is safe to retry because it
  changes nothing before the checks pass. Historical rows predating `source_rel`
  migrate with an empty source path and are never merged, because
  their pre-existing occurrence numbering already keeps them distinct.

- **Corrupted collected JUnit reports no longer risk silent green
  executions.** A report artifact that failed to parse was silently
  dropped during normalization — collected alongside passing reports it
  could hide failures and manufacture a passing outcome, and a
  malformed-only run became an unexplained incomplete. Parse failures
  are now surfaced in the execution error text with file and reason,
  audit-logged, and downgrade a would-be passing outcome to incomplete;
  well-formed non-JUnit documents collected as evidence (such as Robot
  Framework's native output.xml) remain legitimately skipped, and
  genuine test failures keep their failed verdict distinct from
  collection/infrastructure failure.

- **All non-comparison report types rendered execution-summary data
  (critical).** The comparison branch's trailing else in the report
  dispatch unconditionally overwrote the computed report, CSV and figures
  with execution-summary results for every other report type — wrong CSV
  columns, wrong charts and missing row keys across trends, failures,
  traceability, audit-compliance, framework comparison, target results,
  utilization, schedule reliability and custom reports. The comparison
  branch is now part of the dispatch chain, and the positional tuple
  contract was replaced with a named result structure so adding a field
  can never silently misalign a caller again.
- **Saved reports section hid the result of saving.** The collapsible
  saved-reports section never reopened after a save, so the report the
  user just created — and its actions — were invisible until manual
  expansion. The section now opens whenever definitions exist or one is
  active.
- **Report exports broken by arity mismatch.** The CSV/PDF/DOCX/XLSX
  export consumers still unpacked six values after the comparison
  disclosure work extended the report computation result — every export
  raised before producing output. Fixed with the named-structure
  refactor above; export batch rerun in full.

- **Comparison report filter rows silently dropped.** Filter keys outside
  the supported set and duplicate keys were silently discarded or collapsed
  last-wins when building comparison reports, so the rendered filter rows
  no longer matched the submitted ones with no explanation. Drops and
  duplicate collapses are now disclosed per filter set in the rendered UI;
  nothing applied is invisible and nothing rendered is unapplied.
- **PostgreSQL `exec_run_uuid` partial-unique index not propagated to
  already-initialized databases.** The corrective edit of the original
  migration only reached databases initialized afterwards; existing targets
  kept the defective bare-unique index that rejects repeated empty
  `run_uuid` values. New revision `j7d8e9f0a1b2` drops and recreates the
  index with the intended `postgresql_where` predicate — repeated empty
  values allowed, duplicate non-empty values still rejected — verified on
  the live upgrade path.
- **Test-isolation hardening for the development checkout.** Pytest
  sessions now write per-session guard sentinel files into the checkout
  root; while any live sentinel exists, subprocesses — including fully
  cleared-environment children — cannot resolve the owner instance path.
  Overlapping sessions cannot strip each other's protection, stale
  sentinels from crashed sessions provably go inert, and normal startup
  outside test sessions is unaffected. Release workflows fail the build
  if sensitive incident blob ids or paths are reachable from the branch.
- **Frozen offline install missing pinned wheels.** The vendored wheelset
  was never refreshed when the SSO dependency chain landed: `authlib`,
  `joserfc`, `signxml`, `ldap3`, `pyasn1`, `psycopg[binary]` and
  `typing_extensions` exact pins (plus transitive wheels) were absent, so
  offline installation of the frozen artifact could not satisfy the pinned
  requirements. The wheelset is now complete against the pinned
  requirements closure and the build-time validation passes offline.

- **PostgreSQL activation restart bricked the installation (frozen-install
  verification finding).** The migration copy wrote the
  `pg_migration_operation` marker as a bare hex token instead of the
  JSON-encoded form the settings store contract requires, so
  `all_settings()` raised on every request after the activation restart.
  The marker is now written JSON-encoded; the readers tolerate exactly the
  legacy raw-token form for that one key so installations already migrated
  by the defective build still boot and complete recovery, while unrelated
  settings corruption still raises instead of being silently masked.
- **Migration target reconfiguration deadlock.** Saving a new target while
  a migration/maintenance operation was active silently rewrote the
  recovery state (operation id, progress, fingerprint), after which the UI
  deadlocked: migration refused ("maintenance active") and abandon refused
  ("no operation waiting"). Reconfiguration is now refused while the
  operation is unresolved, with the supported resolution paths (activate
  and restart, or explicit abandon) named in the message.
- **Installer/CLI upgrade overwrite-defense self-match.** The defense
  matched any process merely mentioning the payload path — including the
  installer's own invoking shell — falsely blocking installation. Only
  genuine occupancy (executable, script or working directory inside the
  payload tree) now triggers the refusal; regression coverage proves both
  the false-positive case and the positive protection case.

- **Ingestion discarded parsed results (critical data-correctness).** The
  CI ingestion API parsed junit XML then discarded the parse — every
  ingested execution stayed a QUEUED/NONE husk, leaving Reports tables
  and charts empty despite successful pushes. Ingestion now materializes
  exactly like the import-confirm path. (0166f67f)

- **Report rollup watermark lost backfilled/delayed pushes.** The
  watermark advanced by junit build-time, not arrival-time — any CI
  result finishing earlier than the current watermark (backfills,
  delayed agents) was permanently invisible to reports. Fixed with an
  inclusive watermark rewind wired into both backfill-capable write
  paths; same-timestamp boundary loss (random hex ids losing the
  ordering coin flip) fixed in the same change set. (d1b438a7, b7d0513f)

- **Operational Logs 500 on create_all-initialized instances.** logs.py
  was never imported by the application factory, so the table silently
  never existed outside migration-built installs. (c40cbc39)

- **sso_mapping validated against a stale role list** missing the `po`
  role and carrying the nonexistent `viewer` — real cross-slice defect
  found via the new SSO admin UI. (5d17f7bf)

- **Ingest client: `--help` crashed with IndexError** when the positional
  arg was absent; added `--system/--job/--build` manual overrides so
  provenance detection is no longer env-only. (59069966)

- **external_identities.user_id was String(32) referencing Integer
  users.id** — sqlite-tolerated, fatal on PostgreSQL (both 13 and 18):
  the migration chain could not complete on PG at all. Corrected to
  Integer in migration and model; pre-fix sqlite divergence documented
  as intentional in docs/postgresql-support-policy.md. (73178084)

- **Frozen `toctl web` never started the public HTTPS tier** — the
  Cheroot frontend lived only in wsgi.py's __main__, so a frozen
  installed package was unreachable by any browser. Serving logic
  extracted to frontend.serve_production() shared by both entry points.
  (b3a391ea)

- **Frozen install dropped `--https-port`** — printed in the success URL
  but never written to web.env, silently reverting custom-port installs
  to 443. Now persisted like the legacy installer. (0b9a81da)

- **Backup creation poisoned its own transaction on PostgreSQL.** The
  alembic-revision probe inside the backup payload builder swallowed
  errors with a bare except — harmless on SQLite, but on PostgreSQL any
  probe failure aborts the whole transaction, so every subsequent
  statement in the backup request failed with InFailedSqlTransaction
  and no .tobackup could be created. The probe now runs inside a
  savepoint so failure rolls back only itself.

- **Runner capacity could be over-subscribed on PostgreSQL (critical
  concurrency).** The atomic assignment/claim conditional UPDATEs
  evaluate their active-count subquery against a statement-start
  snapshot under READ COMMITTED: two dispatchers racing one remaining
  slot on different executions both counted zero active and both won,
  then deadlocked each other's launch claims. SQLite's single-writer
  lock had serialized the statements and masked this entirely. Capacity
  admission now locks the runner row FOR UPDATE first, so the loser
  waits for the winner's commit and re-evaluates against committed
  state; verified by the multi-process contention suite passing on
  PostgreSQL 18.

- **Frozen installer never shipped the worker-download assets.**
  `toctl install` copied only app/, 3rdparty/ and deploy/ — packaging/
  (Windows worker installer, Linux worker tarball, corresponding
  sources) never reached installed payloads, so the Admin-UI worker
  download rendered the not-bundled state on every frozen install.

- **Packaging asset resolution was not layout-aware.** The download
  routes looked for packaging/ only beside the application package —
  correct for source-tree installs, never correct for the frozen
  onedir layout (app/_internal/testorchestrator). Resolution now
  searches upward through the install-layout candidates.

- **PostgreSQL verification-fixture portability, batch 2.** Report
  serving, secret-scope acceptance, reporting-labs and setup-readiness
  fixtures seed real parent project/runner rows instead of dangling
  identifiers PostgreSQL rightfully rejects; inherently sqlite-scoped
  tests (raw sqlite3 driver concurrency semantics, sqlite-file update
  backup requirements, sqlite-file migration inspection) are honestly
  classified sqlite_only and skip in PG verification mode rather than
  being rewritten to fake portability.

- **PostgreSQL verification harness lifecycle.** Per-test PostgreSQL schemas
  now model the SQLite database-file semantics correctly: restarting an app
  on the same test database preserves data, using a different test database
  name isolates it, and independent worker subprocesses can attach to the
  intended shared test schema instead of dropping it underneath the parent.
  Test engines are explicitly disposed and per-test schemas are cleaned up
  after use, preventing the hundreds of idle PostgreSQL backends and schema
  leakage that OOM-killed the PG18 verification cluster. SQLite behavior is
  unchanged.

- **PostgreSQL migration-evidence portability.** Migration regression tests
  no longer bypass the application database with SQLite-only file engines,
  SQLite PRAGMA inspection, URI filename parsing, or integer boolean binds.
  The same migration checks now run dialect-correctly on SQLite and
  PostgreSQL; verified focused batches pass on both backends.

- **Execution-target removal on foreign-key-enforcing backends.** Removing a
  runner after its active work finished now dissociates the terminal execution
  rows that reference it before deleting the target, so PostgreSQL enforcement
  no longer makes completed history an accidental permanent block. Active
  executions still block removal exactly as before.

- **PostgreSQL verification-fixture portability.** Regression fixtures that
  previously inserted dangling runner/project/schedule identifiers under
  SQLite now seed real parent rows; schedule-fire failure injection uses a
  valid target with an injected dispatch failure; timestamp assertions
  normalize aware/naive storage representations; operational-log tail requests
  URL-encode timezone-aware ISO instants; and concurrent creation of the
  intentionally shared multi-process PostgreSQL schema treats duplicate-schema
  races as success. The focused 17-test batch covering these cases passes on
  both SQLite and PostgreSQL 18.


- **Windows embedded Buildbot workers now ship a complete pywin32 runtime.**
  The Windows package bundles the declared pywin32 dependency and exposes its
  `win32` module directories to the embedded Python runtime. The installer
  verifies `win32api`, `win32service`, `win32event`, `pywintypes`, and
  `pythoncom` using the packaged interpreter during installation, preventing a
  web/master-only installation whose embedded workers silently cannot start.

- **Windows controller and worker execution-path corrections.** Windows SSH
  dispatcher steps now use Windows command syntax, POSIX probe bytes are not
  mangled by Windows text translation, artifact collection preserves independent
  worker output, and evidence download paths are contained to the intended
  artifact archive. These corrections affect only the execution/packaging paths;
  no public execution-state format was changed.

- **Framework project-root execution corrected for Python frameworks.** pytest,
  pytest-bdd, and behave executions now run from the configured framework
  project root rather than the bare repository checkout, matching discovery.
  Nested project roots containing spaces or non-ASCII characters are supported.
  Postman/Bruno had the same correction earlier in this release series.

- **Local non-KRE framework runtimes can complete execution readiness.** The
  readiness probe is no longer incorrectly restricted to remote runners, so a
  valid local pytest/behave-style runtime can reach `ready-execution` through
  the normal validation flow.

- **Runner-capacity edits now synchronize generated Buildbot configuration.**
  Changing a runner's maximum slot count through the portal updates the
  generated worker target configuration, preventing stale capacity from being
  enforced after the edit.

- **Application logging is preserved across migrations and frontend startup.**
  Alembic migration execution no longer displaces application logger
  configuration, and installed frontend startup keeps migration/runtime logs
  available for troubleshooting.

- **LDAP/Active Directory production corrections.** Directory discovery now
  uses the configured provider connection settings, LDAPS certificate and
  hostname validation remain enforced, and unreachable-directory connection
  attempts are bounded so an outage produces a timely authentication failure
  instead of an unbounded wait. Positive authentication, directory search,
  least-privilege bind use, group-to-role mapping, disabled-account and
  wrong-password rejection, unknown-CA/hostname-mismatch rejection, and outage
  recovery were acceptance-tested through the Linux product path.

### Installation, upgrade, and compatibility notes

- The Windows installer remains **unsigned**. Windows SmartScreen or
  unknown-publisher warnings are expected; verify the published SHA-256 before
  installation rather than disabling operating-system protections.
- Linux and Windows installers preserve existing configuration and secrets
  during supported replacement installation. The installer refuses unsafe
  downgrade/replacement when the active database cannot be assessed.
- Buildbot 4.3.0 corresponding-source archives accompany both platform
  packages because worker components are bundled for portal-side download.
- PostgreSQL support remains constrained by the documented database support
  policy; do not treat development or acceptance verification as a blanket
  guarantee for every production topology.
- The login redesign is deferred to 2.8.1 and is not part of this release.

### Known limitations

- Windows-hosted LDAP/LDAPS smoke is an accepted coverage gap for this release;
  it is not claimed as passed. AD/LDAPS acceptance was performed through the
  final-source Linux product path against an isolated Active Directory fixture.
- Installed behave acceptance was performed on Linux. Windows behave execution
  is not claimed as release acceptance evidence.


### Documentation

- **PostgreSQL application-database audit started.** Documented the existing
  `TO_DATABASE_URI` entry point, SQLite-specific JSON/locking/updater risks,
  migration verification requirements, and the unresolved owner-approved
  driver dependency decision. PostgreSQL is not yet a supported production
  database option and no driver dependency was added.

- **PostgreSQL portability fixes without new dependencies.** SQLite-specific
  database code now uses dialect-aware helpers: JSON extraction compiles to
  SQLite `json_extract` or PostgreSQL JSONB operators according to the active
  dialect; schedule claiming recognizes PostgreSQL lock SQLSTATEs in addition
  to SQLite locked/busy text; the updater rejects non-SQLite application
  databases with a clear unsupported-backup error instead of treating the
  connection URI as a filename; datetime window binds use naive UTC on SQLite
  and aware UTC on `timestamptz` across reports, dispatch, schedules, log
  export, and API filters. Verification is static/dialect-level only — no
  PostgreSQL server was available, and live verification remains required
  before PostgreSQL can be claimed as supported.



### Dependencies
- Upgraded for 2.8.0 (security/bug-fix currency; validated on sqlite +
  PostgreSQL matrices, SAML/SSO negative paths, offline install,
  Windows payload build): certifi 2026.10.23→2026.11.20,
  charset-normalizer 3.5.2→3.5.3, boto3/botocore 1.44.10→1.44.18,
  dulwich 1.2.21→1.2.22, fonttools 4.68.0→4.69.1,
  SQLAlchemy 2.1.8→2.1.9, argon2-cffi-bindings 26.1.0→26.2.0,
  lxml 6.1.3→6.2.1, plotly 7.1.0→7.2.0, psycopg 3.2.13→3.3.9,
  cryptography 50.0.2→51.0.0, authlib 1.9.10→1.9.11,
  signxml 5.3.1→5.4.0 (additive upstream ML-DSA support; no change to
  the validation paths in use — post-quantum work itself remains
  deferred post-2.8.0).
- Held back with concrete reasons: paramiko 3.5.1 (4.x/5.x remove
  DSSKey — the agentless key-loading chain accepts legacy DSA-target
  keys; support is not dropped silently — and pull in invoke as a new
  core dependency), python-dateutil 2.9.0.post0 (botocore 1.44.18
  pins python-dateutil<3.0.0 — hard incompatibility), joserfc 1.8.0
  already current.

## [2.7.0] — 2026-11-27

Released on `main` from the merged repository-discovery branch.
Schema changes so far: `projects.retention_json`
(project-level retention overrides); earlier 2.7.0 migrations add
`framework_projects`, `discovered_items` framework/selector/
provenance columns, `artifact_stores`, and discovery fingerprints.
New migration `n2b3c4d5e6f7` adds `secret_refs.scope_json` +
`migration_pending`; `o4b5c6d7e8f9` adds
`runtime_connections.licensing_mode` / `license_refs` /
`license_server_url`; `p5c6d7e8f9a0` adds `api_tokens.expires_at`.

### Added

- **Test tree view (Test tab default — owner decision, recorded).** Read-only inventory tree —
  collection → suite → test cases — with per-level counts, repo badges
  (repository-defined items refreshed on sync), per-framework
  granularity labels (Cypress is file-level only), stale-member badges
  (render-time diff against the current inventory, warn-only — entries
  are never dropped), and last-result badges from a single rollup
  query. Keyboard-navigable (ARIA treeview: arrows, Enter/Space,
  `aria-expanded`, roving tabindex). All discovered content is escaped.

- **Schedule target kinds.** Katalon schedules target a test suite, a
  test suite collection, or a plan — matching the run form. Other
  frameworks target a discovery selection or a plan. The item picker
  filters by kind; collections show member suites and run mode
  read-only. The server validates kind match and rejects mismatches
  with a clear message, ignores picker values for plan targets,
  requires at least one target, and never fails validation silently.
  Timeout/overlap examples state collection semantics (timeout covers
  the whole collection run; a collection is one run for overlap).
  Legacy projects without framework-project rows still offer
  `katalon`; old schedules open, save and run as before.

- **Schedule form per-framework fields.** Jest (test path/name
  patterns), Postman/Newman (collection, environment, folder,
  iterations) and Bruno (collection folder, environment, tags) join
  the framework selector; values map onto the execution-native run
  config the dispatch layer already consumes. Switching framework
  never carries hidden foreign values; the server rejects foreign
  fields by name.

- **CI API token expiry (P3.13).** Optional `expires_at` — default 90
  days at creation, adjustable 1–3650 days, explicit never-expires
  opt-out. Existing tokens migrate to NULL and stay valid. An expired
  token is denied like a revoked one, the denial is audited, and the
  integrations page surfaces expired / days-left (warning ≤14 days) /
  never distinctly. Migration `p5c6d7e8f9a0` (additive, rollback
  verified).

- **KRE licensing modes — online / offline / private.** A KRE runtime
  now declares its licensing mode explicitly
  (`runtime_connections.licensing_mode`, migration
  `o4b5c6d7e8f9`): `online` keeps the existing `-apiKey` credential
  contract (unchanged for all existing runtimes); `offline` needs no
  API key and instead uses genuine Katalon-issued `.lic` files in the
  execution account's `~/.katalon/license` — either
  operator-provisioned or managed through new `license`-kind secrets
  delivered per-run and installed under a `to-<sha>.lic` ownership
  prefix (operator files never touched, `.to_managed` ledger,
  persistent across runs); `private` emits `-serverUrl=<url>`
  alongside the API-key credential. The missing-credential dispatch
  gate is licensing-mode aware, and the **local dispatch path gains
  the gate it previously lacked**. There is deliberately no "hybrid"
  execution mode — hybrid deployments run online- and
  offline-configured runtimes side by side. The readiness probe
  reports the actual execution account, license dir, .lic inventory,
  and managed-marker state without attempting activation. See
  `docs/kre-licensing-modes.md`.

- **Credential authorization scope.** `runtime`-kind secrets now carry
  a grant list (`scope_json`) matching project / runtime / runner
  identities; every dimension is a list — non-empty must contain the
  identity, empty is a wildcard. Dispatch denies resolution with a
  machine-readable `credential-scope` error when no grant covers the
  execution, checked at claim time so revocation is effective. New
  secrets default-deny; saving a `credential_ref` on a runtime records
  a pending association which never bypasses enforcement. Admins edit
  grants on the Secrets page; migrating secrets get grants derived
  from their concrete existing runtime associations (restricted
  `allowed_projects` are preserved inside the grant) and are flagged
  `migration_pending` for review — no automatic broadening.

- **Repository discovery + framework projects.** A Git binding can
  carry named framework projects (`pytest`, `robot`, `playwright`,
  `cypress`, `jest`, `gtest`, `behave`, `pytest-bdd`, `postman`,
  `bruno`, `katalon`). Each project selects its discovery adapter;
  items carry framework, selector (`node_id`), granularity, and
  provenance (`static` preview vs `native` worker collection).
  Candidate items are never executable until validated.

- **Execution-level runtime readiness.** Toolchain probing
  (ready-discovery) is now distinct from execution readiness
  (ready-execution): the (runtime, project) pair must validate —
  association, framework compatibility, validated discovery, engine,
  workspace permissions, browser/plugin evidence, and a result
  ingestion path. Dispatch refuses non-KRE runtimes without current
  per-project evidence; `native_collect` discovery keeps the
  toolchain-only gate. Invalidation on probe results, runtime edits,
  and project-association changes. UI explains every state and offers
  the Validate-for-project action. KRE's existing flow is unchanged.

- **Artifact stores (durable results/artifact storage).** Per-project
  destinations of kind `local` / `mounted` / `s3` with display name,
  per-kind config, active/retire lifecycle, and connection testing.
  S3-compatible stores support endpoint, bucket, prefix, credential
  reference (secrets store only — never inline), and a custom CA
  bundle constrained to administrator-approved roots. Historical
  artifacts keep their original store reference and stay retrievable
  after destination changes.

- **Object Storage Provider selector.** The artifact-store form now
  offers Amazon S3 / Azure Blob Storage / Google Cloud Storage /
  Other S3-compatible with per-provider fieldsets and a store-edit
  flow. Azure Blob uses the documented REST API (Shared Key or SAS,
  no new dependency — `requests`); GCS uses its official XML-API/HMAC
  interop on the existing boto3 stack. Live PUT/GET against Azure/GCS
  is not covered by an emulator on this environment — see the storage
  verification report.

- **Native GoogleTest execution on Windows workers.** The POSIX-only
  gate is removed: Windows PB workers now run gtest suites through a
  staged Python driver (`.to_gtest_run.py`) executed by the runtime's
  configured interpreter — subprocess argv lists (no cmd quoting),
  per-binary `--gtest_filter`/`--gtest_output=xml` runs, sha256
  build-manifest, prepare/configure/build steps, `fail_if_no_test`
  probing, list-tests support, and exit codes matching
  `classify_exit`. Execution uses the `posix=False` spec path —
  Job-object kill-on-close semantics on cancel/master-loss, no sh
  or pidfile dependency. The runtime's `executable_path` is the
  interpreter (e.g. `C:\Python312\python.exe`); the test binary comes
  from discovery/selection as before.

- **Runtime concurrency enforcement.** A KRE runtime's saved "Max
  parallel sessions" is now effective at dispatch: executions beyond
  the cap stay queued with a capacity reason instead of starting
  uncontrolled processes. The cap is checked under the same atomic
  claim as runner slot assignment, so simultaneous submissions cannot
  over-admit; capacity is only released on confirmed termination or
  explicit reconcile — an SSH disconnect never frees a slot. Configured
  capacity stays distinct from KRE license entitlement, which the
  product does not probe. Verified end-to-end on both supported
  topologies — agentless Linux SSH and a Windows PB worker running
  as SYSTEM/session-0 — with controlled synthetic launchers:
  simultaneous submissions, real overlap (process evidence), queueing
  at capacity, cancel and timeout isolation, connection/worker
  interruption without duplicate dispatch, per-execution credential
  ACLs and cleanup, zero orphaned processes, and serialization when
  the cap is set to one.

- **Separate retention policies.** Artifact files and execution
  metadata/parsed summaries now have independent retention (global
  defaults + per-project overrides; operational logs keep their
  existing separate setting). Preview-affected-records before
  enabling destructive policy, explicit confirmation for sweeps,
  audit records on every cleanup. Active executions, in-flight
  transfers, and unverified staged files are never deleted. Expired
  artifacts render as `expired` state — never unexplained
  missing-file errors; the execution summary remains available.

### Changed

- **`authoring.cleanup_abandoned` is wired into the reconcile loop** —
  f00557d8 added it with tests but never invoked it; abandoned drafts
  accumulated forever. Only user-abandoned drafts are touched.
- **`.run` installer build default tracks the current release** — the
  hardcoded 1.9.0 fallback silently wrapped a stale payload; the
  default is now derived from `release/release.json`.

### Removed

- **`adapters/updater.py` placeholder seam** — unwired
  `NotConfiguredError` stub; the real updater lives in
  `testorchestrator/updater.py` with the full verify/drain/apply/
  activate/health-check flow.

### Fixed
- **Windows KRE cancellation/process-tree kill.** The PowerShell
  credential launcher set `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` through
  a nested-struct member assignment, which PowerShell writes to a copy;
  the limit silently remained zero and a force-killed wrapper could
  leave the KRE child alive. The launcher now copies the nested limit
  struct out, mutates it, and copies it back. Verified on the Windows
  acceptance guest: `taskkill /F` on the wrapper killed the child,
  removed the staged credential before launch, and leaked no fixed-key
  material into wrapper output. Regression coverage pins the copy-back
  contract.

- **Windows controller upgrade preserves install identity and sessions.**
  The NSIS installer rewrote `testorchestrator.env` before invoking
  `init_env.py`, erasing the existing generated `TO_SECRET_KEY` and
  `TO_INSTALL_ID`; every upgrade regenerated them and invalidated
  sessions/install identity. Deterministic installer wiring is now
  merged into the existing env file, preserving generated secrets and
  operator-added lines while still updating installer-owned keys.
  Regression coverage pins the merge behaviour.

- **Upgrade blocker — installer payload-copy defense (owner ruling from
  the production-like 2.6.0 upgrade cell).** A service unit missing
  from the documented stop list (`testorchestrator-buildbot-ssh`)
  survived the upgrade procedure, held the payload python busy, and
  the copy crashed mid-write — a half-written hybrid install with all
  services down. Both installers (source `scripts/install.py` and
  frozen `toctl install`) now stop every active `testorchestrator-*`
  unit themselves before copying, scan `/proc` for any process still
  referencing the payload tree, and refuse to write until it is
  stopped — no more brick-by-partial-copy. Regression tests
  `tests/test_installer_upgrade_defense.py` (8/8). The Admin Manual
  upgrade procedure gained the missing unit, a post-stop survivor
  check, and a description of the installer safety net.

- **D-NODE-SUBDIR-WORKDIR — node framework execution in monorepo
  subdirectories.** The execution workdir, the `package-lock.json`
  check and spec paths now follow the framework project root
  (`fp.test_roots`) instead of the repository root — jest in a
  monorepo subfolder runs `npm ci` and the CLI in the correct
  directory, with spec paths rebased. Also fixes a pre-existing latent
  crash in the deps-step builder (`run_config` read as a method).

- **Native collection in monorepo subdirectories.** The collector
  script (`.to_collect.js`) is referenced relative to the actual
  execution workdir — previously it was staged at the source root and
  missed with MODULE_NOT_FOUND whenever the project sat in a
  subdirectory.

- **Native collection inventory paths.** Node collectors emitted
  absolute worker-local paths which ingestion stored verbatim,
  polluting inventory with unusable rows. Collectors now emit
  framework-root-relative paths, and ingestion re-prefixes the project
  root for monorepo layouts so native rows merge with static rows.

- **Native collection outcome reflects the operation.** A successful
  collection ended INCOMPLETE because junit aggregation over zero
  cases cannot pass; the outcome now reflects ingestion success.
  Ingest errors were additionally written to a nonexistent attribute
  and silently dropped — they are persisted in `error_text`.

- **Execution snapshots always pin the source sha.** A headless or
  API caller that omitted `source_sha` produced executions with no
  reproducibility pin; the binding's synced sha is now pinned by
  default.

- **Readiness probes advance without UI interaction.** Probe
  completion was processed only when someone opened the
  infrastructure page — an unattended install could never become
  ready. The worker maintenance loop now polls pending probes every
  tick.

- **Probes detect npx-incompatible runtime executables.** A
  node-framework runtime pointed at `node` instead of `npx` passed
  the PATH probes but died at dispatch (`bad option: --no-install`).
  The probe now tests the configured executable with the exact
  invocation shape dispatch uses and fails readiness with a clear
  message.


- **D-ARTIFACT-SUBDIR — artifact collection now follows the execution
  workdir.** The node-framework exec spec hardcoded
  `report_src="src/Reports"`, but subdirectory frameworks (Bruno at
  its collection root, nested monorepo layouts) write reports inside
  their workdir — nothing was ever uploaded and every such run falsely
  ended INCOMPLETE despite the test CLI passing. `report_src` now
  follows the execution workdir. Regression test
  `tests/test_report_src_workdir.py`.

- **Native collect refusal for collector-less frameworks.** Bruno,
  Katalon and Postman have no collector script — a native collect
  request previously failed deep in the pipeline and poisoned the
  framework project's `discovery_status` to `failed`, blocking all
  later dispatch. Collect is now refused early with a clear message
  pointing at static discovery, the refusal never touches
  `discovery_status`, and a pinned test loops over every
  collector-less framework. Jest native collect runs `deps_prepare`
  first (npm ci **without** `--ignore-scripts` — install scripts
  execute; explicit admin action only, same role gate, audit event
  with lockfile hash, timeout caps and lockfile requirement as the
  dispatch path). With deps preparation off, collect fails clearly —
  except when `node_modules` is vendored in the repository, the
  documented exception — and never silently skips the install.

- **POSIX probe scripts — syntax regression guard.** The Bruno probe
  carried a stray `)` that failed `sh -n`; all six POSIX probe scripts
  are now syntax-checked by `tests/test_probe_script_syntax.py`.

- **ISS-023 — cancel intent now governs the terminal state across
  Buildbot retries.** A cancel racing a retry could be lost: the retry
  completed with passing results and the execution reported
  `completed`/passed despite the operator's cancel. The classification
  captures cancel intent before the collection pipeline, clears
  contradictory unrequested-abort text, and refreshes the row before
  reading intent (a heartbeats-stale row could misclassify a requested
  cancel). Verified live on Linux ssh transport: queued, dispatched,
  running and mid-retry cancels all end `canceled` — the mid-retry
  cell (`7aaaf9e5849e`) killed the dispatcher mid-run, the cancel won
  the retry window and no retry ever ran.
- **ISS-024 — ssh remote workdirs are bounded.** `to_ssh_exec` never
  removed per-execution remote directories; 1.5G accumulated on the
  acceptance guest filled /tmp and broke SFTP staging. Workdirs are
  removed after collection (success, failure, confirmed cancel) and a
  preparation-time sweep removes stale marker-carrying siblings older
  than 24h — foreign directories are never touched; `keep_workdir` is
  an explicit debugging opt-out still bounded by the sweep.

- **ISS-022 — blocked Windows retries no longer execute; executions
  classify UNKNOWN.** A retry blocked by the prep-step guard
  (`TO_RETRY_BLOCKED`, exit 70) previously continued through
  fetch-source and re-ran the test CLI to completion because
  `ShellCommand` defaults `haltOnFailure=False` — the no-relaunch
  policy violation was invisible, the execution even showed
  `completed`. All pre-run gate steps now halt on failure, the
  portal checks for the block marker before accepting results, scans
  the correct Windows step (`prep_1`, buildbot dedups duplicate step
  names), and the execution classifies `UNKNOWN` with the
  retry-blocked message per the W6-kit spec. Verified end-to-end on
  Windows PB (worker killed mid-run): the retry halted after prep,
  no run step, state UNKNOWN. Regression tests in
  `tests/test_retry_prep.py` (14 tests).

- **SSH private keys pasted into forms no longer corrupt (ISS-021).**
  HTML form submission normalizes textarea newlines to CRLF, so a
  private key pasted into the ssh-target form was stored with `\r\n`
  line endings verbatim — the materialized key file then failed to
  parse in both OpenSSH and paramiko ("error in libcrypto") and every
  ssh-target execution failed authentication. `store_secret` now
  normalizes CRLF to LF for `ssh`-kind secrets (key material is
  LF-format by spec); other kinds are stored verbatim. Regression
  test in `test_infra.py` pins both behaviors. Surfaced on the Linux
  acceptance VM when the e2e-ui suite re-seeded the ssh target
  through the UI form — the failure chain (probe verdict → validation
  gate → dispatch refusal) correctly reported it as an ssh-target
  problem rather than fabricating success.

- **KRE credential delivery hardening.** Delivered credentials now
  land inside a prep-created restricted drop dir (`build/.to_cred`:
  0700 on POSIX, SYSTEM+Administrators DACL on Windows) instead of a
  window where the file was briefly world-readable; the POSIX writer
  applies its mode at `open()` time and SSH workdirs are chmod 700
  before staging. `credential_ref` correctly wins over the legacy
  `credential_file` when both are set, matching the documented
  precedence.
- **KRE credential-error acceptance defects.** Three defects found by
  the credential-error acceptance matrix on the remote POSIX PB
  transport: a KRE runtime with neither `credential_ref` nor
  `credential_file` launched KRE with no `-apiKey` and reported
  COMPLETED (now fails `config` before any transport work);
  `kre_cred_exec.sh` rejected the delivered `../.to_cred/cred` path
  form so every credentialed KRE run on a remote POSIX PB worker
  failed (now accepts absolute paths or the per-run `../<name>` form);
  and `kre_cred_exec:` errors were unconditionally classified `config`
  (credential value/content problems stay `config`; file, permission,
  and missing-executable problems now classify `infrastructure`).
- **Interrupted runs can no longer report PASSED from partial
  evidence.** `exit_status` was set on every reconciled run, so
  `_normalize`'s `completed` flag was always true and a killed run
  (exec_timeout, watchdog, worker loss) whose surviving junit was
  all-pass reported outcome PASSED — a false-pass surface for
  API/CI consumers (ISS-014). An interrupted run now asserts only
  observed failures: nonzero exit + all-pass/no-failure evidence →
  `incomplete` with an `execution.interrupted_partial` audit
  record; observed failures still classify `failed`. Clean exits
  are unaffected. Verified live on Windows PB (gtest
  `--gtest_repeat=-1` killed at watchdog) and Linux PB
  (exec_timeout).
- **SSH transport: license rejection no longer masked as `config`.**
  A failed KRE activation still prints KRE's argv-validation complaints
  ("Cannot find project"), which outranked the generic license fallback
  in `classify_error` — genuine license rejection over SSH surfaced as
  `config` ("ssh remote group terminated") instead of `license`.
  Activation-failure markers (incl. "Failed to activate with API key")
  now outrank config markers whenever activation never succeeded;
  successful runs that later hit a real config problem still classify
  `config`. Verified live on the SSH transport with real `katalonc`
  rejecting a synthetic key (`error_kind=license`, ex
  4da4bae36ad04e4c98f84615792a48bd).
- **Playwright native collector: file path for `--list` 1.4x+ schema.**
  `playwright test --list --reporter=json` moved the file path from
  `suite.location.file` to `suite.file` / `spec.file`; collected items
  came back with an empty `path`, producing unusable native inventory
  rows (ISS-015). The collector accepts all three locations; verified
  live against Playwright 1.65.1 on a Linux PB worker.
- **Cypress native collect no longer poisons discovery status.**
  Cypress has no native list command, so its collector is an
  intentional no-op — but `apply_native_inventory` treated the empty
  item list as a failed collection and set
  `fp.discovery_status = "failed"`, blocking every subsequent cypress
  execution through the `_fp_item_gate` (ISS-016). No-op collect runs
  (`"noop": true`) now leave inventory and discovery status untouched;
  the informational warning still surfaces on the run. Verified live.
- **Node native collectors spawn correctly on Windows workers.**
  The staged playwright/jest collectors invoked `npx` literally —
  on Windows that resolves to `npx.cmd`, which Node >=20.12 refuses
  to exec without `shell: true` (ENOENT then EINVAL), and the
  deps step is skipped for collect by design so npx bin resolution
  could fall back to PATH and hit an unrelated `playwright` binary
  (a Python `playwright.exe` presents a different CLI —
  `unknown command 'test'`) (ISS-017). Collectors now run the staged
  `node_modules` CLI deterministically via `node` — vendored POSIX
  `.bin` shims never execute on Windows — and fall back to
  `npx`/`npx.cmd` with `shell: true` on win32 only when no staged
  package exists. Verified live on a Windows PB worker: real
  `playwright test --list` produced test-granularity items.
- **GoogleTest native collection and exact parameterized selection.**
  Collect runs carried no framework settings (`fp.settings()` was
  only folded into `run_config` for item dispatches, never for
  `native_collect`), so `executables` resolved empty and the
  collector exec'd the `.` test-root as a binary — zero items,
  `discovery_status=failed` (ISS-018). The collect run now snapshots
  project settings like item dispatches do; the staged collector
  glob-expands `executables` patterns (`build/*`) against the
  checkout instead of exec'ing them literally. Parameterized
  instances collected `AddsUp/0  # GetParam() = 1` verbatim — the
  annotation is not filterable and never matched junit identity;
  node_ids are now the canonical name. Selecting a collected
  `<exe>||Suite.Test` item now sets `spec` + exact `--gtest_filter`
  (previously it ran the whole binary). Verified live on a Windows
  PB worker: collect surfaces `Arith/ParamAdd.AddsUp/0,1,2`,
  param-exact dispatch produced an isolated PASSED/FAILED result,
  full-binary run produced all three.
- **Busy runtimes no longer fail auto-picked executions.**
  `pick_runtime` excluded any runtime at its concurrency cap, so a
  queued execution on a single-capacity runtime failed "no enabled
  compatible runtime" instead of waiting for the slot. Auto-pick now
  prefers runtimes with free capacity but falls back to a busy one —
  the capacity claim holds the execution QUEUED.
- **Test harness credential-wrapper argv.** `bb_local_stub.py`
  dropped `spec.executable`/`spec.args` when rendering the
  credential wrapper — the stub ran `sh wrapper cred sh` instead of
  the real exe (latent; only surfaced once pipeline fixtures carried
  real credentials). Now mirrors the master.cfg argv construction.
- **Project-scope authorization on runtime picks.** An explicit
  `runtime_id` in a run request now enforces the runtime's
  `allowed_projects` (and the bound runner's) — the check previously
  applied only to auto-picked runtimes. KRE runtimes can also be
  associated to projects through the same route as other kinds.
- **Buildbot web UI theming.** The bundled Buildbot UI now uses the
  product palette via `www.theme` (`bb-sidebar-*` variables mapped to
  the app's `--sidebar-bg`/`--sidebar-fg`/accent values) instead of
  Buildbot's stock blue theme.
- **Project dashboard chart blowout.** The daily pass/fail bars on
  a project's Dashboard tab were sized `2 + count × 14` px with no
  normalization — a busy day produced ~1300px columns inside the
  90px chart. Bar segments now scale to the peak day's total and
  the chart box clips overflow.
- **Guided-wizard framework picker alignment.** Step 1 radios
  inherited the global `.field input { width: 100% }` rule,
  leaving each radio detached full-width above its label. The
  picker is now a grid of clickable tiles (radio + name +
  description per card) with an accent highlight on the selection.
- **Real-framework matrix defects** (found during Linux worker +
  SSH-only acceptance against real toolchains):
  - Discovery glob engine could not evaluate minimatch extglobs
    (`@(...)` `?(...)` `+(...)` `*(...)` `!(...)`) — playwright/jest
    `testMatch` defaults never matched spec files.
  - postman/bruno probe scripts emitted `newman=`/`bru=` markers the
    readiness summarizer never consumed — probe verdicts could not
    reach `ready` and dispatch stayed gated.
  - `Reports/`/`Reports/junit` not pre-created in the exec workdir —
    jest `--outputFile`, newman junit export and bru
    `--reporter-junit` failed ENOENT (POSIX exec wrapper, Windows
    prep, SSH run.sh all covered).
  - jest file-granularity items were not mapped to `spec` — a
    suite-file selection ran the whole jest suite.
  - `kre.classify_error` matched the bare word "license" — KRE logs a
    benign "Failed to activate with TestCloud license" fallback in
    every run, so unrelated failures misclassified as license.
  - jest's `Reports/jest.json` contract was collected but never
    parsed into TestResult rows — failing runs verdicted "no result
    data" and clean passes surfaced `incomplete`. `parse_jest` now
    feeds the canonical ingest (framework-gated, sha-deduped).
  - gtest driver passed `--gtest_fail_if_no_test_selected`
    unconditionally; gtest versions that don't know the flag (e.g.
    libgtest 1.14) print help and exit 0 having run nothing — a
    silent vacuous pass. The driver now probes `--gtest_help` per
    binary and fails when no result XML was produced.
- **Windows worker defects** (found during Windows 11 PB-worker
  acceptance against real toolchains):
  - Probe spec never set `posix` — Windows workers were sent POSIX
    `sh` probe scripts.
  - `probe.cmd` scripts (pytest/robot/node) used cmd constructs that
    abort or double-fire: `call :label` inside `if`/`for` parens,
    bare `npx`/`npm` (.cmd shims transfer control permanently),
    `A && (B) || (C)` emitting both branches, unescaped parens in
    marker text. Rewritten errorlevel-style with `.cmd` helper files.
  - `_cleanup_win_argv` exited 1 — suppressed `Remove-Item` errors
    still propagated through `$?` to `powershell -Command`.
  - `ELECTRON_RUN_AS_NODE=""` in the exec env map broke Cypress on
    Windows — an empty-valued variable is still present in the
    environment block and Electron honours it (`MODULE_NOT_FOUND`,
    empty requireStack). The key is omitted on Windows workers.
  - postman/bruno/gtest had `unsupported-on-windows` probe
    short-circuits despite Windows exec paths — replaced with real
    `probe.cmd` implementations.
  - Robot probe treated `python -m robot --version`'s exit 251
    (informational) as missing — now output-based like POSIX.
- **S3 artifact retrieval** after staging removal — objects now stream
  via `open()` to a bounded staging file with sha256 verification and
  deterministic cleanup (concurrency cap, size ceiling, ENOSPC
  handling, abandoned-temp sweep on startup).
- **Mounted-share blocking** — share I/O runs on a bounded executor
  (2 workers, 20 s cap): an NFS `hard`-mount outage returns a prompt
  `StoreError` instead of parking request threads; recovery is clean.
- **Buildbot KRE failure classification** — license/config/
  infrastructure kinds are now derived from the run log instead of
  the generic "no result data" verdict.
- **KRE on remote workers** (found during the remote-worker
  acceptance matrix — the exec argv previously embedded the
  controller-host path of `kre_cred_exec.py`, unreachable from any
  remote worker, and the script itself was POSIX-only):
  - The credential resolver is now staged **per execution** — inside
    the source archive as `src/.to_kre_cred_exec.py` on PB workers
    (run under the worker interpreter: `python` on Windows,
    `python3` on POSIX), SFTP'd into the remote workdir on SSH
    targets. `credential_wrapper` in the exec spec is the staged
    name; `helper_sha256` records the staged content for evidence.
  - `kre_cred_exec.py` is portable: Windows runs under a
    kill-on-close job object; POSIX launches the engine in its own
    process group and kills the pgid so `katalonc`'s java child
    cannot outlive the wrapper while holding a license.
  - Readiness probes validate the real remote path: KRE executable
    version, worker interpreter, and staged-helper executability
    (`helper_exec=ok`), not just executable presence.
  - Classification distinguishes the layers: helper failures
    (`kre_cred_exec:` → `config`, never a license verdict), genuine
    KRE activation rejections (`license`), post-activation KRE
    config complaints (`config` — outranking generic license words,
    which fixes a truncated-tail misclassification), step kill
    markers (`infrastructure`).
  - Agentless-SSH: terminal failure confirms remote process-group
    death (the detached run otherwise holds the license after a
    timeout); SSH failure classification reads the SFTP'd `run.out`
    artifact (SSH builds have no worker step stdout); a refused
    buildrequest cancel is surfaced and re-issued every tick until
    the buildrequest completes.
- **Offline packaged install** — the vendored wheel set now includes
  the pinned boto3 dependencies (boto3/botocore/jmespath/
  python-dateutil/s3transfer) so S3 support resolves without network.
- **Managed KRE credential delivery + target-native launchers**
  (replaces the interim `.py` helper and the operator-placed key
  file on remote targets):
  - `credential_ref` is now the supported path on every topology:
    an authorized user stores the KRE API key as a `runtime` secret
    (System → Secrets) and selects the reference on the runtime.
    Per execution, the portal stages a 0600 file and delivers it —
    Buildbot `FileDownload` (`.to_kre_cred` at the build root) on PB
    workers, SFTP `run.cred` into the run workdir on SSH targets.
    No operator-placed file, no manual copying, nothing inside the
    source archive or artifacts; every kill/cleanup path removes it.
  - The credential resolver is now `kre_cred_exec.sh` (POSIX,
    plain `sh` — no `python3` requirement) and
    `kre_cred_exec.ps1` (Windows `powershell -File`, kill-on-close
    Job Object — no `python` requirement). Both are staged per
    execution with a `helper_sha256` provenance record; the helper
    scrubs `-apiKey=` from KRE's own echoed argv before step
    capture, and the key never appears in helper argv.
  - POSIX kill semantics fixed: KRE runs in the launcher's process
    group so Buildbot's step `killpg` and the SSH group kill both
    reach it (a `setsid`'ed engine escaped both and could orphan a
    licensed run); a pid-directed signal now kills the whole child
    tree so `katalonc`'s java grandchild cannot survive holding the
    license.
  - Credential failure kinds are distinct: unknown reference and
    wrong-kind secret → `config`; undecryptable material →
    `infrastructure`; only a genuine KRE rejection → `license`.
  - The legacy `credential_file` (operator-placed 0600 file on the
    target) remains supported for compatibility — it is no longer
    required or default.
  - UI: the manual runtime form gained per-field platform examples
    and a credential-reference selector; connection-requirements
    help no longer overflows. Infrastructure buttons are now "Add
    Runtime (Guided)" (the framework wizard — KRE included) and
    "Add Runtime (Manual)". The guided wizard offers a Katalon
    profile: executable path plus a `secret`-kind field rendered
    as a select of `runtime`-kind secrets, mapping onto the KRE
    runtime columns (`executable_path`, `credential_ref`,
    `credential_file`, `concurrency`).
- **Quality-gate pass** (dead-code, duplication, security,
  memory-leak, and SonarLint sweeps):
  - "Run now" on a plan-type schedule always raised "scheduled
    plan no longer exists" — `plan` was hardcoded `None` (ISS-019);
    it now loads via `db.session.get` like the cron path
    (`dispatch.fire_due_schedules`), with a regression test
    (`test_run_now_plan_target_dispatches`).
  - Concurrency validation in the KRE runtime wizard used `assert`
    inside `try`/`except` — silently skipped under `python -O`;
    replaced with an explicit `ValueError` check; `0`/negative
    submissions covered by test.
  - Removed dead code surfaced by vulture + SonarLint:
    unreferenced `after_this_request` import,
    `behavefw.collect_args`, `gtestfw.list_args`,
    `gherkin.scenario_node_id`, and unused locals
    (`npx_forced`, `known`, `binding` + tuple-unpack renames).
  - Bandit audit: 1 High flagged on `updater.py` tarfile is a
    false positive (`tarfile.data_filter` is applied); all 16
    Mediums audited clean (argv-list subprocesses, shlex-quoted
    paramiko, no DTD XML path, intentional dual-stack binds).
  - Duplication (jscpd): 0.39% — three clones, all per-adapter
    probe-script boilerplate kept deliberately isolated.
  - Memory: 300-cycle execution + junit-ingest loop showed flat
    RSS (~93→96 MB plateau), stable object counts and constant
    fd count — no leaks.

Engine acceptance (all verified live — dev stack + installed
package): Playwright 1.65.1 and Cypress 16.3.0/Electron 43 real
runs on Linux PB, Windows PB and the final installed payload —
collect, pass/fail, exec-timeout kill, cancel, junit + native
artifacts on every topology. GoogleTest verified end-to-end —
native collection, parameterized-instance identity and exact
`--gtest_filter` selection, spaces/Unicode paths, timeout/kill,
cancel, junit retrieval, worker-service termination + recovery —
on Windows PB and on the installed package (worker-compiled
MinGW/g++ binary). ISS-015/016/017/018 were found and fixed during
this acceptance; no engine-coverage residuals remain.

### Dependencies

- Added runtime deps (pinned): `boto3==1.44.10`, `botocore`,
  `jmespath`, `python-dateutil`, `s3transfer`, `six` — vendored in
  `3rdparty/python-wheels/` with license texts + notices.

### Known limitations (2.7.0)

- **Windows worker installer is unsigned** (owner decision — no signing
  step, no certificate, output name unchanged). Windows SmartScreen
  will show a warning on first run ("Windows protected your PC").
  To install anyway: click **More info** then **Run anyway** — the
  publisher shows as "Unknown" because the binary is unsigned.
  Before running, verify the download with `Get-FileHash` in
  PowerShell against the SHA-256 published for the exact worker
  installer artifact. **Code signing is a future item, owner-blocked,
  with no work planned for 2.7.0.**
- **Timeout classification** (owner decision): timeout-killed
  executions classify failure-kind `execution` with outcome
  INCOMPLETE — never PASSED. A distinct `timeout` classification is
  a 2.8 candidate, not 2.7.0 scope.
- **Secret-scope enforcement for Git-kind secrets is a documented
  limitation for 2.7.0** (owner decision — enforcement moves to 2.8):
  grants are enforced for KRE credential delivery only; Git-binding,
  SSH and Buildbot secret consumers stay outside the grant model.
  Reason: enforcement for Git bindings needs a migration that derives
  grants for existing bindings, or every Git sync breaks at upgrade.
  The exposed-secret pre-flight guard stays in force for ALL kinds —
  a secret flagged exposed is refused at dispatch regardless of type.

- S3 adapter verified against SeaweedFS (S3 stand-in, not GCS or
  AWS-provider acceptance); Azure verified against Azurite 3.34.0
  emulator over loopback+SSH tunnel, not live Azure. Insecure
  endpoints are a test-only flag.
- One production-issuer-key test remains blocked
  (`test_production_key_auto_loaded` — declared skip; documented
  boundary in `docs/licensing.md`). `test_payload_fields_signed`
  now runs against an isolated test issuer in the suite — no
  production-key dependence, and the test-only trust path cannot
  enter production configuration.
- Licensed two-session KRE overlap is unverified: scheduling,
  isolation, cancellation and recovery were proven with synthetic
  launchers on both topologies, but real concurrent KRE runs wait on
  the rotated API key and confirmed license entitlement — synthetic
  overlap must not be read as licensed KRE concurrency.
- Packaged-acceptance topology collapsed server+worker into one
  disposable VM — not independent-host partition evidence.
- Secret authorization is implemented and verified at the
  application level (default-deny grants: project/runner/runtime
  dimensions, claim-time revocation, denial before decryption or
  delivery, pending-association recording, audited admin edits —
  `tests/test_secret_scope_acceptance.py`, upgrade migration
  `n2b3c4d5e6f7` backfills grants from existing associations and
  flags `migration_pending` for admin review). Two owner-accepted
  residuals: the `-apiKey=` argv exposure boundary (same-account
  visibility, documented disposable-target exception) and live
  Katalon key rotation pending on the owner's replacement key.


## [2.6.0] — 2026-11-24

Feature release — Playwright Test, headless Cypress E2E, Robot
Framework and pytest as first-class runners on the existing
Buildbot/SSH execution paths.
Schema changes: `runtime_connections.runtime_kind`
(`kre`|`playwright`|`cypress`|`robot`|`pytest`, default `kre` —
existing connections upgrade unchanged) and `users.timezone` (IANA
name, default `UTC` — existing users keep identical display).

### Added

- **Settings backup & restore** (System → Backup & restore):
  Administrator-only, re-authenticated, fully audited encrypted
  `.tobackup` archives (AES-256-GCM + scrypt passphrase KDF; the
  secret-store key travels inside the encrypted payload). Settings-only
  scope — execution history/evidence stay with the instance. Staged
  restore (upload → validate → preview → confirm → apply → verify) with
  fresh-install one-time local setup token, replace mode with automatic
  pre-restore safety backup, atomic rollback, maintenance-mode gating,
  session/API-token revocation, and needs-verification marking for
  environment-dependent targets. See `docs/backup-restore.md`.

- **Robot Framework runner.** Register a runtime with kind `robot`
  and configure the target's Python interpreter explicitly
  (`executable_path` — venv `bin/python`/`Scripts\python.exe`
  works; pure argv, no shell/PATH/activation dependency). Runs
  invoke `python -m robot` with isolated `Reports/` output —
  `--xunit junit.xml` feeds the shared JUnit normalizer while
  native `output.xml`, `log.html`, `report.html`, console logs and
  project evidence upload as artifacts on pass *and* fail.
  Project-relative suite file/directory, `--test`/`--suite` and
  `--include`/`--exclude` tag selection are supported from the run
  form; Robot's exit codes (1–249 failed-test count, 250–252
  usage/data/config, 253 interrupted, 255 internal) classify
  explicitly so invalid invocations never read as test results.
  No browser selector applies — browsers belong to the Robot
  project's libraries. Suite-level parallelism uses
  Pabot (`--processes=N`) when the optional dependency probed
  `opt_pabot=ok` on the target — without it parallel dispatch is
  refused, never silently sequential. Out of scope for 2.6.0:
  custom listeners, keyword-level portal browsing.

- **pytest runner.** Register a runtime with kind `pytest` and
  configure the target's Python interpreter explicitly — the same
  `executable_path` contract as `robot` (venv `bin/python`/
  `Scripts\python.exe`, pure argv, no shell/PATH dependency). Runs
  invoke `python -m pytest --junitxml Reports/junit.xml -q` inside
  the staged project; the JUnit report feeds the shared normalizer
  and console logs plus project evidence upload as artifacts on
  pass *and* fail. The run form's pytest options map to `-k`
  (keyword expression) and `-m` (marker expression); parallel mode
  adds `-n=N` via `pytest-xdist` when the optional dependency probed
  ok on the target.

- **Node.js browser runners.** Register a runtime with kind
  `playwright` or `cypress` on any Buildbot worker (Windows/Linux)
  or agentless Linux SSH target. Runs stage the project under
  `build/src` and invoke `npx playwright test --reporter=junit` /
  `npx cypress run` (reporter `junit`, `toConsoleStandard:true`,
  per-spec `junit-[hash].xml` names so later specs cannot overwrite
  earlier reports). JUnit, logs, traces, screenshots and videos land
  in the standard Reports/ upload → existing `parse_junit`
  normalization and artifact retention — same run IDs, same
  pipeline.
- **Check runner readiness** action on the Infrastructure page —
  runs a probe build on the *same target, account and transport*
  the real run uses (remote worker via its own builder; agentless
  SSH via the dispatcher over SSH/SFTP). Reports connectivity,
  Node.js/framework/browser versions, and browser reachability of a
  configured application URL. Installs nothing, runs no tests,
  echoes no secrets; results persist on the runtime record.
- **Browser selection** for node runtimes — validated against the
  framework's supported set (`chromium`/`firefox`/`webkit`;
  `chrome`/`firefox`/`edge`/`electron`/`chromium`), invalid values
  rejected, never silently substituted.
- **SSH run spec** gains `exec_subdir` and `env` — the generated
  remote `run.sh` cd's to the staged project root and exports
  framework env (e.g. `PLAYWRIGHT_JUNIT_OUTPUT_FILE`) before exec.
- **UI guidance**: runtime-kind selector, per-target connection-
  requirements table, and prerequisites text on the run forms and
  Infrastructure page.

- **Concurrency & queueing.** True concurrent independent runs with
  framework-specific parallelism, durable parent/child aggregation,
  resource-aware admission (job slots + process budgets via CAS
  reservations), explicit concurrency controls and capacity
  enforcement, fair queueing with actionable wait reasons, queue
  deadlines, UNKNOWN-capacity holds, and schedule overlap /
  missed-fire (`allow`|`skip`, `late`|`skip`) policies.
- **CI API & webhooks** — token-authenticated REST endpoints to
  trigger, poll, cancel, and retry runs, plus outbound webhook
  notifications on execution completion. Bearer tokens are stored
  as SHA-256 only (shown once at creation), scope/project-limited,
  revocable; idempotent via `client_ref`.
- **Operational log export** — admin-exportable CSV/JSON of the
  operational log with redaction of secrets in both formats,
  size-bounded background jobs, `.part`-file cleanup across
  restarts, and an export download page.
- **Reconciliation UI** — Admin view of orphaned/ambiguous runs
  (UNKNOWN / cancel-requested / expired-lease executions holding
  reservations) with manual resolve actions, reservation chips,
  state/warning badges, and explicit orphaned-evidence pruning
  under `imported-evidence`, `workspaces` and `remote-runs`.
- **History matrices** — durable per-suite/plan/target result
  matrices for at-a-glance failure-pattern review.
- **Artifact manifests & lifecycle** — per-run manifests with
  retention enforcement.
- **Project membership enforcement** — explicit project
  assignment for non-admin roles across UI, audit, token, and
  dispatch paths; administrators reach all projects via the role.

- **Advanced analytics (Group A)** — new on-demand section under
  each dashboard's existing content, using the vendored Plotly.js
  and the shared semantic palette (counting policy:
  `docs/analytics-counting.md`). Existing charts, metric strips
  and tables are unchanged.
- **Main Dashboard:**
  - *Project outcome comparison* — horizontal stacked bars of
    terminal **logical runs** per project by final resolved
    outcome (counts/% toggle; click-through to filtered
    executions).
  - *First-attempt vs final pass rate* — paired run-level lines
    over the same cohort (hover shows numerator/denominator and
    retry count).
  - *Queue wait & turnaround* — median + p95 per enqueue day for
    dispatchable attempts; turnaround is honestly labelled
    enqueue→finished (no dedicated results-ready timestamp exists
    — the instrumentation gap is documented).
- **Project Dashboard** (follows the page's existing filters):
  - *Test-result history* — case × attempt heatmap; color AND a
    P/F/E/S letter per cell (never color alone), empty cells for
    "case not in run", click-through to the run's evidence.
  - *Suite-duration distribution* — box plots of logical-run
    duration per suite (unit shards count inside their parent).
  - *Environment comparison* — suite × environment heatmap with
    selectable metric (case pass rate / run pass rate / median
    duration), sequential blue scale, "(unset)" column, cell
    drill-through.
- **Infrastructure:** `analytics.py` aggregation
  (membership-scoped, bounded, disclosed truncation),
  `/dashboard/analytics` and `/projects/<id>/analytics` JSON +
  CSV endpoints, manual Refresh (never the 5 s live poll —
  zoom/legend preserved via `uirevision`), collapsible data
  tables under every chart, and Executions-list
  `suite_id`/`environment` filters for drill-through.
- **Advanced analytics (Group B)** — four further charts beneath
  the same dashboards, same logical-run counting policy
  (`docs/analytics-counting.md`):
  - *Execution activity* (Main Dashboard) — day-of-week × hour
    (UTC) heatmap counting each logical run once; submitted vs
    started selector (started = first actual execution start,
    never-started runs excluded); cell drill-through opens the
    exact bounded executions cohort.
  - *First-attempt vs final pass rate* (Project Dashboard) —
    Group A's aggregation reused under the project filters; hover
    shows numerator/denominator/retries/excluded. No drill-through
    (accepted limitation, stated inline).
  - *Suite-duration regression* (Project Dashboard) — median
    logical-run wall-clock duration vs the previous equal-length
    period under the same filters; seconds/% views, sample counts,
    N/A for missing or zero baselines, insufficient-sample (n<3)
    flagging, contributing-execution links for both periods.
  - *Evidence freshness* (Project Dashboard) — suite ×
    environment age since the latest usable result (a complete
    failing result is still evidence); fresh/stale/never states on
    a documented 7-day threshold, all-history lookup disclosed
    with a beyond-window marker, "never" only where suite and
    environment are both known to exist, exact execution link.
- **Project page tabs** — Access and the analytics dashboard are
  now in-place tabs: Access renders inside the project page
  (admin-only, unchanged `@role_required` enforcement; the
  standalone `/projects/<id>/access` URL still works), and the
  analytics dashboard opens as the Analytics tab (lazy — the
  aggregation only runs when the tab is requested; the standalone
  `/projects/<id>/dashboard` URL still works and now uses the
  wide layout).
- **Per-user display time zones** — each user picks an IANA time
  zone (e.g. `Europe/Budapest`) via a grouped `<select>` of ~140
  curated major-city zones organized by region (UTC / Europe /
  Africa / Americas / Asia / Atlantic / Oceania & Pacific, with a
  current-offset label that notes it varies with the date) — the
  same style as OS pickers — on Create User, inline on the Users
  list (click Edit on a row's zone to swap text for the dropdown +
  Save), and the **My Account** self-service page; any valid IANA
  identifier beyond the curated list is still accepted
  server-side, and a saved off-list zone is kept selectable under
  a "Saved" group. Existing users migrate to UTC unchanged; a
  browser-detected zone is only a suggestion, never an override.
  Stored instants stay UTC —
  dashboards, execution lists/details, attempt history, audit
  trail, operational logs, schedule/upcoming displays, releases,
  admin pages, log-export jobs and app-generated report summaries
  render in the viewer's zone with a numeric offset (repeated
  DST local times stay distinguishable; machine-facing output
  never gets a `Z`). Analytics — including Group A/B charts —
  bucket by the viewer's local calendar day, weekday and hour,
  and date filters convert local-midnight boundaries to UTC;
  CSV exports keep named UTC columns and add localized columns
  with the zone identified. Schedules still fire at their stored
  UTC instant — the form states the execution zone vs the
  display zone. Settings backup round-trips the preference;
  older backups default to UTC and invalid identifiers warn and
  fall back safely. `tzdata` is pinned so packaged Windows and
  Linux installs carry the IANA database for `zoneinfo`.

### Changed

- **System pages modernized** to a shared design language — wide
  layout, cards, accent headings and table headers, status/kind
  badges, consistent primary/secondary/danger buttons, collapsible
  add/create sections, responsive grids, accessible controls:
  Settings hub (incl. the Advanced/diagnostics card), Reporting,
  Network & certificates (toggle switch, selectable detected-
  address rows, port grid), Credentials, Health & services,
  Changelog, and Licence. Infrastructure, Reconciliation and
  Backup & restore pages share the same wide layout and styling.
- **Settings hub icons** — each Settings card now carries an
  inline SVG icon (shield, server, key, report, users, heartbeat,
  wrench), left-aligned and vertically centered beside the text.
- **Execution detail page modernized** — every section (Details,
  unit runs, Results, Report, reporting-labs, Logs, Evidence,
  Snapshot, Report publication) is now a card; state, outcome,
  error, report-status and artifact-kind values render as badges;
  action buttons use the shared primary/secondary/danger styles;
  the dispatch snapshot collapsed behind a details disclosure.
  Also fixes a markup bug where the Report publication card was
  duplicated inside the document `<title>`.
- **Secondary action buttons** now use the IT-Space brand yellow
  (`#f1cf6e`, navy text) so they are clearly visible on white
  cards — applied globally (execution detail, Users, Reconciliation,
  and all other secondary actions).
- **Users page reworked** — wide layout with a carded table
  (accent-tinted header, role/status/membership badges,
  right-aligned actions); **Create user** collapses behind a
  button with project assignment at creation time; **Reset
  password** opens a full-width expandable panel under the row
  instead of a popover; red **Delete** action with self-delete and
  last-admin guards (`user.deleted` audited).
- **Operational Logs** — Live Tail moved out of the filter-button
  row into a dedicated toolbar (pill switch + status left, row
  count right) so polling no longer shifts Apply/Reset/export
  buttons. Operational Logs, Audit Trail, Log Export and Changelog
  are all wide-layout.
- **Changelog rendering fixed** — the markdown renderer now joins
  paragraphs and list continuations correctly (previously every
  soft-wrapped line became its own paragraph and `&amp;` entities
  double-escaped), renders one level of nested sub-lists (indented
  bullets used to flatten into the top level), and honours
  `*emphasis*`.
- **IT-Space branding** — full-page tiled logo mosaic on the login
  page (seamless mirrored tiles, dark-mode aware); Changelog,
  Licence and Backup & restore headings render over the page-wide
  IT-SPACE logo hero; Licence gained a branded vendor-credit
  footer (IT-Space Ltd, info@it-space.info, it-space.info).
- **Licence page in the sidebar** — Admin → Licence (directly
  under Changelog) with the modern add-licence card; previously
  reachable only by URL.
- **`reportinglabs_enabled` now defaults to on** — HTML reports
  are generated unless explicitly disabled on the Reporting page
  (now a modern toggle switch).
- **Menu order**: …Audit → Operational Logs → Backup & restore →
  Third-party notices & licences → Changelog → Licence.

### Fixed

- **Executions list Worker filter never populated** — the
  template iterated `workers` while the route passed `runners`,
  so the dropdown was always empty.
- **Project Access tab out of design** — the link rendered as a
  plain hyperlink next to the styled tab labels and navigated
  away; it is now a real in-place tab like the others
  (see "Project page tabs" above).
- **Reconciliation page crash on SQLite** — stored datetimes read
  back timezone-naive while the page compared them against an
  aware `utcnow()`, so any real UNKNOWN / expired-lease row raised
  `TypeError`. The route now normalizes stored values to UTC and
  binds a naive UTC `now` matching the stored format.
- **Dashboard "Open" project link out of design** — the five-second
  live poll rebuilt project rows with a bare hyperlink, undoing the
  styled button the template rendered. The poll now emits the same
  `secondary sm` button.
- **Release timeline names truncated** — names were ellipsized at a
  fixed 10 rem; they now wrap so the full name (e.g.
  "R2026.11 — Documentation Demo") is readable.
- **Dashboard projects table** — the actions column had an empty
  header (now labelled Actions), action cells used a bare
  `display:flex` td that drew a phantom line across the row (now a
  `cell-actions` div like the other tables), and rows vertically
  center like the rest of the app's tables.
- **Timestamps readable** — dashboard and analytics pages no
  longer show raw ISO `T`/`Z` markers; times render as
  `YYYY-MM-DD HH:MM:SS` with an explicit UTC label where needed.
- **Unclosed "Recent executions" section** on the project
  analytics page — the section element was never closed (masked
  by the outer card wrapper); closing it also fixed dashboard
  content leaking onto sibling tabs once embedded as a tab.
- **Content-Security-Policy blocked all inline JavaScript** —
  `script-src 'self'` (no `unsafe-inline`) made every inline
  `<script>` block and `on*=` handler dead: the Agentless-SSH field
  reveal on the Add-target form (SSH targets could not be
  configured through the UI), the select-all/clear buttons on the
  project-access and user-access pickers, the project-row filter,
  the timezone "Use detected" suggestion, the "View all releases"
  link, and all nine `confirm()` gates on destructive forms
  (delete user/credential/target/execution, restore, restart,
  bulk cancel, prune, run-now) silently never fired. All inline
  code is externalized into `static/js/ui-inline.js` (delegated
  `data-confirm` submit/click handling, `data-check-group`
  select-all, the SSH-fields toggle, timezone detection); a
  regression test now fails if any template reintroduces inline
  scripts or handlers.
- **Retry-blocked runs misclassified as UNKNOWN-able echo** —
  `_retry_blocked_line` matched the literal `TO_RETRY_BLOCKED`
  marker *inside* the prep step's script command echo (the script
  text contains `echo "TO_RETRY_BLOCKED …"` lines), so any
  remote-run failure that produced no JUnit landed UNKNOWN instead
  of FAILED. The marker must now start an output line after the
  Buildbot channel prefix is stripped — the echoed script source
  can never match; a regression test covers the echo case.
- **Executions list row clicks blocked by a delegated confirm** —
  the bulk-cancel form's `data-confirm` wraps the executions table;
  the delegated click handler intercepted link clicks inside it,
  fired a confirm, and blocked row navigation. Click-confirms now
  apply only to `data-confirm` on buttons/links — form containers
  use submit-time confirmation.

### Notes

- Node.js, the project's Playwright/Cypress dependencies, and the
  browsers are **pre-provisioned on the target** — nothing is
  bundled into the controller packages or the worker installer.
- Unsupported browsers are rejected up front; a missing JUnit report
  can never surface as a green run with zero tests (existing
  `REPORTS-MISSING` sentinel unchanged).
- In scope for 2.6.0: Playwright Test (Node.js), headless Cypress
  E2E and standard Robot Framework only — Playwright-Python,
  Cypress component testing, remote-browser grids, Cypress Cloud
  and Robot custom listeners are out of scope (Robot suite-level
  parallelism via Pabot IS in scope, gated on the optional
  dependency probing `opt_pabot=ok` on the target).

## [2.5.1] — 2026-11-19

Patch release — install fixes only; no schema or API changes.
Upgrades preserve all state (payload replaced, data/env/credentials
untouched, same reruns-are-safe contract).

### Fixed

- **Windows worker installer** failed on hosts without an existing
  pip: `get-pip.py --no-index --find-links wheels` reported *"No
  matching distribution found for pip"*. A pinned `pip` wheel is now
  bundled into the worker payload's `wheels/` — same fix applied to
  the Linux worker bundle's `bb-wheels/` for parity.
- **Windows controller installer** now offers a default-checked
  *"Open TestOrchestrator in your browser"* option on the finish
  page, opening `https://<addr>:<port>/` in the default browser
  (skipped automatically for silent `/S` installs).
- **Windows worker did not start after install**: the Scheduled
  Task command line was mangled twice — wrong argument order
  (`--nodaemon start`) and embedded `/TR` quotes broken by the
  NSIS→`cmd /c`→`schtasks` chain. Task registration now happens
  inside `setup-worker.py` via `subprocess` argument lists (no
  shell quoting) as `buildbot-worker.exe start --nodaemon`, and the
  task is started immediately after registration.
- **Windows worker tray icon**: a Startup-folder shortcut launches
  `worker-tray.py` (pystray + Pillow bundled offline) at user logon —
  notification-area icon showing worker state with right-click
  **Start / Stop / Quit** (controls the Scheduled Task via schtasks;
  Quit only closes the icon, never the worker). The menu also has
  **Configure…** — re-prompts endpoint/workername/password (blank
  keeps current), recreates `buildbot.tac`, restarts the task; a
  Start Menu shortcut + `start-tray.cmd` relaunch the icon after
  Quit. Uninstall kills only
  the tray process (targeted `stop-tray.cmd` — never a blanket
  `taskkill` on `pythonw.exe`). The icon now shows a small status
  dot at the bottom-right corner — green when the worker's
  Scheduled Task is running (process alive), red when it is not,
  and red with a "status check failed" note when the status query
  itself fails. Tooltip and the top menu line state "Running" /
  "Not running" as text (colour is never the only cue); the
  indicator refreshes every two seconds while the tray is open.
- **Windows controller firewall**: SYSTEM Scheduled Tasks never
  trigger the interactive "allow access" prompt, so inbound
  connections were silently dropped — remote workers could never
  reach PB `:9989` and stayed at `Awaiting registration`. The
  installer now adds inbound rules for the portal ports and
  `:9989`, removed on uninstall.
- **Controller desktop shortcut** added on install — opens the
  portal login page (`https://<addr>:<port>/`) in the default
  browser; removed on uninstall.
- **Infrastructure UI**: worker-row actions no longer overflow the
  table — secondary actions (Issue password, Drain/Resume,
  Enable/Disable, Remove) moved under a compact **Manage ▾** menu;
  the Workers card now documents the Buildbot PB endpoint
  (`<host>:9989`, not the https URL) beside the download table.

### Documentation

- All screenshots recaptured from the released codebase; step-by-step
  install walkthrough added to the Admin Manual (§4.2, one
  screenshot per step); architecture/dataflow diagrams re-rendered;
  Administrator and User Manuals also ship as PDF release assets.
- New Admin Manual **§6.9 KRE licensing** — who does what
  (Katalon licenses/activates KRE; TestOrchestrator only stores the
  API key as an encrypted credential reference, passes it as
  `-apiKey=` with log/artifact redaction, and caps concurrent KRE
  sessions per runner at `min(max_slots, license_slots)`), offline
  licences, the admin checklist, and an activation-failure
  troubleshooting order linked from §10.

## [2.5.0] — 2026-11-19

Initial public release.

### Portal and frontend

- Flask/Jinja2 portal served over HTTPS by **Cheroot, in-process** —
  no separate web-tier binary or unit. Waitress remains internal
  loopback only.
- **Admin → Network & certificates** manages TLS material, HTTPS
  listener, and the optional HTTP→HTTPS redirect listener.
  Certificate changes apply live; listener changes are staged
  through a last-good snapshot with automatic rollback.
- Session security: Argon2 password hashing, CSRF protection,
  `Secure`/`HttpOnly` cookies, forced bootstrap password change,
  role-based access (admin/operator/viewer).

### Orchestration — Buildbot 4.3.0

- **Buildbot master** on loopback REST (`:8010`) + PB (`:9989`),
  provisioned and managed by the installer and the portal —
  credentials are generated, stored encrypted, and preserved across
  reruns.
- Controller-side workers: `to-local` (local execution) and
  `to-ssh-dispatcher` (agentless SSH).
- Three execution modes, all managed from **Admin → Workers &
  runtimes**:
  1. **Local worker** — runs on the controller host.
  2. **Remote Buildbot worker** — bundled offline installer
     (Windows `.exe` / Linux script), outbound PB with per-worker
     credentials issued and rotatable through the Admin UI.
  3. **Agentless SSH** — `sshd` + the test runtime on the host;
     controller-side dispatcher launches and monitors over SSH/SFTP
     with Admin-UI host-key approval. No agent install.
- Dispatch integrity: assignment commits before the buildrequest
  exists, explicit runner/runtime picks are honored or visibly
  rejected, cancel propagates to remote process groups with
  confirmed or honestly-flagged termination, and recovery after
  disconnect resumes in-flight work without duplicates.
- Execution history is durable and never deleted by upgrades;
  cancellation intent is preserved across reconciliation.

### Evidence and reporting

- Per-execution evidence collection (logs, JUnit, artifacts) with
  configurable retention and `toctl evidence-prune`.
- Vendored **reportingLabs** report generation served with
  generation-scoped CSP sandboxing; idempotent regeneration.
- Optional git-based evidence export.
- Audit trail for administrative actions, independent of
  operational logs.

### Application licence

- The application licence is **informational only** — it never
  gates any feature. Without a valid licence the login page shows
  an informational notice and nothing else changes.

### Packaging

- Linux x86_64: tarball + self-extracting `.run`, `install.sh`
  (`toctl install`) with offline payload, install-time migrations,
  systemd unit staging, idempotent reruns that preserve data,
  credentials, and secrets.
- Windows amd64 controller: unsigned `.exe`
  (`build-scripts/build_windows.py` →
  `packaging/windows/app-installer.nsi`) — embedded Python,
  `buildbot-py` runtime (master + `to-local` + `to-ssh-dispatcher`),
  five Scheduled Tasks, persistent `%ProgramData%\TestOrchestrator`
  state, per-install CA trusted via `certutil`, data retained on
  uninstall unless `/PURGEDATA=1`.
- Windows amd64 Buildbot worker: unsigned offline `.exe` served
  from the installed portal next to its matching
  corresponding-source archive.
- Linux x86_64 Buildbot worker: `install_linux_worker.sh` + offline
  wheel closure (py3.10–3.12) + `get-pip.py` fallback in one
  downloadable bundle — the worker host needs no network.
- GPL third-party components ship as separate processes with
  licence texts, notices, and a written corresponding-source offer
  fulfilled by IT-Space Kft. (see `3rdparty/CORRESPONDING-SOURCES.txt`
  and `docs/redistribution-review.md`).

### npm ci prepare step (owner-approved semantics)

- `deps_prepare` (npm ci) defaults ON — existing node-framework
  projects keep the visible prepare step; `deps_prepare=false` in the
  run config turns it off explicitly. Lockfile required: dispatch
  refuses early when the bound root lacks `package-lock.json` /
  `npm-shrinkwrap.json`. **Security note: `npm ci` runs dependency
  install scripts on the target** — enabling it is a test-manager-and-
  above decision, audited with the lockfile hash. Timeout and output
  caps apply as for other steps. Never runs during discovery or
  preview (native collection path — pinned by test).
- The Jest probe is prepare-aware: a missing framework with npm
  present is not fatal, since the probe runs before any install.

### Native collection corrections (matrix batch findings)

- Frameworks without a collector (postman, bruno — static discovery is
  authoritative for their JSON/text structure) now get a clear early
  refusal from native collection instead of a pre-artifact failed
  execution that marked the framework project 'failed' and blocked all
  later runs (ISS-016 pattern). Run binding discovery instead.
- deps_prepare now also runs for native collection of node frameworks:
  collection is the approved repo-code execution path (UI ack), and
  jest --listTests genuinely requires project deps. Same lockfile
  requirement, lockfile-hash audit, timeout and output caps. Static
  discovery/preview remains parse-only and never executes anything.

### 2.8.0 backlog

Moved to `docs/Backlog-2.8.0.md` — owner-approved deferrals including
the unified-model items and the external-authentication epic.
