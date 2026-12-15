# Test Management Module — Specification Delta 1

| Item | Value |
|---|---|
| Document type | Delta to the Functional Specification (`TestManagement_Functional_Specification.md`) |
| Status | Draft for developer hand-over |
| Date | 2026-12-15 |
| Applies to | Functional Specification Draft 1.0 (all requirement IDs below refer to it) |
| Source of the delta | (a) new requirements from the product owner: copying between projects, attachment storage on the existing destinations; (b) a review of the specification against the functional scope of mature, widely used test management products; (c) a review of the user interface of the development branch `feature/2.9.0` of TestOrchestrator (commit 468dbf5, static review of templates, stylesheet and scripts) |

This document contains **only differences**. Everything not mentioned here stays as written in the main specification. Like the main specification, it describes behaviour and data only: no code and no dependency on any third-party product's internals.

---

## 1. How to Read This Document

### 1.1 Change types

| Type | Meaning |
|---|---|
| **NEW** | A requirement that does not exist in the main specification. New IDs are used. |
| **CHANGE** | Replaces the text of an existing requirement. The old ID is kept; the text below is the new text. |
| **CLARIFY** | Existing behaviour is kept, but the wording is made precise. |
| **REMOVE** | An existing statement is withdrawn. |

### 1.2 Priority

**Every requirement in this delta is Must.** All of them are part of the first release. The priority column is kept only for traceability and always reads Must.

### 1.3 Delta overview

| # | Delta | Type | Priority | Section |
|---|---|---|---|---|
| D1 | Copy between projects (suites, test cases, requirements, test plans, with or without contained test cases) | NEW | **Must** | 2 |
| D2 | Milestones on test plans | NEW | Must | 3.1 |
| D3 | Priority = importance × urgency, project option | NEW + CHANGE | Must | 3.2 |
| D4 | Project options (per-project feature switches) | NEW | Must | 3.3 |
| D5 | Plan-level access and "assigned entries only" visibility | NEW | Must | 3.4 |
| D6 | Test environment inventory | NEW | Must | 3.5 |
| D7 | Custom field enhancements (validation, visibility) | CHANGE | Must | 3.6 |
| D8 | Requirement specifications, status rules, relations | NEW + CHANGE | Must | 3.7 |
| D9 | Test case additions (postconditions, suite attachments, search criteria) | NEW + CHANGE | Must | 3.8 |
| D10 | Execution view additions (filters, counters, latest result, printing) | CHANGE | Must | 3.9 |
| D11 | Reports and metrics additions | NEW + CHANGE | Must | 3.10 |
| D12 | Document generation and report output formats | CHANGE | Must | 3.11 |
| D13 | Builds: active/inactive flag | CHANGE | Must | 3.12 |
| D14 | Time summaries (estimated vs. actual) | CHANGE | Must | 3.13 |
| D15 | Rich text editing decision | CLARIFY | Must | 3.14 |
| D16 | Test plan copy extended (within a project) | CHANGE | Must | 2.7 |
| D17 | Permission matrix, data model, settings, acceptance criteria | CHANGE | Must | 4 to 7 |
| D18 | Items reviewed and intentionally not changed | CLARIFY | — | 8 |
| D19 | Attachment storage on the existing storage destinations, including S3-compatible (administrator choice) | CHANGE | **Must** | 3.15 |
| D20 | User interface alignment with the current TestOrchestrator look and feel (review of branch 2.9.0 and required modifications) | CHANGE + NEW | **Must** | 3.16 |

---

## 2. D1 — Copying Between Projects

### 2.1 Purpose

Teams reuse test material: a regression suite for a second product, a requirement set for a new customer project, or a complete release test plan for the next release. Today the only workaround would be export followed by import (IMP-01 to IMP-07). This delta adds a direct, previewed, auditable **copy** function.

### 2.2 Scope

| Object | Copy supported | Notes |
|---|---|---|
| Test suite (with sub-suites and contained test cases) | Yes | Section 2.4 |
| Test case (single or several selected) | Yes | Section 2.4 |
| Requirement specification, requirement group, requirement (single or several) | Yes | Section 2.5 |
| Test plan | Yes, with or without the test cases it contains | Section 2.6 |
| Keywords, platforms, custom field definitions | Only as dependencies of the above | Section 2.3 |
| Whole project | Existing PRJ-08, now implemented on the same copy engine | Section 2.7 |
| Builds, executions, results | **Never copied between projects** (builds only as empty shells in a plan copy, see 2.6) | — |
| Move (delete at source) | **Not in this release** | Moving would break history of executed cases |

All copy operations also work **within the same project** (target project = source project).

### 2.3 Common rules (apply to every copy)

#### 2.3.1 Who and where

| ID | Requirement | Priority |
|---|---|---|
| CPY-01 | The user needs **read access** to the source project and **create rights for the object type in the target project**: specification and requirements — Test Designer or higher; test plans — Test Manager or higher. Rights follow Section 12 of the main specification. | Must |
| CPY-02 | The target project must be Active. Closed or Archived projects cannot be targets. | Must |
| CPY-03 | The source is never changed by a copy. | Must |
| CPY-04 | The user may copy to any project where the rights in CPY-01 hold. Project visibility (ACC-05) never allows copying *into* a project. | Must |

#### 2.3.2 Entry points

| ID | Requirement | Priority |
|---|---|---|
| CPY-10 | **Push:** a context action "Copy to…" on a selection in the specification tree (suites, cases), the requirement tree, and the test plan list. | Must |
| CPY-11 | **Pull:** in the target project, a function "Copy from another project…" opens a browser of a chosen source project's tree (filter by keyword, status, text) where the user ticks items and selects the target location. | Must |
| CPY-12 | Both entry points open the same **copy wizard** (2.3.3). | Must |
| CPY-13 | The same function is available through the REST API with a dry-run flag. | Must |

#### 2.3.3 Wizard and preview

| ID | Requirement | Priority |
|---|---|---|
| CPY-20 | Steps: (1) selection, (2) target project and target location, (3) options, (4) **preview**, (5) confirm, (6) result report. | Must |
| CPY-21 | The **preview is mandatory**. It is a dry run that shows: number of objects per type that will be created; name conflicts at the target; items that cannot be copied and why (see CPY-50); dependencies that will be created or dropped (keywords, custom fields, platforms, links); and items **already copied earlier** from the same source (see CPY-40). | Must |
| CPY-22 | The operation is **atomic**: either all selected objects are copied or nothing is, unless the user chooses "copy valid items, skip the rest" in the options. | Must |
| CPY-23 | Operations above a configurable size (default: 200 objects) run as a **background job** using the existing job facilities (INF-08), with visible progress; smaller ones run immediately. | Must |
| CPY-24 | A configurable upper limit per operation (default 10,000 objects) protects the system; exceeding it asks the user to split the selection. | Must |

#### 2.3.4 Identity, origin and versions

| ID | Requirement | Priority |
|---|---|---|
| CPY-30 | Every copied object receives a **new identifier** in the target project (ID-01). Source identifiers are never reused. | Must |
| CPY-31 | Every copied object stores an **origin reference**: source project code, source identifier, source version, date and the copying user. It is shown as read-only information ("Copied from SHOP-TC-0042, version 5, on 2026-12-15 by …") and is searchable. There is **no live synchronisation** with the original. Option "keep origin reference" (default on) can be turned off. | Must |
| CPY-32 | **Versions:** option (a) *latest version only* (default) — the copy starts as version 1 with a change note naming the origin; option (b) *full version history* — all versions are copied and keep their numbers. | Must |
| CPY-33 | **Status:** option (a) *reset to Draft* (default for copies to another project), (b) *keep status*. Copies within the same project default to *keep status*. | Must |
| CPY-34 | **Author and owner:** the copying user becomes owner; option "keep original author" preserves the author name as plain information. | Must |

