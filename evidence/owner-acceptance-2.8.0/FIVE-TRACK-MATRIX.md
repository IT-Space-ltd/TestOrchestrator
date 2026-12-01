# 2.8.0 five-track acceptance matrix

Status snapshot: **2026-12-01**
Integration branch: `feature/2.8.0-backlog`
Report-chart evidence integration head recorded below: `4555819d5006a38e78b9e9036d29b8f577ceb07a`

This matrix separates four states:

- **Implemented in integration branch** — product code/configuration is present in the recorded integration branch.
- **Development-tested** — automated tests ran in a development checkout. These results are useful regression evidence but are not installed-package acceptance.
- **Installed-build verified** — behavior was exercised against a named frozen artifact, with the exact artifact source commit and SHA-256 recorded.
- **Release-accepted** — reserved for the final exact-integration-commit artifact after all required backend, browser, installed-package and owner-visible workflow verification. No complete track is release-accepted by this matrix.

## Exact report-chart artifact provenance

| item | value |
|---|---|
| Pushed integration head | `4555819d5006a38e78b9e9036d29b8f577ceb07a` |
| Verified product-artifact source | `bd110d89932e8efdc997d8a6f84cc724ae4595ab` |
| Artifact | `testorchestrator-2.8.0rc1-linux-x86_64-frozen-bd110d89.tar.gz` |
| Artifact SHA-256 | `e0bd08d2cd397d76244705642d7d14dba5bba3a39f62b4a4032547e8fc718817` |
| Evidence | `evidence/report-chart-bd110d89/METADATA.md` |

`4555819d` must **not** be described as artifact-verified by this run. It is the integration head after evidence documentation was committed, not the source commit of the tested artifact.

The fixed report-chart provenance range `bd110d89..4555819d` contains exactly one commit. This describes the integration head at the report-chart evidence push; later documentation/status commits do not retroactively become artifact verification:

| commit | product runtime code | packaging logic/configuration | automated product tests | documentation/evidence | classification |
|---|---:|---:|---:|---:|---|
| `4555819d5006a38e78b9e9036d29b8f577ceb07a` — Document verified report chart export artifact | no | no packaging logic/configuration change; documentation files that would be bundled by a later build did change | no | yes | documentation/evidence-only |

Because documentation can become packaged content in a later build, exact artifact provenance remains tied to `bd110d89` and the SHA-256 above. Final acceptance still requires rebuilding from the final integration commit.

## Track summary

| track | owner-visible completion | development-tested evidence | installed-build evidence | current gate |
|---|---|---|---|---|
| CI ingestion | **Partial backend slice only** | endpoint/client tests exist for the initial Jenkins slice | no exact final artifact verification; no real-pipeline evidence for all systems | project-level Admin/Test Manager UI, all eight system integrations/snippets/validation, cross-project denial proof, final artifact |
| SSO/authentication | **Partial — OIDC administration/login slice only** | historical merged-branch suites green at their commits | no exact final artifact verification | LDAP/SAML completion, directory-user import through Users, branch inventory/consolidation, final artifact |
| Test Reporting | **Chart-export slice verified; track incomplete** | chart/report/export focused tests green at `bd110d89` | chart-export slice verified on artifact `bd110d89` | report-filter mismatch, Playwright/Cypress collection failures, `test_vm_exec_evidence`, Chromium/Firefox verification, final artifact |
| Unified Test Tab / collections | **Incomplete** | historical collection merge suite green at its commit; owner-visible workflow not complete | no exact final artifact verification | C1 picker/UI wiring, run fan-out, parallel/capacity behavior, reporting integration, UTT browser verification, final artifact |
| PostgreSQL | **Incomplete — release blocker** | substantial backend evidence exists, but no clean required full PG run | partial infrastructure artifact evidence only; no UI migration/activation workflow | administrator UI workflow, shared migration implementation, verification, explicit activation, clean required PG suites, final artifact |

## 1. CI ingestion

### Implemented in integration branch

