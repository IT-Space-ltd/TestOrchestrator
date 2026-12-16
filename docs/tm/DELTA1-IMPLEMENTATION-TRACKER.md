# Delta 1 implementation tracker

Source: `docs/tm/TestManagement_Specification_Delta_1.md` (2026-12-15).
Every item Must for the first release. Status legend: ☐ open ◐ partial ☑ done.

| # | Item | Scope sizing | Status | Notes |
|---|---|---|---|---|
| D1 | Copy between projects (CPY-01..87: wizard, preview, origin refs, dependency matching, atomicity, copy reports, background jobs, audit) | XL — largest single feature | ◐ | phases 1-3 implemented: mandatory dry-run wizard, origin refs, conflict/already-copied handling, atomic suite/case copying within and across projects, target-create enforcement, pull entries, dependency matching, requirement copies with relations/covering cases, stored reports/CSV/audit, plan copy modes a/b/c with pinned versions/platforms/milestones/build shells/assignments, project copy history, administrator copy settings, worker-backed jobs above threshold with visible progress and atomic cancellation. T09 external verification passed: py_compile, Jinja parse, fresh-database migration chain and 214 TM regression tests; finalize-only CPY-87 superseded-version completion plus copy-history/cancellation permission hardening then passed py_compile, Jinja parse, 15 focused plan-copy tests, 23 specification/cross-project copy regressions and 13 plan/assignment regressions. REST API dry-run copying remains T15 and automation-link bridging remains the later link integration slice |
| D2 | Milestones on plans (MIL states reached/on-track/at-risk/missed) | M | ☑ | CRUD+audit, build-selected completion, plan-report/detail/overview/dashboard display, copy support; external verification passed: fresh migration chain + 139 TM regression tests |
| D3 | Priority = importance × urgency, project option | M | ☑ | calc+display+bulk; report grouping/filter pending |
| D4 | Project options (per-project feature switches) | M | ☑ | core done; hide-in-reports coverage partial |
| D5 | Plan-level access + "assigned entries only" visibility | M | ☑ | ACC-30..33 done; ACC-32 execute filter untested |
| D6 | Test environment inventory | M | ☑ | CRUD/sorting/audit + option gate; execution run-on references, delete-blocking/deactivation, history display and report filter/group; external verification passed: fresh migration chain + 146 TM regression tests |
| D7 | Custom field enhancements (validation, visibility flags) | S | ☑ | validation+visibility+exec editing; CF-07 filter usage pending |
| D8 | Requirement specifications, status rules, relations (REQ-11/12) | L | ☑ | specifications/groups/requirements hierarchy + migration backfill, stats/printable HTML document, not-testable exclusion, typed relations, revisioned coverage links and outdated-revision reporting implemented; external verification passed: fresh migration chain + 156 TM regression tests. Caveats: D12 output formats are later; specification FK columns stay nullable for additive-upgrade compatibility |
| D9 | Case additions (postconditions, suite details+attachments, search criteria) | S | ◐ | ATT-01 suite attachments done with the attachments baseline; SRC-03 CF-value + origin filters pending |
| D10 | Execution view additions (filters, counters, latest, printing) | M | ☑ | suite-tree counters, icon+text status chips, full execution filters incl. assignee/unassigned/keyword/priority/platform/inventory/identifier, distinct earlier-build latest results, print HTML + CSV list and single-case exports; focused execution-view tests pass |
| D11 | Reports additions | M | ☑ | REP-30..35 implemented: top-level-suite/keyword/tester-owner/build metrics with latest-only counting disclosure, composable query metrics with keyword/owner/tester/suite/build/platform/priority/custom-field filters, audited project-scoped saved filter presets (migration f0a1b2c3d4e5), full cases×builds matrix with latest notes and issue-column structure, plus REP-38 milestone report coverage. External verification 2026-12-16 passed: py_compile, Jinja parse, fresh migration chain and 224 TM regression tests in 149.66s (226 warnings only), including 7 focused delta-report tests. Charts are T21, issue linking/REP-37 is T16, output formats are T11 |
| D12 | Document generation + output formats (header/footer, confidentiality) | L | ◐ | specification documents with suite selection/content options/TOC/en-de-hu headings, requirement-specification exports, all REP-20 formats (HTML, PDF print, CSV, XLSX, DOCX, mailable HTML), administrator branding/confidentiality settings and print markings, safe downloads, formula-injection guards, additive tm_generated_documents migration, worker-backed large POST generation with permission revalidation/module pause and retention handling implemented; legacy GET CSV remains synchronous for compatibility but is now audited. External verification 2026-12-16 passed before the finalize-only audit correction: py_compile, Jinja parse, fresh migration chain and 232 TM regression tests in 156.08s (242 warnings only); after the correction py_compile passed and tests/test_tm_documents.py passed 8 tests in 5.91s. Caveat: artifacts use the permission-checked local instance baseline; selection of existing storage destinations for retained generated documents remains D19/T14, so DOC-03 storage-destination integration is still open |
| D13 | Builds active/inactive flag | S | ☑ | commit 23848ffd |
| D14 | Time summaries (estimated vs actual) | S | ☑ | commit 23848ffd — REP-39 |
| D15 | Rich text: Markdown with preview (decided) | M | ☑ | Markdown safe-subset renderer, authenticated server-side live preview, object-scoped attachment images, rich display in UI/print/document surfaces and storage canonicalisation implemented; external verification passed: py_compile, Jinja parse, fresh-database migration chain, and 179 TM regression tests (includes 7 focused rich-text tests). CSV interchange intentionally keeps portable Markdown source; D12 generated formats must reuse this renderer |
| D16 | Plan copy extended within project | M | ☑ | implemented through the D1 plan-copy wizard: within-project copies offer the same content modes a/b/c, pinned-version handling, empty-shell builds, milestones, platforms and assignment options; results are never copied |
| D17 | Permission matrix/data model/settings/acceptance delta | — | ☐ | rows added per item |
| D19 | Attachment storage on existing destinations incl. S3, migration job, checksums, resumable (STO-*) | XL | ☐ | local §7.12 attachments baseline now exists; existing-destination selection/S3/migration job/retention integration still open |
| D20 | UI alignment with TO look & feel: two-pane spec tree, execution run panel, project headers/tabs, no missing classes, no inline handlers, keyboard flows, acceptance tests UIX-23/24 | XL | ☐ | includes automated template-lint acceptance |

