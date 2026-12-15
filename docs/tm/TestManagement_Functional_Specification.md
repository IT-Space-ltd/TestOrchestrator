# Test Management Module for TestOrchestrator — Functional Specification

| Item | Value |
|---|---|
| Document type | Functional specification (implementation-independent behaviour, Python-only constraint) |
| Target product | TestOrchestrator (Flask / Jinja2 / SQLAlchemy / Alembic, SQLite default, PostgreSQL supported) |
| Feature name | **Test Management** module (working name: "TestManagement", abbreviated **TM**), next to the existing **Test Orchestrator** module (abbreviated **TO**) |
| Status | Draft 1.0 for developer hand-over |
| Date | 2026-12-15 |
| Audience | Developers, QA, product owner |

---

## 1. Purpose and Vision

TestOrchestrator today orchestrates *automated* test execution: it discovers tests from Git, runs them through runtimes and targets, and stores results, evidence and reports.

This specification adds a complementary **manual and hybrid test management capability** inside the same product. It lets a team:

1. Design and organise test cases (manual, automated, or both) in a structured tree.
2. Plan, assign and execute manual tests, recording results step by step.
3. Track requirements and their test coverage.
4. Report on progress, quality and coverage.
5. **Connect** all of this to the automated world of TestOrchestrator (projects, releases, test plans, test cases, executions) — **or run completely stand-alone** for projects that are manual-only.

The result is one product where manual and automated testing share a single source of truth when a team wants that, and where a purely manual project is not forced to carry any automation concepts.

### 1.1 Design principles

| # | Principle |
|---|---|
| P1 | **Python only.** No other server language, no Node/npm build chain, no separate front-end framework. Server-rendered pages. |
| P2 | **Two switchable modules.** *Test Management* and *Test Orchestrator* are the two main modules. An administrator turns each on or off in Settings. There are no further modules. |
| P3 | **Two workspaces, one product.** Users switch between the *Test Management* workspace and the *Test Orchestrator* workspace without logging out. |
| P4 | **Linking is optional and explicit.** A project can exist in TM with no connection to TestOrchestrator at all. Links are created deliberately and can be removed without losing data. |
| P5 | **Nothing is lost by switching things off.** Turning a module off hides it and blocks its operations, but never deletes data. |
| P6 | **Reuse existing platform services.** Authentication (local, OIDC, SAML, LDAP), roles, audit trail, operational log, settings UI, storage destinations, reporting and migrations are shared, not re-invented. |
| P7 | **White-room.** This document describes behaviour and data only. It contains no code and no dependency on any third-party test-management product's internals. |

### 1.2 Out of scope (version 1)

- Real-time collaborative editing of the same test case by several users.
- Native mobile applications (the web UI must remain usable on tablet width).
- Replacing the existing automated execution engine, schedules, runtimes or targets.
- Built-in defect tracker (only integration with external trackers, see Issue Tracker Integration).
- Time tracking / billing.

---

## 2. Glossary

| Term | Meaning |
|---|---|
| **Workspace** | A top-level area of the UI: *Test Management* or *Test Orchestrator*. |
| **Module** | One of the two switchable top-level parts of the product: Test Management or Test Orchestrator (Section 5). |
| **TM Project** | A project that lives in the Test Management workspace. |
| **TO Project** | An existing TestOrchestrator project (Git-bound, automation-oriented). |
| **Link** | An explicit, typed relationship between a TM object and a TO object. |
| **Manual-only project** | A TM Project with no link to any TO Project. |
| **Linked project** | A TM Project linked one-to-one with a TO Project. |
| **Test Suite (TM)** | A folder-like container in the test specification tree. |
| **Test Case** | A described test with preconditions, steps and expected results; has versions. |
| **Test Plan (TM)** | A selection of test cases to be run for a purpose, in a period or for a release. |
| **Build** | A named, dated version of the product under test, belonging to a test plan. |
| **Platform** | An environment dimension (browser, OS, device, customer environment) a test is run on. |
| **Execution (TM)** | One recorded run of one test case against one build (and platform) with a status. |
| **Requirement** | A statement of needed behaviour that test cases can cover. |
| **Keyword / Tag** | A free label attached to test cases or requirements. |
| **Custom field** | An administrator-defined extra attribute on selected object types. |
| **Release (TO)** | Existing TestOrchestrator release: scoped set of suites or collections with lifecycle status. |
| **Execution (TO)** | Existing TestOrchestrator run with attempts, results and artifacts. |

To avoid ambiguity, this document always writes **TM Execution** or **TO Execution** when the distinction matters, and likewise TM Test Plan / TO Test Plan, TM Test Case / TO Test Case.

---

## 3. Technology and Architecture Constraints

### 3.1 Python-only rule

| ID | Requirement |
|---|---|
| ARC-01 | All server logic, templates, background jobs, import/export, reporting and API endpoints are implemented in Python. |
| ARC-02 | The UI is server-rendered with the same template technology already used by TestOrchestrator. Interactivity (tree expand/collapse, drag-and-drop ordering, inline status buttons) uses only small, vendored, self-hosted static assets that are already part of the product or are plain browser features. No CDN, no front-end build step, no JavaScript framework. |
| ARC-03 | Charts reuse the existing server-side aggregation plus the already vendored charting library approach (data prepared in Python, rendered by the existing charting asset). |
| ARC-04 | Persistence uses the existing database layer and migration mechanism. Every schema change ships as a migration that upgrades existing installations without data loss, on both supported database engines. |
| ARC-05 | The Test Management module runs inside the existing application process model (same web process, same worker process). It introduces no new mandatory service. |
| ARC-06 | The Test Management module must work offline (air-gapped) as TestOrchestrator does today. |
| ARC-07 | The guiding rule for all technical decisions is **reuse before add**: wherever the existing product already has a facility (Section 3.3), the module uses it and does not build a second one. |

### 3.2 Integration with the existing product

| ID | Requirement |
|---|---|
| ARC-10 | TM uses the existing user accounts, user management screens, sessions, SSO providers (OIDC, SAML, LDAP/AD), roles and the forced-password-change flow. It adds only a few new fields to the user record (Section 7.2.2) and extends the existing SSO mapping. It has no user directory of its own. |
| ARC-11 | TM writes to the existing **Audit trail** (security-relevant and business changes) and **Operational log** (technical events, e.g. import job progress, sync results). |
| ARC-12 | TM attachments use the existing **storage destinations** (local, mounted network, S3-compatible) and the existing retention concept, with their own retention setting. |
| ARC-13 | TM reports use the existing single-file HTML reporting facility where a printable/shareable report is needed. |
| ARC-14 | TM settings live in the existing Settings UI and take effect without restart. |
| ARC-15 | The existing command-line tool gains TM-aware maintenance behaviour: backup/recover include TM data; a readiness check reports module status. |

### 3.3 Reuse of existing infrastructure

The Test Management module is delivered as **part of the existing application**, not as a separate product. Everything below is reused; any deviation needs an explicit decision by the product owner.

| ID | Area | Requirement |
|---|---|---|
| INF-01 | Web server and TLS | Same web stack as today (the existing WSGI server behind the existing built-in HTTPS front end). Same host, same port, same certificate and network settings. Test Management adds routes only; it does not start another listener or require a reverse proxy. |
| INF-02 | Application framework | Added as additional, clearly separated application components (route groups, templates, static assets, services) inside the existing Python package, using the same framework, template engine, form handling, CSRF protection, session handling and error pages. |
| INF-03 | Python runtime and packages | Runs in the **same Python environment** that ships with the product. No second interpreter or virtual environment. |
| INF-04 | Third-party packages | New third-party packages are avoided. If one is unavoidable it must be: pure Python or available as a prebuilt package for every platform the product supports; pinned to an exact version; license-compatible; added to the existing dependency lists and to the existing offline/vendored package set so that installation works without internet access; and justified in writing. Functions that the standard library or an already-included package can do (CSV, JSON, XML, hashing, dates, templating, HTTP client, charts, report generation) must use those. |
| INF-05 | Packaging and installation | Delivered through the existing build and packaging pipeline, the existing single installable binary and the existing install command. No separate installer for Test Management. An upgrade installs it together with the rest. |
| INF-06 | Configuration | Deployment-level settings use the existing environment-file and installer-option mechanism; user-visible settings use the existing Settings UI (ARC-14). No new configuration file format. |
| INF-07 | Database | Same database server/engine and same connection as today (SQLite default, PostgreSQL supported), same migration tool and migration folder, same data directory. Test Management tables are added by normal migrations (ARC-04). |
| INF-08 | Background work | Long-running or scheduled work (large imports, exports, link health checks, result intake, scheduled report e-mails) uses the **existing worker and job facilities** and the existing schedule claiming mechanism, so each scheduled slot runs once. Test Management does not add its own scheduler or queue. Manual test execution itself needs no background work. |
| INF-09 | Execution engine | Test Management never runs tests by itself. Starting automated runs from Test Management (LNK-50) goes through the existing execution queue, runtimes and targets, unchanged. |
| INF-10 | Storage | Attachments and generated files use the existing storage destinations, capture policies and retention (ARC-12). |
| INF-11 | Users and security | Existing accounts, user management, SSO, sessions, credential store, secure-cookie and password policies (Section 7.2, ARC-10). |
| INF-12 | Logging and audit | Existing audit trail and operational log (ARC-11), same retention and viewing screens, with filters for the new areas. |
| INF-13 | Reporting and charts | Existing report generator and existing chart assets (ARC-03, ARC-13). |
| INF-14 | Maintenance commands | Existing command-line tool for install, start, upgrade, backup, recovery, readiness and evidence pruning; extended, not duplicated (ARC-15). |
| INF-15 | Data location | Test Management data lives in the same persistent data directory as TestOrchestrator data, so existing backup and recovery cover it automatically. |
| INF-16 | Documentation | User and Admin manuals are extended with Test Management chapters in the existing manual structure. |
| INF-17 | Tests | Test Management tests are added to the existing automated test suite and run in the same pipeline. |
| INF-18 | Resource impact | With the module off, no additional memory, background activity or startup cost is incurred beyond loading the module registry. With it on, the footprint stays within the existing deployment sizing; any increase in recommended minimum resources is documented. |