#### 2.3.5 Dependencies

| ID | Requirement | Priority |
|---|---|---|
| CPY-40 | **Already copied detection:** if the target already holds objects whose origin reference points to the same source object, the preview lists them and offers per run: *reuse them* (default, no duplicate is created and links are mapped to the existing copy), *copy again as new*, or *skip*. | Must |
| CPY-41 | **Keywords:** matched by name in the target. Missing keywords are created (default) or dropped (option). | Must |
| CPY-42 | **Custom fields:** matched by name. A field not enabled in the target project is, by default, dropped with a note in the result report; a Test Manager may choose "enable these fields in the target project". Values that violate the target field's validation are dropped and reported. | Must |
| CPY-43 | **Platforms** (plan copies): matched by name; missing ones are created (default) or dropped (option). | Must |
| CPY-44 | **Attachments:** copied by default as independent files in the configured attachment storage destination (never shared references; see STO-11). Files not allowed by the target's attachment settings (type or size) are skipped and listed. Option "do not copy attachments". | Must |
| CPY-45 | **Name conflicts** at the target location: option *rename with suffix "(copy)"* (default), *skip*, or *allow duplicate names* (identifiers still differ). | Must |
| CPY-46 | **Links between copied objects** (test case to requirement, requirement to requirement, plan entry to case) are re-created among the objects of the **same operation**. Links to objects outside the operation are dropped and reported, unless the option "match by exact title in target" is chosen, in which case the system links to an unambiguous match and reports ambiguous or missing matches. | Must |
| CPY-47 | **Automation links** (links to Test Orchestrator objects) are **not copied** by default. They are copied only when the option "copy automation links" is set **and** both projects are linked to the same Test Orchestrator project. Otherwise they are dropped and listed. The "not automatable" flag and execution type are always copied. | Must |
| CPY-48 | **Users** (assignments, owners): mapped only if the user is a member of the target project; others are dropped and listed. | Must |

#### 2.3.6 Results, audit and report

| ID | Requirement | Priority |
|---|---|---|
| CPY-50 | **Items that cannot be copied** (for example, attachments over the target limit, invalid custom field values, users not in the target project) never block the copy by themselves. They are listed in the preview and in the result report with a reason. | Must |
| CPY-51 | A **copy report** is stored for each operation: source and target, options chosen, counts, a mapping table "source identifier → new identifier", and the list in CPY-50. It is shown after completion and kept in the project's activity history, downloadable as CSV. | Must |
| CPY-52 | Audit trail entries are written in **both** the source and target projects (who, when, what, counts). Failures and cancellations are logged in the operational log. | Must |
| CPY-53 | A running or queued copy job can be cancelled; a cancelled job leaves no partial result (atomic mode). | Must |
| CPY-54 | Copied objects appear immediately in the target tree and in search; counters on dashboards update after completion. | Must |

### 2.4 Copying suites and test cases

| ID | Requirement | Priority |
|---|---|---|
| CPY-60 | Selection may be one or more cases, one or more suites, or a mix. Copying a suite copies its sub-suites and all contained cases (optionally only those matching a keyword or status filter). | Must |
| CPY-61 | Target location: a suite in the target project, or the project root. Option "create a wrapper suite named after the source" (default off). | Must |
| CPY-62 | Copied: title, summary, preconditions, postconditions, steps with expected results, importance, execution type, estimated duration, keywords, custom field values, attachments, not-automatable flag, order. | Must |
| CPY-63 | **Requirement coverage links** are copied according to CPY-46. A combined function is offered in the requirement tree: "Copy requirements together with their covering test cases" (2.5). | Must |
| CPY-64 | Test case **review comments** are not copied. | Must |
| CPY-65 | Copying within the same project replaces the former simple duplicate function (SPEC-03 copy, SPEC-10 copy); same wizard, with the target location default being the same suite and the suffix rule of CPY-45. | Must |

### 2.5 Copying requirements

| ID | Requirement | Priority |
|---|---|---|
| CPY-70 | Selection may be one or more requirement specifications, groups or single requirements. Specifications and groups are copied with all their children. | Must |
| CPY-71 | Target location: a requirement specification or group in the target project, or the project root. | Must |
| CPY-72 | Copied: title, description, type, status, priority, owner (CPY-48), external reference, custom field values, keywords, attachments, order. Requirement type values are matched by name; unknown ones fall back to the target's default type. | Must |
| CPY-73 | **Relations** between requirements (3.7) are re-created among copied requirements; relations to other requirements are dropped and reported (CPY-46). | Must |
| CPY-74 | **Option "copy covering test cases too":** all test cases covering the selected requirements are copied into a chosen suite of the target project (or into a new suite named after the requirement specification), and the coverage links are re-created. Test cases already copied earlier are handled per CPY-40. | Must |
| CPY-75 | Requirement **coverage by execution result** is never copied; it is computed in the target project from its own executions. | Must |

### 2.6 Copying test plans

| ID | Requirement | Priority |
|---|---|---|
| CPY-80 | A test plan can be copied to another project or within the same project. The wizard asks the **content mode**: | Must |
| CPY-80a | **Plan only** — name, description, planned dates, owner, custom field values, platforms (CPY-43), milestones (3.1). The new plan has no test cases. | Must |
| CPY-80b | **Plan with its test cases** — in addition, every test case that is part of the plan is copied into the target project's specification according to 2.4, and the new plan references these copies. | Must |
| CPY-80c | **Plan, mapped to existing test cases** — no test cases are copied; entries are mapped to target cases that are copies of the same source cases (origin reference, CPY-40) or, as a fallback option, to cases with an identical title. Unmapped entries are dropped and listed. | Must |
| CPY-81 | For content mode b, the user chooses where the copied cases go: **(i) recreate the original suite hierarchy** beneath a chosen suite (default), or **(ii) place all cases flat** into one chosen suite. Only cases that are in the plan are copied (not the whole suites they came from). | Must |
| CPY-82 | **Case versions:** the plan pins specific case versions (VER-04). Copied cases start as version 1, or keep their version numbers with "full version history" (CPY-32). In both cases the new plan pins the **version that the source plan pinned**, not the latest version. | Must |
| CPY-83 | Plan options: copy **execution order** (default on), **urgency** (default on; see 3.2), **assignments** (default off; users per CPY-48), **builds as empty shells** (names, descriptions and dates; state set to Open; default off), **platforms** (default on), **milestones** (default on, dates optionally shifted by a number of days entered by the user). | Must |
| CPY-84 | **Results are never copied**: no executions, step results, attachments of executions, issue links or build comparisons. A copied plan starts with every entry "Not run". | Must |
| CPY-85 | The new plan gets status Draft, a new identifier, and an origin reference (CPY-31). | Must |
| CPY-86 | When the source plan contains automated or "Both" cases, their execution type is copied, automation links follow CPY-47, and nothing is started in Test Orchestrator. | Must |
| CPY-87 | Copying a plan whose cases include **obsolete** versions or cases is allowed; the preview flags them and the user may exclude them. | Must |

### 2.7 Relation to existing requirements (CHANGE)

