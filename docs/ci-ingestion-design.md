# CI ingestion — eight systems: design for owner review

Status: **partially implemented — initial Jenkins-oriented endpoint/client slice only.**
Owner decisions of 2026-11-30
incorporated (D1 additive provenance column, D2 push, D3 identity keyed on
(system, job, build number, attempt), D4 dedicated `ingest` scope + 14-day
expiry warning, D5 JUnit-first with matrix configurations as separate
executions, D6 deferred to slice 2, D7 plus status-only push, D8 HTTPS-only,
archive-bomb limits, member and nesting caps, per-token rate limit).
Scope owner-expanded to eight systems: Jenkins, Azure DevOps, GitHub
Actions, GitLab CI, CircleCI, TeamCity, Bitbucket Pipelines, Harness.
Order: Jenkins first, then Azure DevOps, then the other six.

Implementation-status correction (2026-12-01): the endpoint, ingestion client,
zipapp and Jenkins snippet are no longer merely design, but the owner-required
Project → Settings → CI Integrations workflow, Admin/Test Manager management
restrictions, all-eight-system integration snippets/validation and final
installed-build acceptance remain incomplete. See
`evidence/owner-acceptance-2.8.0/FIVE-TRACK-MATRIX.md` for current status.

## 1. Architecture — one endpoint, one client

### 1.1 The CI-neutral push endpoint

`POST /api/ingest/results` — accepts one result bundle per call:
- Auth: project-scoped API token with the dedicated `ingest` scope (D4),
  HTTPS-only (D8), per-token rate limit.
- Content type: `multipart/form-data` — metadata JSON part + one or more
  result-file parts (JUnit XML primary; other shapes per D6 in slice 2+),
  OR a single zip archive part. Archive handling under D8 caps:
  size cap per payload, per-member size cap, member-count cap, nesting
  depth cap (no archives-in-archives beyond depth 1 — flat archives
  preferred), XML-bomb defenses in the parser posture already proven in
  the SAML module.
- Metadata JSON: the CI-neutral provenance envelope (below). The server
  validates shape, never trusts client-reported identity into executable
  paths, and audit-logs every ingestion attempt including rejections.
- Response: ingestion receipt id + dedup verdict (new / exact duplicate /
  supplement / ambiguous — the existing fingerprint contract). Ingestion
  lands in the existing preview-then-confirm pipeline; the execution
  carries `provenance_json` (D1).

Provenance envelope (CI-neutral):
```
system       — canonical key: jenkins | azure-devops | github-actions |
               gitlab-ci | circleci | teamcity | bitbucket-pipelines |
               harness
job          — job/pipeline identifier as the CI displays it
build_number — the CI's build/pipeline number or id (string, opaque)
attempt      — rebuild/attempt ordinal (integer, default 1)
url          — human link to the build (display only)
vcs_revision — commit sha when the CI reports it
extra        — CI-specific extras (matrix axes, workflow id, ...) kept
               verbatim for forensics, never used in identity
```
Auto-confirm (owner decision 2026-11-30): `ingest`-scoped tokens
auto-confirm — no human preview step for CI pushes. Guardrails, all
mandatory: (1) the scope is write-only ingest — no read, no admin, no
other scope combinable on one token; (2) per-token rate limit + the D8
size/member/nesting caps; (3) idempotency — the identity key makes
re-pushes exact duplicates, never new executions; (4) instant revocation
via the normal token UI, revocation audit-logged; (5) `--dry-run` client
mode that validates + reports what WOULD be ingested without writing;
(6) every ingestion (accepted, duplicate, rejected) audit-logged with
the provenance envelope; the ingestion log is the operator-visible
audit trail in System health.

Execution identity = the token's project binding + (system, job,
build_number, attempt) per D3. Re-pushed identical content for the same
identity is a confirmed duplicate; same identity with different content
follows the existing supplement/ambiguous contract; a new attempt is a
new execution.

### 1.2 Status-only push (D7)

`POST /api/ingest/status` — same auth, tiny JSON body: provenance
envelope + `status` (started | completed-no-results | failed-before-
publication). Purpose: failure honesty — a build that dies before
publishing tests is visible in the ingestion log instead of silently
absent. Never creates executions; renders as rows in the per-project
ingestion log in System health.

### 1.3 The official ingestion client

One cross-platform client, distributed as (a) a single-file Python
zipapp with **zero third-party dependencies** (stdlib only — the same
hardened XML posture is server-side, not client) and (b) a compiled
static binary for windows/linux/macOS where Python-absent containers
need it (evaluation deferred — zipapp first). Usage is one line in any
pipeline: `python to-ingest.pyz --server https://to.example --token-file
$TO_TOKEN_FILE [results-dir-or-files...]`.

Auto-detection: the client inspects well-known CI environment variables
in a fixed precedence order (table below). The first match wins — no
heuristic merging; ambiguity (two CI signatures present) is a loud
error, never a guess. The client fills the entire provenance envelope
from the environment; the user never configures system/job/build/attempt
manually. Every mapping is fixture-tested: a per-CI env-var fixture
dump produces exactly one expected envelope.

