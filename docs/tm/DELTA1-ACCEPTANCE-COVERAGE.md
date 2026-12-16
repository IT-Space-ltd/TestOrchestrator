# Delta 1 acceptance coverage matrix — 2.9.0

Source criteria: `docs/tm/TestManagement_Specification_Delta_1.md` §6.2,
items 1–31. This matrix maps every release-gate criterion to its automated
or release evidence. It is a traceability artifact, not a substitute for the
verification log: the task-loop verifier runs the TM regression core after
implementation, while browser artifacts below were generated from a seeded
disposable instance.

UI release evidence:

- `evidence/acceptance-2.9.0/tm-ui-screenshots/README.md` — 80 frame index
  (5 roles × light/dark × 8 principal screens) with file hashes.
- `evidence/acceptance-2.9.0/tm-ui-screenshots/capture-manifest.json` —
  machine-readable capture manifest.
- `evidence/acceptance-2.9.0/tm-ui-performance/spec-tree-5000-performance.json`
  — Chromium measurement for the 5,000-case tree.

| §6.2 | Criterion coverage |
|---:|---|
| 1 | `tests/test_tm_copy_cross_project.py::test_cross_project_case_copy_matches_keywords_by_name_resets_status_and_audits` covers the cross-project identifier/origin/Draft/keyword-match/source-preservation path; `tests/test_tm_copy_engine.py::test_copy_attachments_are_independent_files_and_markdown_refs_remap` covers copied attachment payload independence. |
| 2 | `tests/test_tm_copy_engine.py::test_wizard_preview_then_confirm_copies_hierarchy_origin_versions_and_report`, `::test_preview_counts_match_actual_counts_and_second_copy_reuses_by_default`, and `::test_full_history_name_conflicts_wrapper_and_reset_status` cover hierarchy/order, conflict rules, and preview/actual count equality. |
| 3 | `tests/test_tm_copy_engine.py::test_preview_counts_match_actual_counts_and_second_copy_reuses_by_default` and `tests/test_tm_copy_cross_project.py::test_second_cross_project_copy_reuses_earlier_case` cover reuse-earlier-copies as the default no-duplicate behavior. |
| 4 | `tests/test_tm_copy_cross_project.py::test_requirement_copy_with_relations_covering_cases_and_report`, `::test_requirement_copy_drops_outside_relation_and_closed_target_is_refused`, and `::test_second_requirement_copy_reuses_structure_cases_and_links_without_duplicates` cover copied coverage links, outside-link drops, and reporting. |
| 5 | `tests/test_tm_plan_copy.py::test_mode_b_copies_only_plan_cases_pins_source_version_and_never_results` and `::test_full_history_keeps_version_numbers_and_pins_the_same_source_version` cover mode-b case creation, pinned versions, no copied results, and initial Not-run state. |
| 6 | `tests/test_tm_plan_copy.py::test_mode_c_reuses_earlier_case_copies_and_reports_unmapped_entries` covers mode-c reuse and unmapped-entry reporting. |
| 7 | `tests/test_tm_copy_automation_links.py` has three focused tests: links are dropped by default and reported, copied only by explicit choice when both projects share the same Orchestrator bridge, and never copied across a different Orchestrator project. |
| 8 | UI permission/state coverage: `tests/test_tm_copy_engine.py::test_copy_requires_preview_and_spec_create_rights`, `::test_closed_or_on_hold_project_is_not_a_copy_target`, and `tests/test_tm_copy_cross_project.py::test_user_without_target_create_rights_cannot_start_cross_project_copy`. API dry-run/execute permission shape is covered by `tests/test_tm_api.py::test_copy_requires_identical_dry_run_token_then_executes`. |
| 9 | `tests/test_tm_copy_engine.py::test_copy_can_be_atomic_on_mid_copy_failure`, `tests/test_tm_plan_copy.py::test_cancelled_background_copy_rolls_back_without_partial_objects`, and `::test_queued_copy_cancel_route_leaves_no_partial_result` cover failed-copy and cancelled-job atomicity. |
| 10 | `tests/test_tm_copy_cross_project.py::test_cross_project_case_copy_matches_keywords_by_name_resets_status_and_audits` covers audit; wizard/report mapping is covered by `tests/test_tm_copy_engine.py::test_wizard_preview_then_confirm_copies_hierarchy_origin_versions_and_report` and `tests/test_tm_plan_copy.py::test_copy_history_and_reports_require_delta_matrix_role`. |
| 11 | `tests/test_tm_plan_copy.py::test_background_threshold_queues_plan_copy_and_worker_completes_it`, `::test_specification_copy_above_threshold_is_queued_and_rebuilt_by_worker`, and `::test_plan_wizard_above_threshold_queues_visible_background_job` cover thresholded background execution and visible progress state. |
| 12 | `tests/test_tm_delta_milestones.py::test_milestone_state_four_states_with_controlled_dates`, `::test_completion_counts_selected_build_and_goal_basis`, and `::test_priority_goal_scopes_and_form_adaptation` cover all four states with and without prioritization. |
| 13 | `tests/test_tm_delta_project_options.py::test_priority_calculation`, `::test_class_limits_configurable`, and `::test_urgency_edit_and_priority_display` cover weighted priority, configurable class limits, and display recalculation without stored-value mutation. |
| 14 | Hide/data-preservation coverage: `tests/test_tm_delta_project_options.py::test_option_toggle_hides_area` and `::test_urgency_hidden_when_prioritization_off`; custom-field retention behavior is also covered by `tests/test_tm_custom_fields.py::test_retire_hides_from_project_but_keeps_values`. Copy-drop/report behavior is covered for disabled target custom fields by `tests/test_tm_copy_engine.py::test_enabled_valid_custom_field_values_copy_and_disabled_option_drops` and for target prioritization being off by `tests/test_tm_plan_copy.py::test_plan_copy_drops_and_reports_priority_data_when_target_prioritization_off` (urgency plus priority-class milestone goals are dropped with report notes). |
| 15 | `tests/test_tm_delta_plan_access.py::test_restricted_member_cannot_see_other_plans` covers invisible list/detail behavior; `tests/test_tm_home_charts.py::test_plan_restricted_member_does_not_see_hidden_plan_widgets`, `tests/test_tm_api.py::test_assigned_only_tester_cannot_execute_unassigned_entry`, and `tests/test_tm_delta_execution_view.py::test_d10_single_case_export_keeps_assigned_only_visibility` cover report/widget/API/export leakage controls. |
| 16 | `tests/test_tm_requirements.py::test_not_testable_requirement_is_separate_and_excluded_from_coverage` plus `tests/test_tm_coverage_reports.py` coverage/traceability tests cover exclusion from coverage denominators. |
| 17 | `tests/test_tm_documents.py::test_document_settings_and_specification_html_options` and `::test_report_exports_all_rep20_formats_with_branding` cover configured header/footer, copyright, and confidentiality markings. |
| 18 | Local default behavior is exercised throughout `tests/test_tm_attachments.py` (notably `::test_case_upload_sniffs_magic_downloads_safely_and_audits`) without any destination setup; destination selection tests in `tests/test_tm_storage_destinations.py` preserve the local default as baseline. |
| 19 | `tests/test_tm_storage_destinations.py::test_validated_s3_compatible_destination_receives_new_uploads` and `::test_admin_selects_tested_destination_and_old_files_stay_readable` cover new-write placement and old-file readability. |
| 20 | `tests/test_tm_storage_destinations.py::test_migration_verifies_checksums_removes_source_and_reports`, `::test_failed_migration_finishes_and_explicit_resume_retries`, and `::test_batched_migration_continues_running_job_without_data_loss` cover checksum verification, reporting, resume, and no-loss interruption behavior. |
| 21 | `tests/test_tm_storage_destinations.py::test_untested_destination_refused_and_outage_is_explicit` covers explicit upload refusal and health/error surfacing while the application remains usable. |
| 22 | `tests/test_tm_copy_engine.py::test_copy_attachments_are_independent_files_and_markdown_refs_remap` and `tests/test_tm_storage_destinations.py::test_independent_copy_and_integrity_report` cover byte independence and deletion isolation. |
| 23 | Attachment downloads are authenticated and permission-checked in `tests/test_tm_attachments.py::test_permission_matrix_and_private_project_download_rules` and `::test_plan_scoped_attachments_enforce_plan_visibility_and_role_override`; no public-link feature is enabled by default. |
| 24 | `tests/test_tm_template_lint.py::test_tm_template_classes_exist_in_stylesheet` statically fails missing stylesheet classes and forbidden legacy vocabulary. |
| 25 | `tests/test_tm_template_lint.py::test_tm_templates_have_no_inline_handlers_styles_or_scripts` and `::test_tm_data_driven_behaviour_is_implemented_in_shared_script` cover inline-handler/script/style absence and CSP-compatible selector behavior. |
| 26 | `tests/test_tm_final_acceptance.py::test_tm_pages_render_for_every_default_role` covers role rendering; `::test_theme_modes_have_first_class_stylesheet_and_script_support` covers explicit light/dark plus system-resolution support. The release screenshot set is `evidence/acceptance-2.9.0/tm-ui-screenshots/` (light and dark for every default role; system mode resolves to one of those browser color schemes). |
| 27 | Shared design-system conformance is enforced structurally by `tests/test_tm_template_lint.py`; visual sameness evidence is the role/theme screenshot set in `evidence/acceptance-2.9.0/tm-ui-screenshots/`. |
| 28 | `tests/test_tm_ui_execution.py::test_unified_project_header_and_area_indexes` and `::test_project_header_active_tabs_and_breadcrumbs_on_deeper_pages` cover the uniform project header/tab bar, active state, breadcrumbs, and removal of back-link reliance. |
| 29 | `tests/test_tm_ui_spec_dashboard.py` covers the two-pane tree/count/filter/detail contract and shared keyboard-safe scripts; `tests/test_tm_final_acceptance.py::test_requirements_two_pane_tree_and_selection_contract` covers the requirements variant. 5,000-case browser measurements are in `evidence/acceptance-2.9.0/tm-ui-performance/spec-tree-5000-performance.json` (DOM ready about 1.47 s, tree ready about 1.54 s, collapse about 27 ms, expand about 154 ms in the seeded evidence environment). |
| 30 | `tests/test_tm_ui_execution.py::test_execute_two_pane_run_panel_and_keyboard_contract`, `::test_record_with_next_not_run_selects_following_case`, and `::test_execution_keyboard_behaviour_lives_in_shared_script` cover one-key result recording with automatic next-not-run advance plus the explicit `n` fallback — never more than two key presses per case. |
| 31 | `tests/test_tm_final_acceptance.py::test_cross_workspace_result_status_chip_contract` covers the shared TM/TO outcome-chip contract: text labels, distinct symbols, shared pill presentation, and the same status-token color mapping without relying on color alone. |

## Notes and limits

- Browser screenshots are evidence artifacts rather than pixel-perfect
  regression tests. They use synthetic seeded data and a disposable instance;
  hashes are recorded in the README/manifest.
- The system-theme evidence is architectural plus browser evidence: the theme
  script resolves `system` through `prefers-color-scheme`; the captured light
  and dark sets demonstrate both terminal renderings of that resolution.
- S3-compatible storage behavior is verified with the focused in-process
  fake client, not a live external bucket outage. The storage tests verify the
  application contract: refusal, health surfacing, old-file readability,
  checksum-verified migration, and resumability.
- The matrix intentionally references focused test names. The authoritative
  release verification is the external task-loop run of the TM regression
  core, not selective execution of this list.
