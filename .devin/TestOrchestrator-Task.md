# TestOrchestrator 2.9.0 — autonomous task queue

Sequential remaining-work queue for the Test Management module (main spec
`docs/tm/TestManagement_Functional_Specification.md`, delta
`docs/tm/TestManagement_Specification_Delta_1.md`). One row per run; rows
mutate only through `.devin/taskfile.sh`. Branch: `feature/2.9.0`.

Statuses: pending | in_progress | verify | finalize | done | blocked | blocked-manual

| ID | Task | Status | Attempts | Notes |
|---|---|---|---|---|
| T01 | Finish delta D2 milestones on test plans (CRUD, goals, MIL-04 states, plan display, tests) | done | 2 | Done: MIL-01..06 implemented. External verification 2026-12-15 passed: py_compile of changed Python files, Jinja parse, fresh-database alembic migration chain, and TM regression core 139 passed in 76.18s (113 warnings only; focused milestone file contributes 7 tests). Caveat: migration revision-ID repair validates the unreleased chain from scratch; databases that already applied the colliding pre-repair TM revision IDs need manual alembic stamp repair. No known functional gaps. |
| T02 | Delta D6 test environment inventory (items CRUD per project, execution reference, audits) | done | 2 | Done: D6 inventory implemented. External verification 2026-12-15 passed: py_compile of changed Python files, Jinja parse, fresh-database alembic migration chain, and TM regression core 146 passed in 96.83s (125 warnings only; includes 7 focused inventory tests). Caveat: in-place result corrections intentionally preserve the original run-on reference; changing the environment requires a new execution record. No known functional gaps. |
| T03 | Delta D8 requirement specifications restructure (specs contain groups+requirements, REQ-11 relations, REQ-12 revisioned coverage links) | done | 2 | Done: D8 requirement-specification restructure implemented. External verification 2026-12-15 passed: py_compile of changed Python files, Jinja parse, fresh-database alembic migration chain, and TM regression core 156 passed in 102.37s (125 warnings only). Caveats: printable specification output is HTML only until the D12 formats wave; requirement CSV import/export conflict policy remains outside this restructure row; specification foreign keys stay nullable for additive upgrade compatibility although migration backfill and application creation assign default specifications. No known functional gap in the row scope. |
| T04 | Delta D9 remainder + main-spec attachments baseline §7.12 (ATT-01 suite attachments, upload/download, type/size sniffing, retention) | done | 2 | Done: attachments baseline implemented for suites, cases, steps, requirements, plans, builds, executions and execution steps with local instance-dir storage, metadata/checksums, upload/download/delete, server magic-byte type and size validation, settings, audit, thumbnails/safe headers, object-orphan retention and evidence pruning marker. External verification 2026-12-15 passed: py_compile of changed Python files, Jinja parse, fresh-database alembic migration chain, and TM regression core 164 passed in 108.80s (148 warnings only; includes 8 focused attachment tests). Caveats: storage is the local baseline only — D19 existing storage destinations/S3 selection/migration and integration with platform retention/orphan-maintenance machinery remain later rows; evidence pruning is an explicit operator action from settings rather than a background automatic sweep; attachment copying/import-export/document inclusion belong to later D1/D12 rows. No known functional gap in the row scope. |
| T05 | Delta D10 execution view additions (filters, counters, latest result display, printing) | done | 2 | Done: D10 execution view additions implemented — full EXE-01 filter set (identifier, assignee incl. unassigned, keyword, priority class, platform, inventory item), suite-tree per-suite counters with icon+text colour-independent status chips, EXE-31 opt-in earlier-build latest results displayed distinctly and excluded from current-build metrics, EXE-32 print HTML + CSV exports for the execution list and single-case last result with formula-injection guarding. External verification 2026-12-15 passed: py_compile of changed Python files, Jinja parse, fresh-database alembic migration chain, TM regression core 172 passed in 118.00s (164 warnings only; includes 8 focused execution-view tests). No migration needed — existing execution/assignment/keyword/platform/inventory data reused. Caveats: EXE-33 is a clarification whose report-counting disclosure belongs to the D11 reports row (T10); print/export is HTML print layout + CSV only, further output formats belong to D12 (T11); platform selector is a real filter defaulting to the first plan platform. No known functional gap in the row scope. |
| T06 | Delta D15 markdown-with-preview rich text editing for text areas | done | 2 | Done: D15/RTE Markdown-plus-live-preview rich text implemented with a dependency-free server-side safe-subset renderer, storage canonicalisation, raw-HTML escaping, link scheme policy, object-scoped attachment image references, authenticated preview endpoint, deferred non-inline preview script, design-system styles, and editing/display integration for suites, cases, steps, requirements, requirement specifications/documents, projects, plans, milestones, builds, execution run/print surfaces and compact report/list excerpts. Attachment panels expose copyable image references; image bytes still use existing permission-checked attachment routes. No schema migration or runtime dependency required. External verification 2026-12-15 passed: py_compile of changed Python files, Jinja parse, fresh-database alembic migration chain, and TM regression core 179 passed in 118.91s (167 warnings only; includes 7 focused rich-text tests). Caveats: CSV interchange intentionally keeps portable Markdown source rather than rendered HTML; future D12 generated document formats must reuse this renderer; image references can resolve only after the owning object and attachment exist. No known functional gap in the row scope. |
| T07 | Delta D16/D1 phase 1: copy engine core (wizard, preview, origin refs, CPY-30..54) with within-project suite/case copy | done | 3 | Done: D1 phase-1 copy engine implemented — wizard selection/target/options/mandatory dry-run/confirm/report; atomic immediate within-project suite and case copy replacing the duplicate flow; fresh identifiers, immutable origin references, conflict and already-copied handling, keyword/custom-field/attachment/requirement-link dependency decisions, attachment Markdown remapping, copy report storage and CSV/audit entries; additive migration c7d8e9f0a1b2 and detail/tree entry points. Final review hardened CPY-42 so enabling missing target custom fields is limited to Admin/Test Manager and fixed error-only preview rendering; the configured default name-conflict rule is honoured. External verification 2026-12-15 passed on the final tree: py_compile of changed Python files, Jinja parse, fresh-database alembic migration chain, and TM regression core 189 passed in 124.73s (167 warnings only; includes 10 focused copy tests). Caveats: phase scope is within-project suite/case copy only — cross-project dependency matching, requirement copy, plan copy modes/history/background execution and cancellation remain T08/T09; REST dry-run copy remains T15; administrator-facing copy-settings editing remains the later D17/settings slice although the engine reads copy.max_objects and default-conflict keys. No known functional gap in the row scope. |
| T08 | Delta D1 phase 2: cross-project copy of suites/cases/requirements with dependency matching (CPY-40..48, CPY-60..75) | done | 2 | Done: D1 phase-2 cross-project copy implemented — suite/case targets in any visible Active project with create rights, push/pull wizard entry with specification and requirement source-browser text/status/keyword filters, target-location loading, mandatory dry-run/confirm/report flow, fresh identifiers and origin refs, cross-project keyword/custom-field/attachment/user dependency matching, requirement specification/group/requirement copy with ordering, owner mapping, keywords, attachments, custom fields, versions, typed relations, exact-title outside-link option, copy-covering-cases composite atomic operation, origin reuse, CSV reports and source/target audit entries. Added additive migration d8e9f0a1b2c3 plus requirement keyword assignment/merge/delete consistency; finalize review completed requirement-browser filters, group copy context actions and read-only copied-group provenance display. External verification 2026-12-15 passed on the implementation tree before those finalize-only browser/provenance additions: py_compile of changed Python files, Jinja parse, fresh-database alembic migration chain, and TM regression core 201 passed in 137.26s (167 warnings only; included 12 cross-project copy tests). Final focused verification after the additions: py_compile copy_routes/req_routes/test file, Jinja parse copy_req_wizard/req_tree, pytest tests/test_tm_copy_cross_project.py 13 passed in 8.38s, and pytest tests/test_tm_requirements.py 15 passed in 9.50s. Caveats: plan-copy modes/platforms/builds/milestones/history/background execution/cancellation remain T09; REST dry-run copy remains T15; automation links cannot exist before the link bridge and are never copied, while execution type and not-automatable flags copy; full origin-reference search criteria/saved-filter completion remains T20 (existing case free-text search already includes case origin fields). No known functional gap in the row scope. |
| T09 | Delta D1 phase 3: test plan copy modes a/b/c (CPY-80..87), copy reports, copy history, background jobs above threshold | done | 2 | Done: D1 phase-3 test-plan copy implemented — wizard content modes a/b/c with pinned-version correctness, hierarchy or flat case placement, origin and exact-title mapping, empty-shell builds, shifted milestones, platforms, owner/custom-field/attachment handling, assignments and obsolete-case/version controls; copy-history/report progress UI; administrator copy settings; additive e9f0a1b2c3d4 job/progress/cancel migration; existing-worker queued execution; atomic queued/running cancellation with no partial objects and operational logging. Finalize review completed CPY-87 by flagging and optionally excluding superseded pinned versions, and hardened delta section 4 permissions so copy history is limited to Admin/Test Manager/Test Designer with creators retaining their own reports while cancellation is limited to the creator or a target-project manager. External verification 2026-12-15 passed on the implementation tree before those finalize-only corrections: py_compile of changed Python files, Jinja parse, fresh-database alembic migration chain, and TM regression core 214 passed in 144.07s (217 warnings only). Final focused verification after the corrections: py_compile of changed Python files passed, Jinja parse ok, pytest tests/test_tm_plan_copy.py 15 passed in 8.15s, tests/test_tm_copy_engine.py plus tests/test_tm_copy_cross_project.py 23 passed in 14.67s, and tests/test_tm_plans.py plus tests/test_tm_assignments.py 13 passed in 9.51s. Caveats: REST dry-run copy remains T15; automation-link copying remains tied to the later Orchestrator link bridge, while execution type is copied and nothing is started; live progress and cancellation-marker acceleration use instance-local sidecar files and assume the web/worker share the deployment instance filesystem, with durable state still in the database. No known functional gap in the row scope. |
| T10 | Delta D11 reports additions (REP-30..35, REP-38 milestone report) | done | 2 | Done: D11 reports additions implemented — REP-30 top-level-suite, REP-31 keyword, REP-32 tester-owner, REP-33 build metrics, REP-34 composable query metrics with project-scoped audited saved filter presets (migration f0a1b2c3d4e5), REP-35 cases-by-builds matrix with latest-only notes and explicit empty linked-issues structure, and REP-38 milestone report coverage. Result tables disclose latest-result-per-case-build-platform counting and platform execution units; CSV output is formula-injection guarded. External verification 2026-12-16 passed: py_compile of changed Python files, Jinja parse, fresh-database alembic migration chain, and TM regression core 224 passed in 149.66s (226 warnings only; includes 7 focused delta report tests). Caveats: linked issues remain empty until T16 issue-tracker integration and REP-37, charts remain T21, Office PDF and mailable output formats remain T11, and scheduled e-mail delivery of presets remains the optional later scheduling facility. No known functional gap in the row scope. |
| T11 | Delta D12 document generation + REP-20 output formats (HTML/PDF-print/CSV/Excel/Word, header/footer, confidentiality) | done | 2 | Done: D12 document generation and REP-20 output formats implemented — whole-project/selected-suite test specification documents with independent content options, TOC and en/de/hu headings; requirement-specification exports; all report formats HTML/PDF-print/CSV/XLSX/DOCX/mailable HTML; admin branding/confidentiality settings; print markings; safe downloads; formula guards; additive a4b5c6d7e8f9 generated-document migration; worker-backed large POST exports with permission revalidation, module pause, checksums, audit and retention handling. No new packages: fpdf2/python-docx/openpyxl were already pinned and vendored. External verification 2026-12-16 passed before a finalize-only legacy GET CSV audit correction: py_compile of changed Python files, Jinja parse, fresh-database alembic migration chain, TM regression core 232 passed in 156.08s (242 warnings only; includes 8 focused document tests). Final focused verification after the correction: py_compile report_routes.py/tests/test_tm_documents.py passed and pytest tests/test_tm_documents.py 8 passed in 5.91s (16 warnings only). Caveats: retained artifacts use the permission-checked local instance baseline while storage-destination selection/migration remains T14; raw CSV intentionally stays machine-readable without print furniture; legacy GET CSV remains synchronous for compatibility (UI POST exports use the worker threshold). No known functional gap in the row scope. |
| T12 | Main spec §8 link bridge phase 1: TM↔TO project links (LNK-10/14), object links, link health view | done | 2 | Done: phase-1 link bridge implemented — additive l3m4n5o6p7q8 migration; reversible one-to-one TM/TO project links in both directions with nullable active-key database backstops; typed build-release/plan/case-automation/suite object links with LNK-14 validation and one-to-one structure enforcement; durable settings with dual-side access checks; permission-aware panels; live automation metadata; unlinked-object inventories; detached history; manual health check with bulk reverify/ignore/unignore; audit/history/operational logs. External verification 2026-12-16 passed before two finalize-only template corrections: py_compile of changed Python files, TM Jinja parse, fresh-database alembic migration chain, and TM regression core 243 passed in 169.97s (256 warnings only). Corrections fixed detached-link timestamp display and removed a false scheduled-health-job claim; after them TM+portal Jinja parse passed and tests/test_tm_link_bridge.py 11 passed in 7.31s (14 warnings only). Caveats: link UI requires both modules plus project automation support; execution/result intake, precedence application, REP-12/13, scheduled/event-driven sync, and advanced automation create/search/auto-match workflows remain T13/later acceptance work. No known functional gap in the implemented row scope. |
| T13 | Main spec §8 link bridge phase 2: automated result intake with precedence settings, REP-12/13 automation coverage + release readiness | done | 2 | Done: phase-2 link bridge vertical slice implemented — additive m5n6o7p8q9r0 intake/provenance migration; durable intake runs/items; manual preview/publish with stable logical-result idempotence including late retries; final/every-attempt modes; LNK-42 baseline mapping plus error-status setting; provenance deep links; optional checksumed copying of result-mapped key artifacts into TM attachment storage; unmapped create/link remediation with idempotent republish/retry; worker-sweep automatic intake into release-linked builds; installation/link latest/manual/automated/worst precedence; REP-12 automation coverage; REP-13 release readiness and verdict rules; TO execution/release panels; STA-02/SYN-06 hiding in link/intake/report surfaces. External verification 2026-12-16 passed with no finalize-phase code corrections: py_compile of changed Python files, Jinja parse, fresh-database alembic migration chain, and memory-capped TM regression core 255 passed in 182.71s (283 warnings only). Caveats: automatic intake is a bounded worker sweep rather than direct completion/internal-event design; the status-mapping table is not fully editable beyond error mapping; structured automation provenance is stored but not fully rendered in the ordinary execution-history UI; REP-13 uses executions assigned to the release plus link-based gaps rather than exact mutable ReleaseItem suite/collection membership comparison; copied evidence is limited to result-mapped artifacts; release-status propagation, combined progress sync, advanced creation/search/auto-match and broader acceptance hardening remain later work. No known functional gap in the implemented vertical-slice scope beyond these recorded caveats. |
| T14 | Delta D19 attachment storage destinations (local default + S3-compatible, STO-02.., migration job with checksums, health panel) | done | 2 | Done: D19/STO storage destination slice implemented — additive n6o7p8q9r0s1 schema; system-wide local-default attachment and generated-document destination selection among validated existing artifact stores; per-row destination for historical readability; non-guessable project-grouped keys; bounded reads/writes with no silent local fallback; explicit outage responses plus operational/health visibility; independent checksum-verified copies; worker-backed resumable migration batches with per-item checksum verification, reports, cancellation/resume and optional verified source removal; durable deletion retries/project cleanup; maintenance orphan reporting; backup configuration warning; module-off preservation. External verification 2026-12-16 passed before a finalize-only OFF-01/INF-18 correction: py_compile changed Python files, Jinja parse, fresh-database alembic migration chain, memory-capped TM regression core 266 passed in 186.42s (285 warnings only; includes 11 focused storage tests). The correction hid and server-side gated TM storage settings/health while TM is off; after it py_compile passed and tests/test_modules.py 14 passed in 7.84s. Caveats: S3 behavior used the in-process fake client rather than a live bucket/mounted-share outage; migration uses the existing worker sweep, not a dedicated daemon; TM evidence retention remains operator-invoked rather than merged into the per-Orchestrator-project retention sweep; deletion failures retry on the next cleanup/pruning pass; the bounded settings backup records configuration/warnings but never embeds object bytes, so local/mounted byte protection remains instance or mounted-storage backup responsibility; Azure listing remains an unsupported-listing report while the required local/mounted/S3-compatible scope is covered. |
| T15 | Main spec §7.17 REST API (API-02 tokens, CRUD for core objects, dry-run copy per CPY-13) | done | 2 | Done: main spec §7.17 REST API implemented — self-service hashed expiring/revocable API-02 tokens with read-only ceiling and last-use metadata; administrator API enablement/default-expiry/rate-limit settings; bearer-authenticated CSRF-exempt /tm/api/v1 JSON CRUD for projects, specification suites/versioned cases, requirement specifications/groups/versioned requirements, plans/entries, builds, immutable executions, server-computed reports and copy-run history, re-evaluating visibility, membership roles, ACC-31 per-plan overrides and ACC-32 assigned-only tester visibility per request; consistent error shape, pagination/filtering, per-token rate limiting; stable documented execution-intake contract preserving immutable latest-wins/correction semantics; generated downloadable OpenAPI 3; CPY-13 stateless mandatory-dry-run copy for specification/requirement/plan kinds with HMAC confirm token, shared atomic engine and worker queue; additive migration o7p8q9r0s1t2; JSON module-disabled responses (API-06/OFF-02); docs/tm/TM_REST_API.md integration guide. Finalize review corrected one platform-honesty gap: the TM home-page API-token link now renders only for users whose fixed-matrix role permits token ownership while the API is enabled (previously visible to viewers leading to 403). External heavyweight verification 2026-12-16 passed: py_compile of changed Python files, Jinja parse, fresh-database alembic migration chain, memory-capped TM regression core 274 passed in 196.44s (warnings pre-existing deprecations only). Post-correction focused re-verification: py_compile and Jinja parse ok, tests/test_workspaces.py 16 passed in 10.02s, tests/test_tm_api.py 7 passed in 5.32s. Caveats: rate limiting is per-token in-memory per process (consistent with the single-process deployment model); OpenAPI schema is generated from registered routes rather than hand-complete request/response models for every endpoint; advanced issue-tracker/link automation API conveniences remain their own rows. No known functional gap in the row scope. |
| T16 | Main spec §7.13 issue tracker integration (link/create on failed/blocked results, REP-37) | done | 2 | Done: main spec §7.13 issue tracker integration implemented — additive migration t2u3v4w5x6y7; administrator-managed reusable link-only and generic REST/webhook connections with credential-reference-only secret handling; at-most-one project assignment behind the existing issue-tracker option; audited connection/project/link changes; failed/blocked link/create flows with editable pre-filled case title, steps, actual result, build, platform and back-link; duplicate-safe execution-provenanced local links; fixed-matrix issues.link enforcement with ACC-30/31/32 visibility/capability handling; bounded REST lookup/create adapter and plugin registration; outage-tolerant stored links with sync warnings, redacted operational logs and explicit retry; execution/case/REP-03/REP-10/REP-35 display plus REP-37 browser/export/API report; execution/project cleanup hooks. External verification 2026-12-16 passed: py_compile of changed Python files, Jinja parse, fresh-database alembic migration chain, memory-capped TM regression core 284 passed in 211.96s (warnings were pre-existing deprecations/test-collection notices). Finalize review confined case-detail issue management controls to the execution surface because aggregate case rows cannot represent one exact ACC-31/32 plan permission; focused re-verification passed with py_compile, Jinja parse and tests/test_tm_issue_tracker.py 10 passed in 9.18s (30 warnings). Caveats: v1 intentionally provides generic REST/webhook and link-only adapters rather than vendor-specific tracker plugins; adapter behavior was verified with monkeypatched in-process responses rather than a live external tracker; TO automated executions use the same TM execution surface after Link Bridge projection rather than an independent TO-side tracker configuration. No known functional gap in the row scope. |
| T17 | Delta D20 phase 1: UIX-23 template lint acceptance tests (no missing CSS classes, no inline handlers) + fix violations | done | 2 | Done: UIX-23 phase-1 template conformance implemented — static lint covers all 65 TM templates plus the TM-specific Orchestrator link panel; literal/conditional class tokens are checked against app.css, finite milestone/priority/result dynamic families are expanded, unbounded or unreviewed Jinja class expressions fail, and inline event handlers, scripts and styles are rejected; shared data-confirm, data-submit-on-change and data-print behavior is contract-tested. Legacy btn/table/inline-form/badge vocabulary was mapped to button/data-table/inline/badge design-system semantics; token-based TM components were added in a marked app.css block; all inline handlers/styles were removed and result-chip class input made finite. No migration. External verification 2026-12-16 passed: py_compile of the changed test module, TM Jinja parse, fresh-database alembic migration chain, memory-capped TM/module/workspace regression core 287 passed in 205.90s (324 warnings, pre-existing deprecations/test-collection notices; includes 3 lint tests). Implementation-phase focused regressions also passed sequentially: projects 11, specification 10, execution 8, reports 5, delta execution view 8, storage destinations 11, link bridge 11. Caveats: this is the static and behavior-contract portion only — role/theme render coverage and screenshot sets remain final UIX-23 acceptance work, while unified project headers/tabs, keyboard execution, two-pane tree, copy-wizard composition and dashboard remain T18/T19; lint is static and does not execute browser JavaScript. No known functional gap in the row scope. |
| T18 | Delta D20 phase 2: unified project header/tab bar across all project pages, keyboard-operable execution screen (UIX-10, EXE-10) | done | 3 | Done: unified project header/tab bar (aria-current, central breadcrumbs, no back links) across project pages via base.html shell + TM context processor; project-level /executions launchpad, /reports index and /settings landing pages with existing permission/lifecycle gates; two-pane execution screen with sticky run panel, deep-linkable case selection/filter preservation, per-step controls, evidence/history/issue-link integration and bulk selection count bar; EXE-10 keyboard operation in CSP-safe ui-inline.js (arrows, p/f/b/s, n next-not-run, ? help, editable-field guard), server-side next-not-run advance honouring ACC-32, and local-draft notes autosave cleared only after server-confirmed save. No schema migration. External verification 2026-12-16 passed after one repair restoring the generated-documents entry point: py_compile of changed Python files, TM Jinja parse, fresh-database alembic migration chain, memory-capped TM/module/workspace regression core 292 passed in 220.92s (333 warnings only/pre-existing). Focused implementation checks: 5 UI execution tests plus template-lint/execution/requirements/report/copy regressions passed. Caveats: keyboard behavior is markup-contract tested rather than browser-runner tested; two-pane specification tree/dashboard composition remain T19; role/theme rendering and screenshot acceptance remain later D20/final acceptance work. No known functional gap in row scope. |
| T19 | Delta D20 phase 3: two-pane specification tree with counts, copy wizard UI, project dashboard with milestone chips (MIL-06) | done | 2 | Done: D20 phase 3 implemented — wide two-pane specification tree/detail pane with nested suites and root cases, direct/subtree counts, server and client filtering, filter-preserving deep links, keyboard-safe tree links and CSP-safe modal create/edit/move/delete dialogs with focus trapping; wide project dashboard metrics, latest-effective case/build/coverage/status progress visuals, MIL-06 milestone chips/state table, plan progress, latest executions and linked-project automation health; shared six-step copy wizard indicator, explicit dry-run/no-change preview notes, warning chips and accessible report/history progress bars. No schema migration. External verification 2026-12-16 passed: py_compile of changed Python files, TM Jinja parse, fresh-database alembic migration chain, memory-capped TM/module/workspace regression core 298 passed in 231.35s (333 warnings only/pre-existing). Implementation-phase focused checks also passed: new UI contract 6, template lint 3, specification 10, projects 11, execution 8, delta execution view 8, plans 7, rich text 7, attachments 8, copy engine 10, cross-project copy 13, plan copy 15, Link Bridge 11. Finalize review corrected the detail pane nested-suite subtree count and dashboard wide layout; the small post-heavyweight corrections passed py_compile, focused Jinja parses, tests/test_tm_ui_spec_dashboard.py 6 passed in 3.95s, and tests/test_tm_template_lint.py plus tests/test_tm_specification.py 13 passed in 6.78s. Caveats: browser behaviour is markup/script contract-tested rather than browser-runner tested; dashboard is navigation-refreshed rather than live-polled and trend/status visuals are semantic progress bars while chart-asset integration remains later work; bulk specification operations, requirements-tree composition, role/theme render matrices and UIX screenshot acceptance remain later D20/final-acceptance work. No known functional gap in the row scope. |
| T20 | SRC-03 completion: custom-field-value and origin-reference search criteria, saved filters storing all criteria, CF-07 filters in tree/plans/reports | done | 2 | Done: SRC-03/CF-07 implemented — full combinable case-search criteria (identifier, exact current version, content text, keyword any/all, requirement, status, importance, execution type, owner, custom-field value and origin provenance); additive u4v5w6x7y8z9 TMSearchFilter migration with personal/project-shared saved criteria, audit, cleanup and permission re-evaluation on load; shared exact/default-aware/discrete-multiselect custom-field filtering in search, specification tree, plan building and REP-34 with disabled/unenabled-field oracle guards; filtered direct and recursive-suite plan additions. External verification 2026-12-16 passed: py_compile of changed Python files, TM Jinja parse, fresh-database alembic migration chain, memory-capped TM/module/workspace regression core 306 passed in 230.39s (349 warnings only/pre-existing), including 8 focused search-criteria tests. Caveats: independent criteria are conjunctively AND-combined, while keyword any/all applies inside the keyword criterion rather than a nested boolean-expression builder; matching is server-side substring/exact matching rather than database full-text indexing; custom-field report filtering is on the configurable REP-34 surface. No known functional gap in the row scope. |
| T21 | REP-41 home page widgets + REP-36 charts using existing chart assets | done | 2 | Done: REP-36/REP-41 implemented — charts report with permission-scoped latest-effective overall pie, keyword/tester/top-level-suite bars, platform-aware first-execution burn-up and milestone goal chart; fallback tables and flattened CSV/document rows; CSP-safe conditional vendored Plotly loading; per-chart permission-scoped server PNG exports with bounded Pillow pie rendering. REP-41 adds audited administrator global Home-widget switches, assignment metrics/open rows and active-plan latest-build progress honoring private-project membership and ACC-30 selected-plan visibility. No migration. External verification 2026-12-16 passed: py_compile of changed Python files, Jinja parse, fresh-database migration chain, and memory-capped TM/module/workspace regression core 318 passed in 242.68s (376 warnings only; deprecation/test-collection notices), including 12 focused home/chart tests and 3 template-lint tests. Caveats: browser Plotly behavior is markup/asset contract-tested rather than browser-runner tested; PNG downloads are deterministic Pillow rasterizations of the same figure JSON rather than browser pixel captures; burn-up rows are sparse at first-execution dates rather than filling empty calendar days. No known functional gap in the row scope. |
| T22 | Final delta acceptance pass: verify §6.2 acceptance criteria 1-31, fix gaps, update manuals + changelog for 2.9.0 | done | 3 | Done: Delta acceptance pass complete — CPY-47 automation-link copy control (default drop/report, explicit shared-bridge-only copy, Link Bridge history), OPT-04 priority-drop hardening in plan copy (urgency + priority-class milestone goals dropped/reported when target prioritization off, re-checked at execution), SPEC-13 bulk spec operations with atomic non-admin delete protection and orphan cleanup, requirements two-pane tree/detail, active nav/current-project sidebar, text+symbol outcome chips, 80-frame role/theme screenshot evidence + hash manifest + 5000-case Chromium tree measurement (collapse ~27ms/expand ~154ms), acceptance matrix+coverage docs mapping all 31 §6.2 criteria, user/admin manual 2.9.0 sections (§19/§33), CHANGELOG 2.9.0 entry, tracker D1/D17/D20 marked done. Focused implementation checks passed under cap: copy_automation_links 3, plan_copy 16, specification 13, final_acceptance 6, template_lint 3, ui_spec_dashboard 6, ui_execution 5, link_bridge 11; py_compile clean; matrix refs 41/41 resolve. External verification 2026-12-16 passed: py_compile, Jinja parse, fresh-database migration chain, memory-capped TM/module/workspace regression core 331 passed in 258.66s (391 warnings only; deprecation/test-collection notices). Finalize hash audit confirmed 80/80 screenshot files present with manifest SHA-256 matches. No schema migration. Caveats: visual sameness remains human release review; browser timings are recorded evidence not assertions; screenshots are seeded review evidence not pixel baselines. No known functional gap in row scope. |
| T23 | Product rename tier 1: display names to Arktos Cryosphere/Drumlin/Firn incl. the seven affected test files | done | 3 | Done: tier-1 display-only rename implemented — Arktos Cryosphere suite/application, Arktos Drumlin Test Management, Arktos Firn Test Orchestrator across shell/login/About/error/dashboard, portal/system/TM templates, flash/error/API/OpenAPI text, link/intake/copy/storage wording, CI labels, report/document metadata and CSS references; affected assertions updated plus focused tests/test_tm_product_rename.py. Kept tm/to keys, licensing PRODUCT, Test Manager role, package/URL/path/service/installer/Git-export roots, stable file names and actor metadata unchanged. First external round exposed order-dependent module-cache leakage in the new test (332 passed/1 failed); scoped teardown repair then focused product-rename plus projects check passed 13. Final external verification 2026-12-16 passed: py_compile changed Python files, TM Jinja parse, fresh-database alembic migration chain, memory-capped TM/module/workspace regression core 333 passed in 229.39s (391 warnings only; deprecation/test-collection notices). Finalize corrected one article typo and tracker row shape; post-correction TM Jinja parse/article scan passed. Caveats: T24 licence/display separation, T25 services/paths/file names, T26 installers/packaging/docs/manuals remain pending; internal comments and operational artifact/service/path names intentionally retain legacy names. No schema migration and no known functional gap in row scope. |
| T24 | Product rename: separate displayed product name from licence-checked PRODUCT string (licences keep working) | done | 2 | Done: licence/display separation implemented and documented — branding.py centralizes Arktos Cryosphere/Drumlin/Firn display constants, product_display_name is a Jinja global used by 48 server templates in 66 suite-name substitutions, and APP_NAME/module registry/report/CI/backup/document outputs derive from the constants. Licensing remains independent and standalone-importable: current issuer fixtures/scripts sign canonical TestOrchestrator, so PRODUCT/LICENSE_PRODUCT stays TestOrchestrator and existing TO1 licences keep validating; Arktos Cryosphere is an immutable accepted transition alias for possible future renamed issuance rather than a retroactive rewrite; unrelated or non-string product claims remain rejected and TO1 format is unchanged. Focused implementation checks passed: py_compile changed Python files; tests/test_tm_license_display_separation.py 6 passed; tests/test_tm_product_rename.py 2 passed; tests/test_tm_template_lint.py 3 passed; git diff --check clean. External heavyweight verification 2026-12-16 passed: py_compile changed Python files, TM Jinja parse, fresh-database alembic migration chain, memory-capped TM/module/workspace regression core 339 passed in 251.67s (391 warnings only; deprecation/test-collection notices). Finalize updated licensing.md and the changelog/tracker with the exact old-plus-transition-alias decision and added a narrow wrong-product type hardening after external verification; post-correction py_compile plus 11 focused licence/rename/template tests passed and git diff --check is clean. No schema migration. Caveats: package/URL/path/service/installer/file-name and manual rename work intentionally remains T25/T26; production-issuer-key tests remain the pre-existing docs/licensing.md boundary because the private issuer key is unavailable; no known functional gap in this row scope. |
| T25 | Product rename tier 2: Windows/Linux service names, install paths, backup file names with upgrade migration path | done | 2 | Done: tier-2 operational rename implemented — install_identity centralizes Arktos Cryosphere Linux units/user/paths, Windows task names, restart-helper prefixes and backup prefix. Linux source and frozen installers stop current plus legacy units before writes, unregister legacy system units, migrate canonical legacy payload/data/config directories with compatibility symlinks, reject ambiguous real-directory or symlink layouts, preserve custom layouts, rebuild stale relocated venvs, create/chown the renamed service account and drop stale TO_SERVICE_UNITS overrides. Windows upgrades end/delete TestOrchestrator* scheduled tasks before registering ArktosCryosphere* replacements; runtime service control, Buildbot provisioning/reconfiguration, restart helpers, health guidance, storage examples and tests use the new names. Backups download as arktos-cryosphere-settings-*.tobackup while restore accepts legacy filenames; TOBK magic, TO_* variables, Python package and testorchestrator.db remain stable. External verification 2026-12-16 passed: py_compile changed Python files, Jinja parse, fresh-database alembic migration chain, memory-capped TM/module/workspace regression core 353 passed in 280.78s (392 warnings only). Finalize corrected one stale installer-upgrade test fixture after licence collection moved before service stop; final focused installer/service/packaging set 101 passed in 40.25s (3 wtforms deprecation warnings only) and git diff --check is clean. Caveats: no live root-systemd Linux or real Windows host upgrade rehearsal was possible here, custom layouts are not auto-moved, the obsolete legacy Linux account and hand-created out-of-scope units are operator-retired, and installer/package filenames plus broad manuals/docs rename remain T26. No known functional gap in row scope. |
| T26 | Product rename tier 3: installers, release file names, packaging, docs and manuals | done | 2 | Done: tier-3 installer/packaging/docs rename implemented and finalized. Release artifacts renamed to arktos-cryosphere-<ver>-linux-x86_64.tar.gz/.run, arktos-cryosphere-<ver>-windows-amd64-setup-UNSIGNED.exe, Arktos-Cryosphere-Buildbot-Worker-Setup-<ver>-UNSIGNED.exe, Arktos-Cryosphere-Buildbot-Worker-<ver>-linux-x86_64.tar.gz and Arktos-Cryosphere-Buildbot-Sources-<ver>.tar.gz across build pipelines, packaging scripts, portal download policy, publish workflow, CI globs, gitignore and installer staging. Windows controller/worker installers use Arktos install and ProgramData identities, migrate canonical legacy state only when no renamed tree exists, register ArktosCryosphere tasks/uninstall keys/shortcuts/firewall rules and clean legacy registrations. Linux package assembly excludes stale legacy worker-installer executables and upgrades remove superseded legacy/current download assets before installing renamed ones. Docs/manuals now separate 2.9.0+ artifact names from pre-rename verification evidence, retain historical acceptance/provenance records accurately, and document the rename migration in Admin Manual section 8.5. External verification 2026-12-16 passed: py_compile of changed Python files, Jinja parse, fresh-database alembic migration chain, and TM/module/workspace regression core 359 passed in 278.08s (392 warnings only). Finalize-only corrections covered legacy asset cleanup/exclusion, the worker-installer example hostname and platform-honest documentation; post-correction py_compile, bash -n, git diff --check, focused packaging/installer tests 50 passed plus 1 skipped in 6.27s, and makensis -V2 compile smoke for both installers passed. Caveats: no full Linux/Windows package rebuild was runnable here, NSIS smoke used the pre-existing staged payload and smoke-output executables were deleted, so release-time end-to-end rebuild plus real root-systemd Linux and Windows host upgrade acceptance remains mandatory. Remote Linux worker to-* operational identifiers were not renamed because they are internal-key-based operational names rather than TestOrchestrator* installer/release identities and no migration requirement was in T25/T26; Python package, licence identity, testorchestrator.db, the testorchestrator.env filename, TO_* variables and git evidence-export roots intentionally remain stable compatibility/internal identifiers. Historical artifact references are not retroactively renamed. No schema migration and no known functional gap in row scope. |
| T27 | Static analysis pass (SonarLint-equivalent): pylint baseline over the whole codebase, remediate TM-module hotspots, wire as standing gate | done | 5 | Done: whole-codebase static-analysis pass and standing SonarLint gate finalized. Added versioned stdlib tools/sonar_scan.py driving the local SonarLint VSCode language server 6.5.0 over LSP with only sonarpython.jar: workspace initialization, per-file didOpen/didClose, final analysis-progress waiting, JSON artifacts, operational-error failure, zero-based data.impactSeverity evaluation, changed-file and all-files gate scopes, plus focused parser/gate tests. tools/sonar-baseline.json is an explicit justified minor/low-only baseline and remains empty. .devin/verify-task.sh now runs the scan as the final external verification step for rows with changed Python files; T27 used --all-files. Scan roots are testorchestrator/ and tests/; generated root migrations/versions are outside those roots by design because alembic shape is separately enforced by the fresh-chain migration gate, and .venv is inherently excluded. Remediation was behavior-preserving: copy engines/wizards, requirement/plan copying, reports/charts/query metrics, execution, specification/requirements, document builders/exporters/jobs, storage, Link Bridge/intake, CSV import, custom fields/keywords/search, API surfaces, portal release readiness, application setup and module gates were decomposed into focused helpers; duplicated literals, deprecated UTC use, unused/dead code, loop-closure capture, nested conditional and regex findings were repaired; composite test assertions were split without expectation changes; one narrow justified per-line Flask after-request NOSONAR remains. External verification 2026-12-16 passed: py_compile of all changed Python files, TM Jinja parse, fresh-database alembic migration chain, memory-capped TM/module/workspace regression core 368 passed in 268.16s (392 warnings only; deprecation/test-collection notices), then 390 files scanned with 0 file errors, 5 minor/low and 0 Major-or-higher diagnostics. Finalize removed exactly those five trivial minors (tuple constructor literals and redundant subclass entries in exception tuples); post-correction py_compile passed, tests/test_tm_issue_tracker.py plus tests/test_tm_product_rename_services.py passed 24 tests in 11.57s, and a targeted two-file SonarLint probe reported 0 diagnostics/0 file errors. No full post-cleanup JVM scan was rerun inside finalize, but the authoritative full scan had no other findings, so no known diagnostic remains. Caveats: this is local SonarLint language-server analysis rather than server-side SonarQube; the baseline mechanism is operational but empty; no schema migration or intentional behavioral change. |
| T28 | Delta2 VER core: version integrity VER-01..06 — locking on results, copy-on-edit with change notes, deletion rules, requirement locking | done | 3 | Done: Delta2 VER core implemented and finalized. Central predicates lock executed test-case content and exactly coverage-linked requirement versions; browser/API locked-content edits allocate never-reused copy versions with mandatory notes, copied steps plus per-version execution type/importance, Draft initial state under the current pre-WFL workflow, immutable historical results, and browser redirection that genuinely opens the new version for editing. Keywords, attachments, custom-field values, review comments and workflow transitions remain outside the content lock and are audited. Additive migration a8b9c0d1e2f3 backfills version high-water marks/classification with existing behavior unchanged until edit/delete. Browser and REST deletion enforce result/plan/coverage/newest-version blockers; UI badges/actions, audit events, OpenAPI and REST docs were updated. External verification 2026-12-16 passed: py_compile changed Python files, Jinja parse, fresh-SQLite alembic migration chain, TM/module/workspace regression core 375 passed in 277.80s (336 warnings only), SonarLint 392 files with 0 diagnostics and 0 file errors (gate scope 13 changed Python files). Finalize-only open-for-editing redirect correction passed py_compile and 35 focused delta2/specification/requirements tests in 23.77s (9 warnings). Caveats: baseline membership is a central inactive hook until T40; T30 must extend the copied-version initial-state predicate when project review/default-state controls arrive; mutable VER-03 metadata is not immutable content, so in-place copy-on-edit does not clone/remap step attachments as the separate copy wizard does; no live PostgreSQL migration/application verification was run. No known gap in the agreed row scope. |
| T29 | Delta2 RES: one result definition RES-01..06 — sequence numbers, shared current/latest semantics, report labels, identical-counts acceptance | done | 4 | Done: RES-01..06 implemented and finalized. Execution records now carry immutable recorded_at ingestion time plus a globally strictly increasing sequence allocated by a portable atomic one-row counter; additive migration b9c0d1e2f3a4 backfills existing rows using historical executed_at, automated-attempt and id tie-breaks and creates tm_execution_sequence. Shared recorded-time-then-sequence ordering, current-in-build/latest-overall/history definitions and canonical per-platform execution-unit counts are centralized in tm/exec_models.py and consumed by execution screens/history, plan progress, dashboard/Home widgets, reports/charts/exports, REST API responses, generated documents and link/requirement figures. Reports expose human-readable result_definition labels in browser/API/generated-document metadata. RES-04 keeps source executed_at on intake/import rows without letting them jump ahead of later-ingested rows. Admin-only browser/API result deletion is audited with before-state including sequence and immediately recalculates dynamic figures. Focused RES tests cover sequence/correction immutability, deletion/recount permissions/audit, API ordering and the prepared-dataset cross-surface acceptance slice. External verification 2026-12-17 passed: py_compile of changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 379 passed in 265.05s with 344 warnings only, and SonarLint scanned 393 files with 0 diagnostics and 0 file errors in 13 changed Python files gate scope. Finalize only corrected documentation/migration-note honesty and tracker status; after that the migration revision still py_compiles and git diff --check passes. Caveats: true pre-upgrade ingestion times are unrecoverable, so migration uses the documented executed_at proxy; converging inconsistent legacy aggregations can change platformed-plan totals even where pre-upgrade latest-result tie order was preserved; current-in-build intentionally still honours manual/automated/worst precedence configuration before latest ordering; requirement rollups remain explicitly labelled worst-linked-case rollups rather than execution-unit counts; raw CSV stays machine-readable tabular output without metadata furniture while browser/API/generated document formats carry the label; no live PostgreSQL migration/application verification was run. No known functional gap in the agreed row scope. |
| T30 | Delta2 BLD+WFL: build semantics BLD-01..05 refinements + review workflow completion WFL-01..06 (author-approval option, obsolete-revive) | done | 3 | Done: BLD-01..05 and WFL-01..06 implemented and finalized. Reports include inactive builds by default with an explicit exclude-inactive control; execution pickers hide inactive builds and automated-intake targets require active open builds; latest build is centralized as the most recently created active build across plans, dashboards, widgets, milestones, requirement coverage and reports; Open/Closed and Active/Inactive are separately explained and browser/REST flag changes audited with before/after detail. Additive migration c0d1e2f3a4b5 adds project review-required and author-approval-disallowed options. Browser, bulk and REST case status changes share the exact WFL transition/actor table with narrowing-only role customization, optional version-attached comments, audit detail, Future-to-Draft restoration, Obsolete revival as a never-reused Draft copy, shared plan/intake eligibility enforcement, API rejection of direct status PATCHes, and WFL-03 approved-edit copying under project-required review even without results. External verification 2026-12-17 passed after the repair cycle: py_compile of changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 424 passed in 286.30s (353 warnings only), then SonarLint scanned 395 files with 0 diagnostics and 0 file errors in 24 changed Python files gate scope. Finalize additionally corrected browser project creation so checked workflow-option overrides win over their hidden zero fields; that narrow post-gate correction passed py_compile, the full focused Delta2 workflow file at 43 tests in 24.70s (1 warning), and 18 project/project-option/workflow-create tests in 11.11s (2 warnings), without rerunning the heavyweight suite. Caveats: role configuration can only narrow fixed actors; Future has no incoming transition in the exact Delta2 table and remains an initial/imported state; existing Obsolete plan entries are preserved while the fuller VER-27 health/adoption flag surface is T32 scope; legacy include_inactive report URLs remain accepted but redundant; the legacy installation-wide review-required setting remains an override; no live PostgreSQL migration verification was run. No known functional gap in the agreed row scope. |
| T31 | Delta2 VER comparison VER-10..14: word-level field diffs, step list matching, requirement comparison, reachable from plan entries | done | 3 | Done: VER-10..14 implemented: shared server-side escaped word-token diff engine, deterministic step added/removed/changed/moved matching, read-only side-by-side/unified case and requirement comparison UI, case-history and pinned-vs-newest plan-entry links, REST compare endpoints plus OpenAPI and REST documentation; no schema migration. External verification 2026-12-17 passed: py_compile of 8 changed Python files, Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 433 passed in 307.79s (354 warnings only), SonarLint scanned 397 files with 0 diagnostics and 0 file errors (gate scope 8 changed Python files). Focused VER-14 evidence from implementation: 200-step engine comparison 0.0187s and comparison page 0.0477s. Caveats: keyword and custom-field values are object-level metadata under VER-03 until per-version keywords arrive in T33, so comparisons display them but cannot reconstruct historical metadata states never stored; no live PostgreSQL verification was run. |
| T32 | Delta2 VER adoption VER-20..27: newer-version indicators, preview-confirm adoption, closed-build freeze, needs-retest flags, auto-adopt option | done | 6 | Done: VER-20..27 implemented and finalized. Shared newest-eligible predicates centralize review/state eligibility; plan detail, plan list and execution screens expose newer-version indicators/counts plus obsolete-pin health rows. Browser and REST adoption support entry/selection/suite/all scopes with explicit preview/dry-run then confirmation, comparison links, assignment preservation, immutable-result preservation, closed-build counting freeze, open-build earlier-version flags and separate manual needs-re-test release-readiness figures. Additive migration d1e2f3a4b5c6 adds the off-by-default auto-adopt option; additive migration e3f4a5b6c7d8 adds append-only adoption-run parent/child rows, and one audit event per browser/API/approval run references the complete durable entry list. Approval transitions including bulk/API auto-adopt into open opted-in Draft/Active plans only. External verification 2026-12-17 passed after the migration-revision repair: py_compile of 18 changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 445 passed in 350.52s (381 warnings only), then SonarLint scanned 401 files with 0 diagnostics and 0 file errors (gate scope 18 changed Python files). Caveats: workflow state is case-level in the current model, so eligibility is evaluated from the case current workflow state rather than independently stored per-version workflow states; durable run rows are the complete audit/forensic list referenced by the audit event rather than a separate adoption-run detail screen; the explicit needs-re-test figure covers manual release-readiness execution units while automated rows remain in the existing separate automated readiness lane; no live PostgreSQL migration/application verification was run. |
| T33 | Delta2 KWV: keywords per version KWV-01..05 incl. no-report-change migration | done | 3 | Done: KWV-01..05 implemented and finalized. Additive migration f4a5b6c7d8e9 creates tm_case_version_keywords and copies every legacy case-level assignment onto every existing version so pinned and newest-version keyword reports are unchanged at upgrade; tm_case_keywords remains only as the migration/downgrade source and runtime surfaces no longer read or write it. tm/keyword_svc.py centralizes exact-version lookup, batch mapping, inheritance copying and validated replacement; copy_case_version makes every new version inherit its source keywords. Browser assignment can select any exact case version, remains editable on content-locked versions and audits added/removed/remaining names with the version number; bulk keyword operations act on current versions and include versions in audit detail. Specification tree and search use newest-version keywords, plan building uses the newest eligible version, execution filters and keyword metrics/charts/query reports use pinned-version keywords, generated specification documents use selected versions, and version comparison diffs the two independent keyword sets. CSV export/import carries escaped keyword names for the exported/imported version, creates missing import keywords, inherits keywords into keywordless update rows and honors explicit empty clearing. Specification copy carries assignments version by version, including full-history copies, with target keyword reuse/create/drop behavior preserved. REST case/version responses serialize per-version keywords, plan entries expose pinned keywords, create/update accepts validated ids or names, exact-version replacement is available at PUT /cases/{case_id}/versions/{version_number}/keywords and audited, and OpenAPI plus TM_REST_API documentation is updated. Focused implementation feedback passed 43 tests across keyword, specification, search-criteria and import files; the Sonar duplicate-literal repair then passed py_compile plus 23 keyword/API tests. External verification 2026-12-17 passed: py_compile of changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 454 passed in 367.76s with 387 warnings only, then SonarLint scanned 402 files with 0 diagnostics and 0 file errors in 25 changed Python files gate scope. Caveats: the no-report-change migration proof compares report bytes after neutralizing only freshly signed per-request CSRF token noise; CSV remains a current-version row interchange format rather than a multi-version history export, while full copy/API surfaces carry version-specific sets; verification used fresh SQLite rather than a live PostgreSQL upgrade and browser behavior is server-rendered markup/contract tested rather than browser-runner tested. No known functional gap in the row scope. |
| T34 | Delta2 REL: test case relations REL-01..10 — typed inverse pairs, cycle rejection, dependency enforcement with override, plan-add offers | done | 4 | Done: REL-01..10 implemented and finalized. Additive migration a5b6c7d8e9f0 creates tm_test_case_relations and the off-by-default opt_enforce_dependencies project option; the shared relation service normalizes depends-on/blocks direction, enforces same-project/no-self/no-duplicate rules and rejects dependency cycles with identifier chains. Case pages show forward/inverse identifier, title, workflow status and obsolete markers with manage/delete controls; case, bulk-case, suite and API deletion paths clean up and audit removed relations. Execution displays per-build/platform dependency results, enforcement blocks unpassed dependencies in single, correction, bulk and REST result recording, and Admin/Test Manager overrides require mandatory audited comments. Plan addition offers eligible dependencies once with individual deselection. Copy recreates only endpoint-complete relations and reports drops/reuse; CSV export/import round-trips forward type:identifier relation specifications atomically; search and REST/OpenAPI expose relation filtering, detail, list, create and delete. External verification 2026-12-17 passed after the execute-template stylesheet repair: py_compile of 15 changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped regression core 469 passed in 388.86s with 392 warnings only, then SonarLint scanned 405 files with 0 diagnostics and 0 file errors in a 15 changed-Python-file gate scope. Caveats: CSV remains the existing current-version case interchange format and serializes relations as type:identifier pairs rather than multi-version history; verification used fresh SQLite rather than a live PostgreSQL upgrade and browser behavior is server-rendered markup/contract tested rather than browser-runner tested. No known functional gap in the row scope. |
| T35 | Delta2 MON: in-app watching of changes MON-01..06 — feed, unread counts, auto-watch preference, retention | done | 3 | Done: MON-01..06 implemented and finalized. Additive migration b6c7d8e9f0a1 creates tm_watches/tm_watch_feed_entries and users.tm_auto_watch. A shared transactional SQLAlchemy before_flush projection covers new case/requirement versions, status changes, requirement-case link/unlink and coverage-bucket transitions, review comments, case/requirement relation changes and ORM removals; explicit helpers cover bulk link/relation cleanup before case deletion. Personal feed rows snapshot identifier/title so removals stay explainable. The browser feed is newest-first with object/type/unread filters, individual and filtered bulk read marking, navigation and TM-home unread counts, and detail-page watch controls; the fixed matrix grants watching to every view-capable role and internal-project non-member viewers, while private invisible objects answer 404. Creator/owner auto-watch is opt-in and off by default, durable across deliberate unwatch and capped at 1,000 active objects; administrator retention defaults to 90 days, accepts 1-3650 days and is swept by the existing worker tick. REST/OpenAPI and TM_REST_API cover watches, feed/read state/unread count, preferences and administrator settings. External verification 2026-12-17 passed: py_compile of changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 480 passed in 435.80s with 392 warnings only, then SonarLint scanned 409 files with 0 diagnostics and 0 file errors in a 14 changed-Python-file gate scope. Caveats: requirement specifications have no separate owner field in the existing model, so ownership auto-watch applies to cases/requirements while specifications are auto-watched by creator; the browser feed displays the newest 200 matches while the API is paginated; retention depends on the normal worker scheduler running; verification used fresh SQLite rather than a live PostgreSQL upgrade and server-rendered markup/contract tests rather than a browser runner. No known functional gap in the row scope. |
| T36 | Delta2 TPL: text templates TPL-01..06 — scopes/defaults, insert control, placeholders, sanitising | done | 3 | Done: TPL-01..06 implemented and finalized. Additive migration d2e3f4a5b6c7 creates tm_text_templates for the nine specified target fields with global, project and personal ownership; fixed-matrix scope permissions; target-field/name uniqueness; and one enforced default per ownership scope. Personal defaults override project defaults and project defaults override global defaults, with server-rendered new-object prefill. Editors use a CSP-safe keyboard-operable insert control for cursor insertion or confirmed replacement; insertion resolution is server-side and sanitised with project_code, today, current_user and existing-object identifier placeholders while unknown placeholders remain unchanged. Template edits/deletes never rewrite inserted content. Project templates are optional specification, requirement and plan copy-wizard assets with dry-run rows, target-field/name reuse, no overwriting and copy-report outcomes. Browser administration covers all three scopes; REST/OpenAPI cover list/create/read/update/delete/resolve with the same permissions and read-only-token enforcement. Focused implementation feedback passed tests/test_tm_text_templates.py (5 tests). External verification 2026-12-17 passed: py_compile of changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 485 passed in 415.66s with 394 warnings only, then SonarLint scanned 413 files with 0 diagnostics and 0 file errors in a 17 changed-Python-file gate scope. Caveats: execution notes remain rendered as their existing plain-text field while accepting template insertion; browser control behavior is contract/statically inspected rather than browser-runner tested; verification used fresh SQLite rather than a live PostgreSQL upgrade. No known functional gap in the row scope. |
| T37 | Delta2 ITG: native issue tracker adapters ITG-01..07 — Jira, GitHub, GitLab, Redmine, Mantis, Bugzilla, YouTrack with capability degradation | done | 3 | Done: ITG-01..07 implemented and finalized. Additive migration c7d8e9f0a1b3 adds TLS/private-network connection controls, per-project tracker mappings, resolved display metadata and next-sync scheduling. Native Jira Cloud/Data Center, GitHub Issues, GitLab Issues, Redmine, MantisBT, Bugzilla and YouTrack adapters join link-only/generic REST in the existing registry; capabilities are declared and unsupported create/lookup/list/sync behavior degrades to disclosed link-only behavior. Manager project mappings carry remote project, issue type and credential-free custom fields and save only after a successful native test call. Failed/blocked issue creation pre-fills editable case/version, failed-step expected/actual, build, platform and back-link evidence and auto-links the issue. Worker sync uses bounded batches, configurable lookup caching, exponential backoff and rate-limit retry metadata; outbound calls use credential-store references, vendor auth shapes, TLS-by-default, timeouts, no redirects and private/loopback/link-local refusal unless explicitly allowed, with connection-level audit and redacted operational logs. Focused tests/test_tm_issue_tracker.py: 28 passed. External verification 2026-12-18 passed: py_compile of 11 changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped regression core 503 passed in 393.69s with 406 warnings only, then SonarLint scanned 415 files with 0 diagnostics/0 file errors in an 11-file changed-Python gate scope. Caveats: adapters were verified against documented REST shapes using in-process HTTP fakes only, so no live tracker integration is claimed; sync depends on the normal worker scheduler; browser behavior is server-rendered contract/static tested rather than browser-runner tested; verification used fresh SQLite rather than a live PostgreSQL upgrade. No known functional gap in the row scope. |
| T38 | Delta2 CTR: code repository links CTR-01..06 — connections, per-version script links, existence check, Firn reuse | done | 3 | Done: CTR-01..06 implemented and finalized. Additive migration d8e9f0a1b2c4 creates tm_repository_connections, tm_repository_project_bindings and tm_case_script_links. Administrators manage GitHub, GitLab, Bitbucket and generic Git-web connections with Arktos Firn binding reuse and credential-store references only; Managers bind active connections to projects. Case versions carry validated script links rendered as provider file URLs, including slash-containing branch/tag refs; automated cases can reference active Firn discovered-item object links. Bounded HEAD/GET existence checks reuse ITG-06 credential, TLS, timeout, no-redirect and private-target enforcement. VER-02 copy-on-edit with mandatory change notes preserves immutable versions; links carry through version copies, CSV import/export, the copy wizard with explicit automation-link reconnection, and REST/OpenAPI. External verification 2026-12-18 passed before finalization: py_compile of 12 changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 516 passed in 371.82s with 410 warnings only, then SonarLint scanned 419 files with 0 diagnostics and 0 file errors in a 12 changed-Python-file gate scope. After a finalize-only slash-containing-ref validation/URL correction, py_compile of the touched files and focused tests/test_tm_repository_links.py passed 13/13 in 8.57s; no full-suite rerun was performed because the correction was confined to ref validation and URL encoding. Caveats: connectivity/existence behavior was exercised with in-process HTTP fakes rather than live repositories; generic hosts that do not use GitHub-style blob URLs need the administrator file URL template; browser behavior is server-rendered contract/static tested rather than browser-runner tested; verification used fresh SQLite rather than a live PostgreSQL upgrade. No known functional gap in the row scope. |
| T39 | Delta2 ERS: external requirement sources ERS-01..06 — one-way sync with preview, versioning, obsolete-never-delete | done | 3 | Done: ERS-01..06 implemented and finalized. Additive migration e9f0a1b2c3d5 creates requirement-source connections, specification bindings, per-requirement source references and preview/apply run/item logs. Administrators manage Jira, GitHub Issues, GitLab Issues, Redmine and generic REST connections using credential-store references and shared ITG-06 TLS, timeout, no-redirect and private-target enforcement; Managers bind queries and field mappings to specifications. On-demand and worker-scheduled one-way synchronization enforces first-run preview/confirm, optional unattended operation, configuration-shape stale-preview invalidation, 500-item fail-closed ceilings, atomic apply and durable per-item create/change/obsolete/unchanged/error logs. Confirmed apply creates requirement versions with automatic change notes; preserves local case links, keywords, custom fields, relations, attachments and owner data; marks closed or removed items Obsolete without deletion; restores reappearing source items to the source state; and blocks mastered edits/deletion in browser/API with visible back-links. REST/OpenAPI and TM_REST_API document the surface. External verification 2026-12-18 passed before finalization: py_compile of 11 changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 529 passed in 400.29s with 410 warnings only, then SonarLint scanned 423 files with 0 diagnostics and 0 file errors in an 11-file changed-Python gate scope. A finalize-only reappearing-removed-item classification correction plus documentation precision passed py_compile of the two touched Python files and focused tests/test_tm_requirement_sources.py 14/14 in 10.45s; no full-suite rerun was performed because the correction was confined to that classifier and regression. Caveats: adapters were exercised only with documented-shape in-process HTTP fakes, so no live external source integration is claimed; scheduled sync depends on the normal worker scheduler; browser behavior is server-rendered contract/static tested rather than browser-runner tested; verification used fresh SQLite rather than live PostgreSQL; previews are source snapshots, so remote edits after the snapshot are not re-fetched at confirm and competing or out-of-order previews may need a fresh sync. No known functional gap in the row scope. |
| T40 | Delta2 BSL: baselines BSL-01..07 — plan/spec snapshots, comparison, checksums, storage-destination integration | done | 4 | Done: BSL-01..07 implemented and finalized. Additive migration f0a1b2c3d4e6 creates tm_baselines/tm_baseline_versions, the project auto-baseline option and the storage-migration include flag. Specification baselines capture suite tree, exact case versions with steps/per-version keywords, exact requirement versions, statuses, links, relations and keyword definitions; plan baselines capture entries with pinned versions, platforms, builds/states, per-build result summaries and effective results, assignments and requirement coverage. Payloads are canonical gzip JSON with SHA-256 verification on every read and 50/100 MB compressed/decompressed guards. Comparison covers baseline-baseline and baseline-current added/removed/field/status/result/coverage changes with VER-10 links; browser export uses all existing HTML, PDF-print, CSV, XLSX, DOCX and mailable-HTML builders. Baseline-contained versions lock through central VER hooks; object hard deletion is blocked; creation is Manager/Admin, deletion Admin-only with mandatory audited reason, and automatic captures roll back state on storage failure. Payloads use database or validated object destinations with health, migration, deletion-retry and project-cleanup integration. REST/OpenAPI expose list/create/read/delete and structured comparison JSON; generated document export remains on the existing browser/document surface. External verification 2026-12-18 passed after repair of the initial revision-id collision and SonarLint findings: py_compile of 18 changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 537 passed in 410.01s with 419 warnings only, then SonarLint scanned 428 files with 0 diagnostics and 0 file errors in an 18-file changed-Python gate scope. Caveats: object storage used the local destination rather than live S3/share; verification used fresh SQLite rather than live PostgreSQL; browser/export behavior is server-rendered contract tested rather than browser-runner/pixel tested; snapshots are assembled in memory before size guards; plan result/assignment comparisons key builds/platforms by name, so renames can surface as remove+add rows. No known functional gap in the row scope. |
| T41 | Delta2 XCH: XML exchange XCH-01..09 — hardened parsing, schemas, round-trip acceptance, mapping profiles | done | 4 | Implemented schema-versioned XML export/import with hardened defusedxml parsing, embedded/archive attachments, atomic two-phase preview-confirm, conflict/unmatched policies, mapping profiles, browser and REST/OpenAPI surfaces plus published XSD. External verification PASSED 2026-12-18T11:49:28+01:00 after migration revision repair: py_compile 15 Python files; Jinja parse; fresh-SQLite alembic chain; regression core 547 passed, 431 warnings in 425.12s; Sonar 437 files with 0 diagnostics and 0 file errors, gate scope 15 changed Python files. Finalize-only product-name, dependency-comment, atomicity and portability documentation corrections; Jinja parse re-run ok. Caveats: fresh SQLite rather than live PostgreSQL; server-rendered contract tests rather than browser runner; attachment verification used local storage rather than live S3/share; Firn automation-item identities are not reconnected (repository/path/ref retained with warning); XML is project-content exchange, not installation backup; result import is additive, not idempotent. |
| T42 | Delta2 PLG: extensions PLG-01..08 — discovery, enable/disable, extension points, fault isolation | done | 4 | Done: PLG-01..08 implemented and finalized. Additive migration c3e7a91f5b24 creates the extension metadata/health table; extension values use existing settings, credential-reference and audit stores. Server-installed entry-point extensions are discovered with compatibility and unsigned labels; administrators get audited restartless enable-disable/configuration management in browser and REST/OpenAPI. Enabled packages can contribute report kinds, native-contract issue trackers, requirement-source adapters, import/export formats, read-only case/requirement/plan/execution panels and after-save/after-result observers through a documented read-only service interface. Templates render server-side with package static assets same-origin and inline script/style rejection; failures are logged, isolated from core pages and auto-disable at configurable thresholds. Example extension under examples exercises report/panel/test paths. External verification 2026-12-18 passed after revision-collision and Sonar repairs: py_compile 28 changed Python files, TM Jinja parse, fresh-SQLite migration chain, memory-capped TM/module/workspace regression core 562 passed in 448.75s with 444 warnings only, SonarLint 441 files 0 diagnostics/0 file errors in 28-file gate scope. Finalize corrections added missing REST execution-correction after_result notification, generated-document export support for extension report kinds, lazy fault-isolated tracker adapter construction and unavailable-capability degradation for disabled/uninstalled tracker types. Because these were substantive post-verification corrections, they were verified by focused memory-capped pytest: tests/test_tm_extensions.py, test_tm_issue_tracker.py, test_tm_documents.py and test_tm_api.py — 61 passed in 58.47s; no full suite rerun. Caveats: extensions run in-process and trust the installing administrator by design; only the in-process example/test doubles were exercised, no live third-party package; browser behavior is server-rendered contract tested not browser-runner tested; fresh SQLite rather than live PostgreSQL; observer coverage intentionally excludes copy/import/bulk object-save engines as documented. No known functional gap in row scope. |
| T43 | Delta2 final acceptance pass: verify §17 criteria 1-10 + G-01..07 + UI-01..06, update manuals + changelog | done | 3 | Done: Delta-2 final acceptance pass finalized. docs/tm/DELTA2-ACCEPTANCE-MATRIX.md traces all ten section-17 criteria plus G-01..07 and UI-01..06 to focused tests/evidence and documents grep-level negative proof: no user-group or custom-role schema/routes, no Drumlin outbound user-notification implementation, and no direct-database tracker adapters. Final-pass gaps fixed: the obsolete in-app-plus-e-mail assignment preference is no longer rendered or accepted and legacy values fall back to in-app; newly projected automated executors, intake-run actors and copied-artifact uploaders use the Arktos Firn display name. Added tests/test_tm_delta2_acceptance.py covering exact fixed-matrix additions, static negative proof, in-app-only preference behavior, module-off invisibility and route gates, keyboard/native-control structure and product naming. User/Admin manuals, the 2.9.0 changelog and the DELTA2 tracker were updated. External verification 2026-12-18 passed: py_compile, TM Jinja parse, fresh-SQLite alembic chain, memory-capped TM/module/workspace regression core 571 passed in 454.38s with 445 warnings only; SonarLint scanned 442 files with 0 file errors and the changed-file gate passed, while reporting one pre-existing python:S3776 complexity diagnostic in document_jobs.py outside the four-file gate. Finalize removed that diagnostic through a behavior-preserving report-payload helper extraction; post-correction py_compile passed, tests/test_tm_documents.py plus tests/test_tm_extensions.py passed 26 tests in 20.25s with 30 warnings only, and a targeted memory-capped Sonar scan of document_jobs.py passed 1 file with 0 diagnostics and 0 errors. No full-suite rerun was performed after that localized refactor. Caveats: criterion 10 uses the scoped notification interpretation documented in the matrix because pre-existing Arktos Firn machine-to-machine execution webhooks remain; integrations were tested with in-process HTTP fakes rather than live third parties; browser behavior is server-rendered contract/static tested rather than browser-runner tested; migration verification used fresh SQLite rather than live PostgreSQL. No known functional gap in the row scope. |
| T44 | FIX: requirements tree internal error on migrated legacy data (KeyError 'functional' lowercase enum) + regression test | done | 2 | Done: root-caused TM enum storage drift. All 18 enum-backed TM ORM columns now persist canonical lowercase member values through the shared tm_enum values callable; additive data migration d4f6a8b0c2e1 normalizes every audited enum-backed TM column plus requirement priorities case/format-insensitively, with documented aliases and unknown values left untouched. Requirement-tree assembly now reads existing specifications directly; the tree route single lazy creation check is a no-op for projects that already have specifications, so those reads do not write. Regression tests cover lowercase legacy rows rendering tree and coverage with HTTP 200, canonical enum metadata for all audited columns, and migration normalization behavior. External verification 2026-12-18 passed: py_compile of changed Python files, TM Jinja parse, fresh-SQLite alembic chain, memory-capped TM/module/workspace regression core 574 passed in 464.12s with 447 warnings only, SonarLint 442 files with 0 diagnostics and 0 file errors, gate scope 5 changed Python files. Finalize only moved the changelog entry under Fixed; no code changed after verification. Caveats: migration-chain verification used fresh SQLite rather than live PostgreSQL; browser behavior is server-rendered contract tested rather than browser-runner tested; unrecognized corrupted values remain invalid by design and need deliberate operator correction. No known functional gap in row scope. |
| T45 | FIX: workspace context lost navigating to Settings/administration — user in Drumlin workspace returns to Firn | done | 3 | Done: workspace continuity across neutral administration pages finalized. Shell resolution now separates active workspace identity, neutral-page home/return target and workspace-owned navigation. /system, account/about/authentication/static/setup/health pages no longer masquerade as Arktos Firn: neither workspace segment nor badge is active there, workspace-owned navigation is suppressed while the workspace system is active, and the brand/home link uses the last accessible remembered workspace (Drumlin in the reported flow) or the normal landing fallback. Workspace-owned deep links still resolve to their owning module only while enabled and accessible; stale or inaccessible remembered selections cannot widen access. When Test Management is off, neutral pages retain the legacy Firn navigation for upgrade compatibility, while disabled-module pages do not render hidden module entries. Regression coverage in tests/test_tm_workspace_context.py covers Drumlin active -> settings -> stored workspace unchanged -> brand return to Drumlin, plus stale inaccessible stored workspace fallback; tests/test_workspaces.py pins neutral administration identity. External verification 2026-12-18 passed after one repair of the OFF-01 disabled-module navigation regression exposed by the first run: py_compile of 4 changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 576 passed in 451.32s with 447 warnings only, and SonarLint scanned 443 files with 0 diagnostics and 0 file errors with 4 changed Python files in gate scope. Caveats: behavior is verified through server-rendered HTML and Flask-client contracts rather than a browser runner; migration-chain verification used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T46 | UI: execution run panel step layout — action and expected result side by side instead of stacked | done | 2 | Done: execution run-panel step layout finalized. Each scripted step now renders Action and Expected result as equal-width bordered rich-text columns in a responsive CSS grid; step result and actual result are explicitly labelled, keyboard-focusable design-system fields spanning below the columns, and both grids stack below the 44rem breakpoint. Server POST field order/names, shortcut behavior and immutable execution-step recording are unchanged. Regression coverage asserts rendered ordering/labels plus grid/breakpoint CSS. No migration or backend contract change. External verification 2026-12-18 passed: py_compile tests/test_tm_ui_execution.py; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 577 passed in 431.26s with 449 warnings only; SonarLint scanned 443 files with 0 diagnostics and 0 file errors, gate scope 1 changed Python file. Implementation-focused checks had already passed: tests/test_tm_ui_execution.py 6 passed, tests/test_tm_template_lint.py 3 passed, tests/test_tm_execution.py 8 passed. Caveats: layout is verified through server-rendered markup and static CSS contracts rather than a browser visual runner; manual visual release review remains useful for theme density. No known functional gap in row scope. |
| T47 | UI: execution actual-result rich text (markdown preview) + multi-file attachment upload in run panel | done | 2 | Done: run-panel actual-result rich text and direct evidence finalized. Step actual results are multi-line Markdown textareas using the established server-rendered D15 preview; actual source is centrally control-character sanitized at the TMExecutionStep model boundary and rendered through the safe rich-text filter in execution history and printable HTML, while API/XML continue to expose portable Markdown. The record form is multipart with multi-file execution evidence plus per-step evidence controls. Upload processing uses the shared save_attachment_upload helper extracted from the ATT route after can_modify_attachment project/plan visibility, read-only, open-build and tester-assignment gates; normal ATT magic-byte/type/size validation, configured destination storage, checksums, metadata and audit are preserved. Invalid or unavailable files produce filename-specific warnings and do not roll back an otherwise valid immutable result; nullable-status step rows are created when actual text or evidence is supplied on initial recording. No schema migration. External verification 2026-12-18 passed: py_compile of attachment_routes.py, exec_models.py, exec_routes.py and test_tm_execution.py; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 580 passed in 452.33s with 455 warnings only; SonarLint 443 files with 0 diagnostics and 0 file errors, gate scope 4 changed Python files. Implementation focused checks had passed: tests/test_tm_execution.py 11, tests/test_tm_ui_execution.py 6, tests/test_tm_attachments.py 8, tests/test_tm_template_lint.py 3, tests/test_tm_rich_text.py 7. Finalize changed only documentation/task state; git diff --check passed. Caveats: server-rendered markup/static CSS contracts rather than browser visual runner; fresh SQLite rather than live PostgreSQL; EXE-08 corrections remain intentionally limited to top-level result status/notes/duration, while evidence uploads are additive and step evidence in a correction can attach only to already recorded step rows. No known functional gap in row scope. |
| T48 | UI: result button semantic colors — Passed green legible, Failed red, Blocked light blue, Skipped yellow | done | 2 | Done: semantic execution-result design tokens finalized. Passed actions/chips/row accents are green, Failed red, Blocked light blue and Skipped yellow through shared TM tokens in app.css rather than template-local overrides. Light, dark and system-theme token sets cover action foreground/background/border plus chip surface/text/border, and regression tests calculate WCAG foreground/background contrast ratios at 4.5:1 or higher for every result action and chip in explicit light and dark themes. Run-panel buttons keep text labels, distinct symbols and visible P/F/B/S keyboard cues, so hue is never the sole encoder; result chips and execution-row accents consume the same hue vocabulary. No schema, backend contract, permission or execution-recording behavior changed. External verification 2026-12-18 passed: py_compile tests/test_tm_final_acceptance.py and tests/test_tm_ui_execution.py; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 582 passed in 458.50s with 457 warnings only; SonarLint scanned 443 files with 0 diagnostics and 0 file errors, gate scope 2 changed Python files. Implementation focused checks had already passed: tests/test_tm_ui_execution.py 8 passed, tests/test_tm_template_lint.py 3 passed, tests/test_tm_final_acceptance.py 6 passed. Caveats: rendering is verified through server-rendered markup and static CSS/contrast contracts rather than a live browser visual runner, and migration verification used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T49 | UI: execution view filter bar — aligned, organized grid layout instead of loose wrapping controls | done | 3 | Done: execution view filter organization finalized. The execution filter controls are grouped into semantic Run context, Text search, Case filters and Result filters fieldsets inside a responsive 12-column CSS grid, with consistent field sizing/alignment and 70rem/44rem collapse breakpoints. Filtering now has a defined separated actions row; Printable HTML and Export CSV remain visible in an Output group visually separated by spacing/borders. Inventory item is grouped with run context, conditional platform/priority/assignee controls are preserved, and filter query/output behavior, permissions, schema and backend contracts are unchanged. Regression coverage asserts rendered control grouping, submit association, printable/CSV placement and grid/action CSS. External verification 2026-12-18 passed: py_compile tests/test_tm_ui_execution.py; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 583 passed in 455.46s with 459 warnings only; SonarLint scanned 443 files with 0 diagnostics and 0 file errors, gate scope 1 changed Python file. Implementation focused checks had already passed: tests/test_tm_ui_execution.py 9 passed, tests/test_tm_template_lint.py 3 passed, tests/test_tm_delta_execution_view.py 8 passed. Caveats: layout is verified through server-rendered markup and static CSS contracts rather than a live browser visual runner, and migration verification used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T50 | UI: consolidate secondary actions into Actions dropdown menus (specification page, plans page) next to primary create buttons | done | 2 | Done: shared tm/_actions_menu.html macro plus the CSP-safe ui-inline.js controller consolidate specification and plan-list secondary actions into permission-preserving ARIA Actions dropdowns immediately after Create suite and New test plan. Menu items remain server-rendered links with role/menuitem structure; click, ArrowDown/ArrowUp, Home/End, Tab dismissal, Escape focus return and outside-click close are implemented centrally without inline handlers, while token-based absolute menu styling lives in app.css. Existing copy/xml-exchange permission-conditioned rendering is unchanged and no schema migration or backend contract changed. External verification 2026-12-18 passed: py_compile tests/test_tm_ui_actions_menu.py; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 588 passed in 471.23s with 459 warnings only; SonarLint scanned 444 files with 0 diagnostics and 0 file errors, gate scope 1 changed Python file. Implementation focused checks had passed: tests/test_tm_ui_actions_menu.py 5 passed, tests/test_tm_template_lint.py 3 passed, tests/test_tm_ui_spec_dashboard.py 6 passed, tests/test_tm_plans.py 7 passed. Finalize made no substantive code correction; git diff --check passed. Caveats: menu keyboard behavior and placement are markup/shared-script/static-CSS contract-tested rather than browser-runner tested, and migration verification used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T51 | UI: new test plan form layout redesign — broken floating grid, fields overlapping/misaligned | done | 2 | Done: shared new/edit test-plan form redesigned into Identity, Schedule, Options and Platforms cards on a token-based responsive two-column sectioned-form grid. Name and owner align together, dates form the schedule row, the Markdown description editor and server-rendered preview span the full form width, the auto-adopt explanation uses the full options row, platforms render in an aligned choice grid, and Save/Cancel share one sticky action row. Added tests/test_tm_ui_plan_form.py plus concise CHANGELOG and D20 tracker updates. External verification 2026-12-18 passed: py_compile tests/test_tm_ui_plan_form.py; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 591 passed in 451.24s with 461 warnings only; SonarLint scanned 445 files with 0 diagnostics and 0 file errors, gate scope 1 changed Python file. Implementation focused checks passed: tests/test_tm_ui_plan_form.py 3 passed, tests/test_tm_template_lint.py 3 passed, tests/test_tm_plans.py 7 passed, tests/test_tm_text_templates.py 5 passed. Finalize made no substantive code correction; git diff --check passed. Caveats: layout is verified through server-rendered markup and static CSS contracts rather than a browser-visual runner, and migration verification used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T52 | UI: project header tab bar consistency — one row on every project page, no wrapped second row or clipped buttons | done | 2 | Done: compact single-row project tab bar finalized. Project headers render the primary tabs in the order Overview, Requirements (still feature-gated), Test Plans and Test Cases with compact uniform non-wrapping tabs, horizontal narrow-width scrolling and one token-based border; Keywords, Platforms, Inventory and Members moved into Project settings while deep URLs, feature switches and permission gates remain intact, and executions/reports/baselines remain reachable from Overview. User-facing specification wording in navigation, headings, breadcrumbs, copy, baseline, document and report surfaces now uses test-case wording while internal routes/API kinds are unchanged. User/admin manuals now describe the four primary tabs and moved settings areas; the retained test-case screenshot is explicitly marked historical. Regression coverage added/updated in tests/test_tm_ui_execution.py. External verification 2026-12-18 passed: py_compile of 12 changed Python files; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 596 passed in 479.87s with 469 warnings only; SonarLint scanned 445 files with 0 diagnostics and 0 file errors, gate scope 12 changed Python files. Implementation focused checks passed: test_tm_ui_execution.py 14, test_tm_template_lint.py 3, test_tm_final_acceptance.py 6, test_tm_baselines.py 7, test_tm_plan_copy.py 16, test_tm_reports.py 5, test_tm_documents.py 8, test_tm_copy_engine.py 10, test_tm_copy_cross_project.py 13, test_tm_ui_spec_dashboard.py 6 and test_tm_ui_actions_menu.py 5. Finalize made docs-only manual/tracker corrections; User-Manual.md and Admin-Manual.md markdown render/internal-anchor validation passed and git diff --check passed. Caveats: layout is verified through server-rendered markup and static CSS contracts rather than a live browser visual runner, migration verification used fresh SQLite rather than live PostgreSQL, and the retained manual screenshot was not recaptured. No schema migration. No known functional gap in row scope. |
| T53 | UI: Arktos Drumlin module home dashboard comparable to the Arktos Firn dashboard | done | 3 | Done: Arktos Drumlin /tm/home is a wide 12-column dashboard composing member-project health cards, administrator-gated REP-41 open-assignment and plan-progress widgets, bounded recent executions, watched-change unread count and uncovered-requirement highlights. Widget tables use fixed layouts, horizontal overflow instead of wrapping identifiers, readable native progress/count text and compact result chips; project cards use existing case/plan/pass-rate/coverage health. Visibility composition reuses private/internal project sight, ACC-30 plan access, ACC-31 effective plan roles and ACC-32 exact entry/build/platform assignment-unit scoping, including positive restricted-execution coverage. Finalize review corrected project-code rendering, exact assignment-platform display/links, permission-gated project creation, missing-object guards/table-cell structure, and preserved all prior TM administration destinations in a compact collapsed admin grid. User/admin manuals, changelog and D20 tracker updated. External verification 2026-12-19 passed after the Sonar literal repair: py_compile of 4 changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 601 passed in 469.36s with 473 warnings only, and SonarLint scanned 446 files with 0 diagnostics and 0 file errors with 4 changed Python files in gate scope. Implementation focused checks had passed test_tm_ui_home_dashboard 5, test_tm_home_charts 12, test_tm_template_lint 3, test_tm_watching 11, test_tm_workspace_context 2, test_tm_final_acceptance 6 and test_tm_delta2_acceptance 6. Finalize made small template/context corrections and added regression evidence; post-correction py_compile passed, TM Jinja parse passed, tests/test_tm_ui_home_dashboard.py plus tests/test_tm_template_lint.py passed 11 tests in 5.83s with 7 warnings, User/Admin manual markdown render and internal-anchor validation passed, and git diff --check passed. Caveats: the full regression/migration/Sonar heavyweight verification was not rerun after those small finalize-only corrections; layout is verified through server-rendered markup and static CSS contracts rather than a live browser visual runner; migration-chain verification used fresh SQLite rather than live PostgreSQL; no schema migration. No known functional gap in row scope. |
| T54 | UI: settings restructure — General/Drumlin/Firn sections, TM admin links absorbed into settings hub, full-HD width | done | 2 | Done: settings hub finalized with the wide layout and ordered General, Arktos Drumlin and Arktos Firn sections; suite-wide controls include modules, network/security, database, backup, licence, users, SSO, credentials, health and diagnostics, all 15 Drumlin administration destinations are iconed settings cards, Firn runtime/integration/reporting controls are grouped, and module-off state hides the matching section. Drumlin home no longer duplicates the collapsed administration link list; dead CSS was removed; admin manual, CHANGELOG and D20 tracker were updated. Added tests/test_tm_ui_settings_hub.py and updated module/delta2/home regressions. External verification 2026-12-19 passed with no finalize-phase code correction: py_compile of 4 changed Python files; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 610 passed in 479.19s with 476 warnings only, consisting of pre-existing deprecation/test-collection notices; SonarLint scanned 447 files with 0 file errors. The scan reported one python:S1192 diagnostic in unchanged testorchestrator/tm/routes.py outside the 4-file changed-Python gate scope, so no T54-file diagnostic failed the gate. Implementation focused checks passed under the memory cap: tests/test_tm_ui_settings_hub.py 6 passed; tests/test_tm_workspace_context.py 2 passed; tests/test_tm_ui_home_dashboard.py 8 passed with 7 existing SQLAlchemy deprecation warnings; tests/test_tm_template_lint.py 3 passed; tests/test_tm_delta2_acceptance.py 6 passed; py_compile and git diff --check passed. Caveats: wide layout is verified through server-rendered markup and static CSS contracts rather than a live browser-visual runner, migration-chain verification used fresh SQLite rather than live PostgreSQL, and no schema migration was needed. No known functional gap in row scope. |
| T55 | UI: modules settings page — buttons to design system, add brand-hero IT-Space header like licence page | done | 2 | Done: System → Modules finalized on the wide layout with the IT-Space brand-hero header, data-table semantics, explicit column/row header cells, an actions cell, shared button/badge vocabulary for row and confirmation-dialog controls, and no schema migration. The required audit of all 28 system templates is documented in the D20 tracker: the brand hero is reserved for suite-level product identity, protection and information destinations (currently Modules, Licence, Backup and Changelog), while operational forms, subflows, wizards, restore reports and error states intentionally keep plain headers. CHANGELOG and tracker updated; regression coverage added in tests/test_tm_ui_modules_settings.py. Implementation focused checks passed: tests/test_tm_ui_modules_settings.py 3 passed, tests/test_tm_product_rename.py 2 passed, py_compile and focused Jinja parse passed. External verification 2026-12-19 passed with no finalize-phase code correction: py_compile of the changed Python test file; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 613 passed in 443.22s with 476 warnings only, consisting of pre-existing deprecation/test-collection notices; SonarLint scanned 448 files with 0 file errors. The scan reported one python:S1192 critical/high diagnostic in unchanged testorchestrator/tm/routes.py outside the one-file changed-Python gate scope, so no T55-file diagnostic failed the gate. Caveats: layout and dialog behavior are verified through server-rendered markup/static design-system contracts rather than a live browser-visual runner, migration-chain verification used fresh SQLite rather than live PostgreSQL, and no schema migration was needed. No known functional gap in row scope. |
| T56 | UI: user access page — dual-module section mislabeled Arktos Drumlin, rename to Arktos Cryosphere | done | 3 | Done: the user-access suite-wide workspace section now uses centralized product_display_name for its aria label, heading and submit button; the save confirmation uses PRODUCT_DISPLAY_NAME, rendering Arktos Cryosphere while module-specific Arktos Drumlin/Firn access, role and default-workspace labels remain unchanged. Added tests/test_tm_ui_user_access.py covering section naming, preserved module labels and the POST flash confirmation. External verification 2026-12-19 passed after repair: py_compile of testorchestrator/system/routes.py and tests/test_tm_ui_user_access.py; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 616 passed with 476 warnings in 472.54s; SonarLint scanned 449 files with 0 file errors and one pre-existing python:S1192 diagnostic in unchanged testorchestrator/tm/routes.py outside the 2-file changed-Python gate scope. Earlier focused repair feedback passed 9 tests across tests/test_tm_ui_user_access.py and tests/test_tm_license_display_separation.py; the initial heavyweight run had exposed hardcoded Arktos Cryosphere template copy (1 failed, 615 passed), which was repaired before the final pass. Caveats: browser-visual rendering and live PostgreSQL were not exercised, fresh-chain migration verification used SQLite, and no schema migration was needed. No known functional gap in row scope. |
| T57 | UI: audit trail details in plain English instead of raw route/event names | done | 3 | Done: central record-time renderer in testorchestrator/audit.py converts newly recorded audit details into sentence-form plain English while preserving machine event keys, meaningful object identifiers and leading opaque execution correlation ids. Administration audit/changelog/network/users/credentials/infrastructure page views use record_page_view; TM member add/remove/role/plan-access entries explicitly name member, project and role/access; dynamic plan/build/assignment/link-health/inventory events plus common operational events have grammatical action phrases. CSV export carries the same stored detail. Historical rows are intentionally not rewritten; no schema migration, data migration or backfill is required, and CHANGELOG plus the D20 tracker state this migration note. External verification 2026-12-19 passed: py_compile of the six changed Python files; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 621 passed in 500.88s with 477 warnings only, consisting of pre-existing deprecation/test-collection notices; SonarLint scanned 451 files with 0 file errors and no Major-or-higher findings, although it reported one minor python:S7500 comprehension diagnostic in the then-new audit.py while still passing the gate. Finalize replaced that comprehension with dict(PAGE_VIEWS.values()) and added explicit no-migration/backfill documentation; post-cleanup py_compile passed, focused memory-normal tests/test_tm_audit_plain_english.py passed 5 tests in 3.82s with one pre-existing WTForms deprecation warning, and git diff --check passed. Caveats: heavyweight migration verification used fresh SQLite rather than live PostgreSQL, the wording for uncommon legacy operational events is centralized event-derived plain English rather than individually handcrafted copy, and only newly written rows are converted by design. No known functional gap in row scope. |
| T58 | UI: issue tracker connection form redesign — broken floating layout, align to design-system form grid | done | 2 | Done: administrator issue-tracker connection create/edit forms now share a sectioned design-system macro with Identity, Credentials, URL patterns and Field mapping cards, unique aligned labels/help, full-width JSON editors with template help beneath and a sticky action row; project mapping uses Connection, Remote mapping and Field mapping sections with ordered choice/test/save actions. Backend routes, permissions, validation, credential non-secret handling and schema are unchanged; no migration. Added tests/test_tm_ui_issue_tracker_forms.py static/server-rendered regression contracts. Implementation focused checks passed: py_compile; new UI tests 2 passed; test_tm_issue_tracker 28 passed; test_tm_template_lint 3 passed; git diff --check. External verification 2026-12-19 passed with no finalize-phase correction: py_compile of the changed Python test; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 623 passed in 490.74s with 477 warnings only, consisting of pre-existing deprecation/test-collection notices; SonarLint scanned 452 files with 0 diagnostics, 0 file errors and 0 gate findings across the 1 changed Python file. Caveats: visual alignment is markup/static-CSS contract-tested rather than browser-runner/pixel verified, and migration verification used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T59 | UI: storage destinations + Drumlin admin form sweep — redesign broken floating layouts AND narrow width to wide full-HD design-system grids | done | 3 | Done: swept all 15 Drumlin administration destinations onto wide content and shared form-layout-wide sectioned two-column grids. Storage destination/migration controls, copy/document/home/API settings, previously missed tracker synchronization settings, custom-field validation/visibility editors, repository and requirement-source connection editors, extension configuration and text-template editors now use grouped cards, aligned labels/help, full-width editors, checkbox grids and one sticky action row. Repeated edit forms open in full-width table rows rather than compressed action-cell panels; compact test/toggle/delete/enable forms remain documented row actions. Backend routes, field names, validation, permissions and schema are unchanged; no migration. Added tests/test_tm_ui_admin_form_sweep.py static/server-rendered inventory and regression contracts, plus CHANGELOG and D20 tracker updates. External verification 2026-12-19 passed on the final post-repair run: py_compile of the changed Python test; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 629 passed in 503.93s with 477 warnings only, consisting of pre-existing deprecation/test-collection notices; SonarLint scanned 453 files with 0 diagnostics, 0 file errors and 0 gate findings across the 1 changed Python file. Caveats: visual alignment/select clipping is markup/static-CSS contract-tested rather than browser-runner or pixel verified; migration verification used fresh SQLite rather than live PostgreSQL; self-service API-token, project object-management and binding forms remain outside this suite-administration sweep, and the separate project-settings width defect is owned by T65. No known functional gap in row scope. |
| T60 | UI: remove internal spec-requirement IDs (CF-01, VER-01…) from user-visible text, replace with plain-English explanations | done | 2 | Done: removed internal specification-requirement identifiers from rendered TM copy and user-facing runtime strings: administration/help text, validation/flash/error messages, report labels/exports, Home-widget/import/case-version/project-link wording and public OpenAPI operation summaries now explain behavior directly. Added static lint rejecting the specified ID family in TM templates and runtime Python strings while preserving internal comments/docs and legitimate examples such as SHA-256, TC-0001 and PROJ-123; OpenAPI and affected report/link/home/document/result surfaces have regression updates. No schema migration. External verification 2026-12-19 passed: py_compile of 13 changed Python files; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 631 passed in 492.02s with 477 warnings only, consisting of deprecation/test-collection notices; SonarLint scanned 453 files with 0 diagnostics, 0 file errors and 0 gate findings across the 13 changed Python files. Caveats: the new enforcement is static source/template lint rather than an exhaustive browser crawl of every role-specific render path; migration evidence used fresh SQLite rather than live PostgreSQL; IDs intentionally remain in docs, specifications and internal comments. No known functional gap in row scope. |
| T61 | UI: latest-executions tables — case titles link to the execution | done | 2 | Done: shared tm/_execution_link.html macro renders the object cell in both TM latest/recent execution tables — project-dashboard Latest executions and Drumlin-home Recent executions — as a keyboard-focusable design-system link to the existing execution view focused with exact plan/build/platform/case context. Deleted-case/version fallbacks are preserved, the title uses token accent/underline styling and the standard focus ring, and no schema migration is required. Added tests/test_tm_ui_execution_links.py plus CHANGELOG and D20 tracker updates. External verification 2026-12-19 passed with no finalize-phase code correction: py_compile of the changed Python regression test, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 634 passed in 501.97s with 477 warnings only consisting of pre-existing deprecation/test-collection notices, and SonarLint scanned 454 files with 0 diagnostics, 0 file errors and 0 gate findings across the 1 changed Python file. Caveats: interaction/visual output is server-rendered markup and static-CSS contract-tested rather than browser-runner or pixel verified, and migration-chain evidence used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T62 | UI: sidebar module label unreadable blue-on-dark + show selected project under the module section | done | 2 | Done: shared sidebar module labels now identify Arktos Drumlin/Firn while the workspace system is active and the legacy module-off Firn shell remains unbadged; label text/borders use contrast-checked sidebar theme tokens in explicit and system light/dark themes instead of accent blue. Drumlin project pages show the selected project name/code in the collapsible Current project group directly under the module badge, linking the project overview and preserving active-area current semantics without empty artifacts outside project context. Added tests/test_tm_ui_sidebar.py plus concise CHANGELOG and D20 tracker updates. No schema migration. External verification 2026-12-19 passed with no finalize-phase behavioral correction: py_compile of tests/test_tm_ui_sidebar.py; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 640 passed in 532.09s with 477 warnings only consisting of pre-existing deprecation/test-collection notices; SonarLint scanned 455 files with 0 diagnostics, 0 file errors and 0 gate findings across the 1 changed Python file. Caveats: visual contrast and layout are static CSS/server-rendered markup contract-tested rather than browser-runner or pixel verified; migration-chain evidence used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T63 | UI: About tab in Settings after Licence — current version + Arktos Cryosphere product story | done | 3 | Done: admin-only Settings About destination implemented immediately after Licence in the General settings hub. The wide page uses the shared IT-Space brand hero, reads version/build dynamically from bundled release metadata rather than hardcoding them, and renders the owner-supplied Arktos Cryosphere suite story plus the Arktos Drumlin/Firn product story in clear sections without internal requirement identifiers. testorchestrator/system/routes.py adds the admin-gated endpoint, templates/system/settings.html adds the ordered card/icon, templates/system/about.html is new, and tests/test_tm_ui_settings_about.py adds 5 regressions for card ordering, dynamic version, exact rendered copy, both workspace entry contexts and non-admin denial. CHANGELOG, the D20 tracker and the Admin Manual are updated. No schema migration. External verification 2026-12-19 passed after repair of the centralized-branding template lint failure: py_compile of the 2 changed Python files; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 645 passed in 519.64s with 477 warnings only, consisting of pre-existing deprecation/test-collection notices; SonarLint scanned 456 files with 0 diagnostics, 0 file errors and 0 gate findings across the 2 changed Python files. Caveats: layout/copy evidence is server-rendered markup and static regression contracts rather than browser-runner or pixel verification; migration evidence used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T64 | UI: sidebar navigation disappears in Settings — Home/Projects vanish until module re-clicked | done | 2 | Done: settings/administration navigation continuity implemented by treating /system and descendants as workspace-neutral shell pages that still render the access-aware continuity workspace primary navigation; workspace-owned /tm/settings pages continue using owning-workspace navigation. Drumlin/Firn settings hub, module settings and system administration regression tests now compare primary sidebar entries with each module home, and disabled/inaccessible remembered workspaces cannot be resurrected; legacy enabled-module expectations in tests/test_modules.py were updated. No schema migration. External verification 2026-12-19 passed with no finalize-phase code correction: py_compile of 4 changed Python files; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 648 passed in 517.08s with 479 warnings only, consisting of pre-existing deprecation/test-collection notices; SonarLint scanned 456 files with 0 diagnostics, 0 file errors and 0 findings in the 4-file changed-Python gate scope. Caveats: behavior/layout evidence is server-rendered markup/static regression coverage rather than browser-runner or pixel verification; migration-chain evidence used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T65 | UI: project settings page — misaligned area tiles + narrow width, match Firn wide layout | done | 2 | Done: project settings landing page redesigned on the wide workspace layout with grouped Areas and integrations and Administration sections; destinations and lifecycle actions are deliberate responsive four/three/two/one-column uniform card grids with concise descriptions, no-wrap full-HD labels, token-based light/dark styling and unchanged permission/feature gates. Read-only projects no longer offer the dead edit action; permanent deletion confirmation is preserved. Added tests/test_tm_ui_project_settings.py and updated existing navigation assertions. No schema migration. External verification 2026-12-19 passed: py_compile of 2 changed Python files; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 652 passed in 552.81s with 479 warnings only, consisting of pre-existing deprecation/test-collection notices; SonarLint scanned 457 files with 0 diagnostics, 0 file errors and 0 gate findings across the 2 changed Python files. Caveats: both themes are covered structurally through shared design tokens and static CSS/markup contracts, not browser-runner or pixel verification; migration evidence used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T66 | UI: specification tree drag-and-drop — cases between suites, suites re-parenting, create-suite button placement | done | 3 | Done: specification-tree drag-and-drop moves implemented. Single cases or checkbox-selected groups move between suites/root through a vanilla-JS HTML5 drag layer backed by POST endpoints; suites re-parent whole subtrees; server-side fixed-matrix spec.edit/read-only project checks, same-project target validation and authoritative self/descendant cycle rejection; no-op moves avoid duplicate audit noise while actual moves write plain-English tm.case.moved/tm.suite.moved entries. Case suite membership is case-level organizational metadata, so approved/locked/executed cases move without creating versions, workflow changes or execution-history changes. Tree rows/root expose drop feedback, failures render visibly, the page reloads after success, and keyboard users get Move test case/Move suite dialogs; Create suite plus the existing Actions menu sits beneath filter guidance. Added spec-tree-dnd.js, backend endpoints, design-token CSS and 9 focused backend/template regressions; User Manual updated. No schema migration. Implementation/repair feedback passed: py_compile, drag tests 9/9, specification regressions 13/13, audit 5/5, spec dashboard 6/6, template lint 5/5, actions-menu 5/5 and whitespace checks. External verification 2026-12-19 passed after the initial actions-menu ordering failure was repaired: py_compile of 3 changed Python files; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 661 passed in 566.79s with 481 warnings only/pre-existing deprecation and test-collection notices; SonarLint scanned 458 files with 0 diagnostics, 0 file errors and 0 findings in the 3-file changed-Python gate scope. Caveats: drag behavior evidence is server-rendered markup/static JS contract coverage rather than browser-runner or pixel verification; migration-chain evidence used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T67 | UI: search page too narrow + broken form grid — orphaned select, uneven widths, redesign to wide layout | done | 2 | Done: search page redesigned on the wide content canvas with three grouped sectioned-form criterion cards using responsive 4/3/2/1-column token-based grids; keyword input and Match any/all mode select are paired in one control row; concise aria-linked help sits under every control; saved filters use full-width metadata rows, a deliberate empty state and a responsive save-current-criteria form; results moved into a wide panel with a test-case type chip and empty state. Added tests/test_tm_ui_search.py covering layout, all criteria control names and repopulation, keyword pairing, saved-filter states, responsive/token CSS and light/dark contrast. CHANGELOG and the D20 tracker were updated. No schema migration. Implementation feedback passed py_compile, focused search-layout tests 7/7, existing advanced-search regressions 8/8 and template-conformance lint 5/5. External verification 2026-12-19 passed with no finalize-phase code correction: py_compile of tests/test_tm_ui_search.py; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 668 passed in 594.94s with 481 warnings only, consisting of pre-existing deprecation and test-collection notices; SonarLint scanned 459 files with 0 diagnostics, 0 file errors and 0 findings in the 1-file changed-Python gate scope. Caveats: both-theme evidence is server-rendered markup plus static design-token/contrast contracts rather than browser-runner or pixel verification; migration-chain evidence used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T68 | UI: sidebar Home/Projects menu entries switch or move when entering a project — navigation must be stable | done | 2 | Done: Drumlin primary sidebar entries now render first in fixed content, order and leading position across module, project and settings contexts; the Current project group sits below them in a token-separated project area while preserving project overview/active-area links and clean non-project pages. Added regression contracts for the module home, every primary module destination, project overview/Requirements/Test Plans/Test Cases/Settings pages, settings hub and Drumlin module settings; User Manual navigation wording updated. No schema migration. Implementation feedback: py_compile passed; tests/test_tm_ui_sidebar.py 8 passed; tests/test_tm_workspace_context.py 5 passed; tests/test_tm_template_lint.py 5 passed; git diff --check passed. External verification 2026-12-19 passed with no finalize-phase code correction: py_compile of tests/test_tm_ui_sidebar.py; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 670 passed in 549.12s with 481 warnings only/pre-existing deprecation and test-collection notices; SonarLint scanned 459 files with 0 diagnostics, 0 file errors and 0 findings in the 1-file changed-Python gate scope. Caveats: navigation evidence is server-rendered markup/static-CSS contract coverage rather than browser-runner or pixel verification; migration-chain evidence used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T69 | UI: selected project name missing under module name in sidebar header — T62 requirement not actually satisfied | done | 2 | Done: shared sidebar header now renders a permission-checked current-project context directly beneath the active module name on Drumlin and Firn project-scoped pages, linked to the project overview; Drumlin includes the project code, Firn object/execution pages resolve the owning project, module-level and legacy module-off Firn pages render no empty artifact, and the Current project navigation group/stable primary entries remain unchanged. Added token-based styling/focus treatment and 12 sidebar regressions covering every primary Drumlin project tab, project settings, manual execution, Firn project/execution context, absence outside project context, token use and explicit light/dark contrast. CHANGELOG, the implementation tracker and User Manual are updated. No schema migration. External verification 2026-12-19 passed with no finalize-phase code correction: py_compile of 3 changed Python files; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 674 passed in 559.04s with 495 warnings only/pre-existing deprecation and test-collection notices; SonarLint scanned 459 files with 0 diagnostics, 0 file errors and 0 findings in the 3-file changed-Python gate scope. Caveats: both-theme evidence is server-rendered markup/static-CSS contrast contracts rather than browser-runner or pixel verification; migration-chain evidence used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T70 | UI+feature: requirement specification form alignment + rich-formattable scope description + new Acceptance Criteria field | done | 3 | Done: requirement-specification, requirement and external requirement-source authoring/binding forms were realigned to sectioned full-width layouts; the shared vendored offline framework-agnostic Tiptap 3.35.2 Markdown editor provides deliberate formatting, lists, links, pipe tables, attachment images and compact toolbar template insertion with ordinary-textarea no-JS and server-preview degraded-editor fallbacks, while strict server Markdown rendering/sanitisation remains authoritative and now handles tables, escapes and entities. Additive migration e5f7a9b1c3d7 adds optional specification-level acceptance_criteria after model review confirmed specifications are unversioned containers and immutable versions belong to individual requirements; the field is rendered, exposed in REST, included in baselines/comparison and copy filtering, copied/XML-exchanged with attachment-reference remapping, documented in user/API/Tiptap docs, and shown in requirement-version comparison only as explicitly current specification context. The initial external Sonar critical cognitive-complexity finding in rich_text.py was repaired by decomposing table parsing. Focused feedback passed py_compile, JavaScript syntax checks, 11 requirement-spec rich-text tests, 7 rich-text tests, 10 XML tests, 7 REST tests, 13 cross-project copy tests and 7 baseline tests. Final external verification 2026-12-19 passed: py_compile of 18 changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 685 passed in 554.91s with 495 warnings only/pre-existing deprecation and test-collection notices, and SonarLint scanned 460 files with 0 diagnostics, 0 file errors and 0 findings in the 18-file changed-Python gate scope. Finalize changed only documentation/tracking state. Caveats: browser editing behavior is server-rendered/static contract evidence rather than browser-runner or pixel verification; migration evidence is fresh SQLite rather than live PostgreSQL; specification acceptance text is searchable in the copy browser where scope text was already searchable, while requirement-tree filtering remains title/identifier/group based. No known functional gap in row scope. |
| T71 | UI: test environment inventory page redesign — notes field breaks layout, modern section, notes viewing | done | 3 | Done: inventory list redesigned as a wide fixed-column design-system table with active/inactive state badges, constrained sortable columns, concise notes previews, permission-filtered execution-reference counts and a deliberate empty state; create/edit moved to dedicated three-card sectioned forms with inline validation and preserved input. New permission-checked detail pages render complete plain-text notes escaped with line breaks preserved plus newest-first execution-reference history (result, test case, plan, build, executor and time) filtered through selected-plan visibility. Direct detail-page edit/deactivate/reactivate/delete actions preserve the referenced-item deletion block, inactive execution-selection exclusion, fixed role matrix, read-only project behavior and legacy list-endpoint CRUD compatibility. Project breadcrumbs, User Manual, changelog and tracker are updated. No schema migration. Implementation feedback passed py_compile, tests/test_tm_ui_inventory.py 8 passed, tests/test_tm_delta_inventory.py 7 passed, tests/test_tm_template_lint.py 5 passed, tests/test_tm_ui_sidebar.py 12 passed, tests/test_tm_ui_spec_dashboard.py 6 passed and git diff --check. The first external verification exposed one critical Sonar python:S1192 duplicate detail-endpoint literal; repair centralized INVENTORY_DETAIL_ENDPOINT. Final external verification 2026-12-19 passed: py_compile of 3 changed Python files; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 693 passed in 568.46s with 499 warnings only, consisting of pre-existing deprecation and test-collection notices; SonarLint scanned 461 files with 0 diagnostics, 0 file errors and 0 findings in the 3-file changed-Python gate scope. Finalize changed only documentation/tracking state. Caveats: layout/theme evidence is server-rendered markup and static token-contrast contracts rather than browser-runner or pixel verification; migration-chain evidence used fresh SQLite rather than live PostgreSQL; inventory notes remain plain text rather than Markdown/rich text because that is the existing field contract. No known functional gap in row scope. |
| T72 | UX: issue tracker mapping page broken empty state — no connections selectable, no guidance where to create them | done | 2 | Done: integration binding empty states implemented. Issue tracker mapping hides the dead required form when zero or only inactive reusable connections exist, distinguishes those states, updates adapter-capability wording, shows administration links only to users with connections.define and gives other project managers ask-an-administrator guidance; active-connection project binding is covered end to end. Requirement-source creation now offers active connections only with explicit zero/inactive guidance while existing inactive bound connections remain visible for edit continuity. Repository binding distinguishes zero, inactive-only and all-active-bound states. XML exchange was audited as canonical/profile-independent rather than globally connection-dependent. Added tests/test_tm_ui_integration_empty_states.py plus CHANGELOG, implementation tracker and User Manual updates. No schema migration. Implementation feedback passed py_compile, 6 focused integration-empty-state tests, 2 issue-tracker form tests, 28 issue-tracker regressions, 14 requirement-source tests, 13 repository-link tests, 10 XML-exchange tests, 6 administration-form sweep tests, 5 template-conformance tests and git diff --check. Final external verification 2026-12-19 passed: py_compile of 4 changed Python files; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 699 passed in 557.56s with 499 warnings only, consisting of pre-existing deprecation and test-collection notices; SonarLint scanned 462 files with 0 diagnostics, 0 file errors and 0 findings in the 4-file changed-Python gate scope. Finalize changed only documentation/tracking state. Caveats: evidence is server-rendered markup contract coverage rather than browser-runner or pixel verification; migration-chain evidence used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T73 | UI: edit/new project form redesign — broken floating grid, clipped selects, scattered fields | done | 3 | Done: shared new/edit project form redesigned as wide sectioned Identity, Description, Scheduling, Integration and Project options cards with full-width Markdown description/preview, deliberate non-clipping visibility and integration control widths, concise help, aligned checkbox grids, sticky actions and accessible invalid-field styling. Validation now rerenders with HTTP 400, a summary and field-level errors while preserving submitted scalar/checkbox state; create/edit round-trips cover all visible fields. Creation now applies the tester-assignment-only option that was previously discarded. Lifecycle administration actions were audited as structured cards. No schema migration. Implementation feedback passed py_compile, 8 focused project-form tests, 11 project regressions, 6 project-option tests, 4 project-settings tests, 28 issue-tracker regressions, 5 template-conformance tests and git diff --check. The first external Sonar scan exposed four major composite-assertion findings in the new test file; they were split before the successful rerun. Final external verification 2026-12-19 passed py_compile of 2 changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 707 passed in 629.48s with 499 warnings only from pre-existing deprecation/test-collection notices, and SonarLint scanned 463 files with 0 file errors, 0 Major-or-higher findings and one allowed minor/low python:S7519 suggestion in the changed routes.py gate scope. During finalize, that flagged comprehension was replaced with dict.fromkeys as a no-behavior-change static cleanup, and one narrow type-normalization correction keeps the selected issue-tracker connection selected after validation rerendering; py_compile plus tests/test_tm_ui_project_form.py passed 8 tests in 5.52s afterward. Caveats: layout/theme evidence is server-rendered markup plus static contrast contracts rather than browser-runner or pixel verification; migration-chain evidence used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T74 | FIX: search verification — keyword search blind to legacy rows, dead TMCaseKeyword table still writable, end-to-end audit | done | 2 | Done: migration c77b92fbb6f1 copies valid remaining legacy case-level keyword rows onto each owning case current version, deduplicates existing version assignments and drops tm_case_keywords; the runtime model plus delete/merge cleanup references are removed, leaving exactly one version-scoped keyword persistence path. End-to-end search audit coverage in tests/test_tm_search_end_to_end.py exercises every rendered criterion with positive and negative rows, including quick search, identifier, exact current version, all supported content-text locations, status, importance, execution type, owner, keyword any/all and unknown names, requirement, relation type, custom-field name/value or value-only filtering and copy origin, plus a complete saved-filter round-trip into form controls and current results. The audit found and fixed one real defect: cf_field without cf_value no longer counts as an active yet unfiltered criterion or a saveable dead filter. Version-scoped keyword regressions prove version-1-only invisibility, all-version visibility and any/all semantics; the pre-upgrade migration proof reconstructs the historical table shape explicitly. User Manual and changelog now state complete search semantics including relations, current-version keyword matching and the custom-field value requirement. Implementation feedback passed py_compile, tests/test_tm_search_end_to_end.py 46 passed, tests/test_tm_keywords.py 16 passed, tests/test_tm_search_criteria.py 8 passed, tests/test_tm_ui_search.py 7 passed and git diff --check. External verification 2026-12-19 passed with no post-verification code correction: py_compile of 7 changed Python files; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 753 passed in 604.04s with 499 warnings only, consisting of pre-existing deprecation/test-collection notices; SonarLint scanned 464 files with 0 diagnostics, 0 file errors and 0 findings in the 7-file changed-Python gate scope. Finalize changed only documentation/tracking state. Caveats: because the retired table carried no provenance, upgrade cannot distinguish post-upgrade stragglers from pre-upgrade rows deliberately removed from every version after the original conversion, so all valid remaining rows are copied to current versions as required; downgrade reconstructs case-level rows from current-version assignments rather than exact dropped historical contents; migration-chain evidence used fresh SQLite rather than live PostgreSQL; browser behavior is Flask-test-client/server-rendered markup evidence rather than a live browser runner. Seed or demo rows written in the pre-T33 shape become visible only after upgrade migration copies them to the current version, not retroactively before upgrade. No known functional gap in row scope. |
| T75 | UI+feature: test case creation/edit form redesign — side-by-side steps with rich editor (links, images, formatting) | done | 5 | Done: test-case create/edit redesigned as a wide grouped sectioned form with shared vendored offline Tiptap rich editing for summary/objective, preconditions, postconditions and every step; portable Markdown storage and server-side sanitised rendering remain authoritative, with plain textarea fallback without JavaScript. Step action/expected-result editors are side by side, add/remove/reorder/duplicate controls are deferred JavaScript only, and bulk paste is a non-overlapping collapsible panel. Validation now returns 400 while preserving submitted scalar, narrative, step and bulk input. Draft step rewrites preserve row identity/attachment ownership; locked-version copies duplicate step attachments and remap embedded references, with the final repair preventing blank inserted identity-aware rows from stealing later explicit-id step attachments. No schema migration. Implementation feedback passed py_compile, tests/test_tm_ui_case_form.py 11 passed and git diff --check. Final external verification 2026-12-19 passed: py_compile of 2 changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 764 passed in 637.26s with 507 warnings only from pre-existing deprecation/test-collection notices, and SonarLint scanned 465 files with 0 diagnostics, 0 file errors and 0 findings in the 2-file changed-Python gate scope. Finalize changed only documentation/tracking state. Caveats: browser/pixel behavior and real Tiptap interaction were not exercised by a live browser runner; both-theme/responsive evidence is server markup plus static design-system token inspection; migration-chain evidence used fresh SQLite rather than live PostgreSQL; if a source attachment object is already unreadable/not stored, copying cannot fabricate a duplicate and the copied text keeps the immutable original reference. No known functional gap in row scope. |
| T76 | UI: migrate execution actual-result editing to the shared Tiptap rich editor — one editor system product-wide | done | 3 | Done: execution actual results migrated to the shared vendored Tiptap editor while canonical portable Markdown storage and server-side sanitised rendering remain unchanged, so no schema or content migration is needed. Editor image insertion queues files in the matching step-evidence input through temporary percent-encoded upload references and canonicalizes only successfully attached same-step images to attachment ids; rejected, unresolved or cross-object references stay inert. Multi-file evidence behavior is preserved and last-result CSV now carries per-step status plus actual-result Markdown. The audit migrated project, specification quick-case and suite, plan, build, milestone and reusable-template rich authoring surfaces, with plain-text or structured exclusions documented. Removed the passive preview UI, preview object attributes, preview CSS and preview-only endpoint; degraded JavaScript uses the honest plain textarea/template fallback rather than a second editor. The verification syntax gate now ignores deleted Python files. Implementation feedback passed py_compile plus focused single-file runs: tests/test_tm_ui_execution_rich_text.py 5, tests/test_tm_execution.py 11, tests/test_tm_rich_text.py 7, tests/test_tm_ui_execution.py 14, tests/test_tm_ui_case_form.py 11, tests/test_tm_ui_project_form.py 8, tests/test_tm_ui_plan_form.py 3, tests/test_tm_text_templates.py 5 and tests/test_tm_specification.py 13. Initial external Sonar verification found a backtracking-regex and cognitive-complexity defect; repair replaced the matching with bounded hand-written parsing and decomposed CSV writing. Final external verification 2026-12-19 passed: py_compile of 11 changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 769 passed in 557.84s with 517 warnings only from pre-existing deprecation/test-collection notices, and SonarLint scanned 465 files with 0 diagnostics, 0 file errors and 0 findings in the 11-file changed-Python gate scope. Finalize changed only documentation/tracking state. Caveats: browser/pixel behavior and real Tiptap interaction were not exercised by a live browser runner, and automatic evidence-input population depends on browser DataTransfer support with an explicit manual-file-selection fallback alert; migration-chain evidence used fresh SQLite rather than live PostgreSQL; unmatched temporary upload references intentionally remain inert rather than guessing targets, so rejected files must be reselected or embedded through the permission-checked attachment reference after upload. No known functional gap in row scope. |
| T77 | UI: projects list page redesign — narrow bare table, not modern; wide layout with richer project presentation | done | 2 | Done: projects list redesigned as a wide server-rendered directory with exactly one top quick-search field matching project name or short code, lifecycle filtering, an integrated Include archived checkbox, sortable columns, 50-per-page server-side pagination and filter-preserving links. The deliberately selected enriched fixed-column table uses design-system lifecycle/visibility badges and constant-query batched SQL aggregates for member, case, requirement, visible active-plan and latest-execution facts; selected-plan restrictions are honored for restricted members, private projects remain filtered SQL-side, wildcard-like search input is literal, archived rows stay hidden unless included, invalid inputs normalize, and empty states distinguish empty visibility, archived-only content and no filter matches while keeping New project prominent. Added token-based responsive light/dark styling, regression coverage, User Manual and changelog documentation. No schema migration. Implementation feedback passed py_compile, tests/test_tm_ui_projects.py 10 passed, tests/test_tm_projects.py 11 passed, tests/test_tm_template_lint.py 5 passed, tests/test_tm_ui_sidebar.py 12 passed, focused Jinja parse and git diff --check. External verification 2026-12-20 passed: py_compile of the two changed Python files; TM Jinja parse; fresh-SQLite alembic migration chain; memory-capped TM/module/workspace regression core 779 passed in 555.42s with 526 warnings only from pre-existing deprecation/test-collection notices; SonarLint scanned 466 files with 0 file errors, 0 Major-or-higher findings and three allowed minor/low python:S7500 comprehension suggestions in routes.py. During finalize those comprehensions were replaced with equivalent dict(rows) construction as a no-behavior-change static cleanup; py_compile plus tests/test_tm_ui_projects.py passed 10 tests in 6.04s afterward. Heavyweight suite and scan were not rerun for that stylistic cleanup. Caveats: layout and both-theme evidence is server-rendered markup plus static token inspection rather than browser-runner/pixel verification; migration-chain evidence used fresh SQLite rather than live PostgreSQL. No known functional gap in row scope. |
| T78 | GX: audit record foundation — rich schema, event catalogue, identity table, mandatory reasons, atomic concurrent-safe writes | done | 12 | Done: additive migration a81f3c5d7e92 plus structured audit foundation implemented transaction-allocated gap-free sequence numbers, fixed catalogue codes, stable actor ids with separate identity snapshots, object/project/outcome/source/request/session/token correlation, mandatory non-reducible reasons with administrator additions, secret redaction, untruncated detail and hash-linked oversize values, read-only rows, legacy pre-chain marking and T79 hash columns. Caller-owned audit transactions and ORM change correlation now cover ordinary mutations, deletes, compare-and-set transitions and composite bookkeeping; audit-write failure rolls back, refuses the action and raises the alarm condition. Browser and REST/OpenAPI parity cover audit reads/detail, catalogue, reason policies and lawful-erasure pseudonymisation. Legacy automation API and ingestion rows record token id plus the stable owning individual when the token has one, without misattributing ownerless api actors. External heavyweight verification passed 2026-12-20T08:02:24+01:00 before the finalize parity additions: py_compile of 127 changed Python files, Jinja parse, fresh-SQLite migration chain, TM/module/workspace regression core 826 passed in 597.22s, SonarLint 469 files with 0 diagnostics/file errors/gate findings. Post-change focused verification passed py_compile plus memory-capped tests/test_tm_audit_foundation.py + tests/test_api_ci.py + tests/test_ingest_api.py 88 passed in 44.15s and tests/test_tm_api.py 7 passed in 5.08s. Heavyweight suite, migration chain and Sonar were not rerun after the localized finalize additions. Caveats: threaded-SQLite rather than live-PostgreSQL concurrency evidence, fresh-SQLite migration evidence, T79 chain/T82 alarm boundaries, filesystem running-copy cancellation coordination, and documented separate XML-import/backup terminal bookkeeping. |
| T79 | GX: integrity chain — SHA-256 hash chain, seals with external anchoring, database barriers, verification engine | done | 4 | Done: audit integrity chain, seals, database barriers and verification implemented. Migration b92d4e6f8a10 creates immutable audit_seals/audit_integrity_runs tables, SQLite/PostgreSQL mutation-rejecting triggers and the documented chain-start record sealing the pre-chain legacy range; new records are SHA-256 chained over canonical stable-id/event content plus the previous hash. Daily/on-demand seals persist in DB and the permitted administrator-configured separate JSON-lines file anchor, with unconfigured anchoring honestly shown on health. Verification runs daily/on demand/after restore/upgrade without blocking users, reports verified or exact first-failing sequence+nature and raises a critical operational-log alarm; restore continuation, clock-never-backwards anomaly events, export file hashes/integrity state, browser administration and administrator REST/OpenAPI parity are implemented. External verification 2026-12-20 passed: py_compile of changed Python files, Jinja parse, fresh-SQLite alembic migration chain, TM/module/workspace regression core 839 passed in 603.72s (545 warnings only), and SonarLint scanned 471 files with 0 diagnostics, 0 file errors and 0 findings in the 13-file changed-Python gate scope. Finalize added only administrator/REST API documentation and tracking state after that verification; no post-verification code change. Caveats: concurrency evidence is threaded SQLite and migration evidence fresh SQLite rather than live PostgreSQL; object-locking/immutable retention of the file anchor is a deployment control and object-storage/external-receiver integrations are not claimed; PostgreSQL triggers plus nominal PUBLIC revocation exist, but actual application-role privilege separation is customer-role dependent and not live-verified; the migration intentionally reuses runtime canonicalization helpers for format consistency. No further in-scope functional gap is known beyond these evidence/deployment caveats. |
| T80 | GX: time handling — UTC discipline, local-time display with zone, clock drift monitoring | done | 4 | Done: UTC/server-clock discipline, dual timestamp presentation and configurable NTP drift monitoring finalized. External verification passed 2026-12-20T13:07:27+01:00 after the final repair round: py_compile of 25 changed Python files, Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 853 passed in 784.65s (55 warnings only), and SonarLint scanned 473 files with 0 diagnostics, 0 file errors and 0 findings in the 25-file changed-Python gate scope. Implementation added migration c03d4e5f6a71/time_drift_checks, protected server-assigned recorded_at while preserving source executed_at evidence, dual local-zone-plus-UTC rendering across shared screens and printouts, local/UTC/zone export fields, requester-zone capture for background documents, audited source/threshold settings, worker and on-demand checks, persisted source errors/signed drift, transition-only critical operational-log entry on over-threshold drift, and administrator REST/OpenAPI parity. Caveats: periodic checks depend on the worker; plaintext NTP is the specified configurable source and is not authenticated; NTP network evidence uses controlled/mocked exchanges rather than a live external clock service; display-sweep evidence is automated template/export inspection rather than a manual browser pass; acknowledgement/banner alarm lifecycle remains T82 scope; migration evidence is fresh SQLite rather than live PostgreSQL; canonical XML/machine exchange intentionally preserves source evidence timestamps while server ingestion time remains authoritative. No known in-scope functional gap. |
| T81 | GX: operational-log chain-start bootstrap — documented chain_started starting records for every chained category in all scenarios (fresh install, post-upgrade no-legacy, category-first-entry), migration backfill for ZERO-link chain heads | done | 14 | Finalized operational-log chain-start bootstrap and preserved the verified enrichment, retention, archive, legal-hold, store-and-forward and REST slice. d14e5f6a7b82 bootstraps documented operational.chain_started heads for all security categories even without legacy rows and for ordinary categories with pre-chain critical rows; runtime first chained entries atomically insert and publish the scoped head before linking the entry; c81d0e1f2a3b preserves pre-fix content and sequence numbers while inserting documented zero-link repair heads, relinking contiguous defective hash metadata and backfilling missing security starts; _apply_chain_hash fails closed without a documented head or verified archive boundary. External verification 2026-12-21T08:51:31+01:00 passed: py_compile of 24 changed Python files, Jinja parse, fresh-SQLite migration chain, 873 regression tests in 609.34s with 68 warnings, and SonarLint scan of 477 files with 0 file errors, 0 Major-or-higher findings and 8 unbaselined Minor/Low findings in changed-Python scope. After verification finalize changed only outcome-vocabulary/release documentation and status/notes; logschema py_compile was rechecked. Caveats: T87 owns verifier rejection/reconstruction hardening and T88 the final acceptance/docs sweep; migration evidence is fresh SQLite not live PostgreSQL; worker scheduling, output and retention evidence is direct test-level rather than long-running deployment; filesystem anchors/archives only; section-9 non-administrator permission proof and 5-million-row performance evidence remain final acceptance scope. |
| T87 | GX: operational-log chain verification hardening — require documented chain-start records, reject ordinary ZERO-link heads, legacy-evidence reconstruction for unchained rows, tamper/deletion detection tests | done | 4 | Done: operational-log verification hardening finalized. The verifier reconstructs verified-archive plus live evidence, requires a documented operational.chain_started head for every chained category and scans the four fixed security chains even when no live/archive rows remain, so empty evidence or complete direct deletion of a security category fails closed. Ordinary ZERO-link heads are missing-record failures; legacy reconstruction is structural (neither sequence nor chain-hash metadata), sequence-bearing pre-head evidence and unsequenced hash fragments fail, and live/archived pre-chain rows are recounted and rehashed against the start record. Archive-first continuity, seals and external anchors remain supported. Focused implementation feedback passed py_compile, memory-capped tests/test_tm_operational_log_gx.py 29 passed and tests/test_tm_audit_integrity.py 11 passed. External verification 2026-12-21T10:51:11+01:00 passed: py_compile of the 2 changed Python files, Jinja parse, fresh-SQLite alembic migration chain, memory-capped regression core 882 passed in 615.08s with 68 warnings only from pre-existing deprecation and test-collection notices, and SonarLint scanned 477 files with 0 file errors and 0 findings in the 2 changed Python files; the scan-wide gate reported 8 gate-passing unbaselined Minor/Low findings in other pre-existing files and no Major-or-higher findings. Finalize changed only documentation/tracking state. Caveats: migration evidence is fresh SQLite rather than live PostgreSQL; direct-database tamper evidence is SQLite/test-level; as documented by GX-INT-04, complete destruction of a dynamically created ordinary-category chain before any independent seal/archive evidence exists, or forged wholesale replacement of both chain and seal evidence, cannot be distinguished without external anchoring, though fixed security-category disappearance itself now fails closed. No known in-scope functional gap. |
| T88 | GX: operational-log acceptance closeout — regression sweep of enrichment/retention/archive/legal-hold/store-and-forward/REST against final chain design, docs honesty pass | done | 2 | Done: operational-log acceptance closeout finalized. Added focused final regression coverage proving the complete final-chain operational-log slice: fresh and upgrade retention seeds/review floors, legal hold, verified archive-before-removal and open JSONL archive/manifest/checksum content, archive-aware chain continuation, sequence-carrying store-and-forward retry, administrator-only reads and non-administrator refusal, POST/PUT parity, OpenAPI paths and schemas, shared catalogue severity alignment and refusal of unknown event codes, plus documentation-honesty assertions. Corrected the one discovered parity defect by sharing deterministic operational event_id generation (op-sequence or op-legacy-id) across REST serialization, archive rows and structured output, and documented that field in OpenAPI/TM_REST_API. Updated external-logging, administrator and user documentation for documented operational.chain_started heads, structural legacy reconstruction, ordinary zero-head rejection, archive-aware verification, external-anchoring and ordinary-category total-destruction residual limits; removed stale row-count/simple project-retention behavior copy while retaining honest legacy migration wording. Consolidated the operational-log changelog into concise user-facing entries. Implementation feedback passed py_compile, memory-capped tests/test_tm_operational_log_acceptance.py 6 passed and memory-capped tests/test_tm_operational_log_gx.py 29 passed. External verification passed 2026-12-21T11:46:50+01:00: py_compile of 7 changed Python files, Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 888 passed in 689.63s with 88 warnings limited to existing deprecation/test-collection categories, and SonarLint scanned 478 files with 0 file errors, 0 Major-or-higher findings and 8 gate-passing unbaselined Minor/Low findings (7 redundant-exception suggestions, 1 empty-except suggestion). Finalize changed only tracking/status/worklog state after verification. Caveats: migration evidence is fresh SQLite rather than live PostgreSQL; structured-output evidence uses controlled sink failure rather than a long-running collector deployment; archive/direct-database evidence is test-level; section-9 non-administrator verification/export permission-matrix proof and 5-million-row migration/performance evidence remain T86 final-acceptance scope; documented external-anchor wholesale-replacement and ordinary-category total-destruction limits remain deliberate residual boundaries. No known in-scope functional gap. |
| T82 | GX: alarms — condition detection, health page + admin banner, audited acknowledgement with re-raise | done | 4 | Done: installation alarm centre finalized. Additive migration a92c4d6e8f10 creates current alarm state while immutable audit, operational-log, seal, archive and time-check rows remain evidence. Evidence-backed detectors plus the direct fail-closed audit-write hook cover all ten specified conditions; worker, health-page and explicit browser/REST evaluation share the evaluator. Administrators see health-page state plus a product-wide banner; every raise writes a critical operational-log entry, with audit-write failure retaining the required critical config category, and explicit alarm-subscribed endpoints receive durable system.alarm webhook posts without email or any new outbound channel. Acknowledgement requires a comment, writes the audit record atomically, re-raises persistent conditions after the configurable period and resolves covered episodic occurrences until later evidence. Browser and administrator REST/OpenAPI parity cover listing/filtering, acknowledgement, settings and evaluate-now. Initial external verification exposed the missing audit-write config category and a later pass exposed static-analysis defects; both were repaired without weakening behavior. Final external verification 2026-12-21T13:37:57+01:00 passed: py_compile of 14 changed Python files, Jinja parse, fresh-SQLite alembic migration chain, memory-capped regression core 896 passed in 734.14s with 88 warnings limited to existing deprecation/test-collection categories, and SonarLint scanned 480 files with 0 file errors, 0 Major-or-higher findings and 9 gate-passing unbaselined Minor/Low findings. After that verification finalize made one small OpenAPI-contract correction separating AlarmSettings read/write schemas and using valid OpenAPI 3.0.3 boolean exclusive bounds; py_compile plus memory-capped tests/test_tm_alarms.py passed 8 tests in 5.61s, while heavyweight migration/regression/Sonar gates were not rerun for this localized schema correction. Caveats: migration evidence is fresh SQLite rather than live PostgreSQL; periodic detection depends on the worker although health/REST evaluation is on demand; the unreviewed-age detector treats audit entries as unreviewed until T84 supplies review coverage; webhook delivery requires the explicit alarm token and project scope intentionally does not apply to installation alarms; storage fullness probes instance/database storage plus the configured archive destination rather than customer collector disks. No known in-scope functional gap. |
| T83 | GX: electronic signatures — fresh re-authentication, bound signature records, per-action project options, printout display | done | 8 | Done: electronic signatures finalized. Additive migration b03c4d5e6f71 creates immutable signature evidence and eight off-by-default per-action project options with SQLite/PostgreSQL update-delete barriers. The shared signing service binds fixed meanings, exact object/version coordinates and canonical content hashes atomically with protected mutations; local and LDAP users re-enter current secrets, browser OIDC uses max_age=0 plus prompt=login with fresh auth_time proof, SAML uses ForceAuthn with a fresh authentication instant, and missing or stale proof is explained and refused unsigned. Browser and REST/OpenAPI enforcement covers case and requirement approval, plan activation/completion, build closure, manual and automatic baseline creation, result recording/correction, XML result-import confirmation and interactive automated-result publication; unattended automatic projection fails closed. Failed ceremonies carry target object context, are audited and count toward lockout. Signed case/requirement versions stay bound to evidence, signed plan/build non-lifecycle content and deletion paths are locked, signed results cannot be edited or deleted, and corrections or changed automated republications create audited successor rows while originals remain visible. Evidence appears on records, object/version/execution histories, printouts, reports, CSV/XML exports and REST responses; XML import never copies signatures. Finalize added user/administrator manual sections, clarified release-note history wording and added controlled OIDC/SAML signing-flow regression coverage, with no product-code change after external verification; memory-capped tests/test_sso_signing.py passed 5 tests in 4.58s and py_compile passed. External verification passed 2026-12-21T21:57:33+01:00: py_compile of 39 changed Python files, Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 908 passed in 792.58s with 89 warnings limited to pre-existing deprecation/test-collection categories, and SonarLint scanned 483 files with 0 file errors, 0 Major-or-higher findings and 9 gate-passing unbaselined Minor/Low findings (python:S5713=8, python:S2737=1). Caveats: migration evidence is fresh SQLite rather than live PostgreSQL; no live OIDC/SAML provider acceptance test was run in this row, so forced-fresh provider interoperability remains controlled-fixture evidence; bearer-only OIDC/SAML API clients intentionally cannot sign without browser proof; the dedicated unified audit-history tab remains T84 scope while this row supplies current object/execution history displays and object-referenced signing audit events for it. No known in-scope functional gap. |
| T84 | GX: audit review — scoped reviews, exceptions register, coverage tracking, record history tabs, fast audit search, exports | done | 4 | Done: GX-REV audit review finalized. audit_review.py plus browser routes and REST/OpenAPI parity implement scoped reviews over date ranges with optional project/plan/build/event-category narrowing and configurable critical-event groups; atomic coverage linkage; self-review exclusion that leaves reviewer-generated entries for another reviewer; signed completion with meaning Reviewed over a canonical signed-event-id/exception payload; immutable completed reviews and three-valued results. The exceptions register has mandatory comments, ownership, signed and audited resolution; coverage pages list unreviewed date/project scopes and oldest age feeding the configurable 35-day-default alarm; review settings store procedure reference, alarm age and critical filters with mandatory audited reason. Plan/build screens show unreviewed counts and an off-by-default project option gates build closure on completed review coverage. Case, requirement, plan, build and result detail pages link to project-member-visible history views covering object plus child/attachment/link id families with filters and stable ordering. Audit search sorts/filters actor, event, object, project, outcome, source, request id and date on composite indexes. Audit exports support CSV, single-document JSON and human-readable PDF through the bounded inline/background export mechanism with metadata and integrity state; the PDF carries system/product/version/filter/generator/time/integrity header content and a canonical SHA-256 file-hash footer. Migration c04d5e6f7a82 is additive and single-head from b03c4d5e6f71, creating immutable review/entry/exception tables with SQLite/PostgreSQL triggers, the project option, export format and composite indexes. External verification passed 2026-12-22T00:16:47+01:00 before the finalize corrections: py_compile of 18 changed Python files, Jinja parse, fresh-SQLite migration chain, memory-capped TM/module/workspace regression core 915 passed in 742.74s with 89 warnings limited to existing deprecation/test-collection categories, and SonarLint scanned 487 files with 0 file errors, 0 Major-or-higher findings and 12 gate-passing Minor/Low findings in the 18-file changed-Python gate scope. Finalize semantic review corrected three real defects: deterministic uncompressed fixed-width PDF digest rendering now makes the printed hash reproducible by zero-filling the fixed-width digest in the file bytes; export-job status/download pages now enforce audit/log-export capability plus non-administrator ownership with 403 for unauthorized users; and export metadata/PDF headers now use the host system name, stable instance identity and Arktos Cryosphere display branding rather than retired hard-coded TestOrchestrator presentation. Focused post-correction evidence: tests/test_tm_audit_review.py 8 passed in 7.51s, tests/test_log_exports.py 34 passed in 22.60s, and tests/test_tm_product_rename.py plus tests/test_tm_audit_plain_english.py 7 passed in 4.70s; final py_compile of the migration, audit-review service/routes, log export, main/system/API route modules and focused test file passed, as did git diff --check and an exact manual/catalogue consistency script. Heavyweight migration, full regression and Sonar gates were not rerun after those localized corrections. Finalize also completed TM_REST_API.md and user/admin manual documentation, fixed changelog wording for JSON-document export and actual exception behavior, and completed the fixed audit catalogue table. Caveats: migration evidence is fresh SQLite rather than live PostgreSQL; 5-second-on-5-million-row search measurement remains T86 final-acceptance scope rather than evidence here; PDF/JSON rendering evidence is focused tests rather than browser/pixel inspection; broader section-9 operational-log export and integrity permission-matrix proof remains T86 scope. No known in-scope functional gap. |
| T85 | GX: validation support — validation pack, ALCOA+ mapping, system information page, install verification, configuration baseline, periodic review report | done | 6 | Done: GX validation support finalized. Additive migration e05f6a7b8c94 creates protected validation installation-check, configuration-baseline/comparison, periodic-review and restore-evidence tables; restore facts are immutable while only the automatic pending-to-terminal verification state may complete. Admin-only System > Validation pages and REST/OpenAPI parity expose system information, manifest checksum verification with audited immutable pass/fail evidence, secret-free configuration baseline export/comparison listing every scalar difference, printable once-signable periodic reviews, restore reports and the validation-pack index/download. The pack ships intended use, specifications, risk assessment, operational verification for every GX requirement, traceability, release-impact classification, known issues, third-party inventory, supplier statement, ALCOA+ mapping, changelog, generated event catalogue and exact automated-test traceability. install_payload.py is the shared installer contract; Linux source/frozen installers copy the complete manifest-covered payload and build_bundle hard-gates archive/payload divergence while emitting the per-file SHA-256 installation manifest. Final semantic review corrected the generated catalogue severity/log columns, merged operational-log integrity runs into periodic evidence, removed the silent 500-event cap, classified legacy pre-chain audit rows through the fixed canonical mapping for periodic-report selection without rewriting immutable evidence (using candidate SQL filters rather than loading the whole audit period), exposed the correct password/directory or OIDC/SAML re-authentication ceremony for periodic-report signing, removed an unused validation-specific signing catalogue entry, and repaired the Windows controller payload so docs, manuals, assets, packaging download assets, focused GX tests/traceability and a builder-generated manifest install and survive upgrade cleanup with deterministic embedded-python path files. External verification passed 2026-12-22T03:41:21+01:00 before those localized finalize corrections: py_compile, Jinja parse, fresh-SQLite migration chain, regression core 933 passed in 766.49s with 89 existing deprecation/test-collection warnings, and SonarLint scanned 490 files with 0 file errors, 0 Major-or-higher findings and 14 gate-passing Minor/Low findings. Post-correction py_compile of the migration, build/installer, service, route and focused-test Python files plus validation-template parsing passed; memory-capped tests/test_tm_validation_support.py tests/test_tm_signatures.py passed 34 tests in 24.08s with one pre-existing pytest collection warning; memory-capped tests/test_windows_installer.py tests/test_bundle_packaging.py passed 35 tests with 1 skip in 3.69s. Caveats: heavyweight regression, migration and Sonar gates were not rerun after finalize corrections; no full release build or installer VM rehearsal was run, so installer correctness is builder/static/focused-test evidence rather than machined installation evidence; migration evidence is fresh-SQLite rather than live-PostgreSQL; GX-MIG-04 5,000,000-row scale evidence remains pending for T86. No known in-scope functional gap. |
| T86 | GX: Delta-3 final acceptance pass — all section-12 criteria including performance evidence | done | 4 | Done: Delta-3 final acceptance pass finalized. tests/test_tm_delta3_acceptance.py enumerates and refuses the complete fixed mandatory-reason baseline, proves direct audit-table update/delete/insert detection at the exact first failing sequence (after first proving the ordinary SQLite barrier), restore continuity with automatic verified status, administrator-visible migration maintenance-window disclosure, covering-index audit search with legacy actor fallback, browser/REST permission-matrix parity for audit/operational verification and governed exports, a small end-to-end scale rehearsal, shipped-artifact threshold gates and the static negative proof (no outbound mail channel, no custom-role editor, no certification claim). Additive migration f16a7b8c9d05 adds scale covering indexes; audit_search.py resolves ordered page ids through covering indexes before fetching page rows; audit-review pages gained background verification panels and audit CSV/JSON/PDF plus operational CSV/JSONL export panels for Administrators/Test Managers without widening administrator-only live-log, seal, retention or configuration access; REST/OpenAPI parity documents the widened audit.integrity.run capability and new operational-export endpoints. scripts/gx_scale_acceptance.py generated committed pass evidence docs/tm/evidence/delta3-scale-performance.json: audit write p95 3.596 ms vs 50 ms; verification of 1,000,210 chained rows verified in 22.740 s with concurrent-write p95 8.105 ms; audit search over 5,000,002 rows aggregate p95 0.271 s, slowest sample 2.868 s vs the 5 s requirement; a real pre-upgrade-schema (c77b92fbb6f1) rehearsal migrated 5,000,000 generated pre-chain rows through the production chain in 216.725 s inside the administrator-visible 15-minute reference window with all rows legacy-marked and post-upgrade verification passing. docs/tm/DELTA3-ACCEPTANCE-MATRIX.md maps all section-12 criteria 1-11, the section-9 fixed permission matrix, the exact mandatory-reason enumeration, performance numbers, negative proof and review caveats; manuals, validation-pack index/traceability/operational-verification/known-issues, REST documentation and changelog updated in user-facing language with no internal GX codes in release notes. Repair during verification fixed the in-process scale harness leaving the process-global module cache enabled (which broke module-gated plan creation for later fresh applications in ordered suite runs; now invalidated before/after with a regression assertion) and a SonarLint critical text/csv literal duplication in the export API (now a shared constant). External heavyweight verification PASSED 2026-12-22T07:38:02+01:00 on the final tree: py_compile of 20 changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 949 passed in 798.02s with 134 warnings limited to pre-existing deprecation/test-collection categories, and SonarLint scanned 492 files with 0 file errors, 0 Major-or-higher findings and 14 gate-passing unbaselined Minor/Low findings in the 20-file changed-Python gate scope. Caveats: scale measurements are SQLite evidence on the documented host rather than customer PostgreSQL/hardware evidence; generated realistic rows are not customer production data; migration-chain evidence is fresh SQLite rather than live PostgreSQL; browser evidence is server-rendered contract testing rather than pixel comparison; external seal anchoring remains a file-anchor implementation whose organisational immutability is a deployment control. No known in-scope functional gap. |
| T89 | UI: restructure sidebar project navigation — project block becomes a submenu under the Projects entry, labeled with the project name itself instead of the static 'Current project' caption | done | 2 | Done: Drumlin sidebar project navigation restructured as a structurally nested child group beneath the working top-level Projects link. The collapsible disclosure is labeled with the project name and code rather than Current project, canonical project-area links including Overview retain project-header order and active aria-current styling, Projects remains a normal link, no empty artifact renders on home/projects/search, and the T69 sidebar-header project context is retained without a caption. CSS uses sidebar design tokens and no schema or runtime migration behavior changed. Final external verification passed 2026-12-22T08:15:26+01:00: py_compile of the two changed Python regression files, TM Jinja parse, fresh-SQLite migration chain, memory-capped TM/module/workspace regression core 949 passed in 804.05s with 134 warnings limited to existing deprecation/test-collection categories, and SonarLint scanned 492 files with 0 file errors and no Major-or-higher findings; its 14 Minor/Low diagnostics were in unchanged pre-existing files, not T89's two changed Python files. Caveats: evidence is server-rendered markup/static CSS contract coverage rather than browser-runner/pixel inspection, and migration-chain evidence is fresh SQLite although this task has no schema migration. No known in-scope functional gap. |
| T90 | UI: divide administration settings into module groups — Settings/General, Settings/Drumlin, Settings/Firn instead of one flat mixed list | done | 2 | Done: shared administration-settings inventory finalized. testorchestrator/settings_catalog.py is the single canonical General/Drumlin/Firn grouping consumed by both the /system/settings overview cards and the Administration > Settings sidebar; overview sections keep the product-name headings while sidebar disclosures use the requested concise labels, nested per-group disclosure state persists in cookies, module-disabled groups disappear, breadcrumbs resolve primary settings pages and their subflows, and all TM /tm/settings destinations plus audit/alarm, operational-log-retention, audit-review, reconciliation and Firn runtime/integration/reporting destinations are represented exactly once. Operational audit/live-log/changelog/notices destinations intentionally remain in their existing Administration sibling positions and overview diagnostics rather than being duplicated as settings entries. No schema or route migration was needed. External heavyweight verification PASSED 2026-12-22T09:07:04+01:00: py_compile of the five changed Python files, TM Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 956 passed in 807.49s with 135 warnings limited to existing deprecation/test-collection categories, and SonarLint scanned 493 files with 0 file errors, no Major-or-higher findings and no findings in T90 changed Python files; the scan-wide 14 Minor/Low diagnostics are in unchanged pre-existing files. Caveats: evidence is server-rendered markup/static CSS contract coverage rather than browser-runner/pixel inspection, and migration-chain evidence is fresh SQLite although this task added no schema migration. No known in-scope functional gap. |
| T91 | UI: redesign mandatory-reason input UX product-wide — reason/comment collected in a proper confirmation step, never as bare inline inputs crammed next to action buttons | done | 3 | Done: mandatory-reason confirmation UX finalized product-wide. Added shared templates/shared/_reason_confirm.html macros and static/js/reason-confirm.js plus design-token CSS: actions now open a deliberate confirmation step with action-specific consequence text instead of bare inline inputs crammed beside buttons. With JavaScript the same server-rendered fields become an accessible modal with focus trap, Escape/backdrop cancellation, value copy-back and requestSubmit of the real form so CSRF, submitter values and server validation remain authoritative; without JavaScript a no-script inline form remains available. The component supports optional comments, custom field names/lengths, signature ceremonies, confirmation codes/checkboxes and per-action danger styling through call blocks. 120 reason_confirm invocations plus 3 direct reason_fields uses across 56 TM, automation-portal and system templates replace the prior inputs; module switching feeds its existing consequence dialog through shared fields, specification bulk operations update the modal with the live selection count, and execution correction reasons stay progressively disclosed behind the correction checkbox. tests/test_tm_reason_confirmation_ui.py proves no product template renders its own permanent reason input or bare inline reason/comment field, rendered inputs remain inside confirmation steps, the shared no-JS/modern-JS contract exists, and case deletion is still refused without a valid reason. Initial external verification exposed one stale modules-page button assertion and was repaired; final external verification PASSED 2026-12-22T10:32:41+01:00: py_compile of the 4 then-changed Python files, Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 960 passed in 796.94s with 135 warnings limited to existing deprecation/test-collection categories, and SonarLint scanned 494 files with 0 file errors, 0 Major-or-higher findings and 14 gate-passing Minor/Low diagnostics confined to unchanged pre-existing files. Final semantic review found one remaining bare inline alarm-acknowledgement comment and remaining generic confirmation descriptions; finalize converted the acknowledgement to the shared confirmation pattern, replaced the generic text with action-specific consequences, extended static/rendered regression assertions, and updated CHANGELOG.md plus User/Administrator Manuals and the implementation tracker. Post-correction evidence: py_compile of tests/test_tm_reason_confirmation_ui.py and tests/test_tm_alarms.py passed, all 183 product/TM templates parsed, memory-capped tests/test_tm_reason_confirmation_ui.py tests/test_tm_alarms.py passed 12 tests in 8.63s, and git diff --check passed. The heavyweight suite and Sonar gate were not rerun after that localized template/test/documentation correction. Caveats: visual evidence is server-rendered markup/static CSS/JavaScript contract coverage rather than browser-runner or pixel inspection; migration-chain evidence is fresh SQLite although this task has no schema migration. No known in-scope functional gap. |
| T92 | FIX: specification tree drag-and-drop does not work — handles render (draggable=true, correct data attributes, script loads 200) but the drag interaction produces no move | done | 3 | Done: specification tree drag-and-drop targeting repaired. Real-Chromium reproduction isolated the root cause: drops onto existing cases or empty row space inside an expanded suite did not closest-match the suite header, so no drop target or POST occurred. testorchestrator/static/js/spec-tree-dnd.js now normalizes text-node event targets and climbs enclosing treeitem rows to the containing suite while retaining nearest-suite behavior, root drops, invalid-target feedback and authoritative server-side self/descendant cycle rejection. tests/test_tm_specification_drag.py adds a real-mouse browser regression with CSRF enabled proving suite-target feedback, POST 200 and persisted suite membership, plus static contract coverage; keyboard move dialogs and move endpoints remain unchanged. CHANGELOG.md, the User Manual and the Delta-1 tracker are updated. External heavyweight verification PASSED 2026-12-22T11:57:04+01:00: py_compile of tests/test_tm_specification_drag.py, all-template Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 960 passed plus 1 skipped in 916.01s (the optional browser regression skipped there because Chromium was not provisioned; 135 warnings were existing deprecation/test-collection categories), and SonarLint scanned 494 files with 0 file errors, no Major-or-higher findings and no findings in the changed Python file; 14 gate-passing Minor/Low diagnostics are confined to unchanged pre-existing files. Finalize provisioned Chromium headless shell outside the repository and explicitly reran the row-specific real-browser regression under the memory cap: 1 passed in 5.59s. No schema migration. Caveats: evidence validates DOM/browser interaction rather than pixel appearance; migration-chain evidence is fresh SQLite although no migration was added. No known in-scope functional gap. |
| T93 | UI: version history table redesign — full width, correct column alignment, fix doubled/duplicated timestamp rendering | done | 2 | Done: version-history presentation finalized. Case and requirement detail pages now opt into content-wide; redesigned fixed-column data tables use separate Version, Keywords/Title, Author, When, Change note and right-aligned Actions columns with compact inline current/content-lock/signature badges, no hard line-break cell composition, readable empty/change-note states and a horizontal wrap container for narrow viewports. Delete actions keep the shared audited confirmation step; unavailable deletes now explain the preserving execution-result, baseline, coverage, signature, plan-pin or newest/only-version rule through a central presentation mapper while stable blocker strings remain unchanged for logic/API callers. fmt_instant renders fixed UTC/UTC-equivalent zones once and non-UTC zones exactly once locally plus once in UTC; UTC, Etc/UTC, Etc/GMT, Europe/London and Europe/Budapest behavior plus generated-document/export forms are pinned, with GX traceability updated. User Manual timezone and version-history wording plus stale timestamp comments/docstrings were aligned in finalize. External heavyweight verification PASSED 2026-12-22T12:59:39+01:00: py_compile of six then-changed Python files, Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 964 passed and 1 skipped in 997.60s with 135 warnings limited to existing deprecation/test-collection categories, and SonarLint scanned 495 files with 0 file errors, 0 Major-or-higher findings and no findings in the six changed Python files; scan-wide 14 Minor/Low diagnostics are confined to unchanged pre-existing files. Post-finalize documentation/comment-only correction evidence: py_compile of testorchestrator/__init__.py, testorchestrator/reporting/queries.py and testorchestrator/usertz.py passed and git diff --check passed; heavyweight verification was not rerun because no behavior-changing correction followed it. No schema migration. Caveats: visual evidence is server-rendered markup/static CSS contract coverage rather than browser-pixel inspection; migration-chain evidence is fresh SQLite although this row added no migration. No known in-scope functional gap. |
| T94 | UI: page width consistency audit — data-heavy pages (Test Plans and all similar list/table pages) must use the full content width instead of the narrow 60rem default | done | 2 | Done: systemic page-width audit finalized. The shared 60rem default remains because unrelated system, error and dialog-style pages rely on it; instead every audited Drumlin and Firn shell page is explicitly classified and structurally pinned. All Drumlin shell pages resolve to content-wide except the small copy-source handoff and generated-document status panel, including list, tree, detail, report, execution, settings and object create/edit pages. Firn data-heavy list, table, detail, matrix, access and complex editor pages use content-wide, with only four small handoff or confirmation screens narrow. Test-plan and issue-tracker mapping forms no longer reimpose the 56rem sectioned-form measure, the embedded build editor no longer reimposes 44rem, and document-generation options use a responsive two-column layout rather than one stretched checkbox column. tests/test_tm_ui_page_width.py adds exhaustive shell-page inventories, key page and object-form contracts, narrow-screen no-table proofs and CSS expansion checks; administration-form and plan-form regressions were updated. External heavyweight verification PASSED 2026-12-22T13:46:09+01:00: py_compile of the 3 changed Python files, all-template Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 971 passed plus 1 skipped in 911.61s with 135 warnings limited to existing deprecation/test-collection categories, and SonarLint scanned 496 files with 0 file errors, no Major-or-higher findings and no findings in the changed Python files; 14 gate-passing Minor/Low diagnostics remain confined to unchanged pre-existing files. Finalize added only the user-manual width-convention note plus tracker/task-state documentation. Caveats: evidence is server-rendered markup/static CSS contracts rather than browser-runner or pixel inspection, and migration-chain evidence is fresh SQLite although no schema migration was added. No known in-scope functional gap. |
| T95 | UI: move About into the Administration sidebar group under Licence — currently only reachable from the user menu, not where users expect product/compliance info | done | 2 | Done: Administration sidebar now links About directly after Licence to the canonical full-page /about content shared with the user-menu About dialog; the user-menu entry deliberately remains a second all-role access path. Existing direct entry order and the T90 nested Settings General/Drumlin/Firn grouping are unchanged. tests/test_tm_ui_sidebar.py pins the exact direct Administration entries and retained user-menu path. CHANGELOG, User/Admin manuals and the D20 tracker are updated. External heavyweight verification PASSED 2026-12-22T14:26:43+01:00: py_compile tests/test_tm_ui_sidebar.py, all-template Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 972 passed plus 1 skipped in 805.94s with 135 deprecation/test-collection warnings, and SonarLint scanned 496 files with 0 file errors, no Major-or-higher findings and no findings in the one changed Python file; scan-wide 14 Minor/Low diagnostics are confined to unchanged pre-existing files. No schema migration. Caveats: evidence validates server-rendered navigation markup/static structure rather than browser-pixel appearance; migration-chain evidence is fresh SQLite although no migration was added. No known in-scope functional gap. |
| T96 | UI: System Users page redesign — actions column is a misaligned jumble of buttons and bare inline reason inputs; needs the wide table treatment and T91's confirmation pattern | done | 2 | Done: System Users redesign finalized. The page now uses content-wide with a consolidated user-administration toolbar combining connected-directory import guidance and the Create user disclosure; the directory is a fixed-column design-system data table covering user identity/display name, role, status, time zone, project access and actions. Reset expands an aligned full-width row panel, destructive account actions are grouped under a compact Manage disclosure, and Deactivate/Delete/Pseudonymise all use T91's shared audited confirmation component rather than permanent inline reason inputs. Administrator-only denial remains unchanged. CHANGELOG.md, Manuals-Doc/Admin-Manual.md and the D20 tracker are updated; tests/test_tm_ui_system_users.py pins layout, toolbar, exact column widths, row structure, confirmation adoption and access denial. Focused implementation feedback passed tests/test_tm_ui_system_users.py 6 passed, tests/test_tm_reason_confirmation_ui.py 4 passed and tests/test_tm_template_lint.py 5 passed. External heavyweight verification PASSED 2026-12-22T15:18:11+01:00: py_compile of tests/test_tm_ui_system_users.py, all-template Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 978 passed plus 1 skipped in 828.18s with 138 existing deprecation/test-collection warnings, and SonarLint scanned 497 files with 0 file errors, no Major-or-higher findings and no findings in the one changed Python file; scan-wide 14 Minor/Low diagnostics are confined to unchanged pre-existing files. No schema migration. Caveats: evidence is server-rendered markup/static CSS contract coverage rather than browser-pixel inspection; migration-chain evidence is fresh SQLite although no migration was added. No known in-scope functional gap. |
| T97 | UI: About page must explain the product and module names — what Arktos Cryosphere is and what the Drumlin and Firn module names mean | done | 2 | Done: shared full-page About and user-menu dialog now include a compact Product and module names section sourced from branding.py. It explains Arktos Cryosphere as the complete self-hosted manual/hybrid/automated testing suite, Drumlin as manual/hybrid test management with the glacier-formed ridge meaning, and Firn as automated test orchestration with the snow-to-glacier-ice meaning. Module registry purpose descriptions reuse the same branding constants, current enabled/disabled badges prevent switched-off modules appearing active, and the owner-approved long-form Settings About story is centralized without rendered-copy change. CHANGELOG, User/Admin manuals and the D20 tracker are updated. tests/test_tm_about_naming.py pins both render paths, exact copy, module-state combinations and no hardcoded naming copy. External heavyweight verification PASSED 2026-12-22T17:29:50+01:00: py_compile of the 5 changed Python files, all-template Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 982 passed plus 1 skipped in 906.44s with 138 existing deprecation/test-collection warnings, and SonarLint scanned 498 files with 0 file errors and no Major-or-higher findings; 14 gate-passing Minor/Low diagnostics are pre-existing, including five in unchanged regions of system/routes.py and nine in otherwise unchanged files. No schema migration. Caveats: evidence is server-rendered markup/static template coverage rather than browser-pixel inspection; migration-chain evidence is fresh SQLite although no migration was added. No known in-scope functional gap. |
| T98 | UI: drag-and-drop interaction redesign — full tree row draggable instead of arrow-only handle (remove the handle), plus visible drop-position indicator line | done | 5 | Done: full-row specification-tree drag-and-drop finalized. The arrow handle is removed from markup, styles and scripts; case and suite rows initiate drags from non-control row body while links, checkboxes and expand toggles remain usable and do not start moves. Grab/grabbing row cursors, target highlighting, distinct invalid-target styling and the accent insertion line are implemented. Positional drops truthfully post validated anchors plus before/after positions, resequence the existing sibling order fields and render cases by sibling order; container and root drops append at the structural grouped end positions. The server validates project, target, position, anchor and moved-selection consistency while preserving keyboard move forms, multi-select moves, no-op handling and cycle rejection. CHANGELOG.md, Manuals-Doc/User-Manual.md and the D20 tracker are updated. External heavyweight verification PASSED 2026-12-22T19:49:45+01:00: py_compile of testorchestrator/tm/spec_routes.py and tests/test_tm_specification_drag.py, all-template Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 990 passed in 855.31s with 138 existing deprecation/test-collection warnings and no skipped tests, and SonarLint scanned 498 files with 0 file errors, no Major-or-higher findings and no findings in the 2 changed Python files; the scan-wide 14 Minor/Low diagnostics are in unchanged pre-existing files. The extended real-Chromium regression covers row-body drag start, link/checkbox/toggle usability and control-drag suppression, upper/lower insertion geometry, exact post-reload case and suite ordering, truthful root append, invalid descendant target styling with no persistent move, and multi-select completion; backend regressions cover cross-suite and same-suite positional ordering, append-without-anchor behavior and invalid anchors. No schema migration. Caveats: browser evidence is real headless-Chromium DOM geometry for the expanded-tree interaction rather than pixel or multi-browser testing, and migration-chain evidence is fresh SQLite although no migration was added. No known in-scope functional gap. |
| T99 | FIX: remove the About entry from Settings/General — duplicates the Administration > Licence > About entry and points at /system/about which returns 500 | done | 2 | Done: duplicate Settings/General About entry removed. The shared settings catalog no longer contains the item, so both overview cards and the nested sidebar inventory omit it; canonical Administration > About remains unchanged. /system/about is retained only as an administrator-only 302 redirect to /about, eliminating the broken 500 while preserving the administration authorization boundary; system/about.html and the settings-only long-form naming story copy were removed as dead code. Structural pins now cover hub ordering/omission, sidebar inventory, redirect target/content across both workspaces, administrator-only denial, template removal and absence of template links. CHANGELOG.md, Manuals-Doc/Admin-Manual.md and the D20 tracker are updated. External heavyweight verification PASSED 2026-12-22T20:35:33+01:00: py_compile of 7 changed Python files, all-template Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 990 passed in 922.04s with 138 existing deprecation/test-collection warnings, and SonarLint scanned 498 files with 0 file errors and no Major-or-higher findings; scan-wide 14 gate-passing Minor/Low diagnostics include five pre-existing in unchanged regions of system/routes.py and nine in otherwise unchanged files. No schema migration. Caveats: evidence is server-rendered markup/static template coverage rather than browser-pixel inspection; migration-chain evidence is fresh SQLite although no migration was added; the legacy redirect intentionally remains behind the administrator-only system authorization boundary, so non-administrators still receive 403 rather than the redirect. No known in-scope functional gap. |
| T100 | FEATURE: electronic signature project settings UI — the per-action signature requirement options (GX-SIG-04) exist in the model and enforcement but have no settings screen, so signatures can never be enabled | done | 3 | Done: dedicated Project settings Electronic signatures page exposes the eight configurable GX-SIG-04 actions with fixed labels and meanings, explicit off-state submission, always-signed audit review completion and exception resolution visibility, read-only-project guard, mandatory-reason confirmation and atomic structured old/new settings.changed audit. Generic project edit ignores crafted signature switches and API PATCH rejects them; REST GET and PUT on the project signature-settings resource provide project.edit-parity read/write, exact full-replacement boolean validation, read-only-token/project protection and OpenAPI documentation. Verification repair replaced duplicated literals with shared constants. Final external heavyweight verification PASSED 2026-12-22T21:43:02+01:00: py_compile of 6 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 994 passed in 852.47s with 138 pre-existing deprecation/test-collection warnings, and SonarLint scanned 499 files with 0 file errors and no Major-or-higher findings; scan-wide 14 gate-passing Minor/Low diagnostics comprise four pre-existing redundant-exception findings in unchanged regions of testorchestrator/tm/api_routes.py plus ten in otherwise unchanged files. No schema migration. Caveats: evidence is server-rendered/static contract coverage rather than browser-pixel inspection; migration evidence is fresh SQLite although no migration was added. No known in-scope functional gap. |
| T101 | QUALITY: full-codebase SonarLint remediation pass — scan every Python file, fix all unbaselined findings down to Minor severity, re-justify or eliminate baseline entries | done | 2 | Done: full memory-capped SonarLint remediation finalized across all 500 Python files under testorchestrator/ and tests/. Before: 14 minor/low findings, 0 major-or-higher (python:S5713=11 redundant exception classes, python:S2737=2 catch-and-rethrow clauses, python:S7494=1 dict constructor); after: 0 diagnostics, 0 file errors, 0 unbaselined findings at any severity. tools/sonar-baseline.json remains empty, so no stale or unjustified suppression survives. Behavior-preserving cleanup removed redundant subclass entries from exception tuples in operational-log retention, alarm, validation-upload and audit-review browser/REST handlers; removed catch-and-immediately-rethrow clauses in audit-archive deletion and review-scope parsing; converted periodic validation signature counts to a dictionary comprehension. Added tests/test_tm_sonar_remediation.py pinning invalid UTF-8 archive/upload handling, scope-date validation propagation and signature-count meaning keys. CHANGELOG and tracker updated; no schema migration or user-manual change needed. External heavyweight verification PASSED 2026-12-22T22:38:16+01:00: py_compile of the six changed Python files including the focused regression test, all-template Jinja parse, fresh-SQLite alembic migration chain, memory-capped TM/module/workspace regression core 998 passed in 870.42s with 138 warnings limited to pre-existing deprecation/test-collection categories, and memory-capped SonarLint scanned 500 files with 0 diagnostics and 0 file errors; gate counts were info=0, minor/low=0, major/medium=0, critical/high=0, blocker=0. Caveats: scanner evidence is SonarLint Python static analysis rather than a promise of absence of all defects; migration-chain evidence is fresh SQLite although no schema migration was added. No known in-scope functional gap. |
| T102 | QUALITY: memory and CPU leak audit — systematically review resource lifecycle (connections, sessions, caches, timers, background threads, file handles) and fix real leaks with regression evidence | done | 4 | Done: memory/CPU lifecycle audit finalized. Static review covered request-scoped SQLAlchemy teardown, worker session release, pooling defaults, module/config/extension caches, verification registries, rate-limit tables, daemon/helper threads, migration/export worker guards, subprocess timeout/kill behavior, file staging/closing, scheduler sweeps and retention-controlled tables. Real defects fixed: bounded/pruned audit and operational verification state, ingest/TM-token rate windows and SAML replay state; visible capped structured-log retry buffer with overflow accounting; streamed artifact downloads/report hashing with backend-stream and temporary-file cleanup; age-bounded storage temp cleanup; isolated memory-limited JUnit parser subprocess with lease renewal, timeout/cancel kill, parent watchdog and frozen toctl entry point; PostgreSQL migration helper engines disposed; outbox/storage-deletion/submit-grant/XML payload history pruned in indexed or throttled batches; watched-change retention, storage migration/integrity, ingest duplicate lookup, stop-on-failure enforcement, stale claims/reservations/deadlines and due schedule scans bounded, batched, aggregated or SQL-prefiltered. Additive migration b3c4d5e6f7a9 indexes hot outbox/log-export lifecycle scans. Focused lifecycle regression file: 33 tests. External heavyweight verification PASSED 2026-12-23T00:47:13+01:00: py_compile of 21 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1031 passed in 1010.39s with 158 warnings limited to pre-existing deprecation/test-collection categories, and SonarLint scanned 502 files with 0 file errors, no Major-or-higher findings and four gate-passing Minor/Low python:S7504 diagnostics caused by deliberate mutation-safe dictionary snapshots in the new pruning loops. Finalize made documentation-only corrections in docs/external-logging.md and Manuals-Doc/Admin-Manual.md for the bounded retry buffer and precise delivery guarantee. Caveats: no long-running production soak or repeated-request RSS profile was run; evidence is static review plus focused sqlite row-count/object-lifetime/subprocess regression measurements. Archive integrity reconstruction and operator-invoked integrity/API listing remain proportional to retained/matching data; parsed results remain proportional to case count; active plan-run JSON evaluation is prefetched only when actionable; Unix parser memory limits/watchdog semantics are not claimed as equivalent Windows job-object enforcement; migration proof is fresh SQLite rather than live PostgreSQL. No known in-scope functional gap. |
| T103 | SECURITY: full security review — injection, XSS output encoding, CSRF coverage, CSP adherence, permission-check completeness, secret handling, dependency CVE scan; fix findings or document precise blockers | done | 3 | Done: application-wide security review finalized in docs/security-review-2.9.0.md. Fixed Dulwich evidence-checkout tree-entry path traversal, case-selector HTML attribute and hidden-input injection, missing LDAP direct-bind throttling including case-fold bypass, Buildbot artifact symlink containment, one-time automation API/CI-ingestion/Buildbot credentials in client-side flash storage, and spreadsheet-formula injection in case CSV export. New credentials render once in the POST response through an escaped shared template and never enter session flash. Focused implementation feedback passed tests/test_tm_security_review.py 8 tests, tests/test_tm_import.py 6 tests and tests/test_project_ci_integrations.py 26 tests after correcting one stale deletion test to provide the mandatory audit reason. Final external heavyweight verification PASSED 2026-12-23T02:29:41+01:00: py_compile of eight changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1039 passed in 1168.87s with 158 warnings limited to pre-existing deprecation/test-collection categories, and SonarLint scanned 503 files with zero file errors, no Major-or-higher findings and four gate-passing Minor/Low python:S7504 diagnostics already explained as deliberate mutation-safe dictionary snapshots. Finalize made documentation/evidence-only completions: indexed the review, recorded final verification in the review document, corrected Administrator Manual and screenshot-provenance wording for the dedicated credential page, committed machine-readable pip-audit evidence, added exact-pin scans of the development requirement entries and resolved runtime transitives psycopg-binary, jaraco-functools and more-itertools, and handed the Pillow update plus transitive-pinning inventory explicitly to T104. pip-audit found only Pillow 13.0.0 GHSA-rr9w-vmjp-9cg9; the vulnerable ImageMath API is unused and no fixed release is listed. Caveats: targeted manual/static/regression review is not penetration-test proof of absence; migration evidence is fresh SQLite although this row adds no migration; browser evidence is server-rendered/static contract coverage rather than pixel inspection; residual accepted limitations are outbound DNS-resolution/rebinding race, coarse LDAP operational-error taxonomy, protective CSV apostrophe round-trip trade-off, unreachable upstream Pillow advisory and the Cheroot transitive explicit-pinning follow-up. No known in-scope functional gap. |
| T104 | MAINTENANCE: update Python dependencies where safe — audit pinned wheels for available updates, apply security-relevant and compatible updates with full verification, keep exact pins | done | 2 | Done: conservative Python dependency maintenance finalized. Inventoried all 67 runtime/development/release-build package positions against PyPI stable non-yanked Python-3.12 metadata under the seven-day minimum-age rule and recorded per-package decisions in docs/dependency-update-2.9.0.md. Applied exact-pin updates urllib3 2.8.0->2.8.1 for upstream framing, redirect/proxy-header and decompression security fixes; boto3/botocore 1.44.21->1.45.1, s3transfer 0.19.3->0.19.4, idna 3.21->3.22 and python-dateutil 2.9.0.post0->4.0.0 after compatibility review; worker-bootstrap pip 26.3->26.3.1. Buildbot 4.3.0 was already latest; Authlib, SignXML, Pygments and newer AWS/S3 releases are explicitly age/compatibility-held; Pillow remains upstream-unfixed. Removed six, made psycopg-binary, jaraco.functools and more-itertools explicit exact pins, restored defusedxml to the offline wheelhouse, matched the 58-wheel runtime closure one-to-one, refreshed licence artifacts/notices and committed wheel/pip-audit/OSV evidence. Focused feedback passed py_compile, tests/test_tm_dependency_maintenance.py 5 tests, tests/test_tm_storage_destinations.py 11 tests, offline and PyPI closure resolution, and import/date parsing smoke. External heavyweight verification PASSED 2026-12-23T04:19:01+01:00: py_compile of the dependency-maintenance test, all-template Jinja parse, fresh-SQLite Alembic migration chain, memory-capped regression core 1044 passed in 931.45s with 158 warnings limited to pre-existing deprecation/test-collection categories, and memory-capped SonarLint scanned 504 files with zero file errors, zero Major-or-higher findings and zero findings in the one changed Python file; four scan-wide Minor/Low python:S7504 diagnostics remain in unchanged pre-existing mutation-safe snapshot code. Finalize corrected the release-build inventory wording, completed verification/caveat documentation and identified the exact ignored replacement licence artifacts for force-inclusion. Caveats: PyPI versions, release ages and vulnerability results are point-in-time 2026-12-23 evidence; migration-chain evidence is fresh SQLite although no migration was added; offline wheelhouse evidence is the Python 3.12 Linux-x86_64 vendored closure, while updated packages are pure-Python cross-platform wheels and unchanged native dependencies retain platform packaging paths. No known in-scope functional gap. |
| T105 | UI: project settings discoverability — add a Settings entry to the project navigation (sidebar and tab bar); signature settings and all other project settings are currently unreachable by navigation | done | 2 | Done: shared permission-aware Settings project navigation finalized in the in-page tab bar and nested sidebar project group, targeting the project settings overview; the project header shortcut uses the same visibility rule. The entry appears for administrators, Test Managers and project Test Designers through project-edit or keyword-management capability, while Testers, Viewers and read-only internal non-members are not shown a configuration link they cannot use. Settings active state now covers the settings overview, electronic signatures, project edit/options, custom fields, keywords, platforms, inventory, members, templates, copy history, Arktos Firn links, issue-tracker mapping, repository connections and XML exchange/mapping pages. No project-scoped setting was added to the system settings hub; no schema migration was needed. Regression coverage proves exact page-header and sidebar tab lists by role, requirements-option-off ordering, overview target and subpage active state. Focused implementation feedback passed py_compile plus project-settings-navigation 8 tests, UI execution 14, sidebar 17, project settings 4, signature settings 4 and template lint 5. External heavyweight verification PASSED 2026-12-23T10:17:09+01:00: py_compile, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1052 passed in 916.25s with 158 warnings limited to pre-existing deprecation/test-collection categories, and SonarLint scanned 505 files with 0 file errors, no Major-or-higher findings and four gate-passing pre-existing Minor/Low python:S7504 diagnostics in unchanged audit/ingest/operational-log/API files. Caveats: browser evidence is server-rendered markup/static navigation contract coverage rather than browser-runner/pixel inspection; migration proof is fresh SQLite although no migration was added; read-only Tester/Viewer access to individual read-only keyword/platform/inventory pages remains direct-URL or workflow-link access rather than navigation-advertised configuration. No known in-scope functional gap. |
| T106 | FIX: drag-and-drop broken by interactive-suppression — rows are draggable but their entire visible body is a link, so every drag start is cancelled; use child-level draggable=false pattern and regression-test drags starting ON the row body | done | 2 | Done: specification-tree drag-and-drop activation fixed. Editable case/suite links, selection checkboxes and expand toggles now render draggable=false inside draggable rows, so native HTML5 drag resolution targets the row even when real gestures begin over case-title or suite link text; clicks, multi-select checkboxes and toggles keep normal behavior. The dragstart guard now inspects only the actual drag event target rather than stale pointer origin, and residual interactive-targeted drags remain prevented. Requirements tree inspected: it has no drag-and-drop or shared draggable-row pattern requiring the same change. Live Chromium regression starts on case-title link text with real mouse movement, fails unless dragstart targets the case row, verifies link, checkbox, toggle, CSRF POST, multi-select move, insertion-geometry, suite-link drag-start and resulting-order behavior. Focused implementation feedback passed py_compile plus memory-capped tests/test_tm_specification_drag.py 17 passed in 25.10s and template lint 5 passed. External heavyweight verification PASSED 2026-12-23T11:26:03+01:00: py_compile, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1052 passed in 942.28s with 158 warnings limited to pre-existing deprecation/test-collection categories, and memory-capped SonarLint scanned 505 files with 0 file errors, no Major-or-higher findings and no findings in the one changed Python file; four scan-wide Minor/Low python:S7504 diagnostics remain in unchanged pre-existing mutation-safe snapshot code. Caveats: browser evidence is real headless-Chromium DOM/input interaction rather than pixel or multi-browser testing; migration-chain evidence is fresh SQLite although no migration was added. No known in-scope functional gap. |
| T107 | FIX: selecting a case or requirement in the tree jumps to the top of the page — preserve/restore scroll position across the selection navigation in spec and requirement trees | done | 2 | Done: specification and requirement tree selection anchors are explicitly marked and both two-pane trees scoped; the shared external tree script captures window/tree offsets only for unmodified same-tab marked selection navigation, stores one-shot session state and restores it only on exact scope/target within 30 seconds, restores both axes after layout, and uses the exact aria-current selection as a visibility correction when collapsed tree layout shifts. Direct navigation, print rendering, other trees, modified/new-tab clicks and no-JavaScript behavior remain unchanged. Regression coverage added in tests/test_tm_tree_selection_scroll.py for static scoping plus live Chromium specification/requirements selection, exact window/tree restoration, direct-navigation non-restoration and collapsed-layout visibility. CHANGELOG, implementation tracker and user manual updated. External heavyweight verification PASSED 2026-12-23T13:11:06+01:00: py_compile, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1054 passed in 938.48s with 158 warnings limited to pre-existing deprecation/test-collection categories, and memory-capped SonarLint scanned 506 files with 0 file errors, no Major-or-higher findings and no findings in the changed Python test; four scan-wide Minor/Low python:S7504 diagnostics remain in unchanged pre-existing audit/ingest/operational-log/API files. No schema migration. Caveats: browser evidence is single-browser headless-Chromium geometry/behavior rather than multi-browser/pixel inspection; migration proof is fresh SQLite although no migration was added. No known in-scope functional gap. |
| T108 | UI: remove the About item from the user menu — canonical About lives in the Administration sidebar group since T95 | done | 2 | Done: duplicate user-menu About entry removed; shell-rendered About dialog markup, dialog-only close control and orphaned static/js/about.js opening/focus-trap script retired after confirming the Administration sidebar About entry uses the separate canonical full page rather than shared dialog wiring. The user menu retains My account and Sign out, exact Administration sidebar ordering is unchanged, and /about remains an authenticated all-role full page with about_context supplied only to that page instead of injected into every shell render. Updated legacy About acceptance, all-role naming and structural sidebar regressions plus CHANGELOG, implementation tracker and user/admin manuals. External heavyweight verification PASSED 2026-12-23T13:59:27+01:00: py_compile of the five changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1058 passed in 1010.26s with 158 warnings limited to pre-existing deprecation/test-collection categories, and memory-capped SonarLint scanned 506 files with 0 file errors, no Major-or-higher findings and no findings in the changed Python files; four scan-wide gate-passing Minor/Low python:S7504 diagnostics remain in unchanged pre-existing audit/ingest/operational-log/API files. No schema migration. Caveats: navigation evidence is server-rendered structural markup rather than browser/pixel review, and migration evidence is fresh SQLite although no migration was added. No known in-scope functional gap. |
| T109 | UI: project directory table alignment — columns misaligned and unbalanced in the projects list (name cramped, badges stacking, awkward numeric+label wrapping) | done | 2 | Done: projects directory table alignment finalized. Balanced fixed 28/16/8/12/8/18/10 percent columns give project identity the widest share within the desktop-fitting table; stat columns are compact and centered with tabular numerals and correct singular/plural member, case and requirement labels; lifecycle and visibility badges wrap as a flexible pair; all headers and cells use consistent top alignment; created/latest timestamps use controlled unbroken local, offset/zone and optional UTC segments through reusable fmt_instant_parts/localtime_short_parts. Search, lifecycle/archive filters, sorting, pagination, privacy and plan visibility remain unchanged. Live Chromium geometry coverage verifies table/container fit, column proportions, top alignment, badge pairing, non-UTC timestamp containment and inline count spacing. CHANGELOG, implementation tracker and user manual updated. External heavyweight verification PASSED 2026-12-23T15:09:28+01:00: py_compile of the three changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1061 passed in 1007.73s with 158 warnings limited to pre-existing deprecation/test-collection categories, and memory-capped SonarLint scanned 506 files with 0 file errors, no Major-or-higher findings and no findings in changed Python files; four scan-wide gate-passing Minor/Low python:S7504 diagnostics remain in unchanged pre-existing audit/ingest/operational-log/API files. No schema migration. Caveats: visual evidence is single-viewport real headless-Chromium geometry rather than pixel or multi-browser review; migration evidence is fresh SQLite although no migration was added. No known in-scope functional gap. |
| T110 | FIX: unreviewed-audit count mismatch — plans and builds show 'N unreviewed audit entries' but the record history view lists no entries at all | done | 2 | Done: plan/build unreviewed badges, plan/build review narrowing and record-history queries now resolve the same stable object graph. Record history matches object identity rather than a divergent object-type vocabulary, so canonical test_case/test_case_version and linked evidence rows counted by badges are listable; object-narrowed reviews retain object-linked legacy rows with blank project correlation. Regression coverage proves two canonical child entries counted on plan/build badges appear as the same two browser history rows, and build evidence is covered consistently by review scope, badge counts and history. External heavyweight verification PASSED 2026-12-23T16:11:46+01:00: py_compile of the two changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1063 passed in 957.87s with 158 warnings limited to pre-existing deprecation/test-collection categories, and memory-capped SonarLint scanned 506 files with 0 file errors, no Major-or-higher findings and no findings in the changed Python files; four scan-wide gate-passing Minor/Low python:S7504 diagnostics remain in unchanged audit-integrity, ingest, operational-log-integrity and API files. CHANGELOG and tracker updated; no schema migration. Caveats: regression evidence is server-rendered/query-contract coverage rather than browser-pixel inspection; migration-chain evidence is fresh SQLite although no migration was added. No known in-scope functional gap. |
| T111 | UI: execution progress visualization — replace the bare status-count badges row with a proper chart plus legends | done | 2 | Done: shared server-rendered inline-SVG stacked execution-status distribution finalized with contiguous proportional geometry, existing status-token colors, print color preservation, accessible numeric text and zero-inclusive color/count/percentage legend. Applied on plan detail, current-build execution screen and printout, plus plan-status, query-metrics, automation-coverage and release-readiness reports; no script/front-end dependency or schema migration. External heavyweight verification PASSED 2026-12-23T17:13:57+01:00 before the finalize-only execution-surface completion: py_compile 3 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1068 passed in 946.86s with 158 pre-existing deprecation/test-collection warnings, and memory-capped SonarLint scanned 508 files with 0 file errors, no Major-or-higher findings and no changed-Python findings; four scan-wide gate-passing Minor/Low python:S7504 diagnostics remain in unchanged pre-existing files. Finalize review caught the missed current-build chip row, extended the same macro to execute and print while preserving machine-readable count attributes, then passed py_compile, targeted Jinja parses, 19 focused progress/execution/template-lint tests in 16.78s and 4 result-definition tests in 4.65s. Caveats: server-rendered/static-CSS contract evidence rather than browser-pixel review; fresh-SQLite migration evidence although no migration; heavyweight suite and Sonar gate predate only that small finalize template/CSS/test completion. No known in-scope functional gap. |
| T112 | UI: add-cases-to-plan page UX hardening — empty states are misleading: suites remain selectable when all their cases are already in the plan, and filter-no-match vs everything-added are indistinguishable | done | 3 | Done: add-cases-to-plan picker finalized. Filter-matching cases are classified server-side as addable, already planned or unavailable; the cases outcome now precedes suite bulk selection; distinct empty states cover no project cases, filter-no-match, everything-matching-already-planned and currently ineligible matches with filter-clearing actions where applicable; suites show remaining-addable and already-planned counts and are disabled with explicit reasons when nothing can be added; the explicit GET filter form preserves standard Enter-key submission. CHANGELOG, user manual and implementation tracker updated. No schema migration. External heavyweight verification PASSED 2026-12-23T18:43:14+01:00 after the Sonar cognitive-complexity/nested-conditional repair: py_compile of the two changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1073 passed in 1013.52s with 158 warnings limited to pre-existing deprecation/test-collection categories, and memory-capped SonarLint scanned 509 files with 0 file errors, no Major-or-higher findings and no findings in changed Python files; four scan-wide gate-passing Minor/Low python:S7504 diagnostics remain in unchanged pre-existing audit-integrity, ingest, operational-log-integrity and API files. Caveats: keyboard behavior is evidenced by the explicit HTML GET form and server-rendered markup contract rather than live-browser pixel testing; migration-chain evidence is fresh SQLite although no migration was added. No known in-scope functional gap. |
| T113 | FIX: sidebar scroll position resets to top on every navigation — preserve the sidebar scroll offset across page loads | done | 2 | Done: sidebar scroll preservation finalized. Desktop sidebar is a viewport-sticky independent navigation scroller aligned beneath the workspace switch; shared session-scroll primitives capture throttled scroll, click and pagehide sidebar offsets and restore them immediately and after layout without touching window, fragment or print behavior, while T107 tree selection now reuses the same helper and disclosure cookies remain unchanged. CHANGELOG, user manual and tracker updated; no schema migration. External heavyweight verification PASSED 2026-12-24T16:46:01+01:00: py_compile of the two changed Python test files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1075 passed in 1097.96s with 158 warnings limited to pre-existing deprecation/test-collection categories, and memory-capped SonarLint scanned 510 files with 0 file errors, no Major-or-higher findings and no findings in changed Python files; four scan-wide gate-passing Minor/Low python:S7504 diagnostics remain in unchanged pre-existing audit/ingest/operational-log/API files. Caveats: live evidence is single-browser headless-Chromium geometry rather than pixel or multi-browser review; migration evidence is fresh SQLite although no migration was added; narrow mobile layouts intentionally keep normal whole-page scrolling because independent sidebar scrolling is desktop-only. No known in-scope functional gap. |
| T114 | FEATURE: project-independent Reports menu in the Drumlin sidebar — cross-project reporting surface paralleling Arktos Firn's top-level Reports entry | done | 3 | Done: project-independent Drumlin Reports finalized at /tm/reports with fixed sidebar navigation, SQL-side project visibility, ACC-30 selected-plan filtering, project-directory search/lifecycle/archive filters, portfolio/content/plan/execution metrics, canonical latest-active-build current-result distribution visualization, per-project report entry points, honest empty states, print-safe layout, direct HTML/PDF/CSV/XLSX/DOCX/mailable-HTML exports and structured tm.object_exported audit. CHANGELOG, user manual and tracker updated; no schema migration. External heavyweight verification PASSED 2026-12-24T19:26:45+01:00 after the Sonar literal-duplication repair: py_compile of 7 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1081 passed in 946.63s with 158 warnings limited to pre-existing deprecation/test-collection categories, and memory-capped SonarLint scanned 513 files with 0 file errors, no Major-or-higher findings and no findings in changed Python files; four scan-wide gate-passing Minor/Low python:S7504 diagnostics remain in unchanged pre-existing files. Caveats: evidence is server-rendered markup/static print-CSS contracts rather than browser-pixel review; migration-chain evidence is fresh SQLite although no migration was added; exports are synchronous direct downloads because the workspace overview has no owning project for the project-scoped generated-document retention/background queue. No known in-scope functional gap. |
| T115 | FEATURE: full end-to-end integration test spanning both modules — Drumlin test management and Firn orchestration, information flow, remote execution, functions separately and together | done | 2 | Done: permanent tests/test_tm_e2e_integration.py covers the Drumlin HTTP project/suite/case/steps/requirement/plan/build/manual/signature/audit/report flow, controller-local Firn execution, real SSH/SFTP remote execution with a fake KRE runtime, cross-module project/case/plan links, the opt-in Run automated part trigger, immutable tm_trigger provenance, permission denial, signed interactive result intake, idempotent republication and latest-wins plan/build propagation. Implemented the missing LNK-50 trigger slice in project-link settings/service/routes/plan UI, dispatch extra_snapshot support and the SSH-dispatcher-capable local Buildbot stub. CHANGELOG, user manual and implementation tracker updated; no schema migration. External heavyweight verification PASSED 2026-12-24T20:46:04+01:00 before the finalize-only suite-placement coverage tightening: py_compile of seven changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1086 passed in 1000.59s with 158 warnings limited to pre-existing deprecation/test-collection categories, and memory-capped SonarLint scanned 514 files with 0 file errors, no Major-or-higher findings and no findings in changed Python files; four scan-wide gate-passing Minor/Low python:S7504 diagnostics remain in unchanged pre-existing audit/ingest/operational-log/API files. Finalize added explicit Drumlin suite creation/placement/specification-surface assertions; memory-capped focused pytest passed 5 tests in 17.79s. Caveats: cross-module result publication is signed interactive intake while automatic intake remains release-linked worker-sweep scope covered separately; migration evidence is fresh SQLite although no migration was added; browser-level/pixel automation is intentionally out of scope; the remote target is a controlled loopback in-process SSH/SFTP server rather than a separate production host. No known in-scope functional gap. |
| T116 | DOCS: update User and Admin manuals for 2.9.0 — all new Test Management features, settings, and refreshed screenshots | done | 2 | Done: 2.9.0 User and Administrator manual refresh finalized. Manual prose now covers the complete Drumlin workspace, project/test-case/requirement versioning and workflow, plans/builds/execution, add-cases picker, electronic-signature settings and ceremony, audit review/exceptions/history, operational-log integrity, alarms, validation pack, proportional progress charts, automation links, baselines, XML exchange, workspace/project reports and exports, grouped settings, project-nested sidebar/Settings access, confirmation-step reasons, user menu and About naming/module states; administrator coverage includes licensing boundaries, fixed roles/permissions, retention/audit storage/external logging, backup/restore and monitoring implications. Added Manuals-Doc/capture/capture_tm_manual.py driving a disposable seeded instance and regenerated 21 synthetic screenshots plus manifest-backed SHA-256 provenance in Screenshot-Index; finalize also annotated historical frames whose chrome or primary subject is superseded and fixed one Markdown paragraph split. tests/test_tm_manual_docs.py guards required prose, embeddings, hashes and capture provenance. Print regeneration completed after the final manual edit: User print HTML plus Arktos-Cryosphere-2.9.0-User-Manual.pdf 128 pages/19 outlines and Admin print HTML plus Arktos-Cryosphere-2.9.0-Admin-Manual.pdf 102 pages/34 outlines. CHANGELOG and tracker updated; no schema migration. External heavyweight verification PASSED 2026-12-26T08:10:22+01:00 before only the finalize documentation formatting/provenance annotation: py_compile of the two changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1090 passed in 1062.80s with 158 warnings limited to pre-existing deprecation/test-collection categories, and memory-capped SonarLint scanned 515 files with 0 file errors, no Major-or-higher findings and no findings in the two changed Python files; four scan-wide gate-passing Minor/Low python:S7504 diagnostics remain in unchanged audit-integrity, ingest, operational-log-integrity and API files. Post-annotation focused memory-capped pytest passed 4 tests in 0.17s and the memory-capped print build completed again. Caveats: screenshots are synthetic seeded single-browser Chromium evidence at 1366x850 in light theme rather than multi-browser or pixel-diff evidence; print HTML/PDF outputs are generated release artifacts outside version control; migration evidence is fresh SQLite although no migration was added. No known in-scope documentation gap. |
| T117 | DOCS: update data-flow diagrams — cross-module Drumlin/Firn flows, audit chain, signatures, reports | done | 3 | Done: administrator data-flow diagrams finalized. Main diagram now covers core Drumlin stores, manual execution/correction ordering, linked Firn tm_trigger queueing and signed/automatic result intake; added audit-chain, electronic-signature, result-intake and report/export Mermaid source plus PNG pairs with implementation-checked entity and flow names, byte-identical Admin Manual embedding, rendered provenance captions and Screenshot Index renderer documentation. CHANGELOG, implementation tracker and print editions updated; User PDF 128 pages/19 outlines and Admin PDF 105 pages/34 outlines regenerated. No runtime or schema migration change. External heavyweight verification PASSED 2026-12-26T10:37:16+01:00: py_compile of the changed Python test file, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1091 passed in 981.21s with 158 warnings limited to pre-existing deprecation/test-collection categories, and memory-capped SonarLint scanned 515 files with 0 file errors, no Major-or-higher findings and no findings in the changed Python file; four scan-wide gate-passing Minor/Low python:S7504 diagnostics remain in unchanged pre-existing files. Caveats: diagrams are explanatory generated documentation, not exhaustive schema diagrams or executable validation evidence; visual evidence is the committed headless-Chromium/Mermaid render rather than manual multi-browser pixel review; generated print HTML/PDF files are release artifacts outside version control; migration evidence is fresh SQLite although no migration was added. No known in-scope documentation gap. |
| T118 | DOCS: editorial reorganization of the 2.9.0 changelog — group the 80 accumulated entries into proper Added/Changed/Fixed sections | done | 3 | Done: 2.9.0 changelog editorial reorganization finalized. The unreleased section now groups 86 accumulated top-level entries into 34 release-reader entries under Added, Changed, Removed, Fixed and Security; rename, UI polish, integrations, versioning, audit, validation, documentation and static-analysis increments are nested by feature area, and the large Drumlin overview remains one module entry with projects/specification, planning/execution and reporting/exchange subgroups. Internal requirement/task identifiers, test-count or migration-name archaeology and transitional rename-tier wording were removed, the final rename identity contradiction corrected, and user-visible facts preserved; exact continuation comparison found only intentional editorial rewordings among long original fragments. Added focused tests/test_tm_changelog.py and updated the implementation tracker. Implementation feedback passed py_compile, git diff --check and memory-capped focused pytest 4 passed in 0.18s. External heavyweight verification PASSED 2026-12-26T18:57:17+01:00: py_compile of tests/test_tm_changelog.py, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1095 passed in 988.04s with 158 warnings limited to pre-existing deprecation/test-collection categories, and memory-capped SonarLint scanned 516 files with 0 file errors, no Major-or-higher findings and no findings in the changed Python test; four scan-wide gate-passing Minor/Low python:S7504 diagnostics remain in unchanged audit-integrity, ingest, operational-log-integrity and API files. No runtime or schema migration change. Caveats: editorial merge faithfulness is supported by exact fragment comparison and focused regression assertions rather than independent human copy-editing; migration-chain evidence is fresh SQLite although no migration was added. No known in-scope documentation gap. |
| T119 | FINAL-REGRESSION: full end-to-end regression of the packaged build on a fresh Ubuntu LTS VM — every function and every setting | done | 2 | LINUX FINAL REGRESSION COMPLETE on packaged Arktos Cryosphere 2.9.0 (commit 3e0c7b80c01d8a53f6bafda198bade369ec7bfcb) in disposable multipass VM to-regress-linux (Ubuntu LTS, destroyed after run, no residue). Coverage: 1388 inventory rows, PENDING 0 — PASS 187 live-verified, AUTOMATED 1199 via packaged pytest regression body, FAIL 2 rows tracing to registered defects. Live evidence: L0 install/init/start/lifecycle, backup/restore, L1 per-key settings cycle (invalid-rejection/save/restart/persist/audit/restore), full Playwright e2e green on chromium AND firefox (46 passed 1 skipped each incl. TLS/websocket/buildbot/worker flows), security spot-check PASS (CSRF/referer, unauth 401/302, secret redaction incl. audit rendering, CSP), GX operational verification 17/17 PASS, 76-route screenshot crawl clean. Packaged-source regression on the VM payload: TM core chunked TOTAL 1037 passed 6 failed 18 errors — every failure/error classified as source-tree harness mismatch (examples/ and build-scripts/ assets absent from install payload), no product defect; security files 134 passed; firn files 360 passed (failures/errors all harness artifacts: playwright binaries absent, pre-reason-protocol tests). DEFECTS REGISTERED: D-LNX-001 major — System/Network Save address HTTP 500 TypeError Choices cannot be None; D-LNX-002 minor — /api/v1/ping empty version; D-LNX-003 minor — legacy TestOrchestrator naming in certificate identity and Server header; D-LNX-004 major — buildbot worker issue-bb-secret form lacks reason input, mandatory-reason protocol makes UI unusable; D-LNX-005 major-family — audit classifier maps legacy event keys onto mandatory-reason codes while approve-hostkey and other forms lack reason inputs. Repository guard start/end EXACT MATCH (HEAD unchanged, tree identical). Evidence zip ~/regression-2.9.0/linux-evidence-2.9.0.zip sha256 770b6309dd6dc98e6c09f2636f4c58a85222f1aa1bf2481821ba3cb306ec2b63; folder ~/regression-2.9.0/linux/ incl. results-matrix.md, coverage-report.md, defects.md, inventory.md. Honest gaps in coverage-report.md: parameterized route rows covered at suite level not endpoint-level provenance; per-field live settings cycle executed for representative keys; validation-pack scale/migration timing figures not re-measured. |
| T122 | FIX: Windows build payload-completeness gate mishandles dotted distribution names (jaraco.functools) — blocks all Windows installer production | done | 3 | Done: Windows payload-completeness gate fixed and pipeline-proven. Requirement and artifact names now canonicalize runs of hyphen/underscore/dot separators to one underscore-safe key; dist-info names parse exact distribution metadata, one-level namespace layouts such as jaraco/functools and single-module .py distributions are recognized, and exact matching prevents flask/flask_cors prefix false positives without weakening missing-package detection. Regression coverage exercises dotted inline-comment requirements, dashed names, namespace layouts, module files, genuinely missing packages and prefix false positives. Repair also fixed the unrelated external blocker in projects-directory geometry by giving mixed-size count and label flex items one fixed line box; browser selection determinism itself remains T123. Implementation/repair feedback: py_compile passed; dependency maintenance 7 passed; changelog 4 passed; tests/test_tm_ui_projects.py 13 passed under default Chromium 145, with the geometry case also passing under Playwright-pinned headless-shell Chrome 156; all 58 vendored runtime wheels extracted to missing=[] and the local installed-package shape matched 58/58. External heavyweight verification PASSED 2026-12-27T09:39:07+01:00 after one pre-repair Chromium-145 geometry failure: py_compile, Jinja parse, fresh-SQLite migration chain, regression core 1097 passed in 1042.96s with 158 warnings limited to pre-existing deprecation/test-collection categories, and SonarLint scanned 516 files with 0 file errors and no Major-or-higher findings; four gate-passing Minor/Low python:S7504 diagnostics remain in unchanged pre-existing files. Finalize row-specific build proof: memory-capped TO_BUILDBOT_INTERNAL_BUILD=1 Windows pipeline in a disposable dirty worktree completed rc=0, passed payload completeness with 58 requirement packages plus buildbot runtime and 401,511,127 bytes staged, compiled arktos-cryosphere-2.9.0-windows-amd64-setup-UNSIGNED.exe at 187,144,103 B sha256 f7f8feee9fbfd0bcfd44eaa82cee0c8db12f9eb4584b8d1104284f0750540fbe, and compiled the corresponding-source archive sha256 28cb120aaa0761e1d5a8a4ec927dd282a410614ff327c8ab83591a3abe37196e; small log/manifest evidence is preserved at ~/regression-2.9.0/windows/T122-postfix-build-proof. Caveats: the proof build used HEAD 83d3ab5e64a2 plus the then-uncommitted T122 diff, so it validates the code path but is not an exact-final-commit release artifact; the installer is unsigned/internal-test-only and was not installed or executed on Windows; full Windows VM regression remains T120. No schema migration or remaining in-scope functional gap. |
| T123 | FIX: browser geometry regression test fails under Chromium 145 — environment-dependent browser selection makes UI tests non-deterministic | done | 3 | Done: deterministic browser regression execution finalized. Root cause finding: the 2 px project-count delta was a genuine Chromium 145 rendering difference in baseline-aligned mixed-size count and label line boxes, and the product line-box repair landed in T122; the remaining defect was harness selection, which scanned PATH and reverse-sorted arbitrary shared Playwright cache entries. Shared tests/browser_utils.py now launches the browser revision managed by the installed Playwright package by default, removes ambient PATH and cache probing, validates TO_TEST_BROWSER_EXECUTABLE as the only controlled override, and preserves the missing-managed-browser skip without falling back to another binary. The four live geometry and interaction regressions in projects, sidebar scroll, tree-selection scroll and specification dragging use the shared launcher; tests/test_tm_browser_selection.py pins default selection, explicit override validation, missing-browser skip behavior and the absence of ambient-browser scanning. Repair refactored exception assertions after the first SonarLint pass found python:S5778. Implementation and repair feedback recorded by the prior phases: py_compile passed, browser-selection tests 7 passed, changelog tests 4 passed, live-browser regressions passed under both Playwright-managed Chrome 156.0.8078.4 and explicit Chromium 145.0.7632.6 (projects 13, sidebar 2, tree scroll 2 and drag 17 in each mode), and an empty PLAYWRIGHT_BROWSERS_PATH probe reached the managed-browser skip. Final external heavyweight verification PASSED 2026-12-27T11:01:04+01:00: py_compile of 6 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1104 passed in 981.81s with 158 warnings limited to pre-existing deprecation and test-collection categories, and memory-capped SonarLint scanned 518 files with 0 file errors, no Major-or-higher findings and no findings in changed Python files; the scan-wide four gate-passing Minor/Low python:S7504 diagnostics remain in unchanged pre-existing files. No schema migration, Delta tracker row or user-documentation change was needed because this is QA-harness behavior. Caveats: browser evidence is headless Chromium interaction and geometry rather than multi-browser or pixel approval, cross-version evidence covers the two stated versions rather than every browser or OS, and migration-chain evidence is fresh SQLite although no migration was added. No known in-scope functional gap. |
| T120 | FINAL-REGRESSION: full end-to-end regression of the packaged build on a fresh disposable Windows VM | done | 3 | WINDOWS FINAL REGRESSION COMPLETE on packaged Arktos Cryosphere 2.9.0 commit dc2451a56c72b7ee48c6bd48f4ded52d58a7c46a; installer arktos-cryosphere-2.9.0-windows-amd64-setup-UNSIGNED.exe sha256 97b8dac7aa4ab17fd1b0ce6b518326dbacde3aaf6d0df3dd9a8f5ffadc1b257e, hash verified before install/reinstall/upgrade. Disposable Windows Server 2022 VM t120-win01 (10.0.20348, PowerShell 5.1.20348.1, Python 3.12.10) was used and then undefined; VM qcow2 absent and virsh list has no residue. Coverage: results-matrix.md has 1406 terminal rows, PENDING/BLOCKED 0 — PASS 198 live-verified, AUTOMATED 1195 suite-level packaged/browser rows, FAIL 13 defect rows; terminal inventory-row assignment 1406/1406 (100%), with suite-level provenance caveats documented in coverage-report.md. W1-W16 and W18 PASS, including pytest/Robot sequential and parallel, cancellation, worker connection loss retry-blocked/UNKNOWN/no relaunch, racing cancel, capacity FIFO, schedule, artifact downloads, webhook, spaced paths, reboot/service-account execution, CSV/NDJSON/timezone evidence and licensing matrix. Playwright chromium and firefox both 42 passed 1 skipped; focused chromium flows 04/05/06/07 passed. Packaged TM pytest raw outcomes 1053 passed/25 failed/18 errors/8 skipped, with failures classified in tm-chunk-results-full/CLASSIFICATION.md; only 5 outcomes are product-defect evidence. UNRESOLVED DEFECTS: D-WIN-002 major false backwards-clock audit anomalies on equal Windows clock ticks; D-WIN-003 major TM filesystem storage keys use backslashes; D-WIN-004 major 2.8.2-to-2.9.0 upgrade preserves seeded rows/secrets but leaves Buildbot settings/master config pointed at deleted legacy paths so Buildbot does not run; D-WIN-005 major backup/restore omits Drumlin module settings and TM data despite working TOBK mechanics; D-WIN-006 minor tray red dot while worker Running; D-WIN-007 minor legacy TestOrchestrator cert/Server naming; D-WIN-008 minor empty /api/v1/ping version; D-WIN-009 major Network address save HTTP 500. D-WIN-001 build-gate defect was fixed by T122 before the final artifact. Same-version uninstall/reinstall preserved database/secrets/tasks; service stop/start/restart and reboot recovery pass, with manual recovery required after a killed web process noted as a caveat. Repository guard start/end excluding timestamps is identical. Evidence folder ~/regression-2.9.0/windows/; final zip ~/regression-2.9.0/windows-evidence-2.9.0.zip sha256 a80393f063f9b42cea0cc270449c95ad1d3d78c35106eeae67077cc6891acd5f, structural testzip pass and sidecar hash match recorded in ~/regression-2.9.0/windows-final-zip-verification.txt. Process caveat recorded in vm-cleanup-summary.txt: virsh remove-all-storage also removed the reusable Windows Server evaluation ISO attached to the disposable VM; this is transparent but externally reproducible media, not product evidence. |
| T121 | FINAL-REGRESSION: produce the consolidated release-readiness report ~/regression-2.9.0/REPORT.md from the Linux and Windows evidence | done | 6 | Done: regenerated consolidated release-readiness report outside the repository at ~/regression-2.9.0/REPORT.md sha256 98cd0a9747d73fbd2ba6d2ecafa1d491a2c12998586da4273c6899c50dc119a1, sidecar matches. The report freshly consolidates final T119 Linux evidence at commit 3e0c7b80c01d8a53f6bafda198bade369ec7bfcb and final T120 Windows evidence at commit dc2451a56c72b7ee48c6bd48f4ded52d58a7c46a, covering release/deployed-revision identity, final controller and portal worker artifact/input hashes, VM details, archive integrity, Linux 1388/1388 terminal rows and Windows 1406/1406 terminal rows, W1-W18 detail, the complete defect register with severity/reproduction/OS-specificity, worker-onboarding evidence reconciliation, Linux-versus-Windows differences and verbatim repository guard outputs. Recommendation is clearly NOT READY because major unresolved defects affect network settings, worker-onboarding UI, Windows upgrade, backup scope, audit clock handling and storage keys, and because packaged Linux evidence is not at the same final commit as Windows. Memory-capped row validation passed: 134137 bytes, sha256 98cd0a9747d73fbd2ba6d2ecafa1d491a2c12998586da4273c6899c50dc119a1, Linux 187 PASS/1199 AUTOMATED/2 FAIL, Windows 198 PASS/1195 AUTOMATED/13 FAIL, 10 Linux and 14 Windows areas, links/archives/artifact hashes/guards OK. External verification PASSED 2026-12-27T17:03:12+01:00: Jinja parse and fresh-SQLite migration chain passed, regression core 1104 passed in 1028.41s with 158 warnings limited to pre-existing deprecation/test-collection categories; syntax and SonarLint gates skipped because no Python file changed. Caveats: report-only row intentionally changed no product source, docs, changelog or tracker; Linux package tested at 3e0c7b80 while Windows final package tested at dc2451a56c72, so exact-final-commit cross-platform packaged evidence remains incomplete; AUTOMATED rows are suite-level evidence with documented provenance caveats; no new product execution was performed by consolidation. |
| T124 | DOCS: complete manual overhaul — recapture EVERY screenshot from the current build, rewrite every stale section, document all new functions in detail | done | 3 | Finalized complete manual overhaul: all 112 unique embedded User/Admin manual images are covered by the 2026-12-27 overhaul manifest with SHA-256 provenance, current_ui true, no missing files, no hash mismatches and no unembedded frames. Manuals were rewritten for current 2.9.0 Firn/Drumlin/admin workflows; print editions regenerated after final image corrections (User 113 pages/19 outlines, Admin 106 pages/34). Implementation also fixed the duplicate release-detail helper regression and repaired the SonarLint scanner for newest-extension/on-demand-analyzer environments. External heavyweight verification PASSED 2026-12-27T19:59:32+01:00: py_compile of six changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1113 passed in 980.88s (158 pre-existing deprecation/test-collection warnings), SonarLint 518 files with 0 file errors, no Major-or-higher findings and no findings in changed Python files; scan-wide gate-passing findings were four Minor/Low python:S7504 diagnostics in unchanged files plus one pre-existing blocker secrets:S6693 test SSH-key finding in tests/test_infra.py outside changed-file gate scope. Finalize corrected and regenerated nine synthetic terminal/illustration frames with explicit illustrative labels and accurate current/legacy names, rebuilt manifest/index, and decoupled the print-rendering regression from ignored generated print HTML by rendering to a temporary path, then passed focused checks: manual docs plus changelog 14 passed in 0.52s, scanner tests 12 passed in 0.14s, py_compile, 112/112 manifest audit and git diff --check. Caveats: synthetic seeded single-browser Chromium 1366x850 light-theme evidence, not customer/multi-browser/pixel-diff evidence; terminal/report frames are generated renders; manual sampling is a documented visual sample only; source checkout lacks release-built worker installer binaries so the manual documents that boundary; print HTML/PDF artifacts are outside version control; migration evidence is fresh SQLite although no schema migration was added. |
| T125 | FIX (major, both OS): Network address save fails with HTTP 500 — D-LNX-001/D-WIN-009 | done | 2 | Done: fixed HTTP 500 by constructing AddressForm through a shared helper that populates detected candidate choices before validation on GET render and POST save; candidate/manual precedence and mandatory reason auditing unchanged. Regression tests cover valid manual/candidate saves plus invalid-host and unknown-candidate rejection with settings unchanged; sweep found all other dynamic-choice forms populated before validation. External verification PASSED 2026-12-28T12:55:18+01:00: py_compile, all-template Jinja parse and fresh-SQLite migration chain passed; memory-capped regression core 1114 passed in 953.21s with 158 warnings limited to pre-existing deprecation/test-collection categories; SonarLint scanned 518 files with 0 file errors and no findings in the two changed Python files, while scan-wide gate-passing findings remain four Minor/Low python:S7504 diagnostics in unchanged pre-existing files plus one pre-existing blocker secrets:S6693 test SSH-key finding in tests/test_infra.py outside the changed-file gate scope. Caveats: route tests stub host-interface detection and Caddy apply and use Flask test-client evidence rather than live NIC/Caddy, browser-pixel or fresh packaged Linux/Windows VM evidence; migration evidence is fresh SQLite although no schema migration was added. |
| T126 | FIX (major, both OS): worker password issuance and SSH host-key approval impossible through the UI — missing mandatory reason inputs — D-LNX-004/D-LNX-005 | done | 4 | Done: SSH host-key approval and Buildbot worker password issuance now use the shared audited confirmation step and pass real rendered-form postbacks with mandatory reasons, while missing reasons still return HTTP 400 without mutation. The product-wide sweep also closed missing reason collection on PostgreSQL save/test/initialize/migrate/activate/abandon controls, release status changes, storage-destination creation/edit, capture-policy saves, custom-field retirement and shared report-filter deletion; the unsaved storage probe remains a non-save diagnostic with server-side parsing authoritative. Regression coverage added a 57-endpoint AST/template mandatory-reason scan, explicit multiplexed/implicit-form manifest, rendered-form postbacks for both original infrastructure flows plus custom-field retirement/report-filter deletion, and corrected template lint. No schema migration or product-Python change was needed. External verification PASSED 2026-12-28T15:26:50+01:00: py_compile of the two changed Python test files, all-template Jinja parse, fresh-SQLite migration chain, regression core 1119 passed in 920.76s with 162 pre-existing deprecation/test-collection warnings, and memory-capped SonarLint scanned 518 files with 0 file errors/no findings in the two changed Python files; scan-wide gate-passing findings remain four Minor/Low python:S7504 diagnostics in unchanged pre-existing files plus one pre-existing blocker secrets:S6693 test SSH-key finding in tests/test_infra.py outside changed-file scope. Focused repair checks passed 9 reason-confirmation tests and 5 template-lint tests. Caveats: evidence is Flask-test-client/server-rendered markup plus AST/template contracts, not live browser/pixel or fresh packaged Linux/Windows VM evidence; multiplexed/implicit forms rely on the explicit manifest; migration evidence is fresh SQLite although no schema migration was added. |
| T127 | FIX (major, cross-platform): backup/restore omits Drumlin module settings and TM data — D-WIN-005 | done | 3 | Done: backup format v2 covers all 69 tm_* tables within 83 restorable core+TM sections in FK-safe order, including module settings, exact object identities and immutable execution sequences; local-default attachment/generated-document/object-baseline bytes are embedded with checksums, incomplete v2 payloads are refused, pre-coverage v1 backups remain restorable with replace-mode TM carry-forward, and TM tokens revoke on restore. External verification PASSED 2026-12-28T17:17:41+01:00 after repair of duplicate-literal Sonar findings: py_compile, all-template Jinja parse, fresh-SQLite migration chain, regression core 1125 passed in 929.03s with 162 pre-existing deprecation/test-collection warnings; SonarLint scanned 519 files with 0 file errors and no findings in the 4 changed Python files, while scan-wide gate-passing findings remain four Minor/Low python:S7504 diagnostics in unchanged files plus one pre-existing blocker secrets:S6693 test SSH-key finding outside changed-file scope. Finalize review confirmed 69/69 metadata TM tables mapped exactly once and 0 backwards internal FK ordering edges; focused documentation/changelog checks passed 14 tests in 0.98s. Caveats: bounded JSON format hard-fails above 64 MiB payload/archive or 100k rows/section; non-default storage object bytes remain infrastructure-backup responsibility; evidence is service-level Flask/SQLite regression, not packaged Linux/Windows VM, live-browser/multi-host or PostgreSQL restore; filesystem object writes cannot join the DB transaction although validation-before-write prevents committed metadata for unverified bytes. |
| T128 | FIX (major, Windows): 2.8.2→2.9.0 upgrade leaves Buildbot pointed at deleted legacy paths — D-WIN-004 | done | 2 | Done: canonical pre-rename install-path migration rewrites persisted operational references rather than relying on Linux compatibility links: recursive database settings JSON (including nested previous_good_config), master/local/dispatcher buildbot.tac basedirs, targets.json, operator-preserved env entries and Windows/Linux canonical install layouts; Windows legacy task registrations are removed and Arktos task launchers recreated, while the installer now aborts unless the real PB/WWW TCP listeners open and Linux readiness probes the same sockets; remote-worker setup recreates a tac whose basedir drifted across the rename. External verification PASSED 2026-12-28T18:19:17+01:00: py_compile of all 8 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1134 passed in 926.30s with 162 pre-existing deprecation/test-collection warnings, and memory-capped SonarLint scanned 519 files with 0 file errors and no Major-or-higher findings in the 8 changed Python files; scan-wide gate-passing findings remain four Minor/Low python:S7504 diagnostics in unchanged pre-existing files plus one pre-existing blocker secrets:S6693 test SSH-key finding in tests/test_infra.py outside changed-file scope. Focused implementation evidence additionally passed 23 service-rename tests plus 4 changelog tests in 2.63s. Caveats: no packaged Windows VM upgrade rehearsal, compiled NSIS installer execution, or live post-upgrade Buildbot build execution was performed — Windows evidence is static installer contract plus stdlib listener/socket and path-rewrite regression coverage; Linux evidence is service-level rather than packaged VM; migration evidence is fresh SQLite although no schema migration was needed; only canonical install layouts are rewritten, not arbitrary custom directory layouts. |
| T129 | FIX (major, Windows): equal clock ticks create false backwards-clock audit anomalies — D-WIN-002 | done | 2 | Done: audit-clock comparison now treats only strictly earlier server time as backwards movement; equal ticks are retained as equal UTC evidence ordered by gap-free sequence/hash linkage, eliminating false audit.clock_anomaly rows, critical operational-log noise and sequence consumption while genuine backwards movement still creates the chained anomaly and alarm. Regression coverage freezes repeated equal ticks and proves same timestamps, consecutive sequence/direct hash linkage, no anomaly rows/logs and chain verification; the strict-backwards regression remains. External verification PASSED 2026-12-28T19:25:03+01:00: py_compile of the 2 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, regression core 1135 passed in 924.26s with 162 pre-existing deprecation/test-collection warnings, and memory-capped SonarLint scanned 519 files with 0 file errors/no findings in the 2 changed Python files; scan-wide gate-passing findings remain four Minor/Low python:S7504 diagnostics in unchanged pre-existing files plus one pre-existing blocker secrets:S6693 test SSH-key finding in unchanged tests/test_infra.py outside changed-file scope. Focused implementation checks passed 12 audit-integrity, 49 audit-foundation, 8 alarm and 4 changelog tests plus git diff --check. No schema migration. Caveats: equal ticks were simulated by monkeypatching utcnow in Linux service-level tests, not measured on native Windows or a packaged VM; migration evidence is fresh SQLite although no schema migration was needed. |
| T130 | FIX (major, Windows): TM filesystem object keys use backslashes — D-WIN-003 | done | 2 | Done: filesystem object keys are portable forward-slash logical identifiers at the shared storage boundary; legacy Windows backslash spellings remain readable/deletable/migratable/restorable, orphan inventory compares canonical keys, local attachment/document/backup path helpers resolve portable keys, and backup restore canonicalizes TM storage metadata while refusing representation-only collisions before row insertion or file writes. External verification PASSED 2026-12-28T21:21:01+01:00: py_compile of all 8 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, regression core 1143 passed in 992.02s with 162 pre-existing deprecation/test-collection warnings, and memory-capped SonarLint scanned 520 files with 0 file errors/no findings in the 8 changed Python files; scan-wide gate-passing findings remain four Minor/Low python:S7504 diagnostics in unchanged files plus one pre-existing blocker secrets:S6693 test SSH-key finding in tests/test_infra.py outside changed-file scope. Focused implementation feedback passed the portable-key regression, storage-destination, backup/restore, attachment, document and changelog test files plus git diff --check. No schema migration; pre-existing rows are tolerated rather than rewritten in place. Caveats: separator behavior is regression-tested in Linux service-level coverage, not on native Windows or a packaged VM, and no live external/mounted destination rehearsal was needed for this filesystem-key boundary fix. |
| T131 | FIX (minors batch): ping version empty, legacy cert/Server naming, tray red dot, missing extension example, packaged-test reason protocol — D-LNX-002/003/006/007, D-WIN-006/007/008 | done | 3 | Done: packaged-install minor defect batch finalized. /api/v1/ping and flask diag deployed-revision evidence now fall back to per-build stamped release/release.json when VERSION/BUILD markers are absent, exposing real version/build consistent with /healthz; release.json is required payload. Generated local CA/leaf certificates and the Cheroot Server header use Arktos Cryosphere; existing certificates remain valid and roll over only on deliberate regeneration/replacement, documented in the Administrator Manual. The Windows tray watcher survives the pre-visible startup window, refreshes without double-dotting the base icon and exits after visibility loss/Quit. examples/extensions/tm_example_extension is included by the Linux bundle, shared payload contract and Windows staging under payload gates. Shipped project-access/secret-scope/retention tests submit >=10-character audit reasons. The Sonar repair extracted deploy-info helpers and removed manual global module mutation after first-pass findings. Focused feedback: tests/test_tm_minor_regressions.py 11 passed, validation-support 22 passed, product-rename-packaging 8 passed, changelog 4 passed; the finalize changelog-only addition rechecked changelog 4 passed in 0.19s. External verification PASSED 2026-12-28T23:03:25+01:00: py_compile of 12 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1154 passed in 998.30s with 162 pre-existing deprecation/test-collection warnings, and memory-capped SonarLint scanned 521 files with 0 file errors/no Major-or-higher findings in the 12 changed Python files; scan-wide gate-passing leftovers are four Minor/Low python:S7504 diagnostics in unchanged files plus one pre-existing blocker secrets:S6693 in unchanged tests/test_infra.py outside changed-file scope. No schema migration. Caveats: packaging evidence is source/contract-level; no fresh Linux/Windows VM install, compiled installer execution or live tray run was performed; tray lifecycle was tested with a Linux fake pre-visible icon rather than native Windows; existing-certificate coexistence is documented but was not rehearsed in a packaged VM. |
| T132 | FIX+DOCS: first password-change screen layout is broken — fix alignment in the product, then recapture the manual frames | done | 2 | Done: bootstrap forced and normal change-password screens now share the branded split-panel sign-in shell with natural reading order, aligned labels/inputs/action, contained validation errors/flashes and mobile stacking. Sign-in input collision with the curved brand panel was confirmed as a real clipping defect and corrected while retaining the design. Chromium coverage verifies 1366/800/769px clearance, order, geometry, error state, normal flash and 390px stacking. Capture pipeline auth-refresh recaptured all 5 affected embedded auth frames; Screenshot Index/manifest provenance updated; print PDFs regenerated (User 113 pages/19 outlines, Admin 107 pages/34). External verification PASSED 2026-12-29T00:46:07+01:00: py_compile of 4 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, regression core 1157 passed in 947.95s with 162 pre-existing warnings, and memory-capped SonarLint scanned 522 files with 0 file errors/no findings in the 4 changed Python files; scan-wide gate-passing leftovers remain four Minor/Low python:S7504 diagnostics in unchanged files plus one pre-existing blocker secrets:S6693 in unchanged tests/test_infra.py outside changed-file scope. Focused implementation checks passed browser tests 3, manual docs 10, changelog 4; finalize confirmed generated PDF page/outline counts. No schema migration. Caveats: seeded headless-Chromium light-theme geometry rather than multi-browser pixel diffs; print artifacts are generated/ignored outside version control; migration evidence is fresh SQLite although no migration was needed. |
| T133 | QUALITY: full-codebase SonarLint sweep after the defect-fix batch — fix all findings, refresh the justified baseline | done | 3 | Done: whole-codebase SonarLint sweep finalized. The pre-fix 522-file scan had 4 minor/low python:S7504 findings plus 1 blocker secrets:S6693; all were fixed rather than baselined. Audit/operational verification registries and ingest/TM API rate windows collect expired keys before post-iteration deletion; the SSH CRLF regression uses a generated disposable RSA key and proves the LF-normalized stored key parses. First external verification exposed one repair-induced critical python:S3776 in ingest rate limiting; repair extracted pruning/bucket helpers, with no scanner weakening and no baseline entry. tools/sonar-baseline.json remains empty. Final external verification PASSED 2026-12-29T02:09:20+01:00: py_compile of 6 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, regression core 1157 passed in 949.89s with 162 pre-existing warnings, and memory-capped SonarLint scanned 522 files with 0 file errors and 0 diagnostics. Focused implementation feedback: memory-capped tests/test_tm_resource_lifecycle.py 33 passed, tests/test_tm_changelog.py 4 passed, generated-key parse smoke passed. No schema migration. Caveats: static analysis covers the configured Python scan roots rather than runtime/platform behavior; warnings are pre-existing deprecation/test-collection noise; migration evidence is fresh SQLite although no migration was needed. |
| T134 | FINAL-REGRESSION confirmation: full Linux VM regression re-run at the final post-fix commit | done | 2 | Done: Linux confirmation regression finalized at exact pinned commit b70c2f57e2858e7caef7ec648e4065af55d3ad5a on a disposable Ubuntu 26.04.1 LTS Multipass VM. Matrix 1463 inventory rows all executed-mapped: 211 PASS, 1251 AUTOMATED, 1 FAIL, 0 BLOCKED/PENDING; coverage 1463/1463. T119 fixed defects re-verified fixed at this commit, including Linux backup-v2 scope. New defects: D-LNX-008 major failed-discovery NameError in gitsync failure preservation and D-LNX-009 minor SQLite downgrade constraint failure. Final browser runs: Chromium 46 passed/1 skipped/0 failed/errors and Firefox 46 passed/1 skipped/0 failed/errors out of 47 tests each; framework-cell repair run 25 passed. Packaged TM core 1150 passed/7 skipped/0 failed/errors; Firn non-TM failure/error inventory is fully classified in defects.md and coverage-report.md. Evidence zip ~/regression-2.9.0-confirm/arktos-cryosphere-2.9.0-linux-confirmation-evidence.zip sha256 8d1babac0690ced1a8e8c9971795da3a24b317404e95ff24d550d90378173a71; finalize corrected only the coverage-report Ubuntu-version typo and regenerated the manifest/archive, preserving the pre-correction archive at sha256 b5eee10a9d643c1bfe28571b6eb9629b08c2ccbf44d3cfafc505497a90494cd1. VM deleted/purged with no VM row, qemu process or SSH tunnel residue. External verification PASSED 2026-12-29T16:58:03+01:00: Jinja parse, fresh-SQLite migration chain and regression core 1157 passed in 937.54s; Python syntax and SonarLint gates skipped because no Python files changed. Caveats: not release-ready because D-LNX-008 remains major and D-LNX-009 minor; parameterized route/API coverage is suite-level rather than per-endpoint provenance; per-field live settings cycles were representative plus TM editable groups, with remaining keys covered by packaged regression evidence; Delta scale timings were not remeasured; browser execution used the documented test-only modal-reason overlay; evidence covers Ubuntu 26.04.1 LTS x86_64 only. |
| T135 | FINAL-REGRESSION confirmation: full Windows VM regression re-run at the same final post-fix commit | done | 2 | Done: Windows confirmation regression finalized at exact pinned commit b70c2f57e2858e7caef7ec648e4065af55d3ad5a on a disposable Windows Server 2022 Standard Evaluation 10.0.20348 amd64 VM t135-win01 (PowerShell 5.1.20348.558, system Python 3.12.10, product Python 3.12.7), after verifying it matched T134. Installer arktos-cryosphere-2.9.0-windows-amd64-setup-UNSIGNED.exe sha256 2956010acae7fcd74bbb880b9bdb7abe7597bbacfe52641f313c5df48171c329; payload completeness passed with 58 requirement packages plus Buildbot runtime. Matrix 1481 inventory rows all terminal-mapped: 226 PASS live/targeted, 1250 AUTOMATED suite-level, 5 FAIL, 0 BLOCKED/PENDING; coverage 1481/1481 (100%). W1-W16 and W18 passed; W17 failed. Chromium final 41 passed/2 skipped/0 failed plus 3 backup-repair passes; Firefox first run 19 failed/22 passed/2 skipped and rerun after web restart 14 failed/27 passed/2 skipped because D-WIN-011 killed Cheroot. Packaged TM/core chunks had 1122 passed/25 failed/2 errors/8 skipped of 1157, with all non-passing outcomes classified and only D-WIN-012 a genuine product defect. Fixed-defect confirmations: D-WIN-002, D-WIN-003, D-WIN-005, D-WIN-007 fresh-certificate/header scope, D-WIN-008 and D-WIN-009. Still open or new: D-WIN-004 upgrade family not cleanly fixed, D-WIN-006 tray status failure, D-WIN-010 major unassisted-upgrade failure on the legacy absolute master.cfg symlink, D-WIN-011 major Cheroot WinError 10022 portal death, D-WIN-012 minor cp1252 manual-print decode failure; cross-platform D-LNX-008/009 carried forward. Evidence zip ~/regression-2.9.0-confirm/arktos-cryosphere-2.9.0-windows-confirmation-evidence.zip sha256 488ee9ee99a35e79085ec5b55f9c1cbe5381c002fdd620556b6bc79920b3b19c; finalize verified the sidecar hash and unzip structural test with no errors. VM destroyed/undefined, disk/generated ISO/control pool removed, no domain/qemu residue. External verification PASSED 2026-12-30T00:03:54+01:00: Jinja parse, fresh-SQLite migration chain and regression core 1157 passed in 955.29s; Python syntax and SonarLint gates skipped because no Python files changed. Caveats: not release-ready because D-WIN-010/D-WIN-011 are major and D-WIN-004/D-WIN-006/D-WIN-012 plus cross-platform D-LNX-008/009 remain; strict repository guard byte comparison mismatched after external .devin bookkeeping commits changed HEAD, forensically limited to task bookkeeping with no product file changes and tested scratch/artifact pinned to b70c2f57e2858e7caef7ec648e4065af55d3ad5a; route/API rows are suite-level rather than per-endpoint provenance; settings depth was representative plus automated coverage rather than mutation of every generated operational key; the Windows VM did not run the separate full non-TM packaged pytest body Linux ran; Delta scale timings were not remeasured; post-repair upgrade evidence proves preservation/service behavior only, not clean unassisted-upgrade success; evidence covers one unsigned internal-test Windows Server 2022 amd64 artifact. |
| T136 | FINAL-REGRESSION: regenerate the consolidated release-readiness report from confirmation evidence | done | 2 | Done: regenerated consolidated confirmation release-readiness report outside the repository at ~/regression-2.9.0/REPORT.md sha256 b163172989f192cb116153ad1f68c3785f10bedd16b58e6d15fccd1c557b8962, sidecar matches. The report freshly consolidates T134 Linux and T135 Windows confirmation evidence, both at exact commit b70c2f57e2858e7caef7ec648e4065af55d3ad5a, and includes uniform release/deployed-revision identity, final controller/portal-worker artifact and input hashes with sizes, VM details, evidence-archive integrity, per-OS coverage/result tables, original-defect resolution status, open-defect register with severity/reproduction/OS specificity, Linux-versus-Windows differences and verbatim repository guard outputs. Recommendation is clearly NOT READY because major defects D-WIN-010 Windows upgrade symlink migration, D-WIN-011 Cheroot WinError 10022 portal death and D-LNX-008 failed-discovery NameError remain open, D-WIN-004 remains open as the upgrade defect family, minors D-WIN-006/D-WIN-012/D-LNX-009 remain open, and no explicit waivers exist. Superseded report archived at ~/regression-2.9.0/REPORT-superseded-20261227T1645.md sha256 98cd0a9747d73fbd2ba6d2ecafa1d491a2c12998586da4273c6899c50dc119a1 with matching sidecar. Memory-capped report validation passed: 146244 bytes, 2228 lines, 293 markdown links with 0 missing, no control characters, Linux matrix counts 211 PASS/1251 AUTOMATED/1 FAIL and Windows 226 PASS/1250 AUTOMATED/5 FAIL corroborated, Linux archive sha256 8d1babac0690ced1a8e8c9971795da3a24b317404e95ff24d550d90378173a71 and Windows archive sha256 488ee9ee99a35e79085ec5b55f9c1cbe5381c002fdd620556b6bc79920b3b19c matched, guard outputs present and defect-resolution strings present. Artifact validation passed 16/16 hash-and-size checks including both OS controller installers/payloads/buildbot sources/manifests/SHA256SUMS, evidence archives, Windows embedded worker payload copies and both Linux embedded worker members. External verification PASSED 2026-12-30T00:59:52+01:00: all-template Jinja parse passed, fresh-SQLite migration chain passed, regression core 1157 passed in 942.71s with 162 warnings limited to pre-existing deprecation/test-collection categories; Python syntax and SonarLint gates were skipped because no Python files changed. Caveats: report-only row intentionally changed no product source, docs, changelog or tracker per the task directive not to modify the repository beyond task bookkeeping; no new product test execution was performed by this consolidation. |
| T137 | FIX (major): failed-discovery NameError in gitsync failure preservation — D-LNX-008 | done | 2 | Done: discover_project exception handling now commits the actionable failed discovery state instead of raising the secondary undefined-commit NameError, preserving prior inventory and keeping successful Git fetch/clone status separate from inventory validation. Neighboring undefined-name sweep fixed the Behave adapter missing Path import for untitled feature files. Added tests/test_tm_gitsync_failure_preservation.py with 4 regressions covering missing-worktree preservation, clone without Katalon project metadata, framework exception preservation and Behave missing-title discovery. CHANGELOG, tracker and worklog updated. External verification PASSED 2026-12-30T01:43:16+01:00: py_compile of the 3 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, regression core 1161 passed in 946.46s with 162 pre-existing warnings, and SonarLint scanned 523 files with 0 diagnostics/file errors. Implementation feedback also passed focused 4 tests, changelog 4 tests, pyflakes sweep and git diff --check. Caveats: Linux source/test-level evidence only; fresh packaged-VM certification is deferred to T139/T140; failure handling intentionally keeps last-good inventory stale rather than deleting it; migration gate is fresh SQLite although no schema migration was needed. No known functional gap in this row scope. |
| T138 | FIX (minor): SQLite downgrade constraint failure — D-LNX-009 | done | 2 | Done: fixed D-LNX-009 by rebuilding operational_logs in downgrade with constraint-aware Alembic batch migration; neighboring audit-foundation and framework-discovery rollback foreign-key-drop defects corrected. Added tests/test_tm_sqlite_migration_downgrade.py with 3 regressions covering the original operational-log failure shape, rollback chain to j7d8e9f0a1b2, and the framework neighbor. CHANGELOG, tracker and worklog finalized. External verification PASSED 2026-12-30T02:34:28+01:00: py_compile of 4 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, regression core 1164 passed in 950.97s with 208 deprecation/test-collection warnings, and SonarLint scanned 524 files with 0 diagnostics/file errors and 4-file gate scope. Implementation feedback also passed py_compile, focused migration tests 3 passed, changelog tests 4 passed and diff whitespace check. Caveats: SQLite migration-level Linux source/test evidence only; PostgreSQL rollback uses the same Alembic operations but was not live-tested; rollback assertion follows the shipped test boundary rather than claiming every historical revision can downgrade to base; fresh packaged-VM certification is deferred to T139/T140; no new schema migration. No known functional gap in this row scope. |
| T139 | FINAL-REGRESSION certification: full Linux VM regression at the final green-candidate commit | done | 4 | Done: Linux final-certification regression executed at exact pinned commit e4cc979f521b0f66e3f371f95a9b1ac0048a552c after prerequisite-gate PASS confirmed all T134/T135 confirmation-cycle defects had dedicated completed fixes. The disposable Ubuntu 26.04.1 LTS Multipass VM t139-linux-final tested packaged arktos-cryosphere-2.9.0-linux-x86_64.run sha256 529d80263d71e4e6e0133c3ca7557e082f57f17c1417442dda06ff8e8a164a1e. Inventory coverage 1463/1463 rows mapped exactly once: 211 PASS, 1252 AUTOMATED, 0 FAIL, 0 PENDING. Full browser matrices green: Chromium 46 passed/1 skipped/0 failed/errors and Firefox 46 passed/1 skipped/0 failed/errors, covering pytest/Robot/Playwright/Cypress on Buildbot-worker and SSH targets. Packaged TM core clean rerun 1177 passed/7 skipped/0 failed/errors; packaged-shipped GX subset 179 passed; Firn non-TM 1831 passed/28 skipped with 37 failures and 16 errors fully classified in defects.md and coverage-report.md. All prior Linux defects D-LNX-001 through D-LNX-009 and Linux backup-v2 manifestation DWIN-005 re-verified fixed. Honest release-relevant outcome: certification is NOT fully green because new major defect D-LNX-010 was registered — the Linux release bundle and installed payload omit 3rdparty/corresponding-sources/fpdf2-2.9.0.tar.gz despite the explicit build policy and packaged compliance test requiring it; focused evidence in defect-dlnx010-corresponding-source.txt. This defect is outside the pre-generated function/setting inventory rows, so the inventory matrix has zero FAIL rows but the defect register is not green. L0 install/lifecycle/upgrade/uninstall-reinstall/restore passed; L1 live settings evidence 90/90 PASS; security and GX supplements passed after correcting two harness probes; 76-route crawl and six download probes completed. Evidence zip ~/regression-2.9.0-final/arktos-cryosphere-2.9.0-linux-final-certification-evidence.zip sha256 5a886da6512c813a2b63eae579eafd5ab3532fc1c16f1047657cfd4af6a2c4db; evidence validation passed with 0 errors, finalize independently matched the sidecar hash and unzip -t reported no errors; repository guard payloads identical; no control secrets found in evidence. VM deleted/purged with no exact VM row, qemu process, or SSH tunnel residue. External verification PASSED 2026-12-31T10:21:47+01:00: all-template Jinja parse passed, fresh-SQLite migration chain passed, memory-capped regression core 1177 passed/7 skipped in 992.01s with 208 pre-existing deprecation/test-collection warnings; Python syntax and SonarLint gates skipped because no Python files changed. Caveats: certification is not release-green while D-LNX-010 remains open; per-field live save/restart/persistence/audit/restore cycles were executed for representative core/TM settings and all editable TM settings groups, while remaining setting keys are covered by packaged settings/audit regression evidence rather than individual live cycles; parameterized route/API coverage remains suite-level; scale/performance reference figures were not remeasured; remaining Firn failures are documented stale-test or packaged-context artifacts; browser harness used the documented test-only overlay and worker-cache fixture repair. No product or repository source file was modified by the regression implementation. |
| T140 | FINAL-REGRESSION certification: full Windows VM regression at the same final green-candidate commit | done | 4 | Done: Windows final-certification regression evidence gathered at exact shared commit e4cc979f521b0f66e3f371f95a9b1ac0048a552c after the prerequisite gate passed and the T139 Linux VM was already torn down. Built and tested packaged arktos-cryosphere-2.9.0-windows-amd64-setup-UNSIGNED.exe sha256 aacf592311237d577d3eb86ded7bdc49b48693cf589dea7a624c88f67512f9e4 on disposable Windows Server 2022 VM t140-win01. Inventory terminal coverage 1481/1481 rows mapped exactly once: 227 PASS, 1250 AUTOMATED, 4 FAIL, 0 PENDING/BLOCKED. Browser matrices green: Chromium 41 passed/2 skipped/0 failed/errors and Firefox 41 passed/2 skipped/0 failed/errors. Packaged TM/core chunk body: 1184 tests, 1165 passed, 18 failed, 0 errors, 1 skipped; all failures classified, 17 non-product harness/payload/POSIX/build-host artifacts and 1 real defect. Re-verified prior Windows defects D-WIN-001 through D-WIN-012 fixed, including unassisted 2.8.2-to-2.9.0 upgrade, tray status, Firefox/Cheroot TLS resilience and manual UTF-8 build. Honest release-relevant outcome: certification is NOT fully green. New major D-WIN-013: admin /system/licence activation flashes success but never commits/persists licences; corrected test-issuer matrix passed crypto accept/reject 8/8 but admin persistence 0/8. New major D-WIN-014: Git/Katalon repo-relative case/suite paths use Windows backslashes rather than portable forward slashes. Linux D-LNX-010 also remains open for the same release commit. FAIL rows are W18, SETPAGE-GENERAL-LICENCE, ROUTE-0203 and ROUTE-0030. L1 settings evidence 90/90 PASS; audit chain verified 708 records; installation validation passed 13113 files; service lifecycle/reboot/uninstall/reinstall/backup/restore/upgrade evidence passed; W1-W17 mandatory rows passed. Evidence zip ~/regression-2.9.0-final/arktos-cryosphere-2.9.0-windows-final-certification-evidence.zip sha256 00607993b2d10cbc0ad4bc0f792fae7e79d45e4f8dd18cd6177c432cfdaac1e0; unzip integrity check passed. Evidence secret scan passed; repository guard start/end HEAD and porcelain equality passed; production licence key restored. VM destroyed/undefined, disk volume and generated ISO removed, storage pool undefined, and no qemu residue. Caveats: route/API coverage remains suite-level; non-representative settings keys are covered by packaged regression rather than individual live mutation; the separate full non-TM packaged pytest body was not run on Windows; scale reference figures were not remeasured; no product source files were changed, so no implementation-phase py_compile/focused-test feedback was applicable. External verification PASSED 2026-12-31T14:48:53+01:00: no product Python files changed (syntax gate and SonarLint scan not applicable and skipped), all-template Jinja parse passed, fresh-SQLite migration chain passed, and the regression core passed 1177 tests with 7 skipped and 0 failed/errors in 1088.14s with 208 pre-existing warnings. CHANGELOG and implementation tracker intentionally unchanged because this is a validation/evidence row with no product change. |
| T141 | FINAL-REGRESSION: final release-readiness report from the certification evidence | done | 4 | Done: final consolidated release-readiness report finalized at ~/regression-2.9.0-final/REPORT.md with sidecar-matched SHA-256 c804c3298ee4a38007c7ca4827b87aa6d4e23f62a6e6c2b13b1b10fcb4b2e979. It honestly recommends NOT READY at uniform commit e4cc979f521b0f66e3f371f95a9b1ac0048a552c because major D-WIN-013 licence persistence, major D-WIN-014 Windows Git/Katalon path separators, and major D-LNX-010 missing fpdf2 corresponding-source archive remain open. The report consolidates commit/artifact/input hashes and sizes, VM details, repository guards, coverage/caveats, row-group and exact FAIL tables, the complete unique 24-defect resolution register, Linux/Windows differences and remediation order; the premature, superseded and confirmation reports are archived alongside with verified hashes. Implementation validation passed consistency/link/archive/sidecar checks and both evidence zips matched sidecars with unzip -tqq exiting 0 before report generation. Finalize independently rechecked: Linux matrix 1463 unique rows = 211 PASS/1252 AUTOMATED/0 FAIL/PENDING/BLOCKED; Windows matrix 1481 unique rows = 227 PASS/1250 AUTOMATED/4 FAIL/0 PENDING/BLOCKED; defect register contains exactly all D-WIN-001..014 and D-LNX-001..010 once; report/evidence sidecars match; archived-report hashes match; 223 local markdown links (104 unique) have 0 missing targets. External verification PASSED 2026-12-31T15:23:19+01:00: all-template Jinja parse passed, fresh-SQLite migration chain passed, regression core 1177 passed/7 skipped/0 failed/errors in 1046.32s with 208 pre-existing deprecation/test-collection warnings; Python syntax and SonarLint gates skipped because no Python files changed. CHANGELOG, implementation tracker, product docs and product source intentionally unchanged because this is an external report/evidence-bookkeeping row, consistent with the prior regression-report rows. Caveats: consolidation adds no new product execution; evidence archive zips predate the report files; parameterized route/API coverage remains suite-level, Windows did not execute the separate full non-TM packaged pytest body, Delta scale timings were not remeasured, and the report itself records the remaining coverage/platform caveats. |
| T142 | FIX (major, Windows): upgrade does not repair migrated absolute master.cfg symlink — unassisted 2.8.2→2.9.0 upgrade fails — D-WIN-010/D-WIN-004 | done | 2 | Finalized Buildbot rename-upgrade filesystem-link migration: scan and retarget symlinks/junctions without following them, canonicalize existing master/master.cfg before upgrade-master with shim fallback, prevent copy-through of the home master.cfg, and migrate per-run dispatcher JSON paths in addition to tac/targets. Focused regressions reproduce the moved 2.8.2 data tree with an absolute legacy master.cfg symlink and prove the repaired link before a real successful upgrade-master invocation; exact Windows absolute target spelling, shim fallback and run-spec references are covered. External verification PASSED 2026-12-30T18:21:30+01:00: py_compile of both changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1168 passed in 980.74s with 208 warnings, and memory-capped SonarLint scanned 525 files with 0 file errors/0 diagnostics across both changed Python files. Caveats: Linux-hosted source-tree evidence only; no packaged Windows VM installer rehearsal or long-running Buildbot daemon/service execution in this phase, with target-platform certification deferred to the queued final regression rows. Shortcut audit found installer-owned desktop shortcuts outside Buildbot state are deleted/recreated rather than migrated as operational configuration. |
| T143 | FIX (major, Windows): Cheroot web tier dies permanently after aborted TLS connections — WinError 10022 — D-WIN-011 | done | 2 | Finalized Cheroot integration hardening after confirming pinned Cheroot 11.1.2 is the current upstream release and the Windows shutdown defect remains upstream-open. HTTPS and optional redirect listeners now use an abort-resilient connection class: Windows WSAEINVAL/WinError 10022 during shutdown after a peer-aborted connection is logged through Cheroot error handling, socket close completes, and worker/server interrupt stays clear; unrelated shutdown errors still propagate. Added tests/test_tm_cheroot_tls_resilience.py covering exact direct close/log semantics, unexpected-error propagation, real HTTPS worker continuation across repeated requests under the simulated Windows failure, and live partial TLS-handshake aborts. External verification PASSED 2026-12-30T19:17:09+01:00: py_compile of both changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1172 passed in 966.51s with 208 warnings, and memory-capped SonarLint scanned 526 files with 0 file errors/0 diagnostics across both changed Python files. CHANGELOG and tracker updated. Caveat: Linux-hosted Windows-simulated socket evidence only; native packaged Windows confirmation remains with final regression rows. No schema migration. |
| T144 | FIX (minor, Windows): tray status check fails inside the interactive tray process — Worker: Not running — status check failed — D-WIN-006 second round | done | 2 | Done: Windows tray interactive-state detection finalized. Windowless schtasks operations detach stdin, and worker state primarily uses system-wide Toolhelp process evidence for the installation buildbot-worker.exe across the interactive/session-0 boundary: exact image matching when accessible, distinctive-name acceptance when image access is denied, accessible-lookalike rejection, and schtasks fallback only when process inventory is unavailable. is_running follows the same state source. Added tests/test_tm_worker_tray_status.py; the active W17 acceptance row and Administrator Manual now document process-primary/scheduler-fallback semantics. External verification PASSED 2026-12-30T20:29:58+01:00: py_compile of both changed Python files, all-template Jinja parse, fresh-SQLite migration chain, regression core 1182 passed in 970.83s with 208 warnings, and memory-capped SonarLint scanned 527 files with 0 file errors/0 diagnostics in 2 changed Python files. Finalize docs-only corrections passed memory-capped manual-docs+changelog checks: 14 passed in 0.54s. Caveats: Linux-hosted source-level evidence only; no packaged Windows VM/native interactive-session confirmation was performed in this phase, so final certification rows must confirm real Windows behavior. If Windows denies image access, an unrelated same-named Buildbot launcher whose image is also inaccessible can be indistinguishable; accessible lookalikes are rejected. No schema migration. |
| T145 | FIX (minor): manual print build locale-dependent — fails on UTF-8 manuals under Windows cp1252 — D-WIN-012 | done | 3 | Finalized locale-independent manual print generation. build_manual_pdfs.py now explicitly uses UTF-8 for Markdown input in rendering and outline-title extraction, generated print HTML, release/release.json metadata and pdfinfo output decoding; no locale-dependent builder text IO remains. tests/test_tm_manual_docs.py adds AST static coverage rejecting read_text/write_text/check_output without encoding=utf-8 and a child-process regression with LC_ALL=C, PYTHONCOERCECLOCALE=0 and PYTHONUTF8=0 rendering UTF-8-only em dash, smart quote, snowman and emoji content. Implementation feedback passed py_compile, memory-capped manual-docs 12 passed in 0.68s, memory-capped changelog 4 passed in 0.16s and git diff --check. External verification PASSED 2026-12-30T21:37:51+01:00: py_compile of both changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1184 passed in 1032.39s with 208 warnings, and memory-capped SonarLint scanned 527 files with 0 file errors and 0 diagnostics, gate scope 2 changed Python files. CHANGELOG and tracker updated. Caveats: Linux-hosted source-level plus forced non-UTF-8-locale subprocess evidence only; no packaged Windows VM cp1252 rehearsal or complete forced-locale PDF build was performed in this row, so native target confirmation remains with final regression rows. No schema migration. |
| T146 | FIX (major, platform-independent): admin licence activation flashes success but never commits the licence — D-WIN-013 | done | 2 | Done: admin licence activation now validates first, attributes the acting administrator, writes the licence settings row and structured licence.activated audit record in one transaction, and commits through the shared audit-commit helper so audit failure refuses activation rather than flashing success for an uncommitted row. Public activation uses explicit endpoint actor licence-activate, installer-seeded imports own their commit, the licence page renders outcome messages, and docs/licensing.md records the persistence contract. Regression coverage proves valid, expired and not-yet-valid correctly signed licences persist through the admin path across an application-object restart with correct rendered state, plus audit actor/object correlation, forced audit-write rollback, public activation and installer-seed persistence. The direct settings-writer family sweep found no further undocumented licence-like pending-write ownership gap. External verification PASSED 2026-12-31T16:23:52+01:00: py_compile of 4 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1184 passed/7 skipped in 1025.10s with 208 warnings, and memory-capped SonarLint scanned 528 files with 0 file errors/0 diagnostics, gate scope 4 changed Python files. CHANGELOG, licensing docs and tracker updated. Caveats: Linux-hosted source-level Flask-test-client/application-restart evidence only; no packaged Windows VM or native admin-browser activation rehearsal was performed in this fix row, so target-platform confirmation remains with the queued regression rows. No schema migration. |
| T147 | FIX (major, Windows): Git/Katalon repo-relative case and suite paths use backslashes — D-WIN-014 | done | 3 | Done: portable repository-relative logical paths now use one shared POSIX serialization/canonicalization boundary so Windows and Linux emit the same Git identities. Git/Katalon listings, framework discovery adapters and project roots, inventory/native reconciliation, suite creation/membership, authoring drafts/publishes, dispatch snapshots, release scope/export, tree expansion, reporting collection identity and repository-result import paths persist forward slashes. Legacy Windows backslash rows and posted selections remain readable through canonical comparison, are reused rather than duplicated, and normalize on ordinary reconciliation; canonicalized framework roots cannot escape the checkout. Host-local artifact/installer paths intentionally remain host-native. Added tests/test_tm_repo_relative_paths.py and adjusted framework-discovery coverage. External verification PASSED 2026-12-31T18:50:52+01:00: py_compile of 25 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1198 passed/7 skipped in 1036.44s with 214 warnings, and memory-capped SonarLint scanned 530 files with 0 file errors/0 diagnostics, gate scope 25 changed Python files. CHANGELOG and tracker updated. Caveats: Linux-hosted source-level evidence only; no packaged Windows VM or native Katalon/Git synchronization rehearsal was performed in this fix row, so target confirmation remains with T150/T151. Legacy data is handled by tolerant canonical comparison and normal reconciliation; no schema migration or destructive rewrite was added. |
| T148 | ANALYSIS: build the test-coverage extension plan — measure current coverage, inventory gaps, prioritize by regression evidence | done | 2 | Done: analysis-only coverage extension contract finalized. Added docs/test-coverage-extension-plan-2.9.0.md plus module/function inventory CSVs and a 225-row extension-items CSV partitioning all 5562 below-target sample functions exactly once. Measurement used 24 sequential memory-capped focused files: 284 passed, 2 failed, 2 skipped; both failures are stale execution-target tests missing mandatory reasons and are documented as repair evidence. Stratified sample result over testorchestrator is 31.74 percent combined line/branch coverage, honestly documented as a lower-bound directional baseline rather than full-suite truth. Plan includes exact coverage==7.18.0 and pytest-bdd==9.0.1 dependency pins, coverage and feature-file layout conventions, defect-prioritized P0 rows and broad functional slices. CHANGELOG and tracker updated. Implementation validation passed memory-capped tests/test_tm_changelog.py 4 passed, custom documentation validation confirmed links, CSV partition, row counts and whitespace, and git diff --check was clean. Finalize validation PASSED: linked CSV inventories present, 225 extension rows partition 5562 below-target functions exactly once across 6484 functions/231 modules. External verification PASSED 2026-12-31T19:51:57+01:00: no changed Python files so syntax and SonarLint gates were correctly skipped; all-template Jinja parse passed, fresh-SQLite migration chain passed, and memory-capped regression core passed 1198 tests with 7 skipped in 1025.12s with 214 warnings. Caveats: sample is directional lower-bound evidence rather than full-suite coverage; scripts/build/manual/worker/migration/tooling scopes are inventoried but not measured yet; no product code, schema migration or mass test-writing was added. |
| T149 | FEATURE: implement coverage scaffolding and P0-1 licence activation coverage slice | done | 2 | Done: coverage/pytest-bdd scaffolding and the defect-critical P0-1 licence activation slice finalized after honest decomposition of the original 5562-function coverage row. Added exact development pins, branch-coverage configuration, permanent tests/bdd feature layout and external-verification inclusion; licence administration now has 5 pytest-bdd scenarios for valid restart/audit persistence, expired, future, tampered rejection and audit-failure atomic refusal plus 18 focused unit tests for parse rejection branches, corrupt stored shapes, duplicate activation, installer seeds, stored-row re-verification, usability and the compatibility resume route. Stored licence settings now ignore non-list/non-dictionary corrupt shapes before activation/status logic. Continuation rows T149A-T149T carry full-suite baseline reconciliation, remaining defect families and broad areas. External verification PASSED 2026-12-31T21:19:50+01:00: py_compile of 3 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1221 passed/7 skipped in 1061.36s with 214 warnings, and memory-capped SonarLint scanned 532 files with 0 file errors/0 diagnostics, gate scope 3 changed Python files. Finalize focused branch measurement over the two new licence files plus the existing activation-persistence file passed 30 tests in 25.07s; licensing.py measured 99.479 percent combined coverage with 100 percent statements and 97.826 percent branches, all P0-1 target functions parse/stored/add/seed_from_file/current_status/usable and route functions licence_admin/licence_resume measured 100 percent, and only the defensive absent-production-key-file branch of _load_production_key remained partial with that function still at 90.909 percent. CHANGELOG, licensing documentation, coverage plan and tracker updated. Caveats: this is only the first vertical slice and does not claim whole-program coverage; the focused measurement is not the T149A full-suite baseline and does not yet solve subprocess coverage inventory reconciliation; evidence is Linux-hosted Flask-test-client/unit coverage rather than a packaged browser or Windows rehearsal; no schema migration was needed. |
| T149A | COVERAGE-BASELINE: implement full-suite coverage measurement, refresh inventories, reconcile confirmed gaps | done | 6 | Done: repeatable workspace-anchored full-suite branch-coverage baseline and reconciliation finalized. .coveragerc now covers the editable root entrypoints, application package, scripts, worker payload source, build-scripts, Manuals-Doc plus capture tree, migrations/versions and tools including ingest-client, while tests, vendored trees, caches, build output and generated payload copies are explicitly omitted. tools/coverage_baseline.py validates the pinned coverage.py/config contract, renders a measurement-local absolute-source rcfile, exports subprocess coverage settings, runs the broad pytest measurement excluding only the external installed-package tests/e2e-ui tree, combines parallel data, writes manifest/log/JUnit/machine/human evidence, distills canonical module/function CSVs, refuses duplicate or incomplete first-party inventories, recomputes totals from editable rows and reconciles original sample rows without deleting defect/behavior rows. The semantic-review payload-copy contamination defect was repaired, and the T146 licence-persistence test time bomb exposed by the 2027 clock rollover was fixed by deriving valid/expired/future windows relative to current UTC rather than weakening correct production half-open validity logic. Generated outputs: docs/test-coverage-inventory-full-2026-12-31-modules.csv, docs/test-coverage-inventory-full-2026-12-31-functions.csv, docs/test-coverage-extension-items-full-2026-12-31.csv, docs/test-coverage-reconciliation-full-2026-12-31.csv and docs/test-coverage-baseline-full-2026-12-31.json. External verification PASSED 2027-01-01T03:07:42+01:00: py_compile of 3 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, strict memory-capped regression core 1234 passed/7 skipped in 953.46s with 214 warnings; coverage-instrumented broad suite 3153 tests in 3007.98s with 3076 passed/25 failed/36 skipped/16 errors under the explicit measurement-only allowance; 67 parallel data files existed before combine (32 combined/35 skipped); canonical baseline exactly 407 modules/7286 functions with no duplicate, /tmp payload-copy or test rows and 76.7778 percent combined coverage (79.5774 statements, 67.6125 branches); reconciliation consumed 225 rows/5562 targets and produced 220 refreshed rows with 5 sample-only rows closed, 17 behavior rows retained, 2720 targets at target, 2842 below target and 0 missing; memory-capped SonarLint scanned 533 files with 0 file errors/0 diagnostics, gate scope 3 changed Python files. CHANGELOG, coverage plan and tracker updated. Caveats: the broad measurement is lower-bound execution evidence, not clean full-suite certification; 16 errors were missing local Playwright Chromium executables and 25 unresolved broad-suite failures remain explicit across mandatory-reason form contracts, scheduler audit behavior, temporal licence/timezone expectations, monkeypatch signature drift, normalizer ownership/cap behavior, stale plan-removal inventory and installer-payload source assertions. Raw deploy/buildbot/master.cfg and migrations/env.py rows are outside the declared section-1 scopes and explicitly recorded as excluded. No mass test-writing, schema migration or whole-program coverage completion is claimed; T149B-T149T remain. |
| T149B | COVERAGE P0-2: mandatory audit reasons, audit writes, failure handling and stale execution-target contract | done | 2 | Done: first honest P0-2 slice finalized. Added focused mandatory-reason unit coverage, pytest-bdd worker-password and SSH host-key journeys, and stale execution-target post repairs without removing original assertions. Audit reason policy/integrity forms, write-failure alarm/fallback/rollback, legacy embedded/oversized/missing/blank reasons, monotonic clock behavior and permission negatives are covered. No product code or schema migration changed. Sequential memory-capped implementation feedback: py_compile passed; tests/test_tm_audit_reason_coverage.py 16 passed; tests/bdd/test_bdd_execution_target_audit_reasons.py 4 passed; tests/test_execution_targets.py 13 passed; tests/test_tm_audit_integrity.py 12 passed; tests/test_tm_changelog.py 4 passed; git diff --check clean. Combined focused branch measurement: core reason/write/clock functions and audit policy/integrity/runner routes measured 100 percent; _write_audit_record measured 91.43 percent with only the defensive first-write bootstrap ordering guard unexecuted, still above the 85 percent target. External verification PASSED 2027-01-01T04:20:10+01:00: py_compile of 3 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1254 passed/7 skipped/230 warnings in 964.59s, and memory-capped SonarLint scanned 535 files with 0 file errors/0 diagnostics, gate scope 3 changed Python files. Remaining broad helper/admin-form P0-2 scope is queued as T149B1-T149B4; no whole-area completion claimed. Caveats: Linux-hosted Flask-test-client/unit/pytest-bdd evidence rather than live multi-browser, packaged installer or native Windows rehearsal; focused measurement is not a refreshed full-suite baseline. CHANGELOG, coverage plan and tracker updated. |
| T149B1 | COVERAGE P0-2a: audit-foundation change capture, correlation and helper remainder | done | 4 | Done: audit-foundation helper coverage finalized. Added tests/test_tm_audit_foundation_helpers.py with 17 behavior-first tests covering scalar/container/enum/portable/oversized and malformed change serialization, sequence bootstrap/allocation/failure including SQLite and PostgreSQL insert shapes, request/session/token actor correlation, mapper/table/primary-key/project inference, capture-error merging, composite-key fallbacks, source/object/project inference, chain-start failure and legacy/current audit-footprint retention. Corrected sequence-counter bootstrap dialect detection to use the active SQLAlchemy session bind; no schema migration. Sequential memory-capped focused measurement passed 94 tests across helper/reason/foundation/integrity files (17, 16, 49 and 12 respectively); all 26 row-named helpers and all 44 measured audit functions were at 100 percent combined line/branch coverage, with audit_foundation file total 97.81 percent. External verification PASSED 2027-01-01T06:04:07+01:00: py_compile of 2 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1271 passed/7 skipped/230 warnings in 985.62s, and memory-capped SonarLint scanned 536 files with 0 file errors/0 diagnostics, gate scope 2 changed Python files. CHANGELOG, coverage plan and tracker updated. Caveats: PostgreSQL evidence is unit insert-statement-shape coverage rather than live vendor rehearsal; focused measurement is not a refreshed full-suite baseline; evidence is Linux-hosted Flask-test-client/unit coverage rather than live multi-browser, packaged-installer or native Windows rehearsal; whole P0-2 remains T149B2-T149B4. |
| T149B2 | COVERAGE P0-2b: API token, webhook, integration, reporting and operational-log mandatory-reason forms | done | 3 | Done: administration integration/reporting/operational-log mandatory-reason coverage finalized. Added tests/test_tm_system_integration_reason_coverage.py with 19 behavior-first tests covering administrator rendering and non-administrator 403s, missing/blank/short reason refusal before mutation, valid-reason audited persistence, validation failures, not-found/idempotent boundaries and forced audit-write rollback for API-token creation/revocation, webhook creation/toggle/delete, integration settings, reporting settings, operational-log retention and legal-hold forms. Repaired missing API-token/webhook reason controls and server enforcement; those mutations now write structured object-correlated audit rows atomically with the business change, with no plaintext bearer or signing secret in audit data and no schema migration. Implementation feedback: new file 19 passed in 13.60s, security-review regression 8 passed, reason-confirmation UI regression 9 passed, py_compile and diff whitespace checks passed. Finalize re-ran the focused file uninstrumented against the normal compiled SQLAlchemy installation: 19 passed in 13.93s. Focused branch measurement passed 19 tests in 21.76s and confirmed all 10 named targets at 100 percent combined line/branch coverage with no remainders. Coverage tracing trips SQLAlchemy 2.1.10 compiled Cython cache-key code on this host, so measurement used a temporary pure-Python shadow of the same installed SQLAlchemy source tree; this measures application route branches only and normal regression evidence used the real compiled installation. External verification PASSED 2027-01-01T07:51:15+01:00: py_compile of 3 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1290 passed/7 skipped/230 warnings in 986.58s, and memory-capped SonarLint scanned 537 files with 0 file errors/0 diagnostics, gate scope 3 changed Python files. CHANGELOG, coverage plan and tracker updated. Caveats: Linux-hosted Flask-test-client/unit evidence rather than live multi-browser, packaged-installer or native Windows rehearsal; focused measurement is not a refreshed full-suite baseline; whole P0-2 remains T149B3-T149B4. |
| T149B3 | COVERAGE P0-2c: user and credential-store lifecycle mandatory-reason forms | done | 2 | Done: user and credential-store lifecycle mandatory-reason coverage finalized. Added tests/test_tm_user_credential_reason_coverage.py with 18 behavior-first render-submit-persist tests covering administrator/non-administrator access, missing/blank/short and valid/oversized reason boundaries, exact audit object/change content and forced audit-write rollback for user creation/reset/deactivation/deletion/pseudonymisation, project access, credential scope and credential deletion, including self/last-admin, audit-footprint retention, malformed scope and system-managed credential protections. Repaired create/reset confirmation controls and server enforcement with structured atomic audit rows, truthful deactivation old state and credential-presence metadata; no schema migration. Implementation evidence: py_compile of 7 changed Python files, system template parse, focused file 18 passed in 16.06s, UI users 6 passed, reason confirmation 9 passed, infra 10 passed and project access 17 passed. Focused branch measurement passed 18 in 22.95s: seven of eight named targets 100 percent; delete_user 93.02 percent with only the logically unreachable defensive inner last-active-admin hard-delete branch uncovered. External verification PASSED 2027-01-01T09:30:03+01:00: py_compile of 7 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1308 passed/7 skipped/291 warnings in 1167.18s, and memory-capped SonarLint scanned 538 files with 0 file errors/0 diagnostics, gate scope 7 changed Python files. CHANGELOG, coverage plan, tracker and Administrator Manual updated. Caveats: browser e2e files compile but were not run; coverage tracing used a temporary pure-Python SQLAlchemy source shadow while normal tests used the real compiled installation; tests/test_timezone.py had 36 passed/2 pre-existing time-sensitive 2027 analytics failures unrelated to this slice; Linux-hosted Flask-test-client/unit evidence rather than live multi-browser, packaged-installer or native Windows rehearsal; focused measurement is not a refreshed full-suite baseline; remaining P0-2 operational forms stay T149B4. |
| T149B4 | COVERAGE P0-2d: alarm, time, restart, module and workspace-settings mandatory-reason forms | done | 3 | Done: operational administration mandatory-reason coverage finalized. Added tests/test_tm_operational_reason_coverage.py with 23 behavior-first render-submit-persist tests covering administrator rendering and non-administrator 403s, missing/blank/short reason refusal before mutation, valid-reason audited persistence, validation boundaries, exact audit object/reason/old-new content and forced audit-write rollback for alarm settings, clock monitoring, controlled service restart, module toggle and per-user workspace settings. Controlled restart now validates its POST form, requires a reason before marker/helper file or service-manager mutation, uses the shared audited confirmation control, writes structured object-correlated audit evidence before dispatch, cleans request artifacts and rolls back on audit/file-write/launch failure, and the isolated restart rehearsal script plus service-control regressions submit the mandatory reason. Workspace settings use the stable user.membership_changed event code; module execution-cancellation audit is staged without the legacy premature commit so cancellation, audit and module state share one transaction. Focused implementation evidence: new file 23 passed in 19.28s, reason UI 9 passed, time handling 15 passed, user access UI 3 passed. Implementation branch measurement passed 23 in 29.83s and finalize independently reproduced it with 23 passed in 29.28s; system_alarm_settings_save, time_monitoring_config_save, restart_services, module_toggle and save_user_tm_settings all measure 100 percent combined line/branch coverage with no host-unreachable remainder. Coverage tracing used the documented temporary pure-Python SQLAlchemy shadow because compiled Cython cache-key tracing fails on this host; normal tests used the real compiled installation. External verification PASSED 2027-01-01T11:21:29+01:00: py_compile of 3 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1331 passed/7 skipped/291 warnings in 1039.02s, and memory-capped SonarLint scanned 539 files with 0 file errors/0 diagnostics, gate scope 3 changed Python files. Finalize updated CHANGELOG, coverage plan, tracker and Administrator Manual; memory-capped manual-docs check passed 12 tests in 0.94s and git diff --check is clean. No schema migration. Caveats: Linux-hosted Flask-test-client/unit evidence rather than live multi-browser, packaged-installer or native Windows/service-manager rehearsal; focused measurement is not a refreshed full-suite baseline; generated restart helpers were syntax/content-tested but not executed and no real host service was restarted. |
| T149C | COVERAGE P0-3: portable repository identity, Git synchronization and discovery failure behavior | done | 3 | Done: P0-3 portable repository identity, Git synchronization and discovery-failure coverage finalized. Added tests/test_tm_repository_identity_coverage.py with 39 behavior-first tests plus tests/bdd/test_bdd_repository_sync.py and features/repository_sync.feature with 3 pytest-bdd operator scenarios. Coverage pins legacy backslash reuse and normalization, direct/parent and subdirectory binding listing, canonical containment rejection with warned symlink escapes, sync backend-failure honesty with last-good SHA preservation, HTTPS/SSH binding and export credential shapes, export evidence whitelisting and checksum verification, execution snapshot suite-path precedence, mixed-separator collection-filter and release-scope matching, malformed/oversized/empty XML boundaries, removal-policy preserved-non-selectable versus deleted-unreferenced reconciliation with stable row identity and idempotent markers, Katalon project-root detection errors, stale-SHA discovery skip, framework-project warning failure and kept/added/removed reconciliation, report publication success/idempotent digest skip/invalid-branch/not-opted-in refusals/push-failure preservation, synchronized report deletion outcomes, and durable audited permission-scoped sync queueing with unknown-binding 404. Coverage exposed and repaired two real defects: gitsync._remote_auth now reads the registered git_export_credential_ref setting so configured credential-store references are applied to authenticated export pushes, and portal sync_binding now writes a structured object-correlated audit record with object type/id, project lineage and queued-state change rather than a bare legacy row. No schema migration. Implementation evidence: py_compile clean on changed Python files, git diff --check clean, unit file 39 passed in 11.07s and 13.35s, BDD 3 passed in 2.75s/2.73s against the normal compiled SQLAlchemy installation. Branch measurement combined six sequentially measured memory-capped focused files (85 passed total: new unit file, test_tm_repo_relative_paths 14, test_tm_gitsync_failure_preservation 4, BDD 3, test_gitsync_remote 7, test_report_pub 12). dispatch._snapshot_suite_path, portal sync_binding, repo_path_spellings, clean_repo_path, reporting queries _apply_collection_filter and 32 of 42 named gitsync functions measure 100% combined line/branch; push_export 89.47%, _restore_definition_value 85.71%, _restore_definition_row 90.91%, restore_definitions 91.67%, sync_framework_project 96.47%, delete_report 97.01%. Sole below-floor remainder: _xml_root 84.62%, whose only uncovered line is the defensive malformed-empty fallthrough logically unreachable because rootless/empty XML raises ParseError before the iterparse loop can complete without events; documented as defensive dead-fallthrough protection rather than a behavioral gap. Measurement used the documented temporary pure-Python SQLAlchemy shadow because coverage tracing trips the installed compiled Cython cache-key path; normal uninstrumented test evidence used the real compiled installation. External verification initially exposed only tests/test_tm_changelog.py::test_290_incremental_entries_are_grouped_for_release_readers because the unreleased changelog reached the 60-top-level-entry reader limit; the related Git fix entries were consolidated without product-behavior change. Final external verification PASSED 2027-01-01T13:13:14+01:00: py_compile of 4 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1373 passed/7 skipped/291 warnings in 1096.82s, and memory-capped SonarLint scanned 541 files with 0 file errors/0 diagnostics, gate scope 4 changed Python files. CHANGELOG, coverage plan, tracker and WORKLOG updated. Caveats: Linux-hosted unit/Flask-test-client/pytest-bdd evidence rather than live multi-browser, packaged-installer or native Windows rehearsal; focused measurement is not a refreshed full-suite baseline. |
| T149D | COVERAGE P0-4: backup archive completeness, validation and restore transaction behavior | done | 3 | Done: backup archive completeness, validation and restore transaction coverage finalized. Extracted the unchanged compact TM graph seeding into tests/backup_restore_helpers.py; added tests/test_tm_backup_restore_coverage.py with 37 behavior-first tests and pytest-bdd backup_restore feature/steps with 4 scenarios covering complete TM section/file payload creation, validation/decryption refusal, staging/setup-token lifecycle, schedule re-arm, restore transaction rollback/evidence semantics, cancel/apply/report flows, administrator download/restore/corrupt-archive refusal and non-administrator denial. No product code or schema migration changed. Focused sequential memory-capped evidence: py_compile passed; coverage-instrumented unit file 37 passed in 38.74s, test_tm_backup_restore.py 8 passed in 15.57s, test_settings_backup.py 16 passed in 24.53s, bdd file 4 passed in 8.10s; tests/test_tm_changelog.py 4 passed. Combined focused branch measurement: all 33 named backup.py targets and all 5 named backup route functions at 100 percent combined line/branch coverage, so no defensive remainder needed justification. Measurement used the temporary pure-Python SQLAlchemy shadow because coverage tracing trips the compiled Cython cache-key path; normal regression used the compiled installation. External verification PASSED 2027-01-01T15:09:14+01:00 after one static-analysis repair pass: the first regression passed 1414 tests/7 skipped/300 warnings in 1125.60s but initial SonarLint failed 13 Major test-shape findings (11 exception-test-shape, 2 composite assertions), which were refactored without weakening assertions; final verification passed py_compile of 4 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1414 passed/7 skipped/300 warnings in 1155.61s, and memory-capped SonarLint scanned 544 files with 0 file errors/0 diagnostics, gate scope 4 changed Python files. CHANGELOG, coverage plan, tracker and WORKLOG updated. Caveats: Linux-hosted unit/Flask-test-client/pytest-bdd evidence rather than live multi-browser, packaged-installer or native Windows rehearsal; focused measurement is not a refreshed full-suite baseline; backup/restore behavior outside this focused surface is covered only by pre-existing regression tests and the external TM regression-core gate. |
| T149E | COVERAGE P0-5: upgrade, install identity, PostgreSQL migration and updater recovery behavior | done | 2 | Done: upgrade, install identity, PostgreSQL migration and updater recovery coverage finalized. Added tests/test_tm_upgrade_migration_coverage.py with 121 behavior-first tests plus tests/bdd/test_bdd_operator_upgrade.py and features/operator_upgrade.feature with one pytest-bdd operator reprovisioning journey. Coverage pins downgrade-chain/stamp assessment and active-backend probing, Windows/Linux rename pairing and conflict-safe execution, legacy systemd cleanup, signed updater verification/staging/checkpoint/drain/activation/backup-recovery/WAL cleanup, PostgreSQL target validation/secret handling, schema initialization, copy/value/hash/sequence/progress behavior, worker/interruption recovery, activation/abandonment/restart completion, and all six administrator migration routes including permission, confirmation, failure and audit boundaries. The behavioral journey proves unassisted reprovisioning canonicalizes a broken legacy Buildbot master.cfg link before upgrade-master and rewrites persisted run-specification paths after the product-rename data-tree move. No product code or schema migration changed; two stale focused tests were reconciled with the settings commit keyword and mandatory administrator reason contract. Implementation evidence: py_compile passed, new unit file 121 passed in 42.50s uninstrumented, and twelve sequential coverage-instrumented focused files passed 184 tests/1 skipped. Combined focused branch measurement: all 90 row-named target functions at least 85 percent combined line/branch coverage, 80 at 100 percent, lowest content_integrity_check 85.71 percent; measurement used the documented temporary pure-Python SQLAlchemy shadow while normal tests used the real compiled installation. External verification PASSED 2027-01-01T16:21:57+01:00: py_compile of 4 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1536 passed/7 skipped/312 warnings in 1176.55s, and memory-capped SonarLint scanned 546 files with 0 file errors/0 diagnostics, gate scope 4 changed Python files. CHANGELOG, coverage plan, tracker and WORKLOG updated. Caveats: Linux-hosted unit/Flask-test-client/pytest-bdd evidence rather than packaged-installer, native Windows service/scheduler, live systemd or live PostgreSQL-server rehearsal; PostgreSQL copy/recovery branches use controlled SQLite-backed test doubles and monkeypatched engine boundaries where no real server is available; the operator journey uses local Buildbot tooling in a temporary tree rather than a production upgrade; focused measurement is not a refreshed full-suite baseline. |
| T149F | COVERAGE P0-6: service state detection, scheduler/systemd invocation and TLS listener lifecycle | done | 2 | Done: service state detection, scheduler/systemd invocation and TLS listener lifecycle coverage finalized. Added tests/test_tm_service_tls_coverage.py with 43 behavior-first tests plus tests/bdd/test_bdd_service_health.py and features/service_health.feature with 2 operator scenarios covering explicit frontend opt-out, host gate/redirect behavior, certificate watch and hot reload states, listener fallback/threading/shutdown, production Waitress/Cheroot startup and backend failure exit, systemctl/schtasks state and invocation identity, administrator service-health visibility and tester denial. No product code or schema migration changed; only service-manager subprocess, network socket-server and process-exit boundaries are substituted, with real generated TLS certificate material and pre-existing live Cheroot socket/TLS-abort integration tests in measurement. Implementation evidence: py_compile passed for both new Python files; uninstrumented focused unit file 43 passed in 7.00s and pytest-bdd file 2 passed in 1.99s. Sequential memory-capped branch measurement across five focused files passed 77 tests total (43+11+4+17+2) and measured all 15 row-named frontend/service-control target functions at 100 percent combined line/branch coverage, leaving no unjustified remainder. External heavyweight verification PASSED 2027-01-01T17:34:12+01:00: py_compile of both new Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1581 passed/7 skipped/312 warnings in 1172.54s, and memory-capped SonarLint scanned 548 files with 0 file errors/0 diagnostics, gate scope 2 changed Python files. CHANGELOG, coverage plan, tracker and WORKLOG updated. Caveats: Linux-hosted unit/test-client/local-socket evidence rather than packaged installer, native Windows scheduled-task/service-manager or live systemd rehearsal; focused measurement is not a refreshed full-suite baseline. |
| T149G | COVERAGE P0-7: network settings, certificates, provenance and product naming | done | 2 | Done: network settings, certificate validation, provenance and product naming coverage finalized. Added tests/test_tm_network_cert_coverage.py with 53 behavior-first unit tests, tests/bdd/test_bdd_network_certificate.py plus tests/bdd/features/network_certificate.feature with 6 genuine administrator pytest-bdd scenarios, and shared real RSA certificate builders in tests/certificate_helpers.py. Coverage pins invalid address/port combinations, missing mandatory reasons, apply/rollback success and failure handling, first-save rollback recovery, generation/import permission negatives, SAN wildcard/IP matching, malformed/encrypted PEM and key validation, chain completeness and separate intermediates, certificate preservation on rejection, public CA export, upgrade-backup inclusion of certificate material, deployed release/provenance metadata, diagnostics and naming facts. Real defects fixed: network mutation routes now pass an explicit pre-change listener/certificate snapshot to apply_config so first-save rollback restores the previous configuration instead of the just-saved candidate; standalone apply and rollback validate CSRF and the submitted mandatory audit reason before mutation. No schema migration or permission weakening. Implementation evidence: py_compile passed for changed Python files; final uninstrumented unit file 53 passed; six sequential memory-capped coverage-instrumented focused files passed 105 tests total in the pre-finalize collection. All 29 measured behavior-scope functions, including the 23 canonical row targets, measure 100 percent focused combined line/branch coverage in .devin/verification/t149g-coverage/target-summary.csv; finalize reconciliation confirmed all 23 canonical targets present, none below 85 percent, and exactly the six documented extra behavior-scope functions. External verification PASSED 2027-01-01T19:00:17+01:00: py_compile of six changed Python files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1640 passed/7 skipped/348 warnings in 1236.98s, and memory-capped SonarLint scanned 551 files with 0 file errors/0 diagnostics, gate scope six changed Python files. Finalize corrected one test-collection honesty defect: a pytest-bdd step helper whose Python name started with tester was collected as a sixth test while the feature had only five scenarios; the missing rejected-import-preservation administrator journey was added and the helper renamed, so the six collected tests are exactly the six feature scenarios. Product code and coverage-target behavior were unchanged. Post-correction checks passed py_compile, collect-only showed exactly six scenario tests, tests/bdd/test_bdd_network_certificate.py passed 6 tests/8 warnings in 5.79s, and tests/test_tm_changelog.py passed 4 tests in 1.19s. The full heavyweight regression was not rerun for this test-only correction. CHANGELOG, coverage plan, tracker and WORKLOG updated. Caveats: Linux-hosted Flask-test-client/unit evidence rather than packaged installer, native Windows service, live network listener or browser/pixel rehearsal; focused measurement is not a refreshed full-suite baseline; temporary pure-Python SQLAlchemy shadow was used only because coverage tracing trips the compiled SQLAlchemy cache-key path on this host, while ordinary tests used the real installation; external verification predates only the finalize test-collection correction, not the product code. |
| T149H | COVERAGE P0-8: release artifact, installer payload and package-completeness behavior | done | 4 | Done: release artifact, installer payload and package-completeness coverage finalized. tests/test_tm_release_packaging_coverage.py adds 98 behavior-first test functions producing 125 collected cases across build-scripts/_common.py, build-scripts/build_linux.py, build-scripts/build_windows.py, scripts/build_bundle.py, scripts/build_linux_installer.py and scripts/validate_package.py. Coverage uses real temporary archives, file trees, wheel ZIPs, hashes, manifests and installer-shaped layouts while substituting only network, package-manager, pip-download and final compiler/installer boundaries; it pins include/exclude policy with required source and worker archives preserved, documented example inclusion, manifest/payload/installed-tree agreement, corresponding-source copying, Windows payload-completeness gate pass/refusal behavior, worker asset identity/version gates, offline package validation and Linux installer wrapper payload embedding. One real release-completeness defect was fixed: the standard non-frozen bundle hard gate now retains the documented embedded Python runtime while frozen builds still swap it for dist/testorchestrator/toctl; previously a standard archive without the offline runtime could pass. No schema migration, permission weakening or interactive product behavior changed. The non-interactive release builders did not benefit from an extra pytest-bdd journey, so externally visible outcomes are covered through behavioral main-entrypoint tests as the row conditionally permits. Implementation evidence: memory-capped py_compile passed; uninstrumented focused pytest passed 125 cases; sequential memory-capped branch measurement passed 125 cases in 0.85s and .devin/verification/t149h-coverage/target-summary.csv reports all 69 static target functions at least 85 percent combined line/branch coverage, 58 at 100 percent and lowest _local_makensis at 85.71 percent, leaving no unjustified target remainder. Module-level scripts/build_linux_installer.py remains lower only because the direct __main__ epilogue is process-launch glue while its build function measures 100 percent. Independent verification initially exposed a changelog release-reader grouping failure and then 11 Major python:S5778 exception-test-shape findings; both were repaired without weakening behavior. Final external heavyweight verification PASSED 2027-01-01T21:10:37+01:00: py_compile of scripts/build_bundle.py and the new test file, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1765 passed/7 skipped/349 warnings in 1274.10s, and memory-capped SonarLint scanned 552 files with 0 file errors/0 diagnostics, gate scope two changed Python files. CHANGELOG, coverage plan, implementation tracker and WORKLOG updated. Caveats: Linux-hosted unit/main-entrypoint evidence rather than a complete Linux or Windows installer build, native Windows NSIS/service rehearsal or code-signing rehearsal; network/package-manager/pip/compiler edges are substituted rather than live-downloaded; focused measurement is not a refreshed full-suite or whole-program baseline. No known in-scope functional gap. |
| T149I | COVERAGE P0-9: manual document build locale independence and failure behavior | done | 2 | Done: manual document build locale independence and failure behavior finalized. tests/test_tm_manual_documentation_coverage.py adds 11 behavior-first tests using real temporary Markdown, release metadata, generated HTML and pypdf artifacts. The forced non-UTF-8 child process uses LC_ALL=C, PYTHONCOERCECLOCALE=0 and PYTHONUTF8=0 while real Markdown rendering, release-metadata decoding and PDF-outline rewriting still run; only the Playwright browser-rendering child process and pdfinfo executable boundaries are substituted. Coverage pins UTF-8 punctuation/emoji, unresolved-link refusal before writing, print HTML write-error propagation, TOC extraction, valid and short coordinate-fallback outlines, untitled/missing-page skipping, no-outline refusal, outline-write failure preserving the original PDF, release metadata, invocation identity, missing pdfinfo and browser failure stopping before the second manual. No product code, schema migration, permission surface or pytest-bdd journey changed because this is non-interactive tooling and the plan makes pytest-bdd conditional. Pre-measurement of existing manual tests passed 12 tests and showed render 77.78 percent, toc_titles 72.73 percent, add_pdf_outlines 0 percent and build 0 percent. Final memory-capped focused measurement passed 11 tests in 11.80 seconds, combined two subprocess coverage data files, and target-summary.csv reports render/toc_titles/build 100 percent plus add_pdf_outlines 97.56 percent; the sole remainder is the defensive non-indirect PDF-page-reference branch. External heavyweight verification PASSED 2027-01-01T22:14:26+01:00: py_compile, all-template Jinja parse, fresh-SQLite migration chain, regression core 1776 passed/7 skipped/349 warnings in 1273.29s, and SonarLint 553 files with 0 file errors/0 diagnostics; gate scope then contained three changed Python files because the already finalized T149H completion was still uncommitted. Finalize corrected only documentation wording about short destinations and committed that orphaned T149H completion separately before this row; no test or product-code correction was needed. Caveats: Linux-hosted unit/subprocess evidence, no visual manual-PDF rehearsal, real-browser rendering or real pdfinfo execution, and focused measurement is not a refreshed full-suite baseline. No known in-scope functional gap remains. |
| T149J | COVERAGE P1: reporting queries, rollups, rendering and export formats | done | 2 | Done: custom report builder coverage finalized. tests/test_tm_reporting_builder_coverage.py adds 13 behavior-first tests for builder defaults/bounds/normalization, invalid duplicate and admin-only drops, role-aware option visibility, all supported Plotly figure reconstruction contracts, source query/CSV pairing and caching, metadata removal, composite union-row ordering, bounded previews with complete bounded exports, CSV formula escaping, timezone/filter/selected-section metadata and invalid-selection fallback. The tests deliberately pin canonical-row semantics where every selected section contributes labelled backing rows; a chart and matching table are not deduplicated. No product code, schema migration or permission surface changed; the CSV item is unit-type so no pytest-bdd journey is claimed, and user-visible report routes remain in T149J1. Implementation evidence: py_compile/pyflakes passed, uninstrumented focused file 13 passed in 0.25s, memory-capped instrumented focused file 13 passed in 0.56s, and target-summary.csv reports all 13 row-named builder.py targets at 100 percent combined line/branch coverage. External heavyweight verification PASSED 2027-01-01T23:24:39+01:00: py_compile, all-template Jinja parse, fresh-SQLite migration chain, regression core 1789 passed/7 skipped/349 warnings in 1351.11s, and SonarLint 554 files with 0 file errors/0 diagnostics, gate scope one changed Python file. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. CHANGELOG, coverage plan, tracker and WORKLOG updated. Caveats: composition tests substitute source query/CSV collaborators with controlled shapes while using real chart builders and CSV assembly; focused measurement is Linux-hosted unit evidence and not a full-suite baseline; only the first of 11 reporting modules is complete, with the remainder queued as T149J1. |
| T149J1 | COVERAGE P1-1 remainder: reporting chart rendering, exports, queries, rollups and TM report surfaces | done | 3 | Done: server-side report chart rendering coverage finalized as the next honest CSV-order reporting slice. tests/test_tm_reporting_chart_render_coverage.py adds 34 behavior-first tests using real Pillow raster output and PNG/font artifacts for markup sanitization, text measurement and wrapping, Plotly colors and numeric coercion, axis ranges/ticks/legends, dashed scatter segments, vertical and horizontal grouped/stacked bars with signed values and null gaps, dense scatter marker suppression, heatmap scales/ragged cells/thinned labels, box quartiles/outliers, pie colors/nonpositive slices, empty-data output, malformed/unsupported/mixed/oversized input refusal, resource limits, null export slots, unexpected-renderer error wrapping, deterministic PNG bytes and packaged-font missing/unreadable/invalid/host-fallback failures. No product code, schema migration or permission surface changed; this non-interactive renderer is a unit-type item, so no pytest-bdd journey is claimed. Implementation evidence: py_compile and pyflakes passed, uninstrumented focused pytest passed 34 tests in 2.61s, memory-capped instrumented measurement passed 34 tests in 3.68s, and .devin/verification/t149j1-chart-render-coverage/target-summary.csv reports all 75 row-named chart_render.py targets at least 85 percent combined line/branch coverage, with 72 at 100 percent, lowest _ticks 89.66 percent and module coverage 99.56 percent. External heavyweight verification PASSED 2027-01-02T01:05:00+01:00: py_compile, all-template Jinja parse, fresh-SQLite migration chain, regression core 1823 passed/7 skipped/349 warnings in 1308.31s, and SonarLint 555 files with 0 file errors/0 diagnostics, gate scope one changed Python file. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. CHANGELOG, coverage plan, implementation tracker and WORKLOG updated. Caveats: Linux-hosted unit/raster evidence rather than browser pixel comparison against plotly.js; focused measurement is not a refreshed full-suite or whole-program baseline; report routes, export-file assembly, queries, rollups, scheduling and TM report surfaces remain queued as T149J2, so no whole-area completion is claimed. |
| T149J2 | COVERAGE P1-2 remainder: reporting core, exports, queries, rollups, scheduling and TM report surfaces | done | 2 | Done: local evidence-report core coverage finalized as the next honest CSV-order reporting slice. tests/test_tm_reporting_core_coverage.py adds 15 behavior-first tests for component-wise path containment and escape refusal, missing/ready/partial assessment, native-entry preference and HTML fallback, persisted status refresh, failed-collection commit semantics without outcome mutation, idempotent artifact registration with known-row preservation, artifact metadata, KRE-log collection and nested report bundle roots. No product code, schema migration or permission surface changed; unit-type row, so no pytest-bdd journey claimed. Focused implementation evidence: memory-capped py_compile/pyflakes passed, uninstrumented focused pytest passed 15 tests in 7.92s, memory-capped instrumented measurement passed 15 tests in 12.50s, and target-summary.csv reports all five row-named core.py targets at 100 percent combined line/branch coverage. External heavyweight verification PASSED 2027-01-02T02:02:16+01:00: py_compile, all-template Jinja parse, fresh-SQLite migration chain, regression core 1838 passed/7 skipped/349 warnings in 1239.93s, and SonarLint 556 files with 0 file errors/0 diagnostics, gate scope one changed Python file. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. Caveats: Linux-hosted unit/database evidence with real temporary evidence trees rather than live Katalon, browser or packaged-install rehearsal; focused measurement is not a refreshed full-suite baseline; export, query, rollup, scheduling and TM report surfaces remain queued as T149J3. |
| T149J3 | COVERAGE P1-3 remainder: reporting exports, queries, rollups, scheduling and TM report surfaces | done | 3 | Done: report export format coverage finalized for testorchestrator/reporting/exports.py only. tests/test_tm_reporting_exports_coverage.py adds 28 behavior-first tests using real PNG/PDF/DOCX/XLSX artifacts for canonical CSV metadata separation, bounded PNG validation and re-encoding, font resource failures, PDF/DOCX tables and charts, XLSX formula escaping, Plotly bar/scatter normalization, native charts, keyed/positional PNG fallbacks and incomplete-chart refusal. No product code, schema migration, route behavior or permission surface changed; unit-type item, so no pytest-bdd journey is claimed. Focused implementation evidence passed py_compile/pyflakes, uninstrumented focused pytest 28 passed in 2.05s, memory-capped instrumented measurement 28 passed in 2.18s, and tests/test_tm_changelog.py 4 passed. target-summary.csv reports 14 of 15 row targets at 100 percent combined line/branch coverage and _plotly_trace_values at 92.86 percent with only the logically unreachable defensive empty-category guard remainder; module focused coverage 97.37 percent. External heavyweight verification PASSED 2027-01-02T03:30:53+01:00: py_compile, all-template Jinja parse, fresh-SQLite migration chain, regression core 1866 passed/7 skipped/349 warnings in 1262.50s, and SonarLint 557 files with 0 file errors/0 diagnostics, gate scope one changed Python file. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. CHANGELOG, coverage plan, implementation tracker and WORKLOG updated. Caveats: Linux-hosted unit/document artifact evidence rather than browser pixel comparison, packaged-install or live report-route/e-mail rehearsal; focused measurement is not a refreshed full-suite baseline; query correctness, rollups, scheduling and TM report surfaces remain queued as T149J4. |
| T149J4 | COVERAGE P1-4 remainder: reporting queries, rollups, scheduling and TM report surfaces | done | 2 | Done: scoped report query coverage finalized for reporting/queries.py only. tests/test_tm_reporting_queries_coverage.py adds 17 behavior-first tests for custom report windows, collection keys, framework attribution, immutable identity filters, grouped failure rows, permission-scoped release traceability, rollup compatibility and utilization clipping. Malformed or non-list runner/runtime project-scope JSON now fails closed rather than wildcarding; no schema migration, route behavior, permission role or pytest-bdd journey changed. Focused evidence passed py_compile/pyflakes, 17 uninstrumented tests in 2.14s, memory-capped instrumented measurement 17 passed in 3.59s, tests/test_tm_changelog.py 4 passed in 0.14s, and all 17 row targets measure 100 percent combined line/branch coverage. External heavyweight verification PASSED 2027-01-02T04:22:55+01:00: py_compile, all-template Jinja parse, fresh-SQLite migration chain, regression core 1883 passed/7 skipped/349 warnings in 1256.47s, and SonarLint 558 files with 0 file errors/0 diagnostics, gate scope two changed Python files. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. CHANGELOG, coverage plan, implementation tracker and WORKLOG updated. Caveats: Linux-hosted unit/database evidence rather than browser or packaged-install rehearsal; focused measurement is not a refreshed full-suite baseline; rollups, scheduling and TM report surfaces remain queued as T149J5. |
| T149J5 | COVERAGE P1-5 remainder: reporting rollups, scheduling and TM report surfaces | done | 2 | Done: reporting/rollup.py coverage slice finalized. tests/test_tm_reporting_rollup_coverage.py adds 13 behavior-first tests for framework attribution, retry-chain resolution and cycle guarding, parent/unit result aggregation, grouped status counts, duration normalization, stale-row removal, idempotent final-retry upserts, watermark rewind/rebuild/batch-boundary behavior and bounded catch-up failure handling. No product code, schema migration, route behavior or permission surface changed; unit-type item, so no pytest-bdd journey is claimed. Focused evidence: py_compile/pyflakes passed, 13 uninstrumented memory-capped tests passed in 5.50s, memory-capped instrumented measurement 13 passed in 9.03s, tests/test_tm_changelog.py 4 passed in 0.16s. Target summary reports 10 of 11 row targets at 100 percent combined line/branch coverage and _rollup_case_counts at 93.33 percent with only the unsupported-enum defensive branch unexecuted. External heavyweight verification PASSED 2027-01-02T05:15:36+01:00: py_compile, all-template Jinja parse, fresh-SQLite migration chain, regression core 1896 passed/7 skipped/350 warnings in 1222.83s, and SonarLint 559 files with 0 file errors/0 diagnostics, gate scope one changed Python file. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. CHANGELOG, coverage plan, implementation tracker and WORKLOG updated. Caveats: Linux-hosted unit/database evidence rather than browser, packaged-install or live worker-tick rehearsal; focused measurement is not a refreshed full-suite baseline; scheduling and TM report surfaces remain queued as T149J6. |
| T149J6 | COVERAGE P1-6 remainder: reporting scheduling and TM report surfaces | done | 3 | Done: reporting/scheduled.py coverage slice finalized. tests/test_tm_reporting_scheduled_coverage.py adds 11 behavior-first tests for retention settings, disk-use accounting and I/O failure tolerance, saved-report config parsing, comparison/custom/standard/unsupported dispatch, instance-confined download paths and disk-cap warning transitions. No product code, schema migration, route behavior or permission surface changed; unit-type item, so no pytest-bdd journey is claimed. Focused evidence: py_compile/pyflakes passed, 11 uninstrumented memory-capped tests passed in 2.92s, memory-capped instrumented measurement 11 passed in 5.81s, tests/test_tm_changelog.py 4 passed in 0.17s, and all six row targets measure 100 percent combined line/branch coverage. External heavyweight verification PASSED 2027-01-02T06:31:44+01:00 after one repair for a Sonar python:S5778 exception-test-shape major: py_compile, all-template Jinja parse, fresh-SQLite migration chain, regression core 1907 passed/7 skipped/350 warnings in 1230.60s, and SonarLint 560 files with 0 file errors/0 diagnostics, gate scope one changed Python file. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. CHANGELOG, coverage plan, implementation tracker and WORKLOG updated. Caveats: Linux-hosted unit/database evidence with controlled filesystem-error boundaries rather than live worker-tick, browser or packaged-install rehearsal; focused measurement is not a refreshed full-suite baseline; TM chart/report route and workspace report surfaces remain queued as T149J7. |
| T149J7 | COVERAGE P1-7 remainder: TM chart/report route and workspace report surfaces | done | 2 | Done: tm/charts.py coverage slice finalized. tests/test_tm_charts_coverage.py adds 10 behavior-first tests for export-safe layout margins/axis merging, empty/zero-only null figures, fixed status ordering/colours/labels and count coercion in the overall pie, grouped stacked bars with positive-total filtering and missing-status zeroes, burn-up scope lines and milestone completion/goal pairs. No product code, schema migration, route behavior or permission surface changed; unit-type item, so no pytest-bdd journey claimed. Focused evidence: py_compile/pyflakes passed, 10 uninstrumented memory-capped tests passed in 1.29s, memory-capped instrumented measurement 10 passed in 0.46s with all five row targets and the module at 100 percent combined line/branch coverage, tests/test_tm_changelog.py 4 passed in 0.14s. External heavyweight verification PASSED 2027-01-02T07:17:20+01:00: py_compile, all-template Jinja parse, fresh-SQLite migration chain, regression core 1917 passed/7 skipped/350 warnings in 1288.79s, SonarLint 561 files 0 file errors/0 diagnostics, gate scope one changed Python file. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. CHANGELOG, coverage plan, implementation tracker and WORKLOG updated. Caveats: Linux-hosted unit evidence over JSON figure representations rather than browser pixel comparison or packaged-install rehearsal; focused measurement is not a refreshed full-suite baseline; report routes and workspace report surfaces remain queued as T149J8. |
| T149J8 | COVERAGE P1-8 remainder: TM report route and workspace report surfaces | done | 2 | Done: report-route/workspace-report coverage remainder finalized with no continuation row. Added tests/test_tm_report_routes_coverage.py with 17 behavior-first tests, tests/bdd/test_bdd_tm_report_routes.py plus tm_report_routes.feature with exactly 2 Test Manager journeys for filtered query-metrics browser/CSV consistency and attached PNG chart download, and shared real-database tests/tm_report_helpers.py. No product code, schema migration, route behavior or permission surface changed; custom-report labelled backing-row semantics untouched. Focused evidence: py_compile/pyflakes passed; memory-capped uninstrumented unit 17 passed in 10.44s and pytest-bdd 2 passed in 2.67s; memory-capped instrumented unit 17 passed in 18.41s and pytest-bdd 2 passed in 4.16s; tests/test_tm_changelog.py 4 passed in 0.18s. All 28 unresolved tm/report_routes.py targets measure 100 percent combined line/branch coverage; workspace_report_routes.py targets are already 100 percent and workspace_reports.py targets are 100 percent except _result_scope_by_project at 93.10 percent. External heavyweight verification PASSED 2027-01-02T08:21:02+01:00: py_compile, all-template Jinja parse, fresh-SQLite migration chain, regression core 1936 passed/7 skipped/350 warnings in 1277.80s, SonarLint 564 files 0 file errors/0 diagnostics, gate scope 5 changed Python files. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. CHANGELOG, coverage plan, implementation tracker, task detail and WORKLOG updated. Caveats: Linux-hosted Flask-test-client/unit and pytest-bdd evidence rather than browser pixel comparison or packaged-install rehearsal; focused measurement is not a refreshed full-suite baseline; measurement primes SQLAlchemy cache-key generation before tracing to avoid the host compiled-Cython tracer incompatibility while using the real installed SQLAlchemy build. |
| T149K | COVERAGE P1: TM copying, import/export, XML and generated documents | done | 3 | Done: first CSV-order copy/exchange/document module copy_engine.py finalized; remaining 19 modules honestly queued as T149K1. tests/test_tm_copy_engine_coverage.py adds 25 behavior-first tests for copy configuration, conflict naming, attachment/custom-field/keyword/coverage/automation dependency decisions and execution, version pinning, validation, wrapper/preserved hierarchy, atomic-copy policy, project templates, relation recreation, terminal rows, cleanup and cancellation without partial copies. One product defect fixed: missing stored attachment objects classify before generic OSError handling so reports distinguish missing objects from invalid references. No schema migration, route behavior or permission surface changed; unit-classified item, no pytest-bdd journey. Focused evidence: py_compile/pyflakes passed; uninstrumented memory-capped focused file 25 passed in 15.48s; instrumented memory-capped measurements 10 passed in 13.09s, 13 in 19.44s, 3 in 3.83s and 25 in 24.67s; tests/test_tm_changelog.py 4 passed in 0.19s. target-summary.csv reports all 94 row targets at least 85 percent combined line/branch coverage, 78 at 100 percent, lowest SpecCopyPlanner._resolve_case_copy_name 86.67 percent, focused module 98 percent. External verification PASSED 2027-01-02T10:15:14+01:00 after one repair splitting a Sonar python:S9073 composite assertion: py_compile of 7 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, regression core 1961 passed/7 skipped/350 warnings in 1721.69s, SonarLint 565 files with 0 file errors/0 diagnostics, gate scope 7 changed Python files. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. Caveats: Linux-hosted unit/database evidence rather than browser, packaged-install or live-worker rehearsal; focused measurement is not a refreshed full-suite baseline; SQLAlchemy cache-key priming only avoids the host compiled-Cython tracer incompatibility; remaining copy jobs/routes, document and XML modules are T149K1, so no whole-area completion is claimed. |
| T149K1 | COVERAGE P1-K1 remainder: TM copy jobs/routes, documents, import/export and XML | done | 3 | Done: first coherent CSV-order copy job backend slice finalized for copy_jobs.py, copy_models.py and copy_progress.py; remaining 16 copy route/document/import/plan/requirement/XML modules honestly queued as T149K2. tests/test_tm_copy_jobs_coverage.py adds 21 behavior-first tests for background sizing, durable queued payloads and commit boundaries, malformed JSON/unknown-kind refusal, cancellation and progress sidecars, permission/source-visibility rebuild rechecks, exact kind dispatch, missing/foreign plan refusal, claim ordering/races, real atomic specification-copy worker execution, terminal/unexpected failure handling and operational-log evidence. No product code, schema migration, route behavior or permission surface changed; unit-classified rows, no pytest-bdd journey. Focused evidence: py_compile/pyflakes passed; uninstrumented memory-capped focused file 21 passed in 14.82s; instrumented memory-capped measurement 21 passed in 20.43s; tests/test_tm_changelog.py 4 passed in 0.17s. target-summary.csv reports all 22 row targets and all three measured modules at 100 percent combined line/branch coverage. External heavyweight verification PASSED 2027-01-02T12:14:22+01:00 after one repair for four Sonar python:S8997 monkeypatch-scope findings: py_compile of 8 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, regression core 1982 passed/7 skipped/350 warnings in 1441.96s, SonarLint 566 files with 0 file errors/0 diagnostics, gate scope 8 changed Python files. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. Caveats: Linux-hosted Flask-app unit/database evidence rather than live worker or packaged install; focused measurement not a refreshed full-suite baseline; SQLAlchemy cache-key priming only avoids host compiled-Cython tracer incompatibility while using the real installed SQLAlchemy build; no whole copy/exchange/document-area completion is claimed. |
| T149K2 | COVERAGE P1-K2 remainder: TM copy routes, documents, import/export and XML | done | 2 | Done: copy_routes.py coverage slice finalized; remaining 15 document/import/plan/requirement/XML modules queued as T149K3. Added 16 behavior-first unit tests, exactly 2 browser-free Flask-client pytest-bdd journeys and shared real-database helpers. No product code, schema migration, route behavior or permission surface changed. Focused evidence: py_compile/pyflakes passed; uninstrumented unit 16 passed in 15.32s and bdd 2 passed in 2.46s; instrumented unit 16 passed in 22.99s, bdd 2 passed in 4.11s and existing focused measurements passed 10/13/16 tests; tests/test_tm_changelog.py 4 passed in 0.27s. target-summary.csv reports all 31 copy_routes targets at least 93.75 percent combined line/branch coverage, 28 at 100 percent, module 98.04 percent. External heavyweight verification PASSED 2027-01-02T13:26:54+01:00: py_compile of 12 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, regression core 2000 passed/7 skipped/350 warnings in 1448.92s, SonarLint 569 files with 0 file errors/0 diagnostics, gate scope 12 changed Python files. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. CHANGELOG, coverage plan, implementation tracker, task detail and WORKLOG updated. Caveats: Linux-hosted unit/database and browser-free Flask-client evidence rather than browser pixel comparison, live worker or packaged-install rehearsal; fresh chain used SQLite; focused measurement is not a refreshed full-suite baseline; SQLAlchemy cache-key priming only avoids host compiled-Cython tracer incompatibility while using real installed SQLAlchemy; no whole copy/exchange/document-area completion is claimed. |
| T149K3 | COVERAGE P1-K3 remainder: TM documents, import/export, plan/requirement copy and XML | done | 2 | Done: document_builders.py coverage slice finalized; remaining 14 document export/job/model/route, CSV import, plan-copy, requirement-copy and XML modules queued as T149K4. tests/test_tm_document_builders_coverage.py adds 6 behavior-first tests for selection normalization, attachment/custom-field/requirement query helpers, specification-document composition with suite/rootless selection, attachments, provenance, custom fields and signatures, requirement-document traceability/relations/revision disclosure, and report filter metadata. No product code, schema migration, route behavior or permission surface changed; unit-classified item, so no pytest-bdd journey claimed. Focused evidence: py_compile/pyflakes passed; uninstrumented memory-capped focused file 6 passed in 2.24s; instrumented memory-capped focused file 6 passed in 3.59s and existing tests/test_tm_documents.py 8 passed in 12.37s; tests/test_tm_changelog.py 4 passed in 0.15s. target-summary.csv reports all 15 row-named document_builders.py targets at least 92.00 percent combined line/branch coverage, 11 at 100 percent, module 97.48 percent. External heavyweight verification PASSED 2027-01-02T14:24:48+01:00: py_compile of 12 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, regression core 2006 passed/7 skipped/350 warnings in 1363.68s, SonarLint 570 files with 0 file errors/0 diagnostics, gate scope 12 changed Python files. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. CHANGELOG, coverage plan, implementation tracker, task detail and WORKLOG updated. Caveats: Linux-hosted unit/database evidence rather than browser pixel comparison, live worker or packaged-install rehearsal; fresh chain used SQLite; focused measurement is not a refreshed full-suite baseline; SQLAlchemy cache-key priming only avoids host compiled-Cython tracer incompatibility while using real installed SQLAlchemy; no whole copy/exchange/document-area completion is claimed. |
| T149K4 | COVERAGE P1-K4 remainder: TM document exports/jobs/models/routes, import/export, plan/requirement copy and XML | done | 2 | Done: document_exports.py coverage slice finalized; remaining 13 document job/model/route, CSV import, plan/requirement copy and XML modules queued as T149K5. tests/test_tm_document_exports_coverage.py adds 15 behavior-first tests for option normalization/language fallback, spreadsheet formula/control-character protection, real XLSX section/export-table output with plain Markdown and numeric cells, branding metadata/header/footer propagation, deterministic PDF text fitting, real-font PDF generation and explicit dependency/packaged-font failure behavior. No product code, schema migration, route behavior or permission surface changed; unit-classified item, no pytest-bdd journey. Focused evidence: py_compile/pyflakes passed; uninstrumented memory-capped focused file 15 passed in 0.61s; instrumented memory-capped focused file 15 passed in 1.39s; existing instrumented tests/test_tm_documents.py 8 passed in 13.53s; tests/test_tm_changelog.py 4 passed in 0.14s. target-summary.csv reports all six row-named document_exports.py targets at 100 percent combined line/branch coverage, module 95.19 percent. External heavyweight verification PASSED 2027-01-02T15:17:41+01:00: py_compile of 14 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, regression core 2021 passed/7 skipped/350 warnings in 1367.61s, SonarLint 571 files with 0 file errors/0 diagnostics, gate scope 14 changed Python files. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. CHANGELOG, coverage plan, implementation tracker, task detail and WORKLOG updated. Caveats: Linux-hosted unit/document-artifact evidence rather than browser pixel comparison, live worker or packaged-install rehearsal; fresh migration chain used SQLite rather than live PostgreSQL; focused measurement is not a refreshed full-suite baseline; dependency-import failures use narrowly scoped import hooks while successful XLSX/PDF generation uses real installed openpyxl, fpdf2 and packaged-font validation; no whole copy/exchange/document-area completion is claimed. |
| T149K5 | COVERAGE P1-K5 remainder: TM document jobs/models/routes, import/export, plan/requirement copy and XML | done | 2 | Done: document_jobs.py and document_models.py coverage slice finalized; remaining 11 document route, CSV import, plan/requirement copy and XML modules queued as T149K6. tests/test_tm_document_jobs_coverage.py adds 10 behavior-first tests for generated-document payload validation, background-threshold settings, artifact-path containment, permission revalidation, worker claim races, failure logging and cleanup, storage-outage handling and real generated-byte retrieval. No product code, schema migration, route behavior or permission surface changed; unit-classified items, no pytest-bdd journey. Focused memory-capped evidence: py_compile/pyflakes passed; uninstrumented focused file 10 passed in 8.83s; instrumented focused file 10 passed in 10.81s; existing instrumented tests/test_tm_documents.py 8 passed in 12.38s; tests/test_tm_changelog.py 4 passed in 0.17s. target-summary.csv reports all seven row-named document_jobs.py/document_models.py targets at least 93.02 percent combined line/branch coverage, six at 100 percent; document_jobs.py 91.54 percent and document_models.py 100 percent in the combined focused measurement. External heavyweight verification PASSED 2027-01-02T16:09:49+01:00: py_compile of 16 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, regression core 2031 passed/7 skipped/350 warnings in 1342.70s, SonarLint 572 files with 0 file errors/0 diagnostics, gate scope 16 changed Python files. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. CHANGELOG, coverage plan, implementation tracker, task detail and WORKLOG updated. Caveats: Linux-hosted unit/database evidence rather than live worker, browser pixel comparison or packaged-install rehearsal; fresh migration chain used SQLite rather than live PostgreSQL; focused measurement is not a refreshed full-suite baseline; SQLAlchemy cache-key priming only avoids host compiled-Cython tracer incompatibility while using the real installed SQLAlchemy build; no whole-area completion is claimed. |
| T149K6 | COVERAGE P1-K6 remainder: TM document routes, import/export, plan/requirement copy and XML | done | 2 | Done: document_routes.py coverage slice finalized; remaining 10 CSV import, plan/requirement copy and XML modules queued as T149K7. tests/test_tm_document_routes_coverage.py adds 8 behavior-first tests for administrator document settings/audit reason, specification document validation/selected-suite HTML safe download, generated-document visibility and 404/503/download cleanup behavior. tests/bdd/test_bdd_tm_document_routes.py plus feature adds exactly 2 browser-free Flask-client pytest-bdd journeys for selected-suite generation and plan-restricted visibility. No product code, schema migration, route behavior or permission surface changed. Focused memory-capped evidence: py_compile/pyflakes passed; unit 8 passed uninstrumented 6.57s and instrumented 10.38s; pytest-bdd 2 passed uninstrumented 2.73s and instrumented 3.44s; existing instrumented tests/test_tm_documents.py 8 passed 12.53s; tests/test_tm_changelog.py 4 passed 0.17s. target-summary.csv reports all seven row-named document_routes.py targets at 100 percent combined line/branch coverage, module 100 percent. External heavyweight verification PASSED 2027-01-02T17:10:13+01:00: py_compile of 20 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, regression core 2041 passed/7 skipped/350 warnings in 1368.43s, SonarLint 575 files with 0 file errors/0 diagnostics, gate scope 20 changed Python files. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. CHANGELOG, coverage plan, implementation tracker, task detail and WORKLOG updated. Caveats: Linux-hosted unit/database and browser-free Flask-client evidence rather than browser pixel comparison, live worker or packaged-install rehearsal; fresh migration chain used SQLite rather than live PostgreSQL; focused measurement is not a refreshed full-suite baseline; SQLAlchemy cache-key priming only avoids host compiled-Cython tracer incompatibility while using the real installed SQLAlchemy build; no whole copy/exchange/document-area completion is claimed. |
| T149K7 | COVERAGE P1-K7 remainder: TM import/export, plan/requirement copy and XML | done | 2 | Done: import_routes.py slice finalized; remaining 9 plan/requirement-copy and XML modules queued as T149K8. Added 23 behavior-first unit tests, exactly 2 browser-free pytest-bdd journeys and shared real-database helpers. Fixed exposed export security/audit defect: export now enforces fixed import_export capability and successful CSV/extension exports write tm.spec.exported audit evidence. Focused memory-capped evidence: unit 23 passed in 16.57s, pytest-bdd 2 passed in 2.45s, instrumented unit 23 passed in 27.88s, instrumented pytest-bdd 2 passed in 4.27s, existing instrumented import/repository files passed, additional extension/keyword/relation/postcondition/changelog feedback passed. All 19 row-named targets measure 100% combined line/branch coverage; module 99.83%. External heavyweight verification PASSED 2027-01-02T19:36:35+01:00: py_compile of 23 changed Python files, all-template Jinja parse, fresh-SQLite migration chain, regression core 2066 passed/7 skipped/350 warnings in 1468.46s, SonarLint 578 files with 0 file errors/0 diagnostics, gate scope 23 changed Python files. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. CHANGELOG/coverage plan/tracker/detail/WORKLOG updated. Caveats: Linux-hosted unit/database and browser-free Flask-client evidence rather than browser pixel comparison, live worker or packaged-install rehearsal; fresh chain used SQLite rather than live PostgreSQL; focused measurement is not a refreshed full-suite baseline; SQLAlchemy cache-key priming only avoids host compiled-Cython tracer incompatibility while using real installed SQLAlchemy; no whole copy/exchange/XML-area completion claimed. |
| T149K8 | COVERAGE P1-K8 remainder: TM plan/requirement copy and XML | pending | 0 |  |
| T149L | COVERAGE P1: TM requirements, ERS, intake and automation link bridge | pending | 0 |  |
| T149M | COVERAGE P1: TM manual execution, evidence, corrections and assignments | pending | 0 |  |
| T149N | COVERAGE P1: TM REST API endpoint surface, validation and permission scoping | pending | 0 |  |
| T149O | COVERAGE P1: TM storage, attachments, object stores and baseline lifecycle | pending | 0 |  |
| T149P | COVERAGE P1: TM specification, workflow, versioning, issues, repository and watch behavior | pending | 0 |  |
| T149Q | COVERAGE P1: automation portal, dispatch, ingestion, adapters and framework discovery | pending | 0 |  |
| T149R | COVERAGE P1: authentication, SSO, LDAP/SAML/OIDC and permission boundaries | pending | 0 |  |
| T149S | COVERAGE P1: audit review, validation, alarms, retention and operational logs | pending | 0 |  |
| T149T | COVERAGE P1: platform administration and shared infrastructure remainder | pending | 0 |  |
| T150 | FINAL-REGRESSION rerun cycle 3: full Linux VM regression at post-fix post-coverage commit | pending | 0 |  |
| T151 | FINAL-REGRESSION rerun cycle 3: full Windows VM regression at the same commit | pending | 0 |  |
| T152 | FINAL-REGRESSION: cycle-3 report — and self-perpetuating continuation until fully green | pending | 0 |  |

## Task details

### T01 — Finish delta D2 milestones

Spec: delta section 3.1 (MIL-01..06). Already in the working tree,
uncommitted: migration `e6f7a8b9c0d1_tm_d2_milestones.py` and the
`TMMilestone` model plus `milestone_state()` helper in
`testorchestrator/tm/models.py`. Continue from there:

1. CRUD routes in plan_routes.py: create/edit/delete milestones on a plan,
   Test Manager and above only, audited (MIL-05).
2. Completion computation: per goal scope (overall + per priority class
   when prioritization is on), count entries completed per the milestone's
   goal basis (executed = any result other than not run; passed) against
   the selected build's effective results.
3. Display milestones with computed states (Reached / On track / At risk /
   Missed) and the numbers behind them on the plan detail page (MIL-04/06)
   including goal inputs adapted to the prioritization option (one overall
   goal when off, per-level goals when on — MIL-02).
4. Validation: percentages 0-100, target date ISO, name required.
5. Focused tests in tests/test_tm_delta_milestones.py covering the four
   states with controlled dates, CRUD permissions, and audit entries.
6. CHANGELOG.md 2.9.0 entry + tracker update.

### T02 — delta D6 inventory

Spec: delta section 3.5. InventoryItem per project (name, address,
purpose, hardware, notes, owner, active flag), CRUD restricted to Admin/
Test Manager per matrix, audited, project option opt_inventory gates the
area (already exists), executions may reference an inventory item
(optional column, selectable in the run panel), inventory shown in the
execution history. Tests + changelog.

### T03 — delta D8 requirement specifications

Spec: delta section 3.7. RequirementSpecification entity containing
groups and requirements; requirement status rules; REQ-11 typed relations
between requirements; REQ-12 coverage links store the requirement
revision at link time. Migrate existing data: create one default
specification per project holding existing content. Update req tree UI,
coverage computation, generation (REQ-07), and copy-relevant structure.
Tests + changelog.

### T04 — attachments baseline

Main spec section 7.12 + delta ATT-01: attachments on cases, steps,
requirements, plans, builds, executions AND suites. Local storage under
the instance dir, upload/download/delete with permission checks, type
sniffing (magic bytes, not just extension), size limits, audit. Attachment
list rendering on object pages. Retention: attachments of deleted objects
are kept while executions reference them. Tests + changelog.

### T05 — delta D10 execution view additions

Spec: delta section 3.9. Additional filters (assignee, priority), per-
status counters in the header, latest-result-per-case display across
builds, print layout for the execution view. Tests + changelog.

### T06 — delta D15 markdown with preview

Markdown editing with preview for rich text fields (summary,
preconditions, postconditions, steps display, descriptions). Safe subset
rendering server-side or small vendored renderer; no raw HTML injection
(SEC-02). Tests + changelog.

### T07..T09 — delta D1 copy engine

Spec: delta section 2 (CPY-01..87). Read the full section before starting
each phase. Phase 1 (T07): engine core — wizard states, dry-run preview,
origin references, atomicity, already-copied detection, copy report
storage, within-project suite/case copy replacing the old duplicate.
Phase 2 (T08): cross-project with dependency matching for keywords,
platforms, custom fields, users; requirement copy incl. relations and the
copy-covering-cases option. Phase 3 (T09): plan copy content modes a/b/c,
empty-shell builds, milestones with optional date shift, copy history
view, background job execution above the configurable threshold with
cancel. Tests per acceptance criteria 1-11 of the delta section 6.2.

### T10..T22

Implement per the referenced delta/main-spec sections. Read the spec text
before implementation; do not improvise beyond it. Each row: focused
tests, additive migrations, changelog entry, tracker update.

### T23 — rename tier 1: display names

Final names, decided by the product owner:

- **Arktos Cryosphere** — the suite and application (today "TestOrchestrator" as displayed)
- **Arktos Drumlin** — the Test Management module
- **Arktos Firn** — the Test Orchestrator module

Scope (displayed text only, low risk):

1. `modules.py` registry: the two module display-name strings become
   "Arktos Drumlin" / "Arktos Firn". Keep the internal keys `to` and `tm`
   unchanged.
2. `main/routes.py` `APP_NAME` becomes the suite name "Arktos Cryosphere"
   (it feeds the About page).
3. `templates/base.html`: page title, header brand, workspace switch
   labels, workspace identity text, workspace badge.
4. Login and change-password templates: `<title>` suffixes.
5. About, Notices, Dashboard, error pages, system/* admin pages
   (~49 templates, visible text only).
6. TM templates: tm/home, projects, project_form, search, my_executions,
   project_detail.
7. Flash messages and user-facing strings, e.g. "no Test Management
   access" in tm/routes.py and system/routes.py — they become "no Arktos
   Drumlin access" style.
8. Report exports: PDF header and Excel cover sheet in
   reporting/exports.py ("TestOrchestrator report export" → suite name).
9. static/css/app.css: check the one reference.
10. Update the seven test files that assert on these strings together
    with the rename so the suite passes.

Hard constraints:
- Do NOT touch `Role.TEST_MANAGER` or any role label/permission set —
  "Test Manager" the user role is NOT the module name. Only product-name
  uses change.
- Do NOT touch `licensing.py`'s `PRODUCT` constant or any licence check
  in this row (that is T24).
- Do NOT rename the Python package, paths, services, installers or file
  names in this row.

### T24 — licence/display separation

`licensing.py` sets `PRODUCT = "TestOrchestrator"` and rejects licences
whose signed payload names a different product. Renaming blindly breaks
every issued licence. Implement the separation:

1. Keep the licence-CHECKED product string accepting the existing signed
   product name so all issued licences keep working. If the licensing
   scheme moves to the new name in future, the check must accept BOTH old
   and new names — decide from how licences are actually signed today and
   document the choice in the commit body.
2. The DISPLAYED product name everywhere is the suite name from T23 and
   must derive from a separate display constant.
3. The TO1 licence code format stays unchanged.
4. Tests: issued-format licence payloads still validate; wrong-product
   payloads are still rejected.

### T25 — rename tier 2: services and paths with migration

Own release item. Requires an upgrade path, not just renames:

1. Windows services TestOrchestratorWeb/Worker/BuildbotMaster/
   BuildbotLocal/BuildbotSSH → new Arktos-based names; the upgrade path
   must stop and unregister old services and register the new ones.
   Update tests asserting on the names.
2. Linux services testorchestrator-web/worker.service and the paths
   /opt/testorchestrator, /var/lib/testorchestrator, /etc/testorchestrator
   plus the system user: rename with an upgrade migration that moves or
   links existing data. CLI --payload/--data/--config defaults follow.
3. Backup file names testorchestrator-settings-*.tobackup may change;
   restore MUST keep accepting the old file names. The internal magic
   header is independent — keep it stable.
4. Database file testorchestrator.db: either keep the name (preferred,
   document why) or implement a rename step in the upgrade covering
   downgrade_guard.py and seed_preview.py.
5. Do NOT rename TO_* environment variables — customers already use
   them, they are not the product name.

### T26 — rename tier 3: installers, packaging, docs

1. Installer and release file names
   (TestOrchestrator-Buildbot-Worker-Setup-*.exe,
   testorchestrator-<ver>-linux-x86_64.tar.gz etc.), the NSI installer's
   folders, shortcuts and registry key, build-scripts/_common.py,
   scripts/, and the .github/workflows globs that match on file names —
   rename together, consistent with T25's service names.
2. Docs and manuals: README, CHANGELOG references going forward,
   docs/ (~25 files), Manuals-Doc — visible product name updates.
3. The Python package `testorchestrator` stays as-is (invisible to
   users); if a rename is ever wanted it is a separate mechanical change
   outside this queue.
4. Rebuild installers only if the build pipeline is runnable in this
   environment; otherwise document exactly what must be rebuilt at release
   time in the commit body and the changelog.

### T27 — static analysis pass (SonarLint LSP, final row)

Runs only after every other row — including the rename rows T23-T26 — so
the analysis covers the final codebase state.

Toolchain (same as the Renku sessions, verified present on this machine):
the SonarLint language server from
`~/.devin/extensions/sonarsource.sonarlint-vscode-6.5.0-linux-x64`
(server/sonarlint-ls.jar, java under its jre/) driven over LSP in batch
mode with the `sonarpython.jar` analyzer — adapt the approach of
`/home/szefi/Documents/renkuos/tools/sonar_scan.py` (read it first);
Python files need no compile_commands. Write the driver as
`tools/sonar_scan.py` in this repository so the gate is versioned.

1. Build the batch driver: initialize the workspace, open each Python
   file under testorchestrator/ (and tests/), collect
   publishDiagnostics notifications, write results to a JSON artifact.
   Exclude .venv, migrations/versions (generated headers aside, alembic
   files are exempt by project convention only if they produce noise —
   justify either way in the commit body).
2. Baseline: run over the whole codebase and classify findings. The
   December 2026 SonarLint remediation (commits 83e9dd8b, 6569ab43,
   081bc7f8) drove the pre-existing code to zero hotspots — expect the
   TM module work (2.9.0) to be the source of new findings: report
   computation, copy engine, import apply, large route modules.
3. Remediate following the established pattern: decompose monoliths into
   focused helpers, no behavioral change, tests stay green. Cognitive-
   complexity and duplication findings in TM code must reach zero;
   genuine false positives may be suppressed per-line with a written
   justification comment, never whole rule categories.
4. Wire the scan into .devin/verify-task.sh as a final step so no future
   row can regress: fail on any new Major-or-higher diagnostic in
   changed files, grandfather pre-existing minor findings only via an
   explicit versioned baseline file with justification.
5. The scan is heavyweight (JVM startup plus per-file analysis): it
   belongs in the external verification phase only, never inside an
   implementation agent. Document exact usage in AGENTS.md.


### Implementation/repair outcome

- The first all-files external scan correctly exposed real code debt rather
  than a gate misconfiguration: duplicated literals, deprecated UTC calls,
  unused/dead code, loop-closure capture, nested conditional and regex
  findings, composite test assertions, and a large `python:S3776`
  cognitive-complexity inventory dominated by TM copy/report/specification/
  execution/document/storage/link/intake modules.
- Remediation followed the established behavior-preserving pattern: large
  routes/services/builders were decomposed into focused helpers, literals and
  control flow were clarified, deprecation/unused/dead-code findings were
  repaired, and composite test assertions were split without changing their
  expectations. No schema migration or intentional behavioral change was
  introduced. One narrow per-line `NOSONAR` suppression remains for Flask's
  required after-request response return, with an inline justification.
- Final external verification passed on 2026-12-16: py_compile of all changed
  Python files, TM Jinja parse, fresh-database alembic migration chain,
  memory-capped TM/module/workspace regression core 368 passed in 268.16s,
  and the all-files SonarLint scan covered 390 files with 0 file errors,
  5 minor/low diagnostics and 0 Major-or-higher diagnostics.
- Finalize removed exactly those five trivial minor residuals (`tuple()`
  constructor literals and redundant exception classes in caught subclass
  tuples). Post-correction py_compile passed, 24 focused issue-tracker and
  service-rename tests passed in 11.57s, and a targeted two-file SonarLint
  probe reported 0 diagnostics. No full post-cleanup JVM scan was rerun in
  the finalize agent; because the authoritative full scan had no other
  findings, there is no known remaining diagnostic.

### T28 — Delta2 VER core: version integrity (VER-01..06)

Spec: `docs/tm/TestManagement_Specification_Delta_2.md` section 1. This row
is the foundation for T31/T32/T33/T38/T40 — the locking and copy-on-edit
semantics must be exactly right.

1. VER-01: a case version with at least one execution result is locked for
   title, summary, preconditions, postconditions, steps, execution type and
   importance. VER-02: editing a locked version creates the next version as
   a copy, opens it for editing, tells the user; new version starts in Draft
   when the project requires review, otherwise the project default state.
   VER-05: mandatory change note on VER-02-created versions; every version
   carries author/timestamp/change note.
2. VER-03: keywords, attachments, custom-field values, review comments and
   workflow status stay editable on any version including locked ones, each
   change audited.
3. VER-04: sequential never-reused version numbers per case; versions with
   results can never be deleted; the newest result-free version may be
   deleted by spec-edit-rights users only when no plan entry references it.
4. VER-06: same rules for requirements — a requirement version locks once
   any case links to that specific version or a baseline contains it
   (baseline hook may be a no-op until T40, but write the check against a
   single central predicate so T40 only flips it on).
5. Migration (G-05): additive only; existing versions gain author/timestamp
   backfill and nullable change notes; behaviour for existing data unchanged
   until an edit is attempted. Document the behaviour change in migration
   notes.
6. G-03/G-04: audit all state changes; expose version locking/create-next-
   version semantics through the REST API with identical permission checks;
   update the OpenAPI document.
7. Check how the current immutable-versioning implementation already works
   (spec §7.3 versioning was built in the original implementation) — this
   row is a refinement, not a rewrite. Reuse, don't parallel-implement.
   Tests: locked-version edit yields new version; executed content immutable;
   deletion rules; requirement locking on coverage link.

### T29 — Delta2 RES: one result definition (RES-01..06)

Spec section 2.

1. RES-01: strictly increasing sequence number per execution record
   (migration backfills existing rows in recorded-time order). Ordering is
   recorded time then sequence; corrections keep place and increment the
   correction counter.
2. RES-02/03: implement the three definitions (current-in-build, latest-
   overall, earlier-build informational-only) in ONE shared module that
   every screen, report, chart, home widget, export, API response and
   link-layer figure calls. Audit the existing call sites — the current
   implementation has per-feature result aggregation that must converge.
   Reports label which definition they use.
3. RES-04: imported/intake results keep source timestamps and never jump
   ahead of later-recorded results.
4. RES-05: admin-only result deletion recalculates figures, audited.
5. RES-06 acceptance test: prepared dataset — counts identical across plan
   page, execution screen, dashboard, every report and the API. Write this
   as a focused test module.
6. G-05: no behaviour change for existing figures beyond the ordering
   tie-break; document in migration notes if any figure shifts.

### T30 — Delta2 BLD+WFL: build semantics and review workflow completion

Spec sections 3-4. Much exists (D13 built active/inactive; the review
workflow exists since the original implementation) — this row reconciles
with the delta's exact wording.

1. BLD-02 wording flip: reports INCLUDE inactive builds unless filtered
   out — check against the Delta-1 implementation which excluded them by
   default with an opt-in checkbox. The delta-2 default is inclusion;
   implement a filter-out control instead. BLD-04: latest build = most
   recently created ACTIVE build. BLD-05: both flags shown separately with
   one-line explanations.
2. WFL-01: verify the transition table exactly, including Future → Draft
   and Obsolete → Draft (the latter as a NEW version per VER-02). WFL-02:
   project option "author may not approve own version", off by default.
   WFL-03: with review required, editing an Approved version always creates
   a new Draft even without results; without review, in-place editing is
   allowed until results exist (aligns with T28 — coordinate semantics in
   the shared version-edit path).
3. WFL-06: transitions audited with optional comment; comments stay
   attached to the version.
4. Tests per row of the transition table plus the WFL-02/03 options.

### T31 — Delta2 VER comparison (VER-10..14)

Spec section 1 "Version comparison". Depends on T28.

1. VER-10: compare any two versions of a case from case history — per-field
   added/removed/changed across title/summary/preconditions/postconditions/
   execution type/importance/keywords/custom-field values/change notes;
   word-level text highlighting (server-rendered, no new front-end
   libraries — a small server-side word-diff producing safe HTML through
   the existing sanitiser).
2. VER-11: steps compared as a list — added/removed/changed (action and
   expected separately)/moved, matched by position and text similarity.
3. VER-12: same for requirement versions. VER-13: read-only, view rights,
   reachable from plan entries (pinned vs newest). VER-14: 200-step
   comparison opens within 2 seconds — implement efficiently (single-pass
   diff, eager loading) and record a measurement as evidence.
4. UI-02: two-column view with inline highlights and one-click switch
   between side-by-side and unified.
5. API exposure per G-04. Tests: field-level diff correctness, step move
   detection, permission gates.

### T32 — Delta2 VER adoption in plans (VER-20..27)

Spec section 1 "Adopting newer versions in a plan". Depends on T28, T29,
T31 (comparison links).

1. VER-20 newest-eligible-version predicate shared across the module.
   VER-21: indicators in plan, execution screen and plan list (count
   badge per plan — UI-03).
2. VER-22: adoption action for one entry/selection/suite/all-outdated with
   preview listing case/old/new/comparison-link — nothing changes before
   confirmation (reuse the copy wizard's preview-confirm pattern per
   UI-03).
3. VER-23: closed builds frozen — adoption never alters their results or
   counts. VER-24: open-build results against older versions stay,
   flagged "result is for an earlier version", counted in a separate
   needs-re-test figure in readiness reports — never silently not-run.
   VER-25: one audited operation per run listing every entry changed;
   assignments kept.
4. VER-26: plan option auto-adopt at approval time, off by default,
   same rules. VER-27: pinned version becoming Obsolete → entry stays,
   flagged, appears in plan health list.
5. Tests: closed-build freeze, re-test figure correctness, audit content,
   auto-adopt at approval.

### T33 — Delta2 KWV: keywords per version (KWV-01..05)

Spec section 5. Depends on T28.

1. KWV-01: keywords move from case-level to version-level; new versions
   inherit the source version's keywords. Migration KWV-03: copy each
   existing case-level keyword onto EVERY existing version of the case so
   no report changes at upgrade — write a test proving a pre-upgrade
   keyword report is byte-identical post-migration.
2. KWV-02: filters, plan building and keyword reports use the keywords of
   the version in question (pinned in plans, newest in specification).
   KWV-04: import/export/copy wizard/search/API carry per-version keywords.
   KWV-05: editable on locked versions, audited.
3. Audit every existing keyword consumer — this touches search criteria,
   REP charts by keyword, plan-entry building, CSV round-trip.

### T34 — Delta2 REL: test case relations (REL-01..10)

Spec section 6.

1. REL-01/02: typed relation pairs with inverse labels (related-to,
   depends-on/required-by, blocks/blocked-by, duplicate-of/has-duplicate);
   same-project only; self/duplicate/cross-project rejected.
2. REL-03: depends-on and blocks may not cycle — reject with the chain
   shown. Implement iterative deepening or DFS over the directed graph;
   test cycles of length 1..5.
3. REL-04: listed on the case page in both directions with identifier,
   title, workflow status; obsolete cases marked (REL-08). REL-10: case
   deletion removes relations, audited; spec-edit rights required.
4. REL-05: execution screen shows depends-on cases with current result in
   same build+platform (warning by default). REL-06: project option
   "enforce dependencies" blocks result recording when a dependency is not
   Passed there; override by Admin/Test Manager with mandatory audited
   comment.
5. REL-07: adding a case to a plan offers its dependencies (one
   confirmation, individually deselectable). REL-09: copy wizard copies a
   relation only when both ends are in the copy set, otherwise omits and
   lists in the copy report; import/export/API/search support relations.
6. Permission matrix addition per spec section 15; API per G-04.

### T35 — Delta2 MON: watching changes (MON-01..06)

Spec section 7. In-app only — never any outbound message (spec §0).

1. MON-01/02: watch requirements, requirement specifications, cases;
   feed entries for new version, status change, link/unlink, coverage
   change, new review comment, relation change, removal.
2. MON-03: "Watched changes" page newest-first with object/type/unread
   filters; nav + home widget unread counts; mark read individually/all.
3. MON-04: opt-in auto-watch of created/owned objects per user preference.
   MON-05: feed entries filtered by current view rights; configurable
   retention (default 90 days) cleaned by the existing scheduler; max
   1,000 watched objects per user enforced.
4. MON-06 + G-04: full API. Audit/permission matrix per spec section 15.

### T36 — Delta2 TPL: text templates (TPL-01..06)

Spec section 8.

1. TPL-01/02: templates with name/target-field/rich-text/scope — the nine
   target fields; global (Admin), project (Manager/Designer), personal
   scopes; one default per field+scope with personal-over-project-over-
   global override.
2. TPL-03: pre-fill new-object fields with applicable default; "Insert
   template" control in editors (cursor insert or confirmed replace —
   CSP-safe, no inline handlers, reuse existing UI script patterns).
3. TPL-04: placeholders project code/today/current user/identifier
   resolved on insertion; unknown placeholders untouched. TPL-05: same
   rich-text sanitising as everywhere. TPL-06: template changes never alter
   derived content; project templates includable in copy wizard.
4. Permission matrix + API per spec.

### T37 — Delta2 ITG: native issue tracker adapters (ITG-01..07)

Spec section 9. Builds on T16's connection infrastructure — extend the
existing adapter registry, do not parallel-implement.

1. ITG-01: native adapters for Jira (Cloud + Data Center), GitHub Issues,
   GitLab Issues, Redmine, Mantis, Bugzilla, YouTrack; generic REST remains
   for others. ITG-02: per-adapter capability declarations with graceful
   degradation to link-only and UI disclosure.
2. ITG-03: create-from-failed/blocked pre-fill (title, description, case
   identifier+version, failed step, expected/actual, build, platform,
   back-link), editable before sending, auto-linked. ITG-04: per-project
   mapping screen with test call before saving.
3. ITG-05: status sync on the existing scheduler with backoff, rate-limit
   respect, configurable lookup caching. ITG-06: secrets store, TLS verify
   default, timeouts, private/loopback/link-local refusal unless an Admin
   explicitly allows a host. ITG-07: connection-level audit + operational
   logs.
4. Testing reality: no live external trackers exist — implement adapters
   against documented vendor REST shapes with monkeypatched/in-process
   HTTP verification, and record that limitation honestly in the commit
   body and tracker. Never fake a live integration claim.

### T38 — Delta2 CTR: code repository links (CTR-01..06)

Spec section 10. Depends on T28 (script links are per-version).

1. CTR-01/02: admin-defined repository connections (GitHub, GitLab,
   Bitbucket, generic Git web URL), reusing existing Firn repository
   connections/credentials where present; Manager binds connections to
   projects.
2. CTR-03/04: script links (repository, path, branch/tag/commit) on case
   VERSIONS, carried to new versions and through import/export/copy/API;
   case page renders links opening the file in the repository; optional
   existence check.
3. CTR-05: automated cases may reference Firn-discovered items through the
   existing link layer. CTR-06: ITG-06 credential/TLS/private-target rules.
4. API per G-04.

### T39 — Delta2 ERS: external requirement sources (ERS-01..06)

Spec section 11. Reuses ITG connection/credential handling (T37) — if T37
is not done when this starts, implement the shared connection base first
and let T37 extend it.

1. ERS-01/02: admin-defined sources (Jira, GitHub, GitLab, Redmine, generic
   REST with field-mapping profile), Manager binds to a requirement
   specification with query + field mapping.
2. ERS-03: one-way sync, on-demand or scheduled; first run requires
   preview-confirm (create/change/obsolete/unchanged), unattended optional
   afterwards. ERS-04: changed source item → new requirement version with
   automatic change note; local-only fields untouched; removed/closed items
   mark Obsolete, never delete. ERS-05: source reference with back-link;
   mapped fields blocked for local editing with master-note.
3. ERS-06: per-run logs stored like import/copy runs; ITG-06 rules.
4. Test with in-process fake sources; never claim live integration.

### T40 — Delta2 BSL: baselines (BSL-01..07)

Spec section 12. Depends on T28/T29/T31.

1. BSL-01/02: immutable plan baselines (entries+pinned versions, platforms,
   builds+state, per-build result summaries, assignments, coverage) and
   specification baselines (suite tree, case versions+statuses, requirement
   versions, links, relations, keywords) — snapshot serialization must be
   compact and checksummed (BSL-03).
2. BSL-03: manual creation or automatic on build-close/plan-completion per
   project option. BSL-04: compare two baselines or baseline-vs-current —
   entries added/removed, version changes linking to the VER-10 comparison,
   status/result/coverage changes; exportable in every existing report
   format.
3. BSL-05: baseline-contained versions count as locked for VER-06 — flip
   on the central predicate hook left by T28. BSL-06: no editing; create
   needs Manager/Admin; delete Admin-only with mandatory audited reason.
   BSL-07: primary database or configured storage destination, included in
   storage migration.
4. Permission matrix + API per spec.

### T41 — Delta2 XCH: XML exchange (XCH-01..09)

Spec section 14. Depends on T33/T34/T38 (payload includes per-version
keywords, relations, script links).

1. XCH-01/02: XML export+import for suites/cases, requirement
   specifications, plans and execution results; published schema per format
   with version attribute; validation errors carry line and element.
2. XCH-03: hardened parsing — no external entities, no DTDs, entity
   expansion disabled, size/depth/element-count limits; clear rejection
   messages. Use defusedxml if already in the dependency closure, otherwise
   implement equivalent hardening over the stdlib parser — check
   dependencies before adding anything.
3. XCH-04: preview-confirm-atomic per existing import behaviour; conflict
   policies skip/create-new-version/rename; per-object report. XCH-05:
   attachments embedded (size limit) or archive-referenced, normal type/
   size checks and active storage destination. XCH-06: results import by
   case identifier + plan/build/platform names, source timestamps (RES-04),
   origin "import", unmatched-row choice. XCH-07: foreign-XML mapping
   profiles saved per project.
4. XCH-08 acceptance test: export project → import into empty project →
   identical content with regenerated mapped identifiers incl. relations
   and links. XCH-09: JSON/CSV untouched.
5. Permission matrix addition: XML import/export is Admin+Manager only.

### T42 — Delta2 PLG: extensions (PLG-01..08)

Spec section 13. Independent but deliberately late — extension points are
most useful once the surfaces they extend exist. The spec itself flags
this as the riskiest item: in-process extensions trust the installing
administrator; implement exactly as specified, no half-measures, no stubs.

1. PLG-01/02: extensions are Python packages installed server-side by the
   administrator (no web upload/install); Settings lists name/version/
   author/compatible-versions/capabilities/state; enable/disable without
   restart; incompatible refused at start with reason shown.
2. PLG-03 extension points: report kinds, tracker adapters, requirement
   source adapters, import/export formats, read-only panels in defined
   slots on case/requirement/plan/execution pages, read-only event
   observers. PLG-04: documented service interface only — no role bypass,
   no direct table reads, core data changes only through the interface.
3. PLG-05: fault isolation — a failing extension never breaks a core page;
   error logged and shown in its entry; repeated failures (configurable
   threshold) auto-disable with audit. Acceptance criterion 8 tests this.
4. PLG-06: server-side template rendering; extension scripts/styles served
   from the extension's own package under the product origin; no inline
   script ever (CSP unchanged). PLG-07: settings/secrets through existing
   stores. PLG-08: admin-only audited management; unsigned extensions
   labelled as such.
5. Ship one minimal example extension under `examples/` exercising a
   report kind and a read-only panel, used by the tests.

### T43 — Delta2 final acceptance pass

Spec section 17 plus G-01..07 and UI-01..06. Mirror the Delta-1 T22
approach: numbered verification of all ten acceptance criteria with a
traceability matrix (`docs/tm/DELTA2-ACCEPTANCE-MATRIX.md`), fix gaps
found, update User/Admin manuals, update the 2.9.0 changelog (concise
release-note style per AGENTS.md), update DELTA2-IMPLEMENTATION-TRACKER.md
statuses. Verify the out-of-scope negative criteria: no user groups, no
outbound notifications, no custom roles, no direct-database tracker
adapters — grep-level proof, not just absence-of-evidence. Verify G-02
module-off invisibility and keyboard/accessibility per UI-06.


### T44 — FIX: requirements tree internal error on migrated legacy data

The requirements page of a project answers 500 on databases upgraded from
pre-D8 data. Traceback from the demo instance:

    File "testorchestrator/tm/req_routes.py", line 168, in req_tree
      _spec, created = ensure_default_requirement_specification(project)
    ...
    KeyError: 'functional'

The demo database was seeded before the requirement-specification
restructure with lowercase type values ('functional'); the current enum
expects uppercase members. SQLAlchemy raises KeyError when hydrating rows
whose stored value is not a valid enum member. Root-cause fix, not a
display patch:

1. Audit every enum-backed column for case/format drift between legacy
   seeds/imports and current enums (requirement type/status/priority at
   minimum; check case execution type/importance and result statuses too).
2. Ship a data migration normalizing stored legacy values to the current
   enum members. G-05: document the normalization in the migration notes.
3. Add a regression test that seeds lowercase-typed legacy rows and loads
   the requirements tree page — must render 200. The same root cause also
   500s the coverage view (confirmed on the demo: the enum values live on
   the requirement-specification type, LookupError 'functional' is not
   among the defined enum values); cover the coverage page in the
   regression test as well.
4. While there: the ensure_default_requirement_specification path runs on
   every tree load; make sure it does not write on mere reads for projects
   that already have specifications.

### T45 — FIX: workspace context lost navigating to Settings/administration

Reproduced on the demo: working inside the Arktos Drumlin workspace,
navigating to the administration/settings area returns the user to the
Arktos Firn workspace afterwards. The workspace selection is persistent
per user; administration pages are workspace-neutral and must not reset
it. Investigate how the workspace switch state is read/written on system
pages — likely a system-page navigation path that initializes the
workspace to the default (Firn) instead of preserving the stored
selection. Fix so workspace-neutral administration pages leave the stored
workspace untouched, with a regression test covering: Drumlin active →
visit settings → return to Drumlin.

### T46 — UI: execution run panel step layout side by side

In the execution run panel each step currently renders the action text
with "Expected: ..." wrapped underneath it, consuming vertical space and
breaking scanability. Render action and expected result as two columns
next to each other (action left, expected right), with the step-result
dropdown and actual-result input aligned below or beside per the design
system. Keep keyboard operation (EXE-10) and narrow-width behavior sane —
columns may stack below a defined width, but at full HD they must be side
by side.

### T47 — UI: actual-result rich text and attachments in run panel

The actual-result field in the run panel is a plain one-line input.
Upgrade it to the established rich-text pattern: multi-line markdown with
the server-rendered preview used everywhere else (delta D15). Additionally
the run panel must allow attaching one or multiple files directly to the
execution/step result — reuse the existing attachments infrastructure
(ATT-01..06 already supports execution and execution-step attachments;
this row wires it into the run panel UI). CSP-safe, keyboard-operable,
design system classes only.

### T48 — UI: result button semantic colors

The execution run-panel result buttons currently render Passed in blue,
Failed in red, Blocked and Skipped both in yellow-ish tones. Per user
decision: Passed = green with legible (contrast-checked) text, Failed =
red, Blocked = light blue, Skipped = yellow. Implement as design-system
tokens in app.css (the marked TM components block), not per-template
overrides; check both light and dark themes for contrast; keep the
text+symbol treatment so color is never the sole encoder (UIX chips
rule). Update the existing template-lint/contrast expectations if a test
pins the old colors.

### T49 — UI: execution view filter bar organization

The execution view filter bar (Build, Platform, Text, Identifier, Current
result, Latest result, Assignee, Keyword, Priority, Importance, Suite,
plus the earlier-builds checkbox and Filter/Printable HTML/Export CSV
actions) is loosely wrapped and misaligned. Reorganize into an aligned
grid: logical grouping (selectors, text filters, result filters),
consistent control widths, labels aligned, actions in a defined actions
row or aligned end group. Printable HTML and Export CSV stay visible but
visually separated from the filter controls.

### T50 — UI: Actions dropdown menus on specification and plans pages

Secondary actions currently render as long horizontal rows of equal-weight
buttons. Specification tree page: Import CSV, Export CSV, Generate
document, Generated documents, Copy to project…, Copy from another
project…, Copy reports. Plans page: Copy plan to…, Copy plan from another
project…, Copy reports. Consolidate into a single "Actions" dropdown menu
placed immediately right of the primary create button (Create suite /
New test plan), with the former buttons as menu items. Requirements:
keyboard-operable (arrow keys, Escape, focus return), ARIA menu semantics,
CSP-safe (no inline handlers — extend the existing UI script module),
closes on outside click, permission-gated items hidden as today. Reuse
for both pages via one shared macro/script.

### T51 — UI: new test plan form layout redesign

The new-plan form is visually broken: the Description textarea and its
markdown preview float in a center column while Name/Planned start/Planned
end/Owner scatter around it, the auto-adopt checkbox explanation is
cramped in a narrow column, and the Platforms box spans arbitrarily.
Redesign to the design-system form grid: logical vertical grouping
(identity, schedule, options, platforms), full-width description with the
preview directly beneath it, aligned labels, sane full-HD proportions.
Apply the same pass to the edit-plan form which shares the layout.

### T52 — UI: project header tab bar consistency

The project tab bar (Overview, Specification, Requirements, Plans,
Executions, Reports, Keywords, Platforms, Inventory, Members, Settings)
fits one row on the Overview page but wraps Members/Settings onto a
second row on the Plans page, with a doubled border artifact and clipped
action buttons below. Make the bar consistent on every project page: one
row at full-HD width, uniform padding, single bottom border, defined
behavior for narrow widths (horizontal scroll or compact labels — pick
one and apply uniformly). The 2.8.2 fix for the Orchestrator project tab
bar (padding tightened so all tabs fit one row) is the reference pattern.

ADDITIONAL user decision (review session): the project tab bar must be
renamed and reorganized into exactly this order and naming:
1. Overview
2. Requirements
3. Test Plans (currently labeled "Plans")
4. Test Cases (currently labeled "Specification")
Update every reference: navigation labels, page headings/breadcrumbs,
and any user-facing text that still says "Specification" where the tab
concept is meant (internal route/module names may stay as-is; this is
a user-facing labeling change). Regression-test the order and labels.

ADDITIONAL user decision 2 (review session): the secondary project tab
bar items Keywords, Platforms, Inventory and Members must be moved under
the project Settings area (the settings page redesigned in T65) — they
are project configuration/administration, not primary workflow tabs.
After this move the project tab bar contains exactly and only:
Overview, Requirements, Test Plans, Test Cases.
Implementation notes: the moved pages keep their existing functionality
and permission checks unchanged; only their navigation placement
changes — they become entries/sections within the project settings
area (cross-reference T65, which redesigns that page's tile layout and
must incorporate these items). All existing links/bookmarks to the old
locations must either redirect or the pages must remain reachable at
their URLs — do not break deep links. Update every navigation reference,
breadcrumb and user-facing label. Regression-test that the project tab
bar renders exactly the four primary tabs, that the four moved items
appear in project settings, and that permission gating is unchanged.

### T53 — UI: Arktos Drumlin home dashboard

The Drumlin module home should offer a dashboard comparable to the Firn
dashboard: meaningful glanceable content for the signed-in user — my open
assignments, watched-changes unread count (once T35 lands; design the
slot now), active plans progress across visible projects, recent
executions, uncovered-requirements highlights. Reuse existing home
widgets (REP-41) where they fit, respect every visibility rule
(private projects, ACC-30/31/32), keep the design system. This is a
layout+composition row over existing data sources — no new metrics
invention.

Concrete evidence from the demo with widgets enabled: the existing REP-41
widgets are visually unacceptable — the assignments widget renders four
bare oversized number tiles with a detached status-chip row, the plan
progress widget crams a full table into a narrow card so identifiers wrap
(SHOP-PLAN-0001 over three lines), progress bars shrink to slivers and
result chips stack in a clipped narrow column; the page itself renders in
the narrow content width with acres of unused space at full HD. The
dashboard redesign must include the visual redesign of these widgets
themselves (proper card proportions, table columns sized so identifiers
never wrap, readable progress visuals) on the wide layout — matching or
exceeding the Firn dashboard's density and polish.

### T54 — UI: settings restructure with module sections

Two problems merged into one redesign:
1. The TM Administration card on the Drumlin settings page is a bare
   middot-separated link list (Attachment settings, Storage destinations,
   Review workflow, Project option defaults, Copy settings, Document
   settings, Home page widgets, Custom fields, Issue trackers, REST API
   settings) — inconsistent with the settings-hub card pattern.
2. The settings overview page renders narrower than the other settings
   pages (missing wide content class) and has no module organization.

Redesign: the settings hub gains three sections — General (suite-wide:
users, SSO, database, backup, licence, modules, network…), Arktos Drumlin
(the TM administration settings as proper cards), Arktos Firn
(orchestrator-specific settings). Settings listed under their section.
Module-off states hide the corresponding section (G-02). Full-HD width
consistent with the other settings pages. Permission-gated as today.

### T55 — UI: modules settings page design conformance

The System → Modules page violates the design system:
1. Buttons use legacy classes (btn btn-secondary btn-sm / btn-primary)
   that do not exist in app.css — they render as unstyled native buttons.
   Convert to the design-system button vocabulary (button/secondary/small
   as defined in app.css) including the confirm-dialog buttons.
2. The page lacks the brand-hero IT-Space header other system pages use
   (licence.html: <div class="brand-hero"><h1>System → Licence</h1></div>).
   Add it consistently. Audit whether other system templates miss the
   brand-hero (only 3 of 28 have it — check which pages the pattern
   actually belongs to per the licence page precedent before mass-adding;
   the row covers Modules plus a documented decision).
3. The table uses class="table" — check against the design-system
   data-table vocabulary.

### T56 — UI: user access page dual-module section naming

templates/system/user_access.html: the card titled "Arktos Drumlin"
contains settings for BOTH modules — Arktos Drumlin access, Arktos Firn
access, Drumlin role, default workspace, assignment notifications — and
the submit button reads "Save Arktos Drumlin settings". Since the section
is suite-wide, retitle it to the global product name "Arktos Cryosphere"
and adjust the button text accordingly. Check for other user-visible
strings in the same page with the same mistake.

### T57 — UI: audit trail plain-English details

The System → Audit list is cryptic: event names like page.audit /
page.users and detail strings that are raw routes (/system/audit). Make
the audit trail talkative in plain English: details must read as
sentences — "admin viewed the audit page", "admin opened user
administration" — including object names where meaningful ("tester2
added to project SHOP as Tester"). Approach: prefer enriching detail at
record time (record_audit call sites) with a small helper for the common
page-view events; do not rewrite historical rows, but the migration notes
must say so. Keep the raw event type column for filtering. CSV export
carries the same plain-English details.


### T58 — UI: issue tracker connection form redesign

The issue tracker settings create-connection form has the same broken
floating layout as the new-plan form: Name/Type/Base URL scatter across a
loose grid, Credential reference and the Field mapping JSON textarea float
in a detached right column, the URL-pattern row wraps arbitrarily and the
form reads as accidental rather than designed. Redesign to the
design-system form grid (same pattern as T51): logical vertical groups —
identity (name/type/base URL), credentials, URL patterns, field mapping —
with aligned labels, full-width JSON textarea with its template-help text
beneath, and the create action in a proper form-actions row. Apply the
same pass to the edit form of an existing connection, which shares the
layout, and check the project-level mapping screen for the same disease.


### T59 — UI: storage destinations form redesign + Drumlin admin form sweep

The Arktos Drumlin storage destinations page has the same broken floating
form layout as the issue tracker connection form (T58) and the new-plan
form (T51): fields scattered across an accidental grid, detached columns,
arbitrary wrapping. Redesign to the design-system form grid.

Width is part of the defect, here and across the swept pages: these admin
pages render in a narrow content column even at full HD while sibling
system pages use the wide content class. The redesign must put every
swept page on the wide layout and proportion its forms/tables for
full-HD width — consistent with the settings-hub width fix in T54, not a
one-off per page.

Because T51/T58/T59 are the same disease in different places, this row
additionally sweeps every remaining Drumlin administration settings form
for the pattern — attachment settings, review workflow settings, project
option defaults, copy settings, document settings, home page widget
settings, custom field definitions, REST API settings — and aligns them
all to the same form grid in one pass rather than fixing them one report
at a time. The sweep list is explicit: enumerate every template under
tm/templates rendering a settings/administration form, convert or
document each one. If a shared form-grid macro emerges during this row,
T51/T58 should reuse it (note the dependency in their rows when done
first).

Concrete evidence from the copy settings page (in scope of the sweep):
select controls are so narrow their option text clips mid-word
("rename with suffix \"(cc", "reset copied cases and") — controls must
be sized to their content or wide enough that option text never
truncates; check every select/input in the swept pages for clipping.


### T60 — UI: remove spec-requirement IDs from user-visible text

User-visible pages leak internal specification requirement identifiers.
Example on the custom fields page: "System-level definitions (CF-01).
Enable fields per project under the project's settings. Type changes are
blocked once values exist — retire and recreate instead (CF-05)." — the
(CF-01)/(CF-05) references are meaningless to users. A scan finds these
across at least 7 TM template files: CF-01, CF-04, CF-05, EXE-21, VER-01
and likely more (grep for the full ID family: CF/ATT/EXE/REP/BLD/PLAN/
SPEC/REQ/ACC/KW/PLAT/ASG/IMP/SRC/OPT/PRI/MIL/INV/CPY/STO/LNK/ISS/API/
VER/RES/WFL/KWV/REL/MON/TPL/ITG/CTR/ERS/BSL/PLG/XCH/UIX/TIM followed by
digits, in both templates and flash/error messages).

Per user decision: remove the IDs entirely — do NOT keep them in
parentheses or tooltips — and where the reference carried meaning, write
plain-English explanation instead ("System-level definitions. Enable
fields per project under the project's settings. Type changes are blocked
once values exist — retire and recreate instead."). The scan must cover
both rendered template text and user-facing strings in route modules
(flash messages, error text, button labels). Requirement IDs stay welcome
in docs/, commit bodies and internal comments — never in the UI. Add a
template-lint rule to tests/test_tm_template_lint.py rejecting these ID
patterns in templates so they cannot regress.


### T61 — UI: latest-executions case titles link to the execution

In the Latest executions tables (project dashboard, module home, wherever
they render) the case identifier+title text is dead text. Per user
decision the title must be a link navigating to that execution — the
execution in its plan/build/platform context (the execution view focused
on the entry, or the execution detail/history view, whichever target the
existing navigation model offers; use the deepest useful existing target
rather than inventing a new page). Apply consistently to every rendering
of the table, keyboard-focusable, design-system link styling.


### T62 — UI: sidebar module label contrast + selected project display

Two sidebar defects in the Drumlin workspace:

1. The "ARKTOS DRUMLIN" section label renders in blue text on the dark
   sidebar background — effectively unreadable (fails any reasonable
   contrast measure). Fix through the theme tokens in both light and dark
   themes; check the same label style in the Firn workspace and anywhere
   else sidebar section labels render.
2. Per user decision: when a project is selected, the project must be
   written under this module section in the sidebar. T22 supposedly added
   a collapsible "Current project" sidebar group on project-scoped pages —
   verify what exists: if present but broken/missing in the reported
   state, fix it; if absent, implement it. The project entry shows the
   project name (and code), links to the project overview, and the
   project-scoped navigation reflects the selection. Behavior on pages
   with no project context stays clean (no empty artifacts).


### T63 — UI: About tab in Settings

User request: create an About tab under Settings, positioned after the
Licence tab. It must display the current application version (read from
the single version source of truth used elsewhere — do not hardcode) and
the following user-supplied text, verbatim:

About Arktos Cryosphere

Arktos Cryosphere is the name of our complete test suite. It combines
two words, and each one tells part of the story.

Arktos is the ancient Greek word for "bear". It also came to mean
"north", because the constellation of the Great Bear (Ursa Major)
points toward the North Star. That is why our logo shows a polar bear,
a globe and the North Star's light.

Cryosphere (pronounced KRY-oh-sfeer) is the Earth science term for all
the frozen parts of our planet: glaciers, ice sheets, sea ice, snow and
permafrost. It comes from the Greek kryos, meaning "icy cold", and
sphaira, meaning "sphere".

Put together, the name means roughly "the bear's frozen world". Arktos
Cryosphere is the one place where both of our products live. You can
switch between them in Settings, and each one works on its own or
together with the other.

The two products

The product names come from the same frozen landscape, and each one
describes what the product does.

Arktos Drumlin (DRUM-lin) is our test management product. A drumlin is
a smooth hill that a moving glacier leaves behind. In the same way,
Arktos Drumlin holds the lasting record of your testing: specifications,
plans and results.

Arktos Firn (pronounced like "fern") is our test orchestration product,
also known as TestOrchestrator. Firn is the granular snow that
gradually packs down into glacier ice. In the same way, Arktos Firn
takes your work in motion, such as test runs and executions, and turns
it into solid, reliable results.

Both drumlins and firn are part of the cryosphere, so the product names
fit naturally inside the suite name. Firn becomes ice, the ice moves,
and the drumlin is what it leaves behind.

Presentation requirements: render with the IT-Space brand-hero header
consistent with the Licence page (T55-era design language); structure
the two sections (suite story / the two products) with clear headings;
the version display must reflect the running build's version. No spec-ID
references anywhere (T60 rule). Regression-test that the tab renders in
both workspace contexts and that the version string matches the package
version source.


### T64 — UI: sidebar navigation disappears in Settings

User-reported: when navigating to Settings, the sidebar navigation
entries (Home, Projects, etc.) disappear entirely. They only come back
after clicking the module name in the top bar again. This is not
acceptable: the user is still inside the module workspace when visiting
module-relevant settings, and navigation must not vanish.

Investigate the root cause first — likely the settings routes render a
layout/sidebar variant that lacks the module navigation context, or the
workspace/project context is dropped when building the sidebar on
settings pages (compare with the T45 workspace-preservation fix; this
may share the same context-propagation root cause but is a distinct
user-visible defect).

Required behavior: the module workspace navigation (Home, Projects,
and the other module sidebar sections the user had before entering
Settings) remains visible and functional on all settings pages. The
Settings section itself may be added/highlighted within that navigation,
but existing entries must never disappear. Verify in both workspaces
(Drumlin and Firn) and at multiple entry points: settings hub, module
settings pages, system settings. Regression-test that the sidebar on
settings pages contains the same primary navigation entries as the
module home page.


### T65 — UI: project settings page alignment and width

User-reported with screenshot: the project settings page is misaligned.
The "Areas and integrations" tile row renders with inconsistent tile
widths and heights — labels wrap arbitrarily ("Arktos Firn links" over
three lines, "Issue tracker mapping" over two, others on one), tiles
stretch to different sizes, and the grid looks accidental rather than
designed. The "Administration" row below (Edit project, Put on hold,
Close (read-only), Archive) is more regular but part of the same page.

Additionally the user requires: the width of these menus/pages is still
not good — make it wider, like the Firn workspace pages. The page must
use the wide content layout proportional to full-HD rather than the
narrow column.

Redesign requirements: consistent tile sizing within each section row
(uniform heights, labels that fit without arbitrary wrapping — shorten
or restructure labels if needed), aligned grid with deliberate column
count at full-HD width, sections visually grouped with clear headers,
all using the design-system card/tile vocabulary rather than ad-hoc
button clusters. Check both themes. Regression-test the page renders
all area links and administration actions with the new layout, and that
permission gating still hides administration actions from roles that
may not use them.


### T66 — UI: specification tree drag-and-drop + create suite placement

User-reported interaction gaps in the Test cases tree (screenshot
evidence): currently reorganizing the tree requires no direct
manipulation at all. Requirements:

1. Test cases must be draggable from one suite into another suite
   (including the tree root if that is meaningful in the model) with
   clear drop-target visual feedback. Multi-select drag if cases can be
   selected via the existing checkboxes — at minimum single-case drag.
2. Test suites must be draggable under another suite or back to the
   tree root, re-parenting the whole subtree. Cycle prevention: a suite
   can never be dropped into itself or its own descendants — validate
   server-side, never trust the client.
3. The "Create suite" action must be repositioned: user decision is
   that it belongs under the filter field and filter help text in the
   tree panel, not wherever it currently sits.

Implementation guidance: server-rendered UI, so implement drag-and-drop
with a small vanilla-JS module (no new framework) using HTML5 drag
events or pointer events; a single backend endpoint (or two) performs
the move with permission checks (case editing requires the same role
rules as existing case operations), cycle validation for suites, audit
records for every move, and correct behavior for cases in any workflow
state — investigate whether moving a case between suites interacts with
versioning/locking semantics from T28 (suite membership is case-level,
not version-level, but verify and document). The tree must refresh or
update in place after a drop; failures surface a visible error, never
a silent no-op. Keyboard accessibility: provide a non-drag alternative
(move-to dialog or cut/paste style action) so the operation is possible
without a mouse. Regression-test: backend move endpoints (success,
permission denial, cycle rejection, root move), and template-level
presence of the drag affordances and the repositioned create-suite
control.


### T67 — UI: search page width and form redesign

User-reported with screenshot: the Search page is not wide enough and
does not look good. Visible defects:

1. The page renders in a narrow content column instead of the wide
   full-HD layout used elsewhere after the T54/T59 width fixes.
2. The form grid is irregular: the "Keywords (comma-separated)" row has
   an orphaned bare select showing "any" wrapping onto its own line
   beneath the input — clearly a broken control pairing (probably the
   keyword match-mode select that belongs beside its input).
3. Field widths and help-text placement are uneven — help text wraps
   into tall narrow columns ("Title, summary, preconditions,
   postconditions or steps" over four lines) while other fields have
   none visible.
4. The "Saved search filters" panel is cramped inside the narrow
   column.

Redesign requirements: wide content layout proportional to full HD
consistent with the post-sweep pages; a deliberate responsive grid with
aligned, consistently-sized fields; each filter control pairing kept
together on one line (input plus its mode select); help text concise
and consistently placed; the saved-filters panel using available width
with a proper empty state. Use the sectioned-form design-system CSS
introduced in T51 rather than ad-hoc layout. Verify search still
submits every filter correctly (no functional regression — the filter
combination logic is covered by existing tests, extend if needed) and
regression-test rendering in both themes.


### T68 — UI: sidebar navigation instability entering a project

User-reported: the Home and Projects menu entries in the sidebar
switch/change when navigating into a project. Navigation must be
stable: primary module entries never move, disappear, rename, or
reorder depending on context — users build spatial memory and jumping
navigation is disorienting.

Investigate exactly what changes: likely the sidebar renders a
different entry set or ordering on project-scoped pages versus
module-level pages (project-scoped entries may be inserted in a way
that displaces or replaces Home/Projects, or the active-state handling
reorders entries). Cross-reference T62 (selected project display under
the module section) and T64 (navigation must persist in Settings) —
this is the third defect in the same navigation-stability family;
consider whether they share a root cause in how the sidebar builds its
entry list per context.

Required behavior: the primary module navigation entries (Home,
Projects, and the other module-level entries) render identically in
content, order and position on every page of the workspace — module
home, project-scoped pages, settings pages. Project-scoped additions
(e.g. the current-project section from T62) appear in their own
clearly separated area without displacing primary entries. Active
state is communicated by highlighting only, never by reordering.
Regression-test the sidebar entry list (names and order) on: module
home, project overview, each project tab, settings hub, module
settings — asserting identical primary entries everywhere.


### T69 — UI: project name under module name in sidebar header

User-reported with screenshot after T62 landed: the requirement is still
not satisfied. The sidebar header shows "Arktos Cryosphere / Arktos
Drumlin" and a boxed "ARKTOS DRUMLIN" label beneath — but when the user
is inside a project, the project name does NOT appear under the module
name. The user's exact words: put the project name under the module
name, to show which project we are in.

T62 supposedly implemented selected-project display in the sidebar —
investigate what it actually built (perhaps a "Current project"
collapsible group further down the sidebar, or nothing in the header
area) and why the user's requirement is not met in practice. The
required behavior is precise: in the sidebar header area, directly
under the module name (Arktos Drumlin / Arktos Firn), the selected
project's name must be displayed whenever a project is selected —
visible at a glance, styled as a subordinate context line consistent
with the design system, linking to the project overview. When no
project is selected nothing renders there (no empty artifacts).

Verify on: project overview, every project tab, project settings,
execution screens — any page with project context in both workspaces.
Contrast rules from T62 apply (readable in both themes).
Regression-test presence/absence of the project line in the sidebar
header for project-context versus module-level pages.


### T70 — requirement specification form: alignment, rich description, Acceptance Criteria

User-reported with screenshot — three distinct asks:

1. ALIGNMENT BUG: the "New requirement specification" form is not
   aligned — the same broken floating-grid disease as the swept admin
   forms: the Scope description textarea floats in a middle column,
   Title sits isolated bottom-left, Type bottom-right, Status
   bottom-left, fields scattered at inconsistent widths. This form was
   evidently missed by the T59 sweep (it is project-scoped authoring,
   not an admin settings form). Apply the T51 sectioned-form design
   language: logical grouping, aligned full-width-capable layout.
   AUDIT sibling authoring/edit forms in the requirements area (edit
   version, requirement detail edit, external source forms) for the
   same disease and fix in one pass.

2. RICH SCOPE DESCRIPTION: the description field must be bigger and
   properly formattable — user explicitly wants tables, embedded
   screenshots/images, formatted text, bullet points. Investigate what
   T47 built for rich-text actual results with multi-file attachments
   and reuse that infrastructure rather than inventing a parallel one.
   Markdown already exists here (there is a server-rendered markdown
   preview) — determine honestly what the current renderer supports
   (tables? images?) and extend: at minimum markdown tables must render,
   images/attachments must be embeddable and display inline, and the
   editing experience must be comfortable for long text (larger input
   area). Sanitisation rules stay strict — server-side rendered and
   sanitised as now.

3. NEW FIELD "Acceptance Criteria": a new rich-text field on
   requirement specifications, editable with the same capabilities
   (screenshots, tables, formatted text, bullets). IMPORTANT: examine
   the requirement versioning model first — requirement specifications
   are versioned, so the field almost certainly belongs on the version
   record, must participate in version comparison (T31), copy/adoption
   semantics, XML exchange payload (T41), and search content indexing
   where description content is already indexed. Schema migration must
   be additive-only per project rules. The field is optional (empty
   allowed) and displays on the requirement detail view with proper
   rich rendering.

Regression-test: form rendering alignment, markdown table rendering,
image embedding round-trip, acceptance-criteria persistence across
versions/edits, version comparison including the new field, and
XML export/import preserving it.


ADDITIONAL user report (same session, screenshot evidence): the "New
requirement" authoring form has the SAME disease and gets the same
treatment — it is explicitly in scope, not just covered by the general
sibling-form audit. Visible defects: Description textarea floating in a
middle column with the template-insertion controls stacked beneath it
("Insert template" button, "Choose a template..." select, "At cursor"
and "Replace" buttons, "No templates for this field." message — five
stacked artifacts consuming the column), Markdown preview below that,
while Title and Requirement specification sit in side columns and
Group/Type/Priority/Owner/External reference scatter across the bottom
in irregular positions. Requirements for this form: aligned
sectioned-form layout; the template-insertion controls compacted into a
single coherent inline action group attached to the editor toolbar
area (or a popover), never a five-row stack; the description field gets
the SAME rich capabilities as the specification scope description
(bigger editing area, tables, embedded images, formatting, bullets —
shared implementation); and the markdown preview is positioned
sensibly relative to its editor. The acceptance-criteria field from
the main row body applies to requirement specifications; do not add it
to plain requirements unless the data model already distinguishes them
as the same versioned entity — investigate and implement what the model
actually is, documenting the decision.


USER TECHNOLOGY DECISION (applies to this row's rich-text work): the
rich editor is Tiptap — see the T75 detail for the full constraint set
(framework-agnostic vanilla mode, exact pinned version, vendored
offline assets, license recorded, server-side sanitisation
authoritative, no-JS fallback, deliberate extension set). The scope
description, requirement description and the new Acceptance Criteria
field all use the same shared Tiptap integration — build it once in
whichever of T70/T75 lands first and reuse it in the other.

### T71 — UI: test environment inventory page redesign

User-reported with screenshot: the Test environment inventory section
is not good. Defects and requirements:

1. The "New inventory item" inline form crams Name/Address/Purpose/
   Hardware/Owner into one undersized row while the Notes textarea
   (max 2,000 characters) floats oversized at the right, breaking the
   row's visual fit — fields are too small for their content, the notes
   area dominates. Redesign the create/edit experience: either a proper
   sectioned form layout within the page or a dedicated create/edit
   view, using the T51 design language.
2. Make the entire section modern and better: the item table (currently
   bare columns) should present items with the design-system table
   vocabulary — state badges for active/inactive, sensible column
   widths, empty state consistent with other redesigned pages.
3. Notes viewing: user wants to be able to VIEW more about the notes —
   2,000 characters of notes cannot be read in a table cell. Provide a
   proper detail view or expandable display per inventory item showing
   the full notes (rendered, respecting whatever formatting the notes
   support), along with the item's execution-reference history which
   the table currently compresses into a count.
4. Keep all existing behavior: inactive items keep history but cannot
   be selected for new executions; permission checks unchanged.

Regression-test: create/edit/deactivate flows, notes round-trip with
long content, execution-reference display, both themes.


### T72 — UX: issue tracker mapping empty-connection state

User-reported with screenshot: on the project Issue tracker mapping
page, the required "Issue tracker connection" dropdown contains no
selectable predefined connections — the user is stuck with a browser
validation popup ("Please select an item in the list") and no path
forward.

Root cause context: tracker connections are global Drumlin
administration objects (T37) that must be created before a project can
bind one. The page currently assumes connections exist and degenerates
into an unusable form when none do.

Required behavior — honest empty states and guidance:
1. When no active tracker connections exist at all, the mapping form
   must NOT render as a dead required dropdown. Instead the page
   explains plainly that no tracker connections exist yet and links
   directly to the administration area where they are created (link
   visible only to roles that may administer them; others see whom to
   ask). The adapter-capabilities panel wording should likewise reflect
   reality.
2. When connections exist but none are active/bindable, say so
   distinctly from the no-connections case.
3. When connections do exist, the flow works as designed — verify the
   end-to-end bind path with a configured connection in tests.
4. While in this area, audit the sibling integration pages for the same
   dead-empty-form pattern (external requirement sources, repository
   connections, XML exchange import where they depend on pre-created
   global objects) and apply the same honest-empty-state principle.

Regression-test all three states (none / inactive-only / active
present) plus the role-dependent visibility of the administration link.


### T73 — UI: edit/new project form redesign

User-reported with screenshot: the Edit project form is very bad, ugly,
not UI/UX friendly. Visible defects:

1. Same broken floating-grid disease: Description textarea and its
   markdown preview stack float in a middle column; Name, Short code,
   Visibility, Issue tracker connection, Start/End date scatter around
   it at inconsistent widths and positions with no logical grouping.
2. The Visibility select is too narrow — its option text clips
   mid-word ("Private — members onl…"), the same control-clipping
   defect class as T59's copy settings.
3. Help text wraps into tall narrow columns (the tracker-connection
   explanation over six lines).
4. The Project options fieldset below inherits the same incoherent
   placement.

Redesign with the T51 sectioned-form design language: logical sections
(identity / description / scheduling / integration / options), aligned
consistent field widths, controls sized to content (no clipped option
text), concise help text placement, full use of the wide layout.
CRITICAL: audit whether the New project form shares this template or
duplicates the same layout — fix both in one pass. Also audit other
project-lifecycle forms reached from the project settings
administration actions (put on hold, close, archive confirmations) for
the same disease.

Regression-test: project edit round-trip preserves all fields, create
flow works, validation errors render within the new layout, both
themes.


### T74 — FIX: search end-to-end verification + legacy keyword trap

User-reported "the search menu looks like not working". Investigation
evidence gathered live against the demo instance (already fixed there):

- Quick search (q), content text, identifier, status, importance
  criteria all return correct results — the basic search works.
- KEYWORD SEARCH appeared broken in the demo: keyword=smoke returned
  zero results even though cases visibly carried the smoke keyword.
  Root cause: the demo seed (pre-T33 vintage) wrote keyword assignments
  into the LEGACY case-level TMCaseKeyword table, while post-T33
  keyword search correctly reads only per-version keywords
  (TMCaseVersionKeyword via keywords_of_version). Once assignments
  exist at version level, keyword search returns correct results —
  the product search itself is NOT broken.

The real product defect this exposes: the legacy TMCaseKeyword table
still exists in the model, still accepts writes, and rows written to it
are completely invisible to search, usage counts and UI — a silent
data-loss trap. T33's migration converted pre-upgrade rows, but the
table was never retired.

Required work:
1. Investigate every remaining reader/writer of TMCaseKeyword. If it
   is truly dead post-T33, retire it properly: additive-safe migration
   that first copies any straggler rows into per-version assignments
   (mapping each case-level assignment onto the case's current version,
   deduplicating), then drops the table; remove the model. If some
   legitimate reader exists, document why the table must stay and make
   the semantics explicit in search.
2. End-to-end search audit: verify every criteria field on the search
   page actually filters (q, identifier, version, text, status,
   importance, type, owner, keyword + match mode, requirement,
   relation type, origin, execution type) with positive AND negative
   cases, and that saved filters round-trip. Any field that does not
   actually filter is a bug — fix it.
3. Regression tests for keyword search specifically covering
   version-scoped semantics: keyword on version 1 only vs. all
   versions, match-mode any/all behavior.

The demo seed script drift that surfaced this is out of repo scope,
but note in the commit body that seed/demo data written in pre-T33
shape will appear invisible — migration of stragglers in (1) is the
product-side answer.


### T75 — test case form redesign + rich side-by-side step editor

User-reported with screenshot — the test case creation form is bad.
This is the most important authoring form in the product; treat it
accordingly. Visible defects:

1. Broken floating layout: Summary/objective textarea floats top-middle
   with its insert-template button and markdown preview stacked
   awkwardly; preconditions mid-right; title and suite small at left;
   postconditions bottom-left; execution type/importance/status mid-row;
   the "Not automatable" checkbox reason field clipped ("reason
   (required when fla…"); fields scattered with no logical grouping.
2. The Steps editor — the heart of the form — is the worst part:
   action and expected-result inputs are NOT side by side (they stack
   and overlap), the bulk-paste textarea overlaps the step rows, an
   insert-template button renders ON TOP of other controls, rows look
   broken.

User requirements:
- Steps action and expected result MUST be side by side — one row per
  step, two aligned columns, matching how T46 displays them at
  execution time.
- Rich editing capability: steps (and the case text fields: summary,
  preconditions, postconditions) must support formatted text, links,
  embedded screenshots/pictures. Reuse the shared rich-text/attachment
  infrastructure from T47/T70 — one system everywhere, strict
  server-side sanitisation. Investigate how step content is stored and
  rendered at execution time (T46 layout) so formatting round-trips
  from authoring through execution display — plain-text-only execution
  rendering would make rich authoring pointless.
- Redesign the whole form with the T51 sectioned-form language:
  identity section (title, suite, importance, type, status, owner,
  duration), narrative section (summary, preconditions, postconditions
  — each a proper rich editor with its template action compactly
  integrated), steps section dominating the page. No overlapping
  elements ever; the not-automatable reason field fully visible.
- USER TECHNOLOGY DECISION: the rich editor is Tiptap. Use the Tiptap
  core in framework-agnostic vanilla-JS mode (no React/Vue — this is a
  server-rendered Jinja product). Implementation constraints: pin an
  exact Tiptap version published at least 7 days before integration;
  vendor/bundle the editor assets into the product's static files so
  the product works fully offline — absolutely no CDN runtime loading;
  verify the license (Tiptap core is MIT) and record it with the
  third-party inventory; keep server-side sanitisation authoritative —
  Tiptap output is untrusted HTML/JSON that must be sanitised on render
  regardless of client-side behavior; the editor must degrade honestly
  when JavaScript is unavailable (plain textarea fallback). Configure
  the extension set deliberately: formatting, lists, links, tables,
  images/embedded attachments — nothing more without justification.
  Store content in a form that round-trips losslessly (evaluate HTML
  vs Tiptap JSON document — decide and document; whatever is stored
  must render identically at execution time and in reports/exports).
- USER EMPHASIS: the Summary/objective field specifically must be a
  rich editor — not a plain textarea with a passive markdown preview.
  Same for preconditions/postconditions: the editing experience itself
  is rich (toolbar or inline formatting affordances, embedded images),
  consistent across all case text fields.
- Bulk-paste steps: keep the feature but integrate it sanely (a
  toggle/reveal or separate modal, never overlapping the step rows).
- The edit-case form shares this — fix both in one pass.

Regression-test: create/edit round-trip with formatted step content,
step ordering, template insertion, bulk paste parsing, execution-time
rendering of rich step content, both themes.


### T76 — migrate actual-result editing to shared Tiptap editor

User decision: the execution actual-result rich editing built in T47
must migrate to the shared Tiptap integration (see T75 detail for the
full constraint set: vanilla-JS mode, exact pinned vendored offline
assets, server-side sanitisation authoritative, no-JS fallback,
deliberate extension set) — the product must end with exactly ONE rich
editor system, not markdown in some places and Tiptap in others.

Depends on the Tiptap integration existing (T70/T75, whichever lands
first). Scope:
1. Replace the execution actual-result editor with the shared Tiptap
   surface, keeping multi-file attachment support from T47 intact.
2. Content migration: existing stored actual-result content (whatever
   markdown/HTML form T47 used) must render correctly after the
   migration — evaluate whether a storage migration is needed or the
   Tiptap surface can consume the existing format losslessly; never
   silently corrupt or drop existing result content. Write a migration
   test with realistic pre-upgrade content.
3. Audit every other rich-text editing surface in the product by
   inventory (execution notes, comment fields, template editing,
   custom-field text inputs, firn-side text areas if any share the
   pattern) and migrate all user-facing rich editing to the same shared
   integration — document each surface as migrated or explicitly
   excluded with reason (e.g. plain-text-only by design).
4. Remove the superseded markdown-editor-only UI code paths once
   nothing uses them; server-side markdown rendering may stay where
   stored legacy content needs it.

Regression-test: actual-result round-trip with formatted content,
links, embedded images; pre-upgrade content rendering; attachment
behavior unchanged; execution report/export rendering of rich results.


### T77 — UI: projects list page redesign

User-reported with screenshot: the Projects page is not wide enough and
not modern enough. Current state: a narrow bare five-column table
(Code, Name, Status, Visibility, Owner) stranded in mostly empty
viewport, plain text status/visibility values, a lone "Show archived"
link.

Redesign requirements:
1. Wide full-HD-proportional layout consistent with the post-sweep
   design language.
2. Modern project presentation: design-system status/visibility badges
   instead of bare text; richer per-project information — useful-at-a-
   glance facts such as member count, case/requirement counts, last
   activity or lifecycle state (choose what is honestly cheap to
   compute; never N+1-query the list into a performance problem —
   aggregate in the query). Evaluate a card grid versus an enriched
   table and pick deliberately; either way the result must feel
   designed rather than accidental.
3. Archived visibility control integrated properly (a filter control
   or toggle in the page header area, not a lone dangling link).
3.5. USER REQUIREMENT — quick search on the projects list: a search
   field that filters projects by name or by code/identifier (the user
   explicitly wants this for many-project environments). Filtering must
   be fast and correct: implement server-side or client-side filtering
   deliberately (client-side filtering is acceptable only if project
   counts per user are realistically small; if pagination exists or is
   added, filtering must be server-side — investigate and decide).
   The search combines correctly with the archived-visibility control:
   searching never leaks projects the user may not see, and archived
   items only appear in results when the archived filter includes them.
   USER CLARIFICATION: exactly ONE search field at the top of the page —
   no scattered or duplicated search inputs elsewhere. The single field
   covers both name and code/identifier matching.

4. Empty state consistent with other redesigned pages; the New project
   action stays prominent.
5. Permission/visibility rules unchanged: users only ever see projects
   they may see — verify private-project hiding still holds.

Regression-test: list renders with multiple projects in mixed
lifecycle states, archived toggle behavior, private-project invisibility
for non-members, both themes.


### T78 — GX: audit record foundation (GX-AUD + GX-ATM + GX-MIG baseline)

Implement the Delta-3 audit record foundation exactly per spec sections
1, 2 and the GX-MIG baseline marking (read
docs/tm/TestManagement_Specification_Delta_3.md sections 0-2 and 10 in
full before designing). Key content:

- New audit schema: gap-free sequence number, UTC timestamp, stable
  actor user id, fixed-catalogue event code, object type/id, project
  id, outcome, source, request id, session/token id (GX-AUD-01).
  Changed fields with old/new values; never truncated — oversize values
  go to a linked record with the row holding its hash; versioned
  content referenced by reference+hash rather than copied (GX-AUD-02).
- Mandatory reasons (min 10 chars, action refused without one) for the
  exact spec list in GX-AUD-03; administrator-extensible in Settings,
  never reducible below the spec list.
- Secrets never stored; redaction in force (GX-AUD-04).
- Separate identity table for display names; deletion-with-footprint
  becomes deactivation; pseudonymisation support that is itself audited
  (GX-AUD-06).
- The complete event catalogue of GX-AUD-07 as stable documented codes.
- Atomicity: audit write in the SAME database transaction as the change
  (GX-ATM-01); audit-write failure refuses the action with a clear
  message and raises an alarm (GX-ATM-02, alarm wiring may land fully
  in T82 — raise the condition either way); concurrent-safe gap-free
  sequence numbering that cannot fork (GX-ATM-04 — investigate the
  database's serialization options honestly, e.g. a dedicated sequence
  table row lock); background/scheduled work audited identically
  (GX-ATM-05).
- Migration: existing audit entries preserved unchanged, marked legacy;
  legacy entries display with the visible "legacy, pre-chain" marker
  (GX-MIG-01/03 baseline; the chain-start seal record itself belongs to
  T79).
- Investigate the existing audit machinery thoroughly first: the
  product already has record_audit with a 256-char truncation defect
  class fixed once in T32 — this row replaces that machinery's limits
  wholesale, migrating call sites to the new model. This is the
  foundational row for all of Delta 3: design for the hash chain
  (T79) even though hashing itself lands there.
- GX-G04: REST API parity with identical permissions + OpenAPI update.
  GX-G02: no interface may modify or delete audit rows, ever.

### T79 — GX: integrity chain, seals, barriers, verification (GX-INT + GX-MIG chain start)

Per spec section 3: SHA-256 hash chain over canonical content plus
previous-record hash, documented starting record; hash covers stable
ids not display names (GX-INT-01/02). Daily + on-demand seal records
(last sequence, hash, timestamp, count) written to the database AND an
administrator-configured external location — object storage with object
lock where available, separate file path, or external log receiver
(GX-INT-03); health page honestly shows "external anchoring not
configured" when absent (GX-INT-04). Database barriers: SQLite triggers
reject UPDATE/DELETE on audit tables; PostgreSQL role rights plus
triggers as second barrier; only removal path is the archive procedure
(GX-INT-05/GX-LOG-05). Verification engine recomputing chain + checking
seals: scheduled daily, on demand, automatic after every restore and
upgrade, background non-blocking (GX-INT-06); result reports verified
or exact first-failing sequence + failure nature (GX-INT-07). Restore
continues chain with restore event + auto-verification (GX-INT-08).
Clock-never-backwards with anomaly event + alarm condition (GX-INT-09).
Export integrity status + file hash recorded in trail (GX-INT-10).
Migration: starting record seals the legacy range with a hash over its
content, chain begins after it (GX-MIG-01). REST parity + OpenAPI.

### T80 — GX: time handling (GX-TIM)

Per spec section 4: audit all timestamp handling — everything stored in
UTC from server clock, users never set/edit (GX-TIM-01); screens and
exports show local time WITH the time zone name next to UTC, printouts
show both (GX-TIM-02 — this is a sweep across the product's display
surfaces, both modules); health page clock-drift comparison against a
configurable time source, default alarm threshold 5 seconds adjustable,
honest "time not monitored" state when unconfigured (GX-TIM-03, alarm
wiring shared with T82).

### T81 — GX: operational-log chain-start bootstrap (GX-LOG-02, GX-INT-01)

Design core split from the original monolithic operational-log row after
three finalize bounces. The enrichment, retention floors, verified
archive-before-removal, legal hold, store-and-forward and REST parity
work is already implemented and verified — do not regress it.

Remaining defect: chained operational categories must begin with a
documented `operational.chain_started` starting record (the GX-INT-01
rule as applied by GX-LOG-02). Today `logs._apply_chain_hash` falls back
to previous_hash ZERO for the first row, and migration d14e5f6a7b82
creates starting records only for legacy-affected categories. Required
scenarios, each with a focused test:

- fresh install: first chained entry in any chained category is preceded
  by a documented starting record;
- post-upgrade with no legacy rows in a category: same requirement;
- ordinary (unchained) category first entered by a later critical-severity
  event: the chain for critical entries begins with a starting record;
- existing databases whose chain head is a ZERO-link ordinary row need a
  migration backfill or an honest documented treatment.

The starting record content and emission rules must match what T79 built
for the audit chain wherever the spec applies the same rules. Update the
focused tests that currently assert the ZERO-fallback behavior — they
encode the defect. Coordinate with T87: the verifier hardening lands
there, so this row only needs the bootstrap emission plus focused
emission tests, not the verifier rejection logic.

### T87 — GX: operational-log chain verification hardening (GX-INT-06/07, GX-MIG-02)

Depends on T81's chain-start bootstrap. Harden the operational-log
integrity verification so tampering cannot hide:

- the verifier must require a documented `operational.chain_started`
  record at the head of every chained category and must treat an
  ordinary ZERO-link head row as a verification failure, not a valid
  chain start;
- evidence reconstruction must not silently drop rows without
  record_hash/sequence_no: live or archived unchained legacy rows are
  recomputed against the starting record's legacy-range hash, matching
  what the audit-chain implementation already proves;
- focused tamper tests: direct alteration of a live pre-chain
  operational row is detected; deletion of one is detected; a replaced
  chain segment is detected at the exact first failing sequence number;
- archive continuity must be preserved: rows already exported and
  removed under GX-LOG-05 verify against their archive references.

Preserve the audit-chain verifier semantics from T79; extend rather than
fork where sharing is coherent.

### T88 — GX: operational-log acceptance closeout (GX-LOG-01..09)

Final sweep once T81+T87 land. Prove the complete operational-log
feature set coherently against the final chain design:

- regression evidence that enrichment (GX-LOG-01), category chaining
  (GX-LOG-02), retention floors and upgrade continuity (GX-LOG-03/04),
  verified archive-before-removal and legal hold (GX-LOG-05), open
  archive format (GX-LOG-06), sequence-carrying external output and
  store-and-forward (GX-LOG-07/08), and the shared event-code catalogue
  (GX-LOG-09) all still hold;
- REST parity and OpenAPI completeness for the log surface;
- documentation honesty pass: docs/external-logging.md, manuals and the
  trackers describe the final chain-start and verification behavior as
  it actually is, including any deliberate residual limitations;
- CHANGELOG entry consolidation for the operational-log feature area.

### T82 — GX: alarms (GX-ALM)

Per spec section 8: all ten alarm conditions of GX-ALM-01 detected
(audit write failure, integrity failure, seal failure, external seal
destination unreachable beyond configurable duration default 24h, clock
drift over threshold, clock anomaly, log storage nearly full, external
log output failing, archive/retention failure, unreviewed entries older
than the limit). Presentation: Settings health page + banner for
administrators + critical operational-log entry + existing webhook
mechanism if configured — NEVER email or new outbound channels
(GX-ALM-02, spec section 0 out-of-scope is explicit). Acknowledgement
requires a comment and is audited; persistent conditions re-raise after
the acknowledgement period (GX-ALM-03). Permission wiring per spec
section 9 matrix. REST parity + OpenAPI.

### T83 — GX: electronic signatures (GX-SIG)

Per spec section 6: re-authentication at signing moment — local
accounts re-enter password; SSO fresh IdP login with max auth age 5
minutes; if the IdP cannot force fresh login, signing is UNAVAILABLE
for that user with an on-screen explanation and the action is refused
rather than performed unsigned (GX-SIG-01). Signature records: signer
id + printed name at time, UTC timestamp, meaning, optional comment,
exact signed record (type/id/version) + content hash (GX-SIG-02).
Fixed meanings Authored/Reviewed/Approved/Verified (GX-SIG-03). The
signable-action list of GX-SIG-04 with per-action project options;
audit review completion + exception resolution ALWAYS require
signature. Binding: content change creates new version, signature stays
with the old one, never copied/moved/removed (GX-LOG-05 version
integrity interaction — coordinate with T28 semantics). Display on
record + history tab + every printout/export (GX-SIG-06). Failed
attempts count toward lockout and are audited (GX-SIG-07/08). Signed
results never altered: correction creates new record with mandatory
reason, original+signature stay visible (GX-SIG-09). REST parity +
OpenAPI.

### T84 — GX: audit review + record history + search + exports (GX-REV)

Per spec section 5: scoped reviews (date range, optional project/plan/
build/category narrowing) with the critical-events filter of GX-REV-01;
exception flagging with comments; three-valued review result
(GX-REV-02); completion by electronic signature meaning "Reviewed",
completed reviews immutable (GX-REV-03, depends on T83); self-review
prohibition — own entries stay open for another reviewer (GX-REV-04);
coverage tracking with unreviewed periods/scopes + oldest-unreviewed
age + configurable-limit alarm default 35 days (GX-REV-05, feeds T82);
exceptions register with status/owner/resolution comment, resolution
audited+signed (GX-REV-06); review settings page with procedure
reference text, alarm limit, saved critical filters, audited with
reason (GX-REV-07); plan/build unreviewed-count display + off-by-
default project option requiring completed review before build close
(GX-REV-08); "history of this record" tab on every test case,
requirement, plan, build and result — object + children entries in time
order with filters, visible to project members with view rights, system
audit data capability-gated (GX-REV-09); audit search/sort by all
listed dimensions with the 5-second-on-5-million-rows performance
requirement (GX-REV-10 — index design matters, test with realistic
volume); exports PDF/CSV/JSON through the existing export mechanism
with the specified header/footer content including integrity status +
file hash (GX-REV-11). REST parity + OpenAPI.

### T85 — GX: validation support (GX-VAL)

Per spec section 11: validation pack contents per GX-VAL-01 (intended
use, risk assessment pre-filled for audit/signature/log functions,
installation + operational verification scripts for EVERY GX
requirement with expected results, traceability matrix, release notes
with change-impact classification, known issues, third-party
components, supplier statement, event catalogue); one-page ALCOA+
mapping per GX-VAL-02; system information page (version+build, database
type/version, runtime version, enabled modules, configuration baseline
hash — GX-VAL-03); installation verification checking package checksums
against the release manifest with pass/fail written to the audit trail
(GX-VAL-04); exportable configuration baseline + post-upgrade
comparison listing every difference, audited (GX-VAL-05); periodic
review report per GX-VAL-06, printable and signable; restore evidence
report (GX-VAL-07); automated GX tests listed by requirement id in the
pack (GX-VAL-08). REST parity where meaningful + OpenAPI.

### T86 — GX: Delta-3 final acceptance pass

Verify every acceptance criterion of spec section 12 with direct
evidence: (1) direct database manipulation detected with exact first-
failing sequence; (2) concurrent-write test proving no duplicate
sequence/forked chain; (3) forced audit-write failure refuses the
action with zero change; (4) restore preserves history + auto-
verification passes; (5) every mandatory-reason action refused without
reason — enumerate them; (6) signature requires fresh auth + shows on
printouts; (7) self-review impossible + coverage gaps listed; (8)
retention floor enforced + no removal before verified archive; (9)
legacy database upgrade preserves+marks entries — test with a real
pre-upgrade database; (10) pseudonymisation does not break
verification; (11) PERFORMANCE evidence: audit write p95 <= 50 ms,
1-million-row verification < 10 minutes background without user impact,
audit search < 5 s on 5M rows — measured on realistic generated
volumes, numbers in the acceptance matrix. Produce the Delta-3
acceptance matrix in docs/tm/, update both manuals and the changelog
(plain user-facing language, no internal spec IDs per the changelog
rule — the GX- codes may appear ONLY in the validation pack and
technical docs, not release notes), negative-proof: no outbound
email/notification channel added, no custom roles/permission editor,
no certification claim anywhere in product copy.

### T89

User review feedback 2026-12-21 (screenshot evidence): the sidebar
structure is wrong. Requirements:

- The project navigation block must sit UNDER the top-level Projects
  entry as its submenu — visually and structurally nested beneath
  Projects, not as a sibling block after My templates.
- The disclosure header must show the project name itself (with its
  code, as it already renders name+code) — the static caption text
  "Current project" must not appear. The project IS the label.
- The Projects entry itself must remain a working link to the projects
  list; the nesting must not turn it into a dead disclosure-only parent.
  A reasonable pattern: Projects stays a normal link, and directly
  beneath it the indented project block (project name + tabs) renders
  as its child group.
- The project tabs inside the block (Requirements, Test Plans, Test
  Cases, ...) keep their existing behavior, active states and order.
- T68's invariant stands: top-level sidebar entries never reorder and
  the exact entry list is regression-tested — extend that test to pin
  the new nesting structure and the project-name-as-label behavior.
- When no project context exists (projects list, search, home pages),
  no empty nested block renders.
- The separate project-name-under-module-name header context from T69
  stays as is unless the nesting makes it redundant; if kept, no
  duplicate "Current project" caption may appear anywhere.
- No new front-end libraries; server-rendered, design system styles.

### T90

User review feedback 2026-12-21: settings are not divided into modules.
Required structure under Administration > Settings: three groups —
General, Drumlin (the test-management module), Firn (the orchestration
module). Naming uses the product names (Arktos Drumlin / Arktos Firn,
per branding.py); the group labels should read "General", "Drumlin",
"Firn" — match how module names are presented elsewhere in the UI.

Required behavior:

- Inventory every settings surface first: the flat entries in the
  admin Settings submenu in templates/base.html (Overview, Health &
  services, Network & certificates, Database, Users, SSO &
  authentication, Workers & runtimes, Infrastructure, Credentials,
  Reconciliation, Backup & restore, Modules, Text templates), the
  /tm/settings/* family (api, attachments, copy, custom-fields,
  documents, extensions, home-page, issue-trackers, project-options,
  repositories, requirement-sources, review, storage), Delta-3 additions
  (audit-settings, alarm-settings), and any Firn/orchestration-specific
  configuration pages. Every entry lands in exactly one group — none
  dropped, none duplicated.
- General holds system-wide concerns: users, SSO/auth, network,
  database, backup/restore, modules themselves, health, audit/alarms,
  credentials/secrets, workers, licensing/about/changelog-style pages.
  Drumlin holds TM-global configuration (its /tm/settings family, text
  templates). Firn holds orchestration configuration (infrastructure,
  integrations, reconciliation, runtime/dispatch configuration).
- Module gating: when a module is disabled, its group does not render
  (or renders disabled per the existing module-gating convention in the
  codebase — pick what the codebase already does for module-dependent
  navigation and apply it consistently). General always renders.
- The groups are visible as labeled sections or nested disclosures in
  the Settings submenu — follow the existing nav-sub/nav-sub-nested
  pattern and cookie-persisted open-state convention already in
  base.html. Exactly one organizational scheme, consistently applied.
- The Overview page and every settings page's breadcrumbs/titles must
  reflect the grouping so the structure is visible outside the sidebar
  too.
- T68's invariant stands: regression-test the exact top-level entry
  list and extend coverage to the settings group structure.
- Settings URLs may stay as they are (no route churn) — this is a
  navigation/organization change, not a routing refactor, unless a
  small number of redirects makes the structure honest.
- No new front-end libraries; server-rendered, design system.


Amendment 2026-12-21 (user feedback): "Within the overview the settings
diversification [is] viewable, just not on the left side." — the
Settings OVERVIEW page already groups everything into General / Arktos
Drumlin / Arktos Firn sections (h2 anchors settings-section-general,
settings-section-drumlin, settings-section-firn exist in the rendered
page), but the left sidebar Settings submenu is still the old flat
undifferentiated list.

This makes the row sharper: the grouping taxonomy ALREADY EXISTS and is
authoritative. Do not invent a new one — mirror the overview page's
existing section structure and assignments into the sidebar navigation
so both render the same grouping. Ideally both consume one shared
grouping definition (template context or a small shared data
structure) rather than maintaining two lists that can drift apart.
The overview page already proves which entry belongs to which group.

### T91

User review feedback 2026-12-21 (two screenshots): mandatory-reason
inputs are bare text fields crammed inline next to action buttons —
the case detail header shows "Edit [Reason (10+ chars)] Delete Copy
to..." in one row, and the Workflow section repeats a pair of
reason/comment inputs beside every action button. The user verdict:
"the field is so ugly", "same problem".

This is a systemic pattern: at least 13 instances across case_detail,
execute, extensions, _project_admin, issue_tracker/repository/
requirement_source settings, _watch_button and more.

Required redesign:

- Action buttons render clean: Edit, Delete, Submit for review, Mark
  obsolete — no permanent inline reason inputs anywhere.
- Invoking a reason-requiring action opens a proper confirmation step:
  a modal dialog (vanilla JS within the existing CSP — script-src
  'self', no new libraries) or a server-rendered confirmation page,
  whichever the codebase already has a pattern for; if neither exists,
  build the modal once as a shared component. The dialog explains what
  is being confirmed, collects the reason with a real label and
  validation hint (10+ characters), plus the optional comment field
  where the action supports one, and offers confirm/cancel.
- One shared implementation — build the pattern once and apply it to
  every reason-requiring action product-wide; do not leave the old
  inline inputs in lesser-used templates.
- Honest no-JS fallback: without JavaScript the action must still be
  completable (server-rendered confirmation page or inline expansion —
  the existing codebase convention for progressive enhancement).
- Validation stays server-side authoritative; client-side validation
  is convenience only.
- Keyboard accessible: focus management, Escape cancels, Enter
  confirms when the reason is valid.
- Regression tests: every previously-reasoned action still refuses
  without a valid reason (the GX-AUD-03 mandatory list must not
  weaken), and the templates no longer render permanent inline reason
  inputs.

### T92

User review feedback 2026-12-21: "Test Case drag and drop not working."

Triage evidence already gathered: on the demo instance the spec tree
renders 10 drag handles (7 cases, 3 suites) with draggable=true,
correct data-drag-kind/data-case-id/data-suite-id attributes, visible
sized spans with cursor:grab, the [data-spec-dnd] root present, and
spec-tree-dnd.js serves 200 with correct include. So the markup and
script wiring exist — the failure is in the interaction chain:
dragstart handling, dragover/drop targeting, or the POST to the move
endpoint.

Reproduce in a real browser first (the demo instance at
127.0.0.1:18080 is available, admin/Demo-Admin!1, project SHOP).
Investigate as a runtime problem, not a markup one:

- does dragstart fire and populate dragState (synthetic dispatch can
  test the listener logic; manual browser testing tests the native
  chain)?
- do dragover listeners on document correctly identify drop targets
  (the listeners attach to document, not the tree — verify target
  resolution through closest() and event retargeting)?
- does the drop POST fire, and what does the server answer (check
  CSRF token completeness, the case_ids params, response codes)?
- is anything overlaying the rows (invisible elements capturing
  pointer events), or do interactive children (links, checkboxes,
  buttons inside the treeitem) swallow the drag start?
- check the console for JS errors at page load and during drag.

Fix the root cause, add a regression test at the level that would
have caught it (if the bug is in DOM structure or attributes, an
integration test on rendered markup; if in the endpoint, a server
test; consider a minimal browser-level check if the harness exists).
The T66 keyboard alternative and server-side cycle rejection must
keep working.

### T93

User review feedback 2026-12-21 (screenshot): "Version history is not
correctly aligned" and "not using the entire width".

Visible defects in the case-detail version history table:

- The Version cell crams the version number, the "content locked"
  badge and the keyword badges (with a <br>) into one tall cell, so
  every column in the row misaligns against the header.
- The table renders narrow instead of using the available content
  width.
- The When column renders doubled/duplicated timestamps:
  "2026-12-21 16:39:54 +00:00 UTC · UTC 2026-12-21 16:39:54 +00:00" —
  the dual local+UTC presentation from T80 appears to concatenate
  incorrectly when local time IS UTC (duplicate display) and possibly
  double-applies formatting. Investigate the dual-time helper: when
  the local zone is UTC the rendering must not repeat itself, and in
  general the format should read once, cleanly (e.g. local time with
  zone name + UTC once, per GX-TIM-02).
- "execution results" as the row action reads low-quality; check
  action labels while redesigning.

Redesign requirements:

- Full-width table using the available content area, proper column
  alignment: version+state in one compact cell (badges inline, not
  line-broken), keywords either inline-compact or in their own
  column, single clean timestamp presentation, change note, actions.
- Apply the same treatment to the requirement version history if it
  shares the pattern (check requirement detail).
- Follow the design system table conventions used in the redesigned
  pages from T65-T77 — the row should look like it belongs to the
  same product.
- Pin the timestamp rendering rules with tests: UTC-zone users never
  see duplicated timestamps; non-UTC users see exactly one local +
  one UTC presentation.

### T94

User review feedback 2026-12-21: "Test Plans also not using the entire
width" — same complaint as the version history width issue in T93.

Root cause identified: app.css line 141 sets .content { max-width:
60rem } as the DEFAULT and pages must opt into .content.wide (96rem)
or .content-wide (none). The pages redesigned in T65-T77 opted in;
Test Plans and other pages never did. Fixing pages one at a time is
whack-a-mole — this row is the systemic pass.

Required:

- Inventory every TM page (and the orchestration workspace equivalent
  list/table pages) and classify: data-heavy list/table/tree/detail
  pages vs genuinely narrow-reading pages (forms wizards, simple
  confirmation screens). The user's established direction across
  T65/T71/T77/T93 is that working data pages use the full available
  width.
- Apply the wide content class consistently to every data-heavy page;
  consider whether the DEFAULT should flip so narrowness is the
  explicit opt-in instead — implement whichever the design system
  supports more honestly, but the end state must be: no data table or
  list page renders in the narrow 60rem column.
- While auditing, check pages do not merely stretch but use the width
  well (tables expand, columns breathe, no giant empty gutter inside
  the table itself).
- Pin the outcome with a structural regression test: the wide class
  present on the agreed page list (the T68-style never-regress
  approach), so future pages cannot silently reintroduce the narrow
  layout for data screens.
- Version history (T93) is already covered there — do not duplicate,
  but verify consistency once both land.


Amendment 2026-12-21 (user feedback): requirement create/edit forms are
also too narrow — "when editing or creating requirement also not using
the width". The user direction is therefore explicit: object
create/edit FORMS use the wide layout too, not just list/table pages.
The rich requirement/specification forms from T70 already have
substantial content (scope description, acceptance criteria, steps) —
they must use the available width so editing is comfortable. Applies
equally to test case forms and other object forms in the TM workspace.
Do not classify object forms as narrow-reading pages; genuinely narrow
screens are limited to simple confirmations and small dialogs.

### T95

User review feedback 2026-12-21 (screenshot of the Administration
sidebar group): "The about menu is not under the Licence menu."

Current state: About exists only as a menuitem in the user/profile
dropdown (base.html line ~140) opening the about dialog. The
Administration sidebar group ends with Audit / Operational Logs /
Third-party notices & licences / Changelog / Licence — and About is
absent. Product, version and compliance information belongs with its
siblings: the user expects About in that group, positioned after
Licence.

Required:

- Add About to the Administration sidebar group directly after
  Licence, opening the same about content (the existing dialog or a
  page, whichever fits the sidebar navigation pattern honestly — a
  sidebar entry that opens a dialog is acceptable only if that is
  already an established pattern; otherwise prefer rendering the
  about content as a proper page and linking it).
- Decide deliberately whether the user-menu entry stays as a second
  access path or is removed; either is acceptable if consistent, but
  the sidebar entry is the canonical location. Document the choice.
- T68 invariant: the exact sidebar entry regression test must be
  updated deliberately to include the new entry — never reorder the
  existing entries.
- While touching this group: confirm the group ordering matches what
  the T90 settings-grouping work assumes, and coordinate if both rows
  touch base.html (T90 is earlier in the queue — this row inherits
  its end state).

### T96

User review feedback 2026-12-21 (screenshot): "not aligned, needs fix"
on System → Users.

Visible defects:

- The Actions column is a jumble: Reset / Deactivate / Delete /
  Pseudonymise buttons interleaved with bare inline "Reason (min. 10
  chars)" and "Erasure reason" inputs, wrapping unpredictably and
  misaligning the whole row.
- The four inline reason/erasure inputs per row are the exact
  anti-pattern T91 removes product-wide — this page is one of its
  worst offenders and must adopt the shared confirmation-step pattern.
- Column widths are unbalanced: PROJECT ACCESS and ACTIONS sprawl
  while USERNAME/ROLE/STATUS/TIME ZONE squeeze.
- The "Add from connected directory" button + explanation text and
  "Create user" footer render as disconnected strips rather than a
  coherent page toolbar.

Required:

- Redesign as a clean wide table: user identity (username + display
  name), role, status, time zone, project access, actions — aligned
  columns, each row one consistent height.
- Row actions become compact buttons; destructive/reason-requiring
  actions use T91's shared confirmation step. Depends on T91 landing
  first or implements the shared pattern in coordination — T91 is
  earlier in the queue, so use it, do not fork it.
- Page-level actions (Create user, Add from connected directory)
  consolidate into one coherent toolbar with the explanatory text
  properly associated.
- Follow the design system table conventions established in the
  T65-T77 redesigns; regression-test structure per the T68-style pin.
- Admin-only page, but check permission rendering states (the page
  must degrade honestly for non-admins as it does today).

### T97

User review feedback 2026-12-22: "The about tab does not contain the
description of the names."

The About page currently shows application name, company, version and
build but never explains the naming: what Arktos Cryosphere is (the
product) and what Arktos Drumlin and Arktos Firn are (the two modules)
or what the names mean. Users meeting the names in the sidebar,
workspace switcher and module settings have nowhere to learn what they
refer to.

Required:

- Extend the About content with a concise naming section: the product
  name and a one-line description of each module name and what that
  module does (Drumlin = test management, Firn = test orchestration —
  verify exact module assignments from branding.py and the codebase;
  the descriptions must be honest about what each module actually does
  in the current product).
- The naming facts must come from the single branding source
  (branding.py) rather than hardcoded template strings, so renamed
  products/modules cannot drift from the explanation.
- Keep the page compact — this is a short descriptive section, not
  marketing copy. Follow the existing about-content structure and
  design system.
- Both render paths must show it: the sidebar About page/dialog added
  in T95 and any other surface rendering _about_content.html.
- Respect the module-enabled states honestly: if a module is disabled,
  presenting it as part of the product naming story is still correct
  (it is part of the product), but do not imply disabled functionality
  is active.

### T98

User review feedback 2026-12-22: "The drag and drop only works if I
grab the updown arrow. That is not good enough. Remove the arrow and
make the full line draggable. Also add a viewable line where it would
go if I ungrab it after the move."

Two interaction defects in the T92-specification-tree drag-and-drop:

1. Only the small updown-arrow drag handle initiates a drag. Users
   reasonably grab the row itself and nothing happens. Required: the
   ENTIRE tree row/line is draggable and the arrow handle element is
   removed completely (markup, styles, any keyboard-focus leftovers —
   but note the keyboard move alternative from T66 is a separate
   feature and must stay).
   - Interactive children inside the row (case links, selection
     checkboxes, buttons) must remain clickable/usable and must not
     initiate drags — suppress drag start when the gesture begins on
     those elements.
   - Text selection trade-off: accept that row text is no longer
     selectable by drag if that is the cost of full-row dragging; do
     not add complexity to preserve it.
   - The grab/grabbing cursor applies to the whole row.
2. There is no visible insertion feedback. Required: while dragging
   over valid targets render a clear horizontal drop-position line at
   the exact place the item would land if released now (above/below
   the hovered row as appropriate to the move semantics), in the
   design system's accent color, visible against the tree indentation.
   Invalid targets keep distinct styling. The existing target
   highlight may stay as a complement but the LINE is the primary
   position indicator.

Verification: extend the Chromium browser regression test from T92 to
drive a drag from the row body (not any handle), assert the indicator
line appears at the correct position, and assert the drop completes
the move. Keep the cycle-rejection and multi-select behaviors intact.

### T99

User review feedback 2026-12-22: "There is an About tab under the
General as well, and it gives error, remove that one."

Confirmed: the Settings > General group contains an About entry
pointing at /system/about which returns HTTP 500 on the demo instance.
Meanwhile T95 established the canonical About location in the
Administration group after Licence. The settings-group entry is both a
duplicate and broken.

Required:

- Remove the About entry from the Settings/General navigation group
  (sidebar and the settings overview page section if it appears there
  too — the T90 grouping mirrors both, so check both surfaces).
- Deal with /system/about honestly: either fix the 500 and keep it as
  a redirect to the canonical About, or retire the route cleanly with
  a redirect — no dead 500 endpoint may remain reachable, and no
  template may link to it.
- Canonical About stays exactly where T95 put it; this row changes
  nothing about that.
- Update the T90/T68 structural regression pins so the removed entry
  cannot silently reappear.

### T100

User review feedback 2026-12-22: "Is there any digital signature
settings? As in the requirements it has a field."

Investigation confirms a genuine T83 gap: SIGNABLE_ACTIONS defines the
per-action options (opt_sign_case_approval, opt_sign_requirement_
approval, opt_sign_plan_approval/completion, opt_sign_build_closure,
opt_sign_baseline_creation, opt_sign_result_recording/correction), the
columns exist in models.py, and enforcement reads them — but grep shows
NO template and NO settings route ever writes them. SIGNABLE_ACTION_
CHOICES is defined but never consumed by any form. The per-action
project options required by GX-SIG-04 are unreachable: users cannot
enable signature requirements anywhere, making the whole signature
feature dead weight except audit review completion/exception resolution
(which are always required regardless).

Required:

- Add the signature options to the project settings surface (the
  project-scoped settings area — check where project options already
  live, e.g. the review-before-build-close option from GX-REV-08, and
  put signature options in the same coherent place): one clearly
  labeled toggle per signable action using the SIGNABLE_ACTIONS labels.
- Changes are configuration changes: mandatory reason per GX-AUD-03,
  audited, and the audit event catalogue already covers this.
- Enabling an option must take effect honestly: the affected actions
  then require fresh re-authentication at signing (the T83 machinery
  already implements this — this row only wires the settings).
- Also verify the converse: with all options off (default), actions
  remain unsigned-possible as specified — do not accidentally make
  signatures mandatory everywhere.
- REST parity per GX-G04: the options must be readable/writable
  through the project settings API with identical permission checks,
  OpenAPI updated.
- Regression tests: toggling an option persists, is audited with
  reason, and enforcement actually requires the signature on the next
  affected action.

### T101

User directive 2026-12-22: after the current batch, run SonarLint and
fix all issues.

Scope beyond the per-task gate: the verify pipeline already gates
Major-or-higher findings in CHANGED files per row, but minor/low
findings accumulate and the baseline (tools/sonar-baseline.json) may
hide stale entries. This row is the deliberate whole-codebase pass:

- Run the full scan per tools/sonar_scan.py documented usage (memory
  capped): scan + gate against the baseline, then work through ALL
  findings in testorchestrator/ and tests/ — including Minor-severity
  ones the per-row gate tolerates.
- Fix rather than suppress. The baseline may only shrink or keep
  entries that are genuinely justified with a documented reason; every
  baseline entry must be re-examined: if the code it references has
  changed or the justification is stale, fix the underlying issue and
  drop the entry.
- Do not weaken rules or adjust the scanner configuration to make
  findings disappear — the gate semantics are load-bearing.
- Large mechanical findings (e.g. widespread style patterns) may be
  fixed mechanically but each fix must preserve behavior; focused
  tests must pass for every touched area.
- Report the before/after finding counts by severity and rule in the
  row notes.

### T102

User directive 2026-12-22: check for memory leaks and CPU leaks.

This is a Flask/SQLAlchemy server-rendered application with background
scheduler and worker duties. Audit systematically, not symbolically:

- Database sessions/connections: verify request-scoped teardown
  releases sessions on all paths including exceptions; look for
  long-lived sessions held by background threads or module-level
  objects; check connection pool sizing and overflow behavior.
- Caches and registries: find unbounded growth — module-level dicts,
  memoization without eviction, the modules cache, any audit/log
  buffering (the store-and-forward buffer must be bounded per GX-LOG
  design), template or editor asset caches.
- Background work: scheduler jobs, worker threads, timers — verify no
  thread is spawned per-request without joining, no job reschedules
  itself unboundedly, no retry loop busy-spins (CPU leak) on failure.
- File handles/subprocesses: export jobs, backup/restore staging,
  attachment streaming — closed on all paths.
- Look for the accumulating-retention pattern: tables that grow
  without the configured retention ever sweeping them.
- Methodology: static review first, then targeted measurement where
  cheap (e.g. repeated-request loop watching RSS, or object-count
  deltas in sqlite tables). A small repeated-load memory profile for
  key pages is worthwhile; do not build a large profiling harness.
- Fix real leaks with regression tests where the leak class is
  testable (teardown, bounded collections). Document honestly what was
  audited and found clean.

### T103

User directive 2026-12-22: check for security issues as well.

Full security review of the application, fixing findings in-row where
the fix is small and safe, queuing precise follow-ups otherwise:

- Injection: SQL through SQLAlchemy raw paths (text(), execute(),
  order_by/column interpolation), shell/os command construction, path
  traversal in file-serving and attachment/archive handling, template
  injection through user-controlled template names.
- XSS/output encoding: audit Jinja |safe usage, the rich-text
  sanitisation path (server-side authoritative per the Tiptap work),
  JSON-in-script embedding, attribute injection.
- CSRF: verify every state-changing POST/PUT/DELETE route is covered
  including the REST API surface and the newer Delta-3 endpoints.
- Authentication/session: session fixation/cookie flags, lockout
  correctness, the signing re-authentication window enforcement
  (GX-SIG-01), SSO linking edge cases.
- Authorization: the fixed permission matrix — look for missing
  checks on newer routes (audit export, integrity controls, alarm
  acknowledgement, signature actions, project settings), with special
  attention to the non-member-404 rule and workspace isolation.
- Secrets: nothing secret in logs/audit/exports (GX-AUD-04
  compliance), secret-store access patterns, no secrets in error
  messages.
- CSP/security headers: script-src 'self' preserved (no new inline
  scripts slipped in during the UI batch), other headers intact.
- Dependency CVEs: pip-audit (or safety if already used in repo)
  against the pinned dependency set; combine with T104's update pass
  rather than duplicating — this row runs first if both are queued,
  so hand off CVE findings as update requirements.
- Rate/size limits on expensive endpoints (audit search 5M rows,
  exports, verification triggers) — authenticated DoS surface.

Each finding gets: severity, evidence, fix or documented acceptance
with reason. Do not water down the fixed permission matrix or the
read-only audit/log guarantees while fixing anything.

### T104

User directive 2026-12-22: update any Python wheel that can be updated.

Deliberate, conservative dependency maintenance:

- Inventory the pinned dependency set (requirements files / lock
  artifacts — check what the repo actually uses) and for each pinned
  wheel determine the latest compatible version.
- Apply updates that are: security-relevant (especially anything
  flagged in T103's CVE scan), bug-fix or compatible minor/patch
  releases within the project's supported ranges. Be cautious with
  major-version jumps of load-bearing frameworks (Flask, SQLAlchemy,
  alembic, waitress) — evaluate honestly, but a major bump with real
  migration cost is documented and deferred rather than rushed.
- Never update to a release published less than 7 days ago — freshly
  published versions are a supply-chain risk window; pick the newest
  version that is at least 7 days old.
- Keep exact pins — no floating ranges introduced.
- After updates: full verification (the heavyweight external suite),
  fresh-database migration chain check, and a smoke pass of key
  surfaces. Python-version compatibility must be confirmed for every
  updated wheel.
- Vendored front-end assets (Tiptap etc.) are NOT Python wheels —
  out of scope here.
- Report per-dependency: old pin, new pin, reason updated or reason
  held back.

T103 dependency-scan handoff: pip-audit exact-pin scanning on 2026-12-23 found Pillow 13.0.0 GHSA-rr9w-vmjp-9cg9 / CVE-2026-137940 and no other runtime or development-only pin findings. The vulnerable PIL.ImageMath divide/modulo operation is not imported or evaluated by the application, but the scan lists no fixed release. Re-check upstream during this row; upgrade to a fixed compatible release once one exists and satisfies the minimum-age rule, otherwise document the continued unreachable/upstream-held state precisely. Evidence: docs/security-review-2.9.0.md plus the three committed pip-audit JSON files.

T103 runtime-transitive closure follow-up: final review determined that the resolved runtime closure also contains psycopg-binary 3.3.10, jaraco-functools 4.6.0 and more-itertools 11.2.1. Exact-pin pip-audit scanning of those resolved versions found no known vulnerabilities, but jaraco-functools and more-itertools are not explicit rows in requirements.txt (psycopg-binary is indirect through the psycopg[binary] extra). Inventory and pin them explicitly when compatible, or document the reproducible-resolution mechanism that makes explicit pins unnecessary.

### T105

User review feedback 2026-12-22: "I can not see it on the Overview
page nor the sidebar" — looking for the electronic signature settings.

Investigation: the signature settings tile EXISTS on the project
settings page and the page itself works, but nothing links to the
project settings area from the project navigation: _tm_project_tabs
exposes only Overview / Requirements / Test Plans / Test Cases. Every
project settings surface (signatures, project options, custom fields,
links, reports configuration) is unreachable by navigation — users
must guess URLs. This is a general discoverability defect, not just
the signature settings.

Required:

- Add a "Settings" entry to the project navigation, visible wherever
  the project tabs render (the sidebar nested project block AND the
  in-page tab bar — one shared definition as the navigation context
  processor already centralizes). Label honestly: "Settings".
- Permission-aware: project settings require the appropriate project
  role — match whatever the settings pages themselves enforce; the
  entry must not tease users who will only hit a denial (check how
  other role-gated nav entries handle this in the codebase).
- Landing target: the project settings overview (tile page), not a
  specific sub-page.
- Active-state correctness: all settings sub-pages (signatures,
  options, custom fields, ...) must mark the Settings entry active,
  not Overview or nothing — extend the _tm_nav_area mapping
  accordingly.
- Regression-test the exact tab list per role like the sidebar pins.
- Do not add signature settings (or any project-scoped setting) to
  the SYSTEM settings overview — they are project-level by design
  (GX-SIG-04); the discoverability fix is the project navigation
  entry, not scope confusion.

### T106

User review feedback 2026-12-22: "Drag and drop not works at all."

Root cause identified precisely: T98 made rows draggable and the
dragstart handler cancels drags that begin on interactive controls
(a/button/input/...). But in the spec tree the case row's entire
visible body (identifier + title) is wrapped in an <a> link, and the
suite row body is likewise a link plus toggle button. Every realistic
drag gesture therefore begins on an interactive control and is
prevented — no drag can ever start.

Correct pattern: keep the row draggable="true" and set
draggable="false" on the interactive children (links/buttons inside
the row). Native HTML5 drag resolution uses the innermost draggable
element, which then becomes the ROW even when the gesture starts on
link text — while clicks still activate the link normally. Adjust
beganOnInteractiveControl accordingly: with child-level draggable
suppression the cancellation logic may become unnecessary for drag
start (links no longer initiate link-drags), but interactive children
must still never trigger moves. Verify multi-select checkbox behavior
is unaffected.

Regression requirement: the Chromium browser test must start the drag
ON the row body over the case-title link text — the exact user
gesture. The T98 test demonstrably passed while the feature was fully
broken, meaning it did not exercise a realistic gesture; inspect what
it actually did (synthetic event dispatch does not reproduce native
HTML5 drag resolution — the test must use real input events or CDP
level dispatch if possible, and must fail if dragstart never fires).
Apply the same treatment to the requirements tree if it shares the
pattern.

### T107

User review feedback 2026-12-22: "When I select a test case then it
jumps to the top of the page. Same for requirements."

Selection links in the spec and requirement trees trigger a full-page
server roundtrip; the browser reloads and scroll resets to the top,
losing the user's place in a long tree. Fix so selection keeps the
user where they were:

- Preserve and restore the scroll position across selection
  navigation (sessionStorage or equivalent before-unload capture and
  restore on load), scoped to the tree pages, or scroll the selected
  tree item into view after load — pick the approach that feels
  correct for tree navigation, but never land the user at the top of
  a long page after clicking a sibling item.
- Must not interfere with the deliberate scroll behavior elsewhere
  or with print views.
- Vanilla JS within existing CSP; honest no-JS behavior unchanged
  (top of page is acceptable without JS, it is the browser default).

### T108

User review feedback 2026-12-22: remove the About option from the
user's menu (the dropdown opened by clicking the user which also
contains sign out).

T95 made the Administration sidebar group the canonical About
location; the user-menu entry is a duplicate the user wants gone.
Remove the menuitem and any now-unused dialog-opening wiring that only
existed for it — but carefully: if the dialog markup/script is still
used by another surface (check the sidebar About entry implementation
from T95), keep what is shared. Update structural navigation
regression pins.

### T109

User review feedback 2026-12-22 (screenshot): "Align it correctly" on
the project directory.

Visible defects in the T77-redesigned table:

- Column widths unbalanced: the Project column (the primary identity:
  code, linked name, created date) renders cramped while Members,
  Content, Active plans columns take disproportionate space.
- Cell/header alignment inconsistency: multi-line cells (Active +
  Private badges stacked, "7 cases / 3 requirements" stacked) push
  row content out of vertical alignment against single-line headers.
- Numeric+label rendering reads awkwardly: "1 members" (singular
  plural broken), counts glued to their labels.
- The "Latest execution" timestamp wraps to two lines mid-value.

Required:

- Rebalance columns: project identity gets the generous share;
  numeric/stat columns are compact and right-aligned or neatly
  centered per the design system; no mid-value wrapping in
  timestamps.
- Consistent vertical alignment within rows (top-aligned consistently
  or middle-aligned consistently — one scheme, applied).
- Fix pluralization: "1 member"/"N members" properly.
- Keep the sortable headers, quick search, badges and archive filter
  behavior from T77 intact.
- Use the design-system table conventions consistently with the other
  redesigned tables (T93/T96) — the three tables should look like
  one product.

### T110

User review feedback 2026-12-22 (two screenshots): plan detail shows
"2 unreviewed audit entries in the plan period" with a "History of
this record" button, and the builds table shows "2 unreviewed" with
History — but clicking through shows NO entries at all. Count/query
mismatch: the unreviewed-count logic and the history-tab query
disagree about what is in scope.

Investigate both queries precisely: the unreviewed counters
(plan_unreviewed_count / build_unreviewed_count in the audit review
module) vs the object-history query behind record_history.html.
Candidate causes to check rigorously: period scoping (count uses the
plan period while history uses object-linked entries only), object+
children linkage (entries for entries/executions/versions linked to
the plan or build must resolve into the same object graph the history
enumerates), project scoping, outcome/source filtering, and
permission-based filtering differences. The count badge and the
history list MUST agree — if the history genuinely cannot list some
entries in the count (e.g. system-level events in the period), the UI
must either make the count scope honest or the history view must
cover them.

Add regression tests: seed audit entries in a plan period, assert the
badge count equals the number of entries the history view actually
lists. GX-REV-08/09 semantics govern which behavior is correct —
read the spec section before choosing the fix direction.

### T111

User review feedback 2026-12-22 (screenshot of the Progress section):
"This should be a chart" — clarified: with LEGENDS, not history.

Current state: a bare row of count badges (4 not run, 8 passed,
1 failed, 1 blocked, 0 skipped — of 14 execution units). Required: a
proper visual chart of the execution progress with a clear legend.

Constraints (load-bearing):

- No new front-end libraries; CSP stays script-src 'self'. Render as
  inline SVG server-side (preferred — zero JS dependency, print-safe)
  or vanilla JS drawing; follow whichever charting pattern already
  exists in the codebase if there is one.
- Chart type: horizontal stacked bar or donut — whichever reads
  better for proportional status distribution; a stacked bar is the
  safer default for execution progress.
- Legend: every status with its color, count, and percentage;
  colors must match the status colors already used across the
  product (passed/failed/blocked/not run/skipped semantics must stay
  consistent with the rest of the UI). Statuses with zero count may
  be omitted from the chart but their absence must not confuse the
  legend — decide and apply one rule consistently.
- Accessibility: the chart is decorative duplication of the numeric
  data — the counts must remain available as text (visually
  integrated or visually-hidden table/list), proper aria labeling on
  the SVG.
- Print-friendly: vector rendering, no runtime dependency.
- Apply wherever this progress summary appears (plan detail and any
  other surface sharing the component — check builds/report views).

### T112

User review feedback 2026-12-22: "Unable to add any test cases as the
filter not work."

Investigation evidence (demo instance, verified server-side): the
filter machinery itself WORKS — text filter matches correctly,
no-match queries return empty, status filtering works, and cases not
yet in the plan do list. The user's dead end was UX-caused: the seed
plan already contained every case, so the list was legitimately
empty — but the page failed to communicate that clearly. Real defects
found:

- The Suites section lists suites as selectable even when ALL their
  cases are already in the plan — selecting one would add nothing or
  produce a confusing outcome. Suites with nothing addable under the
  current filter must be visually disabled with the reason, or
  clearly annotated with remaining-addable counts.
- The empty state does not distinguish "your filter matched nothing"
  from "everything matching is already in the plan" — the user reads
  both as broken. Distinct, explicit messages for each case; when a
  filter is active and matches nothing, say so and offer clearing it.
- The empty-state explanation sits low on the page after the Suites
  section — restructure so the outcome is visible where the user's
  attention is (near the cases list, not buried).
- Check keyboard behavior: typing in the filter box and pressing
  Enter must submit the filter (verify; fix if it does nothing or
  submits the wrong form).
- Regression test: a plan containing all cases renders the
  everything-added state; a filtered-no-match state is distinct;
  suite rows reflect remaining addable counts.

### T113

User review feedback 2026-12-23: "When I select an option from the
sidebar the sidebar jumps to the top, not staying in the position."

Same interaction class as T107 (tree selection scroll loss) but for
the main sidebar: navigation triggers a full page load, the sidebar
scroll container resets to the top, and users deep in a long sidebar
(Administration > Settings groups, project navigation) lose their
place on every click. Especially painful now that the settings groups
added many entries.

Required:

- Preserve the sidebar scroll position across navigations:
  sessionStorage-capture before unload / restore on load, or whatever
  approach T107 established for the tree pages — reuse the same
  mechanism if one was built (check what T107 implemented first and
  share the implementation rather than forking it).
- Restoration must be immediate enough to avoid visible jump-flash
  (restore before paint where feasible — e.g. small inline-free
  deferred script reading the stored position as the sidebar renders;
  CSP stays script-src self).
- Scope to the sidebar scroll container only; must not interfere with
  main content scroll behavior, anchor navigation, or print views.
- Disclosure open/close states are already cookie-persisted — do not
  break that mechanism; scroll memory composes with it.
- Honest no-JS behavior: default browser behavior (top) is acceptable
  without JavaScript.

### T114

User feature request 2026-12-23: "There should be a Report menu on the
sidebar as well, which is not dependent on project, just like the
Arktos Firn section."

Context: Arktos Firn (orchestration workspace) has a top-level
/reports surface with report previews, PDF/DOCX/XLSX exports and
saved definitions. Arktos Drumlin (test management) has reporting
ONLY inside projects (/tm/projects/<id>/reports and plan-level
reports) — nothing project-independent, so users cannot report across
projects or even discover reporting without entering a project.

Required:

- New workspace-level sidebar entry "Reports" in the Drumlin
  navigation, positioned sensibly within the fixed entry list
  (T68 invariant: extend the regression pin deliberately).
- The surface offers project-independent reporting built from
  existing data — design honestly from what exists rather than
  inventing a framework: sensible first scope is a cross-project
  overview (all projects visible to the user with status, content
  counts, execution activity and results distribution — reusing the
  progress-distribution visualization from T111) plus entry points
  into per-project reports. If the codebase already has reusable
  report-definition or export machinery (check reporting/queries.py
  and the Firn export pipeline), reuse it per the reuse-first rule
  instead of building a parallel system.
- Permission-correct: only projects the user may see contribute to
  any aggregation; private non-member projects stay invisible —
  test this explicitly.
- Exports through the existing export mechanism where applicable;
  print-friendly like the rest of the product.
- Empty-state honesty for users with no visible projects or no
  execution data yet.
- Audit reads of exports per GX-AUD-08 if the export machinery is
  used — check what the existing export auditing does and follow it.

### T115

User directive 2026-12-23: "If every development is done, then lets
do a full e2e test include both modules, how the information goes, do
remote execution and all function separately and together should be
tested."

Design an end-to-end verification that exercises the product as a
user does, across BOTH modules:

- Drumlin alone: project setup, specification (suites/cases/steps),
  requirements and links, plan/build creation, manual execution
  recording, signatures where enabled, audit visibility, reporting.
- Firn alone: orchestration entities, execution dispatch (existing
  direct-run and remote execution paths — check adapters/kre.py,
  dispatch.py, execution.py for what remote execution means in this
  product and exercise the real path, with a controlled test double
  for the remote end if no live remote target can exist in CI).
- Together — the integration is the core of this row: test cases or
  executions triggered FROM Drumlin THROUGH Firn, with results and
  statuses flowing back correctly into the TM objects (executions
  immutable, latest-wins, statuses propagate to cases/plans/builds).
  Trace "how the information goes" — the row must verify the actual
  data flow across the module boundary, not just both sides in
  isolation.
- Implement as automated tests in the existing pytest suite so they
  run in verification permanently — not a one-off manual script.
  Browser-level automation is not required; test at the HTTP/Flask
  client level like the existing TM tests, plus real subprocess/
  adapter boundaries where remote execution is involved.
- Memory-cap compliant: runs under .devin/run-capped.sh like the
  rest of the suite; keep runtime proportional (minutes, not tens
  of minutes) — use focused seeds rather than the full demo dataset.
- Any defect discovered during this work is fixed in the row if
  small, or queued as a new row if large — never silently worked
  around in the test.

### T116

User directive 2026-12-23: "need to update the user manual and admin
manual with all the new information, settings, feature, create new
screenshots."

Scope — Manuals-Doc/User-Manual.md and Admin-Manual.md must cover the
complete 2.9.0 state, everything since the manuals were written:

- The entire Test Management module (Drumlin): workspaces, projects,
  specification tree with drag-and-drop ordering, test cases/steps/
  keywords/requirements with versioning and workflow, plans/builds/
  execution, the add-cases picker, project settings INCLUDING the
  electronic signature settings and the signing ceremony, audit
  trail/review/exception handling, operational log, alarms, the
  validation pack, progress charts, and the cross-project workspace
  Reports surface (T114) with its exports.
- UI facts that changed along the way: settings grouping
  (General/Drumlin/Firn), sidebar structure with project nesting and
  Settings tab, confirmation-step reason inputs, user menu contents,
  About with module naming descriptions.
- Admin manual: TM-relevant administration — licensing modes,
  permissions/roles, retention/audit storage/forwarding config,
  backup implications of the new tables.

Screenshots: use the existing capture infrastructure
(Manuals-Doc/capture/) against a seeded documentation instance —
extend or add capture scripts for the new TM surfaces rather than
hand-editing images. Every new frame must use the fixture accounts
and contain no real secrets, following the existing provenance
conventions. Update Screenshot-Doc/Screenshot-Index.md with
captions/provenance for all new frames and retire or annotate
frames showing superseded UI. Regenerate the print HTML / PDFs
through build_manual_pdfs.py if the toolchain permits, and record
what was regenerated in the commit body.

Honesty rules: document what the software actually does — verify
against the running application, not the spec alone. No marketing
copy, no documenting disabled modules as active.

### T117

User directive 2026-12-23: "Also update the data flow diagrams."

The Admin manual renders a data-flow diagram from mermaid sources
(Screenshot-Doc/admin/dataflow-diagram.mmd → png). That diagram
predates the Test Management module. Required:

- Update the existing data-flow diagram to include Drumlin: TM data
  stores, the cross-module trigger flow (LNK-50: Drumlin plan/build
  triggering Firn execution, results flowing back through signed
  intake), and the manual-execution path.
- Assess which additional flows merit their own diagram and add them
  where they genuinely aid understanding — candidates: audit chain
  formation and integrity verification, electronic signature
  ceremony and binding, result ingestion/propagation (latest-wins),
  reporting/export generation. Do not proliferate diagrams for their
  own sake; each must earn its place.
- Follow the existing convention: mermaid .mmd source versioned in
  Screenshot-Doc, rendered PNG committed alongside, manual embeds
  the PNG with provenance caption. Re-render with the same tooling
  the existing diagram used (check how dataflow-diagram.png was
  produced and reuse it).
- Diagrams must match the implemented reality — verify entity and
  flow names against the actual models and routes.

### T118

User directive 2026-12-23/26: "Update the changelog as well" then
"ok, reorganize how you suggest" — approving the proposed editorial
pass.

The 2.9.0 unreleased section of CHANGELOG.md has ~80 entries in
roughly chronological accumulation order, nearly all under "Added".
Reorganize into proper release-note structure:

- Group entries into the conventional sections (Added / Changed /
  Fixed / Removed / Security as applicable), following the Keep a
  Changelog style the file already uses for released versions.
- Merge or nest closely-related incremental entries where they
  describe one user-facing feature delivered across several tasks
  (e.g. the UI polish batch, the rename tiers) — the goal is what a
  release reader needs, not task archaeology. No information may be
  LOST: if entries are merged, all user-visible facts survive in the
  merged text. When in doubt, keep entries separate.
- Keep the section marked unreleased — dating happens at actual
  release time, not now.
- Preserve the existing style constraints: concise release-note
  prose, plain feature names, no internal milestone/spec IDs, no
  test counts or migration names.
- Entries must remain accurate against the implemented product —
  this is reorganization, not rewriting; do not change the substance
  of any claim.
- Check the sub-bullets of the large Drumlin feature entry: decide
  honestly whether it stays one nested entry or splits — readability
  for a release reviewer is the criterion.

### T119

User directive 2026-12-26. Final-regression test agent for Arktos
Cryosphere (repository TestOrchestrator, branch feature/2.9.0).
Goal: a full end-to-end regression of the PACKAGED build covering
every function and every setting, on one operating system at a time.
This row is the LINUX run.

COMMON HARD RULES (apply to this and the Windows/report rows):

1. One VM at a time. Never run Linux and Windows in parallel. Finish,
   tear down and report one OS before starting the next.
2. Use a fresh disposable VM, restored to its clean baseline snapshot,
   exactly as in earlier acceptance runs (see docs/acceptance-2.6.0.md
   "VM e2e acceptance" and docs/packaged-acceptance.md). Never test on
   the host. Destroy the VM at the end and confirm no residue.
3. The original repository is READ-ONLY for this task. Do not edit,
   build, run tests, create files, commit, branch, tag, push, or touch
   any pull request in it. Make a separate clean copy of the exact
   release commit in a scratch directory outside the repository (for
   example ~/regression-2.9.0/src) and do every build, test run and
   tool invocation from that copy only, including tests/e2e-ui, toctl
   and .devin/run-capped.sh. Build packages with build-scripts per
   docs/build.md inside the copy. Record: git commit, every artifact
   name, every SHA-256, and deployed_rev from /api/v1/ping for every
   row. Repository guard: at the very start and again at the very end
   of each OS run, run "git rev-parse HEAD" and "git status
   --porcelain" in the original repository and save both outputs. They
   must be identical. If they differ, report it as a blocker.
4. Test the packaged build only, never a working tree. Do NOT change
   product code, tests, documentation, CHANGELOG, task files
   (.devin/*) or any other file in the repository, and make no
   commits. Record each defect with: steps, expected, actual,
   evidence, severity, and the exact commit. Do not fix, mask or
   retry silently. A row that cannot run is BLOCKED with the exact
   reason. Never drop or relabel a row.
5. Use throwaway credentials and test data only. Use the test-issuer
   licence key pair, never the production issuer key. No real secrets,
   tokens or personal data in evidence. Delete browser traces after
   triage.
6. Run commands strictly sequentially. For heavy commands use
   .devin/run-capped.sh from the scratch copy (4 GiB cap). No sudo
   outside the VM.
7. All outputs (inventory, evidence, screenshots, command output,
   exports with their SHA-256, reports) go to a folder OUTSIDE the
   repository: ~/regression-2.9.0/<linux|windows>/. Never write
   evidence under the repository's evidence/ or docs/ folders. At the
   end of each OS run, deliver the results as a zip with its SHA-256.
   No secrets in evidence.
8. Before testing, build an inventory of EVERY function and EVERY
   setting from the code and docs: all blueprints and routes
   (testorchestrator/main, system, tm, API), every Settings and
   Administration page and every field on it,
   docs/ui-inventory-2.7.0.json, testorchestrator/settings.py
   defaults, modules.py, the REST API and OpenAPI file, and
   docs/tm/TM_REST_API.md. Save it as inventory.md in the evidence
   folder. Every inventory item must map to at least one executed
   test row. Report coverage (items covered / total) at the end. Any
   uncovered item is listed as a gap.
9. For each settings field: change it, save, confirm the effect,
   restart the services, confirm persistence, confirm an audit entry
   exists with old and new value, then restore the default. Test
   invalid values and confirm they are rejected with a clear message.
10. Stop and report immediately if the VM, installer or network fails
    in a way that makes later rows meaningless.
11. Product names: the suite is Arktos Cryosphere, the test management
    module is Arktos Drumlin, the TestOrchestrator module is Arktos
    Firn. Report any page or document that still shows an old name
    where a user would see it.

LINUX RUN SPECIFICS: Target: one fresh Ubuntu LTS VM (same method as
the earlier "to-accept" Multipass VM, restored to its clean baseline).
Record the exact Ubuntu release and Python versions. Do not use
Windows in this run. Run the repository guard first.

PHASE L0 - Install and lifecycle (docs/packaged-acceptance.md and VM
rows V1-V9)
- Install the Linux .run package as root. Verify all service units
  are active and enabled, the service user exists, HTTPS answers on
  the main port, and HTTP redirects.
- Verify file modes (secret key 600, env file 640, certs directory
  700, data directory ownership). Verify the journal has lifecycle
  lines and no secrets.
- Stop, start, restart, kill -9 auto-recovery, and reboot recovery.
  No orphan processes.
- toctl: install-info, db-upgrade, backup, recover into a scratch
  directory, diag. Run Settings > Validation "Verify installation
  now" and record the configuration baseline hash.
- Upgrade test: install the previous release package, seed data
  (projects, executions, schedules, secrets, audit rows), upgrade in
  place. Confirm all rows are preserved, the boot is clean, legacy
  audit rows are marked, and chain verification passes.
- Uninstall, reinstall, restore from backup. Data, audit history and
  memberships must survive.

PHASE L1 - Settings and administration (every page, per rule 9)
- Modules: Test Orchestrator and Test Management switches, workspace
  switch, behaviour with each module off and with both on, default
  after upgrade.
- Users, SSO (SAML and OIDC against a local test identity provider),
  LDAP if shipped, roles (Admin, Test Manager, Test Designer, Tester,
  Viewer), project membership and per-plan access, lockout, session
  timeout, API tokens (scope, expiry, revocation).
- Storage destinations: local and S3 (use a local S3-compatible test
  server), attachment storage, storage migration, retention.
- Operational log and audit settings: retention per category and
  floors, legal hold, archive-before-purge, external log output,
  seals, alarms, time source, review settings.
- Per-user time zones, licensing (test issuer), webhooks (HMAC),
  secrets store, backup and restore, infrastructure targets,
  schedules.

PHASE L2 - Arktos Firn (TestOrchestrator)
- Projects, runners, runtimes, discovery, runs, queue and capacity,
  cancellation, parallel runs, retry and connection-loss behaviour,
  UNKNOWN and reconciliation, schedules, manifests and artifact
  downloads, reports in every export format, dashboards, ingest
  client, webhooks.
- Framework matrix on Linux: Playwright, Cypress, Robot Framework and
  pytest, each on the Linux Buildbot worker and on the Linux SSH
  target (the 8 cells in docs/packaged-acceptance.md section 2). Use
  the real sshd. Install the worker with the shipped Linux worker
  installer.

PHASE L3 - Arktos Drumlin (Test Management)
- Execute EVERY row of docs/tm/DELTA1-ACCEPTANCE-MATRIX.md,
  DELTA2-ACCEPTANCE-MATRIX.md and DELTA3-ACCEPTANCE-MATRIX.md, then
  every script in docs/validation-pack/operational-verification.md.
- Explicitly cover: manual-only projects; linked projects; links from
  Firn to Drumlin; copy of cases, requirements and plans between
  projects; specification tree; case versions (lock after execution,
  compare, adopt newer version, obsolete handling); keywords per
  version; relations (cycle rejection, enforced dependencies); custom
  fields; platforms; plans; builds (open or closed, active or
  inactive); manual execution with steps; assignments; attachments on
  local storage and S3; issue-tracker adapters and code links against
  local mock servers; external requirement sources; text templates;
  rich text editor including pasted screenshots; baselines; watching;
  search; import and export (JSON, CSV, and XML validated against
  docs/tm/tm-xml-exchange-v1.xsd); reports and exports; REST API and
  OpenAPI parity; workflow transitions; the single result definition
  across screens, reports and API.
- Audit and logs: hash chain, tamper test on a disposable copy,
  verification after restore and upgrade, clock anomaly, review and
  exceptions, printouts with content hash, alarms, retention and
  archive.

PHASE L4 - Security and UI
- Security regression per docs/packaged-acceptance.md section 5:
  CSRF, role and project scoping, token limits, secret redaction,
  report sandbox, content security policy with no console violations.
- Run the Playwright suite tests/e2e-ui from the scratch copy on
  chromium and firefox against the installed package, plus a
  screenshot of every page. Check the design is consistent and the
  Arktos names appear everywhere.

FINISH
- Run the repository guard again and save the output.
- Write the Linux section of the evidence, zip it with its SHA-256,
  destroy the VM and confirm no residue.
- Produce a short summary in the task notes: counts of PASS, FAIL and
  BLOCKED, the defect list, and the coverage figure. Then stop. Do
  not start Windows (that is the next row).

MEMORY CONSTRAINT (added 2026-12-26 per user directive): the VM run
may only START when the host has enough memory for the VM while
always keeping a 2 GiB free-memory floor on the host. Before
provisioning: measure host available memory, subtract the 2 GiB
floor, and size/launch the VM only within what remains (a Multipass
VM of 2-3 GiB is typical; never exceed available-minus-floor).
Re-check before each heavyweight phase. If memory is insufficient,
the row does not improvise around it: wait is not possible inside
the task loop, so record the precise measurement and STOP as BLOCKED
with the exact numbers rather than risking host OOM. During the run,
if host available memory approaches the 2 GiB floor, suspend heavy
phases, tear down what can be torn down, and report. Other
memory-consuming workloads on this host (the Devin desktop backend,
browser automation) must be accounted for in the measurement.

CORRECTION (2026-12-26 evening): the earlier instruction that waiting
is impossible and insufficient memory must immediately become BLOCKED
is RESCINDED — it caused a premature blocked outcome. The correct
behaviour: the regression agent CAN wait. At every memory checkpoint
(before provisioning and before each heavyweight phase), if memory is
insufficient, WAIT in sleep-and-recheck cycles (2-5 minute intervals)
for up to 2 hours per checkpoint, logging each measurement. Only if
the wait exhausts without headroom may the row stop as BLOCKED, and
the blocked notes must include the full measurement series. The host
is otherwise quiet during this row — memory pressure comes mostly
from the desktop environment, and transient dips must not kill a
multi-day run. VM sizing: 2-3 GiB as fits within
available-minus-floor; a 2 GiB VM is acceptable for the acceptance
workload if that is what headroom allows — record the chosen size.

### T120

User directive 2026-12-26. WINDOWS run of the final regression. The
COMMON HARD RULES are those of T119 (read them in full there — one
VM at a time, disposable baseline-restored VM, repository READ-ONLY
with scratch-copy builds, packaged build only, throwaway
credentials, sequential commands under run-capped, evidence outside
the repository in ~/regression-2.9.0/windows/, full function/setting
inventory coverage, settings-field protocol per rule 9, Arktos
naming check, repository guard before and after). They apply
verbatim to this row.

MEMORY CONSTRAINT (user directive 2026-12-26): identical to T119 —
the VM may only start when host memory suffices for it while always
keeping a 2 GiB free-memory floor; measure before provisioning,
re-check before heavyweight phases, never improvise around
insufficiency: record exact numbers and stop as BLOCKED rather than
risking host OOM.

Run the Windows regression following the COMMON RULES. Target: one
fresh disposable Windows VM (Windows Server 2019 or later, or
Windows 10/11 amd64), provisioned and restored to its clean baseline
exactly as in earlier acceptance runs. If it cannot be provisioned
by that same method, stop and report BLOCKED — do not improvise
another environment. The Linux VM must already be torn down. Run the
repository guard first.

SETUP
- Install the Windows controller installer from the packaged build.
  Verify its SHA-256. Record the Windows build, PowerShell and Python
  versions, and the SmartScreen behaviour (an unsigned build is
  expected to warn).
- Run on this Windows controller: the Settings phase (L1), the
  Drumlin phase (L3) and the Security and UI phase (L4) from the
  Linux run, using the same rules.

WINDOWS-SPECIFIC ROWS (docs/windows-acceptance-kit.md, all mandatory)
- W1 pytest, W2 Robot, W3 pytest parallel, W4 Robot parallel (Pabot),
  W5 cancellation, W6 worker connection loss (retry blocked, run goes
  UNKNOWN, no second launch), W7 cancel racing submission, W8 queue
  capacity, W9 UNKNOWN and reconciliation, W10 schedule, W11 manifest
  and downloads, W12 webhook, W13 paths with spaces, W14 service
  account after reboot and logoff, W15 logs and audit CSV export
  (small and background job), W16 per-user time zones from the
  packaged zoneinfo, W17 tray status dot, W18 worker licensing with
  the test issuer.
- Install the Windows Buildbot worker installer on the VM, confirm
  registration and probe, and register the Python runtimes.
- Windows service behaviour: install, start, stop, restart, recovery
  after kill, reboot, uninstall, reinstall, upgrade from the previous
  release, backup and restore.
- File locations and permissions, long and spaced paths,
  case-insensitive path handling in artifact staging, line endings in
  exports, UTF-8 in CSV, and attachment names with non-ASCII
  characters (include Hungarian characters).
- Drumlin on Windows: attachments, XML import and export, printouts
  and PDF, pasted screenshots in rich text, S3 destination,
  issue-tracker and code link adapters against local mock servers.
- Playwright suite from the scratch copy with TO_UI_BASE_URL pointing
  at the Windows controller, on chromium and firefox.

FINISH
- Run the repository guard again and save the output.
- Write the Windows section of the evidence, zip it with its SHA-256,
  destroy the VM and confirm no residue.
- Produce a short summary in the task notes: counts of PASS, FAIL and
  BLOCKED, the defect list, and the coverage figure. Then stop.

CORRECTION (2026-12-26 evening): the earlier instruction that waiting
is impossible and insufficient memory must immediately become BLOCKED
is RESCINDED — it caused a premature blocked outcome. The correct
behaviour: the regression agent CAN wait. At every memory checkpoint
(before provisioning and before each heavyweight phase), if memory is
insufficient, WAIT in sleep-and-recheck cycles (2-5 minute intervals)
for up to 2 hours per checkpoint, logging each measurement. Only if
the wait exhausts without headroom may the row stop as BLOCKED, and
the blocked notes must include the full measurement series. The host
is otherwise quiet during this row — memory pressure comes mostly
from the desktop environment, and transient dips must not kill a
multi-day run. VM sizing: 2-3 GiB as fits within
available-minus-floor; a 2 GiB VM is acceptable for the acceptance
workload if that is what headroom allows — record the chosen size.

### T121

User directive 2026-12-26. Produce ~/regression-2.9.0/REPORT.md
(outside the repository) from the evidence folders of T119 (Linux)
and T120 (Windows). Contents:

1. Release commit, every artifact with SHA-256, deployed_rev, VM
   details for Linux and Windows, and the repository guard outputs
   from the start and end of each run.
2. Coverage: inventory items covered versus total per OS, and the
   list of any gaps.
3. Result table for every row group per OS: PASS, FAIL or BLOCKED,
   with evidence links.
4. Defect list with severity (blocker, major, minor), reproduction
   steps, and whether it is OS-specific.
5. Differences between Linux and Windows results.
6. A clear release recommendation: ready, ready with listed waivers,
   or not ready. Do not state "ready" while any blocker or any
   unexplained BLOCKED row exists.

Do not modify the repository, do not commit, and do not open or
change any pull request — this row produces only the report file
outside the repository. (The task-row bookkeeping commit of the
machinery itself is fine; the report content lives outside.)

NOTE: this row already ran once prematurely (2026-12-26) producing a
NOT READY report over blocked rows — that run is void. Regenerate the
report fresh from the actual Linux and Windows regression evidence;
the superseded REPORT.md may be overwritten or archived alongside.

### T122

Found by the T120 Windows regression run 2026-12-27 — exact-commit
packaged build fails before installer publication:
"BUILD FAILED app payload incomplete site-packages:jaraco.functools"
while jaraco/functools AND jaraco_functools-4.6.0.dist-info are
demonstrably present in the payload.

Root cause confirmed by inspection: _missing_python_packages in
build-scripts/build_windows.py normalises requirement names with
lower().replace("-","_") but NOT dots. For dotted requirement
jaraco.functools, norm keeps the dot while the installed artifacts
use underscores (jaraco_functools-4.6.0.dist-info) or live inside
the jaraco/ namespace directory, so neither the exact match nor the
prefix match can ever succeed — a false-positive missing entry for
every dotted distribution name.

Fix per PEP 503: normalise runs of -_. to a single canonical form on
BOTH sides of the comparison, and make the namespace-package layout
(jaraco/functools/) satisfy the check — verify against the real
payload layout rather than assuming. Add a regression test covering
dotted names, dashed names, namespace packages and single-module .py
distributions so the gate matches reality. The gate is load-bearing
(it catches genuinely incomplete payloads) — do not weaken it, fix
its accuracy. After the fix, prove the Windows build proceeds past
the payload gate in the Linux-hosted build pipeline as far as it
runs in this environment, and document honestly how far that is.

### T123

Found during T121 verification 2026-12-27:
tests/test_tm_ui_projects.py::test_browser_project_directory_table_geometry
fails deterministically with the newly selected Chromium 145 binary
(member count at y=625.53125 vs label at y=627.53125, violating a
1px assertion) while the same unchanged source passes with the
pre-existing Playwright-pinned Chromium. The test harness picked a
different browser binary than before — meaning browser selection is
environment-dependent and test results are not reproducible.

Investigate how the browser binary is selected for the UI regression
tests and make it deterministic: pin to the Playwright-managed
browser revision the tests were calibrated against, or if system
Chromium use is intentional, recalibrate honestly — but the same
code must not flip binary depending on what the host happens to have
updated to. Check whether the 2px difference is a genuine rendering
regression in Chromium 145 or a calibration artifact before choosing
the direction; document the finding in the commit body. All browser
geometry/interaction regression tests must pass consistently
afterwards, in both selection modes if both remain supported.

### T124

User directive 2026-12-27: "the admin manual and user manual contains
old screenshots. Not correct details. It looks like it talks about
the old version. Every screenshot should be updated to the new
version and every new function should be described in very detailed
way."

T116 under-delivered and this row corrects that honestly: it added
21 new frames for new TM sections (Manuals-Doc/shots/ad29-*.png) but
left 62 older frames in Screenshot-Doc/user|admin/ embedded in the
manuals — the newest from December 10, pre-rename and pre-TM UI — and
left pre-existing sections describing old-version behavior.

Required — completeness, not patchwork:

- INVENTORY first: list every image reference in User-Manual.md and
  Admin-Manual.md (currently 31 + 36 references) and every manual
  section. Every single frame gets recaptured from the CURRENT build
  through the capture pipeline (extend capture_tm_manual.py / the
  existing capture scripts) — no frame survives unless it provably
  shows current-version UI. Old-version frames are replaced or
  removed, never kept.
- Every section audited line-by-line against the running
  application: workflows that changed since the frame/text was
  written get rewritten — settings grouping and navigation, sidebar
  structure, workspace switching, confirmation-step reasons, audit
  review workflow, signature ceremony, project settings, progress
  visualization, the cross-project Reports workspace, automation
  linking and triggering. Where the manual describes old behavior
  that no longer exists, that is a documentation defect — fix it,
  do not annotate around it.
- Detail level per user directive: every new 2.9.0 function described
  in a detailed way — not summary paragraphs but operational
  step-by-step documentation a tester/administrator can follow
  without prior knowledge, matching the depth of the best existing
  sections.
- Provenance conventions stay: fixture accounts, no real secrets,
  Screenshot-Index updated for every frame (captions, dates, versions).
  Frames showing superseded UI are retired from the index honestly.
- Regenerate print HTML/PDF editions through build_manual_pdfs.py.
- VERIFICATION of completeness is part of the row: a scripted check
  that every embedded image file's capture provenance dates from
  this overhaul, and a documented manual sampling pass comparing
  rendered frames against the live application. The acceptance
  criterion is the user's complaint being impossible: no old-version
  screenshot anywhere in either manual.

### T125

Regression evidence (~/regression-2.9.0/REPORT.md defect register,
linux/l0-network-500-journal.txt, windows/network-save-probe.log):
System → Network & certificates → Save address with external access
enabled, valid manual host and valid reason → HTTP 500 from
unpopulated AddressForm.candidate choices; setting not saved.
Reproduced independently on Linux and Windows. Fix the form
population defect, cover the save path (valid and invalid input)
with regression tests, and verify no other settings form shares the
pattern.

### T126

Regression evidence: System → Workers & Test Framework Runtimes →
buildbot-worker → Manage → Issue password, and agentless SSH row →
Test → Approve host key: both rendered forms LACK the mandatory audit
reason input; unmodified-UI submit returns HTTP 400 while direct
authenticated POST with a reason succeeds (linux/l1-worker-issue-
reason-proof.txt, windows/ssh-approve-diagnostic.log). Portable UI
code — affects both OS. Almost certainly a family: the T91
confirmation-step reason rework missed these system forms. Sweep ALL
reason-requiring mutation forms in the product for the same class of
defect, not just these two: any enforcement that demands a reason
must have a UI path that collects one. Regression-test both fixed
flows through the real rendered form.

### T127

The worst regression finding. TOBK cryptography/staging/apply/report
mechanics work, but tm_module_settings and TM object/content tables
are absent from backup scope — a restore silently loses all Drumlin
test-management data (windows/service-backup-restore-corrected-probe.log,
backup-restore-probe.jsonl). Cross-platform design/scope defect.
Extend backup scope to the complete TM data set (module settings,
projects, specification, versions, plans, builds, executions,
attachments metadata, audit linkage) with attention to ordering and
foreign-key restoration; regression-test round-trip of a seeded TM
project including attachments on local storage. Update the backup
documentation honestly about what is covered. Consider upgrade-in-
place safety: restoring pre-fix backups must still work.

### T128

After upgrade: settings and buildbot.tac retain %ProgramData%
\TestOrchestrator legacy paths; master/local/SSH workers stay Ready
but ports 8010/9989 never listen — Buildbot does not run
(windows/upgrade290-run.log, upgrade290-legacy-path-evidence.log).
Data and secrets do survive. The rename tier-2 migration evidently
moves directories for Linux but the Windows upgrade path does not
rewrite Buildbot configuration/task references. Fix the Windows
upgrade migration to rewrite all persisted path references
(settings, buildbot.tac, scheduled tasks, worker configs) to the
Arktos Cryosphere locations, and verify Buildbot actually starts and
executes post-upgrade. Check the Linux upgrade path for the same
class of defect while there — Linux evidence passed, but confirm the
coverage was equivalent rather than lucky.

### T129

Windows clock granularity means consecutive audit writes can share a
timestamp; the comparison logic treats equal ticks as backwards
movement, creating false anomaly rows that consume sequence numbers
and disturb linkage — a live restore report displayed the same
timestamp twice while claiming backwards clock movement
(windows/tm-chunk-results-full/CLASSIFICATION.md). The audit chain
is a validation-significant feature — false anomalies undermine the
review workflow. Fix the comparison semantics honestly: equal
timestamps are not backwards movement; if ordering ties matter, use
the chain sequence rather than wall-clock comparison alone. Keep the
genuine backwards-clock detection intact. Regression-test with
simulated equal-tick writes.

### T130

Local filesystem storage on Windows produces storage_path/object
keys with backslashes (project\tm\object), breaking portability and
causing orphan-inventory misses (CLASSIFICATION.md, chunk-02/07
logs). Object keys must be portable forward-slash paths regardless
of host OS — normalize at the storage layer boundary, audit other
path-key producers for the same defect, and consider whether
existing backslash keys in the wild need migration or tolerant
reading. Regression-test key format on both path representations.

### T131

Minor defects from the regression register, batched because each is
small (split in-row if any proves large):
1. /api/v1/ping and flask diag expose empty version/deployed revision
   in packaged builds although /healthz and release.json carry the
   build (both OS) — stamp the deployed revision into the packaged
   payload at build time and expose it consistently.
2. Legacy TestOrchestrator naming remains in generated certificate
   identity (subject/issuer 'TestOrchestrator', 'TestOrchestrator
   Local CA') and the HTTP Server header (both OS) — rename to Arktos
   Cryosphere with attention to existing-install continuity
   (existing certs must not break; document rollover behaviour).
3. Windows tray dot stays red while worker Running: the refresh
   thread can exit before icon.visible becomes true (W17) — fix the
   tray lifecycle ordering.
4. Documented extension example
   (examples/extensions/tm_example_extension/) referenced but absent
   from the packaged payload — ship it or correct the documentation;
   check related packaging references.
5. Shipped non-TM unit tests (test_project_access.py,
   test_secret_scope_acceptance.py, test_retention.py) POST mutations
   without reason and fail against correct HTTP 400 enforcement —
   product behavior is correct; update the packaged tests to the
   mandatory-reason protocol.

### T132

User report 2026-12-28: "On the screenshots the first password
change screen is not correctly aligned, check it as well and fix it
and then change it in the documents."

Confirmed visually on Manuals-Doc/Screenshot-Doc/admin/
install-bootstrap.png (the forced bootstrap "Set your password"
screen): the first-sign-in explanation text floats at the top right
beside the title, the requirements text sits mid-card inline with
the current-password field instead of below the form, and the whole
screen is a bare card lacking the designed split-panel branding of
the sign-in page — visibly not one product.

Required:

- Fix templates/auth/change_password.html (and CSS if needed) so the
  screen follows the same designed auth layout as the sign-in page:
  consistent panel structure/branding, natural reading order (title,
  explanation, form, requirements), properly aligned labels/inputs/
  button. Cover BOTH variants — bootstrap forced change AND the
  normal change-password rendering — plus flash/error states, which
  must not break the layout.
- Check the login page itself while there: on the current manual
  frames the sign-in inputs visually run under the curved dark panel
  edge — determine whether that overlap is the intended design or
  the same class of defect, and act honestly.
- Browser-verify the geometry (the established Chromium regression
  approach) so alignment cannot regress silently.
- Then recapture every manual frame showing this screen (at minimum
  install-bootstrap.png; scan for others) through the capture
  pipeline, update the Screenshot Index provenance, and regenerate
  the print editions — per the user's explicit sequencing: product
  fix first, documents second.

### T133

User directive 2026-12-28: "after the fix execute the SonarLint and
fix any issues it found."

Context: SonarLint runs in every row's verification, but the gate
only fails unbaselined Major-or-higher findings in CHANGED files.
T101 did the last whole-codebase cleanup; since then ~30 rows of new
code landed (settings navigation, drag-drop, progress charts,
cross-project reports, e2e integration, manual capture pipeline,
data-flow diagrams, the regression defect fixes T125-T132).

Required:

- Run the whole-codebase scan exactly as the verification gate does
  (.devin/run-capped.sh .venv/bin/python tools/sonar_scan.py check
  --workspace . --progress) — but evaluate ALL findings in ALL files,
  not only changed-file Major+.
- Fix everything down through Minor severity where the finding is
  real; where a finding is genuinely justified (false positive or
  deliberate design), document the justification and pin it in
  tools/sonar-baseline.json per the established baseline rules —
  the baseline never suppresses Major-or-higher, and every entry
  needs a reason. The goal is a small, honest, fully-justified
  baseline, same standard as T101.
- Pay attention to whether the fix batch itself (T125-T131) or the
  manual capture/documentation tooling introduced findings.
- Fixing, never scanner-weakening: tools/sonar_scan.py and the gate
  configuration are load-bearing and may not be relaxed to pass.

### T134

User directive 2026-12-29: confirmation regression after the defect
fix batch. Execute the COMPLETE Linux regression exactly as specified
in T119 — read that row's full detail and apply every rule and phase
verbatim (COMMON HARD RULES, memory constraint with the corrected
wait semantics, L0-L4 phases, inventory coverage, evidence layout).
Differences for this confirmation run:

- The release commit is the current final feature/2.9.0 head — the
  SAME commit must be used for the Windows confirmation (T135); record
  it explicitly and do not start building until both rows can pin it.
- Explicitly re-verify every fixed defect from the register as its own
  evidence row, with the original reproduction steps: D-LNX-001
  (network save), D-LNX-002 (ping version), D-LNX-003 (cert/Server
  naming), D-LNX-004/005 (reason forms), D-LNX-006/007 (packaging/test
  minors), plus the cross-platform scope of D-WIN-005 backup v2
  (round-trip a seeded TM project on Linux too — the first run did not
  disprove the scope defect on Linux).
- All evidence fresh: do not reuse or copy first-run evidence rows.
  Output under ~/regression-2.9.0-confirm/linux/ (outside the
  repository), zip with SHA-256 at the end.
- Inventory coverage requirement identical: every function and every
  setting mapped, coverage figure reported.

### T135

User directive 2026-12-29. Execute the COMPLETE Windows regression
exactly as specified in T120 — read that row's full detail and apply
every rule verbatim (COMMON HARD RULES, memory constraint, SETUP,
W1-W18 mandatory rows, Windows-specific rows). One VM at a time: the
Linux confirmation VM (T134) must be torn down first. Differences:

- EXACTLY the same release commit as T134 — verify the commit matches
  before building; if the branch moved, stop and report rather than
  silently testing a different commit.
- Explicitly re-verify every fixed Windows defect with the original
  reproduction steps: D-WIN-002 (equal clock ticks), D-WIN-003
  (backslash keys), D-WIN-004 (upgrade legacy paths — the full
  2.8.2->final upgrade), D-WIN-005 (backup Drumlin round-trip),
  D-WIN-006 (tray dot), D-WIN-007/008 (naming/ping), D-WIN-009
  (network save).
- Evidence fresh under ~/regression-2.9.0-confirm/windows/, zip with
  SHA-256; VM destroyed and residue confirmed absent at the end.

### T136

User directive 2026-12-29. Regenerate ~/regression-2.9.0/REPORT.md
(same report location; archive the superseded one alongside like last
time) from the confirmation-run evidence of T134/T135 — same required
contents as T121 (read that row): commit identity now uniform across
both OS, artifacts with SHA-256, coverage per OS, result tables,
defect register resolution status (every original defect now either
verified-fixed with fresh evidence or honestly still-open), Linux/
Windows differences, and the release recommendation. The
recommendation rules are unchanged: no "ready" while any blocker or
unexplained BLOCKED row exists; waivers must be explicit. Do not
modify the repository beyond task bookkeeping.

### T137

Found by the T134 Linux confirmation regression at commit b70c2f57:
the failed-discovery error-handling path in gitsync failure
preservation raises NameError (evidence:
~/regression-2.9.0-confirm/linux/defects.md and the classified
failure inventory). Error-handling paths that themselves crash are
doubly harmful: the original failure is masked and operators get no
preserved evidence. Read the exact defect entry first, write a
failing regression test reproducing the NameError along the same
path, fix the root cause, and audit neighboring failure-preservation
paths for the same class of defect — error handlers rarely get
exercised, so sweep rather than spot-fix.

### T138

Found by the T134 Linux confirmation regression: a SQLite downgrade
path hits a constraint failure (evidence:
~/regression-2.9.0-confirm/linux/defects.md). Investigate the exact
entry first; downgrade tooling is recovery-critical even if minor in
severity — a failed downgrade during a rollback attempt leaves
installations stranded. Fix honestly or, if the correct resolution
is that downgrade is unsupported past a migration boundary, make the
failure explicit and documented rather than a raw constraint error.

### T139

User directive 2026-12-29: "when we have a full green, I want
another full e2e test on linux and windows." This is the LINUX half
of that final certification pass.

PREREQUISITE GATE before any work: every known defect from the
T134/T135 confirmation cycle must already be fixed at the pinned
commit — check the task queue history and the regression defect
registers (~/regression-2.9.0-confirm/). If any confirmed-cycle
defect is still open, STOP and report rather than certifying
known-broken code.

Otherwise execute the COMPLETE Linux regression exactly as T119
specified (read that row: COMMON HARD RULES, memory constraint with
wait semantics, phases L0-L4, inventory coverage, evidence rules),
at the same final commit that T140 will pin — record and verify it.
Fresh evidence under ~/regression-2.9.0-final/linux/, zip with
SHA-256, VM destroyed with residue check. Explicitly re-verify every
defect fixed since the first regression with original reproduction
steps. The acceptance goal of this run is a fully green matrix —
any FAIL is release-relevant truth, report it honestly, never
massage rows to green.

### T140

User directive 2026-12-29 — the WINDOWS half of the final
certification pass. Same prerequisite gate as T139 (no open
confirmation-cycle defects). Execute the COMPLETE Windows regression
exactly as T120 specified (read that row: COMMON HARD RULES, memory
constraint, SETUP, W1-W18 mandatory, Windows-specific rows), one VM
at a time after the Linux VM is torn down, at EXACTLY the same
commit as T139 — verify before building. Fresh evidence under
~/regression-2.9.0-final/windows/, zip with SHA-256, VM destroyed
with residue check. Re-verify every fixed defect with original
reproduction steps. Fully green is the goal; honesty about any FAIL
matters more than the goal.

### T141

User directive 2026-12-29. Produce the final consolidated release
report at ~/regression-2.9.0-final/REPORT.md from the certification
evidence of T139/T140 — same content requirements as T121/T136
(commit identity uniform across both OS, artifacts with SHA-256,
coverage, result tables, full defect-resolution register showing
every defect ever found by the regression programme with its final
verified status, Linux/Windows differences, explicit release
recommendation). If the certification matrices are fully green and
coverage is complete, this is the document that may honestly say
READY — otherwise it says exactly what stands between here and
ready. Archive the superseded reports alongside.

### T142

Confirmation evidence (~/regression-2.9.0-confirm/windows/defects.md):
T128 fixed database settings and buildbot.tac migration correctly,
but the unassisted upgrade still fails on first installer run when
buildbot\master\master.cfg is a symlink whose ABSOLUTE target is
the legacy C:\ProgramData\TestOrchestrator\buildbot\master.cfg —
manual repair was needed before installation completed. Real
customer upgrades must be fully unassisted. Fix the migration to
repair/rewrite symlinks (and any other absolute path references —
audit for junctions, shortcuts, hardcoded configs) pointing into the
legacy tree. Regression-test the exact reproduction: 2.8.2 data-tree
shape with absolute legacy symlink, then upgrade with no manual
intervention and verify Buildbot runs.

### T143

Confirmation evidence: on Windows, aborted TLS connections trigger
WinError 10022 in Cheroot's socket shutdown path and the web tier
TERMINATES PERMANENTLY — the portal dies from a routine client-side
event (browsers and scanners abort TLS handshakes constantly). This
is an availability-critical defect: any Windows deployment can be
killed accidentally or trivially on purpose. Read the defect entry
(~/regression-2.9.0-confirm/windows/defects.md) for exact steps.
Investigate whether the fix belongs in our Cheroot integration/
error handling, an upstream pin/upgrade, or socket configuration —
follow the evidence. The acceptance test: aborted TLS connections
(including mid-handshake aborts) must never terminate the server;
the failure path is logged and the worker continues. Consider a
Windows-simulated socket test if the real reproduction needs the
platform — but prefer a design that the confirmation regression can
verify on real Windows.

### T144

The T131 fix addressed refresh-thread ordering, but the confirmation
re-verification proves the real defect is deeper: inside the
interactive-session tray process the status CHECK itself fails
(flyout literally shows 'Worker: Not running — status check failed'
while the service is Running in session 2). Investigate how the tray
queries worker state — service control manager access from an
interactive session, session-0 isolation, permissions — the check
must work in the real deployment topology, not just in the test
harness context. Acceptance: tray shows correct live state on a
packaged Windows install in a normal interactive session.

### T145

Manual print-generation tooling reads/writes text without explicit
encoding, so it fails on UTF-8 manual content when the process
default encoding is cp1252 (Windows). Portable defect in source
behavior — pinned explicit UTF-8 throughout the print pipeline
(build_manual_pdfs.py and anything it invokes), regression-tested
under a non-UTF-8 locale default.

### T146

Found by the T140 Windows final certification at commit e4cc979f
(~/regression-2.9.0-final/windows/defects.md): System → Licence →
Add licence with a valid test-issuer licence FLASHES SUCCESS but the
licence is never persisted. Root cause per the defect analysis: an
audit transaction-ownership bug — the settings row stays pending and
is lost; the unauthenticated/public activation endpoint happens to
persist only because a second audit write commits it accidentally.
Platform-independent product logic — it escaped the Linux run only
because Linux lacked the activation persistence probe, so assume
BOTH OSes affected. Licensing is the core commercial function and
silent licence loss after a success message is worst-class UX.
Write the failing regression test first (valid licence via the admin
path must persist across the transaction and survive restart), fix
the transaction ownership properly rather than papering over with
extra writes, and audit other mutation endpoints for the same
pending-transaction pattern — audit-write transaction ownership is a
family-risk pattern. After the fix the confirmation probe steps in
the defect entry must pass verbatim.

### T147

Found by the T140 Windows final certification at commit e4cc979f:
Git/Katalon binding repo-relative case and suite paths use Windows
backslashes (~/regression-2.9.0-final/windows/defects.md; evidence
framework/gitsync-repo-path-separator-probe.log, route /bindings/
<binding_id>/sync). Same defect FAMILY as D-WIN-003 (storage keys)
but a different subsystem — repo-relative paths must be portable
POSIX separators since git repositories are shared across platforms;
backslash paths break cross-platform clones and probably Linux-side
consumption of Windows-synced bindings. Read the defect entry for
exact reproduction, fix normalization at the boundary, regression-
test on both representations, and sweep for further producers of
non-portable path separators in persisted data — this is now the
second instance of the family, so the sweep matters.

### T148

User directive 2026-12-31: "During the run now also create a list
what kind of tests should be extended with the current lists. After
the successful executions we will extend the test coverage. Minimum
of 85% of every functions. Use pytest bdd style and unit tests as
well."

This row produces the LIST (analysis only, no mass test-writing yet):

- Measure current test coverage honestly: coverage.py (or the
  project's existing tooling if present — check first) over the full
  test suite under the memory cap, producing per-module/per-function
  coverage data for testorchestrator/. If the suite runtime makes
  full measurement disproportionate, measure a representative
  stratified sample and say so honestly.
- Build the extension list as a versioned document (docs/ or
  .devin/ as fits project convention): every module/function area
  below the 85% target, what behaviors are untested, and what kind
  of test each gap needs — unit test vs pytest-bdd behavioral flow.
- Prioritize using the regression programme's defect register:
  areas that produced real defects (licensing transactions, audit
  reason forms, path separators, backup scope, upgrade migration,
  tray/service detection) rank first — defects are proof of missing
  coverage, and the list should say so explicitly per item.
- Include the BDD scaffolding decision: check whether pytest-bdd is
  already a dependency; if not, propose the exact pinned addition
  (respecting the 7-day minimum-age rule) and the directory/feature
  file conventions matching existing test layout, so T149 executes
  rather than deliberates.
- Output must be actionable: each list item names the target
  function/behavior, the test type, and the evidence that motivated
  it. This document is the input contract for T149.

### T149

User directive 2026-12-31: extend test coverage to a minimum of 85%
of every function, using pytest-bdd style and unit tests, per the
T148 extension list.

- Execute the T148 list in priority order (regression-defect areas
  first). Every new test must be a real behavioral assertion, not
  coverage-gaming: tests verify what the function MUST do, including
  the defect regression cases the list cites.
- pytest-bdd flows for user-visible/end-to-end behaviors (feature
  files with scenarios in Given/When/Then); plain unit tests for
  function-level logic. Follow existing test layout and fixture
  conventions; all tests integrate into the permanent suite and run
  in verification.
- Measure as you go: the row is done when every function/module
  named in the T148 list measures at least 85% coverage, or the
  remainder is explicitly justified as uncoverable/defensive with
  per-item reasons — no silent gaps.
- SIZING REALITY: this may be very large. If the list cannot
  complete in one row honestly, implement in priority order and
  queue continuation rows yourself through taskfile.sh — coverage
  growth in honest increments beats one heroic incomplete row.
- Watch memory: coverage instrumentation inflates RSS; heavy
  measurement runs go through run-capped.sh like everything else.


Implementation decomposition note: the original 5,562-function/225-item coverage requirement cannot honestly complete in one implementation row. T149 is therefore the first coherent vertical slice: dependency and coverage/pytest-bdd scaffolding plus the defect-critical P0-1 licence activation target. T149A-T149T are queued immediately after this row in priority order for the full-suite baseline, remaining P0 defect families and broad functional areas; those rows carry the remainder of the original requirement rather than silently dropping it.

### T150

User directive 2026-12-31: "Then rerun again, until we won't have
any issues. I mean the tests as we did now." — the full VM regression
cycles repeat until a completely clean run. This is cycle 3 LINUX.

Execute the COMPLETE Linux regression exactly as T119 specified (read
that row for the COMMON HARD RULES, memory constraint with wait
semantics, phases L0-L4, inventory coverage, evidence rules) at the
same final commit T151 pins. IMPORTANT additions informed by the
previous cycles:

- Include the licence activation persistence probe on Linux too —
  D-WIN-013 escaped cycle-2 Linux only because the probe was missing;
  check the T146 fix with the exact reproduction.
- Include any new probes previous cycles taught us: backup v2
  round-trip, unassisted upgrade, activation persistence, cross-module
  trigger round trip, and probes for every defect fixed in T142-T147.
- Fresh evidence under ~/regression-2.9.0-c3/linux/, zip with SHA-256,
  VM destroyed with residue check.
- Prerequisite gate as before: no known open defects at the pinned
  commit; if any exist, stop and report rather than certify.

### T151

Cycle 3 WINDOWS, per the user directive that full regression cycles
repeat until completely clean. Execute the COMPLETE Windows
regression exactly as T120 specified (COMMON HARD RULES, memory
constraint, SETUP, W1-W18 mandatory, Windows rows) after the Linux
VM is torn down, at EXACTLY the T150 commit. Re-verify every fix
with original reproduction steps — especially D-WIN-013 licence
activation persistence and D-WIN-014 repo path separators, whose
fixes land in T146/T147 — plus the full historical register.
Evidence under ~/regression-2.9.0-c3/windows/, zip with SHA-256, VM
destroyed with residue check.

### T152

User directive 2026-12-31: regression cycles repeat UNTIL NO ISSUES
REMAIN. Produce the cycle-3 report at ~/regression-2.9.0-c3/REPORT.md
with the usual contents (uniform commit identity, artifacts+SHA-256,
coverage, result tables, complete defect-resolution register,
Linux/Windows differences, explicit recommendation).

THE SELF-PERPETUATION RULE — this is the important part:

- If the cycle-3 matrices are NOT fully green or any new defect or
  unresolved BLOCKED row exists: before marking this row done, queue
  through taskfile.sh (a) one fix row per new/open defect with exact
  reproduction from the evidence, then (b) a fresh certification
  cycle — Linux row, Windows row, and a report row carrying THIS
  SAME self-perpetuation instruction verbatim — positioned after the
  fix rows in table order (use insert-after correctly; a prior cycle
  was wasted because fixes landed after the certification rows).
- If the same defect survives a dedicated fix cycle unfixed a second
  time, or the defect count stops decreasing across cycles, do NOT
  spin: report the stall honestly in the row notes and stop the
  chain — converging is required, not just iterating.
- If the matrices ARE fully green with complete coverage: the report
  may say READY, no continuation rows are queued, and the regression
  programme is complete. That is the terminal condition the user
  asked for.

### T149A

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **coverage measurement infrastructure and full-suite baseline reconciliation** (all first-party scopes before further pruning).

Establish the repeatable full-suite branch-coverage measurement path promised by the coverage plan, including subprocess coverage and machine-readable refreshed module/function inventories. Reconcile the sample-only candidate rows against full-suite evidence without deleting defect-driven behavior rows. This row owns measurement infrastructure, not mass test writing.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149B

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P0-2 mandatory audit reasons** (testorchestrator/audit_foundation.py and testorchestrator/system/routes.py rows).

Implement the mandatory-audit-reason slice, including missing/blank/oversized and legacy embedded reasons, policy validation, monotonic clock/audit-write failure behavior, real form flows for worker password reissue and SSH host-key approval, and repair of the stale tests/test_execution_targets.py mandatory-reason contract without deleting the original behavior assertions.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149B1

Continuation of T149B within the original P0-2 audit-foundation item. T149B completed the reason-submission/validation core, explicit and legacy embedded reasons, monotonic-time decision logic, audit-write alarm/fallback/rollback behavior, the audit policy and integrity-anchor forms, and execution-target security-action journeys. This follow-on owns the remaining named helper targets that were below target in the full-suite baseline: `_json_safe`, `_list_change_entry`, `_change_entries`, `_structured_change_field`, `_ensure_sequence_row`, `allocate_sequence`, `_request_id`, `_session_id`, `_object_table`, `_safe_attr`, `_history_old_value`, `_mapper_for_object`, `_primary_key_column`, `_capture_column_state`, `_merge_capture_errors`, `_entry_primary_key`, `_project_probe_row`, `_row_column_fk_candidates`, `_tracked_project_row`, `_mapper_and_table`, `_single_primary_id`, `_safe_related_object`, `_project_id_for_object`, `_values_equal`, `_object_primary_key_fields` and `user_has_audit_footprint`, plus any T149B target branch still below 85% after the repaired execution-target and new behavioural tests are included.

Write behavior-first unit tests that exercise realistic scalar/container change serialization, sequence allocation edge cases, request/session/token actor correlation, object-table/mapper/primary-key/probe/project inference and capture-error merging. Use simple SQLAlchemy test models or real project objects where that is clearer than mocks. Measure each named function with branch coverage and document per-function justification for genuinely defensive or database-vendor-specific remainders; do not use coverage-only no-op calls.

### T149B2

Continuation of T149B within the original P0-2 system-route item. This follow-on owns administration forms whose mutation affects access/integration/reporting or operational evidence configuration: `_submitted_configuration_reason`, `create_api_token`, `revoke_api_token`, `create_webhook`, `toggle_webhook`, `delete_webhook`, `integrations_save`, `reporting_save`, `operational_log_retention_save` and `operational_log_legal_hold_save`.

For each form write render-submit-persist tests with administrator and non-administrator/permission negatives, missing/blank/too-short reason refusal before mutation, valid-reason audited mutation, validation failures and rollback/no-partial-write evidence. Cover API-token one-time disclosure/revocation, webhook enabled/state/deletion semantics, integration/reporting validation branches, operational-log retention floors/review state and legal-hold transitions. Use pytest-bdd only where it makes an administrator journey clearer; focused Flask-test-client tests are acceptable for branch-heavy forms. Measure each named target function with branch coverage and record justified remainders.

### T149B3

Continuation of T149B within the original P0-2 system-route item. This follow-on owns user and credential-store lifecycle forms: `create_user`, `reset_user`, `deactivate_user`, `delete_user`, `pseudonymise_user`, `save_user_access`, `update_secret_scope_route` and `delete_secret`.

Write render-submit-persist tests covering the existing permission and safety invariants: self-protection/last-admin protections, audit-footprint pseudonymisation versus deletion behavior, access-matrix changes, credential scope updates/deletion and all mandatory-reason missing/blank/oversized/valid branches. Assert atomic rollback and exact audit reason/object/changed-field content. Do not weaken user, role or credential-store protections while making branches reachable. Measure each named target function with branch coverage and document genuinely host/identity-provider-dependent remainders.

### T149B4

Continuation of T149B within the original P0-2 system-route item. This follow-on owns remaining operational/administration configuration forms: `system_alarm_settings_save`, `time_monitoring_config_save`, `restart_services`, `module_toggle` and `save_user_tm_settings`.

Write render-submit-persist tests for missing/blank/valid reasons, validation boundaries, permission negatives, audited configuration mutations and no-partial-write rollback. For `restart_services`, use controlled subprocess/service-manager fakes to cover both successful and failed restart branches without restarting real services; never require root or host service mutation. Cover module/workspace settings only through their existing low-risk preference/toggle semantics. Measure each named target function with branch coverage and record host-unreachable branches with precise reasons.

### T149C

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P0-3 repository identity and sync** (dispatch.py, gitsync.py, portal/routes.py, repo_paths.py and reporting/queries.py rows).

Implement the repository-identity slice: legacy backslash reuse and normalization, direct/parent bindings, canonical containment rejection, sync route outcomes, discovery failure preservation, execution snapshots and mixed-separator report/release matching. Use pytest-bdd for the operator binding/sync journey and unit tests for helper/adapter/dispatch branches.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149D

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P0-4 backup and restore scope** (backup.py and backup/restore routes rows).

Implement the backup/restore slice: complete TM section and file payload creation, validation, decryption refusal, restore transaction semantics, cancel/apply/report flows and post-restore evidence. Use pytest-bdd for the administrator create/restore/reject-corrupt-archive flow and unit tests for archive validation and rollback branches.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149E

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P0-5 upgrade and database migration** (downgrade_guard.py, install_identity.py, pgmigrate.py, updater.py and database migration routes rows).

Implement the upgrade/migration slice: downgrade assessment, path-rename idempotence, database target configuration/copy/recovery, updater verification/drain/activate/recover/resume and migration route failure branches. Prefer isolated filesystem/subprocess unit tests; do not require destructive real upgrades for branch coverage.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149F

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P0-6 service state and TLS lifecycle** (frontend.py and service-control helper rows).

Implement the service/TLS slice: process/scheduler/systemd state detection, invocation construction, host gate/redirect application, certificate watching, listener stop/serve lifecycle and TLS abort resilience. Mock only platform service boundaries; assert real state transitions and error propagation.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149G

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P0-7 network, certificate and provenance** (network/certificate/api/system-route rows plus provenance and naming evidence).

Implement the network/certificate slice: invalid address/port combinations, apply/rollback failure, SAN wildcard and IP matching, malformed PEM chains/keys, certificate preservation, deployed provenance fallback, legacy-name rejection and administrator configuration flows. Use pytest-bdd for readable network/certificate administration journeys.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149H

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P0-8 release artifact and package completeness** (build-scripts and scripts packaging rows outside the original sample measurement).

Implement the release-artifact slice. Measure the outside-sample build/package scopes, then test include/exclude policy, manifest generation, corresponding-source copying, example asset inclusion, Windows payload-completeness gate behavior and packaged-test consistency. Do not require a full installer build for every pure branch.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149I

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P0-9 manual document build locale independence** (Manuals-Doc/build_manual_pdfs.py scope outside the original sample measurement).

Implement the manual-builder slice. Measure the outside-sample manual scope, then cover forced non-UTF-8 locale behavior, UTF-8-only punctuation/emoji, outline extraction failure, missing tool handling, write errors and locale-independent release metadata with unit/subprocess tests.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149J

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P1 reporting and exports** (the 11 reporting/export modules in the extension-items CSV).

Implement reporting/export coverage in CSV item order: query correctness, permission scoping, rollup/count semantics, CSV/DOCX/XLSX/PDF content, chart rendering and empty/large data behavior. Split into further continuation rows if the full slice cannot be completed honestly.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.


Implementation slice note: only the first CSV-order module,
`testorchestrator/reporting/builder.py`, is completed in this row. The focused
file `tests/test_tm_reporting_builder_coverage.py` adds 13 behavior-first tests
for builder-section normalization/defaults/limits, administrator-only visibility,
all supported custom-report figure reconstruction contracts, source query/CSV
pairing and caching, metadata removal, composite union-row ordering, bounded
preview versus complete bounded export rows, spreadsheet-formula escaping,
timezone/filter/selected-section metadata, and invalid/disallowed-selection
fallback. The tests intentionally pin the existing canonical-row contract: every
selected metric/chart/table section contributes labelled backing rows, so a chart
and its matching table produce separately labelled rows rather than being
deduplicated. No product code changed, no schema migration was needed, and no
permission check was weakened.

Evidence: memory-capped py_compile passed for the builder
module and test file; pyflakes passed for both files; the uninstrumented
focused file passed 13 tests in 0.25 seconds; the memory-capped
coverage-instrumented focused file passed 13 tests in 0.56 seconds and combined
one coverage data file. The distilled artifact
`.devin/verification/t149j-builder-coverage/target-summary.csv` reports all 13
row-named `reporting/builder.py` target functions at 100% combined line/branch
coverage with no missing lines or branches. This focused measurement is not a
full-suite baseline and does not complete the original 11-module
reporting/export scope. External heavyweight verification PASSED
2027-01-01T23:24:39+01:00: py_compile of the changed Python file, all-template
Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1789
passed/7 skipped/349 warnings in 1351.11 seconds, and memory-capped SonarLint
over 554 files with 0 file errors/0 diagnostics, gate scope one changed Python
file. Finalize review found no implementation gap and required no code
correction. The remaining chart-rendering, export, query, rollup, scheduling,
portal-route, and TM reporting surfaces are queued as T149J1.

### T149K

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P1 TM copy, exchange and documents** (the 20 copy/exchange/document modules in the extension-items CSV).

Implement copy/exchange/document coverage in CSV item order: dry-run/copy dependency matching, origin tracking, CSV/XML round-trips, malformed input refusal and large document jobs. Split into further continuation rows if needed rather than lowering behavioral quality.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

Implementation outcome: completed the first CSV-order copy/exchange/document module, `testorchestrator/tm/copy_engine.py`, and queued the remaining 19 modules as T149K1. `tests/test_tm_copy_engine_coverage.py` adds 25 behavior-first tests for copy configuration and name-conflict outcomes, attachment/custom-field/keyword dependency classification and execution, exact-title coverage matching, shared automation bridges, version pinning, validation errors, wrapper and preserved hierarchy planning, atomic-copy policy, project-template copy planning/execution, case-relation recreation, terminal reused/skipped rows, file cleanup and cancellation without partial copies. One product defect exposed by the tests was corrected: missing stored attachment objects are classified before generic `OSError` handling so copy reports distinguish them from invalid references. No schema migration, route behavior or permission surface changed; this unit-classified item required no pytest-bdd journey.

Implementation-phase evidence: `py_compile` and `pyflakes` passed for the changed product/test files; the uninstrumented memory-capped focused file passed 25 tests in 15.48 seconds. Sequential memory-capped instrumented measurements passed 10 tests in `tests/test_tm_copy_engine.py` in 13.09 seconds, 13 tests in `tests/test_tm_copy_cross_project.py` in 19.44 seconds, 3 tests in `tests/test_tm_copy_automation_links.py` in 3.83 seconds and 25 tests in `tests/test_tm_copy_engine_coverage.py` in 24.67 seconds. `tests/test_tm_changelog.py` passed 4 tests in 0.19 seconds. `.devin/verification/t149k-copy-engine-coverage/target-summary.csv` reports all 94 row-named copy-engine targets at or above 85% combined line/branch coverage: 78 at 100%, lowest `SpecCopyPlanner._resolve_case_copy_name` at 86.67%; the focused module measurement is 98%. Coverage measurement uses the T149J8 SQLAlchemy cache-key priming runner because the installed compiled-Cython path otherwise raises `TypeError: 'InternalTraversal' object is not callable` under the tracer; ordinary uninstrumented tests do not use that runner. CHANGELOG.md, the coverage plan and WORKLOG were updated. External heavyweight verification has not run in this phase.


Finalize outcome: the first heavyweight verification run completed the regression core but failed the final SonarLint gate on one `python:S9073` composite assertion in `tests/test_tm_copy_engine_coverage.py`; the assertion was split without changing any expectation. Final external verification PASSED 2027-01-02T10:15:14+01:00: `py_compile` of the seven changed Python coverage/product files, all-template Jinja parsing and the fresh-SQLite alembic migration chain succeeded; the memory-capped regression core passed 1,961 tests with 7 skipped and 350 warnings in 1,721.69 seconds; memory-capped SonarLint scanned 565 files with 0 file errors and 0 diagnostics, with the gate covering 7 changed Python files. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun. CHANGELOG.md, the coverage plan, the implementation tracker and WORKLOG were updated. Remaining caveats are Linux-hosted unit/database evidence rather than browser, packaged-install or live-worker rehearsal; focused measurement rather than a refreshed full-suite baseline; SQLAlchemy cache-key priming only for the host compiled-Cython tracer incompatibility; and explicit continuation of the remaining 19 copy/exchange/document modules as T149K1, so no whole-area completion is claimed.

### T149L

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P1 requirements, ERS, intake and link bridge** (the 10 requirements/ERS/intake/link modules in the extension-items CSV).

Implement requirement/link-bridge coverage in CSV item order: requirement versions/coverage, external sync preview/apply, automated result publication, release readiness, stale-link behavior and broken-link data preservation. Include pytest-bdd J2/J3/J6-style journeys where user-visible.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149M

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P1 TM execution and assignments** (the 5 execution/assignment modules in the extension-items CSV).

Implement execution/assignment coverage: build/platform selection, step evidence, immutable results/corrections, dependency enforcement, bulk entry, assignment workload, validation and file/evidence rollback. Include a pytest-bdd manual execution journey.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149N

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P1 TM REST API surface** (the REST/OpenAPI modules in the extension-items CSV).

Implement REST API coverage: token authentication, error shape, permission scoping, validation, pagination/filtering, audit-reason enforcement and OpenAPI truthfulness across endpoint families. Use API-client unit/integration tests and representative consumer workflows only where pytest-bdd adds value.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149O

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P1 TM storage, attachments and baselines** (the 8 storage/attachment/baseline modules in the extension-items CSV).

Implement storage/attachment coverage: portable object keys, checksum copy/migration, deletion safety, backend errors, approved-root containment, resumability and baseline lifecycle. Use fake backends/filesystems at external-service boundaries and a pytest-bdd attachment/migration/restore flow where useful.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149P

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P1 TM specification and workflow** (the 41 specification/workflow modules in the extension-items CSV).

Implement specification/workflow coverage in CSV item order: suite tree, case CRUD, immutable versioning, review workflow, deletion protection, bulk operations, search criteria, issues, repository, rich text, templates, signatures, watch and workflow behavior. This is deliberately broad; decompose into smaller continuation rows in CSV order rather than claiming false completion.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149Q

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P1 automation portal, dispatch and adapters** (the 43 portal/dispatch/adapter/discovery modules in the extension-items CSV).

Implement automation coverage in CSV item order: project/binding creation, inventory synchronization, execution launch/cancel/collect, result ingestion, stale inventory, idempotent retries, framework adapter parsing, missing metadata, path normalization and failure preservation. This is deliberately broad; decompose into smaller continuation rows in CSV order rather than claiming false completion.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149R

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P1 authentication, SSO and directory integration** (the 15 authentication/SSO/directory modules in the extension-items CSV).

Implement authentication/identity coverage: login throttling, external identity mapping, linking/lockout, role translation, CSRF/session behavior, fixed permission matrix and private-project negative cases. Use fake IdP/directory boundaries; never weaken permission checks for convenience.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149S

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P1 audit, validation, alarms and operational logs** (the 14 audit/validation/alarm/log modules in the extension-items CSV).

Implement audit/operations coverage: sealing/verification, export/retention/legal hold, installation validation, baselines, periodic review, alarms, signatures and operational-log behavior. Include administrator review/validation flows where user-visible.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149T

Continuation of the decomposed T149 coverage implementation. Read docs/test-coverage-extension-plan-2.9.0.md and docs/test-coverage-extension-items-2026-12-31.csv first; this row owns **P1 platform administration and shared infrastructure** (the 28 platform/shared-infrastructure modules in the extension-items CSV).

Implement the remaining platform/shared-infrastructure slice in CSV item order: application startup, analytics, API/admin routes, bootstrap, CLI, modules, readiness, retention, secrets, settings, SSH checks, storage, system setup/routes, time monitoring and timezone behavior. Decompose further in CSV order if needed; no silent gaps.

Execution rules: write real behavioral/unit assertions in the layouts established by T149, use pytest-bdd for user-visible journeys where the plan requires it, keep permission and visibility negative cases mandatory, measure the named target functions with branch coverage, and record any genuinely defensive or host-unreachable remainder with per-function reasons. Do not coverage-game, do not weaken product permissions, and do not claim whole-area completion unless every item in this row scope is either at least 85% combined line/branch coverage or explicitly justified. If the scope is still too large for one honest implementation row, complete the next coherent chunk in CSV/priority order and queue the remainder as follow-on rows through taskfile.sh.

### T149J1

Continuation of T149J. T149J completed only the first CSV-order module,
`testorchestrator/reporting/builder.py`, because the original 11-module
reporting/export scope cannot honestly complete in one implementation row.
This row owns the remaining P1 reporting/export modules in CSV order, starting
with `testorchestrator/reporting/chart_render.py`, then
`testorchestrator/reporting/core.py`, `testorchestrator/reporting/exports.py`,
`testorchestrator/reporting/queries.py`, `testorchestrator/reporting/rollup.py`,
`testorchestrator/reporting/scheduled.py`, `testorchestrator/tm/charts.py`,
`testorchestrator/tm/report_routes.py`,
`testorchestrator/tm/workspace_report_routes.py` and
`testorchestrator/tm/workspace_reports.py`.

Implement the next coherent chunk in that order; do not claim the whole
remainder unless every named target is either at least 85% combined line/branch
coverage or explicitly justified. If the scope is still too large, complete the
next honest module/chunk and queue another continuation row through
taskfile.sh. Preserve the existing custom-report row semantics pinned in T149J: every
selected metric/chart/table section contributes labelled backing rows to
composite CSV/export data, while table sections remain the visible tabular
representation in the report page.


Implementation outcome: the chart-rendering module was completed as the next
honest CSV-order slice rather than claiming the full ten-module remainder.
`tests/test_tm_reporting_chart_render_coverage.py` adds 34 behavior-first
tests using real Pillow raster output for sanitization, labels/axes/legends,
bar/scatter/heatmap/box/pie rendering branches, empty-data output, validation
and resource-limit refusal, null export slots, renderer error propagation,
deterministic PNG bytes and packaged-font failure boundaries. No product code,
schema migration or permission surface changed. Focused implementation
measurement reports all 75 row-named `chart_render.py` targets at or above 85%
combined line/branch coverage (72 at 100%, lowest `_ticks` 89.66%) in
`.devin/verification/t149j1-chart-render-coverage/target-summary.csv`. The
remaining modules are queued as T149J2.

Finalize outcome: external heavyweight verification PASSED at
2027-01-02T01:05:00+01:00. `py_compile` passed for the new test file,
all-template Jinja parsing passed, the fresh-SQLite migration chain passed,
the memory-capped regression core passed 1823 tests with 7 skipped and 349
warnings in 1308.31 seconds, and memory-capped SonarLint scanned 555 files
with 0 file errors and 0 diagnostics; the gate scope was one changed Python
file. Finalize review found no implementation gap and made no code correction,
so heavyweight verification was not rerun. Caveats remain Linux-hosted
unit/raster evidence rather than browser pixel comparison, no refreshed
full-suite baseline, and explicit continuation of the remaining reporting
surfaces as T149J2.

### T149J2


Continuation of T149J1. T149J1 completed only
`testorchestrator/reporting/chart_render.py`, the next CSV-order module after
the custom report builder. This row owns the remaining P1 reporting/export
modules in CSV order: `testorchestrator/reporting/core.py`,
`testorchestrator/reporting/exports.py`, `testorchestrator/reporting/queries.py`,
`testorchestrator/reporting/rollup.py`, `testorchestrator/reporting/scheduled.py`,
`testorchestrator/tm/charts.py`, `testorchestrator/tm/report_routes.py`,
`testorchestrator/tm/workspace_report_routes.py` and
`testorchestrator/tm/workspace_reports.py`.

Implement the next coherent chunk in that order; do not claim the whole
remainder unless every named target is either at least 85% combined line/branch
coverage or explicitly justified. If the scope is still too large, complete the
next honest module/chunk and queue another continuation row through
taskfile.sh. Preserve the custom-report row semantics pinned in T149J: every
selected metric/chart/table section contributes labelled backing rows to
composite CSV/export data, while table sections remain the visible tabular
representation in the report page.


Implementation outcome: the local evidence-report core module was completed as
the next honest CSV-order slice rather than claiming the full nine-module
remainder. `tests/test_tm_reporting_core_coverage.py` adds 15 behavior-first
tests for component-wise evidence path containment and escape refusal,
missing/ready/partial report assessment, native-entry preference and HTML
fallback, persisted report-status refresh, failed-collection commit semantics
without outcome mutation, idempotent artifact registration with known-row
preservation, artifact checksum/kind/size/MIME/mapped metadata, KRE-log
collection, unrelated-log exclusion and nested report bundle roots. No product
code, schema migration or permission surface changed; the CSV item is
unit-type, so no pytest-bdd journey is claimed. Focused implementation
evidence: memory-capped py_compile and pyflakes passed, the uninstrumented
focused file passed 15 tests in 7.92 seconds, and the memory-capped
coverage-instrumented focused measurement passed 15 tests in 12.50 seconds.
`.devin/verification/t149j2-core-coverage/target-summary.csv` reports all five
row-named `testorchestrator/reporting/core.py` targets (`safe_under`,
`assess`, `refresh_failed`, `register_missing_artifacts` and `entry_dir`) at
100% combined line/branch coverage with no missing lines or branches. The
remaining export, query, rollup, scheduling and TM report surface modules are
queued as T149J3. External heavyweight verification subsequently ran in the
finalize gate.

Finalize outcome: external heavyweight verification PASSED at
2027-01-02T02:02:16+01:00. `py_compile` passed for the new test file,
all-template Jinja parsing passed, the fresh-SQLite migration chain passed,
the memory-capped regression core passed 1838 tests with 7 skipped and 349
warnings in 1239.93 seconds, and memory-capped SonarLint scanned 556 files
with 0 file errors and 0 diagnostics; the gate scope was one changed Python
file. Finalize review found no implementation gap and made no code correction,
so heavyweight verification was not rerun. Caveats remain Linux-hosted
unit/database evidence using real temporary evidence trees rather than a live
Katalon run, browser rehearsal or packaged-install rehearsal, focused
measurement is not a refreshed full-suite baseline, and export assembly,
queries, rollups, scheduling and TM report surfaces remain queued as T149J3.

### T149J3


Continuation of T149J2. T149J2 completed only
`testorchestrator/reporting/core.py`, the next CSV-order module after the
server-side chart rasterizer. This row owns the remaining P1 reporting/export
modules in CSV order: `testorchestrator/reporting/exports.py`,
`testorchestrator/reporting/queries.py`, `testorchestrator/reporting/rollup.py`,
`testorchestrator/reporting/scheduled.py`, `testorchestrator/tm/charts.py`,
`testorchestrator/tm/report_routes.py`,
`testorchestrator/tm/workspace_report_routes.py` and
`testorchestrator/tm/workspace_reports.py`.

Implement the next coherent chunk in that order; do not claim the whole
remainder unless every named target is either at least 85% combined line/branch
coverage or explicitly justified. If the scope is still too large, complete the
next honest module/chunk and queue another continuation row through
taskfile.sh. Preserve the custom-report row semantics pinned in T149J: every
selected metric/chart/table section contributes labelled backing rows to
composite CSV/export data, while table sections remain the visible tabular
representation in the report page.

Implementation outcome: completed only the next honest CSV-order module,
`testorchestrator/reporting/exports.py`; the remaining query, rollup,
scheduling and TM report surfaces are queued as T149J4.
`tests/test_tm_reporting_exports_coverage.py` adds 28 behavior-first tests
using real Pillow PNG input, fpdf PDF output, python-docx documents and
openpyxl workbooks. Coverage includes canonical CSV metadata separation, PNG
envelope/base64 and byte-budget validation, animation/dimension/corruption
refusal and re-encoding, packaged-font resource failures, PDF filters/tables/
charts, DOCX XML-safe tables/charts, XLSX formula-safe data, Plotly shape and
orientation handling, native chart generation, keyed/positional PNG fallbacks,
omitted-chart accounting and explicit incomplete-chart refusal. No product
code, schema migration, route behavior or permission surface changed; this is
a unit-type coverage slice, so no pytest-bdd journey is claimed.

Implementation-phase evidence only: `py_compile` and `pyflakes` passed for the
new test file; memory-capped uninstrumented focused pytest passed 28 tests in
2.05 seconds; memory-capped coverage-instrumented focused measurement passed
28 tests in 2.18 seconds and combined one coverage data file;
`tests/test_tm_changelog.py` passed 4 tests in 0.14 seconds after the release
note update. `.devin/verification/t149j3-exports-coverage/target-summary.csv`
reports 14 of the 15 row-named export targets at 100% combined line/branch
coverage and `_plotly_trace_values` at 92.86%, with only the logically
unreachable defensive empty-category guard remainder; module-level focused
coverage is 97.37%. External heavyweight verification has not run in this
phase. CHANGELOG.md, the coverage plan and the implementation tracker were
updated.

Finalize outcome: external heavyweight verification PASSED at
2027-01-02T03:30:53+01:00. `py_compile` passed for the new test file,
all-template Jinja parsing passed, the fresh-SQLite migration chain passed,
the memory-capped regression core passed 1866 tests with 7 skipped and 349
warnings in 1262.50 seconds, and memory-capped SonarLint scanned 557 files
with 0 file errors and 0 diagnostics; the gate scope was one changed Python
file. Finalize review found no implementation gap and made no code correction,
so heavyweight verification was not rerun. Caveats remain Linux-hosted
unit/document artifact evidence rather than browser pixel comparison,
packaged-install rehearsal or live e-mail/report-route rehearsal; focused
measurement is not a refreshed full-suite baseline, and query correctness,
rollups, scheduling and TM report surfaces remain queued as T149J4.

### T149J4

Continuation of T149J3. T149J3 completed only
`testorchestrator/reporting/exports.py`, the next CSV-order module after the
local evidence-report core. This row owns the remaining P1 reporting/export
modules in CSV order: `testorchestrator/reporting/queries.py`,
`testorchestrator/reporting/rollup.py`,
`testorchestrator/reporting/scheduled.py`, `testorchestrator/tm/charts.py`,
`testorchestrator/tm/report_routes.py`,
`testorchestrator/tm/workspace_report_routes.py` and
`testorchestrator/tm/workspace_reports.py`.

Implement the next coherent chunk in that order; do not claim the whole
remainder unless every named target is either at least 85% combined line/branch
coverage or explicitly justified. If the scope is still too large, complete the
next honest module/chunk and queue another continuation row through
taskfile.sh. Preserve the custom-report row semantics pinned in T149J: every
selected metric/chart/table section contributes labelled backing rows to
composite CSV/export data, while table sections remain the visible tabular
representation in the report page.

Implementation outcome: completed only the next honest CSV-order module,
`testorchestrator/reporting/queries.py`; rollups, scheduling and TM report
surfaces are queued as T149J5. `tests/test_tm_reporting_queries_coverage.py`
adds 17 behavior-first tests for viewer-local custom report windows and invalid
fallback, durable collection-key canonicalization and malformed-key refusal,
explicit/legacy/unknown framework attribution, null/exact optional query
filters, immutable plan/environment/user/source identity matching, absent and
dual-zone report generation display, exact rollup-filter compatibility,
case-status severity and display-name fallbacks, real grouped failure-result
rows without scope widening, resource scope wildcard/intersection behavior,
permission-scoped and ordered release traceability items,
direct/inferred/ambiguous/unresolved traceability links, utilization-row
reuse/creation/omission, window-clipped busy time, unassigned attempts and
unknown resource IDs.

The behavior-first pass exposed and fixed one permission-scope hardening defect
in `_scope_allows`: malformed or non-list runner/runtime `allowed_projects`
JSON was treated like an empty scope and therefore as wildcard access. Invalid
scope data now fails closed while a valid empty list remains the documented
wildcard. No schema migration, route behavior or permission role changed. The
extension CSV classifies this item as unit coverage, so no pytest-bdd journey is
claimed.

Implementation-phase evidence: `py_compile` and `pyflakes` passed for the
changed query module and new test file; the uninstrumented memory-capped focused
file passed 17 tests in 2.14 seconds; the memory-capped coverage-instrumented
focused measurement passed 17 tests in 3.59 seconds and combined one coverage
data file. `.devin/verification/t149j4-queries-coverage/target-summary.csv`
reports all 17 row-named `reporting/queries.py` target functions at 100%
combined line/branch coverage with no missing lines or branches, leaving no
uncovered target remainder to justify for this module slice.
`tests/test_tm_changelog.py` passed 4 tests in 0.14 seconds after the release
note update.

Finalize outcome: external heavyweight verification PASSED at
2027-01-02T04:22:55+01:00. The gates passed py_compile for the changed query
module and coverage test, all-template Jinja parsing, the fresh-SQLite migration
chain, the memory-capped regression core with 1883 passed, 7 skipped and 349
warnings in 1256.47 seconds, and memory-capped SonarLint over 558 files with 0
file errors and 0 diagnostics; the Sonar gate scope was two changed Python
files. Finalize review found no implementation gap and made no code correction,
so heavyweight verification was not rerun. CHANGELOG.md, the coverage plan, the
implementation tracker and WORKLOG were updated.

Caveats remain Linux-hosted unit/database evidence rather than a browser or
packaged-install rehearsal; the focused measurement is not a refreshed
full-suite baseline. Only `reporting/queries.py` is complete in this row;
rollups, scheduling and TM report surfaces remain queued as T149J5, so no
whole-area completion is claimed.

### T149J5

Continuation of T149J4. T149J4 completed only
`testorchestrator/reporting/queries.py`, the next CSV-order module after report
export formats. This row owns the remaining P1 reporting/export modules in CSV
order: `testorchestrator/reporting/rollup.py`,
`testorchestrator/reporting/scheduled.py`, `testorchestrator/tm/charts.py`,
`testorchestrator/tm/report_routes.py`,
`testorchestrator/tm/workspace_report_routes.py` and
`testorchestrator/tm/workspace_reports.py`.

Implement the next coherent chunk in that order; do not claim the whole
remainder unless every named target is either at least 85% combined line/branch
coverage or explicitly justified. If the scope is still too large, complete the
next honest module/chunk and queue another continuation row through
taskfile.sh. Preserve the custom-report row semantics pinned in T149J: every
selected metric/chart/table section contributes labelled backing rows to
composite CSV/export data, while table sections remain the visible tabular
representation in the report page.


Implementation outcome 2027-01-02: this row completed only the next honest
CSV-order slice, `testorchestrator/reporting/rollup.py`.
`tests/test_tm_reporting_rollup_coverage.py` adds 13 behavior-first tests for
framework attribution, retry-chain resolution and corrupted-cycle guarding,
attempt parsing, same-project parent/unit result sources, grouped status
counts, duration handling, stale-row removal, idempotent final-retry upserts,
watermark rewind/rebuild/batch-boundary behavior and bounded catch-up failure
handling. No product code, schema migration, route behavior or permission
surface changed. Focused implementation evidence: py_compile/pyflakes passed;
13 uninstrumented memory-capped tests passed in 5.50s; 13 memory-capped
coverage-instrumented tests passed in 9.03s; tests/test_tm_changelog.py passed
4 tests in 0.16s. The target summary reports 10 of 11 row targets at 100%
combined line/branch coverage and `_rollup_case_counts` at 93.33%; its only
unexecuted branch is the defensive unknown-status guard, which is unreachable
for supported databases because SQLAlchemy enum hydration rejects unsupported
values before the guard can observe them. Scheduling and TM report surfaces
continue as T149J6.

Finalize outcome 2027-01-02: external heavyweight verification PASSED at
2027-01-02T05:15:36+01:00. The gates passed py_compile for the new coverage
test, all-template Jinja parsing, the fresh-SQLite migration chain, the
memory-capped regression core with 1896 passed, 7 skipped and 350 warnings in
1222.83 seconds, and memory-capped SonarLint over 559 files with 0 file
errors and 0 diagnostics; the Sonar gate scope was one changed Python file.
Finalize review confirmed the slice is limited to `reporting/rollup.py`,
found no implementation gap and made no code correction, so heavyweight
verification was not rerun. CHANGELOG.md, the coverage plan, the
implementation tracker and WORKLOG were updated. Caveats remain Linux-hosted
unit/database evidence rather than a browser, packaged-install or live
worker-tick rehearsal; the focused measurement is not a refreshed full-suite
baseline. Scheduling and TM report surfaces remain queued as T149J6, so no
whole-area completion is claimed.

### T149J6

Continuation of T149J5. T149J5 completed only
`testorchestrator/reporting/rollup.py`, the next CSV-order module after scoped
report queries. This row owns the remaining P1 reporting/export modules in CSV
order: `testorchestrator/reporting/scheduled.py`,
`testorchestrator/tm/charts.py`, `testorchestrator/tm/report_routes.py`,
`testorchestrator/tm/workspace_report_routes.py` and
`testorchestrator/tm/workspace_reports.py`.

Implement the next coherent chunk in that order; do not claim the whole
remainder unless every named target is either at least 85% combined line/branch
coverage or explicitly justified. If the scope is still too large, complete the
next honest module/chunk and queue another continuation row through
taskfile.sh. Preserve the custom-report row semantics pinned in T149J: every
selected metric/chart/table section contributes labelled backing rows to
composite CSV/export data, while table sections remain the visible tabular
representation in the report page.


Implementation outcome: completed only the next honest CSV-order module,
`testorchestrator/reporting/scheduled.py`; TM chart/report route and workspace
report surfaces are queued as T149J7. `tests/test_tm_reporting_scheduled_coverage.py`
adds 11 behavior-first tests for missing, malformed and clamped retention
settings; generated-file disk accounting over real files with `.part` and
directory exclusion plus controlled entry/root I/O failure tolerance;
well-formed, non-object, malformed and non-text report configuration handling;
comparison, custom, mapped standard and unsupported report-type dispatch with
owner timezone, filter, secondary-filter and builder-section propagation;
generated-download confinement inside the instance directory; and disk-cap
warning creation, once-per-transition auditing and clearing below the cap.
No product code, schema migration, route behavior or permission surface changed.
The extension CSV classifies this item as unit coverage, so no pytest-bdd
journey is claimed.

Implementation-phase evidence: `py_compile` and `pyflakes` passed for the new
test file; the uninstrumented memory-capped focused file passed 11 tests in
2.92 seconds; the memory-capped coverage-instrumented focused measurement
passed 11 tests in 5.81 seconds and combined one coverage data file;
`tests/test_tm_changelog.py` passed 4 tests in 0.17 seconds after the release
note update. `.devin/verification/t149j6-scheduled-coverage/target-summary.csv`
reports all six row-named `reporting/scheduled.py` target functions at 100%
combined line/branch coverage with no missing lines or branches. The focused
measurement intentionally runs only this new file; pre-existing retention and
Reports-menu scheduling tests remain part of the external regression core rather
than this target summary. External heavyweight verification has not run in this
phase. CHANGELOG.md, the coverage plan and the implementation tracker were
updated.

Finalize outcome 2027-01-02: external heavyweight verification PASSED at
2027-01-02T06:31:44+01:00. The gates passed py_compile for the new coverage
test, all-template Jinja parsing, the fresh-SQLite migration chain, the
memory-capped regression core with 1907 passed, 7 skipped and 350 warnings in
1230.60 seconds, and memory-capped SonarLint over 560 files with 0 file
errors and 0 diagnostics; the Sonar gate scope was one changed Python file.
The first verification attempt passed the regression core but failed the
Sonar gate with one python:S5778 major in the new exception test; the repair
refactored that assertion shape, and the final rerun passed all gates.
Finalize review confirmed the slice is limited to `reporting/scheduled.py`
coverage, found no implementation gap and made no code correction, so
heavyweight verification was not rerun. CHANGELOG.md, the coverage plan, the
implementation tracker and WORKLOG were updated. Caveats remain Linux-hosted
unit/database evidence with controlled filesystem-error boundaries rather
than a live worker tick, browser or packaged-install rehearsal; the focused
measurement is not a refreshed full-suite baseline. TM chart/report route and
workspace report surfaces remain queued as T149J7, so no whole-area
completion is claimed.

### T149J7

Continuation of T149J6. T149J6 completed only
`testorchestrator/reporting/scheduled.py`, the next CSV-order module after
report run rollups. This row owns the remaining P1 reporting/export modules in
CSV order: `testorchestrator/tm/charts.py`,
`testorchestrator/tm/report_routes.py`,
`testorchestrator/tm/workspace_report_routes.py` and
`testorchestrator/tm/workspace_reports.py`.

Implement the next coherent chunk in that order; do not claim the whole
remainder unless every named target is either at least 85% combined line/branch
coverage or explicitly justified. If the scope is still too large, complete the
next honest module/chunk and queue another continuation row through
taskfile.sh. `testorchestrator/tm/report_routes.py` is classified as unit +
pytest-bdd, so user-visible report-route slices need behavioral journey coverage
in addition to helper/unit tests. Preserve the custom-report row semantics
pinned in T149J: every selected metric/chart/table section contributes labelled
backing rows to composite CSV/export data, while table sections remain the
visible tabular representation in the report page.

Implementation outcome: completed only the next honest CSV-order module,
`testorchestrator/tm/charts.py`; project report route computation and workspace
report surfaces are queued as T149J8. `tests/test_tm_charts_coverage.py` adds
10 behavior-first tests for export-safe layout margins and axis merging;
empty/zero-only null figures; fixed status ordering, colours, labels and numeric
count coercion in the overall pie; positive-total filtering, missing-status
zeroes, fixed horizontal stacked-bar ordering, custom axis titles and dynamic
height in grouped metrics; empty-row and zero-scope burn-up refusal plus
cumulative execution against the dashed total-scope line and inclusive y-axis
range; and milestone absent-goal omission, zero-goal retention, paired
completion/goal bars, fixed colours, percent axis and grouped layout. The tests
operate directly on already permission-scoped aggregate representations, which
is the module's documented boundary. No product code, schema migration, route
behavior or permission surface changed. The extension CSV classifies this item
as unit coverage, so no pytest-bdd journey is claimed.

Implementation-phase evidence: `py_compile` and `pyflakes` passed for the new
test file; the uninstrumented memory-capped focused file passed 10 tests in
1.29 seconds; the memory-capped coverage-instrumented focused measurement
passed 10 tests in 0.46 seconds and combined one coverage data file;
`tests/test_tm_changelog.py` passed 4 tests in 0.14 seconds after the release
note update.
`.devin/verification/t149j7-charts-coverage/target-summary.csv` reports all
five row-named `testorchestrator/tm/charts.py` target functions at 100%
combined line/branch coverage with no missing lines or branches; the module
itself also measures 100% statements and branches in the focused run. The
focused measurement intentionally runs only this new file and is not a
refreshed full-suite baseline. External heavyweight verification has not run in
this phase. CHANGELOG.md, the coverage plan, the implementation tracker and
WORKLOG were updated.

Finalize outcome 2027-01-02: external heavyweight verification PASSED at
2027-01-02T07:17:20+01:00. The gates passed py_compile for the new coverage
test, all-template Jinja parsing, the fresh-SQLite migration chain, the
memory-capped regression core with 1917 passed, 7 skipped and 350 warnings in
1288.79 seconds, and memory-capped SonarLint over 561 files with 0 file
errors and 0 diagnostics; the Sonar gate scope was one changed Python file.
Finalize review confirmed the slice is limited to `testorchestrator/tm/charts.py`
coverage, found no implementation gap and made no code correction, so
heavyweight verification was not rerun. CHANGELOG.md, the coverage plan, the
implementation tracker and WORKLOG were updated. Caveats remain Linux-hosted
unit evidence over JSON figure representations rather than browser pixel
comparison or packaged-install rehearsal; the focused measurement is not a
refreshed full-suite baseline. Project report route computation and workspace
report surfaces remain queued as T149J8, so no whole-area completion is
claimed.

### T149J8

Continuation of T149J7. T149J7 completed only
`testorchestrator/tm/charts.py`, the next CSV-order module after scheduled
report generation. This row owns the remaining P1 reporting/export modules in
CSV order: `testorchestrator/tm/report_routes.py`,
`testorchestrator/tm/workspace_report_routes.py` and
`testorchestrator/tm/workspace_reports.py`.

Implement the next coherent chunk in that order; do not claim the whole
remainder unless every named target is either at least 85% combined line/branch
coverage or explicitly justified. If the scope is still too large, complete the
next honest module/chunk and queue another continuation row through
taskfile.sh. `testorchestrator/tm/report_routes.py` is classified as unit +
pytest-bdd, so user-visible report-route slices need behavioral journey coverage
in addition to helper/unit tests. Preserve the custom-report row semantics
pinned in T149J: every selected metric/chart/table section contributes labelled
backing rows to composite CSV/export data, while table sections remain the
visible tabular representation in the report page.

Implementation outcome: completed the reporting/export remainder without
queuing another continuation row. `testorchestrator/tm/report_routes.py` was
the only module in the remainder with unresolved refreshed full-suite targets.
The cross-project workspace surfaces were already closed by that reconciliation:
all four `testorchestrator/tm/workspace_report_routes.py` targets measure 100%
in the full-suite inventory, while seven
`testorchestrator/tm/workspace_reports.py` targets measure 100% and
`_result_scope_by_project` measures 93.10%, so every workspace target is at
least 85% already.

`tests/test_tm_report_routes_coverage.py` adds 17 behavior-first tests for
feature-gated report availability, detached entries, broken suite chains,
invalid query-metric filters, keyword/custom-field exclusion edges, signature
labels, burn-up rows, issue-link visibility/build filtering and cross-project
fallback suppression, CSV/revision/platform/execution-history shapes,
remaining assigned time, report dispatch, presets, export validation/delivery,
link-report gates and chart PNG downloads.
`tests/bdd/test_bdd_tm_report_routes.py` and
`tests/bdd/features/tm_report_routes.feature` add two genuine pytest-bdd Test
Manager journeys: filtered query metrics show the same beta-only rows in the
browser and CSV export, and an empty milestone chart downloads as an attached
PNG. `tests/tm_report_helpers.py` shares the deterministic real database
report world. No product code, schema migration, route behavior or permission
surface changed; custom-report labelled backing-row semantics remain untouched.

Implementation-phase evidence: `py_compile` and `pyflakes` passed for the
three new Python test/helper files; the uninstrumented memory-capped unit file
passed 17 tests in 10.44 seconds and the uninstrumented memory-capped pytest-bdd
file passed exactly its two scenario tests in 2.67 seconds; memory-capped
coverage-instrumented measurement passed 17 unit tests in 18.41 seconds plus
two pytest-bdd tests in 4.16 seconds; `tests/test_tm_changelog.py` passed 4
tests in 0.18 seconds after the release-note update.
`.devin/verification/t149j8-report-routes-coverage/target-summary.csv` reports
all 28 row-named `testorchestrator/tm/report_routes.py` targets at 100%
combined line/branch coverage with no missing lines or branches. The focused
measurement intentionally runs only these new files and is not a refreshed
full-suite baseline. Coverage measurement primes representative SQLAlchemy
cache-key generation before tracing because lazy generation in the installed
compiled Cython path otherwise raises `TypeError: 'InternalTraversal' object
is not callable` under the coverage tracer; the run still uses the real
installed SQLAlchemy build, and ordinary uninstrumented tests do not use the
runner. External heavyweight verification PASSED at
2027-01-02T08:21:02+01:00: py_compile of the new/changed Python coverage
files, all-template Jinja parse, fresh-SQLite migration chain, memory-capped
regression core 1936 passed/7 skipped/350 warnings in 1277.80 seconds, and
memory-capped SonarLint over 564 files with 0 file errors/0 diagnostics; the
gate scope was 5 changed Python files. Finalize review found no implementation
gap and made no code correction, so heavyweight verification was not rerun.
CHANGELOG.md, the coverage plan, the implementation tracker and WORKLOG were
updated.

### T149K1

Continuation of T149K for the remaining **P1 TM copy, exchange and documents** scope in `docs/test-coverage-extension-items-2026-12-31.csv`. T149K completed only the first CSV-order module, `testorchestrator/tm/copy_engine.py`; this row owns the remaining 19 modules in CSV order:

1. `testorchestrator/tm/copy_jobs.py`
2. `testorchestrator/tm/copy_models.py`
3. `testorchestrator/tm/copy_progress.py`
4. `testorchestrator/tm/copy_routes.py`
5. `testorchestrator/tm/document_builders.py`
6. `testorchestrator/tm/document_exports.py`
7. `testorchestrator/tm/document_jobs.py`
8. `testorchestrator/tm/document_models.py`
9. `testorchestrator/tm/document_routes.py`
10. `testorchestrator/tm/import_routes.py`
11. `testorchestrator/tm/plan_copy.py`
12. `testorchestrator/tm/requirement_copy.py`
13. `testorchestrator/tm/xml_api_routes.py`
14. `testorchestrator/tm/xml_export.py`
15. `testorchestrator/tm/xml_format.py`
16. `testorchestrator/tm/xml_import.py`
17. `testorchestrator/tm/xml_mapping.py`
18. `testorchestrator/tm/xml_routes.py`
19. `testorchestrator/tm/xml_sessions.py`

Implement the next coherent chunk in this CSV order, starting with `copy_jobs.py`, and split again if needed rather than lowering behavioral quality. Reuse the T149/T149K measurement layout under `.devin/verification/`, including SQLAlchemy cache-key priming before coverage tracing when the host compiled-Cython tracer incompatibility appears. Write real behavioral/unit assertions for dry-run and execution behavior, malformed-input refusal, permission/visibility negatives and large document jobs; use pytest-bdd browser-free Flask-client journeys for the route modules classified `unit + pytest-bdd`. Measure every named target function with branch coverage and record per-function reasons only for genuinely defensive or host-unreachable remainders. Do not claim whole-area completion until all 19 rows are at least 85% combined line/branch coverage or explicitly justified.


Implementation outcome: the first coherent CSV-order backend slice was completed rather than claiming the full 19-module remainder. `tests/test_tm_copy_jobs_coverage.py` adds 21 behavior-first tests for background size/threshold decisions, durable queued payload/count/report metadata and commit boundaries, malformed copy-run JSON refusal, cancellation marker/database fallback and error tolerance, atomic progress-sidecar round trips and malformed/unwritable-file fail-closed behavior, worker rebuild permission and source-visibility rechecks, exact specification/requirement/plan dispatch, missing or foreign source-plan refusal, unknown copy kinds, queued-job claim ordering/races, real worker rebuilding and atomic execution of a specification copy, terminal execution-error preservation, unexpected pre-execution failure marking and operational-log evidence, disappearing-row tolerance and cancellation-marker cleanup. No product code, schema migration, route behavior or permission surface changed; these three CSV rows are unit-classified, so no pytest-bdd journey is claimed for this slice.

Focused implementation evidence: `py_compile` and `pyflakes` passed for the new/changed Python files; the uninstrumented memory-capped focused file passed 21 tests in 14.82 seconds; the memory-capped instrumented focused measurement passed 21 tests in 20.43 seconds. `.devin/verification/t149k1-copy-jobs-coverage/target-summary.csv` reports all 22 row-named targets in `copy_jobs.py`, `copy_models.py` and `copy_progress.py` at 100% combined line/branch coverage, with the three measured modules also at 100%. Measurement primes representative SQLAlchemy cache-key generation before tracing only to avoid this host's compiled-Cython lazy-generation tracer incompatibility while using the real installed SQLAlchemy build. This focused measurement is not a refreshed full-suite baseline. The remaining 16 modules are explicitly queued as T149K2, so no whole-area completion is claimed. External heavyweight verification has not run in this phase.

Finalize outcome 2027-01-02: external heavyweight verification PASSED at 2027-01-02T12:14:22+01:00. The first external attempt reached the final Sonar gate and failed only because the new test contained four `python:S8997` major monkeypatch-scope findings; the repair reworked those test monkeypatch sites before the passing rerun. The passing rerun completed `py_compile` for 8 changed Python files, all-template Jinja parsing, the fresh-SQLite migration chain, the memory-capped regression core with 1982 passed, 7 skipped and 350 warnings in 1441.96 seconds, and memory-capped SonarLint over 566 files with 0 file errors and 0 diagnostics; the Sonar gate scope was 8 changed Python files.

Finalize review confirmed that this row intentionally completes only the first coherent CSV-order backend slice — `copy_jobs.py`, `copy_models.py` and `copy_progress.py` — while `copy_routes.py`, generated documents, CSV import, plan/requirement copying and the XML surface remain honestly queued as T149K2. No implementation gap or product-code correction was found, so heavyweight verification was not rerun. CHANGELOG.md, the coverage plan, the implementation tracker, this task detail and WORKLOG were updated. Caveats remain Linux-hosted unit/database evidence with the Flask test application rather than a live background-worker deployment or packaged install; the focused measurement is not a refreshed full-suite baseline; SQLAlchemy cache-key priming is only a host compiled-Cython tracer workaround while the real installed SQLAlchemy build remains in use; and no whole copy/exchange/document-area completion is claimed.

### T149K2

Continuation of T149K1. T149K1 completed the first coherent CSV-order backend slice — `testorchestrator/tm/copy_jobs.py`, `testorchestrator/tm/copy_models.py` and `testorchestrator/tm/copy_progress.py` — because the remaining copy/exchange/document scope is still too large for one honest implementation row. This row owns the remaining 16 modules in CSV order:

1. `testorchestrator/tm/copy_routes.py`
2. `testorchestrator/tm/document_builders.py`
3. `testorchestrator/tm/document_exports.py`
4. `testorchestrator/tm/document_jobs.py`
5. `testorchestrator/tm/document_models.py`
6. `testorchestrator/tm/document_routes.py`
7. `testorchestrator/tm/import_routes.py`
8. `testorchestrator/tm/plan_copy.py`
9. `testorchestrator/tm/requirement_copy.py`
10. `testorchestrator/tm/xml_api_routes.py`
11. `testorchestrator/tm/xml_export.py`
12. `testorchestrator/tm/xml_format.py`
13. `testorchestrator/tm/xml_import.py`
14. `testorchestrator/tm/xml_mapping.py`
15. `testorchestrator/tm/xml_routes.py`
16. `testorchestrator/tm/xml_sessions.py`

Implement the next coherent chunk in this CSV order, starting with `copy_routes.py`, and split again if needed rather than lowering behavioral quality. Route rows classified `unit + pytest-bdd` require browser-free Flask-client pytest-bdd journeys; permission/visibility negatives remain mandatory. Measure every named target function with branch coverage and do not claim whole-area completion until every remaining row is at least 85% combined line/branch coverage or explicitly justified.

Implementation narrowing decision: this row completed only `testorchestrator/tm/copy_routes.py`, the first coherent CSV-order interactive-route slice. The remaining 15 document/import/plan-copy/requirement-copy/XML modules are explicitly queued as T149K3; no whole-area completion is claimed.

Implementation ready for verification: `tests/test_tm_copy_routes_coverage.py` adds 16 behavior-first tests covering specification/requirement/plan copy wizard selection and options, browser filtering and ancestor inclusion, same-project default target-suite fallback including invalid candidates, target loading/status-default behavior, inactive targets, mandatory preview fingerprints, error-preview cleanup, rebuilt validation errors, queueing above the background threshold, atomic execution failure feedback without reports, administrator copy settings validation/reason/audit/persistence, pull-entry validation and redirects, copy report visibility/foreign-run isolation/CSV formula escaping, and cancellation behavior for finished/running/unknown/queued/forbidden runs. `tests/bdd/test_bdd_tm_copy_routes.py` plus `tests/bdd/features/tm_copy_routes.feature` adds exactly two browser-free Flask-client journeys: a Test Manager pull-copy success through the preselected wizard and mandatory preview, and a designer without target create rights receiving 403 with no side effects. `tests/tm_copy_route_helpers.py` shares deterministic real database setup. No product code, schema migration, route behavior or permission surface changed.

Focused implementation evidence: `py_compile` and `pyflakes` passed for the new/changed Python files. The uninstrumented memory-capped focused unit file passed 16 tests in 15.32 seconds; the uninstrumented memory-capped pytest-bdd file passed 2 tests in 2.46 seconds. Sequential memory-capped instrumented measurements passed the new unit file with 16 tests in 22.99 seconds, the pytest-bdd file with 2 tests in 4.11 seconds, `tests/test_tm_copy_engine.py` with 10 tests in 14.23 seconds, `tests/test_tm_copy_cross_project.py` with 13 tests in 19.41 seconds and `tests/test_tm_plan_copy.py` with 16 tests in 20.74 seconds. `tests/test_tm_changelog.py` passed 4 tests in 0.27 seconds. `.devin/verification/t149k2-copy-routes-coverage/target-summary.csv` reports all 31 row-named `testorchestrator/tm/copy_routes.py` targets at or above 85% combined line/branch coverage: 28 measure 100%, the lowest is `_copy_plan_options` at 93.75%, and the focused module measures 98.04%. Measurement primes representative SQLAlchemy cache-key generation before tracing only to avoid this host's compiled-Cython lazy-generation tracer incompatibility while using the real installed SQLAlchemy build. This focused measurement is not a refreshed full-suite baseline. External heavyweight verification has not run in this phase.

Finalize outcome 2027-01-02: external heavyweight verification PASSED at 2027-01-02T13:26:54+01:00. The passing gate compiled the 12 changed Python files, parsed every Jinja template, applied the fresh-SQLite alembic migration chain, completed the memory-capped regression core with 2,000 passed, 7 skipped and 350 warnings in 1,448.92 seconds, and scanned 569 files with memory-capped SonarLint producing 0 file errors and 0 diagnostics; the Sonar gate scope was 12 changed Python files.

Finalize review confirmed that this row intentionally completes only the coherent interactive-route slice `testorchestrator/tm/copy_routes.py`, while generated documents, CSV import, plan/requirement copying and the XML surface remain honestly queued as T149K3. The implementation satisfies the row-specific browser-free pytest-bdd requirement with exactly two journeys, including a mandatory target-create-right negative, and every named target is measured at least 85% combined line/branch coverage. No implementation gap or product-code correction was found, so heavyweight verification was not rerun. CHANGELOG.md, the coverage plan, the implementation tracker, this task detail and WORKLOG were updated. Caveats remain Linux-hosted unit/database and browser-free Flask-client evidence rather than browser pixel comparison, a live worker deployment or packaged-install rehearsal; fresh-chain migration evidence used SQLite rather than live PostgreSQL; focused measurement is not a refreshed full-suite baseline; SQLAlchemy cache-key priming is only a host compiled-Cython tracer workaround while the real installed SQLAlchemy build remains in use; and no whole copy/exchange/document-area completion is claimed.

### T149K3

Continuation of T149K2. T149K2 completed only the coherent interactive-route slice `testorchestrator/tm/copy_routes.py`; splitting was required to preserve behavioral depth and honest measurement. This row owns the remaining 15 modules in CSV order:

1. `testorchestrator/tm/document_builders.py`
2. `testorchestrator/tm/document_exports.py`
3. `testorchestrator/tm/document_jobs.py`
4. `testorchestrator/tm/document_models.py`
5. `testorchestrator/tm/document_routes.py`
6. `testorchestrator/tm/import_routes.py`
7. `testorchestrator/tm/plan_copy.py`
8. `testorchestrator/tm/requirement_copy.py`
9. `testorchestrator/tm/xml_api_routes.py`
10. `testorchestrator/tm/xml_export.py`
11. `testorchestrator/tm/xml_format.py`
12. `testorchestrator/tm/xml_import.py`
13. `testorchestrator/tm/xml_mapping.py`
14. `testorchestrator/tm/xml_routes.py`
15. `testorchestrator/tm/xml_sessions.py`

Implement the next coherent chunk in this CSV order, starting with `document_builders.py`, and split again if needed rather than lowering behavioral quality. Route rows classified `unit + pytest-bdd` require browser-free Flask-client pytest-bdd journeys; permission/visibility negatives remain mandatory. Measure every named target function with branch coverage and do not claim whole-area completion until every remaining row is at least 85% combined line/branch coverage or explicitly justified.

Implementation narrowing decision: this row completes only `testorchestrator/tm/document_builders.py`, the first coherent CSV-order generated-document content-builder slice. The remaining 14 document export/job/model/route, CSV import, plan-copy, requirement-copy and XML modules are explicitly queued as T149K4; no whole-area completion is claimed.

Implementation evidence ready for external verification: `tests/test_tm_document_builders_coverage.py` adds six behavior-first tests using real database rows for projects, suites, cases, versions, steps, keywords, custom fields, attachments, requirement trees, traceability links, typed relations and electronic signatures. Covered behavior includes selection normalization, empty/stored attachment and custom-value query outcomes, revision-pinned coverage labels, duration/signature rows, selected-suite versus whole-project document composition, unsuited cases, suite/case/step attachments, copy provenance, hidden custom-field exclusion, invalid suite refusal, grouped and ungrouped requirement sections, outgoing/inverse relation labels, outdated covering-case revision disclosure, report filter redaction/truncation and empty-report shape. No product code, schema migration, route behavior or permission surface changed. Focused memory-capped evidence: py_compile and pyflakes passed; the uninstrumented focused file passed 6 tests in 2.24s; the instrumented focused file passed 6 tests in 3.59s; existing instrumented `tests/test_tm_documents.py` passed 8 tests in 12.37s; `tests/test_tm_changelog.py` passed 4 tests in 0.15s. `.devin/verification/t149k3-document-builders-coverage/target-summary.csv` reports all 15 row-named targets at least 92.00% combined line/branch coverage, 11 at 100%, with the focused module at 97.48%. Implementation was then handed to external heavyweight verification.

Finalize outcome 2027-01-02: external heavyweight verification PASSED at 2027-01-02T14:24:48+01:00. The passing gate compiled the 12 changed Python files, parsed every Jinja template, applied the fresh-SQLite alembic migration chain, completed the memory-capped regression core with 2,006 passed, 7 skipped and 350 warnings in 1,363.68 seconds, and scanned 570 files with memory-capped SonarLint producing 0 file errors and 0 diagnostics; the Sonar gate scope was 12 changed Python files.

Finalize review confirmed that this row intentionally completes only the generated-document content-builder slice `testorchestrator/tm/document_builders.py`, while document exporters/jobs/models/routes, CSV import, plan/requirement copying and the XML surface remain honestly queued as T149K4. The implementation satisfies the row-specific behavior-first coverage requirement using real database rows; the slice is unit-classified and non-interactive, so no pytest-bdd journey is claimed. Every named target is measured at least 85% combined line/branch coverage. No implementation gap or product-code correction was found, so heavyweight verification was not rerun. CHANGELOG.md, the coverage plan, the implementation tracker, this task detail and WORKLOG were updated. Caveats remain Linux-hosted unit/database evidence rather than browser pixel comparison, a live worker deployment or packaged-install rehearsal; fresh-chain migration evidence used SQLite rather than live PostgreSQL; focused measurement is not a refreshed full-suite baseline; SQLAlchemy cache-key priming is only a host compiled-Cython tracer workaround while the real installed SQLAlchemy build remains in use; and no whole copy/exchange/document-area completion is claimed.

### T149K4

Continuation of T149K3. T149K3 completed only `testorchestrator/tm/document_builders.py`; splitting was required to preserve behavioral depth and honest measurement. This row owns the remaining 14 modules in CSV order:

1. `testorchestrator/tm/document_exports.py`
2. `testorchestrator/tm/document_jobs.py`
3. `testorchestrator/tm/document_models.py`
4. `testorchestrator/tm/document_routes.py`
5. `testorchestrator/tm/import_routes.py`
6. `testorchestrator/tm/plan_copy.py`
7. `testorchestrator/tm/requirement_copy.py`
8. `testorchestrator/tm/xml_api_routes.py`
9. `testorchestrator/tm/xml_export.py`
10. `testorchestrator/tm/xml_format.py`
11. `testorchestrator/tm/xml_import.py`
12. `testorchestrator/tm/xml_mapping.py`
13. `testorchestrator/tm/xml_routes.py`
14. `testorchestrator/tm/xml_sessions.py`

Implement the next coherent chunk in this CSV order, starting with `document_exports.py`, and split again if needed rather than lowering behavioral quality. Route rows classified `unit + pytest-bdd` require browser-free Flask-client pytest-bdd journeys; permission/visibility negatives remain mandatory. Measure every named target function with branch coverage and do not claim whole-area completion until every remaining row is at least 85% combined line/branch coverage or explicitly justified.

Implementation narrowing decision: this row completes only `testorchestrator/tm/document_exports.py`, the next coherent CSV-order generated-document output-format slice. The remaining 13 document job/model/route, CSV import, plan-copy, requirement-copy and XML modules are explicitly queued as T149K5; no whole-area completion is claimed.

Implementation evidence ready for external verification: `tests/test_tm_document_exports_coverage.py` adds 15 behavior-first tests covering explicit HTML multi-value and plain-mapping option normalization, absent-checkbox behavior, defaults when no option payload is present, document-language fallback, spreadsheet formula-prefix neutralization and control-character stripping, numeric-cell preservation in Excel export tables, section-based workbook generation with Markdown rendered as plain text, branding/generated metadata and print header/footer propagation, freeze/filter behavior, explicit openpyxl/fpdf dependency failure messages, deterministic PDF text fitting for empty/fitting/truncated/impossible strings, real-font PDF generation for a wide table-of-contents document, propagation of packaged-font validation failures and wrapping of unexpected font-loading errors. The tests inspect real XLSX workbooks and real PDF bytes. No product code, schema migration, route behavior or permission surface changed; the CSV item is unit-classified and non-interactive, so no pytest-bdd journey is claimed.

Focused memory-capped evidence: py_compile and pyflakes passed; the uninstrumented focused file passed 15 tests in 0.61s; the instrumented focused file passed 15 tests in 1.39s; existing instrumented `tests/test_tm_documents.py` passed 8 tests in 13.53s. `.devin/verification/t149k4-document-exports-coverage/target-summary.csv` reports all six row-named `testorchestrator/tm/document_exports.py` targets at 100% combined line/branch coverage, with the focused module at 95.19% combined coverage in the combined focused measurement. This focused measurement is not a refreshed full-suite baseline. External heavyweight verification has not run in this phase.

Finalize outcome 2027-01-02: external heavyweight verification PASSED at 2027-01-02T15:17:41+01:00. The passing gate compiled the 14 changed Python files, parsed every Jinja template, applied the fresh-SQLite alembic migration chain, completed the memory-capped regression core with 2,021 passed, 7 skipped and 350 warnings in 1,367.61 seconds, and scanned 571 files with memory-capped SonarLint producing 0 file errors and 0 diagnostics; the Sonar gate scope was 14 changed Python files.

Finalize review confirmed that this row intentionally completes only the generated-document output-format slice `testorchestrator/tm/document_exports.py`, while document jobs/models/routes, CSV import, plan/requirement copying and the XML surface remain honestly queued as T149K5. The implementation satisfies the row-specific behavior-first coverage requirement by inspecting real XLSX workbooks and real PDF bytes; the slice is unit-classified and non-interactive, so no pytest-bdd journey is claimed. Every named target is measured at 100% combined line/branch coverage. No implementation gap or product-code correction was found, so heavyweight verification was not rerun. CHANGELOG.md, the coverage plan, the implementation tracker, this task detail and WORKLOG were updated. Caveats remain Linux-hosted unit/document-artifact evidence rather than browser pixel comparison, a live worker deployment or packaged-install rehearsal; fresh-chain migration evidence used SQLite rather than live PostgreSQL; focused measurement is not a refreshed full-suite baseline; dependency-import failures use narrowly scoped import hooks while successful XLSX/PDF generation uses the real installed openpyxl, fpdf2 and packaged-font validation path; and no whole copy/exchange/document-area completion is claimed.

### T149K5

Continuation of T149K4. T149K4 completed only `testorchestrator/tm/document_exports.py`; splitting was required to preserve behavioral depth and honest measurement. This row owns the remaining 13 modules in CSV order:

1. `testorchestrator/tm/document_jobs.py`
2. `testorchestrator/tm/document_models.py`
3. `testorchestrator/tm/document_routes.py`
4. `testorchestrator/tm/import_routes.py`
5. `testorchestrator/tm/plan_copy.py`
6. `testorchestrator/tm/requirement_copy.py`
7. `testorchestrator/tm/xml_api_routes.py`
8. `testorchestrator/tm/xml_export.py`
9. `testorchestrator/tm/xml_format.py`
10. `testorchestrator/tm/xml_import.py`
11. `testorchestrator/tm/xml_mapping.py`
12. `testorchestrator/tm/xml_routes.py`
13. `testorchestrator/tm/xml_sessions.py`

Implement the next coherent chunk in this CSV order, starting with `document_jobs.py`, and split again if needed rather than lowering behavioral quality. Route rows classified `unit + pytest-bdd` require browser-free Flask-client pytest-bdd journeys; permission/visibility negatives remain mandatory. Measure every named target function with branch coverage and do not claim whole-area completion until every remaining row is at least 85% combined line/branch coverage or explicitly justified.

Implementation narrowing decision: this row completes only `testorchestrator/tm/document_jobs.py` and `testorchestrator/tm/document_models.py`, the next coherent CSV-order generated-document job/metadata slice. The remaining 11 document route, CSV import, plan-copy, requirement-copy and XML modules are explicitly queued as T149K6; no whole-area completion is claimed.

Implementation evidence ready for external verification: `tests/test_tm_document_jobs_coverage.py` adds 10 behavior-first tests covering malformed and wrong-shape generated-document payload refusal, background-threshold defaults/invalid fallback/minimum clamping, local-only generated-document path resolution with portable separator normalization and root-escape refusal, durable payload user/project existence plus private-project visibility revalidation, requirement-specification content rebuilding with preserved timezone, missing/foreign requirement-specification and unknown-kind refusal, worker claim-race loss, failed rebuild terminal state with operational-log evidence and partial-byte cleanup, configured-storage outage recording and terminal failure, successful worker rebuild of a requirement-specification HTML artifact with real byte reading, and tolerance of stream-close failure. No product code, schema migration, route behavior or permission surface changed; both CSV items are unit-classified and non-interactive, so no pytest-bdd journey is claimed.

Focused memory-capped evidence: py_compile and pyflakes passed; the uninstrumented focused file passed 10 tests in 8.83s; the instrumented focused file passed 10 tests in 10.81s; existing instrumented `tests/test_tm_documents.py` passed 8 tests in 12.38s. `.devin/verification/t149k5-document-jobs-coverage/target-summary.csv` reports all seven row-named `testorchestrator/tm/document_jobs.py` and `testorchestrator/tm/document_models.py` targets at least 93.02% combined line/branch coverage, six at 100%; `_process_document_candidate` is 93.02% with only the defensive cleanup-exception/disappearing-row path unexecuted. In the combined focused measurement `document_jobs.py` is 91.54% and `document_models.py` is 100% combined line/branch coverage. This focused measurement is not a refreshed full-suite baseline. External heavyweight verification has not run in this phase.

Finalize outcome 2027-01-02: external heavyweight verification PASSED at 2027-01-02T16:09:49+01:00. The passing gate compiled 16 changed Python files, parsed every Jinja template, applied the fresh-SQLite alembic migration chain, completed the memory-capped regression core with 2,031 passed, 7 skipped and 350 warnings in 1,342.70 seconds, and scanned 572 files with memory-capped SonarLint producing 0 file errors and 0 diagnostics; the Sonar gate scope was 16 changed Python files.

Finalize review confirmed that this row intentionally completes only the generated-document job/metadata slice `testorchestrator/tm/document_jobs.py` and `testorchestrator/tm/document_models.py`, while document routes, CSV import, plan/requirement copying and the XML surface remain honestly queued as T149K6. The implementation satisfies the row-specific behavior-first coverage requirement: both CSV items are unit-classified and non-interactive, so no pytest-bdd journey is claimed, and every named target measures at least 93.02% combined line/branch coverage with six of seven at 100%. No implementation gap or product-code correction was found, so heavyweight verification was not rerun. CHANGELOG.md, the coverage plan, the implementation tracker, this task detail and WORKLOG were updated. Caveats remain Linux-hosted unit/database evidence rather than a live worker deployment, browser pixel comparison or packaged-install rehearsal; fresh-chain migration evidence used SQLite rather than live PostgreSQL; focused measurement is not a refreshed full-suite baseline; SQLAlchemy cache-key priming only avoids the host compiled-Cython tracer incompatibility while using the real installed SQLAlchemy build; and no whole copy/exchange/document-area completion is claimed.

### T149K6

Continuation of T149K5. T149K5 completed only `testorchestrator/tm/document_jobs.py` and `testorchestrator/tm/document_models.py`; splitting was required to preserve behavioral depth and honest measurement. This row owns the remaining 11 modules in CSV order:

1. `testorchestrator/tm/document_routes.py`
2. `testorchestrator/tm/import_routes.py`
3. `testorchestrator/tm/plan_copy.py`
4. `testorchestrator/tm/requirement_copy.py`
5. `testorchestrator/tm/xml_api_routes.py`
6. `testorchestrator/tm/xml_export.py`
7. `testorchestrator/tm/xml_format.py`
8. `testorchestrator/tm/xml_import.py`
9. `testorchestrator/tm/xml_mapping.py`
10. `testorchestrator/tm/xml_routes.py`
11. `testorchestrator/tm/xml_sessions.py`

Implement the next coherent chunk in this CSV order, starting with `document_routes.py`, and split again if needed rather than lowering behavioral quality. Route rows classified `unit + pytest-bdd` require browser-free Flask-client pytest-bdd journeys; permission/visibility negatives remain mandatory. Measure every named target function with branch coverage and do not claim whole-area completion until every remaining row is at least 85% combined line/branch coverage or explicitly justified.


Implementation narrowing decision: this row completes only `testorchestrator/tm/document_routes.py`, the next coherent CSV-order interactive generated-document route slice. The remaining 10 CSV import, plan-copy, requirement-copy and XML modules are explicitly queued as T149K7; no whole-area completion is claimed.

Implementation evidence ready for external verification: `tests/test_tm_document_routes_coverage.py` adds 8 behavior-first tests using real Flask requests, database rows, users, memberships, restricted plans, audit rows and locally stored generated-document bytes. Coverage includes administrator document-setting rendering, invalid background-threshold refusal, mandatory audit-reason enforcement, bounded branding persistence with structured change audit, non-administrator refusal, specification-document form rendering, GET export refusal, invalid format and foreign-suite refusal, selected-suite HTML delivery with safe attachment headers and excluded-suite omission, generated-document list/detail filtering for ordinary, visible-plan, hidden-plan, missing-plan and foreign rows, private-project non-member 404s, incomplete or missing-byte download refusal, configured-storage outage 503 and operational-log evidence, one-shot delete-failure delivery with cleanup retry metadata, and retained repeated downloads. `tests/bdd/test_bdd_tm_document_routes.py` plus `tests/bdd/features/tm_document_routes.feature` adds exactly two browser-free Flask-client journeys: a Test Manager generates a selected-suite HTML specification document and receives only the selected case with safe download headers, and a plan-restricted member sees only the visible generated document while direct access to the hidden document answers 404. `tests/tm_document_route_helpers.py` shares deterministic real-database setup. No product code, schema migration, route behavior or permission surface changed.

Focused memory-capped evidence: py_compile and pyflakes passed; the uninstrumented unit file passed 8 tests in 6.57s; the uninstrumented pytest-bdd file passed exactly its 2 scenario tests in 2.73s; the instrumented unit file passed 8 tests in 10.38s; the instrumented pytest-bdd file passed 2 tests in 3.44s; existing instrumented `tests/test_tm_documents.py` passed 8 tests in 12.53s; `tests/test_tm_changelog.py` passed 4 tests in 0.17s. `.devin/verification/t149k6-document-routes-coverage/target-summary.csv` reports all seven row-named `testorchestrator/tm/document_routes.py` targets at 100% combined line/branch coverage, with the focused module at 100% statements and branches in the combined measurement. Measurement primes representative SQLAlchemy cache-key generation before tracing only to avoid the host compiled-Cython lazy-generation tracer incompatibility while using the real installed SQLAlchemy build. This focused measurement is not a refreshed full-suite baseline. External heavyweight verification has not run in this phase.

Finalize outcome 2027-01-02: external heavyweight verification PASSED at 2027-01-02T17:10:13+01:00. The passing gate compiled 20 changed Python files, parsed every Jinja template, applied the fresh-SQLite alembic migration chain, completed the memory-capped regression core with 2,041 passed, 7 skipped and 350 warnings in 1,368.43 seconds, and scanned 575 files with memory-capped SonarLint producing 0 file errors and 0 diagnostics; the Sonar gate scope was 20 changed Python files.

Finalize review confirmed that this row intentionally completes only the interactive generated-document route slice `testorchestrator/tm/document_routes.py`, while CSV import, plan/requirement copying and the XML surface remain honestly queued as T149K7. The implementation satisfies the row-specific route classification with 8 behavior-first unit tests and exactly 2 browser-free Flask-client pytest-bdd journeys, including mandatory permission/visibility negatives; all seven named targets measure 100% combined line/branch coverage and the focused module measures 100%. No implementation gap or product-code correction was found, so heavyweight verification was not rerun. CHANGELOG.md, the coverage plan, the implementation tracker, this task detail and WORKLOG were updated. Caveats remain Linux-hosted unit/database and browser-free Flask-client evidence rather than browser pixel comparison, live worker or packaged-install rehearsal; fresh-chain migration evidence used SQLite rather than live PostgreSQL; focused measurement is not a refreshed full-suite baseline; SQLAlchemy cache-key priming only avoids the host compiled-Cython tracer incompatibility while using the real installed SQLAlchemy build; and no whole copy/exchange/document-area completion is claimed.

### T149K7

Continuation of T149K6. T149K6 completed only the coherent interactive generated-document route slice `testorchestrator/tm/document_routes.py`; splitting was required to preserve behavioral depth and honest measurement. This row owns the remaining 10 modules in CSV order:

1. `testorchestrator/tm/import_routes.py`
2. `testorchestrator/tm/plan_copy.py`
3. `testorchestrator/tm/requirement_copy.py`
4. `testorchestrator/tm/xml_api_routes.py`
5. `testorchestrator/tm/xml_export.py`
6. `testorchestrator/tm/xml_format.py`
7. `testorchestrator/tm/xml_import.py`
8. `testorchestrator/tm/xml_mapping.py`
9. `testorchestrator/tm/xml_routes.py`
10. `testorchestrator/tm/xml_sessions.py`

Implement the next coherent chunk in this CSV order, starting with `import_routes.py`, and split again if needed rather than lowering behavioral quality. Route rows classified `unit + pytest-bdd` require browser-free Flask-client pytest-bdd journeys; permission/visibility negatives remain mandatory. Measure every named target function with branch coverage and do not claim whole-area completion until every remaining row is at least 85% combined line/branch coverage or explicitly justified.

Implementation narrowing decision: this row completed only `testorchestrator/tm/import_routes.py`, the next coherent CSV-order interactive import/export route slice. The remaining 9 plan-copy, requirement-copy and XML modules are explicitly queued as T149K8; no whole-area completion is claimed.

Implementation ready for verification: `tests/test_tm_import_routes_coverage.py` adds 23 behavior-first tests covering CSV formula-cell neutralization and keyword escaping; suite/step/relation/signature export serialization; safe download names; duplicate create/update/skip planning; atomic case creation and update with generated identifiers, immutable version history, keyword inheritance/replacement, minute parsing fallback, second-pass relation mapping and rollback without partial rows; malformed CSV/confirm payloads, missing uploads, unsupported formats, read-only projects, fixed-permission 403s and private-project non-member 404s; extension import normalization, structured list conversion, parser result validation and fault isolation; and extension export stream validation, size/type refusal, safe filenames and failure redirects. `tests/bdd/test_bdd_tm_import_routes.py` plus `tests/bdd/features/tm_import_routes.feature` adds exactly two browser-free Flask-client journeys: a Test Manager previews, confirms and exports two related CSV cases with audit evidence, and a Tester receives 403 in a member project while a private non-member project answers 404 for both exchange routes. `tests/tm_import_route_helpers.py` shares deterministic real-database setup.

The behavior-first pass exposed and fixed one real security/audit defect in `testorchestrator/tm/import_routes.py`: case export now enforces the fixed `import_export` capability instead of only project visibility, and successful CSV or extension case exports write `tm.spec.exported` audit evidence with the format and suite scope. No schema migration or permission-matrix change was made.

Focused implementation evidence: `py_compile` passed for the changed product, test, helper, pytest-bdd and measurement files; `pyflakes` passed for the new test/helper/pytest-bdd files (the product module retains its pre-existing deliberately ignored pre-existing `_editable` import). The uninstrumented memory-capped unit file passed 23 tests in 16.57 seconds and the uninstrumented memory-capped pytest-bdd file passed exactly its 2 scenario tests in 2.45 seconds. Sequential memory-capped instrumented measurements passed the new unit file with 23 tests in 27.88 seconds, the pytest-bdd file with 2 tests in 4.27 seconds, existing `tests/test_tm_import.py` with 6 tests in 10.30 seconds and existing `tests/test_tm_repository_links.py` with 13 tests in 16.58 seconds. Additional memory-capped regression feedback passed `tests/test_tm_extensions.py` with 18 tests in 15.63 seconds, `tests/test_tm_keywords.py` with 16 tests in 17.54 seconds, `tests/test_tm_case_relations.py` with 15 tests in 12.52 seconds and `tests/test_tm_delta_case_additions.py` with 5 tests in 5.46 seconds. `.devin/verification/t149k7-import-routes-coverage/target-summary.csv` reports all 19 row-named `testorchestrator/tm/import_routes.py` targets at 100% combined line/branch coverage, with the focused module at 99.83% combined coverage; the only unexecuted branch is the defensive missing-relation-endpoint branch in `_case_relations_export`. Measurement primes representative SQLAlchemy cache-key generation before tracing only to avoid the host compiled-Cython tracer incompatibility while using the real installed SQLAlchemy build. This focused measurement is not a refreshed full-suite baseline. External heavyweight verification has not run in this phase.

Additional focused feedback: `tests/test_tm_changelog.py` passed 4 tests in 0.18 seconds after the changelog update.

Finalize outcome 2027-01-02: external heavyweight verification PASSED at 2027-01-02T19:36:35+01:00. The passing gate compiled 23 changed Python files, parsed every Jinja template, applied the fresh-SQLite alembic migration chain, completed the memory-capped regression core with 2,066 passed, 7 skipped and 350 warnings in 1,468.46 seconds, and scanned 578 files with memory-capped SonarLint producing 0 file errors and 0 diagnostics; the Sonar gate scope was 23 changed Python files.

Finalize review confirmed that this row intentionally completes only the interactive CSV import/export route slice `testorchestrator/tm/import_routes.py`, while plan/requirement copying and the XML surface remain honestly queued as T149K8. The implementation satisfies the row-specific route classification with 23 behavior-first unit tests and exactly 2 browser-free Flask-client pytest-bdd journeys, including mandatory permission and private-project visibility negatives; all 19 named targets measure 100% combined line/branch coverage and the focused module measures 99.83%. The exposed export security/audit defect is corrected: export now enforces the fixed `import_export` capability and successful CSV or extension exports write `tm.spec.exported` audit evidence. No additional implementation gap or product-code correction was found, so heavyweight verification was not rerun. CHANGELOG.md already contained the concise release-note entry, and the coverage plan, implementation tracker, this task detail and WORKLOG were updated. Caveats remain Linux-hosted unit/database and browser-free Flask-client evidence rather than browser pixel comparison, live worker or packaged-install rehearsal; fresh-chain migration evidence used SQLite rather than live PostgreSQL; focused measurement is not a refreshed full-suite baseline; SQLAlchemy cache-key priming only avoids the host compiled-Cython tracer incompatibility while using the real installed SQLAlchemy build; and no whole copy/exchange/XML-area completion is claimed.

### T149K8

Continuation of T149K7. T149K7 completed only the coherent CSV-order interactive import/export route slice `testorchestrator/tm/import_routes.py`; splitting remains necessary to preserve behavioral depth and honest measurement. This row owns the remaining 9 modules in CSV order:

1. `testorchestrator/tm/plan_copy.py`
2. `testorchestrator/tm/requirement_copy.py`
3. `testorchestrator/tm/xml_api_routes.py`
4. `testorchestrator/tm/xml_export.py`
5. `testorchestrator/tm/xml_format.py`
6. `testorchestrator/tm/xml_import.py`
7. `testorchestrator/tm/xml_mapping.py`
8. `testorchestrator/tm/xml_routes.py`
9. `testorchestrator/tm/xml_sessions.py`

Implement the next coherent chunk in this CSV order, starting with `plan_copy.py`, and split again if needed rather than lowering behavioral quality. Route rows classified `unit + pytest-bdd` require browser-free Flask-client pytest-bdd journeys; permission/visibility negatives remain mandatory. Measure every named target function with branch coverage and do not claim whole-area completion until every remaining row is at least 85% combined line/branch coverage or explicitly justified.