---

### 3.4 Module framework (internal contract)

The product consists of exactly **two switchable modules**. Developers must provide a small module registry that supports them:

| ID | Requirement |
|---|---|
| MOD-01 | A **module registry** knows the two modules (**Test Management** and **Test Orchestrator**). For each it holds: state (on/off), navigation entries, permissions, settings pages, report types and API route groups. |
| MOD-02 | The registry is the single source of truth for navigation, permission lists and API routes: if a module is off, none of its entries appear anywhere. |
| MOD-03 | Module state is stored in the database as a system setting and cached; a change takes effect on the next request without restart. |
| MOD-04 | The two modules interact only through documented service interfaces (the link layer, Section 8), never by reading each other's tables directly. This allows either module to be off while the other keeps working. |

All functional areas inside Test Management (specification, plans, execution, requirements, reports and so on) are **built-in parts of the Test Management module**. They are not separately switchable.

---

## 4. Workspaces and Navigation

### 4.1 Workspace switch

| ID | Requirement |
|---|---|
| WS-01 | A persistent **workspace switch** (segmented control) is shown in the top bar with two options: **Test Management** and **Test Orchestrator**. |
| WS-02 | The switch is only shown if **both** modules are on **and** the user has permission for both workspaces. If only one module is on, the product shows just that workspace; if Test Management is off, the product looks and behaves exactly as before. |
| WS-03 | The last used workspace is remembered per user and restored at next sign-in. An administrator can set the default workspace for new users in Settings. |
| WS-04 | Switching never loses context unnecessarily: if the current page has a counterpart in the other workspace (e.g. a linked project), the switch offers "Open counterpart" and lands there; otherwise it lands on the other workspace's home. |
| WS-05 | Each workspace has its own left navigation, its own home/dashboard and a clear visual identity (title, accent colour or badge) so users always know where they are. |
| WS-06 | A user who only has rights in one workspace sees no switch and is placed in that workspace. |
| WS-07 | Deep links (bookmarks, links in e-mails or reports) always open in the correct workspace regardless of the last used one. |

### 4.2 Test Management workspace — navigation structure

Entries appear only if the Test Management module is on and the user has the permission.

1. **Home** (my work: assigned executions, recent items, project health) — Core & Projects
2. **Projects** — Core & Projects
3. Inside a project:
   - **Overview / Dashboard** — Core & Projects, Reports
   - **Requirements** — Requirements
   - **Test Specification** (tree of suites and cases) — Test Specification
   - **Test Plans** — Test Plans
   - **Builds** — Builds
   - **Execution** (run tests, view results) — Manual Execution
   - **Assignments** — Assignments
   - **Reports** — Reports
   - **Project settings** (keywords, platforms, custom fields, issue tracker, links) — respective areas
4. **Global search** — Search
5. **Import / Export** — Import/Export
6. **Administration** (Settings → Modules, roles, custom field definitions, defaults) — Core & Projects, Roles & Membership

### 4.3 Test Orchestrator workspace

Unchanged from today, with these additions only when both modules are on:

- On a TO Project, TO Release, TO Test Plan, TO Test Case and TO Execution page, a **Management link panel** shows the linked TM counterpart(s) (or "Not linked" with a "Link…" action for authorised users).
- Release and execution pages show a **"Publish to Test Management"** indicator and status (Section 8).

---

## 5. Modules and Functional Areas

### 5.1 The two modules

| Module | Purpose | Default (fresh install) | Default (upgrade of existing install) |
|---|---|---|---|
| **Test Orchestrator** | Everything the product does today: Git-discovered automated tests, execution engine, schedules, releases, runtimes, targets, reporting. | On | On (unchanged) |
| **Test Management** | Everything described in Section 7: manual and hybrid test design, planning, execution, requirements, reporting. | On | Off (administrator turns it on) |

When **both** modules are on, the **link layer** (Section 8) becomes active. It is not a third module and has no switch of its own: it is part of the integration of the two and is controlled per project through the project's link settings (Section 8.2).

### 5.2 Functional areas of the Test Management module

These areas are always present when the Test Management module is on. The identifiers are used only to structure this document and to name requirement groups.

| Area | Name | Summary |
|---|---|---|
| **TM-CORE** | Core & Projects | Workspace, projects, project types, dashboards, home |
| **TM-ACCESS** | Roles & Project Membership | Roles, per-project membership, permission matrix |
| **TM-SPEC** | Test Specification | Suite tree, test cases, steps, versions, review states |
| **TM-REQ** | Requirements | Requirement tree, coverage, traceability |
| **TM-KW** | Keywords & Tags | Labels on test cases and requirements |
| **TM-CF** | Custom Fields | Administrator-defined extra attributes |
| **TM-PLAT** | Platforms | Environment dimension for plans and executions |
| **TM-PLAN** | Test Plans | Selection of cases to run, plan lifecycle |
| **TM-BUILD** | Builds | Builds per plan, open/closed state |
| **TM-EXEC** | Manual Execution | Step-by-step execution, results, evidence |
| **TM-ASSIGN** | Assignments | Assign cases to testers, workload view |
| **TM-ATT** | Attachments | Files on cases, steps, requirements, executions |
| **TM-ISSUE** | Issue Tracker Integration | Link or create external issues from executions |
| **TM-REP** | Reports & Metrics | Built-in reports, charts, exports |
| **TM-IMPEX** | Import / Export | Bulk exchange of specification, requirements, results |
| **TM-SEARCH** | Search | Global and scoped search |
| **TM-API** | REST API | Token-based programmatic access |

### 5.3 Link layer (active only when both modules are on)

| Area | Name | Summary |
|---|---|---|
| **TM-LINK** | Link Bridge | All links between Test Management and Test Orchestrator objects (Section 8) |
| **TM-AUTOIMP** | Result Intake | Turns TO Executions into TM Execution records (Section 8.6) |

---

## 6. Module Switching (Settings)

### 6.1 Settings page

| ID | Requirement |
|---|---|
| SET-01 | A settings page **System → Modules** (administrator only) shows the two modules as rows: name, description, state toggle, data summary (e.g. "3 projects, 124 test cases" / "12 projects, 4,300 executions"), last changed by/when. |
| SET-02 | Each module has an **on/off toggle**. A change is applied after an explicit confirmation dialog that states the consequences (see the state table below). |
| SET-03 | **At least one module must remain on.** The last active module cannot be switched off. |
| SET-04 | Every change of module state is written to the Audit trail (who, when, old/new state). |
| SET-05 | Module toggles are validated server-side; hiding a button in the UI is never the only protection. |
| SET-06 | The state of each module is shown on the System health panel (OBS-02). |

### 6.2 What each combination means

| Test Management | Test Orchestrator | Behaviour |
|---|---|---|
| Off | On | Identical to the product before this specification. No Test Management element is visible; no workspace switch. |
| On | On | Both workspaces and the workspace switch are available. Link layer (Section 8) is active; links can be created, shown and used. |
| On | Off | Only the Test Management workspace is available. No switch. All projects behave as manual-only; link panels, automation coverage and release readiness are hidden. Existing link records stay stored but dormant. |

### 6.3 Behaviour when a module is off

| ID | Requirement |
|---|---|
| OFF-01 | Navigation entries, buttons, fields, columns, report types, settings pages and permissions of the module are not rendered. |
| OFF-02 | Direct URL or API access to the module's functions returns a clear "module disabled" response (not a crash, not a blank page); no data is returned. |
| OFF-03 | **Data is retained untouched.** Turning the module back on restores everything exactly as it was, including link records between the modules. |
| OFF-04 | The remaining module ignores the disabled one gracefully. Objects that reference the other side (links) are not displayed or edited; they are not deleted or marked broken because of the module being off. |
| OFF-05 | Background jobs of a disabled module (schedules, intake, link health checks) stop at the next cycle and report "paused: module disabled" in the Operational log. Turning the module back on resumes them. |
| OFF-06 | Users whose only workspace is the disabled one see a clear notice after sign-in ("This workspace is currently switched off by your administrator") and are never shown a broken page. |
| OFF-07 | Exports and reports generated while a module is off do not include that module's data. |
| OFF-08 | Switching **Test Orchestrator off** never cancels or alters executions already running or queued without an explicit warning listing them; the confirmation dialog must show the number of active and scheduled runs, and the administrator chooses "let running finish, pause schedules" (default) or "cancel". |

