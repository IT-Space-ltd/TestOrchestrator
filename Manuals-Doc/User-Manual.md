# Arktos Cryosphere 2.9.0 — User Manual

Applies to **Arktos Cryosphere 2.9.0** — the combined Arktos Firn
automation-orchestration workspace and the Arktos Drumlin
test-management workspace. It covers framework projects and discovery,
manual and automated execution, collections, reporting and evidence,
SSO sign-in, CI result ingestion, cross-project copy, electronic
signatures, audit review, baselines, XML exchange, and automation
linkage.

> **2.9.0 complete manual overhaul.** Every image embedded in this
> manual was recaptured or regenerated from the current 2.9.0 interface
> on 2026-12-27. No pre-overhaul screen capture is intentionally reused.
> Terminal and report renderings used as evidence are labelled as
> generated examples; application pages are browser captures of the
> current build. Provenance and SHA-256 digests are recorded in the
> Screenshot Index and checked by the documentation regression tests.

Application screens show the **user's point of view** — normally the
synthetic non-administrator Test Manager account used by the capture
pipeline. Administrator-only pages appear only where the surrounding
text explicitly says that an administrator performs the step. All
people, projects, credentials, repositories, licences, workers, and
result data are documentation fixtures; no real secret or customer
value appears in a frame.

---

## Contents