| ID | Change |
|---|---|
| PRJ-08 | **CHANGE:** project copy is implemented on the copy engine of this section. Options: structure only; structure and requirements; structure, requirements and plans (with cases, as 2.6 content mode b). Copies are never linked to Test Orchestrator automatically (unchanged). |
| PLAN-05 | **CHANGE:** replaced by Section 2.6. Within one project, "copy plan" offers the same content modes and options. The earlier three variants map as: *cases only* = content mode b without builds; *cases and builds* = content mode b with builds as empty shells; *cases, builds and assignments* = content mode b with both options set. |
| SPEC-03 | **CHANGE:** "copy" refers to the wizard of 2.4 (also within a project). |
| IMP-03, IMP-07 | **CLARIFY:** import/export remains the way to exchange material between **installations** or with files; copying is the way between projects of the same installation. |

---

## 3. Gap-Analysis Deltas

### 3.1 D2 — Milestones on test plans (NEW)

| ID | Requirement | Priority |
|---|---|---|
| MIL-01 | A test plan can have zero or more **milestones**: name, target date, optional description. | Must |
| MIL-02 | Each milestone defines **goals as percentages**: of all plan entries that must be completed by the target date. With prioritization on (3.2) there is one goal per priority level (High, Medium, Low); with prioritization off there is a single overall goal. | Must |
| MIL-03 | Goal basis is selectable per milestone: *executed* (any result other than Not run) or *passed*. Default: executed. | Must |
| MIL-04 | The plan report shows each milestone's state: **Reached** (goals met), **On track** (target date in the future), **At risk** (the pace to date will not reach the goal; simple linear projection), **Missed** (date passed, goal not met), with the numbers behind it. | Must |
| MIL-05 | Milestones are copied with a plan (CPY-83), and can be created, edited and deleted by Test Manager and above. Creating, changing and deleting are audited. | Must |
| MIL-06 | Milestone status is shown on the project dashboard and the plan overview. | Must |

### 3.2 D3 — Priority from importance and urgency (NEW + CHANGE)

| ID | Requirement | Priority |
|---|---|---|
| PRI-01 | **NEW:** a project option "Prioritization" (see 3.3). When on, each plan entry has an **urgency** (Low, Medium, High) in addition to the case's **importance** (Low, Medium, High). | Must |
| PRI-02 | **NEW:** priority is **calculated**: importance weight (Low 1, Medium 2, High 3) multiplied by urgency weight (same weights). Result 1 to 9. Default classes: **High** = 6 to 9, **Medium** = 3 to 5, **Low** = 1 to 2. Class limits are administrator-configurable. | Must |
| PRI-03 | **NEW:** priority is shown in the plan, the execution view, and can be used as a filter, sort order and grouping in reports and milestone goals (MIL-02). | Must |
| PRI-04 | **CHANGE to PLAN-03:** "urgency" is no longer an unspecified attribute; it is defined here. Default urgency is Medium. Bulk setting of urgency per suite or selection is possible. | Must |
| PRI-05 | When Prioritization is off, importance remains on the case, urgency is hidden, and priority is not calculated. | Must |

### 3.3 D4 — Project options (NEW)

These are per-project switches inside the Test Management module. They are **not** modules and are separate from the two module switches. They only show or hide areas; no data is deleted when switching them off.

| ID | Requirement | Priority |
|---|---|---|
| OPT-01 | Each project has options, set at creation and changeable by the project owner or Test Manager: **Requirements**, **Prioritization**, **Automation support** (execution type "Automated/Both", automation links and the Orchestrator link section, shown only if the Orchestrator module is on), **Platforms**, **Custom fields**, **Assignments**, **Issue tracker**, **Inventory** (3.5). | Must |
| OPT-02 | Defaults for new projects are set by the administrator. Default: Requirements on, Prioritization off, Automation support off, Platforms off, Custom fields off, Assignments on, Issue tracker off, Inventory off. | Must |
| OPT-03 | Turning an option off hides its fields, columns, filters, reports and navigation entries in that project. Turning it on again restores everything (OFF-03 applies analogously). | Must |
| OPT-04 | Copying objects between projects with different options follows CPY-42/CPY-47: data of an option that is off in the target is dropped and reported, unless the user enables it (Test Manager only). | Must |
| OPT-05 | **CLARIFY:** this reinstates the former per-project feature hiding (previous SET-11), now explicitly as project options. | Must |

### 3.4 D5 — Plan-level access and visibility (NEW)

| ID | Requirement | Priority |
|---|---|---|
| ACC-30 | A project member's access can be **restricted to selected test plans** ("Plan access: all plans (default) or selected plans"). Plans not selected are invisible to that member (lists, search, reports, API). | Must |
| ACC-31 | A project member's role can be **overridden for one plan** (for example: Viewer in the project, Tester in plan X). The effective role in a plan is the plan override if present, else the project role. | Must |
| ACC-32 | A project option **"Testers see only executions assigned to them"** (default off). When on, users with role Tester see only plan entries assigned to them; Test Manager, Test Designer and Viewer are unaffected. | Must |
| ACC-33 | Plan access and plan role overrides are managed by the project owner or Test Manager, are audited, and are copied with a plan **only** if the user is a member of the target project (CPY-48). | Must |
| ACC-34 | **Open question for product owner:** whether a seniority role between Tester and Test Manager (a tester who can also edit specification) is wanted; today this is achieved by combining the Test Designer role with execution rights, which is not possible in the fixed matrix. See Section 7. | — |

### 3.5 D6 — Test environment inventory (NEW)

| ID | Requirement | Priority |
|---|---|---|
| INV-01 | When project option "Inventory" is on, the project has a list of **test environment items** (for example hosts or devices) with: name (unique within project, required), address, purpose, hardware description, notes (up to 2,000 characters), owner (user). | Must |
| INV-02 | Items can be created, edited, deleted and sorted by Test Manager and above; all members with access can browse. | Must |
| INV-03 | An execution can optionally reference one inventory item ("run on"). The reference appears in reports (filter and group by item). Deleting an item that is referenced is blocked; it can be deactivated instead. | Must |
| INV-04 | Inventory items are not copied between projects. | Must |

### 3.6 D7 — Custom field enhancements (CHANGE to CF-01 to CF-03)

| ID | Requirement | Priority |
|---|---|---|
| CF-01 | **CHANGE:** each custom field additionally defines: **possible values** (for list types), **default value**, **validation** (optional pattern, minimum and maximum length for text types, minimum and maximum for numbers and dates), and **visibility flags**: *show in specification*, *show in execution*, *editable during execution*. | Must |
| CF-02 | **CHANGE:** add type **"text area"** (multi-line, up to a configurable limit, default 4,000 characters). Single-line text is limited to 255 characters; the limits are enforced in forms, import and the API. | Must |
| CF-03 | **CHANGE:** applicable objects remain test suite, test case, requirement, test plan, build and execution. "Editable during execution" applies to execution fields only. | Must |
| CF-07 | **NEW:** custom field values can be used as filters in the specification tree, search, plan building and reports. | Must |
| CF-08 | **CLARIFY:** estimated duration and actual duration are **built-in attributes** (case and execution), not custom fields, so they work without any custom field set up (see 3.13). | Must |

### 3.7 D8 — Requirement specifications, status rules, relations

