# Arktos Cryosphere 2.9.0 — User Manual

Applies to **Arktos Cryosphere 2.9.0** — the Arktos Drumlin
test-management workspace, cross-project copy, rich execution/reporting
workflows, plus collections, SSO sign-in support, and the
framework/discovery workflows introduced in earlier releases.

> Screenshots for new 2.8.0 workflows were captured on the verified final
> 2.8.0 Linux installation. Older frames are retained only where the visible
> workflow is unchanged; provenance is recorded in the Screenshot Index.

All screenshots were captured from a real Linux install of the
package or a seeded documentation instance of the same codebase —
always with safe demonstration data (see the Screenshot Index for
each frame's provenance). Application
screens show the **user's point of view** — captured as a
non-administrator account (Test Manager), so the navigation and
controls are exactly what a regular user sees; administrator-only
pages appear only where the text describes administrator setup and
are labelled as such. Where a fixture stood in for licensed
software, that is stated on the screenshot caption and in the text.

---

## Contents

- [1. Introduction](#1-introduction)
- [2. Projects and repositories](#2-projects-and-repositories)
- [3. Frameworks and framework projects](#3-frameworks-and-framework-projects)
- [4. Discovery and inventory](#4-discovery-and-inventory)
- [5. Running tests](#5-running-tests)
- [6. Step by step — suites, releases, and plans](#6-step-by-step-suites-releases-and-plans)
- [7. Connecting runtimes and running tests](#7-connecting-runtimes-and-running-tests)
- [8. Historical-result import](#8-historical-result-import)
- [9. Reports and evidence](#9-reports-and-evidence)
- [10. Fixture-vs-licensed statement for these screenshots](#10-fixture-vs-licensed-statement-for-these-screenshots)
- [11. Your first run — step by step](#11-your-first-run-step-by-step)
- [12. Troubleshooting](#12-troubleshooting)
- [13. Frequently asked questions](#13-frequently-asked-questions)
- [14. Glossary](#14-glossary)
- [15. Unified Test tab and product collections](#15-unified-test-tab-and-product-collections-280)
- [16. Reports, sharing, schedules, and exports](#16-reports-sharing-schedules-and-exports-280)
- [17. Signing in with SSO](#17-signing-in-with-sso-when-configured)
- [18. Pushing test results from CI systems](#18-pushing-test-results-from-ci-systems-280)
- [19. Arktos Drumlin workspace](#19-arktos-drumlin-workspace-290)

## 1. Introduction

### 1.1 What Arktos Cryosphere does

Arktos Cryosphere is a self-hosted portal that schedules, dispatches,
and records automated test runs for Katalon Studio projects:

- It checks out a bound Git repository, discovers test cases, test
  suites, and test-suite collections, and launches them through
  **Katalon Runtime Engine (KRE)**.
- Execution is delegated through **Buildbot** to registered
  **execution targets**, so tests run next to the KRE
  installation that owns them.
- Results — JUnit outcomes, logs, screenshots, and native Katalon
  reports — are collected back and stored as **evidence** attached to
  a durable **execution** record.
- **reportingLabs** generates a browsable HTML report per execution
  from the stored results.
- Katalon results that were produced elsewhere (an older CI job, a
  teammate's machine, an archive) can be **imported** into history
  with full provenance instead of re-run.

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
  worker checks out the bound revision, runs KRE, and returns
  results and evidence. Use this to *run* tests.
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

**Projects → New project.** Give it a name and optional description.
The project page then offers a **Git binding**: the repository that
contains the Katalon project.

### 2.2 Configuring a repository binding

On the project page, add a binding with:

- **Name** — a label for this binding (a project can have several,
  e.g. a sources repo and a results repo).
- **URL** — a remote Git URL (`https://…`, `git@…`) or a local path.
- **Ref** — branch, tag, or other ref the binding tracks
  (e.g. `master`).
- **Subdirectory** — optional path inside the repo that is the Katalon
  project root, if the repo holds more than the project.
- **Credentials** — for private repositories, reference a credential
  stored under **Administration → Settings → Credentials** (`git` kind: an HTTPS token or
  SSH private key). Stored values are write-only — they are never
  shown back, logged, or exported.
- **Report write-back** — off by default; an admin can explicitly
  opt a binding in to push generated `TestOrchestrator/Reports/`
  output back to a named branch. Read access is not publish
  permission — nothing is pushed unless this is enabled.

After saving, **sync** the binding. Sync clones/fetches into an
internal worktree and resolves the revision to an exact commit SHA —
every execution records that SHA, so runs are reproducible.

![Project detail with binding and inventory](Screenshot-Doc/user/project-detail.png)

### 2.3 Discovery: what sync finds

After a successful sync the binding is scanned for a Katalon
project: exactly one `*.prj` file, `Test Cases/*.tc`,
`Test Suites/*.ts` (split into **suites** and **collections** by their
XML root element — not by file name), and `Profiles/*`. The
inventory is replaced atomically per resolved SHA: a failed sync
keeps the last good inventory marked stale rather than emptying it.

Typical diagnostics:

| What you see | Why it happened | What you do — example |
|---|---|---|
| `no Katalon .prj file found under the bound path` | The binding does not point at a Katalon project folder. | Change the subdirectory. Example: use `tests/katalon` if the `.prj` file is there. |
| `multiple .prj files` | The binding can see more than one Katalon project, so it does not know which one you mean. | Narrow the subdirectory to one project, for example `tests/katalon/regression`. |
| `symlink escape skipped` | A link inside the repository pointed outside the checkout. Arktos Cryosphere ignored it for safety. | Put the real file inside the repository instead of linking outside it. |
| `bound worktree/subdirectory missing` | The repository was never synced, or the local worktree was cleaned. | Press **Sync** again, then check that the subdirectory still exists. |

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

*New in 2.7.0.*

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

1. Open your project from the Projects list.
2. Open the **Frameworks** section and choose **Add framework project**.
3. Pick the framework in the **Framework** dropdown. The dropdown
   lists the twelve choices from the table in §3.1.
4. Fill in **Project root** if the tests live in a subfolder.
   *Worked example:* your repository layout is `api/` for Postman
   collections and `tests/` for pytest — create two framework
   projects, one with project root `api`, one with `tests`.
   *Common mistake:* entering an absolute path like `/home/me/repo/api`.
   The project root is always relative to the repository, never an
   absolute path on your computer or on the runner. A root that tries
   to escape the repository checkout is refused with an error.
5. Save. Arktos Cryosphere runs **static discovery** immediately (see
   chapter 4) and shows what it found.

**Expected result:** the framework project appears in the Frameworks
section with its discovery status and item count.

**What if it doesn't work:** if discovery reports zero items, check
the project root first — most often the tests are in a different
folder than the one configured. Chapter 4 explains the discovery
statuses and their meanings.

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

*New in 2.7.0.*

### 4.1 What discovery is

**Discovery** is how Arktos Cryosphere learns which tests exist in
your repository. The result of discovery is the **inventory** — the
list of individual tests you can select, run and schedule.

Discovery happens automatically when you create a framework project
or sync the repository, and you can re-run it any time with the
**Rediscover** action on the framework project.

### 4.2 The two kinds of discovery

**Static discovery** is the default and runs automatically.
Arktos Cryosphere reads the test files and parses their structure —
for example the JSON of a Postman collection or the names in a
pytest module. Static discovery:

- never executes any of your repository's code,
- never installs dependencies,
- never sends API requests,
- runs inside the application, bounded in time and memory.

Scripts inside your tests (Postman pre-request scripts, Bruno
scripts, jest setup files) are *repository code*. Static discovery
flags their presence but never runs them.

**Native collection** is the alternative: the framework's own tool
(`pytest --collect-only`, `jest --listTests`, …) lists the tests on
an isolated runner. Native collection:

- runs only when you explicitly ask for it — never automatically,
  never from a schedule,
- may execute repository code, because the framework tool itself
  loads your test modules,
- for Jest, installs dependencies first — see the security note in
  §4.5.

Use static discovery unless you have a reason: some frameworks only
reveal their real test list by executing (dynamic pytest fixtures,
jest projects with generated tests). For Postman, Bruno and Katalon
static discovery is authoritative — native collection is refused
for these frameworks with a message telling you to use static
discovery, because their structure is fully visible without
executing anything.

### 4.3 Discovery statuses

Each framework project shows one of these statuses:

| Status | What it means, in plain words | Example of what you see | What to do |
|---|---|---|---|
| `ok` | the scan finished and your tests are listed | "12 tests found" in the inventory | nothing — you can select and run tests |
| `checking` | the scan is running right now | a spinner on the framework project | wait a minute and refresh |
| `draft` | the project was saved but not scanned yet | you just created the project | saving triggers a scan automatically; use Rediscover if needed |
| `failed` | the scan itself went wrong (not your tests — the scan) | an error like "repository unreachable" | read the error on the framework project page, fix the cause, then Rediscover |
| `not-checked` | no scan has run yet | a freshly imported project | use Rediscover |

A refused native collection (§4.2) is not a failure — it never
changes the discovery status.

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

A run needs four things in place:

1. a **framework project** with discovery status `ok` (chapter 3–4),
2. a **runtime** — the machine the tests execute on — that is
   execution-ready for your framework (§5.2),
3. a **selection** — which tests to run (§5.3),
4. optionally a **release** to record the result against.

### 5.2 Runtimes and readiness

A **runtime** is a registered execution environment — a worker
machine with the test tools installed. Each runtime shows a readiness
verdict per framework:

| Verdict | What it means, in plain words | Example of what you see |
|---|---|---|
| `ready-execution` | this machine proved it can really run this kind of test — a small proof test ran successfully | a green runtime you can pick for runs |
| `ready-discovery` | the machine can list your tests but has not yet proven it can run them in your project | a freshly added runtime before its first real run |
| `not-checked` | the machine has not been tested yet | you just registered the runtime |
| failed probe | the check ran and failed — the details are on the runtime page | "newman not found" in the probe output |

The readiness probe checks the toolchain only (is `newman` installed?
which version?). Execution readiness additionally needs one real
execution in the project — the first run of a framework in a project
stamps that evidence automatically. This is deliberate: a clean
machine proves nothing about your actual project's needs until it has
run them once.

### 5.3 Selecting what to run — step by step

1. Open the project and choose **Run**.
2. Pick the **framework project**.
3. Pick the **runtime** — only runtimes appear that are ready for
   this framework.
4. Select items from the inventory. You can select:
   - the whole framework project,
   - folders or files, where the framework supports it,
   - individual tests, where the framework supports it (§4.4 —
     granularity is framework-dependent and the UI only offers what
     the runner can really select).
5. Fill in the framework-specific run fields (§5.4).
6. Choose **Run now** or save as a schedule (chapter 7).

**Expected result:** the execution appears in the Executions list,
starting in state `queued`, then `running`, then a terminal state.

**What if it doesn't work:** if the framework project or runtime you
expect is missing from the dropdowns, the cause is almost always
readiness or discovery status — check both first.

### 5.4 Framework-specific run fields

The run form shows extra fields depending on the framework. Switching
the framework never carries hidden values from another framework —
foreign fields are rejected by name.

**Jest**

| Field | What it does, in plain words | Example |
|---|---|---|
| Test path pattern | chooses test files by a Jest regex | `src/.*\.spec\.ts` runs TypeScript spec files under `src` |
| Test name pattern | chooses tests by their full Jest names (`-t`) | `login` runs tests whose names contain “login” |

**Postman/Newman**

| Field | What it does, in plain words | Example |
|---|---|---|
| Collection | chooses which Postman collection runs | `smoke` |
| Environment | supplies values for `{{variables}}` | `postman/local.postman_environment.json` |
| Folder | runs one folder only; the folder name must be unique in the collection | `auth` |
| Iterations | repeats the whole collection | `3` means three passes |

**Bruno**

| Field | What it does, in plain words | Example |
|---|---|---|
| Collection folder | chooses a folder inside the Bruno collection | `api/auth` |
| Environment | chooses an environment defined in `environments/` | `local` |
| Tags | includes or excludes requests by tag | `smoke` |

*Common mistake (both API frameworks):* variable placeholders like
`{{host}}` stay literal when no environment is configured — every
request fails within milliseconds. If all requests fail instantly,
the environment is missing or misnamed.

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

## 6. Step by step — suites, releases, and plans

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

1. Open the project → **Suites** → **New suite**.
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

**Run:** from the suite page, **Run** opens the execution form —
see §4.2 for every field. Submission re-checks that the pipeline is
actually operational (a registered worker + KRE installation must
exist *now*, not only at setup time); if something is missing the
portal names it and sends you to setup instead of queuing a doomed
run.

### 6.2 Create and manage a release

A release tracks a fixed scope of repository items (suites and
collections) toward a target, with its own run and roll-up status.

**Create:**

1. Open the project → **Releases** → **New release**.
2. Fields:
   - **Name** — required.
   - **Description** — optional.
   - **Start date** / **Target end date** — ISO `YYYY-MM-DD`;
     the end date must be on or after the start date or the portal
     rejects it.
3. The release page opens. It has three parts: the **scope table**,
   the **run history** linked to the release, and **add-to-scope**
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
   form's configuration — execution profile, browser, runner, KRE
   installation (§4.2). Every queued execution is linked to the
   release, which is what the roll-up counts.
2. The portal flashes how many executions were queued; watch them on
   the release page or **Executions**.
3. You can also attach an existing execution retroactively — open the
   execution → **Link release**.

**Roles:** creating, editing, and scope/sync actions need Admin or
Test Manager; running needs any of Admin / Test Manager / Tester.

### 6.3 Create a plan (schedule)

A schedule fires a target automatically — once at a set time or on a
repeating interval. Targets are either a discovered repository item
or a portal suite.

**Create:**

1. Open the project → **Schedules-Executions** → **Create schedule**.
2. Fields:
   - **Schedule name** — required.
   - **Runs** (target) — pick entries via the two-panel selector:
     discovered repository items (`suite · path` /
     `collection · path`) or a portal suite. The selector is fed
     from the same discovered inventory shown in the project's
     **Test** tab tree — an entry you can see in the inventory is
     the same entry the schedule resolves at fire time. Discovery
     candidates the inventory marks **not selectable** are shown
     with that badge and cannot be added: they need native
     collection before they can execute, so the server rejects them
     at creation/edit time instead of failing later when the
     schedule fires. Repository items resolve to their current repo
     path at fire time.
   - **Kind** — `Once` (single run) or `Repeating`.
   - **First run (UTC, `YYYY-MM-DD HH:MM`)** — required for `Once`;
     on `Repeating` a blank means "start now".
   - **Every N minutes** — repeat interval, minimum 5 (default 60).
   - **Execution profile** — free-form profile tag (default
     `default`); becomes part of the run's configuration key.
   - **Browser** — one of the supported KRE browser modes
     (default `Chrome (headless)`).
   - **Remote WebDriver URL / driver type** — only for runs steered
     at an external WebDriver grid.
   - **Timeout (seconds)** — per-run cap, default 3600.
   - **Runner** — `Auto` (any suitable) or a pinned worker.
   - **KRE installation** — `Auto` or a pinned runtime connection.
   - **Overlap** — `Allow overlap` or `Skip if previous run active`
     (a firing is skipped while the previous execution of this
     schedule is still running).
3. Submit — the schedule is created **enabled**.

![New schedule form — target selector, kind, timing, run configuration](Screenshot-Doc/user/schedule-new.png)

**Operate:**

- **Toggle** pauses/resumes it. Re-enabling a schedule that has no
  next run time schedules it to fire immediately.
- **Edit** changes name, timing, run configuration, and repository
  targets — history is preserved; already-created executions are
  untouched.
- **Run now** fires it once on demand (independent of its clock).
- **Delete** removes the schedule only — executions it created stay.

![Schedules list — next run, enabled toggle, run now, edit](Screenshot-Doc/user/schedules.png)

Missed/blocked targets surface the same way as manual runs — check
**Executions** for the fired runs and §4.5 for failure semantics.

---

## 7. Connecting runtimes and running tests

### 7.1 What must exist first

A run needs all of the following — an administrator sets these up
(**Administration → Settings → Workers & runtimes**):

1. **A runner** — an execution-target destination. `remote` runners
   are Buildbot workers or agentless SSH targets.
2. **A registered target** — an enabled execution target in
   coordinator, advertising labels such as `kre=<label>` (plus
   automatic `os`/`arch` labels).
3. **A runtime** — the registered executable *on that target*: a
   KRE installation, a Python interpreter carrying Robot Framework
   or pytest (`robot`/`pytest` kinds), or the `npx` binary used to
   launch Playwright/Cypress (`playwright`/`cypress` kinds). The
   runtime carries its workspace root and the runner binding that
   selects the target.

![Infrastructure — execution targets and KRE registration](Screenshot-Doc/admin/infrastructure.png)

> **KRE licences.** Katalon Runtime Engine requires a valid Katalon
> licence or API key *on the execution host*. Arktos Cryosphere
> passes invocation through but cannot supply the licence —
> `kre-exec`/`kre-smoke` verify the binary only as far as launch.
> A run that reaches KRE activation without a licence fails with a
> recorded activation error (see §4.5) — that is an environment
> problem, not a portal defect, and it is never silently turned
> green.
>
> In this documentation environment a **fixture** stood in for KRE
> (a script emitting genuine Katalon-format output), so every screen
> showing a live run is labelled accordingly. Licensed execution was
> not validated here.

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
  log appear under **Artifacts** alongside the normalized cases.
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
logs, traces, screenshots, and videos appear under **Artifacts**
on the run details — including when assertions fail. A missing or
unreadable report is shown as an environment/collection problem,
never as a green run with zero tests.

### 7.3 Monitoring an execution

The execution page shows lifecycle state, outcome, worker, suite,
timestamps, a results table, artifacts, and provenance.

States you will see: `queued` → `dispatched`/`running` → a terminal
state (`completed`, `failed`, `canceled`). A run you cancel sits in
`cancel_requested` until the coordinator confirms termination. A run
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
  to `cancel_requested` while the portal asks the coordinator to stop
  the workflow run; once the coordinator confirms the abort, the
  execution settles in terminal `canceled` and both steps appear in
  the audit trail. A cancel request is honored quickly — the brief
  `cancel_requested` window is the stop propagating, not a stuck
  state. If the coordinator itself was unreachable, the run can land
  in `unknown` instead of `canceled` — treat that as "termination
  unconfirmed" and check the audit trail.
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
Playwright, per-spec JUnit for Cypress) are under **Artifacts**.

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

## 10. Fixture-vs-licensed statement for these screenshots

All screens in this manual were captured on a packaged Linux
installation running the 2.7.0 release codebase. Live-execution
screens used a **fixture** KRE stand-in
emitting genuine Katalon-format output — they demonstrate dispatch,
registration, execution plumbing, result/evidence return, and report
generation, **not licensed KRE execution**. Licensed-KRE execution
requires a valid Katalon licence/API key on the target host and was not
validated in the final acceptance environment. Imported-execution screens show
**real Katalon 11.7.0 output** produced by a licensed run elsewhere.

---

## 11. Your first run — step by step

This chapter takes you from sign-in to reading your first result.
Every step is one action. After each step you see exactly what should
be on the screen, and what to do when it is not.

You need three things before you start — ask your administrator if you
do not have them:

- The **address** of Arktos Cryosphere (it looks like
  `https://tests.example.org`).
- A **username and password**.
- A test repository you can read (a git URL).

Words in *italics* are explained in the Glossary (§14) the first time
they appear.

### 11.1 Sign in

**Step 1.** Open your browser. Type the Arktos Cryosphere address into
the address bar. Press Enter.

![The browser address bar with the Arktos Cryosphere address typed in](shots/um-first-run-01.png)

You should see the sign-in page: a box with two empty lines,
*Username* and *Password*, and a **Sign in** button.

![The sign-in page with the username field, password field and sign-in button numbered](shots/um-first-run-02.png)

*If you do not see this:* if the browser says the site cannot be
reached, check the address with your administrator. If you see a
warning about the address, you may be using the wrong host name — use
exactly the address you were given, not the server's IP number.

**Step 2.** Click the *Username* line. Type your username. Click the
*Password* line. Type your password. Click **Sign in**.

![The sign-in form filled in with an example username](shots/um-first-run-03.png)

You should see the home page with a menu on the left.

*If you do not see this:* if the page says the sign-in failed, check
for typing mistakes — passwords are case-sensitive, so `Pass1` and
`pass1` are different words. If it still fails, ask your administrator
to reset your password.

### 11.2 Create a project

A *project* is a box that holds everything about one test effort: its
repository, its tests, its runs and its results.

**Step 3.** In the left menu, click **Projects**.

![The left menu with the Projects entry highlighted](shots/um-first-run-04.png)

You should see the project list. On a new install it is empty, and the
page says so. That is normal.

![The empty project list with the empty-state message](shots/um-first-run-05.png)

**Step 4.** Click **New project** (top right of the page).



![The New project button and the new-project form](shots/um-first-run-06.png)

**Step 5.** Click the *Name* line. Type a name, for example
`My first project`. Click **Create**.

![The new-project form with the example name filled in](shots/um-first-run-06.png)

You should see the project page. The name you typed is at the top.

> **Common mistake:** pressing Enter instead of clicking **Create**.
> On some pages Enter sends the form early. If nothing happens, click
> the button with the mouse.

### 11.3 Connect your test repository

A *repository binding* tells Arktos Cryosphere where your tests live.
It copies (syncs) the repository so it can find your tests.

**Step 6.** On the project page, find the **Repositories** area.
Click **Add binding**.



![The repository binding area with the binding form](shots/um-first-run-07.png)

**Step 7.** Click the *URL* line. Type the git address of your test
repository, for example `https://git.example.org/team/tests.git`.



![The repository URL field filled with the example address](shots/um-first-run-07.png)

**Step 8.** Click the *Branch* line. Type the branch name, for
example `main`. Click **Save**.

![The binding form with example URL and branch filled in](shots/um-first-run-07.png)

You should see the new binding in the list. Its sync state starts as
*pending* and changes to *synced* when the copy finishes. A small
repository takes a few seconds; a big one can take minutes.

*If you do not see this:* if the state changes to *failed*, click it
to read the message. The most common cause is a typing mistake in the
URL. Fix it and save again.

### 11.4 Add a framework project

A *framework project* tells Arktos Cryosphere which test framework
your tests use (for example Jest or Postman) and where they sit inside
the repository.

**Step 9.** On the project page, find the **Framework projects**
area. Click **Add framework project**.



![The framework picker in the add-framework-project form](shots/um-first-run-08.png)

**Step 10.** Open the *Framework* dropdown. Click your framework's
name — for this walkthrough we use **Jest**.

![The framework dropdown open with Jest highlighted](shots/um-first-run-08.png)

**Step 11.** Click the *Project root* line. Type the folder inside the
repository where the tests live, for example `jest`. If the tests are
at the top level of the repository, leave it empty. Click **Save**.

You should see the framework project in the list with a discovery
status. Wait until the status shows `ok` and the item count is not
zero. *Discovery* means Arktos Cryosphere read your test files and made
a list of what it found.

*If you do not see this:* zero items almost always means the project
root is wrong. Open the repository in your git host, look at the real
folder names, and compare. Folder names are case-sensitive.



![The project-root field in the framework-project form](shots/um-first-run-08.png)

### 11.5 Check the runtime

A *runtime* is the machine that actually runs the tests, with the
tools installed. Your administrator connects runtimes. Before the
first run, look at it once.

**Step 12.** In the left menu, click **Infrastructure**. Click
**Runtimes**.

![The runtime list showing a runtime in the ready-execution state](shots/um-first-run-09.png)

You should see at least one runtime with the state **ready-execution**.
That means: the machine answered its health check (a *probe*), and a
small proof run for your project succeeded.

*If you do not see this:* if the state is **checking**, wait a minute
and reload the page — the probe is still running. If it is **failed**
or **missing-dependency**, show the page to your administrator; the
message on the page says exactly what is missing.

### 11.6 Run one test

**Step 13.** Go back to your project. Click **Run**.



![The run form with runtime and item selection](shots/um-first-run-10.png)

**Step 14.** In the run form: open the framework-project dropdown,
click your framework project. Open the runtime dropdown, click the
ready runtime.



![The runtime dropdown and selected run configuration](shots/um-first-run-10.png)

**Step 15.** In the item list, tick exactly one test — pick the
smallest one. Click **Start run**.

![The run form with one item ticked and the start button](shots/um-first-run-10.png)

You should see the execution page. The state line starts as *queued*,
then *running*.

### 11.7 Read the result

**Step 16.** Wait for the state to change to *completed*. Reload the
page if it does not update by itself.

![The finished execution page showing the PASSED outcome](shots/um-first-run-11.png)

Read the outcome:

- **PASSED** — every test in the run passed. You are done — your
  first run worked.
- **FAILED** — a test failed. This is a test result, not a machine
  problem. Scroll to the results table: the failed line has the test
  name and the error message.
- **INCOMPLETE** — the machine could not finish the run. Read the
  error line on the page, then see §5.6.

**Step 17.** Click **Artifacts**. You should see the report files the
framework wrote — for Jest a `jest.json` and a `manifest.json`, plus
the run logs. Click one to open it.

![The artifacts list for the finished run](shots/um-first-run-12.png)

> **Common mistakes — first run**
>
> - Running before discovery shows items: the run form list is empty.
>   Go back to §11.4 and check the project root.
> - Picking a runtime whose state is not *ready-execution*: the run
>   is refused with a message. That is correct behaviour — wait or fix
>   the runtime first.
> - Reading FAILED as a machine problem: FAILED means the tests ran
>   and a test lost. Only INCOMPLETE is a pipeline problem.

### 11.8 What just happened — in one paragraph

Arktos Cryosphere copied your repository, found your tests in the
folder you named, sent the one test you ticked to the runtime machine,
ran it there with the real framework, collected the report files, and
showed you the outcome. Every next run works the same way — only the
selection gets bigger.

## 11A. Framework walkthrough — Jest

A complete Jest run from a fresh project to reading results, with the
exact values to type. The examples use a repository whose tests live in
a folder called `jest` — the most common layout, and the one that
surprises people.

You need: a finished first run (§11) or an existing project, and a Jest
runtime in the **ready-execution** state (§11.5).

### What is different about Jest

Jest is a *node* framework. The runtime machine runs your tests with a
tool called `npx`. Your repository must contain a file called
`package-lock.json` in the Jest project folder — it is the exact list
of tool versions your project uses. Without it Arktos Cryosphere
**refuses to run**. This is on purpose: it stops the run machine from
downloading unknown code. The refusal message names the missing file
and the folder it looked in.

### Step by step

**Step 1.** Open your project. In **Repositories**, check the binding
state is *synced*. Write down the long identifier next to it — the
*commit sha*. Every result you read later is tied to that exact
version.



![The repository binding list showing sync state](shots/um-first-run-07.png)

**Step 2.** In **Framework projects**, click **Add framework project**.
Type these values:

| Field | Value to type |
|---|---|
| Framework | `jest` |
| Name | `jest-tests` |
| Project root | `jest` |

Click **Save**.

![The framework project form filled in for Jest with the project root set](shots/um-jest-01.png)

**Step 3.** Wait for the discovery status to show `ok`. Click the
framework project. You should see the discovered items — your
`*.test.js` files, one line each.

![The discovered Jest items list with two test files](shots/um-jest-02.png)

*If you see zero items:* open your repository in the browser and check
that inside the `jest` folder there really are files ending in
`.test.js`. If your files end differently, discovery will not find
them — rename or adjust.

**Step 4.** Click **Run**. Fill in the form:

| Field | Value to pick |
|---|---|
| Framework project | `jest-tests` |
| Runtime | your Jest runtime |
| Items | tick one `smoke` or small test file |

Click **Start run**.



![The filled run form for one small test](shots/um-first-run-10.png)

**Step 5.** On the execution page, wait for *completed*. Expected
result for a passing test: outcome **PASSED**, one line in the results
table per test file, artifacts `jest.json` and `manifest.json` under
**Artifacts**.

![The completed Jest execution with PASSED outcome and artifacts](shots/um-jest-03.png)

### Reading a Jest failure

When a test fails, the outcome is **FAILED** and the results table
shows the test name with Jest's own message — for example
`expect(received).toBe(expected)`. Open `jest.json` in the artifacts
for the full detail. FAILED is a test result: fix the test or the
application, not Arktos Cryosphere.

### When the run is INCOMPLETE

INCOMPLETE means the machine did not finish. The error line names the
cause. The three usual ones for Jest:

| Error line says | What it means | What to do |
|---|---|---|
| lockfile missing / required | No `package-lock.json` in the project folder | Add it in the repository (`npm install` writes it), commit, re-sync |
| `no result data` | Jest never wrote its report — usually the project root is wrong or the tools are missing | Check the project root; check the runtime state |
| `bad option: --no-install` in the step log | The runtime executable is `node`, not `npx` | Administrator fixes the runtime executable path — see Admin Manual §10 |

> **Common mistakes — Jest**
>
> - Project root typed with a leading slash (`/jest`) — roots are
>   relative to the repository, never absolute.
> - `package-lock.json` at the repository top while tests are in a
>   subfolder — the lockfile must sit in the same folder as the
>   project's `package.json`.
> - Re-running after editing the repository without re-syncing — runs
>   use the synced copy, not your latest push.

## 11B. Framework walkthrough — Postman

Postman tests live in *collections* — files ending in `.json` exported
from the Postman application. The runtime runs them with a tool called
*newman*.

You need: a project with a synced repository that contains at least one
exported Postman collection, and a Postman runtime in the
**ready-execution** state.

### Step by step

**Step 1.** In **Framework projects**, click **Add framework project**.
Type these values:

| Field | Value to type |
|---|---|
| Framework | `postman` |
| Name | `api-collections` |
| Project root | `postman` (the folder with your collections — empty if they are at the top) |

Click **Save**.



![The add-framework-project form](shots/um-first-run-08.png)

**Step 2.** Wait for discovery status `ok`. Click the framework
project. You should see one line per collection file.

![The discovered Postman collections list](shots/um-postman-01.png)

**Step 3.** Click **Run**. Pick the framework project and the Postman
runtime, tick one collection, click **Start run**.



![The run form with a collection selected](shots/um-first-run-10.png)

**Step 4.** Wait for *completed*. Expected for a passing collection:
outcome **PASSED**; artifacts include `postman.json` (newman's own
report), `junit/newman.xml` and `manifest.json`.

![The completed Postman execution with artifacts](shots/um-postman-02.png)

### Reading results

Each line in the results table is one request in the collection, with
its test assertions. A FAILED outcome means a request or assertion
failed — the message column carries newman's own text, for example
`expected 200 to equal 500`. Open `postman.json` in the artifacts for
the full request and response detail.

> **Common mistakes — Postman**
>
> - Exporting the wrong file: discovery finds *collections*, not
>   Postman *environments*. Environment files are inputs, not tests.
> - Collections that call a real server: the server must be reachable
>   from the runtime machine, not from your own computer. A request
>   that works on your desk can fail on the runtime with a connection
>   error — that is the network, not a bug in the run.

## 11C. Framework walkthrough — Bruno

Bruno tests live in `.bru` files — one file per request. The runtime
runs them with the `bru` command-line tool.

You need: a project with a synced repository containing `.bru` files,
and a Bruno runtime in the **ready-execution** state.

### Step by step

**Step 1.** In **Framework projects**, click **Add framework project**.
Type these values:

| Field | Value to type |
|---|---|
| Framework | `bruno` |
| Name | `api-bruno` |
| Project root | `bruno` (the folder with your `.bru` files — empty if at the top) |

Click **Save**.



![The add-framework-project form](shots/um-first-run-08.png)

**Step 2.** Wait for discovery status `ok`. Open the framework project:
one line per `.bru` file.



![The discovered Bruno collection items](shots/um-bruno-01.png)

**Step 3.** Click **Run**. Pick the framework project and runtime,
tick one file, click **Start run**.



![The run form with a Bruno item selected](shots/um-first-run-10.png)

**Step 4.** Wait for *completed*. Expected for a passing file: outcome
**PASSED**; artifacts include `bruno.json`, `bruno.html` (a report you
can open in a browser), `junit/bruno.xml` and `manifest.json`.

![The completed Bruno execution with PASSED outcome](shots/um-bruno-01.png)

> **Common mistakes — Bruno**
>
> - `.bru` files that depend on each other (shared login tokens, for
>   example) must run together — tick all of them in one run, in the
>   order they need.
> - A FAILED line reading `expected 200 to equal …` is Bruno's own
>   assertion text — open `bruno.html` for the full request/response.

## 11D. Framework walkthrough — Pytest

Pytest tests are Python files, usually named `test_*.py`. The runtime
runs them with the Python interpreter configured on the runtime —
the same Python that has your test libraries installed.

You need: a project with a synced repository containing pytest tests,
and a pytest runtime in the **ready-execution** state.

### Step by step

**Step 1.** In **Framework projects**, click **Add framework project**.
Type these values:

| Field | Value to type |
|---|---|
| Framework | `pytest` |
| Name | `unit-tests` |
| Project root | `tests` (the folder with your test files — empty if at the top) |

Click **Save**.



![The add-framework-project form](shots/um-first-run-08.png)

**Step 2.** Wait for discovery status `ok`. Open the framework project:
one line per test file, with the test functions inside.



![The discovered pytest items](shots/um-pytest-01.png)

**Step 3.** Click **Run**. Pick the framework project and runtime,
tick one file, click **Start run**.



![The run form with a pytest item selected](shots/um-first-run-10.png)

**Step 4.** Wait for *completed*. Expected for passing tests: outcome
**PASSED**; artifacts include the xunit report and `manifest.json`.



![The completed passing execution](shots/um-first-run-11.png)

### Reading results

Each test function is one line in the results table. FAILED lines carry
pytest's assertion text. INCOMPLETE with a message about a missing
library means the runtime Python does not have a package your tests
import — the administrator installs it on the runtime machine, in the
same Python the runtime uses.

> **Common mistakes — Pytest**
>
> - Tests import a library that is only on your own computer: the run
>   machine needs it too. The readiness probe lists missing libraries
>   when the administrator configures required libraries on the
>   framework project.
> - Test files not named `test_*.py` or `*_test.py`: pytest itself
>   would not collect them either.

## 11E. Framework walkthrough — Robot Framework

Robot tests live in `.robot` files. The runtime runs them with the
`robot` command through the configured Python.

You need: a project with a synced repository containing `.robot`
files, and a Robot runtime in the **ready-execution** state.

### Step by step

**Step 1.** In **Framework projects**, click **Add framework project**.
Type these values:

| Field | Value to type |
|---|---|
| Framework | `robot` |
| Name | `acceptance-tests` |
| Project root | `robot` (the folder with your `.robot` files) |

Click **Save**.



![The add-framework-project form](shots/um-first-run-08.png)

**Step 2.** Wait for discovery status `ok`. Open the framework project:
one line per `.robot` file, with the test cases inside.



![The discovered Robot Framework items](shots/um-robot-01.png)

**Step 3.** Click **Run**. Pick the framework project and runtime,
tick one file or one test case, click **Start run**.



![The run form with a Robot item selected](shots/um-first-run-10.png)

**Step 4.** Wait for *completed*. Expected for passing tests: outcome
**PASSED**; artifacts include Robot's own `output.xml`, `log.html` and
`report.html` — open `log.html` in a browser for the full detail.

> **Common mistakes — Robot**
>
> - Robot Framework not installed in the runtime Python: the probe
>   reports it — the administrator installs it on the runtime machine.
> - Browser tests (SeleniumLibrary, Browser library) need the browser
>   and its driver on the runtime machine, not on your computer.



![The completed passing execution](shots/um-first-run-11.png)

## 11F. Framework walkthrough — Behave

Behave tests live in `.feature` files — plain-language scenarios. The
runtime runs them with the `behave` command.

**Step 1.** Add a framework project: Framework `behave`, Name
`bdd-tests`, Project root `features` (the folder with your `.feature`
files). Click **Save**.



![The add-framework-project form](shots/um-first-run-08.png)

**Step 2.** Wait for discovery status `ok` — one line per feature file,
scenarios inside.



![The discovered Behave feature items](shots/um-behave-01.png)

**Step 3.** Click **Run**, pick project and runtime, tick one feature,
click **Start run**.



![The run form with a Behave feature selected](shots/um-first-run-10.png)

**Step 4.** Wait for *completed*. PASSED means every scenario passed.
FAILED lines carry the scenario name and the failing step. Behave also
needs its *step implementation* Python files next to the features —
missing steps fail the run the same way they fail on your computer.



![The completed passing execution](shots/um-first-run-11.png)

## 11G. Katalon — static discovery only

Katalon Studio projects are *discovered* — Arktos Cryosphere reads the
project files and lists the test cases — but running them needs a
licensed Katalon Runtime Engine on the target machine. Discovery works
without any licence, so you can inventory and plan around Katalon
content. Execution requires the licensed runtime; ask your
administrator.

## 11H. Worked examples — plans, suites, schedules, artifacts

Every example below uses the same sample project: repository
`https://git.example.invalid/team/tests.git`, branch `main`, with a
Jest framework project in the folder `jest`. Type the values as written
the first time; change them when you know what they do.

### Example 1 — a test plan that runs every night

A *test plan* is a saved recipe: which tests, on which runtime, with
which settings. A *schedule* runs the plan by the clock.

**Step 1.** Open your project. Click **Test plans** → **New plan**.



![The project page with test-plan controls](Screenshot-Doc/user/project-detail.png)

**Step 2.** Type these values:

| Field | Value |
|---|---|
| Name | `nightly-jest` |
| Framework project | `jest-tests` |
| Runtime | your ready runtime |
| Items | tick every file |

Click **Save**. The plan appears in the list. From now on you never
re-pick the selections — the plan remembers them.



![The test-plan form and item selection](Screenshot-Doc/user/project-detail.png)

**Step 3.** On the plan, click **Add schedule**. Type these values:

| Field | Value |
|---|---|
| When | `every day` |
| Time | `02:30` |
| Timezone | your own timezone |

Click **Save**. Expected: the schedule line shows the next run time
in the future. Tomorrow morning there is a new execution in the
history — you did not click anything.

> **Common mistake:** picking the wrong timezone — the schedule fires
> while people are still working. The schedule shows the next fire
> time converted into your timezone; read it once after saving.



![The schedule form with timing fields](Screenshot-Doc/user/schedule-new.png)

### Example 2 — a suite as a fixed snapshot

A *suite* is a frozen list of test items — a snapshot you can run
again and again, even when the repository changes.

**Step 1.** In the project, open **Suites** → **New suite**.



![The new-suite form](Screenshot-Doc/user/suite-new.png)

**Step 2.** Type the name `release-candidates`. In the item picker,
tick the items that must pass before a release. Click **Save**.



![The suite item picker](Screenshot-Doc/user/suite-new.png)

**Step 3.** Run the suite: **Run** → pick the suite, pick the runtime,
**Start run**.

Expected: the execution uses exactly the frozen item versions, even
if newer commits changed those files. This is how you prove a release
candidate did not regress — the same bytes every time.



![The suite run form](Screenshot-Doc/user/discovered-suite-run.png)

### Example 3 — reading artifacts after a run

**Step 1.** Open **Executions**. Click any finished run.



![A finished execution detail page](shots/um-first-run-11.png)

**Step 2.** Click **Artifacts**. Expected files for a Jest run:

| File | What it is, in plain words | Why you open it — example |
|---|---|---|
| `jest.json` | Jest's own result data. | Use it when you need the exact framework output. |
| `junit/*.xml` | The machine-readable report Arktos Cryosphere read. | Use it to compare what the runner reported with what the portal shows. |
| `manifest.json` | The sealed list of everything the run produced, with hashes. | Use it to prove a file was not changed after the run. |
| `logs/` | The run's own log files. | Open these first when a run fails before tests start. |



![The artifacts list for a finished run](shots/um-first-run-12.png)

**Step 3.** Click `jest.json`. Expected: the browser shows the file.
The `sha256` in `manifest.json` proves the file you read is exactly
the file the run machine wrote — nobody changed it afterwards.



![The artifact list with framework result files](shots/um-first-run-12.png)

### Example 4 — reading history

**Step 1.** Open **Executions**. This is the run history — every run
your project ever did, newest first.



![The execution history table](Screenshot-Doc/user/execution-history.png)

**Step 2.** Use the filters: pick outcome **failed**. Expected: only
failed runs remain. Click one and read its results table — the failed
lines and their messages are kept forever, with the exact repository
version (`sha`) the run used.



![A failed execution detail with failure rows](Screenshot-Doc/user/execution-detail-failed.png)

**Step 3.** Compare two runs of the same test: when the same test
passes in one and fails in the other, look at the sha lines first —
different repository versions are the most common explanation.



![Multiple executions of the same test in history](Screenshot-Doc/user/execution-history.png)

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

## 15. Unified Test tab and product collections (2.8.0)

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

## 16. Reports, sharing, schedules, and exports (2.8.0)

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

The login page uses the 2.8.1 split-panel design shown at the start of this manual.


## 18. Pushing test results from CI systems (2.8.0)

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


## 19. Arktos Drumlin workspace (2.9.0)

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
