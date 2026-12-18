# Delta 2 acceptance matrix — release 2.9.0

Source: `docs/tm/TestManagement_Specification_Delta_2.md` §17 criteria 1–10,
plus the cross-cutting G-01..07 and UI-01..06 rules. This matrix is the
release-review traceability index, not a substitute for the external task-loop
verification log. “Focused coverage” names the automated tests or static
release checks that evidence the requirement; the authoritative result is the
memory-capped verification run for the final Delta-2 acceptance task.

## §17 acceptance criteria

| # | Acceptance criterion | Release evidence | Review notes |
|---|---|---|---|
| 1 | Editing an executed version always yields a new version, and nothing already recorded changes (VER-01, VER-02, VER-06) | `tests/test_tm_delta2_versioning.py::test_locked_case_edit_copies_and_never_rewrites_executed_version`; `::test_requirement_coverage_locks_exact_version_and_delete_never_reuses`; baseline locking in `tests/test_tm_baselines.py::test_specification_baseline_checksum_locks_and_compares_versions` | Old versions, steps, execution rows and version numbers are asserted unchanged. Requirement locking is exact-version locking through coverage links and baselines. |
| 2 | Adopting a newer version in an open build flags earlier results and never touches a closed build (VER-23, VER-24) | `tests/test_tm_delta2_adoption.py::test_ver23_ver24_open_build_flags_older_result_without_rewriting_it`; `::test_ver24_readiness_report_counts_needs_retest_separately`; `::test_ver26_auto_adopt_at_approval_only_in_open_opted_in_plans` | Adoption preserves assignments and writes one audited run. Closed-build immutability is explicitly asserted. |
| 3 | For one prepared dataset, every screen, report, export and API response shows identical result counts (RES-06) | `tests/test_tm_result_definitions.py::test_res06_prepared_dataset_counts_align_across_surfaces`; ordering/API evidence in `::test_sequence_ingestion_order_and_correction_place` and `::test_api_executions_expose_sequence_and_shared_order` | The prepared dataset compares plan, execution, dashboard, report-computation and API figures against the same canonical per-platform execution-unit counts. Raw CSV remains tabular data; browser/API/generated document metadata labels the counting definition. |
| 4 | Dependency/blocking cycles cannot be saved (REL-03), and enforced dependencies block results unless overridden with a comment (REL-06) | `tests/test_tm_case_relations.py::test_dependency_cycles_lengths_one_to_five_are_rejected`; `::test_blocks_relation_uses_reverse_dependency_direction`; `::test_execution_warning_enforcement_and_audited_override`; `::test_rest_execution_enforces_dependencies_and_audits_override` | Browser and API write paths share the same cycle/enforcement implementation and audit the override comment. |
| 5 | Keywords differ per version, and existing reports are unchanged after the upgrade (KWV-03) | `tests/test_tm_keywords.py::test_new_versions_inherit_source_keywords_and_filtering_uses_newest`; `::test_keyword_report_uses_pinned_version_keywords`; `::test_kwv03_migration_copy_preserves_pre_upgrade_keyword_report_bytes`; `::test_csv_import_export_roundtrip_uses_version_keywords` | The migration-preservation test compares the pre-upgrade and post-upgrade keyword-report output bytes for the legacy shape. |
| 6 | A requirement synchronized from an external source creates versions and never overwrites local links (ERS-04) | `tests/test_tm_requirement_sources.py::test_changed_items_version_without_touching_local_links_and_removed_items_obsolete`; `::test_first_sync_requires_preview_then_creates_backlinked_mastered_requirement`; `::test_closed_source_item_versions_final_state_then_marks_obsolete` | Local case links, keywords, custom fields, relations, attachments and ownership are explicitly preserved; removed/closed source items become Obsolete rather than disappearing. |
| 7 | A project exported to XML and imported into an empty project is identical in content (XCH-08) | `tests/test_tm_xml_exchange.py::test_project_archive_roundtrip_regenerates_identifiers_and_preserves_graph`; hardening in `::test_hardened_parser_rejects_dtd_external_entities_depth_and_size`; browser atomicity in `::test_browser_preview_confirm_is_atomic_and_permission_gated` | Identifiers are regenerated and consistently remapped, as required for a target project. The comparison is content-graph equivalence, not reuse of source primary keys. |
| 8 | A failing extension never breaks a core page (PLG-05) | `tests/test_tm_extensions.py::test_panel_fault_is_isolated_and_threshold_auto_disables`; `::test_unsafe_panel_html_is_rejected_without_breaking_case_page`; `::test_tracker_constructor_fault_isolated_from_core_settings`; `::test_disabled_extension_tracker_connection_degrades_without_core_error` | Panels render in defined read-only slots. Faults are logged, surfaced in extension health and can auto-disable the package. |
| 9 | With Arktos Drumlin off, none of this is visible anywhere (G-02) | `tests/test_tm_delta2_acceptance.py::test_delta2_module_off_invisibility_and_route_gate`; existing baseline coverage in `tests/test_modules.py::test_tm_storage_surfaces_follow_module_visibility`, `tests/test_workspaces.py::test_tm_routes_blocked_when_module_off`, and `tests/test_tm_api.py::test_openapi_rate_limit_and_module_disabled_shape` | The final-pass test covers Delta-2 navigation/settings affordances and direct browser/API access. Module administration itself remains visible so an administrator can turn the module back on. |
| 10 | User groups, notifications and custom roles do not exist anywhere in the product | `tests/test_tm_delta2_acceptance.py::test_delta2_out_of_scope_negative_static_proof`, `::test_delta2_assignment_notification_options_are_in_app_only` and `::test_delta2_fixed_permission_matrix_additions_are_exact` | See the scoped negative-criteria proof below. The final pass removed the obsolete “In-app + e-mail” choice from the Arktos Drumlin user-preference control; only in-app/none remain. |