| ID | Requirement | Priority |
|---|---|---|
| REQ-01 | **CHANGE:** the requirement tree has three levels of concepts: **requirement specification** (a document-like container with title, scope description, type, and status), optional **groups** within it, and **requirements**. Requirements always belong to a specification (a default specification is created automatically if a project does not need several). | Must |
| REQ-09 | **NEW:** each requirement specification offers **statistics** (counts by status, coverage, covered by executed/passed) and a **printable document** (HTML, and the formats of 3.11). | Must |
| REQ-10 | **CLARIFY to REQ-02:** requirement statuses include **Valid** and **Not testable**. Requirements with status Not testable are **excluded from coverage and from all metrics** (REQ-05, REP-06, REP-07), but remain visible and listed in a separate "not testable" count. | Must |
| REQ-11 | **NEW:** requirement **relations** between requirements of the same project: parent/child, depends on, blocks, related, duplicate. Relations are shown on both sides, listed in the specification document, and can be added or removed by Test Designer and above. | Must |
| REQ-12 | **NEW:** requirement **revisions**: each edit of an approved or used requirement creates a new revision (aligned with VER-01 to VER-03), with a change note and comparison. Test case coverage links record which revision was covered when the link was made, and the coverage report flags links to outdated revisions ("covered at revision 2, current revision 4"). | Must |
| IMP-02 | **CHANGE:** requirement CSV import offers a **conflict policy**: *update existing* (match by identifier or exact title), *create duplicate*, or *skip*; a preview shows the outcome per row (existing rule IMP-02 preview is kept). | Must |

### 3.8 D9 — Test case additions

| ID | Requirement | Priority |
|---|---|---|
| SPEC-40 | **NEW:** test cases have an additional field **Postconditions / cleanup** (rich text) next to Preconditions. It appears in the case form, the execution screen, exports, the specification document and copies. | Must |
| ATT-01 | **CHANGE:** attachments can also be added to **test suites** (in addition to cases, steps, requirements, plans, builds and executions). | Must |
| SPEC-41 | **NEW:** test suites have a **details** field (rich text) in addition to the description; it is included in the specification document. | Must |
| SRC-03 | **CHANGE:** the case search offers these criteria, combinable: identifier, version number, text in title, summary, preconditions, postconditions or steps, keyword (any / all), requirement identifier, status, importance, execution type, owner, custom field value, origin reference (CPY-31). Saved filters (existing) can store these criteria. | Must |
| SPEC-42 | **CLARIFY to SPEC-30:** a case set to Obsolete keeps all its history; Obsolete cases cannot be added to new plans but remain in existing plans and in reports. | Must |

### 3.9 D10 — Execution view additions (CHANGE to EXE-01)

| ID | Requirement | Priority |
|---|---|---|
| EXE-01 | **CHANGE:** the execution view filters additionally support: assignee including **"unassigned"**, keyword, latest result, priority (3.2), platform, inventory item (3.5), and **search by identifier**. | Must |
| EXE-30 | **NEW:** the case tree is **colour-coded and icon-coded** by effective result (not only colour, see UX-01) and shows **counters per suite** (passed, failed, blocked, not run). | Must |
| EXE-31 | **NEW:** option "show the latest result from earlier builds" in the execution view, displayed distinctly from the current build's own result; it does not count in the current build's metrics (extends BLD-03). | Must |
| EXE-32 | **NEW:** the user can **print or export** the execution list or a single case's last result (HTML and CSV; further formats per 3.11). | Must |
| EXE-33 | **CLARIFY to EXE-07:** multiple results for the same case, build and platform are expected; reports state whether they count the latest only (default) or all (3.10). | Must |

### 3.10 D11 — Reports and metrics additions

The reports in REP-01 to REP-13 stay. The following are added or changed.

| ID | Report / change | Description | Priority |
|---|---|---|---|
| REP-30 | Metrics by top-level suite | Counts and percentages per top-level suite. | Must |
| REP-31 | Metrics by keyword | Same, grouped by keyword. | Must |
| REP-32 | Metrics by tester / owner | Same, grouped by executing tester and by case owner. | Must |
| REP-33 | Metrics by build | Same, one column per build of the plan. | Must |
| REP-34 | Query metrics | One configurable report where the user combines filters (keyword, owner/tester, suite, build, platform, priority, custom field) and gets counts and a result list. Filter sets can be saved (REP-22). | Must |
| REP-35 | Full test report | Status of every case in every build of the plan in one matrix, with notes and linked issues. | Must |
| REP-36 | Charts | Pie chart of overall status; bar charts of status by keyword, by tester and by top-level suite; burn-up of executed cases over time; milestone chart (3.1). Charts use existing chart assets (ARC-03) and are also exportable as images. | Must |
| REP-37 | Issues per case | List of cases with the number and list of linked issues (needs Issue Tracker area). | Must |
| REP-38 | Milestone report | Satisfaction of each milestone's goals (MIL-04). | Must |
| REP-39 | Time summary | Estimated vs. actual execution time per suite, tester and build (3.13). | Must |
| REP-40 | Requirement specification statistics | As REQ-09. | Must |
| REP-41 | Tester metrics and plan metrics on the Home page | Optional widgets (administrator setting) with the user's open assignments and the progress of the plans they belong to. | Must |
| REP-42 | Copy history | List of copy operations of the project with their reports (CPY-51). | Must |
| REP-20 | **CHANGE:** output formats are **HTML, PDF (print layout), CSV, Excel workbook and Word document**, plus a **mailable HTML** version for e-mail delivery (REP-22). All of them are required in the first release. Any new third-party package needed for Excel, Word or PDF output must satisfy INF-04 (pinned, permissively licensed, vendored for offline installs, justified in writing). If a format cannot be produced within INF-04, the developer reports it to the product owner before implementation; the format is not silently dropped. | Must |

### 3.11 D12 — Document generation and output formats (CHANGE to REP-11, REP-20)

| ID | Requirement | Priority |
|---|---|---|
| DOC-01 | **CHANGE to REP-11:** the specification document (selected suites or whole project) can be generated with **content options**: which attributes to include (summary, preconditions, steps, expected results, postconditions, keywords, requirements, custom fields, attachment list, origin reference), **table of contents** on/off, and the document language of headings. | Must |
| DOC-02 | **NEW:** a system setting provides **company name, copyright text and confidentiality statement**, printed in the header/footer of every generated document and report. | Must |
| REP-20 | **CHANGE:** output formats are **HTML, PDF (print layout), CSV, Excel workbook and Word document**, plus a **mailable HTML** version for e-mail delivery (REP-22). HTML and CSV are mandatory; the others are Should. Any new third-party package needed for Excel, Word or PDF output must satisfy INF-04 (pinned, permissively licensed, vendored for offline installs, justified in writing). Formats that cannot be produced within INF-04 are dropped from the first release without blocking the rest. | Must |
| DOC-03 | Documents are generated as background jobs when large (INF-08), stored through the existing storage destinations when "keep generated documents" is on, and always delivered with safe headers (SEC-04, ATT-05). | Must |

### 3.12 D13 — Builds (CHANGE to BLD-01)

| ID | Requirement | Priority |
|---|---|---|
| BLD-01 | **CHANGE:** a build has two independent flags: **State** (Open or Closed, as before: closed locks results) and **Active** (Active or Inactive). An inactive build is hidden from selection lists and default reports but keeps all data and can be reactivated. | Must |
| BLD-06 | **NEW:** reports can include or exclude inactive builds (default: exclude). | Must |

### 3.13 D14 — Time summaries (CLARIFY out-of-scope and EXE-05)

| ID | Requirement | Priority |
|---|---|---|
| TIM-01 | **CLARIFY section 1.2:** "time tracking / billing" stays out of scope. Recording **estimated and actual execution time of test cases** for planning and reporting is **in scope**. | Must |
| TIM-02 | The case holds an **estimated duration** (minutes). An execution holds an **actual duration** (minutes), entered manually or measured by an optional timer in the execution view. | Must |
| TIM-03 | Reports (REP-39) show estimated vs. actual totals and remaining estimated time of not-run entries per plan, suite, tester and build. | Must |

### 3.14 D15 — Rich text editing (CLARIFY, closes assumption 6)

Rich text appears in many fields (summary, preconditions, steps, descriptions). The main specification states "limited safe subset" (SEC-02) but not how users edit it in a Python-only product.