- [1. Introduction](#1-introduction)
- [2. Projects and repositories](#2-projects-and-repositories)
- [3. Frameworks and framework projects](#3-frameworks-and-framework-projects)
- [4. Discovery and inventory](#4-discovery-and-inventory)
- [5. Running tests](#5-running-tests)
- [6. Step by step — suites, releases, and schedules](#6-step-by-step-suites-releases-and-schedules)
- [7. Connecting runtimes and running tests](#7-connecting-runtimes-and-running-tests)
- [8. Historical-result import](#8-historical-result-import)
- [9. Reports and evidence](#9-reports-and-evidence)
- [10. Fixture and licensed-software boundary for these screenshots](#10-fixture-and-licensed-software-boundary-for-these-screenshots)
- [11. Your first run — step by step](#11-your-first-run-step-by-step)
- [12. Troubleshooting](#12-troubleshooting)
- [13. Frequently asked questions](#13-frequently-asked-questions)
- [14. Glossary](#14-glossary)
- [15. Unified Test tab and product collections](#15-unified-test-tab-and-product-collections)
- [16. Reports, sharing, schedules, and exports](#16-reports-sharing-schedules-and-exports)
- [17. Signing in with SSO](#17-signing-in-with-sso-when-configured)
- [18. Pushing test results from CI systems](#18-pushing-test-results-from-ci-systems)
- [19. Arktos Drumlin workspace](#19-arktos-drumlin-workspace)

## 1. Introduction

### 1.1 What Arktos Cryosphere does

Arktos Cryosphere is a self-hosted portal that schedules, dispatches,
and records automated test runs for Katalon, Python, JavaScript/browser, API, BDD, and compiled test projects:

- It checks out a bound Git repository, discovers framework-specific
  test content, and launches selected suites, collections, or source
  items through the runtime registered for that framework.
- Execution is delegated through **Buildbot** to registered
  **execution targets**, so tests run on the machine that owns the
  required framework runtime — KRE, Python, Node.js, an API-collection
  runner, or a compiled-test environment.
- Results — JUnit outcomes, logs, screenshots, and native Katalon
  reports — are collected back and stored as **evidence** attached to
  a durable **execution** record.
- **reportingLabs** generates a browsable HTML report per execution
  from the stored results.
- Katalon results that were produced elsewhere (an older CI job, a
  teammate's machine, an archive) can be **imported** into history
  with full provenance instead of re-run. Other frameworks normally
  arrive through live execution or the CI result-ingestion API.

### 1.2 Components and their responsibilities

| Component | What it does for you | Example |
|---|---|---|
| **Arktos Cryosphere portal** | The web page and API you use. It keeps projects, Git bindings, users, the execution database, evidence, and reports. It also gives authenticated users the worker installer and the Linux worker archive. | You open `https://tests.example.com`, choose a suite, and press **Run**. |
| **Buildbot master** | The bundled job dispatcher (v4.3.0). The portal hands it a job; the master hands that job to the chosen runner. Its REST API listens only on the portal machine itself. | You do not open it directly. The portal uses it after you press **Run**. |
| **Execution target** | The machine that really runs the tests: a worker on the controller, a remote Windows/Linux `buildbot-worker`, or a host reached over SSH. An administrator manages these in Administration → Settings → Workers & runtimes. | A Windows worker runs a pytest suite while you watch the execution page. |
| **KRE** | Katalon Runtime Engine — the licensed program that runs Katalon tests. It must be installed and licensed **on the worker/host** where the suite runs. Arktos Cryosphere starts it; it does not license it. | `katalonc` runs on the worker and writes the result files. |
| **reportingLabs** | The bundled report generator (vendored, MIT). It turns stored results and evidence into one static HTML report for each execution. | You open an execution and choose the HTML report. |

The portal never executes tests itself when a remote runtime is
selected — the target does. The portal orchestrates, records, and
serves the results.

### 1.3 Live execution vs. historical-result import

Two paths create execution records:

- **Live execution** — a suite or collection is dispatched now: the
  worker checks out the bound revision, runs the selected framework,
  and returns results and evidence. Use this to *run* tests.
- **Result import** — an existing `Reports/` tree inside the bound
  repository is scanned at a chosen revision; matching JUnit output
  becomes imported executions with provenance (source commit, run
  directory, parser). Use this to *adopt* results that already exist.
  Importing cannot invent evidence that is not in the result files —
  it stores what is there and reports what is missing.

### 1.4 Signing in

Open the portal URL your administrator gives you (for example
`https://tests.example.com/`). You land on the sign-in page.

![Sign-in page](Screenshot-Doc/user/login.png)

- On a **fresh installation** a bootstrap account `Admin`/`Admin`
  exists. The first sign-in with it is forced directly to the
  password-change form — you cannot navigate anywhere until a strong
  password (at least 12 characters) replaces the temporary one.

  ![Forced bootstrap password change](Screenshot-Doc/admin/install-bootstrap.png)
- Until the administrator marks setup complete and enables external
  access, the portal only accepts connections from the machine it
  runs on (loopback). If you get an unexpected `403`, ask your
  administrator — this is the intended gate, not an error.
- The portal only answers under its configured host names. Bookmark
  the address you were given rather than a raw IP.

Sign out with the sign-out control in the sidebar footer.

### 1.5 Roles and permissions

Four roles exist. The sidebar shows only what your role may use.

| You want to… | Admin | Test Manager | Tester | PO |
|---|---|---|---|---|
| sign in and look at dashboards, projects, executions, and reports | ✓ | ✓ | ✓ | ✓ |
| start a suite or collection now | ✓ | ✓ | ✓ | — |
| import results that were produced somewhere else | ✓ | ✓ | — | — |
| change projects, bindings, or schedules; delete executions | ✓ | ✓ | — | — |
| use system pages such as settings, users, workers, credentials, network, audit, and logs | ✓ | — | — | — |

Examples: a **Tester** can start a test run but cannot change the
schedule. A **PO** can read the report but cannot start the run. Only an
**Admin** can add a worker or change network settings.

Passwords must be at least 12 characters. An administrator can reset
your password to a temporary value — you will be forced to replace it
at next sign-in (`must_change_password`).

### 1.6 Navigation

The left sidebar is the whole application:

- **Dashboard** — live tile overview (projects, active/queued
  executions, 30-day outcomes, worker eligibility) plus outcome and
  duration charts.
- **Projects** — your projects; each leads to bindings, discovered
  inventory, suites, schedules, imports, and releases.
- **Executions** — the global execution history with filters.
- **Administration** (administrators only) — a collapsible menu with a
  nested **Settings** submenu grouped into General, Drumlin and Firn
  sections plus Audit, Operational Logs, Third-party notices & licences,
  Changelog, Licence, and About directly beneath it.

The About page shows the product, company, version and build, plus a
concise explanation of the Cryosphere, Drumlin and Firn names. It also
shows whether each module is currently enabled or disabled.

On desktop widths, long sidebar navigation scrolls independently of the
main content. When JavaScript is available, the sidebar keeps its scroll
position across page navigation so deep Administration, Settings and
project entries remain in view; main-content scrolling, print output and
no-JavaScript use keep their normal browser behavior.

In both project workspaces, data-heavy working screens — lists, tables,
trees, detail and report pages — use the available content width rather
than a narrow reading column, and object editors use the wider layout.
Only small handoff, status and confirmation screens remain deliberately
narrow.

Operational Logs are administrator-only, read-only evidence records.
Security-category and critical entries participate in a per-category hash
chain that starts with a documented chain-start record; administrator-controlled
retention is archive-first and legal-hold aware. The Administrator Manual
describes the chain verification, residual anchoring limits and retention
controls in detail.

![Dashboard](Screenshot-Doc/user/dashboard.png)

---

## 2. Projects and repositories

A **project** groups everything about one test codebase: its Git
binding(s), discovered inventory, executions, schedules, imports, and
report publication.

![Projects list](Screenshot-Doc/user/projects.png)

### 2.1 Creating a project

Open **Projects**, expand **New project**, enter a name and optional
description, and choose **Apply**. The project page then opens with the
current project tabs: Dashboard, Analytics, Releases, Test,
Schedules-Executions, Inventory, Git bindings, Results & Artifacts, and
CI Integrations. Add a **Git binding** on the Git bindings tab when the
project is backed by a repository.

### 2.2 Configuring a repository binding

On the project page open **Git bindings**, expand **Add new binding**,
and configure:

- **Name** — a label for this binding (a project can have several,
  e.g. a sources repo and a results repo).
- **URL** — a remote Git URL (`https://…`, `git@…`) or a local path.
- **Ref** — branch, tag, or other ref the binding tracks
  (e.g. `master`).
- **Subdirectory** — optional path inside the repository that forms the
  bound source scope when the repository contains more than the test
  project.
- **Project root (.prj)** — optional Katalon project-file path for the
  legacy Katalon source inventory. Framework projects use their own
  project-root field and do not require a `.prj` file.
- **Credentials** — for private repositories, reference a credential
  stored under **Administration → Settings → Credentials** (`git` kind: an HTTPS token or
  SSH private key). Stored values are write-only — they are never
  shown back, logged, or exported.
- **Report write-back** — off by default; an admin can explicitly
  opt a binding in to push generated `TestOrchestrator/Reports/`
  output back to a named branch. Read access is not publish
  permission — nothing is pushed unless this is enabled.

After saving, choose **Sync** on the binding row. Sync clones/fetches
into an internal worktree and resolves the configured ref to an exact
commit SHA. Executions record that SHA, so a run is tied to immutable
source content rather than to whatever the branch later becomes. Sync
also refreshes the binding-level source inventory; framework projects
still need their own validation as described in chapters 3–4.

![Project detail with binding and inventory](Screenshot-Doc/user/project-detail.png)

### 2.3 Discovery: what sync finds

Binding synchronization performs two different jobs that are easy to
confuse:

1. it updates the controlled Git worktree and resolves the exact source
   revision;
2. it scans the binding scope for the legacy Katalon source inventory:
   exactly one `*.prj` file, `Test Cases/*.tc`, `Test Suites/*.ts`
   (split into suites and collections by XML root element), and
   `Profiles/*` when those Katalon structures are present.

That Katalon scan is not the whole framework-discovery story. pytest,
Robot Framework, Jest, Playwright, Cypress, Behave, Postman, Bruno and
other framework content is organized through framework projects on the
binding. Create or edit the framework project, then validate discovery
from its page as described in chapters 3–4. This separation is
intentional: the binding owns source synchronization; each framework
project owns framework-specific roots, patterns, adapter settings and
validated executable identities.

Inventory replacement is atomic per resolved SHA. A failed sync or failed
discovery does not erase the last good inventory; it is retained and
marked stale or failed honestly so operators can distinguish “no tests”
from “the scan could not be trusted”.

Typical Katalon-binding diagnostics:

| What you see | Why it happened | What you do — example |
|---|---|---|
| `no Katalon .prj file found under the bound path` | The binding scope does not contain a Katalon project file. This is not an error for a non-Katalon repository. | For Katalon, change the subdirectory or project-root path. For another framework, create the appropriate framework project instead. |
| `multiple .prj files` | The binding can see more than one Katalon project, so it does not know which one you mean. | Narrow the subdirectory or enter the intended `.prj` path. |
| `symlink escape skipped` | A link inside the repository pointed outside the checkout. Arktos Cryosphere ignored it for safety. | Put the real file inside the repository instead of linking outside it. |
| `bound worktree/subdirectory missing` | The repository was never synced, or the local worktree was cleaned. | Choose **Sync** again, then verify that the subdirectory still exists. |

![Discovered suite with run configuration](Screenshot-Doc/user/discovered-suite-run.png)

Repository access failures (authentication, unreachable host, bad
ref) surface on the binding with the underlying error. Check the URL,
the credential reference, and that the ref resolves — an invalid ref
reports `cannot resolve '<ref>'`.

> **Provider note.** Git hosting is accessed through a generic Git
> backend; HTTPS-token and SSH authentication are supported.
> **Azure DevOps repositories specifically are an open backlog
> item** — interoperability has not been validated because no
> authorized ADO host was available. Treat ADO URLs as unverified
> until that gate is closed.

### 2.4 Suites, schedules, and releases

- **Suites** — a portal-side grouping you can compose from discovered
  items, edit, and run as a unit.
- **Schedules** — recurring launches of a suite/collection; they can
  be toggled, edited, or triggered once on demand.
- **Releases** — a scoped set of items tracked toward a release with
  its own run and status view.

Step-by-step procedures for all three are in §3.

---

---

## 3. Frameworks and framework projects

### 3.1 What a framework is

A **framework** is the test tool your tests are written for —
pytest, Robot Framework, Jest, and so on. Arktos Cryosphere supports
twelve frameworks:

| Framework choice in the UI | What it is, in plain words | Pick this when… (example) |
|---|---|---|
| Katalon Studio | the Katalon Runtime Engine — a commercial tool that needs its own licence | your team records tests in Katalon Studio |
| pytest | the standard Python test runner | your tests are Python files with `test_` functions |
| pytest-bdd | pytest plus feature files written in plain sentences | your Python tests follow the given/when/then style |
| Behave | a Python framework that runs plain-sentence feature files | your team writes behaviour specs in Gherkin |
| Robot Framework | a keyword-driven framework — tests read like spreadsheets of steps | your tests use Robot's keyword libraries |
| Cypress | browser tests written in JavaScript with the Cypress tool | your team writes Cypress specs for the web UI |
| Playwright Test (JS/TS) | Playwright's own JavaScript test runner | your browser tests use `@playwright/test` |
| Playwright via pytest | Playwright browser tests driven through Python pytest | your team writes browser tests in Python |
| GoogleTest (C/C++) | compiled C++ test programs | your tests are built into a binary with CMake |
| Jest (Node.js) | the Jest JavaScript test runner | your project has `*.test.js` files |
| Postman collections (Newman / Postman CLI) | API test collections exported from Postman | you test REST APIs with Postman |
| Bruno collections (bru CLI) | API test collections in Bruno's file format | you test REST APIs with Bruno |

You always pick the framework yourself. Arktos Cryosphere may
*suggest* a framework after looking at your repository, but the
suggestion never overrides your choice.

### 3.2 What a framework project is

A **framework project** is the combination of: one of your projects,
one framework, and the place in the repository where those tests
live. One project can have several framework projects — for example
a pytest suite at the repository root and a Postman collection in an
`api/` folder.

Each framework project carries:

- the **framework** (your choice from the table above),
- the **project root** — the folder inside the repository where the
  tests live, relative to the repository root (empty means the
  repository root itself),
- **framework settings** — framework-specific options described in
  §3.4,
- a **discovery status** — the state of test discovery for this
  framework project (see chapter 4),
- the discovered **inventory** — the individual tests Arktos Cryosphere
  knows about.

### 3.3 Creating a framework project — step by step

A framework project belongs to one Git binding. Create it only after the
binding has synced successfully, because discovery reads the synced
worktree rather than files on your own computer.

1. Open **Projects** and select the project.
2. Open the **Git bindings** tab. In the binding's **Framework projects**
   column, choose **Add framework project**.
3. Fill the top of the form:
   - **Project display name** — the human-readable label shown in the
     binding and inventory.
   - **Framework / runner** — choose explicitly. The value selects the
     discovery adapter and is never auto-detected or overwritten.
   - **Project root** — the folder containing that framework's project,
     relative to the binding scope. Use an empty value or `.` for the
     scope root. Never enter an absolute machine path.
   - **Working directory** — optional; when empty it follows the project
     root.
   - **Framework config file** — optional explicit file such as
     `pytest.ini`, `playwright.config.ts`, `cypress.config.js`, or a
     Katalon `.prj` path.
4. Fill only the discovery-location fields your framework needs. Each
   multi-line field accepts one repository-relative path or pattern per
   line:
   - **Test roots** constrain where test files are searched;
   - **Include patterns** and **Exclude patterns** constrain matching;
   - BDD frameworks additionally use **Feature-file roots** and
     **Step-definition/binding roots**;
   - **Resource/fixture/support roots** are informational hints for the
     adapter and operators.
   Empty fields fall back to framework configuration and then to safe
   framework defaults.
5. Choose **Preview discovery** when you want to inspect the static parse
   before saving. The preview is not persisted and does not execute
   repository code. Review **Effective settings**, warnings, granularity,
   selectors and whether items are selectable.
6. Choose **Save draft**. The framework project is persisted with status
   `draft`; it is not yet validated for execution.
7. On the saved framework-project page choose **Run discovery
   (validate)**. Static discovery now writes the inventory atomically and
   moves the project to `ok` when validation succeeds.

![Framework-project form with Jest selected](shots/um-jest-01.png)

**Expected result:** the framework-project page shows status `ok`, the
validated revision, and a saved-inventory table. The same project also
appears in the binding row on the project's **Git bindings** tab.

**If validation fails:** the page keeps the previous good inventory when
one exists, marks the state honestly, and shows the discovery error. Fix
the root, binding synchronization, or configuration and run discovery
again. A failed validation never silently empties the last validated
inventory.

**If some rows are candidates rather than selectable:** static inspection
cannot prove their executable identity. Use **Discover on worker…** only
when you need native collection; §4.2 explains the explicit approval and
its code-execution boundary.

### 3.4 Framework settings reference

Settings are per framework project. All of them have safe defaults;
you only set what you need.

#### Postman (Newman / Postman CLI)

| Setting | What it does, in plain words | Allowed values / default | Example |
|---|---|---|---|
| `engine` | chooses which command runs the collection | `newman` or `postman-cli`; default `newman` | leave it on `newman` unless your runner only has Postman CLI |
| `environment_file` | fills `{{variables}}` from a Postman environment JSON file | a path in the repository; default empty | `postman/local.postman_environment.json` |
| `globals_file` | fills Postman global variables | a path in the repository; default empty | `postman/globals.json` |
| `data_file` | feeds rows of data into repeated requests | a CSV or JSON path in the repository; default empty | `postman/users.csv` |
| `iterations` | repeats the whole collection | a positive whole number; default `1` | `3` means three full passes |
| `delay_ms` | waits between requests | milliseconds; default `0` | `500` waits half a second |
| `timeout_ms` | stops a request that takes too long | milliseconds; default uses the engine's own timeout | `10000` allows ten seconds |
| `insecure` | turns off TLS certificate checking | `true`/`false`; default `false`, so checking stays on | use `true` only for a test server with a self-signed certificate |
| `capture_bodies` | saves raw request and response bodies in artifacts | `true`/`false`; default `false`, so bodies stay out | turn on only when the responses contain no secrets |

*Worked example:* your collection uses `{{host}}` everywhere. Put
`postman/local.postman_environment.json` in **environment file** and
the variable resolves at run time. *Common mistake:* forgetting the
environment file — requests then go to the literal text `{{host}}`
and fail in milliseconds. If every request fails almost instantly,
check the environment file first.

*Security note:* only turn on `insecure` for test servers with
self-signed certificates. Never for production endpoints.

#### Bruno

| Setting | What it does, in plain words | Allowed values / default | Example |
|---|---|---|---|
| `environment` | picks a Bruno environment by name | a name defined in the collection's `environments/` folder; default empty | `local` |
| `environment_file` | picks a Bruno environment file directly | a path in the repository; default empty | `environments/local.bru` |
| `collection_roots` | tells discovery which folders are collection roots | a list of paths; default scans automatically | `api` when `api/bruno.json` exists |
| `iterations` | repeats the collection | a positive whole number; default `1` | `2` |
| `include_tags` / `exclude_tags` | runs only matching tags, or leaves matching tags out | tag names; default empty | include `smoke`, exclude `slow` |
| `delay_ms` | waits between requests | milliseconds; default `0` | `250` |

*Worked example:* your collection defines an environment `local` in
`environments/local.bru` — set **environment** to `local`.
*Common mistake:* Bruno only runs **at the collection root** — the
folder containing `bruno.json`. If runs fail with "You can run only
at the root of a collection", the project root must point at the
collection root folder, not above or below it.

#### Jest

| Setting | What it does, in plain words | Allowed values / default | Example |
|---|---|---|---|
| `test_path_pattern` | chooses which test files run | a Jest path regex; default is all files | `src/.*\.spec\.ts` |
| `test_name_pattern` | chooses tests inside those files (`-t`) | a Jest name regex; default is all test names | `login` |

Jest configuration is read literally from `jest.config.*` and the
`package.json` `jest` object — JavaScript config files are never
executed during discovery.

#### All other frameworks

pytest, pytest-bdd, Behave, Robot Framework, Cypress, Playwright,
GoogleTest and Katalon carry their existing settings forward unchanged — see
the framework sections in chapter 5.



---

## 4. Discovery and inventory

### 4.1 What discovery is

**Discovery** is the controlled process that turns repository files into
Arktos Firn inventory. It answers three questions: which framework adapter
applies, which executable units exist, and which of those units have a
selector the framework can really run. Discovery never uses files from
your workstation; it reads the binding's synced worktree at a recorded
revision.

There are two related but distinct inventory sources:

- the binding-level source inventory, historically used for Katalon
  suites, cases, collections, and profiles;
- framework-project inventory, which is framework-aware and validated
  through the framework-project page.

A normal Git sync refreshes the source checkout and binding-level source
inventory. Saving a framework project does **not** by itself prove its
inventory: it starts as `draft`. Choose **Run discovery (validate)** to
persist a validated framework inventory. Editing discovery-relevant
configuration after validation marks the project `stale` until it is
validated again.

### 4.2 The two kinds of discovery

**Static discovery** is the safe default. The adapter reads repository
files in-process with time and memory bounds. It parses structure —
pytest module names, Robot suites, feature files, Postman JSON, Bruno
files, Jest configuration, and similar source facts — without importing
or executing repository code. Static discovery:

- never executes tests, setup hooks, framework configuration code,
  Postman/Bruno scripts, or dependency install scripts;
- never installs dependencies;
- can run as a non-persisted preview before saving;
- is what **Run discovery (validate)** uses to create the saved inventory.

Static discovery is authoritative when the framework's test identity is
visible statically. For Postman, Bruno and Katalon, native collection is
not needed because the relevant structure is already explicit.

**Native collection** is separate and explicit. From a validated
framework project choose **Discover on worker…**. The page explains that
the framework's own collector will run on an isolated worker or SSH
target. Examples are pytest collection loading `conftest.py`, Robot
loading suite imports, Behave parsing through Python, GoogleTest listing
a compiled binary, or JavaScript tooling evaluating framework metadata.
Because repository-controlled code may execute, the page requires you to:

1. choose a compatible enabled runtime;
2. tick the approval checkbox explicitly;
3. queue the collection as an execution.

No dependencies are installed by that collection page, nothing runs on
the portal host, and the ordinary timeout/cancel pipeline applies. The
collector writes a machine-readable collection result; the normal
collection pipeline reconciles confirmed executable identities into the
inventory. Items that remain unproven stay non-selectable instead of
being guessed.

A still-valid inventory whose source revision and configuration
fingerprint match does not require a fresh approval merely to view it or
select already validated tests. Approval is tied to executing collection
code again, not to reading previous evidence.

### 4.3 Discovery statuses

The framework-project page and the binding's framework-project column use
these statuses:

| Status | Meaning | Operator action |
|---|---|---|
| `draft` | Configuration is saved but no validated inventory exists. | Use **Preview discovery** to inspect statically, then **Run discovery (validate)**. |
| `ok` | Static validation succeeded for the displayed revision and configuration fingerprint. | Use the saved inventory; native collection is needed only for unproven executable identities. |
| `stale` | Discovery-relevant configuration changed after the last validation. | Review the edit and validate again before relying on new selections. |
| `failed` | The last validation failed. | Read the error, correct the root/config/binding, and validate again. Previous valid inventory is not silently discarded. |

Rows inside the inventory have separate state. A row can be a selectable
unit, an informational candidate, stale relative to a newer source
revision, or carry adapter warnings. Row state never upgrades an item to
runnable by itself: only a validated identity can be selected.

### 4.4 The inventory — what the item list means

Open a framework project to see its inventory. Each row is one
discovered item with:

- its **name** and **path** inside the repository,
- its **granularity** — whether you can run it individually.
  Cypress, for example, is file-level only: you can run a spec file
  but not a single `it()` inside it, because the Cypress runner
  cannot select that finely. Postman requests are never individually
  selectable (neither engine can run one request); folders are
  selectable only when their name is unique in the collection.
  Bruno items are path-addressed, so duplicate names across folders
  stay unambiguous.
- a **selectable** marker — items you can pick for a run,
- the **provenance** — `static` or `native`, how this item was
  discovered,
- a **stale** badge when the item no longer matches the current
  repository content (for example the test was renamed upstream).
  Stale entries are never dropped silently — they stay visible with
  the warning until a rediscovery refreshes the inventory.

Items marked as **candidates** (for example individual jest test
names) are informational: jest's `-t` filter is a regex over the
full test name path, so individual-test selection becomes available
only when native collection has proven the identity is unambiguous.

### 4.5 Jest dependency preparation — what you need to know

Jest tests usually depend on packages installed by npm
(`node_modules`). Two kinds of discovery behave differently:

- **Static discovery** never installs anything — it reads config
  and test files literally and works without dependencies.
- **Native collection** needs the dependencies in place. When an
  administrator explicitly starts a native jest collection,
  Arktos Cryosphere runs `npm ci` first.

> **Security note — read before enabling.** `npm ci` runs the
> install scripts of the packages being installed (there is no
> `--ignore-scripts`). That means code from your dependency tree
> executes on the runner. This is accepted deliberately, under
> these controls: it happens only on an explicit administrator
> action, is gated by the admin role, writes an audit event
> including the lockfile hash, is bounded by timeouts, and is
> refused when the repository has no `package-lock.json`. If your
> repository vendors `node_modules` (committed into the repo), no
> install runs at all — that is the deliberate exception.
> The administrator manual §9 covers the full control set.

### 4.6 Rediscovery — step by step

1. Open the project, then the framework project.
2. Choose **Rediscover**.
3. Wait for the status to return to `ok`.

**Expected result:** the inventory reflects the current repository
content; renamed tests lose their stale badge.

**What if it doesn't work:** a `failed` status shows the error —
most often the project root no longer exists (renamed folder) or
the repository binding needs syncing first. Fix the cause and
rediscover again. A failure never removes the previous inventory —
the last good list stays visible.



---

## 5. Running tests

### 5.1 What you need before running

A manual run needs these things in place:

1. a synced Git binding when the test definition comes from a repository;
2. a validated source item — for example a discovered suite, collection,
   or framework item — or an app-side native suite;
3. an enabled execution target (shown as a worker/target in the run form);
4. a compatible runtime registered on that target;
5. for non-KRE frameworks, positive execution readiness for the selected
   project/runtime pair (§5.2);
6. optionally a release to which the execution should be attributed.

Your role must also permit running. Testers, Test Managers and
administrators can launch runs; viewers/PO-style read-only roles cannot.

### 5.2 Runtimes and readiness

A **runtime** is a registered framework installation on an execution
target: a KRE executable, a Python interpreter for Robot Framework or
pytest, Node.js/npm tooling for browser and JavaScript frameworks, or the
API-collection command required by Postman/Bruno. Administrators register
and probe runtimes under **Administration → Settings → Workers &
runtimes**. Ordinary users consume the result through the Worker and
Runtime selectors; they do not edit the runtime itself.

Non-KRE runtime readiness is explicit and project-aware:

| State | Meaning | What you can do |
|---|---|---|
| `not-checked` | No probe evidence exists. | Ask an administrator to run **Check runner readiness**. |
| `checking` | A probe is running on the target. | Wait for the probe to finish. |
| `ready-discovery` | Toolchain evidence is positive enough for discovery/collection, but execution validation is not complete. | Ask for project validation before executing. |
| `project-validation-required` | The toolchain exists, but validation for this project is missing or failed. | Ask an administrator to use **Validate for project**. |
| `ready-execution` | Toolchain and project checks passed; the pair is eligible for real execution dispatch. | Select the runtime in the run form. |
| `missing-dependency` | The probe found absent tooling. | Install the missing dependency on the target and re-check. |
| `unsupported-version` | The installed version is outside the supported range. | Upgrade/downgrade the tool and re-check. |
| `target-unavailable` | The target could not execute the probe. | Fix worker/SSH connectivity and re-check. |
| `evidence-stale` | Probe-relevant configuration changed after the last check. | Re-run the readiness check. |

KRE runtime governance is different because Katalon licensing and
activation are external to Arktos Cryosphere. The portal verifies what it
can verify, but it cannot make an unlicensed KRE installation valid.

### 5.3 Selecting what to run — step by step

There are two normal manual-run entry points.

**Run a discovered source item:**

1. Open the project and go to **Test** or **Inventory**.
2. Open the discovered suite, collection, or framework item. Its detail
   page shows the exact source path, binding, revision and definition.
3. In the **Run** card choose:
   - **Profile** where applicable (primarily Katalon);
   - an optional **Release**;
   - **Worker** (`Auto` or a pinned target);
   - **Runtime** (`Auto` or a pinned runtime);
   - **Browser** only when the framework supports that selector;
   - framework options such as Robot tags or pytest `-k`/`-m`
     expressions;
   - parallelism or Playwright sharding where supported;
   - execution timeout, queue deadline, and interruption-retry policy.
4. Submit **Run suite**, **Run collection**, or the equivalent item
   button. The button label reflects the item kind.

![Discovered-item Run form](Screenshot-Doc/user/discovered-suite-run.png)

**Run an app-side native suite:**

1. Open the suite from **Test → Suites**.
2. Review the ordered entries and version/hash shown on the suite page.
3. Use **Start execution**. The dispatch snapshot records the suite
   version, ordered entries, source pin and run configuration. Choose an
   optional source definition, profile, worker, runtime, browser,
   timeouts and retry policy.
4. Submit **Run suite**.

![Native suite detail and start-execution controls](Screenshot-Doc/user/suite-detail.png)

`Auto` chooses the first eligible enabled target/runtime; it never turns
an incompatible or explicitly unavailable pinned choice into a fallback.
A pinned worker/runtime mismatch is rejected before dispatch. For non-KRE
frameworks, dispatch also refuses a runtime/project pair that is not
`ready-execution` and tells you to validate it instead of creating a
half-run.

**Expected result:** a new execution appears in state `queued` and then
progresses through the dispatch pipeline. You are taken to its detail
page, where state, outcome, results, artifacts and provenance remain
separate facts.

### 5.4 Framework-specific controls

Framework controls are deliberately scoped. The manual Run card on a
discovered item currently exposes Robot and pytest filters directly;
Jest, Postman and Bruno collection/filter fields appear in the schedule
form when that framework is selected. Server-side validation rejects
fields submitted for the wrong framework instead of carrying hidden
values forward.

**Manual Run card**

| Framework | Field | Meaning | Example |
|---|---|---|---|
| Robot Framework | Test name | Robot `--test` selection | `Valid Login` |
| Robot Framework | Include / exclude tags | comma-separated tag filters | `smoke,regression` |
| pytest | Keyword expression | pytest `-k` expression | `test_login and not slow` |
| pytest | Marker expression | pytest `-m` expression | `smoke and not flaky` |

**Schedule form**

| Framework | Field | Meaning | Example |
|---|---|---|---|
| Jest | Test path pattern | selects test files by pattern | `tests/api/` |
| Jest | Test name pattern | Jest name matching (`-t`) | `login` |
| Postman | Collection | collection file to run | `collections/api-smoke.postman_collection.json` |
| Postman | Environment | environment file or name | `environments/staging.postman_environment.json` |
| Postman | Folder | one collection folder | `Login` |
| Postman | Iterations | repeat count for the collection | `1` |
| Bruno | Collection | collection folder/root to run | `api-tests/auth` |
| Bruno | Environment | Bruno environment name | `staging` |
| Bruno | Tags | tag inclusion filter | `smoke` |

A manual run of a discovered item already has its source selection: the
item you opened. Do not expect a second free-text collection selector on
that same card. Use a schedule when you need recurring framework-specific
path, folder, environment or iteration control, and validate it with a
small first firing.

*Common mistake (both API frameworks):* variable placeholders such as
`{{host}}` stay literal when no environment is configured — every
request fails within milliseconds. If all requests fail instantly, the
environment is missing, misnamed, or unreachable in the synced revision.

### 5.5 While the run executes

Open the execution from the Executions list. You see:

- the **state** — the run moves through `queued` → `dispatched`
  (handed to the orchestrator) → `preparing` → `running` →
  `collecting` → `normalizing` → `publishing` → `finalizing`, then a
  terminal state. Collection continues even when tests fail — your
  evidence is never abandoned because a test failed,
- live **step output** as steps complete,
- the **source revision** the run checked out — runs always execute
  a recorded, immutable revision, never a moving branch.

You can **cancel** a running execution. Cancel intent governs the
terminal state even across retries — a canceled run ends `canceled`,
never `passed`.

### 5.6 When it finishes — outcomes

| Terminal state | Outcome | What it means, in plain words | Example |
|---|---|---|---|
| `completed` | PASSED | everything ran and every test passed | 12 of 12 tests green |
| `completed` | FAILED | the tests ran normally and at least one test failed — this is a genuine *test result*, not a system problem | 11 of 12 green, one assertion red |
| `failed` | INCOMPLETE | the machinery broke, not the tests — artifacts missing, target unreachable, preparation failed. INCOMPLETE is never a test result | the worker lost its network mid-run |
| `canceled` | INCOMPLETE | a user pressed cancel — that decision stands even across retries | you cancel a mistaken run |
| `unknown` | — | nobody can tell what happened — a timeout or a service restart cut the evidence | investigate before resolving |

A run that violates a pre-flight guard (for example the licensed-key
guard) is **refused at dispatch** — no execution is created at all,
and the refusal message says exactly why. Guards never produce a
half-run.

Artifacts — reports, logs, screenshots the framework produces — are
collected into the execution's artifact store automatically. An
execution with missing artifacts is INCOMPLETE even if the tests
themselves passed: evidence you cannot download is not evidence.

## 6. Step by step — suites, releases, and schedules

This section walks each authoring flow end to end. Who may do what:

| You want to… | Admin | Test Manager | Tester | PO |
|---|---|---|---|---|
| create or change suites, releases, and schedules | yes | yes | no | no |
| run suites or releases now, or use **Run now** on a schedule | yes | yes | yes | no |
| open and read everything | yes | yes | yes | yes |

Example: a tester may start the nightly regression manually, but only
a test manager or admin may change what that regression contains.

### 6.1 Create and edit a test suite

A suite is an ordered, portal-side list of test cases taken from a
project's repository binding. It versions on every save and carries a
content hash so the portal can show when the repo definition drifts.

**Create:**

1. Open the project → **Test** → **Suites** → **New suite**.
2. Fill the fields:
   - **Suite name** — required (≤128 chars). Submitting without one
     returns to the form with an error; nothing is half-created.
   - **Description** — optional free text.
   - **Source binding** — which repository binding's discovered cases
     the selector lists (when the project has several).
   - **Test cases** — multi-select from the cases that sync
     discovered (§2.3). Order of selection is the suite order;
     duplicates are collapsed on save.
3. Submit. The portal validates **every** selected ref against the
   binding's current case list — a case that no longer exists in the
   repository is reported by name and the suite is not created
   partially.

![New suite form — name, source binding, two-panel case selector](Screenshot-Doc/user/suite-new.png)

Once saved, the suite page shows the ordered entries, the current
version and content hash, sync status, and the run controls:

![Suite detail — ordered entries, version, run controls](Screenshot-Doc/user/suite-detail.png)

**Edit:**

1. Open the suite → **Edit**. The selector shows the saved order;
   cases that disappeared from the repository remain visible so you
   can remove them deliberately.
2. Saving replaces the entry list wholesale in selector order and
   bumps the suite **version**; the content hash is recomputed.
3. A suite flagged **read-only** (e.g. a definition authored in and
   imported from the repository) refuses edits — change it at the
   source and sync instead.
4. **Sync to repo** writes the suite definition back into the bound
   repository — only for bindings with source authoring enabled
   (§2.2).

**Run:** from the suite page, use **Start execution**. §5.3 explains
the current fields. Submission re-checks worker/runtime compatibility
and readiness *now*, not only at setup time. An incompatible pinned
pair or a non-KRE runtime/project pair outside `ready-execution` is
rejected instead of queuing a doomed run.

### 6.2 Create and manage a release

A release tracks a fixed scope of repository items (suites and
collections) toward a target, with its own run and roll-up status.

**Create:**

1. Open the project → **Releases**, expand **Create release**, and
   choose **Apply** after filling the form.
2. Fields:
   - **Name** — required.
   - **Description** — optional.
   - **Start date** / **Target end date** — ISO `YYYY-MM-DD`;
     the end date must be on or after the start date or the portal
     rejects it.
3. The release page opens. It has three parts: the **scope table**,
   the **run history** linked to the release, and scope-management
   controls.

![New release form — name, description, start and target dates](Screenshot-Doc/user/release-new.png)

**Build the scope:**

1. In *Add to scope*, pick from the project's discovered **suite**
   and **collection** items and add them — the picker also lists
   discovered test cases for completeness, but adding a case is a
   no-op: scope is suite/collection only. Each row stores the
   item's kind, repository path, and the discovered item it was
   taken from.
2. **Remove** on a scope row drops it.
3. Scope rows show a live state per item:
   - `not yet executed` — no matching run yet;
   - the **outcome of the latest execution** — matched by target
     *and* run configuration (profile, browser, runner, runtime), so
     a pass under one profile does not hide a failure under another;
   - `unavailable — definition removed from repository` — the
     discovered source item was deleted upstream; the scope row keeps
     the last-known path for traceability.

![Release detail — scope table, run scope, status counters](Screenshot-Doc/user/release-detail.png)

4. **Edit** on the release updates name, description, and dates.

**Sync the release manifest to the repository:**

1. **Sync preview** shows the manifest file the portal would write
   into the release's bound repository (single-binding scope only —
   a scope spanning multiple bindings reports that it cannot sync).
2. **Sync** commits the manifest to the repo and records the written
   path on the release. Any scope or metadata change flags the
   release as sync-dirty until the next sync.

**Run the release:**

1. **Run** queues **one execution per in-scope item** with the run
   form's configuration — execution profile, browser, worker, and runtime offered by the run
   form. Every queued execution is linked to the
   release, which is what the roll-up counts.
2. The portal flashes how many executions were queued; watch them on
   the release page or **Executions**.
3. You can also attach an existing execution retroactively — open the
   execution → **Link release**.

**Roles:** creating, editing, and scope/sync actions need Admin or
Test Manager; running needs any of Admin / Test Manager / Tester.

### 6.3 Create and operate a schedule

A schedule fires automatically — once at a UTC instant or repeatedly by
an interval. In the current interface it is created on the project's
**Schedules-Executions** tab; there is no separate Firn “test-plan
creation” screen. Legacy plan targets that already exist are labelled
honestly when unsupported; new work should target validated repository
items, selections, collections where supported, or app-side suites.

**Create:**

1. Open the project → **Schedules-Executions** → **Create schedule**.
2. Fill the identity and target fields:
   - **Schedule name** — required.
   - **Target type** — the server constrains choices by framework:
     Katalon can target suites/collections; other frameworks target a
     discovery selection or supported plan-compatible target.
   - **Targets** — use the inventory picker. Entries the inventory marks
     non-selectable cannot be added; they need validated executable
     identity first. Repository targets resolve through the recorded
     inventory rather than through a free-text path typed at fire time.
   - **What to schedule** — the framework. Selecting a target sets it
     from the target when possible; unsupported foreign framework fields
     are not silently carried over.
3. Fill timing:
   - **Kind** — once or repeating;
   - **First run** — interpreted as UTC. The page explains that the
     execution zone is UTC even though nearby display values may use
     your preferred display zone;
   - **Interval minutes** — for repeating schedules. `60` is hourly,
     `1440` daily.
4. Fill framework-specific fields only for the selected framework. The
   form exposes pytest `-k`/`-m`, Robot test/tag filters, Jest path/name
   patterns, Postman collection/environment/folder/iteration fields,
   Bruno collection/environment/tag fields, Katalon profile/browser and
   remote-WebDriver fields, and browser values for Playwright/Cypress.
   Inline help under each field states the accepted syntax.
5. Fill execution governance:
   - **Runner** — `Auto` or a pinned target;
   - **Runtime** — where exposed, `Auto` or a compatible pinned runtime;
   - **Timeout** — running-time cap in seconds;
   - **Dependency preparation** — Node.js-only explicit `npm ci`
     preparation. It requires locked dependencies and can execute install
     scripts on the target;
   - **Overlap** — allow overlap or skip while the previous firing is
     active.
6. Choose **Apply**. The schedule is created enabled.

![Schedule creation controls](Screenshot-Doc/user/schedule-new.png)

**Operate:**

- **Toggle** pauses/resumes the schedule. Re-enabling one with no future
  next-run value schedules it to fire immediately.
- **Edit** changes future firings and preserves history. Already-created
  executions remain immutable records.
- **Run now** creates one additional firing independent of the clock.
- **Delete** removes only the schedule; executions it created stay in
  history.
- The table shows name, target badges, kind/interval, next run, enabled
  state, and no-overlap policy. A legacy unsupported plan target is
  labelled as such rather than silently treated as valid.

![Schedules list](Screenshot-Doc/user/schedules.png)

Missed, rejected, or blocked firings surface as explicit execution or
audit evidence. Check **Executions** for the fired run and the run error
before changing the schedule repeatedly.

---

## 7. Connecting runtimes and running tests

### 7.1 What must exist first

A run needs the following administrator-controlled pieces
(**Administration → Settings → Workers & runtimes**):

1. **An execution target** — a controller-local slot, a remote
   Buildbot worker, or an agentless SSH target. The target carries
   OS/architecture, capacity, enabled/draining state, connection
   configuration, health and readiness-check evidence.
2. **A runtime on that target** — the executable/interpreter used for
   the framework: KRE, a Python interpreter for Robot Framework or
   pytest, Node.js/npm tooling for browser/JavaScript frameworks, or an
   API/compiled-test command. The runtime carries framework kind,
   executable path, workspace root, optional credential reference,
   detected version and readiness state.
3. **Project execution validation** for non-KRE frameworks. Toolchain
   discovery readiness alone is not execution readiness.

![Workers & Test Framework Runtimes](Screenshot-Doc/admin/infrastructure.png)

> **KRE licences.** Katalon Runtime Engine requires a valid Katalon
> licence or API key *on the execution host*. Arktos Cryosphere invokes
> KRE but cannot supply or bypass that licence. Activation failure is
> environment evidence, not a passing or failing test assertion.
>
> The manual capture uses synthetic runtime rows and results. It does
> not claim licensed KRE execution; §10 states the exact fixture
> boundary.

### 7.2 Starting a suite or collection

From the project's discovered inventory, open a **suite** or
**collection** item and choose **Run**. The form offers the actually
implemented settings:

- **Execution profile** — the Katalon profile name (`default` if
  empty).
- **Runner** — which configured runner to dispatch to.
- **Runtime** — which registered runtime the target invokes. Entries
  tagged `[robot]` are Robot Framework runtimes: they launch
  `python -m robot` with the configured Python interpreter inside the
  staged project **on the selected target**. Robot Framework and the
  project's libraries must already exist in that interpreter — there
  is no browser selector for Robot (browsers are configured by the
  project's libraries). The run form's Robot options select a suite
  file/directory, `--test`/`--suite` names and `--include`/`--exclude`
  tags. Native `output.xml`, `log.html`, `report.html` and the console
  log appear under **Evidence** alongside the normalized cases.
  Entries tagged `[pytest]` are pytest runtimes: they launch
  `python -m pytest --junitxml Reports/junit.xml` with the configured
  Python interpreter inside the staged project **on the selected
  target** — pytest and the project's dependencies must already exist
  in that interpreter. The run form's pytest options map to `-k`
  (keyword expression) and `-m` (marker expression); there is no
  browser selector (browsers belong to the test project's fixtures).
  Entries tagged `[playwright]` or `[cypress]` are the Node.js browser
  runners: they launch `npx playwright test` /
  `npx cypress run` inside the staged project **on the selected
  target** — the tests and the browser run there, not on the
  controller. Node.js, the project's framework dependencies, and
  the browsers must already be installed on that target (a project
  dependency is enough — no global install or agent is needed).
  If a run rejects with a readiness-style error, ask the
  administrator to run **Check runner readiness** on the
  Infrastructure page — it reports exactly what the target is
  missing (Node.js, the framework, a browser, or reachability of
  the application URL).
- **Browser** — for Playwright: `chromium`, `firefox`, `webkit`
  (a `--project` of the same name, or the framework default when
  empty). For Cypress: `chrome`, `firefox`, `edge`, `electron`,
  `chromium` (`--browser` flag). Unsupported values reject the
  run — they are never silently substituted.
- **Timeout** — seconds before the run is considered timed out.

Confirm to queue the execution. You are taken to the execution detail
page. Playwright/Cypress runs produce the same result view as KRE
runs: JUnit is parsed into per-case rows, and raw JUnit, console
logs, traces, screenshots, and videos appear under **Evidence**
on the run details — including when assertions fail. A missing or
unreadable report is shown as an environment/collection problem,
never as a green run with zero tests.

### 7.3 Monitoring an execution

The execution page shows lifecycle state, outcome, worker, suite,
timestamps, a results table, artifacts, and provenance.

States you will see: `queued` → `dispatched`/`running` → a terminal
state (`completed`, `failed`, `canceled`). A run you cancel sits in
`cancel_requested` until the orchestration layer confirms termination. A run
whose outcome the portal cannot determine lands in `unknown` — that
is honest uncertainty, never silently retried; check its error text
and audit trail before deciding to rerun it manually. **Outcome**
(`passed`, `failed`, …) is computed from the returned test results —
it is distinct from the lifecycle state. A run can be `completed`
with outcome `failed` (tests ran and failed) or `failed` with no
outcome (the machinery broke).

![Execution detail — imported run with provenance](Screenshot-Doc/user/execution-detail-imported.png)

### 7.4 Cancellation, retry, and deletion

- **Cancel** — requests cancellation per selected execution (the bulk
  bar on the Executions page, or per execution). The execution moves
  to `cancel_requested`. The portal asks Buildbot to cancel the
  buildrequest and, for agentless SSH work, additionally tries to stop
  the detached remote process group. `cancel_requested` therefore means
  “stop requested, termination not yet proven”, not a stuck final state.
  When the terminal build state and/or remote-process evidence confirms
  the stop, the execution settles in `canceled` and the request and
  confirmation remain in the audit trail. If the orchestration layer or
  target cannot prove termination, the execution can remain in
  `cancel_requested` while reconciliation retries or land in `unknown`;
  treat `unknown` as “termination unconfirmed” and inspect the audit
  trail before rerunning.
- **Retry** — re-queues a finished execution with its recorded run
  configuration, linked as a new attempt.
- **Delete** — marks the execution for deletion. The portal first
  removes the published remote report copy, then the execution
  record, then its owned local evidence directories. Evidence that
  another execution still references is preserved (see
  Admin Manual §9).

### 7.5 Reading outcomes: test failure vs. infrastructure failure


| What you see | What kind of problem it is | What it means, in plain words | Example |
|---|---|---|---|
| `completed` + outcome `failed`, cases listed with `<failure>` messages | **Test failure** | the tests ran and some failed — a real, honest test result | a login test asserting the wrong welcome text |
| `failed`, no cases, run log shows `No Offline License … Activation failed` | **Licence/activation failure** | the test engine started but could not activate its licence — nothing was really tested | a Katalon run on a machine with no licence key |
| `failed`, no cases, dispatch/checkout/workspace errors | **Infrastructure failure** | the job never even reached the tests — the machinery broke first | the worker could not download the repository |
| `incompleted`/partial results, `framework=unknown` artifacts | **Incomplete** | the output was cut short or came from a tool the server does not recognise — treat with care | a power cut mid-run |

![Failed execution — one case failed, one passed](Screenshot-Doc/user/execution-detail-failed.png)

### 7.6 The application-licence notice

Arktos Cryosphere's own application licence is **informational
only** — it never blocks you. If the licence is missing, expired,
or otherwise not valid, the login page shows the notice:

> This version is not supported

![Login page showing the unsupported-version notice — form fully usable](Screenshot-Doc/user/login-unsupported.png)

*Login with no valid application licence — the notice is
informational and sign-in works normally.*

That is all it does. You can still sign in normally and every
feature — projects, runs, schedules, imports, reports — works
exactly the same. Nothing is queued, held, or restricted. An
administrator can record a licence at **Administration → Licence** to clear
the notice, but is not required to.

This is the **application** licence — separate from the KRE licence
that must exist on each execution target (§4.1). An
`Activation failed` result (§4.5) means the target's KRE licence, not
the portal's application licence.

### 7.7 Step by step — Robot, pytest, Playwright, Cypress

This is the everyday "run my tests" walkthrough for the four
non-KRE frameworks. You do not install anything — the
administrator already registered the target and the runtime
(Admin Manual §12.5–12.8). Your job is five clicks and the right
three dropdowns.

**Before you start, one thing must be true:** the test project is
in a repository the project syncs (Git bindings tab) — the run
stages *that* checkout on the target, not anything from your
machine. If your suite does not appear under the project's
**Inventory** tab, ask for a sync first.

![Project inventory — discovered suites ready to run](Screenshot-Doc/user/project-inventory.png)

#### Step 1 — open the item

Projects → your project → **Inventory** (or **Test** → suites) →
click the suite or collection you want to run — a Robot `.robot`
file, a `test_*.py` file/package, a Playwright `.spec.*`, a
Cypress `.cy.*` spec, or a collection grouping them. The item page
shows a **Run** form.

#### Step 2 — fill the form

![Suite item — the Run form](Screenshot-Doc/user/discovered-suite-run.png)

1. **Profile** — Katalon profiles only; leave `default` for the
   four frameworks (they ignore it).
2. **Release** — optional; attach the run to a release for
   history/matrix grouping.
3. **Worker** — which execution target runs the tests. `Auto`
   picks the first compatible; pick a specific target when the
   runtime lives only there (its name is whatever the
   administrator gave it — e.g. `ci-worker-01` for a Buildbot
   worker, `ci-ssh-01` for an SSH target; you cannot tell the
   transport apart from this list and do not need to).
4. **Runtime** — the framework. Entries are tagged:
   `[robot]`, `[pytest]`, `[playwright]`, `[cypress]` — or untagged
   for KRE. Pick the one matching your test file.
5. **Browser** — **the field most often set wrong.**
   - `robot` / `pytest`: there is no portal browser — leave
     *framework default*; the project's own configuration decides.
   - `playwright`: `chromium`, `firefox`, `webkit`, or framework
     default.
   - `cypress`: `chrome`, `firefox`, `edge`, `electron`,
     `chromium`, or framework default.
   - The KRE optgroup (Chrome headless etc.) is for KRE runs —
     choosing it on a framework run is rejected at dispatch as a
     config error. That rejection is correct behaviour: fix the
     field, don't retry.
6. **Framework options** — only the block matching your runtime
   applies: *Robot options* = `--test` name, `--include`/`--exclude`
   tags (comma-separated); *pytest options* = `-k` keyword and `-m`
   marker expressions. Leave empty to run everything in the item.
7. **Parallelism** — *framework default* is the safe choice;
   `parallel N` uses Playwright `--workers`, pytest `-n` (needs
   xdist on the target), Robot Pabot — and is refused if the
   optional dependency was not detected on that target.
8. **Timeout** — seconds before the run is considered timed out.

#### Step 3 — submit and watch

Submit → you land on the execution page; the state moves
`queued` → `running` → a terminal state (§4.3). The tests execute
**on the target**, not on the portal — a slow run is usually the
target, the network, or the suite itself.

#### Step 4 — read the result

`completed` + outcome `failed` means *your tests* failed — open
the results rows; `failed` with no cases means the run never
reached the tests (§4.5): a readiness problem (missing Node,
missing interpreter module, unreachable app) or a bad option —
the run's log says which. Artifacts (JUnit XML, console log,
`output.xml`/`log.html`/`report.html` for Robot, traces/videos for
Playwright, per-spec JUnit for Cypress) are under **Evidence**.

**If the run never starts or fails at launch**, the fix is almost
always on the target, not in the portal — ask the administrator
for a **Check runner readiness** on that runtime (Admin Manual
§6.6–6.8). The probe reports exactly what is missing.

---

## 8. Historical-result import

Import adopts existing Katalon `Reports/` output into execution
history with provenance. It never rewrites what it imported.

### 8.1 Starting an import

On the project page choose **Imports → New import**. Pick the bound
repository, the **revision** (ref or `HEAD` — it is resolved to an
exact commit before scanning), and the **result directory** to scan
(typically `Reports`).

![New import form](Screenshot-Doc/user/import-new.png)

### 8.2 The preview

The preview materializes the chosen revision into a private staging
checkout (your working tree is never touched), detects every result
directory, parses its JUnit output, and **classifies** each candidate
against project history *before* anything is written.

![Import preview — duplicate detection and collection grouping](Screenshot-Doc/user/import-preview-duplicates.png)

Decisions you will see:

| Decision | What it means, in plain words | What happens when you confirm — example |
|---|---|---|
| `new` | This run is not in history yet. | It is imported as a new execution. Example: yesterday's Katalon run appears as a new row. |
| `duplicate` | The same run was already imported, either by `execution.uuid` or by identical content. | It is skipped. Example: importing the same zip twice does not make two rows. |
| `ambiguous` | The evidence conflicts — for example the identity matches but the content differs. | It is imported only if you explicitly tick it, and then as a **new** run — never merged into the old one. |
| `supplement` | This is the same run, but it has missing pieces, such as a collection suite that arrived later. | Only the missing pieces are merged into the existing execution. |

Group behaviour:

- Report directories that share an `execution.uuid` are treated as
  **one collection run** — the preview groups them and confirms them
  as a single execution covering every member suite.
- A suite that appears in a **later** import of the same run becomes a
  `supplement` candidate: its cases, suite key, and files merge into
  the stored execution; existing data is preserved.
- Two runs with **different** `execution.uuid` values stay distinct
  executions — that is how reruns of the same suite are represented.
- JUnit files without a Katalon fingerprint and not matching any known
  producer are imported with `framework=unknown` — the run is kept,
  but flagged as an unidentified producer.

### 8.3 Confirming

Tick the candidates to import and choose **Import selected**.
Duplicates and ambiguous rows are re-checked at confirm time; two
administrators confirming the same candidate cannot create a double
execution (a per-project import lock serializes the recheck).

Confirmation is **not** an atomic batch: each candidate commits
independently. If something interrupts the batch, imported candidates
stay imported and pending/failed ones can be retried — the staging
checkout is retained while retryable candidates remain.

### 8.4 Provenance

Every imported execution records who imported it, when, the source
repository, the resolved commit, the source result path, and the
parser used (e.g. `kre-junit/1`). This is on the execution page and
inside its stored snapshot.

### 8.5 Warnings and missing evidence

Import reports what it could not do: unparseable files, missing
`execution.uuid` (matched by content instead), artifact files
referenced but absent, and cases whose evidence could not be mapped.
**Importing cannot recreate missing evidence** — if a log or
screenshot is not in the result directory, it is not in the imported
execution either; the warnings tell you exactly what is absent.

### 8.6 Retrying a failed candidate

A candidate that failed during confirm (parse error, transient
staging problem) stays on the preview with its failure and can be
re-confirmed — the staging checkout is deliberately kept until no
retryable candidates remain.

---

## 9. Reports and evidence

### 9.1 Execution history

**Executions** lists every run with filters for ID prefix, project,
lifecycle state, outcome, target, schedule, date range, origin
(live/imported), and framework. Fifty per page.

![Execution history](Screenshot-Doc/user/execution-history.png)

### 9.2 Reports menu

The top-level **Reports** menu builds project-scoped execution, trend,
failure, schedule, utilization, target, framework, traceability, and
comparison reports. Filters combine; hidden projects are never exposed
through a saved or shared report.

You can save the current report as a private definition or share it with
all signed-in users. **My reports** and **Shared reports** are separate.
A shared report is not anonymous and each viewer still sees only projects
they are allowed to access. Owners and Admins can rename, edit, duplicate,
update, delete, create expiring signed-in share links, and configure
scheduled CSV, XLSX, PDF or DOCX generation. Share links expire, can be
revoked, and are audited. Scheduled XLSX uses native charts where
representable. Scheduled and on-demand PDF/DOCX embed charts rendered on the
server from the same Plotly definitions shown in the Reports UI; no browser or
separate chart-rendering installation is needed. Scheduled files can be
downloaded by the owner or an Admin.

PDF, Word (DOCX), and Excel (XLSX) export are available from the report
filter bar. Exports use the current filters and the same server-side chart and
table data as the report page. Excel workbooks always include the canonical
data sheet and use native Excel charts where the chart type exists. CSV
remains the portable raw-data format.

Choose **Custom report builder** as the report type to compose a report from
up to eight chart, table, and summary sections. The checkboxes reuse the same
scoped calculations as the corresponding single-purpose reports; select the
matching data section when you need the rows behind a chart. Custom reports
can be saved, shared, copied, exported, and scheduled like other definitions.
Rows in the composite CSV and export data sheet carry a `section` value so
numbers from different source sections are never silently merged. Audit-event
sections are available only to Admins; if a shared custom report containing
one is opened by a non-admin, that section is omitted with an on-page notice.

### 9.2 reportingLabs reports

An execution's **Report** view embeds the generated reportingLabs
HTML — overview, per-test status, failures, graphs, and timeline.

Report generation states (`rl_status`):

- `ready` — a generated report exists and is current.
- `missing` — nothing to generate from (no stored results/evidence).
- `failed` — generation attempted and failed; the error is recorded
  and **Regenerate** retries from stored results — it never touches
  the original artifacts.

![reportingLabs report](Screenshot-Doc/user/execution-rlabs.png)

### 9.3 Evidence

The execution page lists retained **artifacts**: JUnit XML, Katalon
`execution.uuid`, execution/console logs, screenshots, HAR files,
native Katalon HTML/CSV reports, and (for live runs) the target run
log. **Download** options provide a report ZIP and an artifacts ZIP.

Evidence lives under managed directories owned by executions (see
Admin Manual §9). Deleting an execution removes only the evidence it
owns; evidence another execution also references is kept.

### 9.4 Troubleshooting missing or incomplete results

- No results table — the run failed before producing JUnit
  (activation or infrastructure failure); read the run log artifact.
- `rl_status=missing` — there were no stored results to report on.
- An imported execution with warnings — open its provenance and
  warnings; the missing files were missing at the source.


### 9.5 Validation support evidence

Arktos Cryosphere also produces system-level validation evidence for
installations operated under a customer validation procedure. These controls
are administrator-only: ordinary testers, designers, managers and viewers do
not verify installation files, export configuration baselines or sign periodic
system reviews unless they are also system administrators.

The evidence relevant to everyday use is still visible in normal work:

- audit rows attribute actions to a user, API token or named system actor and
  use server UTC time plus local-time presentation;
- immutable object versions, execution records, audit entries and electronic
  signatures preserve originals rather than overwriting them;
- signed records and printouts show signer, signing time and meaning;
- periodic system review reports use the same audit, signature, alarm,
  backup/restore and integrity evidence generated by normal product use.

Administrators can download a release validation pack containing the intended
use statement, risk assessment, operational verification procedures,
requirement/test traceability, release-impact classification, known issues,
third-party component inventory, supplier statement and ALCOA+ mapping. They
can also verify installed files against the release checksum manifest, compare
configuration baselines across upgrades and generate signable periodic review
reports. Those procedures are documented in the Administrator Manual. The
product supplies technical controls and evidence for the customer validation
file; it does not claim regulatory certification.

---

## 10. Fixture and licensed-software boundary for these screenshots

The 2.9.0 overhaul capture pipeline uses disposable seeded documentation
instances of the current codebase. It does not use customer data and it
does not claim licensed third-party execution:

- application pages are real browser-rendered pages of the current build,
  populated with synthetic users, projects, repositories, runtimes,
  executions, results and artifacts;
- the visible Katalon/runtime names, output rows and artifact entries are
  documentation fixtures. They demonstrate how the portal presents
  dispatch, result, evidence and provenance data; they are not evidence
  that a licensed Katalon Runtime Engine ran during capture;
- reportingLabs and terminal/output images embedded as evidence are
  generated example renderings produced by the same capture pipeline and
  are labelled as generated assets in the Screenshot Index;
- the activated licence visible in administration frames is a synthetic
  documentation licence signed by a capture-only key. It is not a real
  customer licence and it is not valid outside the disposable instance.

Licensed KRE execution still requires a valid Katalon licence or API key
on the execution host. The manual never treats the fixture screens as a
substitute for that requirement.

---

## 11. Your first run — step by step

This chapter is a complete first-run path through the current 2.9.0
interface. It uses Arktos Firn. If your account opens in Arktos Drumlin,
use the workspace switcher at the top of the sidebar and choose **Arktos
Firn** first.

You need three things before you start — ask your administrator if you
do not have them:

- the portal address, for example `https://tests.example.org`;
- a username and password;
- a readable Git repository containing tests, plus an execution target
  and runtime already registered by an administrator.

### 11.1 Sign in

**Step 1.** Open your browser, type the portal address into the address
bar, and press Enter.

![Browser address bar illustration](shots/um-first-run-01.png)

You should see the current split-panel sign-in page with **Username**,
**Password**, and **Sign in**.

![Empty sign-in form](shots/um-first-run-02.png)

If the browser says the site cannot be reached, verify the address with
your administrator. If you see a certificate or host-name warning, do
not bypass it as a workaround; ask the administrator which canonical
host name and certificate you should use.

**Step 2.** Enter your username and password, then choose **Sign in**.

![Filled sign-in form](shots/um-first-run-03.png)

A correct sign-in lands in the workspace configured for your account.
Use the workspace switcher if you need the other workspace. If sign-in
fails, check capitalization and typing first, then ask for a password
reset. The application-licence notice described in §7.6 never blocks
sign-in.

### 11.2 Create a project

A project groups repository bindings, framework projects, inventory,
runs, schedules, reports and evidence for one automation effort.

**Step 3.** Choose **Projects** in the Arktos Firn sidebar.

![Projects navigation](shots/um-first-run-04.png)

On a new installation the list is empty. The page explains that no
projects exist yet.

![Empty project list](shots/um-first-run-05.png)

**Step 4.** Expand **New project**. Enter a name such as
`My first project`; the description is optional. Choose **Apply**.

![New-project disclosure with an example name](shots/um-first-run-06.png)

The project card appears in the list. Choose **Open** to enter the
project. The project page has tabs for Dashboard, Analytics, Releases,
Test, Schedules-Executions, Inventory, Git bindings, Results &
Artifacts, and CI Integrations.

### 11.3 Connect your test repository

A repository binding tells Arktos Firn which source repository and ref
to synchronize. It is read-only by default. Write access is split into
two separate, explicit permissions: source authoring and report
write-back.

**Step 5.** Open the project's **Git bindings** tab and expand **Add
new binding**.

![Git bindings tab and add-binding area](shots/um-first-run-07.png)

**Step 6.** Fill the form:

- **Name** — a local label such as `tests-main`.
- **URL** — the Git URL, for example
  `https://git.example.org/team/tests.git` or an SSH URL.
- **Ref / branch** — the branch, tag or ref to track, for example
  `main`.
- **Subdirectory** — optional repository subfolder that forms the
  binding scope.
- **Credential ref** — optional name of an administrator-created secret
  for a private repository.
- leave **Source authoring** and **Report write-back** off unless you
  understand and need those write paths.

Save the binding, then choose **Sync** on its row. The row shows the
sync status and, after success, the exact synced commit SHA. If the
state becomes failed, read the error on the row: URL, credential, ref,
network and host-key problems are reported there rather than hidden.

### 11.4 Add and validate a framework project

A framework project tells Arktos Firn which adapter should interpret a
specific part of the bound repository. It does not guess the framework
for you.

**Step 7.** Still on **Git bindings**, find the binding row and choose
**Add framework project** in its Framework projects column.

![Framework-project form](shots/um-first-run-08.png)

**Step 8.** Fill the current form:

1. **Project display name** — for example `web-jest`.
2. **Framework / runner** — select the real framework. For this
   walkthrough choose **Jest (Node.js)**.
3. **Project root** — the repository-relative folder containing the
   framework project, for example `web`. Use empty or `.` for the
   binding-scope root; never use an absolute machine path.
4. Leave optional workdir/config/root/pattern fields empty unless the
   framework layout requires overrides.

Choose **Preview discovery** first if you want to inspect effective
settings and statically discovered rows without saving them. When the
configuration is correct, choose **Save draft**.

**Step 9.** On the saved framework-project page choose **Run discovery
(validate)**. The page then shows status `ok` and a saved inventory.
`draft` means not yet validated; `stale` means configuration changed;
`failed` means the last validation failed and its error must be fixed.
Zero items usually means the project root or include pattern is wrong —
folder names are case-sensitive.

![Validated Jest framework-project inventory](shots/um-jest-02.png)

### 11.5 Confirm the runtime with an administrator

Execution targets and runtimes are administrator-controlled. A regular
user does not install or register them from the project workflow.

**Step 10.** Ask the administrator to open **Administration → Settings
→ Workers & runtimes** and confirm that:

- the target you will use is enabled, online, not draining, and has
  free capacity;
- a runtime for your framework is registered on that target;
- the runtime/project pair is `ready-execution` for a real test run.

![Ready runtime in Workers & Test Framework Runtimes](shots/um-first-run-09.png)

`ready-discovery` is not enough for a real non-KRE execution. It means
the toolchain can support discovery/collection, but project execution
validation is still missing. `missing-dependency`,
`unsupported-version`, and `target-unavailable` must be fixed on the
target. `evidence-stale` means the readiness evidence no longer matches
the current configuration and must be refreshed.

### 11.6 Run one item

**Step 11.** Open the framework project or the project's Test/Inventory
view, then open one selectable discovered item. For a first run choose
the smallest fast item — one spec, feature, suite file, or API request
group rather than the entire regression scope.

**Step 12.** In the item's **Run** card fill only what you need:

![Discovered-item Run form](shots/um-first-run-10.png)

- **Worker** — start with `Auto` unless the administrator told you to
  pin a target.
- **Runtime** — choose the matching framework runtime when several are
  registered; otherwise `Auto` can select an eligible one.
- **Browser** — use `framework default` unless the framework documents a
  specific choice. Do not choose a Katalon browser for a non-Katalon
  runtime.
- **Framework options** — use Robot test/tag fields or pytest `-k`/`-m`
  filters only when you intentionally want a narrower selection.
- **Timeout** — set a finite upper bound appropriate to the item. Queue
  time is controlled separately by the queue deadline.
- **Interruption retry** — leave enabled only for idempotent tests. A
  retry repeats the whole run and can repeat external side effects.

Submit the run. You land on the execution detail page. The lifecycle
moves from queued through dispatch/preparation/running/collection into a
terminal state.

### 11.7 Read the result

Open the finished execution. Check these fields in order:

1. **State** — whether the machinery completed, failed, was canceled,
   or is unknown.
2. **Outcome** — the test result when tests really ran (`passed`,
   `failed`, or another honest outcome).
3. **Results** — per-case rows and failure messages.
4. **Evidence** — raw framework reports, JUnit XML, logs, screenshots,
   traces, videos, and the artifact manifest.
5. **Provenance** — source repository, exact revision, target, runtime,
   user, timestamps, and whether the execution is live or imported.

![Passed execution detail](shots/um-first-run-11.png)

A `completed` execution with outcome `failed` is a genuine test failure.
A `failed` execution with few or no cases is normally an infrastructure,
dependency, licensing, checkout, or collection problem. `unknown` means
the evidence is insufficient; reconcile it before treating the tests as
either passed or failed.

![Execution artifact area](shots/um-first-run-12.png)

### 11.8 What just happened — in one paragraph

Arktos Firn copied the exact recorded source revision to an execution
target, invoked the selected framework runtime there, collected the
framework's result files and evidence, normalized machine-readable
results into the execution record, stored artifacts durably, and kept
the lifecycle state separate from the test outcome. The portal
orchestrated and recorded the work; the tests ran on the target, not in
your browser and not inside the web request.

---

## 11A. Framework walkthrough — Jest

This walkthrough uses a repository whose Jest project lives in a folder
called `jest`. Adjust only the project-root value for your own layout.

You need a synced binding, permission to edit the project, and a Jest
runtime whose runtime/project pair is `ready-execution`.

### What is different about Jest

Jest runs through Node.js tooling on the execution target. The current
security boundary is explicit:

- static discovery reads configuration and test files without executing
  them;
- native collection may execute repository-controlled configuration and
  requires the approval flow described in §4.2;
- dependency preparation (`npm ci`) is an explicit schedule option,
  not something static discovery or a default manual run does silently;
- when dependency preparation is enabled, `package-lock.json` is required
  and install scripts may execute on the isolated target. Use it only for
  repositories and dependency trees you are allowed to execute.

### Step by step

**Step 1.** Open the project's **Git bindings** tab and confirm that the
binding status is synced. The short commit value on the row is the source
revision discovery and execution will use.

![Repository binding row](shots/um-first-run-07.png)

**Step 2.** In that binding row choose **Add framework project** and fill:

| Field | Value |
|---|---|
| Project display name | `jest-tests` |
| Framework / runner | `Jest (Node.js)` |
| Project root | `jest` |

Use **Preview discovery** if you want to inspect the parse. Then choose
**Save draft**.

![Jest framework-project form](shots/um-jest-01.png)

**Step 3.** On the saved framework-project page choose **Run discovery
(validate)**. When it reaches `ok`, open the saved inventory. You should
see one row per discoverable Jest file or executable identity. Rows whose
identity static parsing cannot prove remain candidates rather than
selectable tests.

![Validated Jest inventory](shots/um-jest-02.png)

**Step 4.** Open one small selectable item. In its **Run** card choose
the Jest runtime (or `Auto` when only one compatible runtime exists),
leave browser at framework default, set a finite timeout, and submit.
There is no separate “tick items in a central run dialog”: the item you
opened is the selection.

![Discovered-item Run form](shots/um-first-run-10.png)

**Step 5.** Wait for the terminal state. For a passing run expect state
`completed`, outcome `passed`, normalized result rows, and artifacts such
as `Reports/jest.json`, JUnit/report output when produced, console logs,
and the artifact manifest.

![Completed Jest execution](shots/um-jest-03.png)

### Reading a Jest failure

A failed assertion is a genuine test result: the outcome is `failed` and
the row contains Jest's own message, for example
`expect(received).toBe(expected)`. Open the raw Jest output artifact for
complete context. Do not treat a missing dependency, missing lockfile,
wrong executable, or absent result file as a test assertion failure —
those are readiness/environment failures and belong to the target setup.

### Common Jest mistakes

- entering `/jest` instead of the repository-relative `jest`;
- putting `package.json` and `package-lock.json` in different folders;
- enabling dependency preparation for an untrusted dependency tree;
- editing the repository but forgetting to sync the binding again;
- expecting Jest `-t` name matching to be a guaranteed unique test
  selector before native collection has proven the identity unambiguous.

## 11B. Framework walkthrough — Postman

Postman tests live in exported collection JSON files. Arktos Firn can run
them through Newman or Postman CLI depending on the runtime/framework
configuration.

You need a synced repository containing at least one exported collection
and a Postman-capable runtime in `ready-execution` for the project.

### Step by step

**Step 1.** On **Git bindings**, choose **Add framework project** for the
synced binding. Fill:

| Field | Value |
|---|---|
| Project display name | `api-collections` |
| Framework / runner | `Postman collections (Newman / Postman CLI)` |
| Project root | `postman` or the folder containing your collections |

Choose **Save draft**, then **Run discovery (validate)**.

![Framework-project form](shots/um-first-run-08.png)

**Step 2.** Open the validated framework project. Collection rows show
their repository paths and hierarchy. Postman individual requests are not
promised as universally runnable units: folder/request selectability
depends on what the engine can address unambiguously.

![Validated Postman inventory](shots/um-postman-01.png)

**Step 3.** Open the collection or selectable folder you want to run. In
its Run card choose the runtime, optionally a release, timeout and retry
policy, then submit. Collection environment and iteration choices belong
to the framework project/schedule configuration; validate them before
depending on the run.

**Step 4.** Read the terminal execution. Passing collections produce
normalized rows plus raw Newman/Postman output artifacts. Newman writes
`Reports/postman.json` in the run workspace when the JSON reporter is
used; JUnit output, logs and the manifest are collected when present.

![Completed Postman execution](shots/um-postman-02.png)

### Reading results

Each normalized row represents a request/assertion-level result the
parser could map. A row such as `expected 200 to equal 500` is a real API
test failure. Instantly failing requests often mean an unresolved
`{{variable}}` or an unreachable service — remember that network
reachability is measured from the execution target, not from your
workstation.

### Common Postman mistakes

- exporting an environment file but no collection file;
- relying on variables without configuring the environment input;
- testing a service available only on your workstation network;
- assuming collection write-updated output in the repository — execution
  uses the synced revision and does not mutate it.

## 11C. Framework walkthrough — Bruno

Bruno collections are file-based. Collection roots are recognized by
`bruno.json` or `opencollection.yml`, with `.bru` request files beneath
them. Bruno runs at the collection root; pointing above or below it can
change what the `bru` CLI believes the collection is.

### Step by step

**Step 1.** Add a framework project on the synced binding:

| Field | Value |
|---|---|
| Project display name | `api-bruno` |
| Framework / runner | `Bruno collections (bru CLI)` |
| Project root | the folder containing the Bruno collection root |

Save the draft and validate discovery.

**Step 2.** Open the validated inventory. Rows are path-addressed, so two
requests with the same display name in different folders do not collapse
into one ambiguous identity.

![Validated Bruno inventory](shots/um-bruno-01.png)

**Step 3.** Open a selectable item or collection node and run it with a
compatible Bruno runtime. Set the environment only through the supported
framework/schedule fields; do not paste secrets into test names, tags or
free-text fields.

**Step 4.** Read the execution. Bruno writes structured output such as
`Reports/bruno.json` and report output when configured; JUnit, logs and
the manifest are collected when produced. Assertion messages are Bruno's
own text and are preserved in result rows.

### Common Bruno mistakes

- choosing a project root that is not the collection root;
- omitting the environment needed to resolve variables;
- splitting mutually dependent requests into separate runs when they
  require shared state;
- storing real credentials in `.bru` files instead of environment or
  secret-controlled configuration.

## 11D. Framework walkthrough — Pytest

Pytest tests are Python modules, classes and functions. Discovery may be
static, but exact parametrized/node identities sometimes require native
collection because loading pytest can execute repository Python code.

### Step by step

**Step 1.** Add a framework project:

| Field | Value |
|---|---|
| Project display name | `unit-tests` |
| Framework / runner | `pytest` |
| Project root | `tests` or the folder containing the pytest project |

Optionally set `pytest.ini`, test roots, include/exclude patterns or BDD
fields when the defaults do not match the repository. Save draft and run
validation.

**Step 2.** Inspect the validated inventory.

![Validated pytest inventory](shots/um-pytest-01.png)

If rows you need are candidates, open **Discover on worker…**, choose a
compatible isolated runtime, read the code-execution notice, tick the
approval checkbox, and queue native collection. Do not use native
collection merely to reread already valid static evidence.

**Step 3.** Open a selectable item. In the Run card choose the pytest
runtime. Use **pytest options** only when needed:

- keyword expression maps to pytest `-k`;
- marker expression maps to pytest `-m`;
- blank fields run the opened selection without additional filtering.

Parallelism uses pytest-xdist (`-n`) when the target probe proved xdist
is available. If not proven, dispatch refuses the optional dependency
rather than pretending parallelism exists.

**Step 4.** Read the terminal execution. Passing runs show outcome
`passed`; assertion rows contain pytest's failure text. Missing imports
or interpreter packages are environment failures: install them into the
same Python environment the runtime uses on the target.

![Passed execution detail](shots/um-first-run-11.png)

## 11E. Framework walkthrough — Robot Framework

Robot suites are `.robot` files interpreted through a Python runtime
containing Robot Framework and the project's libraries.

### Step by step

**Step 1.** Add a framework project with framework `Robot Framework` and
the repository-relative root containing `.robot` files. Save draft and
validate discovery.

**Step 2.** Review the validated rows.

![Validated Robot Framework inventory](shots/um-robot-01.png)

**Step 3.** Open a selectable suite or case and run it. Robot-specific
fields on the Run card mean exactly what Robot means:

- **test name** selects a test by name;
- **include tags** / **exclude tags** are comma-separated tag filters;
- browser selection is not a portal-controlled Robot setting. Browser
  choice belongs to the Robot project/library configuration on the
  target.

Parallel Robot execution uses Pabot only when the readiness probe proved
it. Without that evidence the parallel option is refused.

**Step 4.** Read results and artifacts. Robot's native `output.xml`,
`log.html`, and `report.html` are collected when produced. Open
`log.html` for detailed keyword expansion; use normalized rows for the
portal-level outcome.

![Passed execution detail](shots/um-first-run-11.png)

## 11F. Framework walkthrough — Behave

Behave tests are Gherkin `.feature` files backed by Python step
implementations. The feature file alone is not enough: the runtime Python
environment must contain Behave and the project's support dependencies.

### Step by step

**Step 1.** Add a framework project with framework `Behave`, a display
name such as `bdd-tests`, and the repository-relative root containing
`features`. Use the BDD root fields when feature files and step
implementations are separated.

**Step 2.** Save draft, validate discovery, and inspect the inventory.

![Validated Behave inventory](shots/um-behave-01.png)

**Step 3.** Open a feature or scenario row that is selectable and run it
with a Behave-compatible Python runtime. Missing step implementations
fail as they would locally; that is a project/environment problem, not a
portal interpretation difference.

**Step 4.** Read normalized rows and artifacts. A failed row identifies
the scenario/step evidence available from Behave output. Use raw logs for
the complete traceback.

![Passed execution detail](shots/um-first-run-11.png)

## 11G. Katalon — static inventory and licensed execution

Katalon Studio projects are discovered from `.prj`, test-case, suite,
collection and profile files. Static inventory and planning do not
require a Katalon licence. Execution is different: the target must have a
licensed Katalon Runtime Engine installation and a registered runtime.
Arktos Firn invokes KRE but does not supply or bypass Katalon licensing.

Katalon authoring can be enabled separately on a binding. Source-authoring
permission is not report write-back permission; the two checkboxes are
independent because reading, editing test definitions, and publishing
report output have different risk profiles.

## 11H. Worked examples — suites, schedules, artifacts, and history

The examples below use a synced repository with a validated Jest framework
project in `jest`. They intentionally use the current project tabs rather
than a separate legacy “test-plan creation” screen.

### Example 1 — run a selection every night

A schedule is the saved recurring launch. It stores target selection,
framework, timing, worker/runtime choices, framework-specific filters,
dependency preparation, timeout, and overlap policy.

**Step 1.** Open the project and choose **Schedules-Executions**.

![Schedules-Executions tab](Screenshot-Doc/user/schedules.png)

**Step 2.** Expand **Create schedule** and fill:

| Field | Example | Meaning |
|---|---|---|
| Name | `nightly-jest` | Human-readable schedule label. |
| Target type | `Selection from discovery` | The schedule targets validated repository inventory rather than one app-side suite. |
| Targets | the small smoke items you validated | Each selected target is stored server-side. |
| What to schedule | `jest` | The framework for filters and dispatch. |
| Kind | `interval` | Repeat by minutes. |
| First run (UTC) | tomorrow `02:30` | Scheduling is UTC-based even though display preferences may localize it. |
| Interval minutes | `1440` | Once per day. |
| Runner / Runtime | `Auto` or the documented pinned pair | `Auto` uses eligibility; pinning is exact. |
| Timeout | `3600` | One hour of execution time; queue time is separate. |
| Dependency preparation | off unless required | `npm ci` executes dependency install scripts on the target. |
| Overlap | `Skip if previous run active` | Do not pile up overlapping nightly runs. |

Choose **Apply**. The row appears enabled. Use **Run now** only when you
want an extra immediate firing; it does not replace the recurring clock.
Use Edit to change future firings. Executions already created remain
immutable history.

![Schedule creation area](Screenshot-Doc/user/schedule-new.png)

### Example 2 — an app-side suite as a controlled regression set

An app-side suite is a curated ordered list of case references. It is
useful when the regression contract should be explicit rather than
“whatever discovery currently finds”.

**Step 1.** Open **Test → Suites** and choose **New suite**.

![New suite form](Screenshot-Doc/user/suite-new.png)

**Step 2.** Name it `release-candidates`, optionally describe its purpose,
select the source binding, move the required cases into the selected list,
and save. The detail page shows version and content hash. Editing entries
creates a new controlled suite version rather than silently rewriting the
old meaning.

**Step 3.** Open the suite and review entries before launching. The Start
execution card states the pinned source context and records an immutable
snapshot at dispatch. Choose worker/runtime, browser only when applicable,
timeouts and interruption retry, then choose **Run suite**.

![Suite detail](Screenshot-Doc/user/suite-detail.png)

The execution snapshot is immutable evidence of what was dispatched. It is
not a claim that repository files can never change; it records exactly
which suite version, entries, source pin and configuration this run used.

### Example 3 — reading artifacts after a run

**Step 1.** Open **Executions** and choose a finished execution.

![Execution detail](shots/um-first-run-11.png)

**Step 2.** Scroll to **Evidence**. Typical artifacts include raw
framework result data, normalized JUnit XML, console logs, screenshots,
traces/videos for browser frameworks, and the artifact manifest. Exact
files depend on the framework and on what the run really produced — the
portal does not invent missing evidence.

![Evidence and artifact list](shots/um-first-run-12.png)

**Step 3.** Use artifact hashes and the manifest when you need integrity
evidence. A hash proves the stored object matches the collected bytes;
it does not prove the test itself was correct. Read both the artifact and
the normalized result row before drawing a conclusion.

### Example 4 — reading history

**Step 1.** Open **Executions**. Use filters for project, outcome, state,
origin, framework, schedule, target, and date range.

![Execution history](Screenshot-Doc/user/execution-history.png)

**Step 2.** Compare two executions of the same logical test. Check the
source SHA first: different source revisions are the most common benign
explanation for different behavior. Then compare worker, runtime,
dependency-preparation, parallelism, timeout, and retry settings.

**Step 3.** Open a failed execution and read the failing rows.

![Failed execution detail](Screenshot-Doc/user/execution-detail-failed.png)

Do not resolve a failure by deleting the execution. Deletion is evidence
management, not result correction. Rerun when the cause is fixed and let
the new immutable execution sit beside the old one.


## 12. Troubleshooting

Each row is one problem. Read what you see, why it usually happens,
and what to do — with an example.

| What you see | The usual cause | What to do — with an example |
|---|---|---|
| Discovery finds zero items | the project root points at the wrong folder | point the root at the folder the tests are actually in — e.g. `tests/api` not the repository top — then Rediscover |
| Every API request fails in milliseconds | placeholders like `{{variables}}` have no values — no environment configured | set the environment file (Postman) or environment name (Bruno) — §5.4 |
| "You can run only at the root of a collection" (Bruno) | the project root sits one level above or below the collection root | point it exactly at the folder containing `bruno.json` |
| A runtime is missing from the run form | it has not yet proven it can run this framework in your project | check the runtime page — the first run in the project stamps that proof automatically |
| "deps_prepare requires a lockfile" | the repository has no `package-lock.json` committed | commit the lockfile, or vendor `node_modules` into the repository |
| "collect is not supported for this framework" | native collect was requested for Postman, Bruno or Katalon | use static discovery — it is the authoritative inventory for these frameworks |
| Execution INCOMPLETE but the tests passed | the artifact collection afterwards failed | report to your administrator — this is a pipeline defect, not a test result |
| An item is greyed out in the selection | the framework can only select whole files, not single tests | §4.4 — select the file or folder instead |
| Stale badges after upstream renames | the inventory still knows the old names | rediscover — stale entries warn but never drop silently |

## 13. Frequently asked questions

**Does discovery run my tests?** No. Static discovery parses files —
it never executes repository code, installs nothing, sends no
requests. Native collection runs the framework's own listing command
on an isolated runner, only when an admin explicitly starts it.

**Why can't I select a single Postman request?** Neither engine
(Newman nor postman-cli) can run one request — the product never
offers a selection the runner cannot honour. Select the folder or
collection instead.

**Why did my jest run install packages?** Jest needs its dependencies
to even list tests. The install is controlled — lockfile required,
audited, role-gated; see §4.5 and ask your administrator if your
repository should vendor `node_modules` instead.

**What happens if two people run the same tests at once?** Runs are
independent — each gets its own execution record, its own checkout of
its own recorded revision.

**Can a run follow a moving branch?** No — every run records and
checks out an immutable revision. History stays meaningful.

**Where did my artifacts go?** Open the execution — artifacts are
attached to it. Missing artifacts make the execution INCOMPLETE; that
is deliberate, evidence you cannot download is not evidence.

## 14. Glossary

**Artifact** — a file a run produces: reports, logs, screenshots.
Collected automatically; missing artifacts mean INCOMPLETE.
**Binding** — the connection between a project and a git repository.
**Candidate** — an inventory item visible but not yet individually
selectable (see granularity).
**Collection (framework)** — a Postman or Bruno API test collection.
**Discovery** — how Arktos Cryosphere learns which tests exist; static
(parse-only) or native (framework tool on a runner).
**Execution** — one run of tests, with its own immutable revision,
states, outcome and artifacts.
**Framework** — the test tool your tests are written for.
**Framework project** — project + framework + place in the repository.
**Granularity** — how finely a framework can select: whole project,
folder, file, or individual test.
**Inventory** — the discovered list of tests for a framework project.
**INCOMPLETE** — pipeline failure outcome; never a test result.
**Item** — one entry in the inventory.
**Native collection** — discovery by running the framework tool.
**Plan** — an ordered set of suites/items run together.
**Probe** — the readiness check of a runtime's toolchain.
**Provenance** — how an inventory item was discovered (static/native).
**Runtime** — a registered execution machine.
**Schedule** — a time- or event-triggered run definition.
**Stale** — an inventory entry that no longer matches the repository.
**Static discovery** — parse-only discovery; never executes anything.
**Suite** — a named, versioned set of tests defined in the app.
**Vendored** — committed into the repository itself (node_modules).

---


---

## 15. Unified Test tab and product collections

### 15.1 What this is for

The project **Test** tab is the single place for repository-discovered suites,
product-authored suites, and product collections. A collection is an ordered
list of runnable members. Running it creates one logical parent execution and
one child execution for each member, so you can follow the whole campaign and
still open each member's normal evidence page.

![Unified Test tab](shots/um28-test-tab.png)

### 15.2 Create and run a collection — step by step

1. Open **Projects** and select your project.
2. Open the **Test** tab. Use the tree or the **Test Collections** sub-tab.
3. Choose **New collection**. Give it a clear name and optional description.
4. Add suite or collection members from the same project. Product collections
   cannot include members from another project.
5. Put the members in the intended order. In sequential mode the next member
   is released only after all lower-order members have finished; a failed
   member does not stop later members.
6. Save the collection and open its detail page.

![Collection detail](shots/um28-collection-detail.png)

7. Choose **Run**. Select the execution profile, runner/runtime where asked,
   and optional release.
8. Submit the run. The portal opens the parent execution.
9. Watch the parent summary for the ordered campaign and open a child row for
   per-member tests, logs, and artifacts.
10. If you cancel the parent, cancellation propagates to children. Members
    still waiting for ordering release never start; already-running children
    use the normal cancellation path.

*If you do not see the Run action:* the collection has no runnable members,
you do not have launch permission, or the selected item is marked
non-selectable because its source disappeared. Restore the source or remove
the stale member; do not treat a non-selectable row as executable.

### 15.3 What to check afterwards

- Parent state and outcome are terminal (`COMPLETED`, `FAILED`, `CANCELED`,
  or a deliberately handled `UNKNOWN`).
- Each child has its own execution identity and artifact archive.
- Sequential ordering is visible in child start order when sequential mode was
  selected.
- Artifact downloads open only files belonging to that execution.

## 16. Reports, sharing, schedules, and exports

### 16.1 Saved reports and sharing

Open **Reports**. You can save a report definition privately or share it with
signed-in users. Sharing never makes a report public anonymously. An expiring
share link still requires the recipient to sign in, expires automatically, and
can be revoked. Project scoping is evaluated for the viewer when the report is
opened.

![Reports workspace](shots/um28-reports.png)

### 16.2 Export a report — step by step

1. Open the report and set the filters you need.
2. Choose **CSV**, **XLSX**, **PDF**, or **DOCX**.
3. Wait for the download. PDF and DOCX include server-rendered charts where a
   chart is part of the report; XLSX uses native workbook charts where Excel
   can represent them; CSV contains data only.
4. Open the downloaded file and check the filter summary, data rows, and chart
   pages before sending it onward.

![Report export controls](shots/um28-report-export.png)

If export fails, the product reports the failure instead of silently creating
a chartless document. Re-check the report filters and ask an administrator to
inspect the worker/system logs if the error persists.

### 16.3 Scheduled reports

A report schedule generates files using the definition owner's **current**
role and project access when the schedule fires. If that access is reduced,
the output is reduced too; if the owner is disabled, the run fails explicitly.
Downloads of generated scheduled files are limited to the owner and Admins
because they were produced with the owner's scope.

Retention is automatic. Older generated files expire according to the
administrator's count, age, and disk-cap settings. An expired download entry
explains that the file was pruned; it does not mean the report definition was
deleted.

## 17. Signing in with SSO (when configured)

Your administrator decides whether password sign-in, OpenID Connect, SAML, or
LDAP/Active Directory sign-in is available. If SSO is configured, use the
provider button or your directory username/password exactly as instructed by
your organization.

- After a successful external sign-in you return to Arktos Cryosphere already
  signed in.
- A first SSO sign-in receives the least-privilege default role unless an
  administrator or group mapping grants more.
- A wrong directory password, disabled account, untrusted certificate,
  hostname mismatch, or directory outage must produce a sign-in failure. Do
  not retry repeatedly; contact your administrator with the shown error time.
- If enforce-SSO is enabled, local passwords for normal accounts are not a
  fallback. Only the protected administrator break-glass path remains for
  recovery, and its use is audited.

The login page uses the current 2.9.0 split-panel design shown at the start of this manual.


## 18. Pushing test results from CI systems

Besides running tests itself, Arktos Cryosphere accepts results produced by
your own continuous-integration pipelines. A pipeline that already runs
pytest, JUnit, or any other JUnit-XML-producing step can push its result
file into a project's execution history — including the failures, because
a failed test run is exactly the evidence you want to keep.

Eight CI systems are supported: **Jenkins, Azure DevOps, GitHub Actions,
GitLab CI, CircleCI, TeamCity, Bitbucket Pipelines, and Harness**.

### 18.1 Creating a connection

Open the project and choose the **CI Integrations** tab (you must be
an Administrator, or a Test Manager assigned to the project). Choose the
CI system and a connection name. Arktos Cryosphere then shows the
connection's **bearer token exactly once** — copy it into your CI system's
secret store immediately (for Jenkins: a secret-text credential; for
GitHub Actions: a repository secret; and so on). The token itself is never
stored anywhere in Arktos Cryosphere, only its hash, so it can never be
shown or recovered later. If you lose it, rotate the connection (below)
and store the new token.

Each connection's token is locked to that one project and to the chosen
CI system. It physically cannot:

- submit results into any other project — the server rejects the push
  with a scope error;
- submit results claiming a different CI system — a token created for a
  Jenkins connection cannot push as GitHub Actions;
- read anything — it is a write-only ingest credential, useless for
  browsing or API reads;
- keep working after rotation or deletion — revocation is instant.

### 18.2 The pipeline step

The connection page shows a **copyable pipeline snippet for your CI
system** with the correct job/build variables already filled in. Every
snippet follows the same contract: the upload runs **even when the test
step failed** (`post { always }` in Jenkins, `if: always()` in GitHub
Actions, `when: always` in GitLab, and so on), because the results of a
failed run are evidence, not noise. Whether the pipeline itself goes red
is decided by your test step, exactly as before — pushing results never
hides a failure.

The snippets use the small zero-dependency client `to-ingest.pyz`, which
any signed-in user can download once from
`/system/integrations/client` on the portal — the exact `curl` download
line is included in every pipeline snippet on the project's CI
Integrations tab. It runs on any Python 3.8+ with no packages to install.
The client detects which CI system it runs in from the environment —
Jenkins (`JOB_NAME`/`BUILD_NUMBER`), GitHub Actions
(`GITHUB_WORKFLOW`/`GITHUB_RUN_NUMBER`), and so on — so inside a real
pipeline you normally pass no system or job arguments at all:

```
python3 to-ingest.pyz --server https://to.example.com --project <project-id> \
  --token-file .to-token reports/*.xml
```

Store the token in a file only for the lifetime of the step (`umask 077`
first, delete afterwards — the snippets do exactly that). Do not paste
the token into pipeline source.

### 18.3 What a push creates

A successful push creates one execution in the project's history:

- **origin** `imported` with framework `ci-push`, so you can filter CI
  executions apart from runs Arktos Cryosphere executed itself;
- the provenance envelope — CI system, job name, build number, attempt,
  build URL, and VCS revision — recorded on the execution;
- every test case from the JUnit file with its status, duration, and
  failure message;
- the outcome aggregated from the cases — a push containing failures
  becomes a FAILED execution;
- the raw result XML kept as a checksummed evidence artifact.

Re-pushing the same build (for example a retry of a flaky pipeline step
that uploads twice) does **not** create duplicates: the push is
idempotent on system + job + build number + attempt. A retry with a
higher attempt number is a separate execution, as it should be.

A pipeline that fails before producing any results can still report
itself with `--status-only`, so the connection page shows what happened
without inventing an empty test run.

### 18.4 Rotating and removing connections

**Rotate** on the connection mints a new token and revokes the old one
instantly — use it when a token may have leaked, or routinely. The new
token is again shown exactly once. **Delete** removes the connection and
revokes its token; previously ingested executions stay in history — they
are evidence and are never rewritten.

### 18.5 When a push is rejected

The server answers with a clear error and audits every rejection:

| Rejection | What it means, in plain words | What to do — example |
|---|---|---|
| `401 invalid or revoked token` | the token is wrong, rotated, or deleted | update the CI secret after a rotation |
| `403 token lacks the ingest scope` | the credential is not an ingest token | use the connection token, not a personal API token |
| `403 project outside token scope` | the push names another project | check the `--project` id in the snippet |
| `403 credential is bound to a different system` | a Jenkins token pushed as another CI | create a connection per CI system |
| `429 rate limit exceeded` | too many pushes in one minute | serialize the upload step; contact your administrator |
| `400 shape` errors | missing metadata or oversized/malformed files | push the JUnit XML, not the full build log |

---


## 19. Arktos Drumlin workspace

Arktos Drumlin — the test-management workspace — is a second, manually
focused workspace in the same Arktos Cryosphere installation. It manages test cases, requirements,
plans, manual executions, attachments, reports, and cross-project
copying. It does not replace the automated-execution workspace: the two
workspaces can be linked so automation results become evidence for
manual test-management cases.

Your administrator controls whether the module is enabled, who may
enter it, and which project options are visible. This section describes
the full interface; your role or project settings may hide individual
actions.

### 19.1 Entering the workspace and choosing a project

The sidebar brand identifies the active workspace. Use the workspace switcher
to move between **Arktos Firn** (test orchestration) and **Arktos Drumlin**
(test management). The control changes the whole sidebar and workspace context
rather than filtering the current page. Whenever you open a project-scoped
page, the sidebar header shows the current project directly under the module
name and links it back to the project overview.

The user menu in the header contains theme selection, **My account**, and
sign-out. Use **My account** for your display zone, workspace preference,
assignment notifications, automatic watching, password and API-token work
available to your account. Administration settings use the
General, Drumlin and Firn groups, while project-scoped Drumlin options
remain under the project.

Inside Arktos Drumlin the sidebar contains the module navigation. On
project-scoped pages an indented collapsible project group is nested
directly beneath **Projects** and is labeled with the project name and
short code. **Projects** itself remains a working link to the project
list. The project group contains Overview, Requirements, Test Plans, and
Test Cases in the same order as the project header. When your role
includes project-configuration work, a Settings entry follows them. The
group highlights the active area and disappears completely outside
project context. The primary module entries keep the same content and
order on module, project, and settings pages. A top-level **Reports**
entry sits in that module navigation independently of any selected
project. While you move through project pages, the project header and
its primary areas remain in context. Executions, reports, and baselines
open from Overview; Keywords, Platforms, Inventory, and Members are
managed under Project settings.

Project context follows the page you are viewing; it is not a global
selection and does not grant access by itself. Private projects are
visible only to members; non-members receive the same not-found response
as for a project that does not exist.

The module home is a wide dashboard rather than a simple project list.
Member-project cards summarize case counts, active plans, latest pass
rate, and requirement coverage. The dashboard also composes recent
execution records, the unread watched-change count, and bounded
uncovered-requirement highlights across the projects visible to you.
When an administrator enables the optional home widgets, **My open
assignments** and **Plan progress** appear as compact tables. Plan
progress follows the same visibility rules as the rest of the module;
when the project option restricts testers to assigned executions, the
progress shown to those testers counts only their assigned execution
units. Every row links back to the project, plan, execution, or coverage
view that owns the data.

![Arktos Drumlin home dashboard](shots/um29-tm-home.png)

### 19.2 Arktos Drumlin roles

Arktos Drumlin permissions use a fixed role matrix. Administrators may
configure plan-level overrides, but they cannot use the module to bypass
project visibility.

| Role | Typical use |
|---|---|
| **Admin** | Module settings, all projects, project deletion, storage/API/issue-tracker configuration. |
| **Test manager** | Project setup, test-case and requirement management, plans, assignment, reports, copy operations. |
| **Test designer** | Authoring and reviewing test cases and requirements. |
| **Tester** | Executing assigned cases, recording results, evidence and notes. |
| **Viewer** | Read-only access to visible projects and reports. |

These roles are separate from platform-wide user administration. A person
can therefore be an ordinary Arktos Firn user while holding an Arktos
Drumlin role for one or more projects in the workspace.

### 19.3 Projects

**Projects** lists the workspace projects visible to you. Project state is
part of the permission model: active projects are editable according to
role, on-hold projects remain visible but restricted, and closed or
archived projects are read-only. Project deletion is administrative,
requires the project to be archived, and is protected by an exact-code
confirmation.

Use the single **Search projects** field to filter the list by part of a
project name or short code. The status filter and **Include archived**
control combine with that search on the server, so large workspaces remain
paginated without exposing private projects; archived projects stay hidden
unless deliberately included. The directory also summarizes membership,
test content, visible active plans and latest execution activity; plan
counts and activity still respect per-plan access restrictions.

![Arktos Drumlin project directory](shots/um29-tm-projects.png)

On desktop widths the directory uses a balanced fixed-column table: the
project identity receives the widest column, statistics stay compact and
centered with correct singular/plural labels, and timestamps break only at
meaningful date, zone and UTC boundaries instead of wrapping mid-value.
Narrower containers scroll the table horizontally rather than compressing
those columns.

Open a project to use its header and tab bar. Project settings include:

- general metadata and lifecycle state;
- feature options such as requirements, platforms, inventory,
  prioritization, issue tracking, and automation linking;
- keywords, platforms, custom fields, test-environment inventory, and
  requirement/import defaults;
- project membership and per-project role assignments.

![Arktos Drumlin project overview](shots/um29-tm-project-overview.png)

Feature switches hide or show areas only. They never delete existing
data. Turning an option back on reveals the previously stored records.

When the inventory option is enabled, **Inventory** lists the hosts,
devices, and other environments that can be selected as the execution
“run on” target. Managers create and edit items on dedicated sectioned
forms; the list itself stays compact and shows state, owner, a short
notes preview, and the visible execution-reference count. Open an item
to read its complete notes with line breaks preserved and to review the
execution-reference history. References from test plans you cannot see
remain hidden. Deactivating an item preserves that history but removes
it from new execution choices; referenced items cannot be deleted.

### 19.4 Test cases and the test-case tree

**Test Cases** is the project repository for suites and cases. It uses
a wide two-pane layout: the suite tree stays on the left while the
selected suite or case opens in the detail pane on the right. The tree
shows direct and subtree case counts and keeps your filter in
deep-linkable URLs, so a filtered selection can be bookmarked or sent
to a colleague.

![Arktos Drumlin test-case tree and detail pane](shots/um29-tm-specification.png)

Typical test-case work:

1. Create suites and nest them to model the product structure.
2. Create cases at the root or in a suite. A case has an identifier,
   title, summary, preconditions, steps, expected results, priority,
   owner, keywords, custom fields, and attachments where enabled.
3. Use the filter field to reduce the tree by text or supported search
   criteria. Counts remain visible while filtering.
4. Select a case or suite to inspect and edit it in the detail pane.
5. Use bulk selection for importance, status, execution-type, owner,
   keyword, move, or delete operations offered by your role. Every bulk
   operation confirms the affected count before it is applied.

Users who may edit the specification can also reorganize it directly.
Drag a case by its row — anywhere outside the case link, selection
checkboxes and other controls — onto another suite row, onto any row
or empty space inside that expanded suite, or onto the **Specification
root** target. To move several cases at once, tick their
checkboxes first and drag one of the selected cases by its row. Dragging
a suite row re-parents that suite together with its whole subtree; the
server refuses drops into the suite itself or one of its descendants.
While dragging, an accent-coloured insertion line marks the real
landing position, targets are highlighted, invalid targets use distinct
danger styling and failures are shown in the tree panel. Dropping above
or below a case places the dragged case(s) at that sibling position;
dropping on a suite container appends cases after the suite's existing
cases. Suites use the upper and lower edge of another suite row for
sibling before/after placement, while the middle of the row drops inside
that suite as its last child suite. Because suites are shown before cases
within each parent, the line can move away from the pointer to the honest
structural insertion point. Links, checkboxes and expand buttons remain
ordinary controls and do not start moves. The same operations are
available without a mouse from **Move test case** or **Move suite** in
the detail pane. Moving a case is organizational rather than content
editing: it does not create a new version, change workflow state, or
alter execution history, and successful moves are audited.

Case creation and editing use grouped sections for identity, ownership,
narrative text and steps. The summary/objective, preconditions,
postconditions and every step action/expected-result field use portable
Markdown. In a JavaScript-capable browser they open in the embedded rich
editor with formatting, lists, links, tables and attached images; without
JavaScript the same fields remain plain Markdown text areas. Step action
and expected-result editors stay side by side on wide screens, with add,
remove, reorder and duplicate controls; bulk paste remains available in a
separate collapsible panel. Raw HTML is escaped rather than executed.
Attachment panels provide a copyable image reference that the Markdown
renderer resolves through the permission-checked attachment download
route; because attachments belong to saved objects, files are uploaded
after the owning case or step exists.

Test cases are versioned. Editing an approved or otherwise frozen case
creates a new immutable version instead of rewriting history. Review
transitions and the actors allowed for them are configurable within the
fixed role model. Obsolete cases stay in history but cannot be added to
new plans.

### 19.5 Requirements and coverage

When requirements are enabled for a project, **Requirements** uses the
same two-pane tree/detail composition as the test-case area.

![Requirement tree and coverage detail](shots/um29-tm-requirements.png)

Requirement specifications contain groups and requirements. A group can
contain further groups, while requirements carry status, importance,
text, attachments, and typed relations to other requirements.

Specification scope descriptions, requirement descriptions and optional
specification-level acceptance criteria use portable Markdown. In a
JavaScript-capable browser they are edited in an embedded rich editor with
formatted text, lists, links, tables and attached images; without JavaScript
the same fields remain plain Markdown text areas. Requirement descriptions
also offer compact reusable-template insertion in the editor toolbar. Raw
HTML is escaped during server-side rendering, and attached images resolve
only in their owning object context. Acceptance criteria appear in
specification detail, tree, printable and generated-document output and are
carried by copying, baselines, XML exchange and the REST API.

Coverage links connect requirements to test cases and store the
requirement revision that was linked. Later edits therefore do not
silently change what an old coverage statement meant. Coverage views
show covered and uncovered requirements and can generate or suggest
cases where the project workflow allows it. Requirements are versioned
under the same immutable-history rules as cases.

Requirement CSV import/export is available for interchange. Import
reports the exact rows and conflicts instead of silently dropping data.

### 19.6 Plans, builds, milestones, and assignment

A **test plan** selects the cases to execute for a testing round. Plan
entries can be added individually, by suite, or from filtered search
results. Entries keep their ordering, assignment, urgency and optional
pinned case version. Completed and archived plans are read-only.

![Test-plan detail with entries, builds, milestones, and progress](shots/um29-tm-plan-detail.png)

The add-cases picker lists only cases that can still be added. Suite rows
show how many filtered cases remain addable and how many are already in the
plan; a suite with nothing left to add is disabled with the reason. An empty
case result explains whether the project has no cases, the filters matched
nothing, everything matching is already planned, or matching cases are
currently ineligible, and offers filter clearing where applicable. The
filter controls use a normal GET form, so pressing Enter in the text search
applies the filter.

![Add-cases picker for a test plan](shots/um29-tm-plan-add-cases.png)

Plans contain **builds**. A build represents the product iteration being
tested. New executions normally belong to the current build; empty-shell
builds can be copied forward when a plan is reused.

**Milestones** attach dated completion goals to a plan. Depending on
the project's prioritization option, a milestone can have one overall
goal or separate goals per priority class. The plan page computes
Reached, On track, At risk, and Missed states from the selected build's
effective results and displays the counts behind the state.

The plan **Progress** summary, the current-build totals on the execution
screen and execution printout, and the status summaries in plan-related
reports use a print-safe proportional stacked bar. The legend always
lists passed, failed, blocked, skipped, and not run with their colours,
counts, and percentages, including zero-count states; zero-count states
simply occupy no bar segment. The numbers remain visible text rather
than being encoded only in the graphic.

Assignment is explicit. A tester can be assigned individual entries or
bulk-selected ranges. The **My assignments**/home widgets surface open,
completed and overdue work without exposing projects the user cannot
see.

### 19.7 Manual execution

The execution screen is a two-pane workspace: cases and filters on the
left, the selected run on the right. Header counters show the effective
latest-result distribution using both colour and text. Filters include
identifier, assignee (including unassigned), keyword, priority,
platform, and inventory item. Filter state is preserved in the URL.

![Manual execution workspace](shots/um29-tm-execution.png)

For the selected case you can:

- mark the overall result as passed, failed, blocked, skipped, or not
  run according to the workflow;
- record per-step results, actual results and notes;
- attach evidence files and inspect previous evidence;
- open the immutable execution history;
- create or link an issue for failed or blocked results when a tracker
  connection is configured;
- continue to the next not-run case after saving.

The run panel is keyboard-operable. Outside editable fields, use the
arrow keys to move through the tree, `p`, `f`, `b`, and `s` for common
result states, `n` for next-not-run, and `?` for the in-page help. Notes
are kept as a local draft until the server confirms the save.

Step actual results use the same embedded rich editor as test-case
authoring, with formatted text, lists, links and tables stored as portable
Markdown. The editor image control can choose a screenshot while recording:
the file is added to that step's evidence input and, after the save passes
the normal attachment checks, the temporary editor reference becomes the
permanent permission-checked attachment image. Execution notes remain plain
text rather than rich text.

Execution records are immutable. Correcting a result creates a new
record or an explicit audited correction rather than erasing the first
observation. Latest-effective-result logic combines manual and linked
automation evidence according to the project precedence setting.
Resolving an `UNKNOWN` automated outcome corrects the record only; it
never stops or alters the external automation process.

### 19.8 Attachments and evidence

Attachments are supported on suites, cases, individual steps,
requirements, plans, builds, executions, and execution steps. Uploads
are checked by content type and size, not by file extension alone.
Executable and active browser content is blocked even when its
extension looks benign.

Downloads always pass the same project and object permissions as the
page that showed the attachment. Deleting object bytes is separate from
deleting metadata: evidence needed by execution history can be retained
after the owning object is deleted. Administrator-configured retention
can prune old execution evidence bytes while keeping metadata rows that
say the bytes were removed by policy.

### 19.9 Reports, charts, and documents

The workspace-level **Reports** entry opens a project-independent
cross-project overview before you choose a project. It summarizes the
projects visible to your account, their lifecycle and content counts,
visible and active plans, execution activity, and the current result
distribution across each visible plan's latest active build. Search,
lifecycle and archived-project filters work like the project directory.
Private non-member projects and plans hidden by selected-plan access
never contribute to the page or its exports. Each project row links to
that project's report chooser.

![Workspace-level cross-project Reports overview](shots/um29-tm-workspace-reports.png)

Inside a project, the **Reports** area provides fixed and configurable
reports over cases, requirements, coverage, plans, executions, testers,
platforms, keywords, and issue links. Report output follows the viewer's
project scope and role; sharing a report cannot widen access.

![Project report chooser](shots/um29-tm-project-reports.png)

Chart pages use the same permission-scoped data as the tables. Where a
chart is unavailable, the table remains authoritative. Exports include
CSV and document-oriented formats according to the installation. CSV is
the machine-readable interchange format; document formats carry the
configured company, copyright and confidentiality markings. Text cells
that begin with spreadsheet-formula control characters are escaped in
CSV output. Cross-project exports use the same document generation and
audit conventions. They are direct downloads; because they do not belong to
one project, they are not stored in a project's generated-document list.

Printable execution and report pages are optimized for browser printing.
Generated document retention is controlled by the administrator; a
download can remain available after generation only when that retention
option is enabled.

### 19.10 Copying test-management content

Copy wizards are available for suites/cases, requirement structures, and
plans. A wizard follows the same six steps: choose source, choose target,
select content, choose dependency/conflict options, inspect the dry-run
preview, then confirm. No copy happens before the final confirmation.

The preview lists creates, skips, conflicts, warnings, and dependency
matches. Cross-project copies map keywords, platforms, custom fields,
users, and statuses explicitly instead of assuming identical names mean
identical configuration. Origin references are stored on copied objects
so provenance remains visible.

Case-copy options include whether attachments, requirement coverage,
and **automation links** are copied. Automation links are copied only
when the target project is linked to the same Arktos Firn automation
project; otherwise they are dropped with a warning rather than pointing
at automation evidence that is not valid for the target project.

Plan copies support content modes ranging from an empty shell to the
selected entries and builds. Milestones can be copied with or without a
date shift. Large operations run as visible background jobs when they
exceed the configured threshold; the copy history shows progress,
completion, cancellation, and the resulting report. Both immediate and
background copies use the same atomic transaction rules.

### 19.11 Linking automation results

An Arktos Drumlin project can be linked to an Arktos Firn automation
project. The link configuration maps automation inventory items to manual cases and
selects the result-precedence rule. Imported or pushed automation
results then appear as automated evidence beside manual executions.

![Automation link configuration and health](shots/um29-tm-automation-link.png)

When the project link explicitly allows automated triggering and the plan is
linked to an Arktos Firn test plan, the Drumlin plan page shows an
**Automated part** panel. **Run automated part** starts that linked Firn plan
through the normal orchestration queue; Drumlin does not execute the tests
itself. The action is available only when you hold execution permission for
the Drumlin plan and execution/project access on the linked Firn side. The
result can then be published interactively into the chosen build; automatic
intake continues to follow the link's existing release-linked automatic
rules. In a project that requires result signatures, interactive publication
includes the same signing ceremony as manual result recording.

The link is directional evidence, not a merge of the two object models.
Manual cases remain editable in Arktos Drumlin and automation items
remain owned by Arktos Firn. If the automation project or item is
unavailable, existing records remain readable and warnings identify the
broken mapping.

### 19.12 Version integrity, comparison, and plan-version adoption

Test-case and requirement versions are immutable once the content is locked.
A case version locks when it has execution results; a requirement version
locks when coverage links or a baseline reference that exact version. Editing
locked content never rewrites the recorded version. Arktos Drumlin creates
the next version as a copy, requires a change note, and leaves the executed
or linked version unchanged. Version numbers are never reused. Keywords,
attachments, custom-field values, review comments and workflow state remain
editable within the normal permission rules even when the core content is
locked.

Case and requirement history tables use the full content width and keep
version/state/signature badges, keyword or title context, timestamp, change
note and actions in separate aligned columns. When deletion is unavailable,
the action column explains which execution, baseline, coverage, signature or
plan reference preserves the version.

Use **Compare versions** from a case or requirement history to review any
two versions. The comparison is read-only and can switch between a
side-by-side two-column view and a unified inline view. It highlights word
level text changes and reports steps as added, removed, changed or moved.
Plan entries link directly to a pinned-version/newest-version comparison
when an update is available.

A plan entry keeps its pinned version until a user with plan-edit rights
deliberately adopts a newer eligible version. Plan lists, plan details and
the execution screen display a newer-version badge. **Review adoption**
opens a preview naming every affected case, the old and new versions and a
comparison link; nothing changes until confirmation. Adoption preserves
assignments and never rewrites results. Closed builds stay frozen. In an
open build, a result recorded against the earlier version remains recorded
and is flagged **result is for an earlier version**; readiness reporting
counts that work separately as needing re-test. A plan can opt into
automatic adoption at approval time, but the option is off by default.

### 19.13 Relations and per-version keywords

Keywords belong to the exact case version. A copied or newly created version
starts with the keywords of its source version, after which the two versions
can diverge. Test-case filters and search use the newest version, while
plans, execution filters and plan reports use the pinned version. Import,
export, copying, version comparison and the REST API carry the same
per-version keyword sets.

Cases in the same project can be related as **related to**, **depends on /
required by**, **blocks / blocked by**, or **duplicate of / has duplicate**.
Self-relations, cross-project relations, duplicates and dependency cycles
are rejected; the rejection identifies the dependency chain. Relations are
shown in both directions on the case page, including obsolete markers.

The execution screen shows dependency results for the same build and
platform. By default they are warnings. When the project enables dependency
enforcement, a result cannot be recorded while a dependency is not Passed
unless a Test Manager or administrator supplies an override comment. The
override is audited. When adding a case to a plan, Arktos Drumlin offers its
dependencies as individually selectable additions.

### 19.14 Watching changes and text templates

Use **Watch** on a case, requirement or requirement specification to follow
it in the in-app feed. **Watched changes** lists new versions, workflow and
status changes, coverage/link changes, review comments, relation changes
and removals, newest first. Filters cover object, event type and unread
state; entries can be marked read one at a time or all at once. The sidebar
and home page show the unread count. The feed is visibility-scoped: entries
appear only while you may still view the object. Watching is strictly
in-app — no e-mail or other outbound user notification is sent.

Automatic watching is an opt-in account preference for objects you create
or own. An administrator configures feed retention (90 days by default),
and each user can watch at most 1,000 objects.

Text templates provide reusable rich-text starts for case summaries,
preconditions and postconditions, step actions and expected results,
requirement descriptions, plan and build descriptions, and execution notes.
Templates can be global, project-scoped or personal. At most one default can
exist per field in each scope; personal defaults override project defaults,
and project defaults override global defaults. New-object fields are
pre-filled with the applicable default. In an editor, use **Insert template**,
choose the template, then insert at the cursor or replace the field after
confirmation. Project code, current date, current user and existing-object
identifier placeholders resolve on insertion; unknown placeholders remain
unchanged. Later template edits never rewrite text already inserted.

### 19.15 Tracker, repository, and requirement-source integrations

When the project option is enabled, failed or blocked results can link an
existing tracker issue or create a new one. Creation is pre-filled with the
case identifier and version, failed-step evidence, expected/actual text,
build, platform and a link back to the result, and remains editable before
sending. Native Jira, GitHub Issues, GitLab Issues, Redmine, MantisBT,
Bugzilla and YouTrack connections can also look up and synchronize issue
status where the adapter declares that capability. Unsupported capabilities
degrade to link-only behavior and say so in the interface. Project managers
choose the remote project, issue type and field mapping after a successful
test call. Issue state and synchronization warnings appear beside the
execution evidence.

Code repository connections link case versions to automation script files.
A script link names the repository connection, path and branch, tag or
commit. The case page renders a repository file link and can run an explicit
existence check. Script links belong to the exact case version, are copied
forward to new versions, and travel through import/export, copying and the
API. Automated cases can reference an item discovered through the Arktos
Firn link layer.

External requirement sources synchronize one way into a requirement
specification. A manager binds a source query and field mapping; the first
run requires a preview and confirmation before anything changes. Changed
source items create new requirement versions with automatic change notes,
while local case links, keywords, custom fields, relations, attachments and
ownership stay untouched. Removed or closed source items become Obsolete
and are never deleted. Mastered fields cannot be edited locally, and every
run has a stored per-item log. After the first confirmed run, a manager may
allow unattended scheduled synchronization.

Credentials remain in the central credential store. Outbound integration
calls use TLS verification and timeouts and refuse private, loopback and
link-local targets unless an administrator explicitly allows the host.

Project tracker mappings, repository bindings and requirement-source bindings
all depend on reusable connections created centrally in Arktos Drumlin
administration. If no connection exists yet, or every connection is inactive,
the binding page says so instead of showing an empty required selector. Users
with connection-administration rights receive a direct link to the relevant
administration page; other project managers are told to ask a system
administrator. The repository page also distinguishes the case where every
active connection is already bound. XML exchange has no such prerequisite:
canonical Arktos Drumlin XML import remains available without a reusable
foreign-system connection or a project-local mapping profile.

### 19.16 Baselines and XML exchange

A baseline is an immutable checksum-protected snapshot. A test-case
baseline captures the suite tree, exact case and requirement versions,
statuses, links, relations and keywords. A plan baseline captures entries,
pinned versions, platforms, builds, result summaries, assignments and
requirement coverage. Create one manually from the **Baselines** action on
the project Overview page; a project can also create plan baselines
automatically when a build closes or a plan completes. Baselines cannot
be edited. Versions contained in a baseline count as locked. Deleting
one is administrator-only and requires an audited reason.

![Baseline list for a project](shots/um29-tm-baselines.png)

Compare two baselines of the same type, or a baseline with the current
state, from **Compare baselines**. The comparison reports added and removed
objects, field/version/status changes, result changes and coverage changes,
links case-version changes to the normal version comparison, and exports
through the existing document formats.

**XML exchange** exports test-case content, requirements, plans,
results or a complete project as schema-versioned XML, optionally with
attachments embedded or packed in an archive. Imports validate the schema,
use hardened parsing limits, show a preview, and apply atomically only
after confirmation. Conflict policies skip, rename or create new versions;
reports list every created, changed and skipped object. Identifiers are
regenerated by the target project's rules and internal links are mapped to
the regenerated identifiers. Project-scoped mapping profiles can adapt
restricted foreign XML shapes without executing arbitrary XPath. CSV and
JSON exchange remain available unchanged.

![XML exchange page](shots/um29-tm-xml-exchange.png)

### Audited reasons and confirmation steps

Actions whose audit record requires a reason — including deletions, workflow
or lifecycle status changes, corrections, membership changes and configuration
changes — open a deliberate confirmation step instead of placing a small input
beside the action button. Read the consequence text, enter the audited reason
(normally at least ten characters) and complete any action-specific fields,
including the electronic-signature ceremony when the project requires one.
**Cancel** or Escape closes the dialog without submitting. Without JavaScript
a no-script inline form of the same fields remains available; in either case
the server validates the reason again and remains authoritative.

### 19.17 Electronic signatures

A project can require an electronic signature separately for test-case
approval, requirement approval, plan activation, plan completion, build
closure, baseline creation and result recording or correction. Project Test
Managers and administrators configure these choices in **Project settings →
Electronic signatures**. Every switch is off by default, each change needs an
audited reason, and a change affects only future actions. When a signature is
required, the action form shows an **Electronic signature required** block.
Password and directory
accounts re-enter their current secret. OIDC and SAML accounts use
**Re-authenticate with identity provider**, return to the form, and submit it
within five minutes. One fresh ceremony covers one user action, including a
bulk result submission or one confirmed import. If the identity provider
cannot force or prove a fresh login, the action is refused rather than
performed unsigned. The signature comment is optional and limited to 2,000
characters.

![Project electronic-signature settings](shots/um29-tm-settings-signatures.png)

The immutable signature evidence stores the signer snapshot, UTC signing
time, fixed meaning, comment, exact object type/id/version and a SHA-256
content hash. It is shown on the signed record, in version and execution
history displays, on printouts, reports and exports, and through the REST
API. XML exchange exports signature evidence for review, but importing XML
never copies a signature onto a copied object; a result-bearing import asks
for a new result-recording ceremony at confirmation time.

A signature stays with the exact content it attests. Editing a signed test
case or requirement creates a new unsigned version rather than moving the
signature. Signed plan and build content is locked outside lifecycle state
changes. A signed result cannot be edited or deleted: correction creates a
successor result with a mandatory reason, while the original row and its
signature remain visible. Copies of signed objects start unsigned.
Signature-required automatic result projection cannot perform a human
re-authentication ceremony and is refused; publish the result through the
interactive manual-publish flow instead.

### Audit review and record history

Plan and build pages can show an **unreviewed audit entries** indicator when
the installation uses periodic audit review. The indicator is evidence-status
information, not a defect in the plan or build itself. If the project option
requires audit review before build closure, closure is refused until all
in-scope audit entries have been covered by completed reviews; correct the
coverage gap rather than deleting or editing immutable evidence.

Administrators and Test Managers use **Test Management → Audit reviews** for
the review workspace. The workspace can create scoped reviews, inspect entries
in time order, flag and resolve exceptions with the required signature, and
review coverage gaps. Entries created by the reviewer remain visible but are
not covered by that same reviewer's sign-off; another authorised reviewer must
cover them.

![Audit review workspace](shots/um29-tm-audit-reviews.png)

The same workspace shows audit-chain and operational log integrity panels.
**Run verification in background** starts the check without blocking ordinary
work, and the latest completed result is shown as verified or with the exact
first failing sequence. This capability does not open the administrator-only
live audit/log screens and does not permit seal, retention or anchoring
configuration.

Export panels on the review workspace let Administrators and Test Managers
export filtered audit evidence as CSV, JSON or PDF and filtered operational-log
evidence as CSV or JSON Lines. Every export uses the same bounded snapshot,
fixed filters, row caps and audited background-job mechanism as the
administrator screens. Non-administrator exporters can download only export
jobs they created themselves. Audit and log rows remain read-only; an export
is evidence output, not an editing mechanism.

Test cases, requirements, plans, builds and executions provide a **History**
view. It shows audit evidence attached to that object and
its relevant child records in a stable time-ordered table, including actor,
event, outcome, source/request correlation and before/after details where the
audit event records them. Filters can narrow actor, event code, outcome,
source, request id and time range, and ordering can be reversed. The view is
project-scoped: installation authentication, settings and user-management
audit rows remain on the administrator's system audit pages.

### 19.18 Extensions

Server-installed extension packages can add report kinds, tracker or
requirement-source adapters, import/export formats, read-only panels and
event observers. Users see extension panels only in defined read-only slots
on case, requirement, plan and execution pages. A failing extension does
not break the core page; the fault is logged and the extension entry shows
the error. Repeated failures can disable the extension automatically.

There is no web upload or installation mechanism. Only a server
administrator can install the Python package, and only an administrator can
enable, disable or configure it. Packages without a verifiable signature
are labelled as unsigned.

### 19.19 Search, saved filters, CSV, and REST API

Case search combines identifier, exact current version, content text,
keywords, requirement, relation type, status, importance, execution type,
owner, custom-field values, and origin provenance. Independent criteria are
combined conjunctively. Keyword criteria use the current case version and
can require any or all comma-separated names. Choosing a custom field alone
does not run an unfiltered search; enter a value to make that criterion
active. Saved filters can be personal or shared in the project; loading a
shared filter re-evaluates your current permissions.

CSV import/export is available for case and requirement interchange.
Exports preserve portable Markdown source rather than rendered HTML so
the files can move between installations.

When the administrator enables the REST API, users with the appropriate
permission can create personal API tokens. Tokens use the documented
`tmapi_` bearer format, expire by default after the configured lifetime,
and are rate limited per token. Write endpoints enforce the same role,
project-state, and plan-state rules as the browser interface. Endpoint
shapes and error payloads are documented in
`docs/tm/TM_REST_API.md`; keep the raw token secret because
only its hash is stored.

### 19.20 Accessibility, themes, and browser support

Arktos Drumlin pages are server-rendered and follow the shared design
system. They support light and dark themes, visible focus states,
text-plus-colour status encoding, semantic progress bars, keyboard
operation for tree navigation and the execution run panel, and deep
links that preserve selection and filters. When JavaScript is available,
selecting another item in the test-case or requirements tree also restores
the prior window and tree-pane scroll position after the server-rendered
navigation, so users do not lose their place in long trees; direct deep
links, print output and no-JavaScript use keep normal browser behaviour.
Dialogs trap focus while open and return focus when closed.

The interface uses no client-side SPA framework and does not require a
browser extension. Very large trees are rendered server-side and remain
usable with browser find-in-page and keyboard navigation.

---

## Appendix A. Field reference

Every input field in the application, alphabetically by field name.
Each entry gives the label you see on screen, what the field is, its
allowed values and its default. Worked examples and common mistakes
are in the chapter covering the function.
> Forms marked `*Form` in the system/admin blueprints are covered
> in the Administrator Manual chapters; they are listed here too so this
> reference is complete in one place.


### `allowed_projects`

- **Allowed projects** (selectmultiple)   *(in form `RunnerForm`)*

### `authoring_writable`

- **Source authoring (edit native definitions)** (boolean) ; default `True`   *(in form `BindingForm`)*

### `backup_file`

- **Backup file (.tobackup)** (file)   *(in form `RestoreStageForm`)*

### `binding_id`

- **Source binding** (string)   *(in form `SuiteForm`)*

### `browser_type`

- **Browser** (select) — values loaded dynamically ; default `Chrome (headless)`   *(in form `ScheduleForm`)*

### `bruno_collection`

- **Collection folder** (string)   *(in form `ScheduleForm`)*

### `bruno_environment`

- **Environment** (string)   *(in form `ScheduleForm`)*

### `bruno_tags`

- **Tags** (string)   *(in form `ScheduleForm`)*

### `candidate`

- **Detected candidates** (radio)   *(in form `AddressForm`)*

### `case_refs`

- **Test cases** (selectmultiple)   *(in form `SuiteForm`)*

### `certificate`

- **Certificate / full chain (PEM)** (file)   *(in form `ImportCertForm`)*

### `concurrency`

- **Concurrency** (integer) ; default `1`   *(in form `RuntimeForm`)*

### `config_file`

- **Framework config file (pytest.ini / cypress.config.js / playwright.config.ts / .prj …)** (string)   *(in form `FrameworkProjectForm`)*

### `confirm`

- **Confirm passphrase** (password)   *(in form `BackupCreateForm`)*

### `confirm_password`

- **Confirm new password** (password)   *(in form `ChangePasswordForm`)*

### `connection_mode`

- **Connection mode** (radio) — allowed values: `local`, `remote` ; default `local`   *(in form `RunnerForm`)*

### `credential`

- **Your password / fresh-install setup token** (password)   *(in form `RestoreStageForm`)*
- **Your password / fresh-install setup token** (password)   *(in form `RestoreApplyForm`)*

### `credential_file`

- **Worker-local credential file (remote dispatch)** (string) . Absolute path on the WORKER to a protected credential file (0700 dir / 0600 file). The spec carries this path only — the worker's resolver reads the value at exec time.   *(in form `RuntimeForm`)*

### `credential_ref`

- **Credential reference** (string)   *(in form `BindingForm`)*
- **Credential reference** (string)   *(in form `RuntimeForm`)*

### `current_password`

- **Current password** (password)   *(in form `ChangePasswordForm`)*

### `deps_prepare`

- **Dependency prepare (npm ci)** (select) — allowed values: ``, `false`   *(in form `ScheduleForm`)*

### `description`

- **Description** (textarea)   *(in form `ProjectForm`)*
- **Description** (textarea)   *(in form `SuiteForm`)*
- **Description** (textarea)   *(in form `ScheduleForm`)*
- **Description** (string)   *(in form `SecretForm`)*
- **Description** (textarea)   *(in form `RunnerForm`)*
- **Description** (textarea)   *(in form `RuntimeForm`)*

### `display_name`

- **Display name** (string)   *(in form `UserForm`)*

### `exclude`

- **Exclude patterns (one per line)** (textarea)   *(in form `FrameworkProjectForm`)*

### `executable_path`

- **KRE path on the selected worker** (string)   *(in form `RuntimeForm`)*

### `execution_profile`

- **Execution profile** (string) ; default `default`   *(in form `ScheduleForm`)*

### `external_enabled`

- **Enable external/LAN access** (boolean)   *(in form `AddressForm`)*

### `external_host`

- **External/LAN address** (string) . IP address or DNS hostname (no scheme, path, or port). A private LAN IP is fine — it does not make the site Internet-accessible; DNS must resolve and any NAT/firewall forwarding is configured separately.   *(in form `AddressForm`)*

### `feature_roots`

- **Feature-file roots — BDD only (one per line)** (textarea)   *(in form `FrameworkProjectForm`)*

### `framework`

- **What to schedule** (select)   *(in form `ScheduleForm`)*
- **Framework / runner** (select)   *(in form `FrameworkProjectForm`)*

### `git_ssh_key_path`

- **Worker-side SSH key path (for ssh:// bindings)** (string) . Path on the worker's filesystem to its deploy key — the key material never enters the portal.   *(in form `RuntimeForm`)*

### `http_mode`

- **HTTP listener mode** (radio) — allowed values: `redirect`, `disabled`, `development-insecure` ; default `redirect`   *(in form `PortsForm`)*

### `http_port`

- **Public HTTP port (redirect-only)** (integer)   *(in form `PortsForm`)*

### `https_port`

- **Public HTTPS port** (integer)   *(in form `PortsForm`)*

### `include`

- **Include patterns (one per line, e.g. **/*.spec.ts)** (textarea)   *(in form `FrameworkProjectForm`)*

### `intermediates`

- **Intermediate certificates (PEM, optional)** (file)   *(in form `ImportCertForm`)*

### `internal_app_port`

- **Internal app port (Waitress, loopback)** (integer)   *(in form `PortsForm`)*

### `interval_minutes`

- **Every N minutes** (integer) ; default `60`   *(in form `ScheduleForm`)*

### `jest_test_name`

- **Test name pattern** (string)   *(in form `ScheduleForm`)*

### `jest_test_path`

- **Test path pattern** (string)   *(in form `ScheduleForm`)*

### `kind`

- **Kind** (select) — allowed values: `once`, `interval`   *(in form `ScheduleForm`)*
- **Kind** (radio) — allowed values: `git`, `runtime`, `license` ; default `git`   *(in form `SecretForm`)*

### `licence_code`

- **Licence code** (string)   *(in form `LicenceActivationForm`)*

### `max_slots`

- **Max concurrent slots** (integer) ; default `1`   *(in form `RunnerForm`)*

### `misfire_policy`

- **Missed fire** (select) — allowed values: `late`, `skip` ; default `late`   *(in form `ScheduleForm`)*

### `mode`

- **Restore mode** (radio) — allowed values: `fresh`, `replace`   *(in form `RestoreApplyForm`)*

### `name`

- **Name** (string)   *(in form `ProjectForm`)*
- **Name** (string)   *(in form `BindingForm`)*
- **Suite name** (string)   *(in form `SuiteForm`)*
- **Schedule name** (string)   *(in form `ScheduleForm`)*
- **Project display name** (string)   *(in form `FrameworkProjectForm`)*
- **Reference name** (string)   *(in form `SecretForm`)*
- **Name** (string)   *(in form `RunnerForm`)*
- **Connection name** (string)   *(in form `RuntimeForm`)*

### `new_password`

- **New password** (password)   *(in form `ChangePasswordForm`)*

### `os_arch`

- **OS / architecture** (string)   *(in form `RunnerForm`)*

### `overlap_policy`

- **Overlap** (select) — allowed values: `allow`, `skip` ; default `allow`   *(in form `ScheduleForm`)*

### `passphrase`

- **Backup passphrase** (password) . Min 12 characters — encrypts the archive; unrecoverable if lost.   *(in form `BackupCreateForm`)*
- **Backup passphrase** (password)   *(in form `RestoreStageForm`)*
- **Backup passphrase** (password)   *(in form `RestoreApplyForm`)*

### `password`

- **Password** (password)   *(in form `LoginForm`)*
- **Your password (re-authentication)** (password)   *(in form `BackupCreateForm`)*

### `postman_collection`

- **Collection** (string)   *(in form `ScheduleForm`)*

### `postman_environment`

- **Environment** (string)   *(in form `ScheduleForm`)*

### `postman_folder`

- **Folder** (string)   *(in form `ScheduleForm`)*

### `postman_iterations`

- **Iteration count** (integer)   *(in form `ScheduleForm`)*

### `private_key`

- **Matching private key (PEM)** (file)   *(in form `ImportCertForm`)*

### `prj_path`

- **.prj path** (string)   *(in form `BindingForm`)*

### `project_root`

- **Project root (relative to binding scope, '.' allowed)** (string)   *(in form `FrameworkProjectForm`)*

### `pytest_keyword`

- **Keyword expression (-k)** (string)   *(in form `ScheduleForm`)*

### `pytest_markers`

- **Marker expression (-m)** (string)   *(in form `ScheduleForm`)*

### `ref`

- **Ref (branch/tag)** (string)   *(in form `BindingForm`)*

### `remote_webdriver_type`

- **WebDriver driver type** (string)   *(in form `ScheduleForm`)*

### `remote_webdriver_url`

- **Remote WebDriver URL** (string)   *(in form `ScheduleForm`)*

### `report_writable`

- **Report write-back (publish execution reports to this repository)** (boolean) ; default `False`   *(in form `BindingForm`)*

### `robot_exclude`

- **Exclude tags** (string)   *(in form `ScheduleForm`)*

### `robot_include`

- **Include tags** (string)   *(in form `ScheduleForm`)*

### `robot_test`

- **Test name** (string)   *(in form `ScheduleForm`)*

### `role`

- **Role** (radio) — allowed values: `admin`, `test_manager`, `tester`, `po` ; default `tester`   *(in form `UserForm`)*

### `run_at`

- **First run (UTC, YYYY-MM-DD HH:MM)** (string)   *(in form `ScheduleForm`)*

### `runner_id`

- **Runner** (select)   *(in form `ScheduleForm`)*
- **Worker** (string)   *(in form `RuntimeForm`)*

### `runtime_id`

- **KRE installation** (select)   *(in form `ScheduleForm`)*

### `san_hosts`

- **Hostnames/IPs to include as SANs** (selectmultiple)   *(in form `GenerateCertForm`)*

### `ssh_credential_ref`

- **SSH credential (existing secret)** (string)   *(in form `RunnerForm`)*

### `ssh_host`

- **SSH host** (string)   *(in form `RunnerForm`)*

### `ssh_key`

- **New SSH private key** (textarea) . PEM private key — stored encrypted under a generated reference; never shown again.   *(in form `RunnerForm`)*

### `ssh_port`

- **SSH port** (integer)   *(in form `RunnerForm`)*

### `ssh_username`

- **SSH username** (string)   *(in form `RunnerForm`)*

### `ssh_workdir`

- **Remote working directory** (string)   *(in form `RunnerForm`)*

### `staged_id`

- *(no visible label)* (string)   *(in form `RestoreApplyForm`)*

### `stepdef_roots`

- **Step-definition/binding roots — BDD only (one per line)** (textarea)   *(in form `FrameworkProjectForm`)*

### `subdirectory`

- **Subdirectory** (string)   *(in form `BindingForm`)*

### `support_roots`

- **Resource/fixture/support roots (informational)** (textarea)   *(in form `FrameworkProjectForm`)*

### `target_id`

- **Runs** (select)   *(in form `ScheduleForm`)*

### `target_type`

- **Target** (select) — allowed values: `suite`   *(in form `ScheduleForm`)*
- **Target type** (radio) — allowed values: `local`, `buildbot-worker`, `ssh` ; default `local`   *(in form `RunnerForm`)*

### `temporary_password`

- **Temporary password** (password)   *(in form `UserForm`)*
- **New temporary password** (password)   *(in form `ResetForm`)*

### `test_roots`

- **Test roots (one per line; '.' = scope root)** (textarea)   *(in form `FrameworkProjectForm`)*

### `timeout_seconds`

- **Timeout (seconds)** (integer) ; default `3600`   *(in form `ScheduleForm`)*

### `timezone`

- **Display time zone** (string) . IANA zone name — the shown offset varies by date.   *(in form `AccountForm`)*
- **Display time zone** (string) ; default `UTC` . IANA zone name — the shown offset varies by date.   *(in form `UserForm`)*
- **Display time zone** (string) . IANA zone name — the shown offset varies by date.   *(in form `UserTimezoneForm`)*

### `url`

- **Repository URL or path** (string)   *(in form `BindingForm`)*

### `username`

- **Username** (string)   *(in form `LoginForm`)*
- **Username** (string)   *(in form `UserForm`)*

### `value`

- **Credential value** (password) . Git (HTTPS only): user:token — e.g. git:ghp_… — split at the first colon; a bare token is used as the username (PAT convention). SSH remotes use the host ssh agent or the worker-side key path — never a stored key. KRE: a sensitive value used by the invocation (license key or project token) that must be redacted from logs/artifacts. License kind: the exact contents of a genuine Katalon-issued .lic offline license file (machine-bound to the target's execution account).   *(in form `SecretForm`)*

### `website`

- **Website** (string)   *(in form `LicenceActivationForm`)*

### `workdir`

- **Working directory (default: project root)** (string)   *(in form `FrameworkProjectForm`)*

### `workspace_root`

- **Workspace root** (string)   *(in form `RunnerForm`)*
- **Workspace root** (string)   *(in form `RuntimeForm`)*

---

## Appendix B. Page reference — controls page by page

This appendix walks the important pages control by control. It
complements Appendix A (fields alphabetically) — here the order is
the page you are looking at.

### B.1 The project page

The project page is the centre of daily work. It is organized in
tabs; the `ptabs` and `subtab` values you see in form submissions are
the internal names of the tab you are on — they only ensure that
saving a form returns you to the same tab.

**Projects list.** The Projects page shows every project you can see,
with a search box (`q`) filtering by name. Choose **+ Project** to
create one: the only required field is the name.

**Test suites tab.** **+ Test Suite** creates an application-defined
suite; **+ Test Collection** groups suites into a collection that
runs as one unit. The ▸ expanders open each suite's member list
inline.

**Repository tab — creating a binding.** **Create binding** saves a
new repository binding. Fields: the git URL, the branch/ref, the
subdirectory inside the repo (if your tests live in a subfolder),
the credentials reference for private repositories, and the
`auth_mode` selector — how the binding authenticates:

| `auth_mode` value | When to use it — example |
|---|---|
| Account key (Shared Key) | Use this for Azure DevOps/shared-key style access, where the account key itself is the secret. |
| SAS token | Use this when the repository service gives you a token-in-URL or shared-access-signature token. |
| Other (Manual) | Use this for SSH keys, username/password, or anonymous access — the common choice for ordinary Git hosting. |

*Common mistake:* picking SAS token when the URL already embeds the
credentials — the server rejects double authentication. When in
doubt, use Other (Manual) with a credential reference.

**Schedules tab — the target kind.** `target_kind` decides what the
schedule runs:

Each choice, in plain words, with an example.

| Value | Available for | What it runs, in plain words | Example |
|---|---|---|---|
| Test suite | all frameworks | exactly one suite — either one you built in the app or one from the repository | "nightly regression" every day at 2am |
| Test suite collection | Katalon only | several suites bundled as one single run — one timeout covers everything, and it counts as one run for overlap | a Katalon collection of smoke + login suites |
| Selection from discovery | all non-Katalon frameworks | the tests you ticked in the discovered inventory | the three API collections you selected |
| Plan | all frameworks | the plan's entries one after another, in order | "release candidate" plan: first smoke, then full regression |

The picker filters itself by framework — Katalon-only choices never
appear for other frameworks, and the server re-validates on save.

**Storage tab — destinations.** A storage destination says where run
artifacts go. **Save destination** adds or updates one. The provider
selector offers:

| Provider | What it is, in plain words | Example |
|---|---|---|
| Amazon S3 | Amazon bucket storage. You supply the bucket, region, and credentials. | artifacts go to `s3://example-artifacts/project-a` |
| Microsoft Azure Blob Storage | Azure container storage. You use an account key or SAS token. | artifacts go to the `test-results` container |
| Google Cloud Storage | Google bucket storage. You use service-account credentials. | artifacts go to `gs://example-test-artifacts` |
| local | the built-in evidence store on the server — the default. | files stay under the instance evidence directory |

Provider-specific fields: `bucket` (the container/bucket name),
`region` (the cloud region), `endpoint_url` (for S3-compatible
services like MinIO), and the credential reference. Removing a
destination that still has stored artifacts **retires** it instead —
the configuration is kept for retrieval but no new writes go there.
New destinations apply to new executions only; historical artifacts
stay where they were written.

*Common mistake:* pointing at a bucket the credentials cannot write —
the first run then ends INCOMPLETE at upload time. Test with one
small run before scheduling bulk executions.

**Capture policy.** **Save capture policy** records which artifact
kinds are collected (reports, logs, screenshots, bodies) — see the
capture_bodies setting in §3.4 for the redaction trade-off.

**Retention policy.** **Save retention policy** sets how long
executions and artifacts are kept for this project, overriding the
system default. **Preview cleanup** shows what a cleanup would
delete — nothing is removed. **Run cleanup now** executes the
cleanup immediately. *Common mistake:* running cleanup without a
preview — always preview first; deletion is permanent.

### B.2 The framework project page

Shows one framework project (§3.2): its settings, discovery status,
inventory, and the **Rediscover** action. The inventory table rows
are the discovered items with their selectability, granularity and
provenance (§4.4). The settings form fields are the
framework-specific keys of §3.4.

### B.3 The discovered-item page

One inventory item in detail: its durable identity (binding + kind +
path), the revision it was discovered at, its staleness state, the
framework project it belongs to, and — when selectable — the Run
action pre-targeting it. Items carry badges for repository-defined
(refreshed on sync) versus app-defined entries.

### B.4 The executions list and the execution page

The **Executions** page lists runs newest-first, filterable by
project, state and outcome (`q` searches text). Rows show state,
outcome, target, revision, start time and duration.

The **execution page** is the run's evidence record: immutable
snapshot of everything the run used (revision, config, runtime),
the step list with live output as steps complete, the outcome, and
the artifacts. **Cancel** appears while the run is cancellable.
Artifacts download individually or as a bundle. An execution cannot
be edited — history is immutable by design; retention cleanup is
the only removal path.

### B.5 Authoring — editing native definitions

The author editor edits suite definitions with the `authoring_writable`
binding capability. Every save versions the definition — you can
always see who changed what and when, and diff against earlier
versions. When the binding is not authoring-writable the editor is
read-only and says so.

### B.6 Admin — infrastructure page

The infrastructure page is the runtime/fleet overview: every
registered runtime and worker with its kind, readiness verdicts per
framework, last probe time, and probe actions. This is where you
read the probe output when a runtime is not ready — the exact
toolchain failure is shown (missing executable, wrong version,
licensing verdict).

### B.7 Admin — integrations page

CI integration tokens: create, list, revoke. Each token shows its
expiry state — `never`, the days remaining (warning at ≤14 days),
or `expired`. Expired tokens are denied exactly like revoked ones
and the denial is audited. Default expiry at creation is 90 days,
adjustable 1–3650, with an explicit never-expires opt-out.

### B.8 The suite page

One suite in detail: its members, versions, run history, and the
run/schedule actions. Editing members versions the suite — schedules
and plans referencing it re-validate on save.

### B.9 The discovered-item page — run controls

Beyond the identity data (§B.3), the discovered-item page carries
run-shaping controls when the item is executable:

- **Browser selection** for browser frameworks — `chrome (Cypress)`,
  `edge (Cypress)`, `electron (Cypress)` for Cypress items;
  `webkit (Playwright)` and the other Playwright browsers for
  Playwright items. Default is the framework's own default browser.
- **Partitioning** — splitting a large selection across parallel
  units. `shard_index` / `shard_total` address one shard of a
  Playwright run (sharding is Playwright-only — other frameworks
  partition via unit runs); `unit_count` sets how many units the
  run fans out into. **Preview partition** shows exactly which items
  land in which unit before anything runs — always preview first.
  **Queue partition run** starts the units: placeable units start
  immediately, the rest queue. `queue_timeout_seconds` bounds how
  long queued units wait before the run gives up on them.
  `force sequential` disables parallelism entirely — use it for
  tests that share stateful external resources.
- **Filters** — `spec_pattern` (Cypress/Playwright spec filter),
  `exclude_pattern` (items to leave out). Both are framework-native
  patterns, not shell globs.

### B.10 Katalon execution settings (authoring)

Katalon suites carry execution settings, edited in the authoring
editor or the suite page. They map directly onto KRE command-line
behaviour:

Each Katalon setting, in plain words, with an example value.

| Setting | What it does, in plain words | Example value |
|---|---|---|
| `setting_executionMode` | how the engine runs — passed straight through to Katalon | `EXECUTION_MODE` |
| `setting_rerunFailedTestCasesOnly` | when on, only the tests that failed last time run again | ticked after fixing a broken test |
| `setting_isRerun` / `setting_numberOfRerun` / `setting_rerunImmediately` | the retry behaviour: whether failed runs repeat, how many times, and whether at once | rerun 2 times, immediately |
| `setting_maxConcurrentInstances` / `setting_delayBetweenInstances` | how many Katalon copies run side by side, and the pause between their starts | `2` copies, `30` seconds apart |
| `setting_pageLoadTimeout` | how long a page may take to load before it counts as stuck | `60` seconds |
| `setting_tag` | only run the test cases carrying this tag | `smoke` runs just the smoke tests |
| `setting_description` | a note for your team, stored with the settings | `nightly regression, full retry` |

The editor workflow: **Save draft** stores work-in-progress without
publishing; **Publish to branch** commits the definition to the
repository branch (versioned, auditable); **Abandon draft** discards
unpublished changes — with a confirmation, because it cannot be
undone. `review_sig` carries the reviewer's acknowledgement on
reviewed publishes.

### B.11 Admin — infrastructure runtime fields

Editing a runtime exposes:

Each field of the runtime form, in plain words, with an example you
could type.

| Field | What it is, in plain words | Example value |
|---|---|---|
| `exec_location` | the folder on the target machine where runs unpack and execute | `/opt/to-exec` — must exist and be writable by the worker |
| `max_procs` | how many test processes may run at the same time on this runtime | `4` on a small machine, `16` on a big one |
| `project_ids` | which projects may use this runtime; empty means every project | leave empty normally; fill in to reserve a runner for one project |
| `license_refs` | the names of stored credentials for licensed engines — names only, never the secret values | `katalon-api-key` |
| `licensing_mode` | how the licensed engine proves itself: `online` uses an API key, `offline` uses a machine-bound licence file, `private` uses your own licence server | `online — API-key credential` |
| `license_org_id` | the numeric Katalon organization ID for an organization-assigned online/private KRE licence — not a secret | `1124150` |
| `license_server_url` | the address of your private licence server — only in private mode | `https://licenses.example.com` |
| framework checkboxes | which test frameworks this runtime offers | tick `Bruno (bru CLI)` — a framework left unticked never runs here |

### B.12 Executions list — bulk controls and filters

The list filters: `project_id`, `suite_id`, `schedule_id` narrow by
scope; `from_date` / `to_date` bound the time range; `(unset)` in a
filter means no constraint. Select rows with the checkboxes and use
**Cancel 0 selected** (the count updates live) to bulk-cancel —
cancellable rows cancel, others are skipped with a per-row note.
`ex_ids` carries the selected ids internally.

### B.13 The execution page — actions

Each button on the execution page, in plain words, with an example of
when you would press it.

| Action | What it does, in plain words | When you would use it — example |
|---|---|---|
| **Cancel execution** | asks the run to stop; once canceled, the decision stands even if you retry later | you started the wrong suite by mistake |
| **Retry (new attempt)** | starts the exact same run again — same tests, same settings | the first attempt hit a network glitch |
| **Publish / retry** | sends the results to reporting again after the pipeline problem is fixed | the report store was down and is back |
| **Refresh report collection** | collects the artifacts again when they could not be gathered the first time | the artifact store was temporarily unreachable |
| **Resolve UNKNOWN** | tells the server you have checked the run yourself and it is really finished — it does NOT stop any process | after a server restart, when you verified on the worker that the run completed |
| `confirm_stopped` | the words you must type to confirm a destructive resolution — a small barrier against accidents | typing it confirms you really mean it |
| `retry store` | tries the artifact upload again | the upload failed the first time |

### B.14 Admin — integrations

**Create token** issues a CI API token: scopes are `read — poll
status/results` or `run — also trigger/cancel/retry`, optionally
restricted to `project_ids`. `expires_days` sets the lifetime
(default 90, range 1–3650); `never_expires` is the explicit opt-out
and is visibly marked in the list. **Create webhook** registers an
outbound event webhook; **Save integration settings** stores the
integration-wide configuration. Webhook event names are execution states; add
the explicit `alarm` token when the receiver should also receive installation
system-alarm posts. Alarm posts are installation-level and are not filtered by
the endpoint's project scope. `submit_token` fields accept an existing token
for verification.

### B.15 Dates and the report range selectors

`start_date` / `end_date` (or `from_date` / `to_date`) bound report
and list ranges — ISO dates, inclusive of the start day, exclusive
of the end day. *Common mistake:* expecting the end date itself to
be included — add one day when you need it.

### B.16 Storage destination advanced fields

`account_url` (Azure account endpoint), `path_style` (S3 path-style
addressing for MinIO and compatible services — virtual-host style is
the default), `ca_bundle` (custom CA certificate bundle path for
self-signed storage endpoints), `artifact_days` / `metadata_days`
(per-destination retention overrides). **Create and configure** on
the binding wizard performs creation and opens configuration in one
step. The `Appium` option appears in framework selectors for Katalon
mobile executions. `&times;` is the close control on modal dialogs —
it discards nothing by itself; unsaved forms warn before closing.

### B.17 Your account page

The account page (your name in the navigation) holds your
preferences: display timezone, theme, and password change.
**Use detected** fills the timezone from your browser; **Save
preferences** stores them. Timezone affects every timestamp you see: for
a non-UTC display zone, instants are shown as your local time with its
numeric offset and zone name, followed once by the same instant in UTC. In
a fixed UTC-equivalent zone the two representations would be identical, so
the timestamp is shown once instead of duplicated. The stored data is
always UTC and the display zone is yours alone.

### B.18 Project access panel (admin)

Admins manage per-project user access from the project access panel:
`user_ids` carries the selected users (multi-select — **Select all**
picks everyone), **Save access** applies the selection. Access is
additive to role rights: a tester sees only projects granted here or
owned by their team.

### B.19 Project analytics

The analytics tab charts pass rates and durations over time.
`source_ref` filters the series to one branch/ref; `(unavailable)`
appears for series whose source no longer exists — the data is kept,
the label is honest about the reference being gone.

### B.20 Framework project actions

Three actions shape the framework project's lifecycle:
**Preview discovery** runs static discovery without saving — use it
to check a project-root or settings change before committing to it.
**Apply changes** saves the settings; **Run discovery (validate)**
re-runs discovery and validates the inventory in one step. Neither
action ever executes repository code — preview and rediscovery are
the parse-only static path (§4.2).

### B.21 Importing historical results

**Preview import** on the import page parses the result directory
(`result_dir` — the path on the server holding the framework's result
files) and shows exactly what would be imported: suites, cases,
outcomes — before anything is written. Import creates historical
executions marked as imports; they never count as live runs.

### B.22 Release detail

A release groups executions for a milestone. `item_id` selects the
suite or selection to add; **Run all in scope** starts every in-scope
item — each as its own execution, all recorded against the release.

### B.23 Admin — network configuration

The network page controls how the portal is reached:
**Save address** sets the bind address/hostnames; **Save ports** the
listening ports; **Generate local certificate** creates a self-signed
certificate for evaluation use; **Validate & import** checks and
imports a real certificate chain (the validation catches chain and
key mismatches before anything is applied); **Apply network
configuration** activates the staged changes with a service reload;
**Roll back to last known good** restores the previous working
configuration when a change locks you out — the previous config is
always kept for exactly this case.

*Common mistake:* applying a certificate whose key doesn't match —
the service then refuses to start. Validate first; the validator
catches this before any downtime.

### B.24 The hidden `csrf_token` field

Every form in the application carries a hidden `csrf_token` field.
You never see or fill it — it is the cross-site request forgery
protection: the server refuses any form submission without a valid
token, so a malicious page cannot submit forms in your name. It is
documented here once rather than per form. If you ever see
"The CSRF token is missing or invalid", simply reload the page and
submit again — tokens rotate with sessions.

### B.25 Password change and licence activation

**Change password** (account page) requires your current password and
the new one twice. Passwords must be at least 12 characters. After a
change, other sessions are invalidated — sign in again on your other
devices. **Activate licence** (the licence page, shown when the
installation is unlicensed) accepts the licence file or key text and
activates it immediately; the page shows the licence state and
expiry afterwards.

### B.26 Native collection — the collect page

The collect page (`fp_collect`) is where an administrator starts a
native collection for a framework project (§4.2). **Queue native
collection** submits it — remember: admin-only, explicit, never
automatic. For Postman, Bruno and Katalon the action refuses with a
message pointing at static discovery, because static is authoritative
for them. For Jest, collection prepares dependencies first under the
controls of §4.5.

The run controls on discovered items include `release_id` (record the
run against a release) and `parallel_mode` (how parallel units of
this item behave — inherited from the partition preview).

### B.27 Partition preview

The partition preview page shows exactly which items land in which
unit before anything runs — count per unit, the unit keys, and any
items that could not be placed. **Queue this partition run** starts
the execution: placeable units start immediately, the rest queue
(§B.9). Nothing here executes tests — it is a dry-run view plus the
commit action.

### B.28 Import preview and summary

The import preview shows what an import would create before it
writes anything (§B.21). `force_new` controls duplicate handling:
off — duplicates are recognized and skipped; on — every import
creates new records even when the same results were imported before.
*Common mistake:* re-importing with force_new on and wondering about
duplicates — leave it off unless you deliberately want a separate
copy. The import summary after the run lists created and skipped
records per suite.

### B.29 List sorting

Sortable lists (projects, executions) carry a `sort` selector —
`name A–Z` sorts alphabetically, `latest activity` sorts by the most
recent change or run. Sorting never filters — it only reorders what
you already see.

### B.30 Suite repository sync and retries

**Sync to repository** writes the suite definition back to the
repository (authoring-writable bindings only — §B.5). `kre_retry`
controls Katalon retry behaviour at the suite level (the rerun
settings of §B.10). `source_item` on run forms carries the discovered
item the run targets — it is pre-filled when you start from an
inventory row and you normally never touch it.

**Resolve UNKNOWN (administrative — does NOT stop a process)** — the
full label matters: resolving an UNKNOWN outcome only corrects the
record; it never kills anything on the target. Verify first (§B.13).
