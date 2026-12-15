# Delta 1 implementation tracker

Source: `docs/tm/TestManagement_Specification_Delta_1.md` (2026-12-15).
Every item Must for the first release. Status legend: ☐ open ◐ partial ☑ done.

| # | Item | Scope sizing | Status | Notes |
|---|---|---|---|---|
| D1 | Copy between projects (CPY-01..87: wizard, preview, origin refs, dependency matching, atomicity, copy reports, background jobs, audit) | XL — largest single feature | ◐ | phases 1-2 implemented: mandatory dry-run wizard, origin refs, conflict/already-copied handling, atomic suite/case copying within and across projects, target-create enforcement, pull entries with specification/requirement source-tree filters, keyword/custom-field/attachment/user dependency matching, requirement specification/group/requirement copies with versions/order/owner mapping/keywords, typed relations and copy-covering-cases coverage re-creation, stored reports/CSV/audit. External verification passed on the implementation tree: py_compile, Jinja parse, fresh-database migration chain and 201 TM regression tests; finalize-only browser/provenance completion then passed py_compile, Jinja parse, 13 focused cross-project copy tests and 15 requirement regression tests. Plan-copy modes a/b/c, plan platform/milestone/build handling, enhanced copy history and background execution/cancellation remain T09 |
| D2 | Milestones on plans (MIL states reached/on-track/at-risk/missed) | M | ☑ | CRUD+audit, build-selected completion, plan-report/detail/overview/dashboard display, copy support; external verification passed: fresh migration chain + 139 TM regression tests |
| D3 | Priority = importance × urgency, project option | M | ☑ | calc+display+bulk; report grouping/filter pending |
| D4 | Project options (per-project feature switches) | M | ☑ | core done; hide-in-reports coverage partial |
| D5 | Plan-level access + "assigned entries only" visibility | M | ☑ | ACC-30..33 done; ACC-32 execute filter untested |
| D6 | Test environment inventory | M | ☑ | CRUD/sorting/audit + option gate; execution run-on references, delete-blocking/deactivation, history display and report filter/group; external verification passed: fresh migration chain + 146 TM regression tests |
| D7 | Custom field enhancements (validation, visibility flags) | S | ☑ | validation+visibility+exec editing; CF-07 filter usage pending |
| D8 | Requirement specifications, status rules, relations (REQ-11/12) | L | ☑ | specifications/groups/requirements hierarchy + migration backfill, stats/printable HTML document, not-testable exclusion, typed relations, revisioned coverage links and outdated-revision reporting implemented; external verification passed: fresh migration chain + 156 TM regression tests. Caveats: D12 output formats are later; specification FK columns stay nullable for additive-upgrade compatibility |
| D9 | Case additions (postconditions, suite details+attachments, search criteria) | S | ◐ | ATT-01 suite attachments done with the attachments baseline; SRC-03 CF-value + origin filters pending |
| D10 | Execution view additions (filters, counters, latest, printing) | M | ☑ | suite-tree counters, icon+text status chips, full execution filters incl. assignee/unassigned/keyword/priority/platform/inventory/identifier, distinct earlier-build latest results, print HTML + CSV list and single-case exports; focused execution-view tests pass |
| D11 | Reports additions | M | ☐ | |
| D12 | Document generation + output formats (header/footer, confidentiality) | L | ☐ | REP-20 formats Must |
| D13 | Builds active/inactive flag | S | ☑ | commit 23848ffd |
| D14 | Time summaries (estimated vs actual) | S | ☑ | commit 23848ffd — REP-39 |
| D15 | Rich text: Markdown with preview (decided) | M | ☑ | Markdown safe-subset renderer, authenticated server-side live preview, object-scoped attachment images, rich display in UI/print/document surfaces and storage canonicalisation implemented; external verification passed: py_compile, Jinja parse, fresh-database migration chain, and 179 TM regression tests (includes 7 focused rich-text tests). CSV interchange intentionally keeps portable Markdown source; D12 generated formats must reuse this renderer |
| D16 | Plan copy extended within project | M | ☐ | folds into D1 engine; phase-1 engine foundation exists but plan content modes remain T09 |
| D17 | Permission matrix/data model/settings/acceptance delta | — | ☐ | rows added per item |
| D19 | Attachment storage on existing destinations incl. S3, migration job, checksums, resumable (STO-*) | XL | ☐ | local §7.12 attachments baseline now exists; existing-destination selection/S3/migration job/retention integration still open |
| D20 | UI alignment with TO look & feel: two-pane spec tree, execution run panel, project headers/tabs, no missing classes, no inline handlers, keyboard flows, acceptance tests UIX-23/24 | XL | ☐ | includes automated template-lint acceptance |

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