| ID | Requirement | Priority |
|---|---|---|
| RTE-01 | The product owner chooses **one** of: (a) **Markdown input** with live preview, rendered server-side to sanitized HTML; or (b) a **small, vendored, permissively licensed browser editor** delivering sanitized HTML. The default recommendation is (a), because it needs no editor component and keeps stored text portable. | Must |
| RTE-02 | In both options: stored content is sanitized on the server, images are inserted only as attachments of the same object, and the same rendering is used in the UI, exports and documents. | Must |
| RTE-03 | The chosen option must satisfy INF-04 and the UI rules of Section 3.16 (existing design system, no inline scripts, security policy UIX-15). | Must |

### 3.15 D19 — Attachment storage destination (CHANGE to ARC-12, ATT-03, ATT-06)

Test Management attachments and generated documents use the **same storage facility that Test Orchestrator already uses for evidence**: local folder, mounted network location or S3-compatible object storage. The administrator decides which one is used.

| ID | Requirement | Priority |
|---|---|---|
| STO-01 | **CHANGE to ARC-12:** the Test Management module does **not** implement its own storage code. It uses the existing storage destinations (local, mounted network, S3-compatible), their existing configuration screens, credential references (secrets referenced by name only), connection tests and capture policies. | Must |
| STO-02 | A system setting **"Test Management attachment storage"** lets the administrator pick any **already defined and tested** storage destination from the existing list. Default: the local destination in the product's data directory, so a new installation works without any setup. No S3 account is needed unless the administrator chooses one. | Must |
| STO-03 | Optionally, the administrator can choose a **different destination for generated documents and reports** (DOC-03) than for attachments. Default: same as attachments. | Must |
| STO-04 | The destination is a **system-wide** setting in version 1. A per-project destination is not required. | Must |
| STO-05 | **Changing the destination** applies to **new** files only. Existing files stay where they are and remain readable, because each attachment record stores which destination holds its file. The administrator can start an optional **migration job** (background, resumable, with progress and a report) that moves existing attachments to the new destination and verifies each file by checksum before the old copy is removed (removal only if the administrator chose "remove after verification"). | Must |
| STO-06 | If the configured destination is **unreachable** (for example, S3 not available), reading and writing attachments fails gracefully: the user sees a clear message and the rest of the application keeps working; uploads are refused with a retry hint (no silent local fallback); the event is written to the operational log and shown in the health panel (OBS-02). | Must |
| STO-07 | Files are stored under **non-guessable keys** (no user-supplied names in the storage path), grouped by project. Original file name, type, size and checksum are stored in the database (ATT-03). Downloads always pass through the application's permission check; **no public or pre-signed links are handed out** unless the administrator explicitly enables time-limited links in the destination settings. | Must |
| STO-08 | **Retention** for execution evidence follows its own period setting (ATT-06) and is carried out with the existing retention/pruning function, which is extended to include Test Management evidence. Attachments of specification objects (cases, suites, requirements) are **not** pruned automatically. | Must |
| STO-09 | **Deleting** an attachment or an object removes the file from the destination through the same mechanism (immediately or at the next cleanup run); a failed removal is retried and logged, never ignored. An orphan-file check (files without a database record, records without a file) is part of the existing readiness/maintenance command. | Must |
| STO-10 | **Backup and recovery:** local and mounted destinations are covered by the existing backup. For S3-compatible destinations, backup of the objects is the administrator's responsibility (bucket versioning or replication); the backup command records the destination configuration and warns clearly that attachments in external storage are not part of the archive. | Must |
| STO-11 | **Copying between projects** (CPY-44) stores each copied file as an **independent object** at the destination. Where the destination supports copying objects internally, the system uses that to avoid moving the data through the application server; otherwise it streams. Either way the result is the same: no shared files between projects. | Must |
| STO-12 | Size and type limits (ATT-02) are checked by the application before upload, independent of the destination. Large files are uploaded in a way that does not load the whole file into memory. | Must |
| STO-13 | Switching the Test Orchestrator module off, or turning the Test Management module off, does not touch stored files (OFF-03). | Must |

### 3.16 D20 — User interface: review of branch 2.9.0 and required modifications

This section replaces any earlier discussion of a separate UI framework or component kit for Test Management. **Decision: Test Management uses the existing TestOrchestrator design system** (stylesheet, design tokens, components, light/dark themes, scripts and server-rendered templates). No new CSS framework, no UI library and no second UI technology is introduced. This keeps the product consistent, offline-capable, free of new dependencies (INF-04) and compatible with the existing security policy.

**Decisions of the product owner (2026-12-15):** (1) Test Management uses the **same colours** as Test Orchestrator; (2) the **complete UI scope of this section is delivered in the first release**, so every UIX requirement is Must.

#### 3.16.1 Review basis and findings

Basis: static review of the branch `feature/2.9.0` (commit 468dbf5): the shared base template, the stylesheet (about 1,800 lines), the scripts, the existing Test Orchestrator pages and the 26 Test Management templates (about 1,600 lines). The application was not run; visual findings below are derived from the code and must be confirmed with screenshots during implementation.

| # | Finding | Evidence | Consequence |
|---|---|---|---|
| F1 | **Test Management templates use a different set of style class names than the stylesheet defines.** The Test Orchestrator pages use `button` with modifiers (`primary`, `secondary`, `danger`, `ghost`, `sm`), `data-table`, `badge` variants and `inline`. The Test Management pages use `btn`, `btn-primary`, `btn-secondary`, `btn-sm`, `btn-danger`, `table`, `mono`, `inline-form`, `form-grid`, `card-grid`, `page-head`, `tab` and `badge-pass`, **none of which exist in the stylesheet**. | Usage counts in Test Management templates: `btn` 92, `btn-secondary` 58, `btn-sm` 47, `table` 31, `mono` 30, `btn-primary` 28, `inline-form` 25, `form-grid` 11, `tab` 7, `btn-danger` 6, `page-head` 5, `card-grid` 1, `badge-pass` 1. | Buttons, tables, page headers, tabs and forms render **unstyled** (browser defaults). This is the main reason the screens look very different from, and much worse than, the Test Orchestrator pages. |
| F2 | Test Management pages use the default content width (about 60 rem). Test Orchestrator dashboards and the test tree use the wide layout. | Base template block for content width is not set in any Test Management template. | Specification, execution and plan tables are cramped. |
| F3 | **No consistent project context.** Only the project overview shows a tab bar; all other pages have a single "back to project" link. The existing tab bar styles are written for radio-button tabs of the Test Orchestrator project page, not for page links, and there is no style for an active link tab. | Project overview template versus all sub-pages. | Users lose orientation; the product does not feel like one navigation system. |
| F4 | The **specification tree is rendered as a vertical stack of cards**, indented with an inline style, with the "New suite" form always visible. It is not a tree (no expand/collapse, no counts, no detail pane). Test Orchestrator already has a tree component and a two-pane layout for its test inventory. | Specification template; stylesheet rules for the test layout; existing tree and case selector scripts. | Poor usability for projects with hundreds of cases; inconsistent with the Test Orchestrator test tree. |
| F5 | The **execution screen is a wide table with inline forms and detail blocks** in every row; build and platform selection use inline event handlers. | Execution template. | Hard to scan, slow to operate, no clear run panel (EXE-02). |
| F6 | **Inline event handlers and inline styles.** 16 inline event handlers (for example automatic form submission on selection change) and 20 inline style attributes. The product's security policy allows scripts only from its own static files, so inline handlers **do not run**. | Content-Security-Policy in the security module (script sources restricted to the application itself); Test Orchestrator uses data attributes handled by one shared script instead. | Build and platform selectors and similar controls silently fail in the browser; styles bypass the theme. |
| F7 | The **flash message block is copied into each template**; there are no shared macros. | All templates. | Inconsistent messages, high maintenance cost. |
| F8 | Workspace identity is shown **three times** (top bar segment, "Test Management workspace" text, sidebar badge) while the sidebar brand still reads "TestOrchestrator" in the Test Management workspace. The Test Management sidebar has four entries and no project-level navigation. | Base template. | Redundant and confusing; the workspace is identifiable but the product name is not. |
| F9 | **Status values are plain text badges** ("passed", "failed"). Test Orchestrator colours outcomes with badge variants. No icons or text markers exist for non-colour recognition. | Execution and plan templates versus Test Orchestrator executions page. | Inconsistent with Test Orchestrator and with UX-01. |
| F10 | The **project dashboard is a placeholder text.** Test Orchestrator uses metric tiles, two-column cards and charts. | Project overview template. | Missing PRJ-10 and an obvious gap in look and feel. |
| F11 | Positive findings to **keep**: light/dark/system theme with design tokens, sidebar layout, workspace switch bar, `card`, `field`, `filter-bar`, `form-actions`, `empty-state`, `flash` styles, `about-facts` key-value list, the confirmation helper (`data-confirm`), and the existing accessibility basics (skip target, focus ring token, aria labels). | Base template and stylesheet. | Reuse as is. |

