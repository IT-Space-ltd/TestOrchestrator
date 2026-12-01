"""CI ingestion endpoint — contract tests (Jenkins slice batch 1).

Guardrails per owner decision: write-only ingest scope, rate+size caps,
idempotent identity, instant revocation, audit trail. Auto-confirm:
ingest pushes never wait for human preview."""
import hashlib
import io
import json

import pytest

from testorchestrator import create_app
from testorchestrator.extensions import db as _db


@pytest.fixture()
def app(tmp_path):
    from tests.conftest import make_app
    app = make_app(tmp_path, WTF_CSRF_ENABLED=False)
    with app.app_context():
        _db.create_all()
    return app


def _token(app, scope="ingest", projects=None):
    from testorchestrator.execution import ApiToken
    raw = "to_testtoken123"
    row = ApiToken(name="ci", scope=scope,
                   token_hash=hashlib.sha256(raw.encode()).hexdigest(),
                   allowed_projects=json.dumps(projects or []))
    _db.session.add(row)
    _db.session.commit()
    return raw


def _project(app, name="ingest-proj"):
    from testorchestrator.execution import Project
    p = Project(name=name)
    _db.session.add(p)
    _db.session.commit()
    return p.id


JUNIT = """<?xml version="1.0"?>
<testsuite name="smoke" tests="2" failures="0" timestamp="2026-12-01T10:00:00">
  <testcase classname="a" name="pass1" time="0.1"/>
  <testcase classname="a" name="pass2" time="0.2"/>
</testsuite>"""

META = {"system": "jenkins", "job": "demo/main", "build_number": "42",
        "attempt": 1, "url": "https://ci.example/42",
        "vcs_revision": "abc123", "extra": {}}


def _post(client, token, meta=None, junit=JUNIT, project_id="x"):
    data = {"metadata": (io.BytesIO(json.dumps(meta or META).encode()),
                         "metadata.json", "application/json")}
    if junit is not None:
        data["results"] = (io.BytesIO(junit.encode()), "results.xml",
                           "text/xml")
    return client.post(f"/api/ingest/results?project_id={project_id}",
                       data=data, content_type="multipart/form-data",
                       headers={"Authorization": f"Bearer {token}"})


def test_requires_auth(app):
    c = app.test_client()
    assert _post(c, "to_wrong").status_code == 401


def test_read_scope_rejected(app):
    with app.app_context():
        pid = _project(app)
        tok = _token(app, scope="read")
    c = app.test_client()
    r = _post(c, tok, project_id=pid)
    assert r.status_code == 403


def test_happy_path_creates_execution_with_provenance(app):
    with app.app_context():
        pid = _project(app)
        tok = _token(app)
    c = app.test_client()
    r = _post(c, tok, project_id=pid)
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert body["verdict"] in ("new", "duplicate", "supplement", "ambiguous")
    with app.app_context():
        from testorchestrator.execution import Execution
        ex = Execution.query.filter_by(project_id=pid).one()
        prov = json.loads(ex.provenance_json)
        assert prov["system"] == "jenkins"
        assert prov["job"] == "demo/main"
        assert prov["build_number"] == "42"
        assert ex.origin == "imported"


def test_identical_repush_is_duplicate_not_new_execution(app):
    with app.app_context():
        pid = _project(app)
        tok = _token(app)
    c = app.test_client()
    r1 = _post(c, tok, project_id=pid)
    r2 = _post(c, tok, project_id=pid)
    assert r2.get_json()["verdict"] == "duplicate"
    with app.app_context():
        from testorchestrator.execution import Execution
        assert Execution.query.filter_by(project_id=pid).count() == 1


def test_new_attempt_is_new_execution(app):
    with app.app_context():
        pid = _project(app)
        tok = _token(app)
    c = app.test_client()
    _post(c, tok, project_id=pid)
    m2 = dict(META, attempt=2)
    r2 = _post(c, tok, meta=m2, project_id=pid)
    assert r2.get_json()["verdict"] == "new"
    with app.app_context():
        from testorchestrator.execution import Execution
        assert Execution.query.filter_by(project_id=pid).count() == 2


def test_project_outside_token_scope_rejected(app):
    with app.app_context():
        pid = _project(app)
        other = _project(app, "other")
        tok = _token(app, projects=[other])
    c = app.test_client()
    assert _post(c, tok, project_id=pid).status_code == 403


def test_revoked_token_stops_working(app):
    with app.app_context():
        pid = _project(app)
        tok = _token(app)
    c = app.test_client()
    assert _post(c, tok, project_id=pid).status_code == 200
    with app.app_context():
        from testorchestrator.execution import ApiToken, utcnow
        row = ApiToken.query.first()
        row.revoked_at = utcnow()
        _db.session.commit()
    assert _post(c, tok, project_id=pid).status_code == 401


def test_bad_metadata_rejected_loudly(app):
    with app.app_context():
        pid = _project(app)
        tok = _token(app)
    c = app.test_client()
    bad = dict(META)
    del bad["system"]
    r = _post(c, tok, meta=bad, project_id=pid)
    assert r.status_code == 400
    assert "system" in r.get_json()["message"]


def test_unknown_ci_system_rejected(app):
    with app.app_context():
        pid = _project(app)
        tok = _token(app)
    c = app.test_client()
    r = _post(c, tok, meta=dict(META, system="bamboo"), project_id=pid)
    assert r.status_code == 400


