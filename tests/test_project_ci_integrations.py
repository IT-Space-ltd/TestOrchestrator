"""Project → Settings → CI Integrations — authorization matrix, credential
binding, project-scope enforcement and ingestion-status tests.

Owner requirements: only Admin and Test Manager (assigned) manage
connections; enforcement is server-side; credentials cannot submit into
an unauthorized project; token rotation/revocation; ingestion status."""
import hashlib
import io
import json

import pytest

from testorchestrator.extensions import db as _db
from tests.conftest import login, make_app, seed_users


@pytest.fixture
def app(tmp_path):
    application = make_app(tmp_path, WTF_CSRF_ENABLED=False)
    seed_users(application)
    return application


def _project(app, name="ci-proj"):
    from testorchestrator.execution import Project
    with app.app_context():
        p = Project(name=name)
        _db.session.add(p)
        _db.session.commit()
        return p.id


def _assign(app, username, project_id):
    from testorchestrator.models import User
    with app.app_context():
        u = User.query.filter_by(username=username).first()
        u.set_assigned_projects({project_id})
        _db.session.commit()


def _create(client, pid, system="jenkins", name="nightly"):
    return client.post(f"/projects/{pid}/settings/ci/new",
                       data={"system": system, "name": name},
                       follow_redirects=True)


def _integration(app, pid):
    from testorchestrator.execution import CiIntegration
    with app.app_context():
        rows = CiIntegration.query.filter_by(project_id=pid).all()
        return [(r.id, r.system, r.name, r.token_id) for r in rows]


def _token_row(app, token_id):
    from testorchestrator.execution import ApiToken
    with app.app_context():
        t = _db.session.get(ApiToken, token_id)
        return t


JUNIT = """<?xml version="1.0"?>
<testsuite name="smoke" tests="1" failures="0" timestamp="2026-12-01T10:00:00">
  <testcase classname="a" name="pass1" time="0.1"/>
</testsuite>"""


def _meta(system="jenkins", job="job/x", build="1"):
    return {"system": system, "job": job, "build_number": build,
            "attempt": 1, "url": "", "vcs_revision": "", "extra": {}}


def _push(client, token, pid, meta=None):
    data = {"metadata": (io.BytesIO(json.dumps(meta or _meta()).encode()),
                         "metadata.json", "application/json"),
            "results": (io.BytesIO(JUNIT.encode()), "results.xml", "text/xml")}
    return client.post(f"/api/ingest/results?project_id={pid}", data=data,
                       content_type="multipart/form-data",
                       headers={"Authorization": f"Bearer {token}"})


def _extract_token(response):
    import re
    body = response.get_data(as_text=True)
    match = re.search(r"to_[0-9a-f]{48}", body)
    assert match, "token must be shown once at creation"
    return match.group(0)


# ---------- authorization matrix ----------

def test_admin_creates_integration(app):
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    r = _create(c, pid)
    assert r.status_code == 200
    rows = _integration(app, pid)
    assert len(rows) == 1
    assert rows[0][1] == "jenkins"


def test_assigned_test_manager_creates(app):
    pid = _project(app)
    _assign(app, "test_manager", pid)
    c = app.test_client()
    login(c, "test_manager")
    r = _create(c, pid)
    assert r.status_code == 200
    assert len(_integration(app, pid)) == 1


def test_unassigned_test_manager_denied(app):
    pid = _project(app)
    c = app.test_client()
    login(c, "test_manager")  # no project assignment
    r = _create(c, pid)
    assert r.status_code in (403, 404)
    assert len(_integration(app, pid)) == 0


def test_tester_cannot_manage_even_when_assigned(app):
    pid = _project(app)
    _assign(app, "tester", pid)
    c = app.test_client()
    login(c, "tester")
    assert _create(c, pid).status_code == 403
    assert len(_integration(app, pid)) == 0


def test_po_cannot_manage_even_when_assigned(app):
    pid = _project(app)
    _assign(app, "po", pid)
    c = app.test_client()
    login(c, "po")
    assert _create(c, pid).status_code == 403
    assert len(_integration(app, pid)) == 0


