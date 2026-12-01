# Browser-environment error reconciliation (2026-12-01)

Owner item 1: every one of the 16 serial-run errors reconciled by test ID
against the pw-venv results.

## Reconciliation — all 16 serial errors map to pw-venv PASS

| test id | serial (.venv) | pw-venv |
|---|---|---|
| test_licence_browser.py::test_activate_via_licence_page | ERROR (playwright browsers absent) | PASSED |
| test_licence_browser.py::test_admin_licence_page | ERROR | PASSED |
| test_licence_browser.py::test_licence_page_renders_activation_form | ERROR | PASSED |
| test_licence_browser.py::test_login_shows_unsupported_notice | ERROR | PASSED |
| test_licence_browser.py::test_protected_route_auth_gated_not_licence_gated | ERROR | PASSED |
| test_licence_browser.py::test_queue_resume_is_post_only | ERROR | PASSED |
| test_licence_browser.py::test_renewal_and_login_flow | ERROR | PASSED |
| test_licence_browser.py::test_session_survives_missing_licence | ERROR | PASSED |
| test_reports_browser.py::test_export_buttons_render_and_post_with_csrf[chromium] | ERROR | PASSED |
| test_reports_browser.py::test_filter_bar_narrow_layout_single_column[chromium] | ERROR | PASSED |
| test_reports_browser.py::test_filter_bar_uniform_readable_layout[chromium] | ERROR | PASSED |
| test_reports_browser.py::test_filter_builder_rows_present_on_comparison[chromium] | ERROR | PASSED |
| test_reports_browser.py::test_plotly_chart_renders_in_browser[chromium] | ERROR | PASSED |
| test_reports_browser.py::test_reports_page_renders_chart_container[chromium] | ERROR | PASSED |
| test_reports_browser.py::test_shared_definition_visible_to_other_users[chromium] | ERROR | PASSED |
| test_reports_browser.py::test_share_link_anonymous_is_denied_and_signed_in_flow[chromium] | ERROR | PASSED |

Zero unexplained discrepancies. Root cause of the serial errors: playwright
browser binaries are not installed for .venv (they are test tooling, kept
out of the product venv by design); the canonical browser environment is
pw-venv. The browser binaries had additionally been cleaned from
~/.cache/ms-playwright since the previous session — reinstalled, pinned
here as a stability requirement for future runs.

## The five skips — all conditional, none environmental noise

All five are in test_infra_controls_browser.py and share one skip reason:
`disposable preview :39995 not running` — the module is skipif-gated on a
live disposable preview instance (line 16: pytestmark skipif not
_preview_reachable()). These tests require a running preview arrangement
that is not part of the default checkpoint; they skip honestly rather than
pass vacuously. Running them requires starting the disposable preview —
tracked as part of the e2e/installed-instance arrangements, not hidden.

## Unambiguous combined result going forward

`scripts/run-checkpoint-suites.sh` produces a two-leg result with zero
ambiguity: serial in .venv with browser files EXCLUDED (no environmental
errors at all), browser suites in pw-venv as the canonical leg, combined
CHECKPOINT-SUITES-GREEN/NOT-GREEN verdict, both logs preserved. Exit code
nonzero if either leg fails.
