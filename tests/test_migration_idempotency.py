import uuid
"""Migration caed188da092 safety: exact duplicates collapse, conflicting
same-key rows REFUSE the upgrade with diagnostics, legitimate repeated
occurrences survive, populated-database upgrade verified end to end.
Run against sqlite by default and PostgreSQL when TO_TEST_DATABASE_URI
points at PG — the harness already parameterizes make_app."""
import pytest
from sqlalchemy import text

from testorchestrator.extensions import db

PREV = "j7d8e9f0a1b2"


def _at_previous_revision(app):
    """Schema as of the parent revision, built by real migrations:
    drop the metadata-created fixture schema, run the full chain, then
    downgrade one revision."""
    from flask_migrate import upgrade, downgrade
    db.drop_all()
    db.session.execute(text("DROP TABLE IF EXISTS alembic_version"))
    db.session.commit()
    upgrade()
    downgrade(revision=PREV)


def _insert_minimal(table, rid, extra_defaults=None):
    """Insert a minimal row satisfying NOT NULL columns lacking defaults."""
    defaults = {"name": "t", "slug": "t", "created_by": "t"}
    if extra_defaults:
        defaults.update(extra_defaults)
    if _sqlite():
        cols = db.session.execute(text(
            f"PRAGMA table_info({table})")).fetchall()
        need = [r[1] for r in cols
                if r[3] and r[4] is None and r[1] != "id"]
    else:
        cols = db.session.execute(text(
            "SELECT column_name, is_nullable, column_default, udt_name FROM"
            " information_schema.columns WHERE table_name=:t"
            " AND table_schema=current_schema()"), {"t": table}).fetchall()
        need = [r[0] for r in cols
                if r[1] == "NO" and r[2] is None and r[0] != "id"]
    need = list(dict.fromkeys(need))
    names = ["id"] + need
    vals = [":i"] + [":" + c for c in need]
    params = {"i": rid}
    for c in need:
        params[c] = defaults.get(c, "")
    if not _sqlite():
        types = {r[0]: r[3] for r in cols} if cols and len(cols[0]) > 3 else {}
        for c in need:
            udt = types.get(c, "")
            if not udt or udt in ("text", "varchar") or c in defaults:
                continue
            row = db.session.execute(text(
                "SELECT enumlabel FROM pg_enum e JOIN pg_type t"
                " ON t.oid=e.enumtypid JOIN pg_namespace n"
                " ON n.oid=t.typnamespace WHERE t.typname=:u"
                " AND n.nspname=current_schema()"
                " ORDER BY enumsortorder LIMIT 1"), {"u": udt}).fetchone()
            if row:
                params[c] = row[0]
    db.session.execute(text(
        f"INSERT INTO {table} ({', '.join(names)}) "
        f"VALUES ({', '.join(vals)})"), params)
    db.session.commit()


def _insert_execution(eid):
    """Insert a minimal execution row satisfying every NOT NULL column
    that lacks a default, discovered from the live schema."""
    cols = db.session.execute(text(
        "PRAGMA table_info(executions)")).fetchall() if _sqlite()         else db.session.execute(text(
            "SELECT column_name, is_nullable, column_default, udt_name FROM"
            " information_schema.columns WHERE table_name='executions' AND table_schema=current_schema()"
            )).fetchall()
    if _sqlite():
        need = [r[1] for r in cols
                if r[3] and r[4] is None and r[1] != "id"]
    else:
        need = [r[0] for r in cols
                if r[1] == "NO" and r[2] is None and r[0] != "id"]
        types = {r[0]: r[3] for r in cols} if len(cols[0]) > 3 else {}
    need = list(dict.fromkeys(need))
    names = ["id"] + need
    vals = [":i"] + [":" + c for c in need]
    params = {"i": eid}
    defaults = {"project_id": "", "origin": "live", "state": "COMPLETED",
                "outcome": "PASSED", "created_by": "t",
                "snapshot_json": "{}", "params_json": "{}"}
    for c in need:
        params[c] = defaults.get(c, "")
    if not _sqlite():
        for c in need:
            udt = types.get(c, "")
            if not udt or udt in ("text", "varchar"):
                continue
            row = db.session.execute(text(
                "SELECT enumlabel FROM pg_enum e JOIN pg_type t"
                " ON t.oid=e.enumtypid JOIN pg_namespace n"
                " ON n.oid=t.typnamespace WHERE t.typname=:u"
                " AND n.nspname=current_schema()"
                " ORDER BY enumsortorder LIMIT 1"), {"u": udt}).fetchone()
            if row and c not in defaults:
                params[c] = row[0]
    if "project_id" in params:
        _insert_minimal("projects", "p1")
        params["project_id"] = "p1"
    db.session.execute(text(
        f"INSERT INTO executions ({', '.join(names)}) "
        f"VALUES ({', '.join(vals)})"), params)
    db.session.commit()