- `POST /api/ingest/results` and `POST /api/ingest/status` exist in `testorchestrator/ingest.py`.
- The CI-neutral envelope recognizes the eight canonical system keys: Jenkins, Azure DevOps, GitHub Actions, GitLab CI, CircleCI, TeamCity, Bitbucket Pipelines and Harness.
- Guardrails implemented for the initial slice include dedicated write-only `ingest` token scope, project-scope checks, per-token rate limiting, metadata/XML size caps, duplicate/ambiguous identity handling, instant revocation behavior and audit records.
- Ingested JUnit results are materialized as finished imported executions rather than empty queued rows.
- The zero-dependency ingestion client, zipapp packaging and Jenkins declarative-pipeline snippet exist.
- Server-side project scoping exists through token project allowance; this is not yet the complete owner-required project-integration management workflow.

### Development-test evidence

Recorded in `docs/verification-ledger-2.8.0.md` for the initial slice:

- `tests/test_ingest_api.py`: **11 passed** at the endpoint-slice commit.
- `tests/test_ingest_client.py`: **7 passed** at the client-slice commit.
- Client/snippet batch regression: **19 passed**, including audit-trail verification for status-only pushes.
- Related migration/API regression batch: **27 passed**.

These are historical development-test results, not final-artifact acceptance.

### Installed-build evidence

- No installed-build verification of CI ingestion against the exact final integration artifact exists.
- Real-pipeline evidence is still incomplete. Jenkins/GitLab Runner live evidence was planned, but this matrix has no completed evidence record for all eight agreed systems.
- No evidence yet establishes the complete Project → Settings → CI Integrations workflow.

### Unresolved gates

- Implement Project → Settings → CI Integrations.
- Restrict connection creation/edit/delete/validation/credential rotation to Admin and Test Manager in UI **and** backend APIs.
- Enforce Test Manager project scope server-side.
- Prove that changing a request payload cannot submit results into another project.
- Provide named/multiple integrations, routing to suite/collection, copyable snippets/client commands, connection validation, last-ingestion status and result links.
- Complete system-specific fixtures/snippets and acceptance reporting separately for all eight systems.
- Distinguish push ingestion from any supported pull behavior explicitly.
- Reverify against the final frozen artifact.

## 2. SSO/authentication

### Implemented in integration branch

- System → SSO & authentication administration exists and honestly labels provider maturity.
- OIDC is the working provider path: provider configuration, authorization flow, callback validation and identity linking are implemented.
- SAML and LDAP remain disabled/refused in the owner-visible provider UI rather than falsely presented as complete.
- External-identity and SSO provider schema work has been merged into the integration branch.
- Identity-linking/audit foundations exist.

### Development-test evidence

Historical evidence recorded in the verification ledger:

- Post-SAML migration repair: migration cluster **101 passed**.
- Post-OIDC merge: **1419 passed, 0 failed, 20 skipped** in the serial suite at that point; browser-environment files were green separately in the Playwright-capable environment (**53 passed** in the recorded batch).
- Repeat-login/unlinking evidence exists in the SSO evidence set and must be retained as lifecycle evidence, but it is not final-artifact acceptance.

The exact skip reasons for every skipped test in these historical runs are not yet itemized in this matrix and must be carried into final acceptance reporting.

### Installed-build evidence

- No exact final frozen artifact has been verified for SSO.
- No installed-build evidence exists for the required directory-user import workflow because that workflow is not implemented.

### Unresolved gates

- Complete LDAP/Active Directory implementation.
- Complete the agreed OIDC S2 scope and any unfinished SAML scope; do not treat validation-core-only code as owner-visible completion.
- Implement administrator-only Users → Add from connected directory → search/select → assign projects/roles/permissions → preview → confirm.
- Implement paginated search, multiple selection, duplicate-import prevention, stable provider identity binding, audit records and later editing through Users.
- Handle direct-assignment versus group-mapping interactions explicitly.
- Verify imported users sign in through the linked provider without duplicate accounts and receive exactly assigned access.
- Distinguish login-connected from directory/provisioning-connected status.
- Do not silently link existing accounts solely by email.
- Inventory and consolidate `feature/sso-ldap`; preserve unmerged work, prove whether it is integrated/superseded, and only then archive/delete the branch.
- Confirm unique migration revisions and one Alembic head after consolidation.
- Reverify against the final frozen artifact.

## 3. Test Reporting

### Implemented in integration branch

Report-chart export slice:

- Reports continue to use Plotly in the browser; no Matplotlib or parallel chart-definition system was introduced.
- Server-side export rendering consumes the same canonical Plotly figure JSON as the Reports UI.
- Immediate PDF/DOCX/XLSX exports render charts server-side.
- Scheduled PDF/DOCX/XLSX exports use the same implementation through the real worker.
- Browser-submitted chart images are ignored and no longer trusted input.
- XLSX native charts are retained where representable; keyed PNG fallback covers non-native forms without incorrect duplication.
- Empty scopes produce distinct no-data chart images.
- Unsupported/malformed/mixed/oversized figures fail explicitly.
- The obsolete Scheduled report chart rendering settings section and optional Kaleido/Chrome/Chromium installation path were removed.
- The frozen controller explicitly excludes the Playwright automation driver. Product framework/discovery support for Playwright remains separate from export-rendering dependencies.

### Development-test evidence at verified artifact source `bd110d89`

- `tests/test_chart_render_hardening.py` + `tests/test_reports_menu.py` + `tests/test_report_export_packaging.py`: **125 passed**.
- `tests/test_report_retention.py`: **13 passed**.

These results are retained as required regression coverage.

### Installed-build evidence

Exact artifact: `testorchestrator-2.8.0rc1-linux-x86_64-frozen-bd110d89.tar.gz`
SHA-256: `e0bd08d2cd397d76244705642d7d14dba5bba3a39f62b4a4032547e8fc718817`
Evidence: `evidence/report-chart-bd110d89/METADATA.md`

Verified on a separate clean frozen installation:

- Immediate exports passed for seven populated report types in PDF, DOCX and XLSX.
- PDF and DOCX chart images decoded at 1200×675.
- XLSX contained expected native chart representations without incorrect PNG duplication.
- Empty-scope XLSX produced three distinct no-data images.
- A UI-created custom scheduled report with eight chart sections completed through the real frozen worker.
- Scheduled PDF contained eight decoded images; DOCX contained eight media images; XLSX contained eight native charts and zero incorrect duplicate PNGs.
- Downloads were byte-identical to files on disk.
- Contact-sheet visual inspection passed.
- Packaged-font sabotage produced actionable plaintext immediate failures and durable failed scheduled rows, with no partial report files.
- Exact font restoration hash matched and immediate exports passed again.
- System health had no Scheduled report chart rendering section and no Kaleido text.
- Artifact inventory contained no Kaleido, Playwright browser-automation driver/cache, Chrome/Chromium browser binary or runtime browser download requirement for export rendering.

This is **slice evidence only**. It does not release-accept the whole Reporting track and does not verify integration head `4555819d` as an artifact.

### Unresolved gates

- Resolve the report-filter mismatch; capture selected filters, request parameters, returned data and rendered rows before changing behavior or expectations.
- Resolve Playwright/Cypress report collection failures by tracing output path, remote working directory/generated file, collector pattern/transfer, controller storage, parser invocation and persisted results; compare with working pytest/Robot paths.
- Investigate `test_vm_exec_evidence` independently until its cause is established.
- Run required Chromium and Firefox verification after the installed-package arrangement and failures are corrected.
- Rebuild and reverify the final exact integration artifact.

## 4. Unified Test Tab / collections

### Implemented in integration branch

- Collections schema foundation exists (`Collection`, `CollectionEntry`).
- Collection service-layer validation exists, including project ownership, no nesting, target validation, duplicate/order handling and content-hash maintenance.
- Repository-discovered suite/collection data and parts of the Test Tab backend/read-only display exist.
- Collection merge work is integrated in the branch.

### Development-test evidence

- Historical post-collections serial suite evidence: **1434 passed, 0 failed, 20 skipped** at that point, with browser files green separately in the recorded Playwright-capable batch.
- The exact current owner-visible workflow is not complete, so those results are regression evidence only.
- Exact skip reasons for all 20 skipped tests are not yet itemized in this matrix and must be visible in final acceptance.

### Installed-build evidence

- No exact final frozen artifact verification exists for collections or the unified Test Tab owner-visible workflow.

### Unresolved gates

- Complete C1: collection picker/UI wiring and run fan-out through the owner-visible workflow.
- Complete C2/C3 or the agreed parallel/capacity behavior.
- Integrate collections into reporting and results as agreed.
- Complete the unified Test Tab interaction model, not only backend/service pieces.
- Run Chromium and Firefox browser verification against the corrected installed package.
- Reverify against the final frozen artifact.