### 6.4 Module-level settings

Each module has its own settings pages (Test Orchestrator: existing System and Admin pages; Test Management: Section 9). Link-related settings are shown only when both modules are on.

---

## 7. Test Management — Functional Areas in Detail

### 7.1 Core & Projects

#### 7.1.1 Project types

| Type | Description | Link state |
|---|---|---|
| **Manual-only** | Pure test management project. No automation concepts are shown. | Not linked to any TO Project. |
| **Linked** | Project that is connected to exactly one TO Project. | Linked via Link Bridge. |
| **Imported-from-TO** | Created from an existing TO Project in one step ("Create management project from this TO Project"). Behaves as Linked. | Linked. |

| ID | Requirement |
|---|---|
| PRJ-01 | A user with permission can **create a TM Project directly in the Test Management workspace without selecting or having any TO Project**. This is the default path and must require no information about automation, Git, runtimes or targets. |
| PRJ-02 | Mandatory fields: name (unique among active projects), short code (unique, used as a prefix for identifiers). Optional: description, status, start/end date, project owner, default platform set, enabled project features. |
| PRJ-03 | Project status: Active, On hold, Closed (read-only), Archived (hidden by default, restorable). |
| PRJ-04 | A manual-only project must be fully functional: specification, plans, builds, executions, reports, import/export, attachments. |
| PRJ-05 | A manual-only project can be **linked later** to a TO Project (Section 8.2) without recreating anything. Existing data stays. |
| PRJ-06 | A linked project can be **unlinked**; all TM data remains, link records are kept as history (marked "unlinked"), and TO data is untouched. |
| PRJ-07 | If the Test Orchestrator module is off, the project creation dialog shows no link options and all projects behave as manual-only. |
| PRJ-08 | A project can be **copied** (structure only, or structure plus plans), optionally including requirements, keywords, custom field values. Copies are never linked automatically. |
| PRJ-09 | Project deletion is only possible for archived projects by an administrator, requires typing the project code to confirm, shows the object counts to be removed, and is audited. If links exist, the TO side is not affected. |
| PRJ-10 | Project dashboard : case count by status, coverage , latest executions summary, open builds, plans in progress, trend of pass rate. When linked, a compact "Automation" tile shows linked TO Project health (last TO Execution result, linked release status). |

#### 7.1.2 Home

| ID | Requirement |
|---|---|
| HOME-01 | The TM home shows: my assigned executions , my recent items, projects I belong to with health indicators, announcements area for administrators. |

#### 7.1.3 Identifiers

| ID | Requirement |
|---|---|
| ID-01 | Every test case, requirement and plan receives a human-readable, immutable identifier of the form *PROJECTCODE-TYPE-NUMBER* (e.g. "SHOP-TC-0042"), unique per project and never reused after deletion. |
| ID-02 | Identifiers are searchable and are used in links, exports and reports. |

---

### 7.2 Users, Roles and Project Membership (extension of existing user management)

**Principle:** Test Management does **not** have its own user directory, login, SSO, password policy or user administration. It reuses the existing ones. The existing user management screens and user records are **extended with a small number of new fields** that carry the Test Management options. Nothing about how users are created, authenticated, disabled or deleted changes.

#### 7.2.1 Reused as-is

| Existing capability | Use in Test Management |
|---|---|
| Local accounts and forced password change at first sign-in | Same accounts; no separate TM credentials. |
| SSO (OIDC, SAML 2.0, LDAP/Active Directory) | Same providers; users arriving through SSO get TM access by the rules in 7.2.4. |
| User administration screens (create, edit, disable, delete, reset) | Same screens, with the extra TM section described below. |
| Sessions, sign-out, security settings | Same. |
| Audit trail | Same; TM changes to user options are audited there. |
| Disabled or deleted users | A disabled user cannot sign in to either workspace; a deleted user's TM history stays attributed to their name (display name retained, as for TO history). |

#### 7.2.2 New fields on the user record

Shown only when the Test Management module is on, in a clearly separated section "Test Management" on the existing user edit page (and as optional columns in the user list):

| Field | Values | Meaning |
|---|---|---|
| Test Management access | Yes / No | Whether the user may enter the Test Management workspace. Default: No for existing users, configurable default for new users. |
| Test Orchestrator access | Yes / No | Whether the user may enter the Test Orchestrator workspace. Default: Yes for existing users (no change to current behaviour). |
| Test Management role | Test Manager, Test Designer, Tester, Viewer | The user's default role in Test Management (see 7.2.3). Applies to every project the user is a member of unless a project-specific role is set. |
| Default workspace | Test Management / Test Orchestrator / Last used | Optional per-user override of the system default (WS-03). |
| Notification preference for assignments | In-app / In-app + e-mail / None | Used by Assignments. |

The existing **Admin** role of the user record keeps its meaning and automatically implies full rights and access to both workspaces. The existing **Test Manager** role automatically maps to the Test Management role "Test Manager" (the Test Management role field is then fixed and shown read-only), so existing users need no extra work.

#### 7.2.3 Roles (similar to existing roles)

| Role | Origin | Intent |
|---|---|---|
| **Admin** | Existing | Everything, including module switching and system settings. |
| **Test Manager** | Existing | Create and manage projects, plans, builds, links; manage specification. |
| **Test Designer** | New value | Create and edit specification, requirements, keywords; no plan or link management. |
| **Tester** | New value | Execute assigned or planned tests, add evidence, raise issues; read specification. |
| **Viewer** | New value | Read-only access including reports. |

The permission matrix is in Section 12. The three new values are added to the existing role selection of user management; they grant no rights in the Test Orchestrator workspace (a user with only a new value has the Test Orchestrator access field set to No by default).

#### 7.2.4 Requirements

| ID | Requirement |
|---|---|
| ACC-01 | The Test Management role on the user record is the user's **default role in all projects they belong to**. A project owner or Test Manager may override it **for a single project** (project membership with a different role). A user may therefore hold different roles in different projects. |
| ACC-02 | There are no custom roles and no separate permission editor in version 1. Rights follow the fixed matrix in Section 12. |
| ACC-03 | The two access fields (Test Management access, Test Orchestrator access) decide whether the workspace switch and each workspace are available to the user (WS-02, WS-06). The right to create and remove links belongs to the roles Admin and Test Manager. |
| ACC-04 | A project owner can manage membership of the project without being a system administrator, but cannot change the user's system-level fields (access flags, default role). |
| ACC-05 | Project visibility: Private (members only) or Internal (any user with Test Management access can see the project in read-only mode). |
| ACC-06 | Turning a module off hides its fields on the user record; stored values are retained and reappear when the module is turned on again. |
| ACC-07 | Linking a project does **not** grant or alter permissions on the other side. A user needs rights in each workspace for each object. Cross-workspace views show a placeholder ("You do not have access to the linked item") instead of leaking details. |
| ACC-08 | **Bulk edit:** administrators can select several users in the existing user list and set Test Management access, Test Management role or default workspace in one action, with a confirmation showing the count. |
| ACC-09 | **User import** (existing import mechanism, if present) and the user list export include the new fields. Missing values fall back to the defaults in 7.2.2. |
| ACC-10 | **Last-admin protection:** a change that would remove the last user able to administer modules is blocked, as for existing administrators. |

#### 7.2.5 SSO and directory mapping

| ID | Requirement |
|---|---|
| ACC-20 | The existing SSO and directory group/claim mapping is **extended** with the new fields: an administrator can map an identity-provider group or claim to Test Management access, Test Orchestrator access and Test Management role. Existing mappings remain untouched. |
| ACC-21 | At first sign-in via SSO (just-in-time provisioning), a new user receives the access flags and role that the mapping yields; if no mapping matches, the system defaults from 7.2.2 apply (typically no Test Management access, so an unmapped user gets nothing new). |
| ACC-22 | If mapping is configured to be authoritative, the values are re-evaluated at each sign-in and the fields appear read-only on the user page with the text "managed by identity provider", exactly like other mapped attributes today. |
| ACC-23 | Project memberships are managed inside Test Management and are not derived from identity-provider groups in version 1. |

---

### 7.3 Test Specification

#### 7.3.1 Suite tree

| ID | Requirement |
|---|---|
| SPEC-01 | A project has one **specification tree**: root → test suites (nestable to unlimited depth, practical UI limit documented, default tested to 10 levels) → test cases. |
| SPEC-02 | Suites have name, description (rich text limited to safe formatting), order. |
| SPEC-03 | Operations: create, rename, move (also by drag-and-drop), copy (with or without contained cases), reorder, delete (delete requires empty or explicit "delete with contents"; items used in executions are protected, see SPEC-30). |
| SPEC-04 | Tree can be filtered by keyword, status, importance, execution type, owner, free-text, requirement coverage. Filtering shows matching nodes with their ancestors. |
| SPEC-05 | Tree view shows case count per suite and status icons. |

#### 7.3.2 Test case