## G-01..07 cross-cutting rules

| Rule | Evidence | Review notes |
|---|---|---|
| G-01 — reuse existing infrastructure; no new front-end libraries; CSP stays `script-src 'self'` | `tests/test_tm_template_lint.py::test_tm_templates_have_no_inline_handlers_styles_or_scripts`; `::test_tm_data_driven_behaviour_is_implemented_in_shared_script`; extension asset rules in `tests/test_tm_extensions.py::test_extension_asset_is_same_origin_file_and_traversal_is_refused` | Delta-2 uses the existing Flask server-rendered UI, settings store, audit, operational log, scheduler, secrets store, storage destinations and fixed module switches. Extension scripts/styles are external same-origin package assets. |
| G-02 — every new function respects module state | `tests/test_tm_delta2_acceptance.py::test_delta2_module_off_invisibility_and_route_gate`; worker-side checks in `tests/test_tm_documents.py` and requirement-source scheduling tests | Route ownership is centralized in `testorchestrator/modules.py`; worker jobs fail closed when the module is off. |
| G-03 — state-changing actions write audit entries | Feature audit assertions include versioning (`test_tm_delta2_versioning.py`), workflow (`test_tm_delta2_workflow.py::test_wfl06_api_transition_comment_audit_and_status_patch_guard`), adoption (`test_tm_delta2_adoption.py::test_ver22_preview_confirms_one_entry_preserves_assignment_and_audits_once`), dependency overrides (`test_tm_case_relations.py`), templates (`test_tm_text_templates.py::test_browser_management_scope_permissions_sanitising_and_audit`), baselines (`test_tm_baselines.py::test_browser_permissions_creation_delete_reason_and_audit`) and extensions (`test_tm_extensions.py::test_extension_management_is_admin_only_and_audited`) | Audit coverage is embedded in each feature's state-changing browser/API tests rather than a superficial universal middleware log. |
| G-04 — new functions are available through the REST API with the same permissions; OpenAPI updated | API/OpenAPI tests: compare (`test_tm_delta2_version_compare.py::test_compare_api_openapi_and_permission_gates`), adoption (`test_tm_delta2_adoption.py::test_api_exposes_indicators_preview_confirm_and_openapi`), watching (`test_tm_watching.py::test_watching_rest_api_and_openapi`), templates (`test_tm_text_templates.py::test_template_rest_api_crud_resolution_and_openapi`), repository links (`test_tm_repository_links.py::test_rest_api_connection_binding_script_link_and_openapi`), requirement sources (`test_tm_requirement_sources.py::test_rest_api_connection_binding_sync_and_openapi`), baselines (`test_tm_baselines.py::test_rest_baseline_crud_and_comparison`), XML (`test_tm_xml_exchange.py::test_api_schema_export_mapping_profile_foreign_import_and_openapi`) and extensions (`test_tm_extensions.py::test_rest_extension_management_and_threshold_api`) | REST permission tests use the same fixed matrix, membership, project-state and plan-state rules as browser routes. |
| G-05 — database changes ship as data-preserving migrations; behavior changes documented | Delta-2 migration files under `migrations/versions/` include version integrity, result sequence, build/workflow options, relations, watching, templates, native trackers, repository links, requirement sources, baselines, XML exchange and extensions. The fresh-chain gate is part of external task verification. Upgrade semantics are documented in `docs/tm/DELTA2-IMPLEMENTATION-TRACKER.md` and Admin Manual §33.11. | Two intentional migrations need operator understanding: keyword assignments are copied to every version to preserve reports, and result sequence backfill uses historical execution time because true pre-upgrade ingestion time is unrecoverable. |
| G-06 — capabilities are added to the fixed permission matrix | `tests/test_tm_delta2_acceptance.py::test_delta2_fixed_permission_matrix_additions_are_exact` plus feature permission tests throughout the Delta-2 files | The matrix has no editable/custom-role surface. Version comparison correctly remains the all-role read-only `view` capability. |
| G-07 — user-visible text follows Arktos product naming; Test Manager role name unchanged | `tests/test_tm_product_rename.py`; `tests/test_tm_license_display_separation.py`; `tests/test_tm_delta2_acceptance.py::test_delta2_system_generated_automation_actor_uses_product_name` | The final pass corrected newly projected automated evidence so the system actor/uploader is “Arktos Firn” instead of the pre-rename “Orchestrator”. Existing historical rows are data records and are not rewritten. The User/Admin manuals and 2.9.0 release notes were also normalized to the Arktos names in this pass. |