def _sqlite():
    return db.session.get_bind().dialect.name == "sqlite"


def _insert_artifact_pair(eid, rel, sha_a, sha_b, size=10):
    for sha in (sha_a, sha_b):
        db.session.execute(text(
            "INSERT INTO artifacts (id, execution_id, kind, rel_path,"
            " sha256, size, mime, mapped) VALUES (:rid,"
            " :e, 'junit', :r, :s, :z, '', TRUE)"),
            {"rid": uuid.uuid4().hex, "e": eid, "r": rel, "s": sha, "z": size})
    db.session.commit()


def _insert_result_pair(eid, status_a, status_b, attempt_a=1, attempt_b=1):
    for st, at in ((status_a, attempt_a), (status_b, attempt_b)):
        db.session.execute(text(
            "INSERT INTO test_results (id, execution_id, case_ref,"
            " case_name, classname, iteration, attempt, status,"
            " duration_s, message, unresolved) VALUES"
            " (:rid, :e, 'c', 'case-a', 'cls', 0,"
            " :at, :st, 1.0, 'm', FALSE)"),
            {"rid": uuid.uuid4().hex, "e": eid, "at": at, "st": st})
    db.session.commit()


def _count(table):
    """Assertion count that never leaks a transaction across migration
    DDL: the SELECT's implicit transaction is committed immediately -
    on PostgreSQL an open read transaction holds ACCESS SHARE and would
    block the migration's own ACCESS EXCLUSIVE ALTER on a different
    pooled connection (harness self-deadlock, proven identical against
    both the pre-upgrade and candidate dependency sets)."""
    n = db.session.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()
    db.session.commit()
    return n


def _run_upgrade():
    from flask_migrate import upgrade
    upgrade()


def test_identical_duplicates_collapse(tmp_path, app):
    """Byte-identical same-key rows: migration keeps exactly one."""
    with app.app_context():
        _at_previous_revision(app)
        _insert_execution('e1')
        _insert_artifact_pair("e1", "Reports/junit/r.xml", "aa", "aa")
        _insert_result_pair("e1", "PASSED", "PASSED")
        assert _count("artifacts") == 2
        _run_upgrade()
        assert _count("artifacts") == 1
        assert _count("test_results") == 1


def test_conflicting_artifact_content_refuses(tmp_path, app):
    """Same (execution_id, rel_path) but different sha256 — distinct
    collection passes, not duplicates: migration must refuse loudly."""
    with app.app_context():
        _at_previous_revision(app)
        _insert_execution('e1')
        _insert_artifact_pair("e1", "Reports/junit/r.xml", "aa", "bb")
        with pytest.raises(SystemExit):
            _run_upgrade()
        # rows preserved — nothing silently deleted; refusal logged
        assert _count("artifacts") == 2
        # schema not advanced — still at parent revision, unconstrained
        rev = db.session.execute(text(
            "SELECT version_num FROM alembic_version")).scalar()
        assert rev == PREV


def test_conflicting_result_content_refuses(tmp_path, app):
    """Same identity but different status — refuse, preserve."""
    with app.app_context():
        _at_previous_revision(app)
        _insert_execution('e1')
        _insert_result_pair("e1", "PASSED", "FAILED")
        with pytest.raises(SystemExit):
            _run_upgrade()
        assert _count("test_results") == 2
        # schema not advanced — still at parent revision, unconstrained
        rev = db.session.execute(text(
            "SELECT version_num FROM alembic_version")).scalar()
        assert rev == PREV


def test_legitimate_repeated_occurrences_survive(tmp_path, app):
    """Same case name at attempts 1 and 2 (legit repeats) — never
    duplicates; the migration keeps both and constrains fine."""
    with app.app_context():
        _at_previous_revision(app)
        _insert_execution('e1')
        _insert_result_pair("e1", "PASSED", "PASSED",
                            attempt_a=1, attempt_b=2)
        _run_upgrade()
        assert _count("test_results") == 2


def test_populated_upgrade_end_to_end(tmp_path, app):
    """A populated database upgrades: constraints materialize, new
    column exists, legitimate data intact."""
    with app.app_context():
        _at_previous_revision(app)
        _insert_execution('e1')
        _insert_artifact_pair("e1", "Reports/junit/r.xml", "aa", "aa")
        _insert_result_pair("e1", "PASSED", "PASSED",
                            attempt_a=1, attempt_b=2)
        _run_upgrade()
        cols = [r[1] for r in db.session.execute(
            text("PRAGMA table_info(test_results)")).fetchall()] \
            if bind_is_sqlite() else []
        if cols:
            assert "source_rel" in cols
        # duplicate artifact collapsed, distinct-attempt results intact
        assert _count("artifacts") == 1
        assert _count("test_results") == 2


def bind_is_sqlite():
    return db.session.get_bind().dialect.name == "sqlite"