Client honesty rules: it fails visibly (nonzero exit, stderr message)
when the server rejects, when no results exist at the given paths, or
when detection yields nothing; `--status-only` mode emits the D7 push
for the failed-before-publication case; it never shells out, never
follows symlinks outside the given paths, caps what it reads before
sending (client-side mirror of D8 caps so operators get fast local
failure rather than server rejection).

### 1.4 Pipeline integration — the failed-build requirement

The ingestion step must run even when earlier steps fail. Per-CI
mechanism (snippet deliverable per system):
- Jenkins: `post { always { ... } }` in declarative pipelines.
- Azure DevOps: step with `condition: always()`.
- GitHub Actions: step with `if: always()`.
- GitLab CI: `when: always` in `after_script` or a dedicated job.
- CircleCI: `when: always` on the run step.
- TeamCity: build step with "Execute step: Always, even if build stop
  command was issued" / failure-condition independent step.
- Bitbucket Pipelines: `after-script` in the step.
- Harness: step with failure-strategy-independent execution ("Always"
  execution condition).

## 2. Environment-variable mapping tables

Detection marker = the variable whose presence identifies the CI.
Cells marked ‹verify› are documented expectations that MUST be
confirmed against the live system in the real-pipeline evidence phase —
they are labeled as unverified in the client fixture tests until then.

### 2.1 Jenkins

| envelope field | source |
|---|---|
| detection | `JENKINS_URL` or `JENKINS_HOME` present |
| system | `jenkins` |
| job | `JOB_NAME` (folders included, slash-separated); matrix axes appended from `JOB_BASE_NAME` axis env when present ‹verify per-installation› |
| build_number | `BUILD_NUMBER` |
| attempt | always 1 — Jenkins rebuilds are new build numbers |
| url | `BUILD_URL` |
| vcs_revision | `GIT_COMMIT` when present |
| extra | `NODE_NAME`, axis values |

### 2.2 Azure DevOps

| envelope field | source |
|---|---|
| detection | `TF_BUILD` = True |
| system | `azure-devops` |
| job | `SYSTEM_DEFINITIONNAME` + `/` + `SYSTEM_JOBDISPLAYNAME` when present |
| build_number | `BUILD_BUILDNUMBER` (fallback `BUILD_BUILDID`) |
| attempt | `SYSTEM_JOBATTEMPT` — CONFIRMED (Microsoft Learn: increments every retry; fallback 1) |
| url | `SYSTEM_COLLECTIONURI` + project + `/_build/results?buildId=` + `BUILD_BUILDID` — composed, display-only |
| vcs_revision | `BUILD_SOURCEVERSION` |
| extra | `SYSTEM_STAGEDISPLAYNAME`, `AGENT_JOBSTATUS` |

### 2.3 GitHub Actions

| envelope field | source |
|---|---|
| detection | `GITHUB_ACTIONS` = true |
| system | `github-actions` |
| job | `GITHUB_WORKFLOW` + `/` + `GITHUB_JOB` |
| build_number | `GITHUB_RUN_NUMBER` (+ `GITHUB_RUN_ID` in extra — reruns share the number) |
| attempt | `GITHUB_RUN_ATTEMPT` |
| url | `GITHUB_SERVER_URL`/`GITHUB_REPOSITORY`/actions/runs/`GITHUB_RUN_ID` — composed |
| vcs_revision | `GITHUB_SHA` |
| extra | `MATRIX_*` context is not env-exposed ‹verify: matrix values must be passed via the workflow into env — documented in the snippet› |

### 2.4 GitLab CI

| envelope field | source |
|---|---|
| detection | `GITLAB_CI` = true |
| system | `gitlab-ci` |
| job | `CI_JOB_NAME` (stage-qualified in extra) |
| build_number | `CI_PIPELINE_IID` (+ `CI_PIPELINE_ID` in extra) |
| attempt | `CI_JOB_RETRY_COUNT` + 1 — CONFIRMED (GitLab docs: 0 on first run, increments per retry, since GitLab 19.3; absent on older servers → fallback 1). Retries are fresh `CI_JOB_ID`s — id kept in extra |
| url | `CI_PIPELINE_URL` / `CI_JOB_URL` |
| vcs_revision | `CI_COMMIT_SHA` |
| extra | `CI_JOB_STAGE`, `CI_JOB_ID` |

### 2.5 CircleCI

| envelope field | source |
|---|---|
| detection | `CIRCLECI` = true |
| system | `circleci` |
| job | `CIRCLE_JOB` (+ workflow `CIRCLE_WORKFLOW_ID` in extra) |
| build_number | `CIRCLE_BUILD_NUM` |
| attempt | always 1 — CONFIRMED (CircleCI docs/community: a rerun creates a NEW workflow id; `CIRCLE_WORKFLOW_WORKSPACE_ID` is the stable correlation key; job numbers are unique per job, so reruns are honestly new executions, not attempts) |
| url | `CIRCLE_BUILD_URL` |
| vcs_revision | `CIRCLE_SHA1` |
| extra | `CIRCLE_BRANCH`, `CIRCLE_WORKFLOW_JOB_ID`, `CIRCLE_WORKFLOW_ID`, `CIRCLE_WORKFLOW_WORKSPACE_ID` (rerun correlation) |

