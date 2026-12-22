# Delta 3 acceptance matrix — release 2.9.0

Source: `docs/tm/TestManagement_Specification_Delta_3.md` §12 criteria 1–11,
plus the §9 fixed permission matrix and the explicit negative-scope rules.
This document is the release-review traceability index. It combines focused
automated regression evidence with the committed scale-measurement artifact
`docs/tm/evidence/delta3-scale-performance.json`; it is not a substitute for
the external memory-capped task-loop verification log.

Evidence status at implementation handoff: all rows below have focused
implementation evidence. The final external heavyweight verification gate is
intentionally run after the implementation agent exits, so this matrix must be
read together with that gate's result before release sign-off.

## §12 acceptance criteria

| # | Acceptance criterion | Release evidence | Review notes |
|---|---|---|---|
| 1 | Changing, deleting or inserting a row directly in the audit table is detected by verification, which reports the first failing sequence number (GX-INT-05, GX-INT-07) | `tests/test_tm_delta3_acceptance.py::test_direct_audit_database_manipulation_reports_first_failing_sequence` (parametrized update/delete/insert); barrier baseline in `tests/test_tm_audit_integrity.py::test_sqlite_database_barrier_rejects_update_and_delete` and exact-change baseline in `::test_verification_reports_exact_first_changed_sequence` | The normal SQLite update/delete barrier is tested first. The acceptance test then drops the barrier deliberately to simulate an outside actor with DDL rights and proves that content update, row deletion and chain-shaped insertion all fail verification at the exact expected sequence. |
| 2 | Two simultaneous audited actions never produce a duplicate sequence number or a forked chain (GX-ATM-04) | `tests/test_tm_audit_foundation.py::test_sequence_allocation_is_gap_free_under_concurrent_writers`; `tests/test_tm_audit_integrity.py::test_concurrent_first_writers_have_one_start_and_no_fork` | Sequence allocation is serialized at the database state row. The concurrent-first-writer test covers the important chain-start race as well as ordinary successors. |
| 3 | If the audit write is forced to fail, the action is refused and nothing changes (GX-ATM-02) | `tests/test_tm_audit_foundation.py::test_audit_write_failure_rolls_back_business_change_and_raises_alarm`; tree-wide atomicity in `::test_parent_cancellation_rolls_back_whole_tree_when_audit_commit_fails` | The business mutation and audit row share one transaction; there is no best-effort audit-write fallback for governed mutations. |
| 4 | A restore leaves audit history intact, and automatic verification passes (GX-INT-08) | `tests/test_tm_delta3_acceptance.py::test_restore_preserves_audit_history_and_automatic_verification_passes`; restore-report linkage in `tests/test_tm_validation_support.py::test_restore_report_links_post_restore_verification` | The pre-restore row id, detail and record hash are asserted unchanged after restore, a restore-triggered verification row exists, and its terminal state is `verified`. |
| 5 | Every mandatory-reason action is refused without a reason (GX-AUD-03) | `tests/test_tm_delta3_acceptance.py::test_mandatory_reason_baseline_is_enumerated_and_refused_without_reason`; browser/API examples in `tests/test_tm_audit_foundation.py::test_mandatory_reason_refusal_and_policy_extension` and `::test_suite_delete_requires_reason_and_keeps_suite_on_refusal` | The fixed baseline is enumerated below rather than sampling only convenient events. Blank and shorter-than-ten-character reasons are both refused for every fixed code. |
| 6 | A signature can only be applied after fresh authentication and shows name, time and meaning on printouts (GX-SIG-01, GX-SIG-06) | `tests/test_tm_signatures.py::test_case_approval_requires_fresh_password_and_creates_bound_signature`; printout assertion in `::test_api_signed_result_correction_supersedes_without_altering_original`; export evidence in `::test_xml_results_export_carries_signature_evidence` | The printout assertion now checks the fixed meaning, printed signer name, date and clock time. Fresh SSO/browser proof is covered by the controlled SSO signing tests; no bearer token alone can create a browser signature proof. |
| 7 | A reviewer cannot sign off their own entries, and coverage gaps are listed (GX-REV-04, GX-REV-05) | `tests/test_tm_audit_review.py::test_signed_review_completion_covers_entries_but_not_reviewers_own`; `::test_coverage_excludes_only_signed_entries_and_build_gate` | Self-generated rows stay outside the signing reviewer's covered set and are visible as remaining coverage work. Coverage reports list unreviewed periods/scopes and oldest age. |
| 8 | Retention cannot be set below the floor, and entries are not removed before a verified archive exists (GX-LOG-03, GX-LOG-05) | `tests/test_tm_operational_log_gx.py::test_retention_floor_upgrade_review_and_legal_hold`; `::test_verified_archive_removal_legacy_rows_chain_boundary_and_tamper_proof`; `::test_archive_verification_failure_prevents_removal` | Security-category floors, upgrade review, legal hold, read-back verification and checksum/manifest evidence are all covered. Archive failure leaves source rows in place. |
| 9 | A legacy database upgrades with all old entries preserved and marked (GX-MIG-01, GX-MIG-03) | UI/export marking in `tests/test_tm_audit_foundation.py::test_legacy_rows_are_marked_in_audit_ui_and_export_rows`; operational-log migration evidence in `tests/test_tm_operational_log_gx.py::test_migration_bootstraps_security_categories_without_legacy_rows` and `::test_migration_chain_start_hash_survives_database_round_trip`; scale rehearsal artifact below | The scale rehearsal starts from the real pre-GX Alembic schema at `c77b92fbb6f1`, populates 5,000,000 pre-chain rows, then runs the production migration chain to head. All 5,000,000 rows remain legacy-marked and none receives a chain hash; the new chain begins with one documented chain-start row. |
| 10 | Pseudonymising a user does not break verification (GX-AUD-06) | `tests/test_tm_audit_integrity.py::test_identity_pseudonymisation_does_not_break_verification`; audit write/preservation evidence in `tests/test_tm_audit_foundation.py::test_identity_pseudonymisation_is_audited_and_preserves_rows` | Pseudonymisation changes only display snapshots through the governed lawful-erasure path. Stable actor keys, canonical content and chain hashes are not rewritten. |
| 11 | Audit writing adds no more than 50 ms at the 95th percentile; verification of 1 million rows completes in the background in under 10 minutes without slowing user actions noticeably; audit search completes below 5 seconds on 5 million rows | `docs/tm/evidence/delta3-scale-performance.json`; implementation/index evidence in `tests/test_tm_delta3_acceptance.py::test_audit_search_scale_indexes_and_legacy_actor_fallback`, `::test_scale_harness_small_end_to_end` and `::test_shipped_scale_evidence_meets_acceptance_thresholds` | Measured write p95 was **3.596 ms**; verification of **1,000,210** rows completed `verified` in **22.740 s** while concurrent measured writes had p95 **8.105 ms**. Detailed numbers are in the performance section below. |