#### 3.16.2 Requirements

| ID | Requirement | Priority |
|---|---|---|
| UIX-01 | **One design system.** Test Management templates use only the existing stylesheet, design tokens (colour, radius, shadow, font size, spacing) and scripts. No external CSS or JavaScript framework, icon font or CDN is added. Any new style needed is added to the **same stylesheet** in one clearly marked block ("Test Management components") built from the existing tokens. | Must |
| UIX-02 | **One class vocabulary.** All Test Management templates are converted to the Test Orchestrator vocabulary (mapping in 3.16.3). The classes in the left column of that mapping must not appear in any template afterwards. | Must |
| UIX-03 | **New components only where none exists**, each defined once with light/dark parity: page header row (title left, primary action right), link tab bar with active state, form grid (two columns, collapsing on narrow screens), card grid, monospace identifier, indentation levels for tree rows, status chip with icon, step indicator (wizard), selection action bar, key-value list variant. | Must |
| UIX-04 | **Shared template macros** in one shared template file used by every Test Management page: flash messages, page header, project header with tabs, status chip, empty state, filter-bar field, pagination, confirmation button, form row with error text. All duplicated blocks are removed from individual templates (F7). | Must |
| UIX-05 | **Page width:** list, tree, execution, plan and report pages use the wide layout; forms and single-object detail pages use the default width. | Must |
| UIX-06 | **Project context header on every project page:** project name and code, status chip, and one tab bar with the same entries on every page: Overview, Specification, Requirements, Plans, Executions (when it exists), Reports, Keywords, Platforms, Members, Settings (entries follow the project options of OPT-01). The active tab is highlighted and exposed to assistive technology. Deeper pages show a breadcrumb below the header. "Back" links are removed. | Must |
| UIX-07 | **Workspace identity without a new colour:** Test Management uses **exactly the same colours as Test Orchestrator** (same accent, same tokens, same light and dark themes). The workspace is identified only by the top switch bar (active segment), the sidebar badge with the module name, and the sidebar brand subtitle. Remove the extra "Test Management workspace" text. In the Test Management workspace the sidebar brand shows the product logo with the product name and the module name as subtitle. No second accent colour or token is introduced. | Must |
| UIX-08 | **Sidebar navigation in the Test Management workspace:** Home, Projects, My executions, Search, plus a collapsible "Current project" group (using the same expandable-group pattern as the existing Administration group) that lists the project areas while the user is inside a project. The current page is highlighted in both workspaces (new "active" style) and marked as current for assistive technology. | Must |
| UIX-09 | **Specification screen:** use the existing two-pane test layout: left pane is a real tree (expand/collapse, case counts per suite, keyboard navigation, filter box), right pane shows the selected suite or case with the edit actions. Suite and case creation, copy ("Copy to project", CPY-10), move and delete are offered through a context toolbar and **dialogs** (existing dialog panel pattern), not permanently visible forms. The developer assesses reuse of the existing tree and case selector scripts for this purpose and documents the decision. Below the wide breakpoint the panes stack with a toggle. | Must |
| UIX-10 | **Execution screen (EXE-01, EXE-02, EXE-30):** left list or tree of plan entries with status chips and per-suite counters, right **run panel** with preconditions, steps (per-step result controls), notes, evidence upload, previous results and issue links. Build and platform selectors submit automatically through a script-based mechanism (no inline handlers). A sticky bar offers Passed / Failed / Blocked / Skipped, "Next not-run" and the keyboard shortcuts of EXE-10, which are listed in a visible help popup. Bulk execution appears as a **selection action bar** once entries are ticked. | Must |
| UIX-11 | **Status chips:** one vocabulary and one look for result status in both workspaces: Passed, Failed, Blocked, Skipped, Not run (and Test Orchestrator outcomes mapped to the same colours). Each chip contains a text label and an icon or symbol so colour is never the only indicator (UX-01). Case workflow statuses (Draft, Ready for review, In review, Approved, Rework, Obsolete, Future) use neutral and accent variants. Colours come from the existing success, warning, danger and muted tokens. | Must |
| UIX-12 | **Project dashboard (PRJ-10):** metric tiles (cases, approved cases, active plans, latest build pass rate, open blockers), two-column cards with charts drawn by the existing charting facility (status distribution, trend, milestone state, plan progress), a milestone table (MIL-04), and, for linked projects, an "Automation" tile. Same visual pattern and refresh behaviour as the Test Orchestrator dashboard (no more frequent polling than it uses). | Must |
| UIX-13 | **Lists:** every list uses the standard data table with a header row (title left, primary action right), the filter bar, server-side pagination above 50 rows, row actions in the standard actions cell, and the standard empty state. Long tables keep the header visible while scrolling. | Must |
| UIX-14 | **Forms:** field rows with labels above inputs, required marker, inline error text next to the field, two-column grid for wide forms, related fields grouped in cards with headings, one sticky action row for Save and Cancel. Destructive actions use the existing confirmation helper, not separate confirm pages. | Must |
| UIX-15 | **Security policy conformance (F6):** no inline event handlers, inline scripts or inline styles in Test Management templates. Behaviour is attached through data attributes handled by the shared script (extended where necessary, for example for automatic submission on change). Indentation and similar dynamic styling use classes. A restricted rich text editor (RTE-01) must also work without inline scripts. | Must |
| UIX-16 | **Themes:** every new rule uses design tokens and is verified in light, dark and system modes. No hard-coded colours in new rules. | Must |
| UIX-17 | **Copy wizard (Section 2.3.3):** presented as a step indicator with six steps on one page; the preview step shows a table of counts per object type, conflict and drop lists with warning chips, and a clear "nothing will change yet" note; the job step shows progress using the same visual pattern as other background jobs; the final step shows the copy report with a CSV download. | Must |
| UIX-18 | **Link panels in the Test Orchestrator workspace (Section 4.3 of the main specification):** one compact card "Management link" placed in the same position on the project, release, test plan, test case and execution pages, with the three states Linked, Not linked (with a "Link…" action for authorised users) and Broken (with the reason and the repair action). When the current page has a counterpart, the top switch bar offers **"Open counterpart"** (WS-04). | Must |
| UIX-19 | **Accessibility:** focus ring from the existing token on every interactive element; tree rows expose tree semantics and arrow-key navigation; data tables have proper header cells; every status chip has a text label; dialogs trap focus and close on Escape; the skip-to-content target is kept; the execution screen is fully keyboard operable. | Must |
| UIX-20 | **Responsive behaviour:** primary target desktop width of 1280 px and above; usable at 1024 px; at tablet width (768 px) split panes stack, tables scroll horizontally inside their card and the sidebar stays as in Test Orchestrator. | Must |
| UIX-21 | **Wording:** sentence case, consistent object names (test case, test plan, build, execution, requirement), verbs on buttons ("Create test case", not "New"). Because "execution" means an automated run in Test Orchestrator and a recorded manual result in Test Management, every list that mixes both shows an origin chip **Manual** or **Automated** (EXE-11). | Must |
| UIX-22 | **Page patterns:** list pages (header, filter bar, table, pagination, empty state), detail pages (project header, breadcrumb, cards or panes), wizard pages (step indicator) and dashboards follow the same structure everywhere in both workspaces. | Must |
| UIX-23 | **Conformance tests (added to the existing automated tests, INF-17):** (a) every class name used in a Test Management template exists in the stylesheet or in a short, reviewed allow-list, otherwise the test fails; (b) no Test Management template contains an inline event handler, inline script or inline style attribute; (c) every page renders without error for each role and for both themes; (d) a screenshot set (light and dark) of the main screens is produced for review. This prevents the finding F1 from recurring. | Must |