### 2.6 TeamCity

| envelope field | source |
|---|---|
| detection | `TEAMCITY_VERSION` present |
| system | `teamcity` |
| job | `TEAMCITY_BUILDCONF_NAME` (+ `TEAMCITY_PROJECT_NAME` in extra) |
| build_number | `BUILD_NUMBER` |
| attempt | rebuilds are new build ids; `TEAMCITY_BUILD_ID` in extra; attempt 1 ‹verify› |
| url | `BUILD_URL` — CONFIRMED (JetBrains docs: env.BUILD_URL is a predefined server build parameter, the link to the current build) |
| vcs_revision | `BUILD_VCS_NUMBER` |
| extra | agent name |

### 2.7 Bitbucket Pipelines

| envelope field | source |
|---|---|
| detection | `BITBUCKET_BUILD_NUMBER` present |
| system | `bitbucket-pipelines` |
| job | step name — CONFIRMED not exposed as a default variable (BCLOUD-23102 open): the snippet passes it explicitly (`env: STEP_NAME` in the yaml step); fallback `BITBUCKET_STEP_UUID` when unpassed |
| build_number | `BITBUCKET_BUILD_NUMBER` |
| attempt | `BITBUCKET_STEP_RUN_NUMBER` — CONFIRMED (Atlassian docs/community: number of times a step has been executed per pipeline; >1 when failed steps are rerun). Full-pipeline reruns are new build numbers |
| url | composed `bitbucket.org/` + `BITBUCKET_REPO_FULL_NAME` + `/pipelines/results/` + number |
| vcs_revision | `BITBUCKET_COMMIT` |
| extra | `BITBUCKET_BRANCH`, `BITBUCKET_PIPELINE_UUID` |

### 2.8 Harness

| envelope field | source |
|---|---|
| detection | `HARNESS_BUILD_ID` or `HARNESS_PIPELINE_ID` present — CONFIRMED (Harness developer docs: pipeline-context variables injected automatically; legacy DRONE_* also present in some modes, HARNESS_* takes precedence) |
| system | `harness` |
| job | `HARNESS_PIPELINE_ID` + `/` + `HARNESS_STAGE_ID` — CONFIRMED as injected identifiers |
| build_number | `HARNESS_BUILD_ID` — CONFIRMED (execution identifier, the specific run; Harness expression equivalent `<+pipeline.sequenceId>`) |
| attempt | 1 — no exposed retry ordinal in the vendor docs; reruns are new execution ids, honestly new executions |
| url | composed from `HARNESS_ACCOUNT_ID`/`ORG_IDENTIFIER`/`PROJECT_IDENTIFIER` + pipeline/execution ids — org/project variables CONFIRMED injected; console URL pattern documented in snippet with raw-id fallback |
| vcs_revision | `DRONE_COMMIT_SHA` — CONFIRMED present in Harness CI (resolution depends on build type — absent-variable honesty documented in the snippet) |
| extra | account/org/project ids |

Verification status 2026-11-30: every ‹verify› cell resolved against
official vendor documentation (Microsoft Learn, GitLab docs, CircleCI
docs + community evidence, JetBrains docs, Atlassian support, Harness
developer docs) — resolutions inline per row. Fixture tests still treat
live-pipeline captures as authoritative: vendor-documented variables
occasionally differ per installation version (CI_JOB_RETRY_COUNT needs
GitLab >= 19.3), so fixtures carry version annotations and the client
degrades to fallback behavior rather than failing when an optional
variable is absent. Jenkins and GitLab Runner get real-pipeline evidence
on VMs per the owner decision; GitHub Actions, CircleCI, Bitbucket and
Harness remain "stand-in, not live accepted" unless evidence is arranged.

## 3. Slices and testing

1. **I1 endpoint + client core** — endpoint with D8 bounds, ingest
   scope, envelope validation, dedup wiring, status endpoint, client
   with detection framework + Jenkins and Azure DevOps mappings,
   zipapp packaging. Tests: D8 bounds tests, envelope validation
   negatives, dedup contract tests, fixture tests for the two mappings.
2. **I2 Jenkins live evidence** — VM Jenkins, real pipeline with the
   snippet, failing-before-publication build visible in the log.
3. **I3 Azure DevOps** — mapping fixtures verified against real ADO
   env dumps where obtainable; otherwise labeled stand-in.
4. **I4–I9 the remaining six** — fixture-tested mappings + snippets;
   GitLab Runner real evidence; CircleCI/TeamCity/Bitbucket/Harness
   stand-in-labeled unless evidence is arranged.

Security review coverage: endpoint AND client are in the threat model —
the client executes inside customer pipelines with a project-scoped
token; token leakage, client tampering, supply-chain of the zipapp
distribution, and server-side trust of client-reported provenance are
explicit threat-model rows.