## Mandatory-reason baseline enumeration

The final-pass test enumerates and exercises this complete fixed baseline;
administrator-added events are additional policy, not part of the irreducible
baseline:

- `tm.object_deleted`
- `tm.object_status_changed`
- `tm.baseline_deleted`
- `tm.attachment_deleted`
- `result.corrected`
- `result.deleted`
- `user.role_changed`
- `user.membership_changed`
- `user.deleted`
- `user.deactivated`
- `settings.module_switched`
- `settings.changed`
- `settings.secret_changed`
- `settings.storage_changed`
- `settings.retention_changed`
- `system.retention_swept`
- `audit.configuration_changed`
- `user.pseudonymised`
- `security.admin_override`

## §9 fixed permission-matrix proof

| Capability | Required roles | Release evidence | Result |
|---|---|---|---|
| View the system audit trail and operational log | Admin only | Browser assertions in `tests/test_tm_delta3_acceptance.py::test_audit_integrity_run_permission_matrix_browser_and_rest`; REST permission coverage in `tests/test_tm_audit_foundation.py::test_audit_rest_parity_catalogue_filters_and_reason_policy` and `tests/test_tm_operational_log_gx.py::test_operational_log_rest_parity_permissions_and_openapi` | `/system/audit`, `/system/logs`, `/audit/events` and `/operational-log/events` remain administrator-only. Test Managers do not gain live-log visibility merely because they can review or export evidence. |
| View the history of a record | all roles with view rights | `tests/test_tm_audit_review.py::test_record_history_includes_object_and_children`; exact matrix assertion in the final acceptance test | Project visibility and membership still gate the record itself. System-level authentication/configuration rows are not projected into ordinary project history. |
| Run integrity verification | Admin, Test Manager | `tests/test_tm_delta3_acceptance.py::test_audit_integrity_run_permission_matrix_browser_and_rest` | Browser and REST audit-chain runs succeed for Test Manager and are forbidden for Tester. The final pass added the missing operational-chain parity: Test Manager can start/read operational verification from the review page and REST API, while seal creation, retention and anchoring configuration remain administrator-only. |
| Perform audit review and sign it | Admin, Test Manager | `tests/test_tm_audit_review.py::test_signed_review_completion_covers_entries_but_not_reviewers_own`; browser negative assertions in the final acceptance test | Tester cannot open the review workspace or post verification/review actions even when granted TM access. |
| Resolve exceptions | Admin, Test Manager | `tests/test_tm_audit_review.py::test_exception_flagging_and_signed_resolution`; exact matrix assertion in the final acceptance test | Resolution requires comment plus electronic signature and never rewrites the original exception. |
| Export audit and log data | Admin, Test Manager | Audit export matrix in `tests/test_tm_audit_review.py::test_audit_json_csv_and_pdf_exports_have_metadata_and_hashes`; operational browser/REST export assertions in the final acceptance test | Test Manager can export filtered audit data as CSV/JSON/PDF and operational-log data as CSV/open JSON Lines without opening administrator-only live-log screens. Tester receives 403. Background export jobs remain owner-scoped for non-administrators. |
| Change audit, retention, seal and alarm settings | Admin only | Final acceptance assertions for audit seal/config, operational seal/retention refusal; alarm coverage in `tests/test_tm_alarms.py`; retention coverage in `tests/test_tm_operational_log_gx.py` | Test Manager's run/export/review capabilities do not widen installation security configuration. |
| Apply or release a legal hold | Admin only | `tests/test_tm_operational_log_gx.py::test_retention_floor_upgrade_review_and_legal_hold` and REST permission coverage in the operational-log tests | Legal-hold changes require an administrator and a mandatory reason. |
| Sign per the action's own rights | Admin, Test Manager, Test Designer, Tester; not Viewer | `tests/test_tm_signatures.py` action/configuration tests and fixed permission matrix enforcement in the underlying project routes | Signing never widens the business-action permission; it is a ceremony bound to an already authorised action. |
| Edit or delete audit/log data | no role | Database-barrier tests plus read-only route/API design; direct-manipulation acceptance test | There is no product mutation route. Database barriers reject direct ordinary update/delete, and even DDL-capable outside manipulation is detected by verification. |

