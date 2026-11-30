# CI ingestion — Jenkins and Azure DevOps: design with open decisions

Status: **owner decisions RECORDED 2026-11-30** — D1–D8 below. Implementation may proceed on the push-first slice. Written against
the existing import pipeline (`importer.py`: detect → parse → fingerprint
→ classify → preview → confirm, transactional, audit-trailed).

## 0. Intent (owner-stated)

The pipeline calls a step which SENDS the results to TestOrchestrator —
**push, with a project-scoped token**. Polling is optional and later.
First slice: push for Jenkins, then Azure DevOps. Results ingest
through the same dedup/preview/confirm contract as repository-result
imports, so CI runs appear as executions with full history, reporting,
and rollup parity.

## 1. What exists today

- Framework-independent parsing of result trees (JUnit-shaped first),
  content-fingerprint dedup (exact duplicate / supplement / ambiguous),
  preview-then-confirm with transactional recheck.
- Executions carry `created_by`, `role`, `environment`, and snapshot
  identity — a CI-originated execution can be represented without schema
  distortion (provenance needs one new field — decision D1).

## 2. The shape of the feature

Three ingestion modes are possible per CI system:

1. **Pull-polling**: the product polls the CI API on a schedule for new
   completed builds of configured jobs/pipelines, downloads test-result
   artifacts (JUnit XML), ingests.
2. **Push-webhook**: the CI system notifies the product (inbound webhook
   endpoint), the product then pulls the artifacts. No polling load;
   needs inbound network reachability and webhook authentication.
3. **Push-artifact-only**: CI pipelines push result bundles directly to
   the existing import API/token surface as their last step. No new
   product machinery beyond hardening — the pipeline is already built
   for uploaded staging.

## 3. Open decisions

**D1. Provenance model.** How is a CI-ingested execution identified?
Proposal: additive `executions.provenance_json` (system, job, build
number, URL, VCS revision) — never interleaved into `snapshot_json`
semantics. Existing executions backfill NULL; zero behavior change.
Blocks slice 1: yes — schema shape.

**D2. Ingestion mode for v1 — DECIDED (owner): push.** The CI pipeline
calls a step that pushes results to the product's ingest endpoint with
a project-scoped token. Polling is optional, later. Consequences: zero
outbound scheduling machinery; the attack surface is one authenticated
endpoint accepting untrusted content (bounded per D8); customers edit
their pipelines — the documentation deliverable includes copy-paste
pipeline snippets for Jenkins (post step) and Azure DevOps (task).

**D3. Identity mapping: what execution does a CI build become?** A
Jenkins job is not a suite. Proposal: admin configures binding —
CI job/pipeline ↔ project (+ optional suite mapping). Unmapped jobs are
never auto-ingested (no surprise executions). Rebuilds of the same
build number: dedup treats re-ingestion as duplicate — but a Jenkins
*rebuild* is a genuinely different run; proposal: rebuilds ingest as
new executions when content fingerprint differs, same as repository
imports. Blocks slice 1: yes.

**D4. Credential model.** Jenkins: user API token (not password);
Azure DevOps: PAT with least scopes (Build read + Test read). Both as
SecretRef, never plain config. PAT expiry is operational reality —
decision: warn-only at N days before configured expiry vs silent
failure. Recommendation: warn at 14 days in System health.
Blocks slice 1: no (constant), but the SecretRef pattern is mandatory.

**D5. Jenkins specifics.** Jenkins test results are published per-build
via the JUnit plugin (`/testReport/api/json`) or as archived artifacts —
two different shapes with different fidelity. Artifact-download is
closer to the existing parser; the JSON API loses per-case attachments.
Recommendation: artifacts-first, JSON fallback documented. Open: matrix
builds (each configuration is a run?) — proposal: each matrix
configuration becomes its own execution, keyed by configuration label.
Blocks slice 1: yes for the shape choice, no for matrix.

**D6. Azure DevOps specifics.** Test Runs API is richer than files
(first-class test run objects). Proposal: use the Runs API directly and
map to the import contract — different ingestion path than file parsing,
same dedup/confirm machinery. Open decision: accept two different fetch
mechanisms inside one feature, or force everything through file-shaped
artifacts for uniformity. Recommendation: accept both — fidelity wins,
the dedup contract is the unifier. Blocks slice 1: yes.

**D7. Failure honesty.** A CI build that fails before test publication
produces no results — should absence be visible? Proposal: ingestion
log per binding in System health (last check, last ingestion, errors),
never silent. Not a decision so much as a requirement restated.

**D8. Attack surface.** Polling outbound-only adds no inbound surface.
The CI responses are untrusted input — size caps, XML bomb defenses
(defusedxml-style parsing — check the existing parser posture),
artifact count/size bounds per build. Blocks slice 1: yes as review
criteria, not as design.

## 4. Proposed first slice (revised per owner)

**Push ingestion for Jenkins first**, then Azure DevOps. One ingest
endpoint, project-scoped tokens (the existing api_tokens machinery —
scope check: a new `ingest` scope or reuse of `run`), the push payload
being a result bundle (JUnit XML + optional attachments, bounded per
D8), full dedup/confirm parity with repository imports, provenance
field per D1, ingestion log in System health. Ship with copy-paste
pipeline snippets: Jenkins `post { always { ... } }` step and an Azure
DevOps task. Tests: fixture payloads in Jenkins/Azure shapes, dedup of
re-pushed builds, rebuild-as-new-run identity, token scoping (wrong
project → reject), oversize/malformed payload bounds,
credential-never-logged audit review. Stand-in Jenkins on the
verification VM, labelled "stand-in, not live accepted" exactly like
the SSO matrix.


---

## 5. Owner decisions (recorded 2026-11-30)

- **D1:** additive `executions.provenance_json` column — approved as proposed.
- **D2:** push — confirmed.
- **D3:** execution identity keyed on the CI identity tuple
  **(system, job, build number, attempt)** — a rebuild is a new attempt
  hence a new execution; re-pushed identical content dedups under the
  existing fingerprint contract.
- **D4:** dedicated `ingest` token scope (not reusing `run`), with the
  14-day expiry warning in System health.
- **D5:** JUnit artifacts first; matrix configurations ingest as
  separate executions keyed by configuration label.
- **D6:** deferred to slice 2 (Azure DevOps) — both shapes accepted at
  that point.
- **D7:** failure honesty as stated, PLUS a status-only push mode — a
  pipeline may push a minimal status record ("build X finished with no
  test results") so absence-of-results is explicit rather than silent.
- **D8:** safety bounds as proposed, PLUS: HTTPS-only endpoint
  enforcement, archive-bomb limits (compression-ratio and total
  uncompressed-size caps), per-member and nesting-depth caps, and a
  per-token rate limit.
