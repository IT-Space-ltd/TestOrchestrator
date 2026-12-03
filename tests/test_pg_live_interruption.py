"""Live PostgreSQL interruption/recovery proofs against a REAL server.

Gated by TO_TEST_PG_LIVE_URI — a base URI to a PostgreSQL server where the
role may CREATE DATABASE (test environment only, never committed). Each test
creates a uniquely-named scratch database (to_live_<uuid>) and drops exactly
that database in teardown — the cleanup cannot touch any other database.

These tests prove behavior the offline tests can only model:
1. mid-copy backend termination → rollback, no marker, retryable classification
2. commit-then-crash before status persistence → marker recovery → activation
3. marker matched + post-commit content tampering → activation refused
4. representative related-data migration with relationship/application checks
"""
import json
import os
import uuid

import pytest
from sqlalchemy import create_engine, text

pytestmark = pytest.mark.skipif(
    not os.environ.get("TO_TEST_PG_LIVE_URI"),
    reason="live PostgreSQL server not configured (TO_TEST_PG_LIVE_URI)")

ADMIN_URI = os.environ.get("TO_TEST_PG_LIVE_URI", "")


@pytest.fixture()
def scratch_db():
    """Uniquely-named scratch database; teardown drops exactly this one."""
    name = "to_live_" + uuid.uuid4().hex[:16]
    engine = create_engine(ADMIN_URI, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    from sqlalchemy.engine import make_url
    url = make_url(ADMIN_URI).set(database=name)
    yield name, url.render_as_string(hide_password=False)
    try:
        with engine.connect() as conn:
            conn.execute(text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = :n"), {"n": name})
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
    finally:
        engine.dispose()


def _scratch_app(tmp_path):
    from tests.conftest import make_app, seed_users
    from testorchestrator.extensions import db as _db
    app = make_app(tmp_path)
    with app.app_context():
        _db.create_all()
        seed_users(app)
    return app


def _target_form(target_uri):
    from sqlalchemy.engine import make_url
    url = make_url(target_uri)
    return {
        "host": url.host or "", "port": str(url.port or 5432),
        "database": url.database or "", "username": url.username or "",
        "password": url.password or "",
        "sslmode": url.query.get("sslmode", "require"),
        "sslrootcert": url.query.get("sslrootcert", ""),
    }


def _prepare(app, target_uri):
    """Save config, test, initialize — the UI-equivalent preparation."""
    from testorchestrator import pgmigrate
    pgmigrate.save_target_config(app, _target_form(target_uri))
    assert pgmigrate.test_connection(app)["ok"] is True
    result = pgmigrate.initialize_schema(app)
    assert result["alembic_head"] == pgmigrate.migration_head()


def _seed_related_data(app):
    """Representative related data across the major entity graphs —
    populated tables must be distinguishable from 0=0 count matches."""
    from testorchestrator.extensions import db as _db
    counts = {}

    def note(name, n=1):
        counts[name] = counts.get(name, 0) + n

    with app.app_context():
        from testorchestrator.execution import (ApiToken, Artifact, CiIntegration,
                                                Execution, ExecutionState, Outcome,
                                                Project, TestResult, WebhookEndpoint,
                                                utcnow)
        from testorchestrator.models import AuditEvent, Role, User
        from testorchestrator.sso import ExternalIdentity, SsoProvider
        import hashlib as hl
        import json as js

        # users incl. role variety + project membership
        users = User.query.all()
        admin = User.query.filter_by(username="admin").first()
        proj = Project(name="representative-proj")
        proj2 = Project(name="second-proj")
        _db.session.add_all([proj, proj2])
        _db.session.flush()
        tm = User.query.filter_by(username="test_manager").first()
        tm.set_assigned_projects({proj.id})
        note("users", 0)  # seed_users rows already exist — counted below
        # sso provider + external identity linked to a user
        prov = SsoProvider(type="oidc", name="rep-idp", enabled=True,
                           issuer="https://idp.example.com", client_id="c1",
                           directory_type="scim", directory_subject_attr="externalId")
        _db.session.add(prov)
        _db.session.flush()
        ei = ExternalIdentity(user_id=admin.id, issuer="https://idp.example.com",
                              subject="sub-123", email="admin@example.com")
        _db.session.add(ei)
        note("sso_providers"); note("external_identities")
        # api token + ci integration binding
        tok = ApiToken(name="ci:rep", scope="ingest",
                       token_hash=hl.sha256(b"to_rep").hexdigest(),
                       allowed_projects=js.dumps([proj.id]),
                       created_by="admin")
        _db.session.add(tok)
        _db.session.flush()
        ci = CiIntegration(project_id=proj.id, system="jenkins", name="rep-conn",
                           token_id=tok.id, created_by="admin",
                           last_job="job/x", last_build="5", last_verdict="accepted")
        _db.session.add(ci)
        note("api_tokens"); note("ci_integrations")
        # webhook endpoint
        _db.session.add(WebhookEndpoint(
            name="rep-hook", url="https://example.com/hook",
            events="completed,failed", secret_ref="", enabled=True))
        note("webhook_endpoints")
        # executions with results + artifact — the core measurement graph
        for i in range(3):
            ex = Execution(project_id=proj.id, origin="imported",
                           framework="ci-push", result_format="junit",
                           content_hash=hl.sha256(f"c{i}".encode()).hexdigest(),
                           provenance_json=js.dumps({"system": "jenkins",
                                                     "job": "job/x",
                                                     "build_number": str(i),
                                                     "attempt": 1}),
                           state=ExecutionState.COMPLETED,
                           outcome=Outcome.PASSED if i % 2 == 0 else Outcome.FAILED,
                           imported_by="token:ci:rep", imported_at=utcnow())
            _db.session.add(ex)
            _db.session.flush()
            for j in range(4):
                from testorchestrator.execution import CaseStatus
                _db.session.add(TestResult(
                    execution_id=ex.id, case_ref=f"tests/test_x.py::case{j}",
                    case_name=f"case{j}",
                    status=CaseStatus.PASSED if j else CaseStatus.FAILED,
                    duration_s=0.01 * j))
            note("executions")
        note("test_results", 0)
        # suites + entries: the versioned case-selection graph, linked to
        # the executions through suite_id.
        from testorchestrator.execution import (Collection, CollectionEntry,
                                                Plan, Suite, SuiteEntry)
        suite = Suite(project_id=proj.id, name="rep-suite",
                      content_hash=hl.sha256(b"suite").hexdigest())
        _db.session.add(suite)
        _db.session.flush()
        for order in range(3):
            _db.session.add(SuiteEntry(
                suite_id=suite.id, order=order,
                case_ref=f"tests/test_x.py::case{order}"))
        note("suites"); note("suite_entries", 3)
        # executions must reference the suite — exercising the FK path
        for ex in Execution.query.filter_by(project_id=proj.id).all():
            ex.suite_id = suite.id
        # collections + entries + a plan: the unified-test-tab graph
        coll = Collection(project_id=proj.id, name="rep-collection",
                          content_hash=hl.sha256(b"coll").hexdigest(),
                          created_by="admin")
        _db.session.add(coll)
        _db.session.flush()
        _db.session.add(CollectionEntry(collection_id=coll.id, order=0,
                                        suite_id=suite.id))
        note("collections"); note("collection_entries")
        _db.session.add(Plan(project_id=proj.id, name="rep-plan"))
        note("plans")
        _db.session.add(AuditEvent(username="admin", event="rep.seed",
                                   detail="representative data"))
        note("audit_events")
        _db.session.commit()
    return counts


def _target_counts(uri):
    engine = create_engine(uri)
    counts = {}
    with engine.connect() as conn:
        tables = conn.execute(text(
            "SELECT tablename FROM pg_tables WHERE schemaname='public'")).scalars().all()
        for t in tables:
            if t == "alembic_version":
                continue
            counts[t] = conn.execute(
                text(f'SELECT COUNT(*) FROM "{t}"')).scalar_one()
    engine.dispose()
    return counts


def _marker(uri):
    engine = create_engine(uri)
    with engine.connect() as conn:
        try:
            v = conn.execute(text(
                'SELECT "value" FROM settings WHERE "key" = :k'),
                {"k": "pg_migration_operation"}).scalar()
        except Exception:
            v = None
    engine.dispose()
    if isinstance(v, str):
        import json as _json
        try:
            return _json.loads(v)
        except (ValueError, TypeError):
            return v  # legacy bare-hex form
    return v


def test_live_interruption_before_commit_retryable(tmp_path, scratch_db):
    """Kill the copy backend mid-transaction against REAL PostgreSQL:
    the target must roll back completely — zero rows, no marker — and
    recovery must classify the operation retryable with maintenance lifted."""
    from testorchestrator import pgmigrate
    from testorchestrator.backup import maintenance_active
    name, target_uri = scratch_db
    app = _scratch_app(tmp_path)
    _seed_related_data(app)
    # volume in one table so the copy is genuinely in-flight when we kill it
    with app.app_context():
        from testorchestrator.extensions import db as _db
        from testorchestrator.models import AuditEvent
        _db.session.add_all([AuditEvent(username="admin", event="bulk",
                                        detail=str(i)) for i in range(5000)])
        _db.session.commit()
        _prepare(app, target_uri)
        pgmigrate.write_state(app, phase="initialized")
        pgmigrate.write_state(app, phase="migrating",
                              operation_id=uuid.uuid4().hex, progress={})
        uri = pgmigrate.target_uri(app)

        from testorchestrator.backup import _enter_maintenance
        _enter_maintenance(app, operation="postgresql-migration")

        import threading
        import time
        outcome = {}

        # Throttle through the progress callback so the copy is genuinely
        # mid-transaction when the backend is killed — a fixed delay races
        # with PostgreSQL committing small datasets in milliseconds.
        def slow_progress(**kw):
            time.sleep(0.05)

        def run_copy():
            with app.app_context():
                try:
                    pgmigrate._copy_data(app, uri, slow_progress)
                    outcome["result"] = "completed"
                except Exception as exc:
                    outcome["result"] = "failed"
                    outcome["error"] = str(exc)

        t = threading.Thread(target=run_copy)
        t.start()
        # terminate the copy backend while it is mid-transaction
        time.sleep(0.6)
        admin = create_engine(ADMIN_URI, isolation_level="AUTOCOMMIT")
        with admin.connect() as conn:
            conn.execute(text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = :n AND pid <> pg_backend_pid()"), {"n": name})
        admin.dispose()
        t.join(timeout=60)
        assert outcome.get("result") == "failed", \
            f"copy must fail when its backend is killed, got {outcome}"

        # genuine rollback evidence: zero rows in every table, no marker
        counts = _target_counts(target_uri)
        total = sum(counts.values())
        assert total == 0, f"rolled-back target must be empty, got {total}"
        assert _marker(target_uri) in (None, ""), \
            "no operation marker may survive a rolled-back transaction"

        st = pgmigrate.recover_interrupted_migration(app)
        assert st["phase"] == "failed"
        assert "rolled back" in st["error"] or "retried" in st["error"]
        assert st["target_partially_populated"] is False
        assert not maintenance_active(app), \
            "verifiably empty target must release maintenance for retry"


def test_live_commit_then_crash_recovery_activates(tmp_path, scratch_db):
    """The copy commits (marker present) but the process 'dies' before the
    migration state is persisted — state still says 'migrating'. Recovery
    must re-verify counts AND content, then permit activation."""
    from testorchestrator import pgmigrate
    name, target_uri = scratch_db
    app = _scratch_app(tmp_path)
    _seed_related_data(app)
    with app.app_context():
        _prepare(app, target_uri)
        op_id = uuid.uuid4().hex
        pgmigrate.write_state(app, phase="migrating", operation_id=op_id,
                              progress={})
        uri = pgmigrate.target_uri(app)
        verification = pgmigrate._copy_data(app, uri, lambda **kw: None)
        assert verification["mismatches"] == []
        assert verification["content_integrity"]["mismatches"] == []
        assert verification["content_integrity"]["checked"] > 30
        # CRASH: no write_state(phase=migrated) — state stays 'migrating'
        assert _marker(target_uri) == op_id, \
            "committed transaction must carry this operation's marker"

        st = pgmigrate.recover_interrupted_migration(app)
        assert st["phase"] == "migrated"
        assert st["verification"]["operation_marker"] == "matched"
        assert st["verification"]["recovered_after_interruption"] is True
        assert st["verification"]["content_integrity"]["mismatches"] == []
        # activation now succeeds — the recovered target is proven
        monkeypatch_env = pgmigrate.target_fingerprint(app)
        pgmigrate.write_state(app, target_fingerprint=monkeypatch_env)
        pgmigrate.activate(app)
        assert pgmigrate.read_state(app)["phase"] == "activation-pending-restart"


def test_live_marker_matched_but_tampered_content_blocked(tmp_path, scratch_db):
    """Owner scenario: marker matches, counts match — but a cell was altered
    post-commit. Content integrity must catch what counts cannot: recovery
    failed, activation refused, target preserved, maintenance held."""
    from testorchestrator import pgmigrate
    from testorchestrator.backup import _enter_maintenance, maintenance_active
    name, target_uri = scratch_db
    app = _scratch_app(tmp_path)
    _seed_related_data(app)
    with app.app_context():
        _prepare(app, target_uri)
        op_id = uuid.uuid4().hex
        pgmigrate.write_state(app, phase="migrating", operation_id=op_id,
                              progress={})
        uri = pgmigrate.target_uri(app)
        pgmigrate._copy_data(app, uri, lambda **kw: None)
        # post-commit tampering: same row count, different content
        engine = create_engine(target_uri)
        with engine.begin() as conn:
            conn.execute(text(
                "UPDATE users SET display_name = 'TAMPERED' WHERE username = 'admin'"))
        engine.dispose()
        counts = _target_counts(target_uri)
        assert counts["users"] >= 1  # count unchanged — tampering invisible to counts

        _enter_maintenance(app, operation="postgresql-migration")
        st = pgmigrate.recover_interrupted_migration(app)
        assert st["phase"] == "failed"
        assert st["target_partially_populated"] is True
        assert "integrity" in st["error"]
        assert maintenance_active(app), "maintenance must be held for review"
        ci = st["verification"]["content_integrity"]
        assert "users" in ci["mismatches"]
        # activation impossible from the failed state
        with pytest.raises(pgmigrate.MigrationError):
            pgmigrate.activate(app)
        # and the target is preserved — no destructive cleanup happened
        counts_after = _target_counts(target_uri)
        assert counts_after["users"] == counts["users"]


def test_live_representative_migration_with_relationship_checks(tmp_path, scratch_db):
    """Representative related-data migration: populated tables are
    distinguished from 0=0 count matches, cross-table relationships resolve
    in the target, and application-level reads (dashboard queries, password
    verification, project scoping) behave identically post-copy."""
    from testorchestrator import pgmigrate
    name, target_uri = scratch_db
    app = _scratch_app(tmp_path)
    _seed_related_data(app)
    with app.app_context():
        _prepare(app, target_uri)
        uri = pgmigrate.target_uri(app)
        verification = pgmigrate._copy_data(app, uri, lambda **kw: None)

    # populated-table evidence — the seeded graphs must show up as nonzero
    tables = verification["tables"]
    populated = {t: c for t, c in tables.items() if c["source"] > 0}
    empty = {t: c for t, c in tables.items() if c["source"] == 0}
    for expected in ("users", "projects", "executions", "test_results",
                     "sso_providers", "external_identities", "api_tokens",
                     "ci_integrations", "webhook_endpoints", "audit_events",
                     "suites", "suite_entries", "collections",
                     "collection_entries", "plans"):
        assert expected in populated, \
            f"{expected} must be POPULATED — 0=0 matches are not copy evidence"
    assert len(populated) >= 10, \
        f"only {len(populated)} populated tables — not representative"
    # honest record: how many tables are still empty (0=0 not evidence)
    verification_summary = {
        "populated_tables": len(populated),
        "empty_tables": len(empty),
        "total_rows": verification["row_count"],
        "content_integrity_checked": verification["content_integrity"]["checked"],
    }
    print("representativeness:", json.dumps(verification_summary))

    # relationship checks in the TARGET: joins resolve exactly as in source
    engine = create_engine(target_uri)
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT count(*) FROM test_results tr JOIN executions e "
            "ON tr.execution_id = e.id WHERE e.project_id IN "
            "(SELECT id FROM projects WHERE name = 'representative-proj')"
        )).scalar_one()
        assert rows == 12, f"execution→results join must resolve, got {rows}"
        linked = conn.execute(text(
            "SELECT count(*) FROM external_identities ei JOIN users u "
            "ON ei.user_id = u.id WHERE u.username = 'admin'")).scalar_one()
        assert linked == 1
        bound = conn.execute(text(
            "SELECT count(*) FROM ci_integrations ci JOIN api_tokens t "
            "ON ci.token_id = t.id WHERE t.scope = 'ingest'")).scalar_one()
        assert bound == 1
        # suite graph: executions reference the suite; entries resolve in order
        linked_suite = conn.execute(text(
            "SELECT count(*) FROM executions e JOIN suites s "
            "ON e.suite_id = s.id WHERE s.name = 'rep-suite'")).scalar_one()
        assert linked_suite == 3, f"execution→suite FK must resolve, got {linked_suite}"
        entries = conn.execute(text(
            "SELECT count(*) FROM suite_entries se JOIN suites s "
            "ON se.suite_id = s.id WHERE s.name = 'rep-suite'")).scalar_one()
        assert entries == 3
        # collection graph: collection entry references the suite
        coll_link = conn.execute(text(
            "SELECT count(*) FROM collection_entries ce "
            "JOIN collections c ON ce.collection_id = c.id "
            "JOIN suites s ON ce.suite_id = s.id "
            "WHERE c.name = 'rep-collection'")).scalar_one()
        assert coll_link == 1, "collection→suite relationship must survive migration"
        # case_ref consistency: suite entry case_refs match test_result case_refs
        overlap = conn.execute(text(
            "SELECT count(*) FROM suite_entries se JOIN test_results tr "
            "ON se.case_ref = tr.case_ref")).scalar_one()
        assert overlap >= 3, f"case_ref graph broken: {overlap}"
        # application-level: membership JSON survived canonically
        tm_projects = conn.execute(text(
            "SELECT allowed_projects FROM users WHERE username = 'test_manager'"
        )).scalar_one()
        assert proj_in(tm_projects, conn), "membership must reference the project"
        # password hash transferred verbatim — login would succeed post-cutover
        ph = conn.execute(text(
            "SELECT password_hash FROM users WHERE username = 'admin'")).scalar_one()
        assert ph.startswith("$argon2"), "password hash must survive canonically"
    engine.dispose()


def proj_in(allowed_projects_json, conn):
    ids = json.loads(allowed_projects_json or "[]")
    row = conn.execute(text(
        "SELECT id FROM projects WHERE name = 'representative-proj'")).scalar_one()
    return str(row) in [str(x) for x in ids]


def test_live_inflight_write_blocks_migration_start(tmp_path, scratch_db):
    """A writer already inside a SQLite write transaction when migration
    starts must prevent the quiesce — loudly, without partial state —
    proven against a real initialized PG target (reflection precedes the
    lock, so this needs a live target to reach the quiesce path)."""
    import sqlite3
    from testorchestrator import pgmigrate
    name, target_uri = scratch_db
    app = _scratch_app(tmp_path)
    with app.app_context():
        _prepare(app, target_uri)
        uri = app.config["SQLALCHEMY_DATABASE_URI"]
        path = pgmigrate.sqlite_database_path(uri)
        writer = sqlite3.connect(str(path), timeout=5)
        writer.execute("BEGIN IMMEDIATE")
        writer.execute(
            "INSERT INTO settings (key, value) VALUES ('inflight-probe', '1')")
        try:
            with pytest.raises(pgmigrate.MigrationError) as excinfo:
                pgmigrate._copy_data(app, target_uri, lambda **kw: None)
            msg = str(excinfo.value).lower()
            assert "quiesce" in msg or "write" in msg, \
                f"expected quiesce refusal, got: {excinfo.value}"
        finally:
            writer.rollback()
            writer.close()
        # and the target stays pristine — no partial copy happened
        counts = _target_counts(target_uri)
        assert sum(counts.values()) == 0