## Performance and scale evidence

Artifact: `docs/tm/evidence/delta3-scale-performance.json`, schema version 1,
generated by `scripts/gx_scale_acceptance.py` at
`2026-12-22T04:19:03.705697+00:00` with `result: pass` and no findings.

Measurement host: Linux x86_64, Python 3.12.3, SQLite 3.45.1, 12 logical CPUs.
The fixture rows are bulk-loaded before measurement so fixture generation time
is not misrepresented as application latency. Every measured write, search,
verification and migration uses the production application or Alembic migration
path. The result is SQLite evidence on the documented host; it is not a claim
about customer PostgreSQL infrastructure.

### Audit writes and background verification

| Measurement | Scale | Result | Threshold |
|---|---:|---:|---:|
| Audited write latency | 200 measured samples after warmup; 1,000,210 rows in table | mean **3.003 ms**, p50 **2.307 ms**, p95 **3.596 ms**, max **23.735 ms** | p95 ≤ 50 ms |
| Chain verification | 1,000,210 checked chained rows | `verified` in **22.740 s** | < 600 s, background |
| User-visible writes during verification | 200 overlapping samples | mean **3.679 ms**, p95 **8.105 ms**, max **28.231 ms** | p95 ≤ 50 ms |

The overlapping-write window lasted 0.738 s while the background verification
continued independently. The verification report was terminal `verified` with
no failure message.

### Audit search at 5,000,000 rows

The search measurement used 30 samples for each of six governed query shapes
on 5,000,002 audit rows. Overall mean was **0.078 s**, overall p95 was
**0.271 s**, and the slowest individual sample was **2.868 s**, below the
five-second requirement.

| Query shape | Mean | p95 | Max |
|---|---:|---:|---:|
| newest by date | 0.050 s | 0.068 s | 0.070 s |
| event-code filter ordered by event over a broad date range | 0.364 s | 0.408 s | 2.868 s |
| actor filter ordered by date | 0.022 s | 0.086 s | 0.132 s |
| exact object filter | 0.010 s | 0.019 s | 0.020 s |
| project/outcome/source filter ordered by project | 0.010 s | 0.020 s | 0.022 s |
| exact request-id filter | 0.011 s | 0.020 s | 0.023 s |

The implementation uses covering indexes to resolve ordered row ids first and
then fetches only the page rows. Actor search uses an indexable
`COALESCE(NULLIF(actor_key, ''), username)` fallback so legacy rows remain
searchable without scanning display text. The one outlying 2.868 s sample is
the broad event-code/date shape and is reported rather than hidden by
averaging; even that worst sample is inside the requirement.

### Five-million-row migration rehearsal

The migration rehearsal created a real pre-upgrade schema by migrating an
empty SQLite database to pre-GX revision `c77b92fbb6f1`, inserted 5,000,000
legacy-shaped audit rows into that schema, then ran the production migration
chain to head.

| Measurement | Result |
|---|---:|
| Generated pre-chain rows | 5,000,000 |
| Rows after migration | 5,000,001 (legacy rows plus one documented chain-start row) |
| Migration duration | **216.725 s** (3.61 minutes) |
| Administrator-visible reference maintenance window | 15 minutes for a 5,000,000-row reference database |
| Audit foundation phase | 60.851 s |
| Integrity chain phase | 48.937 s |
| Remaining migrations to head | 106.937 s |
| Legacy rows marked | all 5,000,000 |
| Legacy rows given chain hashes | 0 |
| Documented chain-start rows | 1 |
| Post-upgrade verification | `verified` in 59.907 s |
| Migrated database size | 3,842,473,984 bytes |

