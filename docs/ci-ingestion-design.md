# CI ingestion — Jenkins and Azure DevOps: design with open decisions

Status: **design for owner review — no implementation.** Written against
the existing import pipeline (`importer.py`: detect → parse → fingerprint
→ classify → preview → confirm, transactional, audit-trailed).

## 0. Interpretation (confirm or correct)

CI ingestion means: TestOrchestrator pulls (or receives) test results
produced by external CI systems — Jenkins and Azure DevOps Pipelines —
and ingests them through the same dedup/preview/confirm contract as
repository-result imports, so external CI runs appear as executions with
full history, reporting, and rollup parity. If the intent was narrower
or broader, correct me before any implementation.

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

**D2. Ingestion mode for v1.** Polling is the only mode that works when
the product sits behind NAT/firewall (the common case for on-prem CI);
webhooks are efficient but demand inbound reachability; push-artifact
requires editing customer pipelines but zero product attack surface.
Recommendation: **polling first** (outbound-only, TLS-verified, SecretRef
credentials), webhook as a documented later slice. Blocks slice 1: yes.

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

## 4. Proposed first slice

One CI system (**Jenkins first** — simpler artifact model, wider install
base in the target market), polling only, artifact-first, binding table
+ provenance field, System-health ingestion log, full dedup/audit
parity. Azure DevOps follows as slice 2 with the Runs-API path. Tests:
fixture Jenkins API responses (recorded shapes), dedup of re-ingested
builds, rebuild-as-new-run identity, credential-never-logged audit
review. Stand-in Jenkins on the verification VM, labelled
"stand-in, not live accepted" exactly like the SSO matrix.
