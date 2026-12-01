# PG18 full backend suite — rerun at corrected commit

- Tested commit: e6512f895ec06a81ce34605f86bc3d4e47feb160 (branch feature/2.8.0-backlog; includes e6512f89 PG fixture/portability fixes)
- Command: TO_TEST_DATABASE_URI=postgresql+psycopg://to_test@10.97.0.144:5432/to_test .venv/bin/python -m pytest tests/ -v --ignore=tests/e2e-ui --ignore=tests/test_reports_browser.py --ignore=tests/test_licence_browser.py --ignore=tests/test_infra_controls_browser.py --tb=short -ra
- PostgreSQL: 18.6 on multipass VM to-pg (10.97.0.144:5432)
- Python: 3.12.3, venv .venv (repo); key deps: SQLAlchemy 2.x, psycopg 3, Flask 3.x
- Result: 1473 passed, 29 failed, 30 skipped, 0 errors in 1319.60s
- Every test ran against PostgreSQL via per-test schema lifecycle (tests/conftest.py) — the entire suite exercised PG, not sqlite.
- Comparison baseline: initial run evidence/pg18-full-suite-2026-12-01-initial (30 failed/327 errors — errors were VM OOM fallout)