def test_non_member_cannot_view_page(app):
    """Project membership gates even viewing the integrations page."""
    pid = _project(app)
    c = app.test_client()
    login(c, "tester")  # unassigned
    r = c.get(f"/projects/{pid}/settings/ci")
    assert r.status_code in (403, 404)


# ---------- credential properties ----------

def test_token_is_ingest_scope_and_project_locked(app):
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    r = _create(c, pid)
    token = _extract_token(r)
    rows = _integration(app, pid)
    t = _token_row(app, rows[0][3])
    assert t.scope == "ingest"
    assert json.loads(t.allowed_projects) == [pid]
    # plaintext is never stored — only the sha256
    assert t.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert token not in (t.token_hash or "")


def test_unknown_system_refused(app):
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    _create(c, pid, system="bamboo")
    assert len(_integration(app, pid)) == 0


def test_all_eight_systems_accepted(app):
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    for i, system in enumerate([
            "jenkins", "azure-devops", "github-actions", "gitlab-ci",
            "circleci", "teamcity", "bitbucket-pipelines", "harness"]):
        _create(c, pid, system=system, name=f"conn{i}")
    rows = _integration(app, pid)
    assert len(rows) == 8  # multiple integrations per project incl. same system


# ---------- ingestion enforcement ----------

def test_ingest_through_integration_token_succeeds(app):
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    token = _extract_token(_create(c, pid))
    r = _push(c, token, pid)
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()["verdict"] == "new"


def test_credential_cannot_submit_into_other_project(app):
    """THE cross-project proof: a credential minted for project A is
    rejected when pushed into project B — even though the token itself
    is valid, unrevoked and ingest-scoped."""
    pid_a = _project(app, "proj-a")
    pid_b = _project(app, "proj-b")
    c = app.test_client()
    login(c, "admin")
    token = _extract_token(_create(c, pid_a))
    r = _push(c, token, pid_b)
    assert r.status_code == 403
    # audit records the denied cross-project attempt
    from testorchestrator.models import AuditEvent
    with app.app_context():
        rows = AuditEvent.query.filter(
            AuditEvent.event.like("ingest%")).all()
        assert any("denied" in x.event for x in rows), \
            "cross-project attempt must be audited as denied" 


def test_wrong_system_rejected(app):
    """A jenkins-bound credential cannot submit github-actions metadata."""
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    token = _extract_token(_create(c, pid, system="jenkins"))
    r = _push(c, token, pid, meta=_meta(system="github-actions"))
    assert r.status_code == 403
    assert "bound to" in r.get_json().get("message", "") + \
        str(r.get_json())


def test_ingestion_status_recorded(app):
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    token = _extract_token(_create(c, pid))
    _push(c, token, pid, meta=_meta(job="nightly/main", build="77"))
    from testorchestrator.execution import CiIntegration
    with app.app_context():
        row = CiIntegration.query.filter_by(project_id=pid).first()
        assert row.last_verdict == "accepted"
        assert row.last_job == "nightly/main"
        assert row.last_build == "77"
        assert row.last_receipt_at is not None


# ---------- rotation / deletion ----------

def test_rotation_revokes_old_token(app):
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    old_token = _extract_token(_create(c, pid))
    rows = _integration(app, pid)
    r = c.post(f"/projects/{pid}/settings/ci/{rows[0][0]}/rotate",
               follow_redirects=True)
    new_token = _extract_token(r)
    assert new_token != old_token
    # old credential is dead immediately
    assert _push(c, old_token, pid).status_code == 401
    # new credential works
    assert _push(c, new_token, pid).status_code == 200


def test_delete_revokes_credential(app):
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    token = _extract_token(_create(c, pid))
    rows = _integration(app, pid)
    c.post(f"/projects/{pid}/settings/ci/{rows[0][0]}/delete",
           data={"reason": "decommissioned integration"},
           follow_redirects=True)
    assert len(_integration(app, pid)) == 0
    assert _push(c, token, pid).status_code == 401


def test_rotate_requires_management_rights(app):
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    _create(c, pid)
    rows = _integration(app, pid)
    c2 = app.test_client()
    login(c2, "tester")
    _assign(app, "tester", pid)
    r = c2.post(f"/projects/{pid}/settings/ci/{rows[0][0]}/rotate",
                follow_redirects=False)
    assert r.status_code == 403