| Attribute | Rules |
|---|---|
| Identifier | System-generated, immutable (ID-01). |
| Title | Required, max 255 characters. |
| Summary / objective | Rich text (safe subset). |
| Preconditions | Rich text. |
| Steps | Ordered list; each step has *action* and *expected result* (rich text), optional attachment. |
| Importance | High / Medium / Low. |
| Execution type | **Manual**, **Automated**, or **Both**. (Automated-only cases are not executable in Manual Execution; their results come from TO via Result Intake.) |
| Estimated duration | Minutes, optional. |
| Status | Draft, Ready for review, In review, Rework, Approved, Obsolete, Future. |
| Owner / author | User. |
| Keywords | Via Keywords. |
| Requirements | Via Requirements. |
| Custom fields | Via Custom Fields. |
| Version | Integer, see 7.3.3. |
| Automation reference | Via Link Bridge (Section 8.4). |

| ID | Requirement |
|---|---|
| SPEC-10 | Create, edit, copy, move, delete (see SPEC-30), reorder test cases. |
| SPEC-11 | Step editor allows add, remove, reorder (drag or arrows), duplicate step, bulk paste of steps from a simple table form. |
| SPEC-12 | Shared (reusable) steps are **not** part of version 1; copying and pasting steps between cases is sufficient. |
| SPEC-13 | Bulk operations on selected cases: change importance, status, execution type, owner, add/remove keywords, move, delete. Each bulk operation shows a confirmation with the count. |
| SPEC-14 | A test case can be **created from a template**: administrators define case templates (pre-filled preconditions, step skeleton, custom field defaults). |

#### 7.3.3 Versioning

| ID | Requirement |
|---|---|
| VER-01 | Editing an *Approved* case (or any case already used by an execution) creates a **new version**; the previous version is kept read-only. Editing a Draft case may modify in place (administrator setting: "always create a version"). |
| VER-02 | Each version stores author, timestamp, change note (required when creating a new version from an approved case, configurable). |
| VER-03 | The UI shows version history and a **side-by-side comparison** of any two versions (field-level and step-level differences highlighted). |
| VER-04 | Test plans pin a **specific version** of each case at the time the case is added; a notification marks plan entries whose case has a newer version ("newer version available") and a user can update the pin deliberately. |
| VER-05 | Executions always reference the version that was run and are never rewritten. |

#### 7.3.4 Review workflow

| ID | Requirement |
|---|---|
| REV-01 | Status transitions are controlled: Draft → Ready for review → In review → Approved or Rework; Approved → Obsolete; any → Future. Transition rules are administrator-configurable in module settings (which roles may perform which transition). |
| REV-02 | Reviewers can add review comments (stored with the version). |
| REV-03 | Optionally (setting) only Approved cases may be added to a plan. |

#### 7.3.5 Deletion protection

| ID | Requirement |
|---|---|
| SPEC-30 | A case that has been executed, or is in a plan, cannot be hard-deleted. The user may set it to **Obsolete**, which hides it from default views and from new plans while preserving history. Administrators may hard-delete only after an explicit warning listing the executions that will be removed. |

---

### 7.4 Requirements

| ID | Requirement |
|---|---|
| REQ-01 | A project has a **requirement tree**: requirement groups (containers) and requirements. |
| REQ-02 | Requirement attributes: identifier, title, description, type (Functional, Non-functional, Constraint, Interface, Other — administrator editable list), status (Draft, Valid, Implemented, Not testable, Obsolete), priority, owner, optional external reference (free text or URL), version. |
| REQ-03 | Requirements are versioned analogously to test cases (VER-01…VER-03). |
| REQ-04 | **Traceability:** many-to-many assignment between requirements and test cases, done from either side (assign case to requirement, or requirement to cases) including bulk assignment of a whole suite to a requirement. |
| REQ-05 | **Coverage views:** per requirement (assigned cases, latest result), per project (covered / uncovered / not testable counts), and "uncovered requirements" list. Coverage by *execution result* is computed against a selected test plan and build. |
| REQ-06 | The test case form shows a "Requirements" section, the tree can be filtered by coverage, and the reports include requirement coverage. |
| REQ-07 | Optional **automatic test case generation**: for selected requirements, create one placeholder test case (Draft) each in a chosen suite, pre-linked to the requirement. |
| REQ-08 | Import/export of requirements through Import/Export (CSV and a documented structured XML/JSON format). |

---

### 7.5 Keywords and Tags

| ID | Requirement |
|---|---|
| KW-01 | Keywords are defined per project (name unique, optional description). |
| KW-02 | Keywords can be assigned to test cases and  requirements, singly or in bulk. |
| KW-03 | Keywords can be renamed (all uses follow), merged (two keywords become one) and deleted (with usage count shown). |
| KW-04 | Keywords can be used as filters in the tree, in plan building, in execution filters and in reports. |
| KW-05 | System-level **keyword templates** (admin) can be applied to new projects. |

---

### 7.6 Custom Fields

| ID | Requirement |
|---|---|
| CF-01 | Administrators define custom fields with: name, label, type, applies-to object types, enabled-in-projects, required (yes/no), display order, optional default. |
| CF-02 | Supported types: single-line text, multi-line text, number, decimal, date, checkbox, single-select list, multi-select list, e-mail, URL. |
| CF-03 | Applicable objects: test suite, test case, requirement, test plan, build, execution (execution-time fields appear in the execution form). |
| CF-04 | Fields are available per project via a project-level assignment ("use this field in this project"). |
| CF-05 | Changing a field's type is blocked once values exist; instead the field can be retired and a new one created. Retired fields stay visible in history. |
| CF-06 | Custom field values are included in exports, imports (by field name) and, where sensible, in report filters. |

---

### 7.7 Platforms

| ID | Requirement |
|---|---|
| PLAT-01 | Platforms are defined per project (name, description); a system-level template list can seed new projects. |
| PLAT-02 | A test plan can have zero or more platforms. If a plan has platforms, every plan entry is executed **once per platform**, and each (case, platform, build) combination has its own result. |
| PLAT-03 | The execution screen and reports can be filtered and grouped by platform; a matrix report (cases × platforms) is provided. |
| PLAT-04 | Platforms may be added to a plan later; the resulting new "not run" entries are created for existing cases. Removing a platform from a plan is blocked if executions exist (it may be deactivated instead). |

---

### 7.8 Test Plans

| ID | Requirement |
|---|---|
| PLAN-01 | A **test plan** belongs to one project. Attributes: identifier, name, description, status (Draft, Active, Completed, Archived), planned start/end, owner, optional platforms, optional custom fields. |
| PLAN-02 | **Adding cases:** from the specification tree by selecting suites or cases, with keyword/status/importance filters; adding a suite adds all (filtered) cases it contains. Case versions are pinned (VER-04). |
| PLAN-03 | Plan entries have an execution order (default: specification order; user-reorderable) and an optional urgency. |
| PLAN-04 | **Removing** a case from a plan is blocked when it has executions, unless a user with sufficient rights chooses "Remove and keep history as detached" (history stays, entry no longer counts in progress). |
| PLAN-05 | **Plan copy:** copy a plan with (a) cases only, (b) cases and builds, (c) cases, builds and assignments. Results are never copied. |
| PLAN-06 | **Plan completion:** closing a plan makes it read-only; reopening requires Test Manager rights and is audited. |
| PLAN-07 | **Progress** is shown per plan: not run / passed / failed / blocked / skipped counts and percentages, by suite, by platform, by build. |
| PLAN-08 | A plan can be **linked** to a TO Test Plan (Section 8.3). |

---

### 7.9 Builds

| ID | Requirement |
|---|---|
| BLD-01 | A build belongs to one test plan. Attributes: name (unique within plan), description, release date, state (Open, Closed), optional version label of the product under test. |
| BLD-02 | Results are always recorded against a build. Only Open builds accept new executions; closing a build locks its results. Reopening requires Test Manager rights. |
| BLD-03 | When a new build is created, the user can choose to **carry forward** the last result per case as an informational "previous result" (shown in the execution screen but not counted as a result for the new build). |
| BLD-04 | Reports can compare builds (per case: result in build A vs. build B; regressions highlighted). |
| BLD-05 | A build can be **linked** to a TO release or to a TO Execution set (Section 8.5). |

---

### 7.10 Manual Execution

#### 7.10.1 Execution screen