#### 3.16.3 Class mapping (Test Management name → existing name)

| Used today in Test Management templates | Replace with | Note |
|---|---|---|
| `btn`, `btn-primary` | `button primary` | |
| `btn-secondary` | `button secondary` | |
| `btn-danger` | `button danger` (with the confirmation helper) | |
| `btn-sm` | `sm` modifier on `button` | |
| `button ghost sm` (already used for back links) | removed when the breadcrumb or project header replaces back links (UIX-06) | |
| `table` | `data-table` | |
| `inline-form` | `inline` (as in the Test Orchestrator action cells) | |
| `badge-pass` | status chip (UIX-11) | |
| `page-head` | new "page header row" component (UIX-03) | |
| `tab` (link tab) | new link tab style within the existing tab bar (UIX-03) | The existing tab bar styles are bound to radio tabs and must not be changed for the existing page. |
| `form-grid`, `card-grid`, `mono` | new components (UIX-03) | |
| inline `margin-left` indentation | indentation level classes | UIX-15 |
| inline event handlers for automatic submission | data attribute handled by the shared script | UIX-15 |

#### 3.16.4 Screen-by-screen modifications

| Screen | Required modification |
|---|---|
| Home | Project cards in a card grid with status chip and mini metrics (cases, active plans, latest pass rate); "My executions" shortcut; first-use empty state (keep). |
| Projects list | Standard list pattern (UIX-13) with search, status filter, sort; project cards optional toggle; "New project" opens a dialog or the standard form page. |
| Project overview | Project header and tabs (UIX-06), dashboard (UIX-12), administration actions moved into a "Project settings" tab and an actions menu. |
| Project form | Form pattern (UIX-14); project options section (OPT-01); link options only when both modules are on. |
| Specification (tree) | Two-pane tree (UIX-09), counts, filter box, dialogs for create/copy/move/delete, bulk selection toolbar (SPEC-13). |
| Test case detail and form | Header with identifier, version selector, status chip and actions; sections as cards or tabs (Details, Steps, Requirements, Attachments, History, Automation); step editor with add, remove, reorder and duplicate; version comparison view (VER-03); origin reference line (CPY-31). |
| Plans list and plan detail | Standard list; plan header with progress bar and milestone chips; entries table with priority and urgency (3.2), assignment and result chips; builds panel. |
| Plan form and add entries | Form pattern; add entries uses the same tree as the specification screen with checkboxes and a selection bar. |
| Execute | Run screen (UIX-10). |
| My executions and workload | Standard list with filters; workload as bar chart plus table. |
| Requirements tree, detail, form | Same two-pane pattern as the specification (specifications, groups, requirements), coverage chips, relation list (REQ-11), copy action (CPY-70). |
| Coverage and reports | Report page pattern: filter bar, output format menu (3.11), table or chart, export buttons; charts through the existing charting facility. |
| Keywords, platforms, members | Standard list with inline add through a dialog; members with role and plan access (ACC-30, ACC-31). |
| Search | Single page with criteria panel (SRC-03) and result table with type chip. |
| Import and import preview | Wizard pattern with step indicator, preview table and confirm. |
| Review settings | Form pattern with a transition matrix table. |
| Copy wizard, copy history, milestones, inventory, storage settings, project options | New pages built only from the existing and new components of this section. |
| System → Modules and Settings → Test Management | Match the existing Modules page and settings overview; add the storage destination selection (STO-02) with a connection test result chip. |

---

## 4. Permission Matrix Delta (CHANGE to Section 12)

Legend as in the main specification. New or changed rows only.

| Capability | Admin | Test Manager | Test Designer | Tester | Viewer |
|---|---|---|---|---|---|
| Copy suites and test cases to another project (CPY-01) | ● | ● | ● | ○ | ○ |
| Copy requirements to another project | ● | ● | ● | ○ | ○ |
| Copy test plans to another project | ● | ● | ○ | ○ | ○ |
| Use "reuse / enable dependencies in target" options that change the target project (CPY-42, OPT-04) | ● | ● | ○ | ○ | ○ |
| Cancel a copy job | ● | ● | ◐ own jobs | ◐ own jobs | ○ |
| View copy history of a project | ● | ● | ● | ○ | ○ |
| Create/edit milestones | ● | ● | ○ | ○ | ○ |
| Set urgency in a plan | ● | ● | ○ | ○ | ○ |
| Change project options | ● | ● (own projects) | ○ | ○ | ○ |
| Manage plan access and plan role overrides | ● | ● | ○ | ○ | ○ |
| Manage inventory items | ● | ● | ○ | ○ | ○ |
| Edit execution-visible custom fields during execution | ● | ● | ○ | ● | ○ |
| Edit company/confidentiality text for generated documents | ● | ○ | ○ | ○ | ○ |
| Choose attachment storage destination, start storage migration | ● | ○ | ○ | ○ | ○ |

---

## 5. Data Model Delta (CHANGE to Section 11)

| Entity | Change |
|---|---|
| OriginRef (attribute set on TestSuite, TestCase, Requirement, RequirementSpecification, TestPlan) | **New:** source project code, source identifier, source version, copied at, copied by, copy run reference. |
| CopyRun | **New:** id, source project, target project, content mode, options (stored as structured text), status (queued, running, completed, cancelled, failed), counts, started/finished, user. |
| CopyItem | **New:** copy run, object type, source identifier, new identifier (or none), outcome (copied, reused, skipped, dropped), note. |
| Milestone | **New:** plan, name, target date, description, goals (per priority level or overall), goal basis. |
| PlanEntry | **Change:** add urgency (Low, Medium, High). |
| TestCase / TestCaseVersion | **Change:** add postconditions. |
| TestSuite | **Change:** add details field; attachments allowed. |
| RequirementSpecification | **New:** id, project, title, scope, type, status; contains groups and requirements. |
| RequirementRelation | **New:** requirement, related requirement, relation type. |
| Requirement / RequirementVersion | **Change:** belongs to a specification; revision recorded in coverage links. |
| CoverageLink (case ↔ requirement) | **Change:** stores the requirement revision at link time. |
| CustomFieldDefinition | **Change:** add default, possible values, validation, visibility flags. |
| Build | **Change:** add active flag. |
| Execution | **Change:** add actual duration; optional inventory item reference. |
| InventoryItem | **New:** project, name, address, purpose, hardware, notes, owner, active flag. |
| ProjectOptions | **New (attribute set on TMProject):** the switches of 3.3 and "testers see only assigned entries". |
| ProjectMember | **Change:** add plan access (all or list of plans) and per-plan role override list. |
| StorageMigration | **New:** id, from destination, to destination, status, counts (moved, verified, failed), started/finished, user, remove-after-verification flag. |
| System settings | **New:** attachment storage destination, document storage destination, priority class limits, copy thresholds (background job size, max objects), document header/footer texts, plan-metrics home widgets. |