## UI-01..06 interface rules

| Rule | Evidence | Review notes |
|---|---|---|
| UI-01 — new screens use the existing design system/colors; no outside libraries/styles | `tests/test_tm_template_lint.py` class-existence and inline-style/CSP checks; shared styles in `testorchestrator/static/css/app.css` | Delta-2 pages use the same buttons, badges, cards, forms, tables and navigation vocabulary as the rest of the product. |
| UI-02 — version comparison is two-column with inline highlights and one-click unified switch | `tests/test_tm_delta2_version_compare.py::test_case_compare_ui_fields_steps_switch_and_history_entry`; `::test_requirement_compare_ui_and_api`; structural accessibility check in `tests/test_tm_delta2_acceptance.py` | Layout switch controls are native keyboard-focusable links in an labelled group. |
| UI-03 — plan pages show outdated count as a badge; adoption preview reuses preview-and-confirm | `tests/test_tm_delta2_adoption.py::test_ver21_indicators_in_plan_detail_execution_screen_and_plan_list`; `::test_ver22_preview_confirms_one_entry_preserves_assignment_and_audits_once` | The preview lists every affected entry and comparison link before confirmation. |
| UI-04 — execution screen shows dependency status, earlier-version result state and tracker issue state in the context area | `tests/test_tm_delta2_adoption.py::test_ver23_ver24_open_build_flags_older_result_without_rewriting_it`; `tests/test_tm_case_relations.py::test_execution_warning_enforcement_and_audited_override`; `tests/test_tm_issue_tracker.py::test_link_existing_issue_displayed_on_execution_case_and_reports`; structural check in `tests/test_tm_delta2_acceptance.py` | The context is text-plus-badge, not color-only. |
| UI-05 — watched changes, templates, baselines, connections and extensions have permission-aware navigation/settings entries | `tests/test_tm_delta2_acceptance.py::test_delta2_interface_controls_keep_keyboard_accessible_native_shape`; module-state coverage in `::test_delta2_module_off_invisibility_and_route_gate`; project navigation mapping in `testorchestrator/tm/routes.py` | Baselines are a project tab. Personal/global templates, watched changes, project repository bindings and administration-only connection/extension entries are permission-gated. |
| UI-06 — keyboard operation and existing accessibility behavior are kept | Execution keyboard contract in `tests/test_tm_ui_execution.py`; shared behavior/CSP checks in `tests/test_tm_template_lint.py`; final structural check in `tests/test_tm_delta2_acceptance.py` | New controls are native links, buttons, selects, radio buttons and checkboxes. The template inserter uses buttons/selects, focus movement, `aria-expanded` and a polite live region. |