| ID | Requirement |
|---|---|
| EXE-01 | The **execution view** shows a tree/list of the plan's cases (for the chosen build and platform) with status icons, filters (status, assignee, keyword, importance, suite, text) and a run panel for the selected case. |
| EXE-02 | The run panel shows: case title, preconditions, steps with expected results, previous result(s), attachments, requirement references, custom execution fields and a notes box. |
| EXE-03 | **Result statuses:** Not run, Passed, Failed, Blocked, Skipped (administrator may add custom statuses mapped to one of the base categories for reporting). |
| EXE-04 | **Step-level results**: each step can be marked passed/failed/blocked/skipped with an actual-result note and an attachment. The case result may be set manually or derived: any failed step → Failed (setting: "derive case result from steps"). |
| EXE-05 | Results are recorded with executing user, timestamp, build, platform, case version, duration (optional manual entry or auto timer), notes. |
| EXE-06 | **Bulk execution:** set the same result for several selected cases (e.g. "mark all in this suite as Passed") with a mandatory note; each case receives its own execution record. |
| EXE-07 | **Re-execution:** a new result for the same (case, build, platform) creates a new execution record; the latest one is the effective result; all earlier ones stay in history. |
| EXE-08 | **Edit/delete of results:** a user can correct their own latest result within a configurable grace period (default 30 minutes); later changes require Test Manager and are audited with old and new value; deletion of results is restricted to administrators. |
| EXE-09 | Evidence (screenshots, files, logs) attachable per execution and per step through Attachments. |
| EXE-10 | "Next not-run case" navigation, keyboard shortcuts for Passed/Failed/Blocked, and an unobtrusive autosave of notes prevent lost work. |
| EXE-11 | Automated and Both-type cases appear in the plan with their automated status (read-only here, from Result Intake) while a manual result can still be recorded for Both-type cases; results are labelled **Manual** or **Automated** everywhere. |
| EXE-12 | If an issue tracker connection is assigned to the project, on a Failed or Blocked result the user can link an existing issue or create a new one (Section 7.13). |

#### 7.10.2 Effective result rules

| ID | Requirement |
|---|---|
| EXE-20 | For (case, build, platform) the **effective result** is the most recent execution record. |
| EXE-21 | For a case that has both manual and automated results in the same build, the effective result follows the setting "Result precedence": *latest wins* (default), *manual wins*, *automated wins*, or *worst wins*. |

---

### 7.11 Assignments

| ID | Requirement |
|---|---|
| ASG-01 | Test Managers can assign plan entries (single, selection, whole suite) to a user, per build and platform. |
| ASG-02 | Optional assignment notice via the existing notification channel of the product (in-app; e-mail if configured). |
| ASG-03 | **"My assigned executions"** list on the TM home, filterable by plan, build, status, due date. |
| ASG-04 | **Workload report:** per user, assigned / completed / remaining, estimated remaining time (if estimates are present). |
| ASG-05 | Reassigning and unassigning are possible any time and audited. |
| ASG-06 | Optional due date per assignment, with overdue highlight. |

---

### 7.12 Attachments

| ID | Requirement |
|---|---|
| ATT-01 | Files can be attached to test cases, steps, requirements, plans, builds, executions and execution steps. |
| ATT-02 | Allowed file types and maximum size are configurable (defaults: common documents, images, text, logs, archives; blocklist for executables). |
| ATT-03 | Files are stored on the storage destination configured for TM attachments (ARC-12) with metadata in the database; each file has name, size, type, checksum, uploader, time, optional description. |
| ATT-04 | Uploads are scanned for type and size on the server (content-type sniffing, not just file extension). |
| ATT-05 | Images show inline thumbnails; downloads are always delivered as attachments with safe headers. |
| ATT-06 | Retention for execution evidence follows a separate retention period setting. When evidence is pruned, the record shows "evidence removed by retention policy". |

---

### 7.13 Issue Tracker Integration

| ID | Requirement |
|---|---|
| ISS-01 | Administrators configure one or more **issue tracker connections** (name, type, base URL, credential reference by name only — secrets are never shown or stored in the setting itself, consistent with existing credential handling). |
| ISS-02 | A project is assigned one connection. |
| ISS-03 | From an execution, the user can **link an existing issue** (by ID) and, if the tracker type supports it, **create a new issue** pre-filled with case title, steps, actual result, build, platform and a back-link. |
| ISS-04 | Linked issues are shown on the execution, the case and in reports (issue ID, summary, status if the tracker provides it). |
| ISS-05 | Supported tracker types for version 1: a **generic webhook/REST adapter** configurable by templates (create/lookup URL patterns, field mapping) and a plain **"link only" mode** that only builds URLs from a pattern. Adapter interface is defined so further types can be added as Python plugins. |
| ISS-06 | Tracker outages never block execution: failures are shown as warnings, the link is stored, and sync retries are logged. |
| ISS-07 | The same tracker connection concept is exposed to the TO workspace's TO Executions only via Link Bridge (optional, Section 8.6). |

---

### 7.14 Reports and Metrics

| ID | Report | Description |
|---|---|---|
| REP-01 | Plan status | Counts and percentages by status; by suite, platform, build, tester; optional trend over time. |
| REP-02 | Test case overview | Case list with latest result per plan/build, filterable and sortable. |
| REP-03 | Failed / blocked cases | For a plan and build, with notes and linked issues. |
| REP-04 | Not run cases | Remaining work, optionally by assignee. |
| REP-05 | Build comparison | Result differences between two builds, regressions highlighted. |
| REP-06 | Requirements coverage | (Requirements) coverage and result by requirement. |
| REP-07 | Traceability matrix | Requirements × cases with results. |
| REP-08 | Platform matrix | (Platforms) cases × platforms. |
| REP-09 | Tester workload and productivity | (Assignments) |
| REP-10 | Execution history | Full history per case with versions and evidence references. |
| REP-11 | Test specification document | Printable/HTML export of the specification (selected suites), including steps and optional requirements. |
| REP-12 | Automation coverage | (Link Bridge) share of cases with a linked automated test, and their latest automated result. |
| REP-13 | Release readiness | (Link Bridge) per linked release: manual and automated results combined (Section 8.5). |

| ID | Requirement |
|---|---|
| REP-20 | All reports are viewable in the browser, filterable, and exportable as CSV and single-file HTML (existing reporting facility) and printable. |
| REP-21 | Reports respect permissions and exclude data of a module that is off (OFF-07). |
| REP-22 | Reports can be **saved** with their filters as named presets per project and, optionally, scheduled for e-mail delivery if the platform's schedule and mail facilities are configured. |
| REP-23 | Aggregation is computed on the server in Python; large projects (target in Section 13) must render the main dashboards within the stated performance goals, using indexed queries and optional cached summaries that refresh on result change. |

---

### 7.15 Import and Export

| ID | Requirement |
|---|---|
| IMP-01 | **Export** (selected suites/cases, requirements, plans, executions, keywords, platforms, custom field definitions) into: CSV (tabular), and a documented, versioned **structured exchange format** (JSON and XML) that contains the full object graph, including versions, and is described in an appendix schema document delivered with the product. |
| IMP-02 | **Import** supports the same formats. Every import has a **preview step** showing what will be created, updated, skipped and any errors, then an explicit **confirm step** (mirrors the existing result-import behaviour). |
| IMP-03 | Import duplicates policy per run: create new, update existing by identifier, skip existing. |
| IMP-04 | Import is atomic per run (all or nothing) by default, with an "import valid rows only" option and a downloadable error report. |
| IMP-05 | Large imports run as a **background job** with progress visible in the UI and written to the Operational log. |
| IMP-06 | Export/import of **results** (executions) is supported to allow migration of historic data; imported results are labelled with their source and are never mixed with natively recorded ones silently. |
| IMP-07 | A **round-trip guarantee**: exporting a project and importing it into an empty project yields identical content (except system-generated identifiers when requested "new identifiers"). |
| IMP-08 | Spreadsheet-style CSV templates are downloadable from the import dialog, with column explanations. |
| IMP-09 | Import of data from other test-management tools is done via the generic CSV format and documented column mapping, not via tool-specific parsers (keeps the product vendor-neutral). |

---

### 7.16 Search

| ID | Requirement |
|---|---|
| SRC-01 | Global search box in the TM workspace: by identifier (exact), title and text (case-insensitive substring; word-based when the database supports it). |
| SRC-02 | Scoped search inside a project tree, plan, requirement tree. |
| SRC-03 | Advanced filter builder (combine field conditions with AND/OR) with saveable filters (personal or shared in project). |
| SRC-04 | Results respect permissions and project membership. |

---

### 7.17 REST API

| ID | Requirement |
|---|---|
| API-01 | A token-based REST API (JSON) offers read and write access to projects, specification, requirements, plans, builds, executions and reports, honouring roles and enabled modules. |
| API-02 | Tokens are created by users for themselves (with expiry and optional read-only flag), shown once, stored hashed, revocable, and listed with last-use time. |
| API-03 | Rate limiting, pagination, filtering, and consistent error format. |
| API-04 | An OpenAPI description is generated and downloadable. |
| API-05 | The API for linking and result intake is the contract used by automation tools to submit manual or external results into Manual Execution (e.g. from a third-party runner), documented as a stable integration contract in the product docs. |
| API-06 | Endpoints of a module that is off respond with "module disabled" (OFF-02). |

---

## 8. Linking Test Management with Test Orchestrator (Link Bridge, Result Intake)

This is the central integration capability. Link Bridge makes **explicit, optional, reversible** connections between objects of the two workspaces.

### 8.1 Principles

| ID | Principle |
|---|---|
| LNK-01 | **Optional per object.** Nothing is linked automatically except where the user chooses "create counterpart". |
| LNK-02 | **Typed and directional where meaningful.** Each link has a type, a direction of data flow (if any), a state and a history. |
| LNK-03 | **No ownership transfer.** The TO object remains owned by TO and the TM object by TM; links reference, they do not move data. Deleting or archiving on one side never deletes the other side. |
| LNK-04 | **Visible on both sides** (Section 4.3), with permission-aware display (ACC-07). |
| LNK-05 | **Fail-safe.** If a linked object disappears (deleted/renamed/stale) the link is marked *broken* with a reason, and shown in a **Link health** view; nothing is silently dropped. |
| LNK-06 | **Audited.** Link creation, change, break, unlink and sync runs are written to Audit trail and Operational log. |
| LNK-07 | **Follows the modules.** If either module is off, all link UI and sync stop; link records stay stored and resume when both are on again (OFF-03, OFF-04). |

