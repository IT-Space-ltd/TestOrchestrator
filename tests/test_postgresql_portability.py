"""Static/dialect-level PostgreSQL portability tests.

These tests do not claim live PostgreSQL verification. They pin the portable
SQL shapes and error/path handling that can be tested without a server or
driver.
"""

from datetime import datetime, timezone

import pytest
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import OperationalError

import testorchestrator.dbcompat as dbcompat
from testorchestrator.dbcompat import (datetime_bound,
                                       is_lock_contention_error, json_text,
                                       sqlite_database_path)
from testorchestrator.execution import Execution


def _compiled(expr, dialect):
    return str(expr.compile(dialect=dialect,
                            compile_kwargs={"literal_binds": True}))


def test_json_text_compiles_sqlite_and_postgresql_shapes(monkeypatch):
    monkeypatch.setattr(dbcompat, "dialect_name", lambda: "postgresql")
    pg_expr = json_text(Execution.snapshot_json, "source_target", "framework")
    pg_sql = _compiled(pg_expr, postgresql.dialect())
    assert "CAST" in pg_sql and "JSONB" in pg_sql
    assert "-> 'source_target'" in pg_sql
    assert "->> 'framework'" in pg_sql
    assert "json_extract" not in pg_sql

    monkeypatch.setattr(dbcompat, "dialect_name", lambda: "sqlite")
    sqlite_expr = json_text(Execution.snapshot_json, "source_target", "framework")
    sqlite_sql = _compiled(sqlite_expr, sqlite.dialect())
    assert "json_extract" in sqlite_sql
    assert "$.source_target.framework" in sqlite_sql


def test_dispatch_capacity_json_compiles_for_postgresql(app, monkeypatch):
    from testorchestrator.dispatch import _active_procs_subquery
    from testorchestrator.execution import Runner
    monkeypatch.setattr(dbcompat, "dialect_name", lambda: "postgresql")
    with app.app_context():
        subquery = _active_procs_subquery(Runner(id="r1", name="r1"), "excluded")
        sql = str(subquery.compile(dialect=postgresql.dialect(),
                                   compile_kwargs={"literal_binds": True}))
    assert "run_config" in sql and "parallel" in sql
    assert "JSONB" in sql and "CAST" in sql
    assert "json_extract" not in sql


class _PgError(Exception):
    def __init__(self, message, sqlstate):
        super().__init__(message)
        self.sqlstate = sqlstate


@pytest.mark.parametrize("sqlstate", ["40001", "40P01", "55P03"])
def test_postgresql_lock_sqlstates_are_transient(sqlstate):
    orig = _PgError("database error", sqlstate)
    exc = OperationalError("statement", {}, orig)
    assert is_lock_contention_error(exc)


def test_unrelated_database_errors_are_not_swallowed():
    exc = OperationalError("statement", {}, Exception("syntax error"))
    assert not is_lock_contention_error(exc)
    assert is_lock_contention_error(
        OperationalError("statement", {}, Exception("database is locked")))


def test_sqlite_database_path_parsing_and_non_sqlite_rejection():
    assert str(sqlite_database_path("sqlite:////tmp/to.db")) == "/tmp/to.db"
    assert str(sqlite_database_path("sqlite:///var/to.db")) == "var/to.db"
    assert sqlite_database_path("sqlite:///:memory:") is None
    assert sqlite_database_path("postgresql+psycopg://u:p@example/db") is None
    assert sqlite_database_path("not a uri") is None


def test_datetime_bound_matches_dialect(monkeypatch):
    aware = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    monkeypatch.setattr(dbcompat, "dialect_name", lambda: "sqlite")
    sqlite_value = datetime_bound(aware)
    assert sqlite_value.tzinfo is None
    assert sqlite_value.isoformat() == "2026-01-02T03:04:05"
    monkeypatch.setattr(dbcompat, "dialect_name", lambda: "postgresql")
    pg_value = datetime_bound(aware)
    assert pg_value.tzinfo is not None
    assert pg_value.utcoffset().total_seconds() == 0
    naive_pg = datetime_bound(datetime(2026, 1, 2, 3, 4, 5))
    assert naive_pg.tzinfo is not None
    from datetime import timedelta
    offset_aware = datetime(2026, 1, 2, 5, 4, 5,
                            tzinfo=timezone(timedelta(hours=2)))
    monkeypatch.setattr(dbcompat, "dialect_name", lambda: "sqlite")
    assert datetime_bound(offset_aware).isoformat() == "2026-01-02T03:04:05"