## Negative-criteria proof and scope note

The implementation-phase static scan was run after removing the obsolete
e-mail choice. These commands produced no matches:

```sh
grep -RInE 'class (UserGroup|CustomRole)\b|__tablename__ = ["'"'](user_groups|custom_roles)|route\(["'"'][^"'"']*(user-group|custom-role|permission-editor)' testorchestrator migrations
grep -RInE '\b(smtplib|flask_mail|sendmail|send_email|mail\.send)\b|in-app\+email' testorchestrator/tm testorchestrator/system/routes.py testorchestrator/templates/system/user_access.html
grep -RInE '^\s*(import|from)\s+(sqlite3|psycopg|pymysql|mysql|pyodbc|cx_Oracle|oracledb)\b' testorchestrator/tm/issue_*.py testorchestrator/tm/ers_*.py testorchestrator/tm/repo_*.py
```

The same negative properties are pinned by
`tests/test_tm_delta2_acceptance.py::test_delta2_out_of_scope_negative_static_proof`.

Scope interpretation required for honest review: Delta-2 cannot literally
prohibit every outbound network operation because ITG/CTR/ERS explicitly
require outbound HTTP integrations. The negative criterion is therefore read
as prohibiting user-notification/messaging machinery in the Delta-2/TM scope.
Drumlin watching and assignment behavior is in-app only and has no SMTP or
outbound user-notification implementation. A scan does find the pre-existing
Arktos Firn machine-to-machine execution webhook integration
(`testorchestrator/execution.py::WebhookEndpoint` and the dispatcher delivery
path). That integration predates this delta, is not a Drumlin user
notification, and was not removed in this acceptance pass; removing an
existing Firn integration would be a separate product decision, not a Delta-2
implementation detail. Release reviewers should explicitly acknowledge this
interpretation when signing criterion 10.

Direct-database tracker adapters remain absent: native tracker, repository
and requirement-source adapters use documented HTTP interfaces through the
shared credential/TLS/private-target guardrails.

## Final verification record

The external memory-capped verification for this acceptance row passed on
2026-12-18: Python compile checks, TM Jinja parsing and a fresh-SQLite Alembic
migration chain all passed; the TM/module/workspace regression core finished
with **571 passed, 445 warnings in 454.38s**. SonarLint scanned 442 Python
files with 0 file errors. That scan surfaced one existing
`python:S3776` cognitive-complexity diagnostic in
`testorchestrator/tm/document_jobs.py`; it was outside the four
changed-Python-file gate scope, so the external gate correctly passed while
still reporting the diagnostic.

Final review did not ignore that reported diagnostic. The report-payload
branch of `build_content_for_payload` was extracted into a helper without
changing behavior. Post-correction verification passed Python compilation of
the finalized Python files, `tests/test_tm_documents.py` and
`tests/test_tm_extensions.py` (**26 passed, 30 warnings in 20.25s**), and a
targeted memory-capped SonarLint scan of `document_jobs.py` (**1 file, 0
diagnostics, 0 file errors**). The full suite was not rerun after this
localized finalize-only refactor; the external full-suite result above remains
the evidence for all unchanged behavior.

## Release-review caveats

- Native tracker, repository and requirement-source integrations are tested
  against documented REST shapes using in-process HTTP fakes; no live
  third-party service acceptance is claimed.
- Verification throughout the Delta-2 rows used fresh SQLite migration-chain
  checks rather than a live PostgreSQL production upgrade.
- Browser behavior is primarily server-rendered contract/static tested. The
  Delta-1 screenshot matrix remains the visual design-system evidence; Delta-2
  did not add a second pixel-comparison matrix.
- Extensions run in-process by design and trust the installing administrator.
  Fault isolation prevents core-page failure but is not a security sandbox.
- The RES migration cannot reconstruct true pre-upgrade ingestion ordering.
  Its documented proxy is historical execution time with deterministic
  tie-breaks; newly ingested rows use real ingestion time and sequence.
