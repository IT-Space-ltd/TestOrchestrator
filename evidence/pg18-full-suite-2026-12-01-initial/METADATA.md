# PG18 full backend suite — initial in-flight run archive

archive_time_utc: 2026-12-01T10:36:53Z
branch_head_at_archive: 8214ee75602c4d059efc1758dd9bac6b633d3f27
branch_head_subject: Substantiate type-affinity at identity-linking lifecycle level on pre-fix sqlite
working_tree_status: only this untracked evidence archive at archive time; no tracked source modifications
pytest_process_pid: 2602934
pytest_process_state_at_archive: Sl (final pytest summary already emitted; intentionally sent SIGTERM afterwards to release database connections)
log_sha256: 0ddf94b32f781643a33f84e917d5aef0cabe3c2ce0e9a345bc66fdbeda88bacf

## Commit attribution
The pytest process was already running when this session resumed; it was not duplicated.
Process start observed by ps: 2026-12-01 11:22:20 +0100.
Commits 03b422f6 and 8214ee75 were created after that start but touch only docs/postgresql-support-policy.md.
Therefore the executable application/test code under test is tree-equivalent across 91cfba1c, 03b422f6 and 8214ee75; the archive is attributed to code commit 91cfba1c, with branch head 8214ee75 distinguished as the integration head.

## Command actually observed
.venv/bin/python -m pytest tests/ -v --ignore=tests/e2e-ui --ignore=tests/test_reports_browser.py --ignore=tests/test_licence_browser.py --ignore=tests/test_infra_controls_browser.py --tb=short -ra
Environment: TO_TEST_DATABASE_URI=postgresql+psycopg://to_test:<redacted-test-password>@10.97.0.144:5432/to_test
Wrapper redirected stdout/stderr to /tmp/pg-suite-pg18.log and was intended to append PGSUITE-DONE rc=$?.

## Python/dependency environment
python: Python 3.12.3
pip_freeze_file: pip-freeze.txt

## PostgreSQL server
PostgreSQL 18.6 (Ubuntu 18.6-0ubuntu0.26.04.1) on x86_64-pc-linux-gnu, compiled by gcc (Ubuntu 15.2.0-16ubuntu1) 15.2.0, 64-bit.
At the first metadata capture the server was still shutting down after the VM OOM event; after an immediate stop/start recovery of the disposable test cluster, the version query above succeeded.

## Completion caveat
The log contains the pytest final summary, but the pytest process did not exit promptly because dozens of python threads remained sleeping and one child process was unreaped/zombie. After archiving, SIGTERM released the stuck client; the wrapper appended PGSUITE-DONE rc=143. That rc records the intentional termination of the hung process, not a pytest exit code. The client-side hang and server-side OOM are triage findings.