def test_status_only_endpoint(app):
    with app.app_context():
        pid = _project(app)
        tok = _token(app)
    c = app.test_client()
    r = c.post(f"/api/ingest/status?project_id={pid}",
               json={"system": "jenkins", "job": "demo/main",
                     "build_number": "43", "attempt": 1,
                     "status": "failed-before-publication"},
               headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200
    # status rows never create executions
    with app.app_context():
        from testorchestrator.execution import Execution
        assert Execution.query.filter_by(project_id=pid).count() == 0


def test_audit_trail_written(app):
    with app.app_context():
        pid = _project(app)
        tok = _token(app)
    c = app.test_client()
    _post(c, tok, project_id=pid)
    with app.app_context():
        from testorchestrator.models import AuditEvent as AuditLog
        rows = AuditLog.query.filter(
            AuditLog.event.like("ingest%")).all()
        assert rows, "ingestion must be audit-logged"


def test_csrf_enabled_bearer_still_works(tmp_path):
    """The endpoint is bearer-only — no cookies, no CSRF. Regression:
    the blueprint must be csrf-exempt or real API clients get 400s."""
    from tests.conftest import make_app
    app = make_app(tmp_path)  # CSRF left ENABLED on purpose
    with app.app_context():
        _db.create_all()
        from testorchestrator.execution import ApiToken, Project
        p = Project(name="csrf-probe")
        _db.session.add(p)
        raw = "to_csrfprobe"
        _db.session.add(ApiToken(
            name="cx", scope="ingest", allowed_projects="[]",
            token_hash=hashlib.sha256(raw.encode()).hexdigest()))
        _db.session.commit()
        pid = p.id
    c = app.test_client()
    r = _post(c, raw, project_id=pid)
    assert r.status_code == 200,         f"bearer-only ingest must not require CSRF (got {r.status_code})"



def test_pushed_results_materialize_as_terminal_execution(app):
    """Owner-visible defect: ingested executions stayed QUEUED/NONE husks
    — parse results were discarded — so reports counted nothing. A pushed
    junit must land exactly like an imported one: terminal state,
    aggregate outcome, timestamps, per-case rows, evidence artifacts."""
    with app.app_context():
        pid = _project(app)
        token = _token(app)
    c = app.test_client()
    r = _post(c, token, project_id=pid)
    assert r.status_code == 200
    exid = r.get_json()["execution_id"]
    with app.app_context():
        from testorchestrator.execution import (Artifact, Execution,
                                                TestResult)
        ex = _db.session.get(Execution, exid)
        assert ex.state.name == "COMPLETED", \
            f"ingested execution must be terminal, got {ex.state}"
        assert ex.outcome.name in ("PASSED", "FAILED", "ERROR"), \
            f"outcome must reflect the results, got {ex.outcome}"
        assert ex.finished_at is not None, \
            "terminal executions carry finish timestamps — trends count on them"
        cases = TestResult.query.filter_by(execution_id=exid).all()
        assert len(cases) >= 2, \
            f"per-case rows must materialize, got {len(cases)}"
        artifacts = Artifact.query.filter_by(execution_id=exid).all()
        assert artifacts, "evidence artifacts must exist for the pushed xml"


def test_ingested_execution_visible_in_trends_counting(app):
    """The report layer must count ingested runs — the owner's empty
    charts/tables were the visible symptom of the husk defect."""
    with app.app_context():
        pid = _project(app)
        token = _token(app)
    c = app.test_client()
    assert _post(c, token, project_id=pid).status_code == 200
    with app.app_context():
        from testorchestrator.execution import Execution, ExecutionState
        terminal = Execution.query.filter_by(
            project_id=pid, state=ExecutionState.COMPLETED).count()
        assert terminal == 1, \
            "trends count terminal logical runs — ingestion must produce one"


def test_ingest_rewinds_rollup_watermark(app):
    """End-to-end wiring proof for the ingestion write path: a backfilled
    push whose junit timestamps precede the rollup watermark must still be
    counted in trend reports — permanently, not just after manual repair."""
    client = app.test_client()
    with app.app_context():
        pid = _project(app)
        token = _token(app)
    from testorchestrator.reporting.rollup import (refresh_report_rollups,
                                                   WATERMARK_KEY)
    from testorchestrator import settings as settings_mod
    from testorchestrator.reporting.queries import trend_report
    from testorchestrator.models import User
    from datetime import timezone
    with app.app_context():
        settings_mod.set(WATERMARK_KEY, "2027-06-01T00:00:00")
        _db.session.commit()
    meta = dict(META, build_number="100")
    r = _post(client, token, meta=meta, project_id=pid)
    assert r.status_code in (200, 201), r.get_data(as_text=True)
    with app.app_context():
        while refresh_report_rollups():
            pass
        from testorchestrator.models import Role
        admin = User(username="adm", display_name="a", role=Role.ADMIN,
                     must_change_password=False)
        admin.set_password("x" * 12)
        _db.session.add(admin)
        _db.session.commit()
        rep = trend_report(admin, {"days": "3650"}, tz=timezone.utc)
        assert rep["total"] == 1
        assert any(row["day"] == "2026-12-01" for row in rep["rows"])
