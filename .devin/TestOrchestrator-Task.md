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
| T14 | Delta D19 attachment storage destinations (local default + S3-compatible, STO-02.., migration job with checksums, health panel) | pending | 0 | Depends on T04 |
| T15 | Main spec §7.17 REST API (API-02 tokens, CRUD for core objects, dry-run copy per CPY-13) | pending | 0 | |
| T16 | Main spec §7.13 issue tracker integration (link/create on failed/blocked results, REP-37) | pending | 0 | |
| T17 | Delta D20 phase 1: UIX-23 template lint acceptance tests (no missing CSS classes, no inline handlers) + fix violations | pending | 0 | Add lint early so violations cannot accumulate |
| T18 | Delta D20 phase 2: unified project header/tab bar across all project pages, keyboard-operable execution screen (UIX-10, EXE-10) | pending | 0 | |
| T19 | Delta D20 phase 3: two-pane specification tree with counts, copy wizard UI, project dashboard with milestone chips (MIL-06) | pending | 0 | |
| T20 | SRC-03 completion: custom-field-value and origin-reference search criteria, saved filters storing all criteria, CF-07 filters in tree/plans/reports | pending | 0 | |
| T21 | REP-41 home page widgets + REP-36 charts using existing chart assets | pending | 0 | |
| T22 | Final delta acceptance pass: verify §6.2 acceptance criteria 1-31, fix gaps, update manuals + changelog for 2.9.0 | pending | 0 | Release gate |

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