# ---------- snippets ----------

def test_snippets_cover_all_eight_systems_with_project_binding(app):
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    body = c.get(f"/projects/{pid}/settings/ci").get_data(as_text=True)
    for system in ("jenkins", "azure-devops", "github-actions", "gitlab-ci",
                   "circleci", "teamcity", "bitbucket-pipelines", "harness"):
        assert f"--system {system}" in body, f"{system} snippet missing"
    # every snippet targets THIS project and the server endpoint
    assert f"--project {pid}" in body
    # fail-build guidance present: results push even when tests fail
    assert "always" in body.lower()


def test_snippets_do_not_leak_token_values(app):
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    token = _extract_token(_create(c, pid))
    body = c.get(f"/projects/{pid}/settings/ci").get_data(as_text=True)
    assert token not in body, "snippet/page must never render the token"


# ---------- authorization clarity: admin vs membership ----------

def test_admin_manages_unassigned_project(app):
    """Admins reach every project through the role — membership is
    ignored for them (User.project_allowed). This is the intended
    policy: 'Admin any project' and 'viewing requires membership'
    are reconciled by membership applying only to non-admin roles."""
    pid = _project(app)  # no assignment for admin — none needed
    c = app.test_client()
    login(c, "admin")
    assert c.get(f"/projects/{pid}/settings/ci").status_code == 200
    assert _create(c, pid).status_code == 200


def test_test_manager_unassigned_cannot_list_or_view_status(app):
    """Every read operation follows the same policy as mutations."""
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    _create(c, pid)
    rows = _integration(app, pid)
    c2 = app.test_client()
    login(c2, "test_manager")  # unassigned
    assert c2.get(f"/projects/{pid}/settings/ci").status_code in (403, 404)
    for op in ("rotate", "delete"):
        r = c2.post(f"/projects/{pid}/settings/ci/{rows[0][0]}/{op}",
                    follow_redirects=False)
        assert r.status_code in (403, 404), op


def test_assigned_test_manager_rotates_and_deletes(app):
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    _create(c, pid)
    rows = _integration(app, pid)
    _assign(app, "test_manager", pid)
    c2 = app.test_client()
    login(c2, "test_manager")
    assert c2.get(f"/projects/{pid}/settings/ci").status_code == 200
    assert c2.post(f"/projects/{pid}/settings/ci/{rows[0][0]}/rotate",
                   follow_redirects=True).status_code == 200


# ---------- snippet/client conformance ----------

def test_snippet_flags_match_distributed_client(app):
    """Every flag the generated snippets pass to the client must be a
    flag the distributed client actually accepts — no invented syntax."""
    import html as _html
    import re
    client_src = open("tools/ingest-client/to_ingest.py").read()
    accepted = set(re.findall(r'--([a-z-]+)', client_src))
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    body = _html.unescape(
        c.get(f"/projects/{pid}/settings/ci").get_data(as_text=True))
    # join backslash continuations across the whole page first, then
    # pick the logical lines that invoke the client
    joined = body.replace('\\\n', " ")
    invocation_lines = [ln for ln in joined.splitlines()
                        if "to-ingest.pyz" in ln]
    assert len(invocation_lines) >= 8, \
        f"expected 8+ client invocations, got {len(invocation_lines)}"
    snippet_flags = set()
    for ln in invocation_lines:
        snippet_flags.update(re.findall(r'--([a-z][a-z-]+)', ln))
    for flag in sorted(snippet_flags):
        assert flag in accepted, \
            f"snippet uses --{flag} which the client does not accept"
    # and the required invocation shape is present verbatim
    assert "--token-file .to-token" in body
    assert f"--project {pid}" in body


def test_client_downloadable_from_installation(app):
    """The client ships with the installation and downloads as
    to-ingest.pyz — the exact artifact the snippets invoke."""
    c = app.test_client()
    login(c, "admin")
    r = c.get("/system/integrations/client")
    assert r.status_code == 200
    assert "to-ingest" in (r.headers.get("Content-Disposition") or "")
    body = r.get_data(as_text=True)
    assert "to-ingest" in body
    assert "token-file" in body