### 8.2 Project link

| ID | Requirement |
|---|---|
| LNK-10 | A TM Project can be linked to **at most one** TO Project; a TO Project can be linked to **at most one** TM Project (one-to-one, avoids ambiguity in rollups). |
| LNK-11 | Three ways to create the project link: (a) from a manual-only TM Project: "Link to Test Orchestrator project…" (pick a TO Project the user can access); (b) from a TO Project: "Create linked management project" (creates a new TM Project, pre-filled name/code, linked); (c) from a TO Project: "Link to existing management project…". |
| LNK-12 | **Unlink** at any time; data on both sides stays; all object-level links of this project pair become *detached* (kept as history, not active) after the user confirms the count. |
| LNK-13 | Re-linking the same pair restores detached links if their objects still exist (user chooses "restore" or "start fresh"). |
| LNK-14 | The project link is a precondition for all other object links: object-level links are only allowed between objects whose projects are linked. This guarantees consistent rollups. |
| LNK-15 | The project link carries **link settings**: which object types are linked (checkboxes: releases, test plans, test cases, executions), automatic or manual mode for each (Section 8.7), result-precedence override, and the TM user mapping rule for automated results. |

### 8.3 Mapping of concepts

| TM object | TO object | Link kind | Cardinality | Typical meaning |
|---|---|---|---|---|
| TM Project | TO Project | Project link | 1 : 1 | Same product under test. |
| TM Build / (TM Plan + Build set) | TO Release | Release link | many : 1 (several TM builds can map to one release; one TM plan can serve several releases through different builds) | The manual test effort that belongs to a release. |
| TM Test Plan | TO Test Plan | Plan link | 1 : many and many : 1 allowed | Manual plan complements automated plan for the same goal. |
| TM Test Case | TO Test Case (discovered test) | Automation link | 1 : many and many : 1 allowed | Manual description with its automated implementation(s). |
| TM Test Suite | TO Suite / Collection | Structure link | 1 : 1 (optional) | Structure alignment; enables suite-level automation coverage. |
| TM Execution | TO Execution (and its TestResult rows) | Result link | 1 : 1 per TestResult | An automated result represented as a TM result. |

### 8.4 Test case ↔ TO test case (Automation link)

| ID | Requirement |
|---|---|
| LNK-20 | In the TM test case form (project linked, both modules on) an **Automation** section lists linked TO Test Cases with their discovered path, last result and last run time. Actions: Link…, Unlink, Open in Orchestrator. |
| LNK-21 | **Link…** shows a searchable picker of TO Test Cases of the linked TO Project (by name, path, suite), with already-linked ones marked. Multi-select allowed. |
| LNK-22 | **Create from automation:** from the TO workspace test inventory, select discovered tests and choose "Create management test cases". One TM Test Case (execution type = Automated) is created per selected test in a chosen TM suite (or mirrored suite structure), pre-linked, with title taken from the TO test name and a description stating the origin. |
| LNK-23 | **Mark as automated:** linking at least one TO Test Case to a Manual case offers to change its execution type to *Both* (or *Automated*); the user decides. |
| LNK-24 | **Stale handling:** when TO marks a member as stale/unresolved (existing behaviour), the link becomes *Broken – automation missing*; the TM case shows a warning badge; reports list such cases. |
| LNK-25 | **Auto-match (assistant):** on request, TM proposes matches between unlinked TM cases and TO tests (by identifier tag in the test name or by name similarity). Proposals are reviewed in a list with confidence level and accepted individually or in bulk. Never applied without confirmation. |
| LNK-26 | **Identifier tagging:** optionally, the TM case identifier can be shown in the TO test inventory (read-only column) so automation engineers can reference it in test names for reliable matching. |
| LNK-27 | **Automation coverage metrics** (REP-12) are computed from these links: cases with ≥1 active automation link ÷ cases eligible for automation (execution type ≠ Manual-only-by-design flag). A case can be flagged **"Not automatable"** with a reason to be excluded from the denominator. |

### 8.5 Releases and builds