Integrity rules added:

- A CopyItem outcome "copied" always has a new identifier; "reused" points to an existing target object.
- Origin references are never edited by users and survive archiving of the source project.
- Deleting a source object does not affect copies; the origin reference simply shows "source no longer available".

---

## 6. Settings and Acceptance Criteria Delta

### 6.1 Settings additions (Section 9)

| Level | Setting |
|---|---|
| System | Copy: background-job threshold, maximum objects per copy, default for "reset status to Draft", default name-conflict rule |
| System | Attachment storage destination and optional document storage destination (STO-02, STO-03); storage migration |
| System | Priority: importance and urgency weights, priority class limits |
| System | Document header/footer: company name, copyright text, confidentiality statement |
| System | Defaults for project options (OPT-02) |
| System | Home page widgets (plan metrics, tester metrics) |
| Project | Project options (OPT-01), "testers see only assigned entries", plan access per member, milestones, inventory |

### 6.2 Acceptance criteria additions (Section 15)

1. A test case copied to another project has a new identifier, an origin reference, status Draft (default), copied attachments and keywords matched by name; the source is unchanged.
2. A suite copy preserves hierarchy and order; name conflicts follow the chosen rule; the preview matches the actual outcome exactly (counts per type).
3. Copying the same suite a second time offers "reuse earlier copies" and, by default, creates no duplicates.
4. A requirement copy with "copy covering test cases too" re-creates coverage links among the copies; links to outside objects are dropped and reported.
5. A plan copy in content mode b creates the cases in the target specification, pins the same case versions as the source plan, contains no results, and starts every entry as Not run.
6. A plan copy in content mode c reuses earlier copies of the same source cases and lists unmapped entries.
7. Copies never carry automation links unless both projects are linked to the same Orchestrator project and the user chose to copy them.
8. A user without create rights in the target project cannot start a copy (UI and API); a closed target project is refused.
9. An atomic copy that fails halfway leaves no objects in the target; a cancelled job leaves none either.
10. Both projects' audit trails and the copy report show the operation; the mapping table lists every source and new identifier.
11. Operations above the background threshold run as jobs with visible progress.
12. Milestone states (Reached, On track, At risk, Missed) are computed correctly against test data with and without prioritization.
13. Priority calculation matches the weights and class limits; changing limits recalculates displayed priorities without altering stored urgency or importance.
14. Turning a project option off hides its elements and keeps its data; copying into a project with the option off drops and reports the related data.
15. A member restricted to selected plans cannot see other plans in any list, search, report or API result.
16. Not-testable requirements are excluded from coverage numbers in every report.
17. Generated documents contain the configured header/footer and confidentiality text.
18. With the default (local) destination a new installation stores and serves attachments without any storage setup.
19. After the administrator selects an S3-compatible destination, new attachments are stored there and old ones remain readable from their original location.
20. The migration job moves existing attachments, verifies checksums, can be resumed after interruption, and produces a report; no file is lost if the job is stopped.
21. With the S3-compatible destination unreachable, the application stays usable, uploads are refused with a clear message, and the health panel shows the problem.
22. Copying attachments between projects creates independent files; deleting one copy never affects the other.
23. No public file link exists unless time-limited links were explicitly enabled by the administrator.
24. No Test Management template uses a class name that is missing from the stylesheet (automated test, UIX-23a); the classes listed in 3.16.3 (left column) appear nowhere.
25. No Test Management template contains an inline event handler, script or style attribute (UIX-23b); build and platform selectors work under the product's security policy.
26. Every Test Management page renders correctly in light, dark and system themes and for each role; a screenshot set is attached to the release review.
27. Buttons, tables, badges, forms, tabs and page headers in Test Management are visually identical in style to the same elements in Test Orchestrator.
28. Every project page shows the same project header and tab bar with the active tab highlighted; no page relies on a back link.
29. The specification screen shows a real tree with counts and a detail pane, handles 5,000 cases without noticeable delay in expand/collapse, and is operable by keyboard alone.
30. The execution screen allows recording a result and moving to the next not-run case by keyboard in not more than two key presses per case.
31. Status chips for Passed, Failed, Blocked, Skipped and Not run are recognisable without colour and use the same look in both workspaces.

---

## 7. Open Questions for the Product Owner

| # | Topic | Question | Default assumed in this delta |
|---|---|---|---|
| 1 | Copy and move | Is **moving** objects between projects (with history) needed later? | Not in this release |
| 2 | Copy default status | Reset to Draft when copying to another project? | Yes |
| 3 | Plan copy content | **Decided:** mode (c), mapping to existing copies, is part of the first release. | Decided |
| 4 | Seniority role | A role between Tester and Test Manager that can edit specification (ACC-34)? | No, use existing roles |
| 5 | Custom roles | Do administrators need to be able to define custom roles in version 1 (not part of this delta)? | No (as in the user-management extension) |
| 6 | Rich text | Markdown with preview (RTE-01a) or a vendored editor (RTE-01b)? | Markdown with preview |
| 7 | Output formats | **Decided:** all output formats of REP-20 are required in the first release. | Decided |
| 8 | Requirement relations and revisions | **Decided:** REQ-11 and REQ-12 are part of the first release. | Decided |
| 9 | Inventory | **Decided:** the inventory feature is part of the first release. | Decided |
| 10 | Copy limits | Is the limit of 10,000 objects per operation acceptable? | Yes |
| 11 | Storage | Is a system-wide attachment destination enough, or is a per-project destination needed? | System-wide only |
| 12 | UI scope of the first release | **Decided:** the complete UI of Section 3.16 (including the two-pane specification tree, the execution run panel, the project dashboard and the copy wizard) is part of the first release. | Decided |
| 13 | Workspace colour | **Decided:** Test Management uses the same colours as Test Orchestrator; no secondary accent (UIX-07). | Decided |
| 14 | Cross-installation | Is direct copy between two **installations** ever needed (today: export and import)? | No |

---

## 8. Reviewed and Intentionally Not Changed

For traceability, these items from the review need no delta because the main specification already covers them as well as or better than the reviewed scope:

| Topic | Reason |
|---|---|
| Deleting a test case or removing it from a plan **destroys its results** in some products | The main specification protects history (SPEC-30, PLAN-04, EXE-07). Keep as is. |
| Self-registration, password reset by e-mail, personal API keys | Handled by the existing user management and sign-in functions (Section 7.2); API tokens are covered by REST API (API-02). |
| Interface localisation | Already covered by UX-03 (English first, localisation-ready). |
| Report scripting by editing source | Not adopted; reports are built-in and filter-based (REP-34). |
| Keyboard shortcuts | Covered by EXE-10 and UX-01; extend only if a UI decision requires it. |
| Template-engine based UI customisation | Not applicable; UI technology is decided separately. |
| Per-project independence | Projects stay independent; the only controlled bridge between projects is the copy function of Section 2 and the existing import/export. |

---

*End of delta.*