## 5. PostgreSQL

### Implemented in integration branch

- PostgreSQL backend configuration validation exists, including explicit `postgresql+psycopg` URI enforcement and a supported-backend guard.
- `psycopg[binary]` is pinned.
- Dialect-compatibility helpers and PostgreSQL migration-chain work exist.
- TLS modes and backup/restore behavior have partial verification evidence.
- The current System → Database page is administrative/read-only and does **not** satisfy the required three-stage setup/migration/activation workflow.

### Development-test evidence carried forward

| run | reported result | acceptance meaning |
|---|---|---|
| PG18 full backend at `db313e07` | **1,494 passed / 1 failed / 37 skipped / 0 errors** | not clean; diagnose the reload failure under representative suite conditions |
| PG13 dialect-sensitive batch | **117 passed / 0 failed / 14 skipped** | useful focused evidence; not a full-suite result |
| PG18 focused post-fix batch | **150 passed / 0 failed / 14 skipped** | useful focused evidence; does not replace full verification |
| SQLite focused baseline | **101 passed** | retain as regression coverage through final integration |

The cheroot reload test passing repeatedly in isolation does not make the failed full run green. Skip reasons must be itemized in final acceptance reporting.

### Installed-build evidence

- Partial frozen-artifact infrastructure evidence exists for TLS and backup/restore behavior, recorded in `evidence/install-verification-2.8.0/pg-acceptance-gates-status.md` and related logs.
- No installed-build evidence exists for the required administrator UI connection/schema-preparation/migration/activation workflow because that workflow is not implemented.
- No exact final artifact verification exists.

### Unresolved gates

- Implement administrator-only Database workflow showing active backend and setup/migration status.
- Implement PostgreSQL connection configuration including TLS settings, credential protection and actionable Test Connection feedback.
- Initialize PostgreSQL tables through the application Alembic migration chain after confirmation; do not use a separate `create_all` shortcut.
- Detect populated/incompatible targets and never silently overwrite them.
- Implement the separate Migrate SQLite Data to PostgreSQL button using the same underlying implementation as any CLI tool.
- Explain backup, maintenance and restart requirements; require explicit confirmation.
- Prevent concurrent writes during final migration/cutover, including workers, scheduled jobs and ingestion.
- Show progress, preserve diagnostics, preserve identifiers/relationships/authentication/application state, verify row counts/referential integrity/application behavior, preserve SQLite, and never activate partial data.
- Define safe failure/interruption/retry behavior without silent duplication or destructive target cleanup.
- Implement explicit UI-controlled activation and required restart handling.
- Verify post-activation backend, login, reporting, ingestion and worker operation.
- Obtain clean required PostgreSQL suite runs and final exact-artifact verification.

## Cross-cutting unresolved verification failures

| item | current recorded status | required treatment |
|---|---|---|
| Frozen Chromium result at `5a028b9b` | **39 passed / 6 failed / 1 skipped** | not green; diagnose and rerun after corrections |
| Playwright/Cypress collection failures | unresolved | trace the full generation/transfer/storage/parse/persist path; compare with pytest/Robot |
| `test_vm_exec_evidence` | unresolved independently | do not assume shared cause without evidence |
| Report-filter mismatch (`test_09`) | unresolved | capture filters, parameters, returned data and rendered rows; establish intended behavior first |
| Agentless SSH fix in `5a028b9b` | implementation evidence exists, but not final acceptance | preserve and reverify pytest/Robot on buildbot worker and agentless SSH target against final artifact |
| Browser skip reasons | partially recorded historically | final acceptance must itemize every skip and whether it is environmental, conditional by design, or product-relevant |

## Environment and evidence constraints

- Preserve the owner instance, owner data, VM images, `to-install` and the nine historical husk executions.
- Do not migrate the owner database without explicit approval.
- Demonstrate new workflows on a separate installed verification instance first.
- No Windows guest without explicit owner approval.
- Keep superseded local evidence clearly labeled and outside release packaging; do not delete potentially useful evidence merely to tidy the workspace.
- Final acceptance requires rebuilding from the exact final integration commit, recording full commit ID, artifact SHA-256, Alembic head and dependency environment, then rerunning required backend, browser and installed-package suites against that identified artifact.