def test_json_text_sqlite_behavior_remains_unchanged(app):
    """Live SQLite regression: nested extraction still returns stored values."""
    from testorchestrator.extensions import db
    from testorchestrator.execution import Project
    import json
    with app.app_context():
        from testorchestrator.execution import Suite
        project = Project(name="JsonPortable")
        db.session.add(project); db.session.flush()
        suite = Suite(id="s1", project_id=project.id, name="s1")
        db.session.add(suite); db.session.flush()
        execution = Execution(
            project_id=project.id, suite_id="s1",
            snapshot_json=json.dumps({"source_target": {"framework": "pytest"}}),
            created_by="tester")
        db.session.add(execution); db.session.commit()
        value = db.session.query(json_text(
            Execution.snapshot_json, "source_target", "framework")).filter_by(
                id=execution.id).scalar()
        assert value == "pytest"


def _pg_live_uri():
    import os
    uri = os.environ.get("TO_TEST_DATABASE_URI", "")
    return uri if uri.startswith("postgresql") else None


@pytest.mark.skipif(not _pg_live_uri(),
                    reason="TO_TEST_DATABASE_URI does not point at PostgreSQL")
def test_migration_chain_completes_on_live_postgresql(tmp_path):
    """Live-PG regression for the external_identities defect class: alembic
    upgrade head must complete on a real PostgreSQL — sqlite tolerates FK
    type mismatches (users.id Integer vs user_id String) that PG rejects.
    Uses a scratch database per run; never the shared test database."""
    import os
    import psycopg
    from sqlalchemy.engine import make_url
    url = make_url(_pg_live_uri())
    scratch = f"to_migrcheck_{os.getpid()}"
    conn = psycopg.connect(host=url.host, port=url.port or 5432,
                           dbname=url.database, user=url.username,
                           password=url.password, autocommit=True)
    conn.execute(f"DROP DATABASE IF EXISTS {scratch}")
    conn.execute(f"CREATE DATABASE {scratch}")
    conn.close()
    try:
        uri = (f"postgresql+psycopg://{url.username}:{url.password}"
               f"@{url.host}:{url.port or 5432}/{scratch}")
        env = dict(os.environ, TO_DATABASE_URI=uri,
                   TO_INSTANCE_DIR=str(tmp_path / "inst"),
                   PYTHONPATH=os.getcwd())
        import subprocess, sys
        r = subprocess.run([sys.executable, "-m", "testorchestrator",
                            "db-upgrade"], env=env, capture_output=True,
                           text=True, timeout=600)
        assert r.returncode == 0, (r.stdout[-400:] + r.stderr[-400:])
        conn = psycopg.connect(host=url.host, port=url.port or 5432,
                               dbname=scratch, user=url.username,
                               password=url.password)
        stamp = conn.execute("select version_num from alembic_version").fetchone()[0]
        n_tables = conn.execute(
            "select count(*) from pg_tables where schemaname='public'").fetchone()[0]
        ei = conn.execute(
            "select data_type from information_schema.columns where"
            " table_name='external_identities' and column_name='user_id'").fetchone()
        conn.close()
        assert stamp  # at head — exact head verified by chain-integrity tests
        assert n_tables > 30
        assert ei and ei[0] == "integer"
    finally:
        conn = psycopg.connect(host=url.host, port=url.port or 5432,
                               dbname=url.database, user=url.username,
                               password=url.password, autocommit=True)
        conn.execute(f"DROP DATABASE IF EXISTS {scratch}")
        conn.close()