The verification report's `checked_count` is 1 because only the documented
chain-start row is a chained audit row immediately after migration. That count
does not mean legacy evidence was skipped: verification streams the pre-chain
range and recomputes the legacy-range hash sealed in the chain-start record.
The migration itself also hashes the legacy range incrementally rather than
materialising five million canonical rows in memory.

## Negative-scope proof

`tests/test_tm_delta3_acceptance.py::test_delta3_out_of_scope_negative_static_proof`
pins three final negative properties:

1. No outbound mail channel or user-notification machinery was added. The scan
   covers production Python for SMTP/mail sending primitives. The pre-existing
   machine-to-machine webhook integration remains; it is not e-mail and is not
   a new Delta-3 user-notification channel.
2. No custom-role or permission-editor surface exists. Governance capabilities
   are fixed rows in `testorchestrator/tm/permissions.py`; there is no
   `custom_roles` table or role-editing route.
3. No certification claim is made in product copy, manuals or validation-pack
   text. The validation pack consistently says the product provides technical
   controls and evidence while customer validation and procedural controls
   remain customer responsibilities.

## Implementation verification record

Focused implementation feedback completed on 2026-12-22:

- `.devin/run-capped.sh .venv/bin/python -m pytest tests/test_tm_delta3_acceptance.py -q`:
  **11 passed** in 8.18 s.
- `.devin/run-capped.sh .venv/bin/python -m pytest tests/test_tm_signatures.py -q`:
  **12 passed** in 11.13 s.
- `.devin/run-capped.sh .venv/bin/python -m pytest tests/test_tm_validation_support.py -q`:
  **22 passed** in 15.78 s.
- `.devin/run-capped.sh .venv/bin/python -m pytest tests/test_tm_template_lint.py -q`:
  **5 passed** in 1.38 s.
- `.devin/run-capped.sh .venv/bin/python -m pytest tests/test_tm_audit_review.py -q`:
  **8 passed** in 7.58 s.
- `.devin/run-capped.sh .venv/bin/python -m pytest tests/test_tm_operational_log_acceptance.py -q`:
  **6 passed** in 4.07 s.
- `.devin/run-capped.sh .venv/bin/python -m pytest tests/test_tm_operational_log_gx.py -q`:
  **29 passed** in 19.88 s.
- `.devin/run-capped.sh .venv/bin/python -m pytest tests/test_tm_audit_plain_english.py -q`:
  **5 passed** in 3.99 s.
- `py_compile` completed successfully for the changed Python files, including the
  scale harness, audit search helper and migration.
- The scale-evidence artifact itself reports `result: pass` with no findings.

The memory-capped external gate — compile checks, template parsing, fresh-chain
migration check, TM/module/workspace regression core and SonarLint — is the
authoritative final verification for release sign-off. It ran after the
implementation agent exited and **passed on 2026-12-22T07:38:02+01:00**
(verification log `.devin/verification/T86.log`):

- `py_compile` of all 20 changed Python files passed.
- TM template parsing passed.
- The fresh-database Alembic migration chain applied cleanly.
- The memory-capped TM/module/workspace regression core passed **949 tests in
  798.02 s** with 134 warnings limited to pre-existing deprecation and
  test-collection categories.
- SonarLint scanned 492 files with 0 file errors, 0 Major-or-higher findings
  and 14 gate-passing unbaselined Minor/Low findings (11 redundant-exception
  suggestions, 2 empty-except suggestions, 1 comprehension suggestion) in the
  20-file changed-Python gate scope.

The first external gate attempt exposed one ordered-suite regression (a
process-global module-cache interaction between the in-process scale harness
and a later fresh application) and one SonarLint critical duplication finding;
both were repaired and the complete gate was rerun green before finalization.

## Review caveats

- Scale measurements are SQLite measurements on the documented host. They are
  release evidence, not a substitute for customer infrastructure validation.
- The five-million-row fixture is realistic generated volume and distribution,
  not a copy of customer data. Data-generation time is reported separately and
  excluded from migration latency.
- Direct-database manipulation tests use SQLite and deliberately drop triggers
  only after proving those triggers reject ordinary writes. PostgreSQL uses
  equivalent migration-installed barriers plus least-privilege deployment
  guidance, but no live PostgreSQL scale rehearsal is claimed here.
- Browser evidence is server-rendered contract testing, not pixel comparison.
- External seal anchoring remains a file-anchor implementation; organisational
  or object-lock immutability of that file is a deployment control.