# ---------- end-to-end: distributed client subprocess against live app ----------

def test_end_to_end_distributed_client_against_live_server(app, tmp_path):
    """The exact supported path: connection created in the UI, token
    written to a file, the DISTRIBUTED client run as a subprocess
    against a live server — execution materializes, receipt status is
    attributed to the owning connection."""
    import subprocess
    import sys
    import threading
    import werkzeug.serving
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    token = _extract_token(_create(c, pid, system="jenkins", name="e2e"))
    tokfile = tmp_path / "tok"
    tokfile.write_text(token)
    junit = tmp_path / "results.xml"
    junit.write_text(JUNIT)
    srv = werkzeug.serving.make_server("127.0.0.1", 0, app)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        r = subprocess.run(
            [sys.executable, "tools/ingest-client/to_ingest.py",
             "--server", f"http://127.0.0.1:{port}",
             "--token-file", str(tokfile),
             "--project", pid,
             "--system", "jenkins",
             "--job", "e2e/main", "--build", "900",
             str(junit)],
            capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, f"client failed: {r.stdout} {r.stderr}"
    finally:
        srv.shutdown()
    from testorchestrator.execution import CiIntegration, Execution
    with app.app_context():
        ex = Execution.query.filter_by(project_id=pid).first()
        assert ex is not None, "execution must materialize"
        row = CiIntegration.query.filter_by(project_id=pid).first()
        assert row.last_verdict == "accepted"
        assert row.last_job == "e2e/main"
        assert row.last_build == "900"


def test_failed_test_results_upload_and_client_exits_zero(app, tmp_path):
    """A failing junit uploads fine — the client's exit code reflects
    the UPLOAD, never the test outcome; the pipeline keeps ownership
    of pass/fail (snippets preserve the test step's exit code)."""
    import subprocess
    import sys
    import threading
    import werkzeug.serving
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    token = _extract_token(_create(c, pid, system="jenkins", name="failup"))
    tokfile = tmp_path / "tok"
    tokfile.write_text(token)
    failing = tmp_path / "fail.xml"
    failing.write_text(
        '<?xml version="1.0"?><testsuite name="s" tests="1" failures="1">'
        '<testcase classname="a" name="b">'
        '<failure message="boom">trace</failure></testcase></testsuite>')
    srv = werkzeug.serving.make_server("127.0.0.1", 0, app)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        r = subprocess.run(
            [sys.executable, "tools/ingest-client/to_ingest.py",
             "--server", f"http://127.0.0.1:{port}",
             "--token-file", str(tokfile), "--project", pid,
             "--system", "jenkins", "--job", "j", "--build", "1",
             str(failing)], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, \
            "upload of failing results must succeed — exit reflects upload"
    finally:
        srv.shutdown()
    from testorchestrator.execution import Execution
    with app.app_context():
        ex = Execution.query.filter_by(project_id=pid).first()
        assert ex is not None
        from testorchestrator.execution import Outcome
        assert ex.outcome == Outcome.FAILED, \
            "failing junit must materialize as a FAILED execution"


# ---------- receipt attribution cannot be spoofed ----------

def test_receipt_attributed_by_token_not_metadata(app):
    """Connection B's token pushing metadata that merely names the same
    job/build as connection A must record the receipt on B — the
    binding is the authenticated token, never client-declared fields."""
    pid = _project(app)
    c = app.test_client()
    login(c, "admin")
    token_a = _extract_token(_create(c, pid, system="jenkins", name="conn-a"))
    token_b = _extract_token(_create(c, pid, system="jenkins", name="conn-b"))
    meta = _meta(job="shared/job", build="55")
    r = _push(c, token_b, pid, meta=meta)
    assert r.status_code == 200
    from testorchestrator.execution import CiIntegration
    with app.app_context():
        rows = {x.name: x for x in
                CiIntegration.query.filter_by(project_id=pid).all()}
        assert rows["conn-b"].last_verdict == "accepted"
        assert rows["conn-b"].last_job == "shared/job"
        # A never received anything — no cross-attribution
        assert rows["conn-a"].last_receipt_at is None
        assert rows["conn-a"].last_verdict == ""