## Main-spec cross-cutting implementation notes

These rows are not Delta-1 items, but they are tracked here because the
2.9.0 queue uses this file as the implementation-status reference.

| Slice | Status | Notes |
|---|---|---|
| Main spec §8 Link Bridge | ◐ | phase 1 implemented: reversible one-to-one project links in both directions with nullable active-key database backstops, typed build-release/plan/case-automation/suite-structure object links with LNK-14 project-pair validation and one-to-one structure-link enforcement, durable link settings with dual-side access checks, permission-aware TM/TO panels, live automation result display, unlinked-object inventories, detached history, manual health checks with broken/ignore/re-verify/unlink handling, audit/history/operational logging, additive migration `l3m4n5o6p7q8`. External verification 2026-12-16 passed before two finalize-only template corrections: py_compile, TM Jinja parse, fresh-database migration chain and 243 TM regression tests in 169.97s (256 warnings only); after the corrections TM+portal Jinja parse passed and tests/test_tm_link_bridge.py passed 11 tests in 7.31s. Result-projection links/intake, precedence application, REP-12/13 coverage/readiness and the scheduled/event-driven synchronization job remain phase 2 or later acceptance hardening; advanced automation creation/search/auto-match workflows are still outside this vertical slice |

## Sequencing rationale (proposed)

1. **Small, independent**: D13 build flag → D9 case postconditions/suite details → D14 time summaries → D7 CF enhancements.
2. **Foundations**: D4 project options (gates D3/D5) → D2 milestones → D3 priority → D5 plan access → D6 inventory.
3. **D1 copy engine** — after attachments exist (CPY-44) — largest single block.
4. **Attachments baseline** (main spec §7.12) must precede D19 and D1-complete.
5. **D8 requirement specifications** — model change, do before heavy copy work touches requirements.
6. **D10/D11/D12** reporting wave after execution data stabilises.
7. **D20 UI overhaul** continuous, with the template-lint acceptance tests (UIX-23) added early so violations cannot creep in.
8. **D19 storage** after attachments; migration job last.

Acceptance criteria §6.2 (31 items) are the release gate — including UI screenshot sets per role/theme and keyboard-operability checks.