| ID | Requirement |
|---|---|
| LNK-30 | A **TO Release** can be linked to one or more **TM Builds** (and implicitly their TM Plans) of the linked project. |
| LNK-31 | From the TO Release page: "Create/Link management build…" – picks or creates a TM Plan and Build named after the release (editable). |
| LNK-32 | **Release readiness view** (REP-13): for a linked release shows, side by side, automated results (from TO, scoped to the release's suites/collections) and manual results (from linked TM Builds), a combined verdict, open blockers, uncovered requirements , and the release lifecycle status. |
| LNK-33 | **Status propagation (optional, per project link):** when a TO Release changes to *released*, linked TM Builds can be automatically **closed**, and the reverse (closing all linked builds can raise a warning on the release but never changes release status automatically). Defaults: off. |
| LNK-34 | **Combined verdict rule** is configurable in the project link settings: *all must pass*, *manual and automated each ≥ threshold %*, or *manual verdict only* / *automated verdict only*. Default: all must pass; failed or blocked in either side → "Not ready". The verdict is advisory; it does not alter either side's own status. |
| LNK-35 | The **release scope** (TO) and **plan scope** (TM) may differ; the readiness view lists items present only on one side (e.g. a manual case not mapped to the release's automated scope) so gaps are explicit. |

### 8.6 Executions and result intake (Result Intake)

| ID | Requirement |
|---|---|
| LNK-40 | **Result link:** a TO Execution (with its per-test results) can be projected as **TM Execution records** for linked TM cases within a chosen TM Plan and Build. |
| LNK-41 | Projection modes (per project link): **Manual publish** (a user chooses a TO Execution and clicks "Publish to Test Management", picks plan and build, sees a preview of which cases will get which result) and **Automatic** (every finished TO Execution of linked tests within a linked release/plan is projected into the linked build). Default: Manual. |
| LNK-42 | **Status mapping** TO → TM: passed → Passed, failed → Failed, error → Blocked (setting: Failed), skipped → Skipped, cancelled/timeout → Blocked, unknown → no record. The mapping table is editable in link settings. |
| LNK-43 | A projected TM Execution record is marked **Automated**, carries the TO Execution identifier, attempt number, start/end time, duration, runtime/target, and a **deep link** to the TO result, report and artifacts (evidence is referenced, not duplicated, unless the setting "copy key artifacts into TM storage" is on). |
| LNK-44 | **Retries:** only the final attempt of a TO Execution is projected as the effective result; earlier attempts are listed in the record's detail as informational history. (Setting: project every attempt.) |
| LNK-45 | **Idempotence:** projecting the same TO Execution twice does not create duplicates; it updates the existing projection if the TO data changed (e.g. late attempt) and logs the change. |
| LNK-46 | **Unmapped results:** TO results with no linked TM case are listed in a "Not mapped" tab of the intake log with a one-click "Create management test case" or "Link to existing case" action. They never block the intake. |
| LNK-47 | **User attribution:** projected records are attributed to a configurable system actor ("Orchestrator", default) or to the user who triggered the publish, as set in link settings. |
| LNK-48 | **Direction of manual results into TO:** manual results are **not** pushed into TO executions in version 1 (TO stays the authority for automated runs). Instead, the TO release page shows the manual side through the readiness view. This avoids polluting TO history with non-automated outcomes. |
| LNK-49 | **Intake log:** every projection run lists counts (projected, updated, skipped, unmapped, errors) and is stored for audit; failures can be retried. |
| LNK-50 | **Triggering TO runs from TM** (optional, enabled per project link and requires TO permission "run"): a TM Test Plan with linked TO Test Plan can offer "Run automated part" which starts the linked TO Test Plan execution through the existing orchestration facilities and then follows the intake mode. The TM user must also hold execution rights on the TO side. |
| LNK-51 | **Plan link semantic:** linking TM Plan ↔ TO Test Plan means "these belong together"; the plan page shows both progress bars (manual and automated) and a combined progress. |

### 8.7 Synchronisation behaviour

| ID | Requirement |
|---|---|
| SYN-01 | Links are references; there is **no bulk data replication**. Display data (names, last result) is read live from the other side through service interfaces and cached for short, configurable time. |
| SYN-02 | Events that update link state: TO test becomes stale/removed, TO release status changes, TO Execution finishes, TO project archived, TM case obsolete/deleted, TM project archived/closed. Each event is handled by the module framework through internal events, not by polling tables across modules (MOD-04). |
| SYN-03 | A scheduled **Link health check** job (default daily; configurable) verifies all active links, marks broken ones, and writes a summary to the Operational log. Manual "Check now" per project link. |
| SYN-04 | **Conflict policy:** because data is never copied, no merge conflicts exist for definitions. The only duplicated fact is the projected result; its authority is the TO Execution and updates always flow TO → TM. |
| SYN-05 | **Archive/close effects:** archiving a TO Project or TM Project does not unlink; the link shows "counterpart archived". Closing a TM Build does not affect TO. |
| SYN-06 | **Permission mismatches** (user cannot see counterpart) show placeholders (ACC-07), never errors. |

### 8.8 Link management UI

| ID | Requirement |
|---|---|
| LNK-60 | **Link panel** on every linkable page in both workspaces (Section 4.3): list of links with type, counterpart name, state (Active, Broken, Detached), last verified time, actions. |
| LNK-61 | **Project link settings** page (TM Project settings → Links, and mirrored in the TO Project page): scope checkboxes, modes, mappings, precedence, verdict rule, system actor. Requires Test Manager and (for TO side parts) TO permission. |
| LNK-62 | **Link health** page per project: broken links by reason with bulk "Re-link", "Unlink", "Ignore" actions; counts also appear on the project dashboards. |
| LNK-63 | **Unlinked-objects views**: "TM cases without automation link" and "TO tests without management case". |
| LNK-64 | **Link history** for each link (created/changed/broken/restored/unlinked, by whom). |

### 8.9 Stand-alone behaviour (explicit requirement)

| ID | Requirement |
|---|---|
| STA-01 | The creation of a TM Project **never requires** the Test Orchestrator module or any TO Project. |
| STA-02 | With the Test Orchestrator module off, or in a manual-only project, **no** link-related elements, columns, reports (REP-12, REP-13) or settings appear, and no TO data is read. |
| STA-03 | The Test Management workspace must be usable by users who have **no** rights in the TO workspace (they do not see the switch, WS-06). |
| STA-04 | A manual-only project must never be affected by TO operations (e.g. TO Git re-discovery, stale marking, execution deletion or retention pruning). |
| STA-05 | An installation may run **Test Management without TO activity** (e.g. teams that only use TM) and, vice versa, the TO workspace without TM (Test Management off). |

---

## 9. Settings Overview

Settings are grouped under **System → Test Management** (admin) and project-level pages. All changes apply without restart (ARC-14).

| Level | Setting | Notes |
|---|---|---|
| System | Module toggles (Test Management, Test Orchestrator) | Section 6. |
| System | Default workspace for new users | Management / Orchestrator / last used. |
| System | Project code format rules | Length, allowed characters. |
| System | Defaults for new users (Test Management access, role, default workspace), SSO mapping of the new fields | Users, Roles & Membership (7.2). |
| System | Case status workflow and who may transition | Test Specification. |
| System | Versioning policy | Always version vs. version after approval. |
| System | Result statuses and custom statuses | Manual Execution. |
| System | Result precedence rule | EXE-21. |
| System | Edit grace period for own results | EXE-08. |
| System | Attachment types, size limit, storage destination, retention | Attachments. |
| System | Issue tracker connections, credential references | Issue Tracker Integration. |
| System | Custom field definitions | Custom Fields. |
| System | Keyword and platform templates | Keywords, Platforms. |
| System | Link health check schedule, display cache time | Link Bridge. |
| System | Status mapping defaults TO → TM | Result Intake. |
| System | API enablement, token default expiry, rate limits | REST API. |
| System | Notification channels for assignments | Assignments. |
| Project | Members and roles, visibility | Roles & Membership. |
| Project | Optional features hidden for this project | SET-11. |
| Project | Keywords, platforms, custom fields in use | Respective areas. |
| Project | Issue tracker connection | Issue Tracker Integration. |
| Project | Link settings (scope, modes, mappings, verdict rule, system actor) | Section 8.2 / 8.8. |
| Project | Report presets and schedules | Reports. |

---

## 10. Non-Functional Requirements

### 10.1 Performance (reference sizing)

| Dimension | Target |
|---|---|
| Projects | up to 500 |
| Test cases per project | up to 50,000 |
| Executions per project | up to 5,000,000 |
| Concurrent users | up to 100 |
| Specification tree open (first level + expand one suite of 1,000 cases) | ≤ 2 s |
| Execution screen load for a plan of 5,000 entries | ≤ 3 s |
| Project dashboard | ≤ 3 s (cached aggregates permitted) |
| Import of 10,000 cases | background job, progress shown, completes ≤ 10 min on reference hardware |
| Tree and list screens | always paginated or lazily loaded; no unbounded queries |

### 10.2 Security

| ID | Requirement |
|---|---|
| SEC-01 | All TM routes require authentication and per-request permission checks (role + project membership + module state). |
| SEC-02 | All user-entered rich text is sanitised against script injection; only a small safe subset of formatting is stored/rendered. |
| SEC-03 | CSRF protection on all state-changing requests; secure cookie settings as per existing deployment variables. |
| SEC-04 | File uploads validated (ATT-04); no execution of uploaded content; stored outside the web root. |
| SEC-05 | Secrets (issue tracker credentials, API tokens) are never displayed after creation; tokens stored hashed; credentials referenced by name from the existing credential store. |
| SEC-06 | Audit trail entries for: module switching, role/membership changes, link operations, project status/delete, result edits after grace period, imports/exports, token creation/revocation, version-affecting changes of approved cases. |
| SEC-07 | Exports respect permissions and include an audit entry. |
| SEC-08 | SQL access only through the data layer with parameterisation; no dynamic SQL from user input. |

### 10.3 Reliability and data integrity

| ID | Requirement |
|---|---|
| REL-01 | Multi-object operations (copy plan, bulk update, import, projection run) are transactional. |
| REL-02 | Concurrent edit protection on test cases, requirements and plans: optimistic locking with a clear "changed by someone else" message and a compare/merge-by-choice screen. |
| REL-03 | Backup/recover (existing CLI) cover TM database content and TM attachment storage. |
| REL-04 | Migrations are reversible where feasible and tested from the previous released schema, on SQLite and PostgreSQL. |

### 10.4 Usability and accessibility

| ID | Requirement |
|---|---|
| UX-01 | Consistent look with the existing UI; keyboard-operable execution flow; colour is never the only status indicator (icons and text labels too). |
| UX-02 | Target conformance: WCAG 2.1 AA for the main flows (specification editing, execution, reports). |
| UX-03 | UI language English; all UI texts, date/time/number formats go through the product's existing localisation approach so additional languages can be added. |
| UX-04 | Inline help text and empty-state guidance on every list ("Create your first test suite"). |

### 10.5 Observability

| ID | Requirement |
|---|---|
| OBS-01 | Operational log entries for import/export jobs, link health checks, projection runs, tracker calls, module toggles. |
| OBS-02 | A **Test Management health** panel in System: module states, link health summary, last runs of background jobs, queue sizes. |

### 10.6 Compatibility and upgrade

| ID | Requirement |
|---|---|
| CMP-01 | Existing TestOrchestrator installations upgrade with the Test Management module **off by default** (or on, by installer choice); with it off, there is no functional or visual change. |
| CMP-02 | No existing TO data, API contract or CLI behaviour changes unless both modules are on and a link is created. |
| CMP-03 | New TO-side UI elements (link panels, publish indicator) are additive and only visible when both modules are on. |

---

## 11. Logical Data Model (conceptual, no implementation detail)

Only entities and their key attributes and relationships. Names are conceptual; naming follows the product's conventions.

| Entity | Key attributes | Relationships |
|---|---|---|
| ModuleState | module id, enabled, changed by/at | — |
| TMProject | id, code, name, description, status, type (manual / linked), owner, visibility, dates, hidden-feature flags | has members, suites, requirements, plans, keywords, platforms; optional ProjectLink |
| User (existing, extended) | new fields: Test Management access, Test Orchestrator access, Test Management role, default workspace, assignment notification preference | — |
| ProjectMember | user, project, optional project-specific role (otherwise the user's default role applies) | user ↔ project |
| Suite | id, project, parent, name, description, order | contains suites, cases |
| TestCase | id, identifier, project, suite, execution type, importance, status, owner, not-automatable flag + reason, current version | has versions, steps (via version), keywords, requirement links, automation links, attachments |
| TestCaseVersion | case, version number, title, summary, preconditions, steps, author, time, change note | — |
| Step | version, order, action, expected result | — |
| Requirement / RequirementVersion | analogous to case | linked many-to-many to cases |
| Keyword | project, name, description | many-to-many to cases/requirements |
| CustomFieldDefinition / Value | definition (type, scope, required), value per object | — |
| Platform | project, name, description | many-to-many to plans |
| TestPlan | project, identifier, name, status, dates, owner | has entries, builds, assignments |
| PlanEntry | plan, case, pinned case version, order, urgency, detached flag | has executions |
| Build | plan, name, state, release date, version label | has executions |
| Execution | plan entry, build, platform, executed by, time, status, notes, duration, source (manual / automated), case version, step results | has attachments, issue links |
| StepResult | execution, step, status, actual result | — |
| Assignment | plan entry, build, platform, assignee, due date, assigned by | — |
| Attachment | owner object ref, name, size, type, checksum, uploader, storage ref, retention state | — |
| IssueTrackerConnection | name, type, base URL, credential reference, mapping templates | assigned to projects |
| IssueLink | execution/case, connection, external id, cached summary/status | — |
| ProjectLink | TM project, TO project, state, link settings, created by/at | has ObjectLinks |
| ObjectLink | project link, kind (release, plan, case, suite, execution), TM object ref, TO object ref, state (active / broken / detached), reason, last verified, history | — |
| IntakeRun / IntakeItem | project link, trigger, TO execution ref, counts; per item: mapped TM case, result, status mapped, error | — |
| SavedFilter / ReportPreset | owner, project, definition, shared flag | — |
| ApiToken | user, hashed secret, expiry, read-only, last used | — |

**Integrity rules**

- Identifiers are never reused.
- Deleting a suite/case with history is blocked (SPEC-30).
- An ObjectLink may only exist inside an active ProjectLink (LNK-14); unlinking the project detaches all.
- All cross-workspace references go through ObjectLink; no TM table has a hard foreign key into TO tables and vice versa, so either side can be switched off or archived independently.

---

## 12. Permission Matrix (default roles)

Legend: ● allowed, ○ not allowed, ◐ allowed on own items only. Rows of a module that is off are hidden.

| Capability | Admin | Test Manager | Test Designer | Tester | Viewer |
|---|---|---|---|---|---|
| Switch the two modules on/off, system settings | ● | ○ | ○ | ○ | ○ |
| Edit user fields, custom fields, tracker connections | ● | ○ | ○ | ○ | ○ |
| Create / archive projects | ● | ● | ○ | ○ | ○ |
| Manage project members | ● | ● (own projects) | ○ | ○ | ○ |
| Create/edit suites and cases | ● | ● | ● | ○ | ○ |
| Approve cases (review transition) | ● | ● | ◐ (not own) | ○ | ○ |
| Manage requirements | ● | ● | ● | ○ | ○ |
| Manage keywords, platforms | ● | ● | ● | ○ | ○ |
| Create/edit plans, builds | ● | ● | ○ | ○ | ○ |
| Assign executions | ● | ● | ○ | ○ | ○ |
| Execute tests, add evidence | ● | ● | ○ | ● | ○ |
| Correct own latest result (grace period) | ● | ● | ○ | ◐ | ○ |
| Correct others' results | ● | ● | ○ | ○ | ○ |
| Delete results | ● | ○ | ○ | ○ | ○ |
| Raise/link issues | ● | ● | ○ | ● | ○ |
| View specification, plans, results, reports | ● | ● | ● | ● | ● |
| Import / export | ● | ● | ● (spec only) | ○ | ○ |
| Create/remove links | ● | ● | ○ | ○ | ○ |
| Publish automated results to TM | ● | ● | ○ | ○ | ○ |
| Trigger TO runs from TM | ● | ● (needs TO right) | ○ | ○ | ○ |
| Create API tokens | ● | ● | ● | ● | ○ |
| View audit entries | ● | ○ | ○ | ○ | ○ |

---

## 13. Key User Journeys (acceptance walk-throughs)

### J1 — Manual-only project end to end (no connection)

1. Admin has turned on the Test Management module; user opens **Test Management** workspace.
2. Creates project "Webshop" (code SHOP). No TO Project is asked for.
3. Creates suites and 20 test cases, imports 100 more from CSV (preview, confirm).
4. Creates plan "Sprint 14", builds "Build 14.1", assigns cases to two testers.
5. Testers execute step by step, attach screenshots, mark failures with linked issues.
6. Manager views plan status and closes the build.
7. **Expected:** no automation-related UI appears anywhere; reports work; export round-trips.

### J2 — Linking an existing manual project later

1. Project SHOP exists as manual-only.
2. Manager opens Project → Links → "Link to Test Orchestrator project…", picks TO Project "Webshop-Auto".
3. Link settings default to manual mode, all kinds enabled.
4. Manager links 40 TM cases to discovered TO tests using the auto-match assistant (accepting high-confidence matches).
5. **Expected:** automation coverage report shows 40/120 cases; no existing TM data changed; unlinking later returns the project to manual-only appearance.

### J3 — Release readiness with manual and automated results

1. TO Release "R-3.2" exists. User opens it, chooses "Create/Link management build…", selects plan "Release 3.2 regression" and creates build "3.2-RC1".
2. Automated TO Execution finishes; user clicks "Publish to Test Management", previews, confirms.
3. Testers run the remaining manual cases in build "3.2-RC1".
4. User opens release readiness view.
5. **Expected:** combined verdict reflects both sides; items only present on one side are listed; no change to the TO release status; closing the TM build is possible independently.

### J4 — Switching modules off

1. Admin opens System → Modules and turns **Test Management** off.
2. **Expected:** confirmation dialog explains the effect; afterwards no Test Management element is visible and the product behaves as before. TM data and link records are retained.
3. Admin turns Test Management on again and turns **Test Orchestrator** off (with a warning about running and scheduled executions).
4. **Expected:** only the Test Management workspace is available, no switch is shown, all projects behave as manual-only, link panels are hidden; turning Test Orchestrator on again restores links and automation views exactly as before.

### J5 — Switching workspaces

1. User on a linked TM Project page presses the switch to **Test Orchestrator**.
2. **Expected:** lands on the linked TO Project's page ("Open counterpart"); returning goes back to the TM project; a user without TO rights does not see the switch.

### J6 — Automated test disappears

1. Git discovery in TO marks a linked test as stale.
2. **Expected:** link marked Broken – automation missing; TM case badge; Link health lists it; nothing is deleted on either side.

---

## 14. Delivery Phasing (recommendation)

| Phase | Content | Outcome |
|---|---|---|
| **1 — Foundation** | Module registry, System → Modules page with the two toggles, workspace switch, Core & Projects, Roles & Membership, Test Specification (without review workflow), Keywords, Search basics | Manual-only projects can be created and specifications maintained. |
| **2 — Execution** | Test Plans, Builds, Manual Execution, Attachments, core Reports, Import/Export (CSV) | Complete manual testing cycle. |
| **3 — Depth** | Requirements, Custom Fields, Platforms, Assignments, review workflow, version comparison, structured exchange format, Issue Tracker Integration | Feature-complete test management. |
| **4 — Bridge** | Link layer (project, case, plan, release links), link health, readiness view, Result Intake (manual publish, then automatic), REST API | Manual and automated testing unified. |
| **5 — Hardening** | Performance tuning to targets, accessibility audit, migration tests on both databases, documentation (user and admin manuals), API contract publication | Release candidate. |

Each phase must keep the product releasable: unfinished areas are simply not yet visible inside the Test Management module, and the module itself can stay off by default until the first complete phase ships.

---

## 15. Acceptance Criteria Summary (testable statements)

1. With the Test Management module off, a regression suite of the existing product passes unchanged and no TM element is visible.
2. A project can be created in TM without any TO Project; every Test Management area works for it, with no link elements shown.
3. Turning either module off hides all its UI and API; turning it on restores all data, including links. The last active module cannot be turned off.
4. With both modules on, the link layer is active; with either off, it is dormant and link records are retained.
5. The workspace switch appears only for users with both workspace rights and both modules on; deep links always land in the right workspace.
6. A manual-only project can be linked and unlinked without data loss on either side.
7. Linked objects display on both sides with permission-aware placeholders.
8. Publishing a TO Execution twice does not duplicate TM results.
9. A stale or deleted counterpart yields a Broken link, never data loss.
10. Executed cases cannot be hard-deleted by non-admins; history is immutable except via audited correction.
11. Export followed by import into an empty project reproduces the project content.
12. All audit-relevant actions listed in SEC-06 appear in the Audit trail.
13. Performance targets in 10.1 are met on reference hardware.
14. Upgrade of an existing installation succeeds on SQLite and PostgreSQL with Test Management off and later on.

---

## 16. Assumptions and Open Questions for the Product Owner

| # | Topic | Assumption used in this document | To confirm |
|---|---|---|---|
| 1 | Roles and users | Existing user management, SSO and Admin/Test Manager roles are reused; Test Designer, Tester and Viewer are added as role values, plus access flags and a default workspace on the user record. No custom roles. | Are fewer/more roles wanted? Should SSO also drive project membership later? |
| 2 | One-to-one project link | A TM Project links to at most one TO Project and vice versa. | Is multi-project linking (e.g. one TM project for several TO projects) needed? |
| 3 | Direction of results | Results flow TO → TM only; manual results are not written into TO. | Should TO show manual results natively (e.g. in release progress)? |
| 4 | Default installation state | Test Management is off by default on upgrades, on for fresh installs. | Preferred default? |
| 5 | Issue trackers | Generic adapter + link-only mode in version 1. | Which concrete trackers matter first? |
| 6 | Rich text | Limited safe subset, no raw HTML. | Is a Markdown input preferred? |
| 7 | Languages | English only at first. | Additional languages (e.g. Hungarian) planned? |
| 8 | Shared steps / test case reuse | Not in version 1. | Required early? |
| 9 | Notifications | In-app, e-mail only if configured. | Chat integrations needed? |
| 10 | Test case ↔ TO test cardinality | Many-to-many allowed. | Restrict to 1:1 for simplicity? |
| 11 | TO-triggered runs from TM | Optional (LNK-50) and permission-gated. | Keep in scope for phase 4 or postpone? |
| 12 | Terminology in UI | "Test Management" / "Test Orchestrator" workspace names. | Final naming and branding. |

---

*End of document.*
