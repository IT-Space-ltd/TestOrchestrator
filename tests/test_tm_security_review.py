"""Focused regression tests for the T103 application-security review."""

import pytest
from dulwich.objects import Blob, Tree

from testorchestrator.git_backend import GitBackendError, _export_tree


class _ObjectStore(dict):
    pass


def _tree_with_entry(name, mode=0o100644, data=b"payload"):
    blob = Blob()
    blob.data = data
    tree = Tree()
    tree.add(name, mode, blob.id)
    objects = _ObjectStore({blob.id: blob, tree.id: tree})
    return objects, tree


def test_dulwich_export_rejects_parent_directory_tree_entry(tmp_path):
    objects, tree = _tree_with_entry(b"../escaped.txt")
    destination = tmp_path / "checkout"
    destination.mkdir()

    with pytest.raises(GitBackendError, match="unsafe tree entry"):
        _export_tree(objects, tree, destination)

    assert not (tmp_path / "escaped.txt").exists()


def test_dulwich_export_accepts_ordinary_nested_entries(tmp_path):
    blob = Blob()
    blob.data = b"safe"
    nested = Tree()
    nested.add(b"case.py", 0o100644, blob.id)
    root = Tree()
    root.add(b"suites", 0o040000, nested.id)
    objects = _ObjectStore({blob.id: blob, nested.id: nested, root.id: root})
    destination = tmp_path / "checkout"
    destination.mkdir()

    _export_tree(objects, root, destination)

    assert (destination / "suites" / "case.py").read_bytes() == b"safe"


def test_case_selector_escapes_case_refs_in_generated_html():
    source = open("testorchestrator/static/js/case-selector.js",
                  encoding="utf-8").read()
    assert "${c}" not in source


def test_ldap_login_is_rate_limited_before_repeated_directory_binds(
        client, app, monkeypatch):
    from testorchestrator.extensions import db
    from testorchestrator.ldap_client import LdapError
    from testorchestrator.sso import SsoProvider
    import testorchestrator.sso_routes as sso_routes

    with app.app_context():
        provider = SsoProvider(
            type="ldap", name="AD", enabled=True,
            issuer="ldaps://ad.example.test",
            ldap_server_url="ldaps://ad.example.test",
            ldap_base_dn="dc=example,dc=test",
            ldap_user_attr="sAMAccountName")
        db.session.add(provider)
        db.session.commit()
        provider_id = provider.id

    calls = []

    def fail_bind(*args, **kwargs):
        calls.append(1)
        raise LdapError("bind rejected")

    monkeypatch.setattr(sso_routes, "_ldap_authenticate", fail_bind)
    path = f"/login/sso/ldap/{provider_id}"
    spellings = ["ldap-rate-limit-probe", "LDAP-RATE-LIMIT-PROBE",
                 "ldap-rate-limit-probe", "Ldap-Rate-Limit-Probe",
                 "ldap-rate-limit-probe", "LDAP-RATE-LIMIT-PROBE"]
    statuses = [
        client.post(path, data={"username": spelling, "password": "wrong"})
        .status_code
        for spelling in spellings
    ]
    assert statuses[:5] == [401] * 5
    assert statuses[5] == 429
    assert len(calls) == 5


def test_buildbot_materialization_refuses_symlink_escaping_artifact_root(
        app, tmp_path, monkeypatch):
    import os
    if os.name == "nt":
        pytest.skip("POSIX symlink regression")
    from types import SimpleNamespace
    from testorchestrator import buildbot_cfg
    import testorchestrator.dispatch as dispatch

    src = tmp_path / "artifact-root"
    src.mkdir()
    (src / "safe.txt").write_bytes(b"safe")
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"host-secret")
    (src / "evil.txt").symlink_to(outside)
    report_dir = tmp_path / "attempt" / "Reports"
    log_dir = tmp_path / "attempt" / "logs"
    monkeypatch.setattr(buildbot_cfg, "artifact_dir", lambda _eid: src)
    failures = []
    monkeypatch.setattr(
        dispatch, "_fail",
        lambda ex, kind, text: failures.append((kind, text)))

    ex = SimpleNamespace(id="ex-artifact", dispatch_id="7")
    ok = dispatch._materialize_buildbot_artifacts(
        ex, report_dir, log_dir, lambda data: data, 0)

    assert ok is False
    assert failures
    assert "escapes" in failures[0][1]
    assert not (report_dir / "evil.txt").exists()
    assert b"host-secret" not in (
        (report_dir / "evil.txt").read_bytes()
        if (report_dir / "evil.txt").exists() else b"")


def test_ci_token_secret_is_rendered_once_without_session_flash(
        client, login_as):
    import re
    login_as("admin")
    with client.session_transaction() as flask_session:
        flask_session.pop("_flashes", None)

    response = client.post("/system/integrations/tokens", data={
        "name": "security-review-token", "scope": "read",
        "expires_days": "30", "reason": "security review token issuance"})

    assert response.status_code == 200
    match = re.search(rb"to_[0-9a-f]{48}", response.get_data())
    assert match, "the one-time secret must remain visible in the POST response"
    with client.session_transaction() as flask_session:
        assert "_flashes" not in flask_session


def test_ci_ingest_token_secret_is_not_stored_in_session_flash(
        client, app, login_as):
    import re
    from testorchestrator.execution import Project
    from testorchestrator.extensions import db
    login_as("admin")
    with app.app_context():
        project = Project(name="ci-secret-session-probe")
        db.session.add(project)
        db.session.commit()
        project_id = project.id
    with client.session_transaction() as flask_session:
        flask_session.pop("_flashes", None)

    response = client.post(f"/projects/{project_id}/settings/ci/new", data={
        "system": "jenkins", "name": "security-review-ingest"})

    assert response.status_code == 200
    assert re.search(rb"to_[0-9a-f]{48}", response.get_data())
    with client.session_transaction() as flask_session:
        assert "_flashes" not in flask_session


def test_case_exchange_csv_neutralizes_spreadsheet_formula_cells(app):
    import csv
    import io
    from testorchestrator.extensions import db
    from testorchestrator.tm.import_routes import _csv_export_response
    from testorchestrator.tm.models import (TMProject, TMTestCase,
                                            TMTestCaseVersion)

    with app.app_context():
        project = TMProject(code="CSVSEC", name="CSV security",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.flush()
        case = TMTestCase(project_id=project.id, created_by="admin")
        case.identifier = project.next_identifier("TC")
        db.session.add(case)
        db.session.flush()
        db.session.add(TMTestCaseVersion(
            case_id=case.id, version=1, title="=2+5+cmd",
            author="admin", change_note="initial"))
        db.session.commit()

        body = _csv_export_response(project).get_data(as_text=True)

    row = next(csv.DictReader(io.StringIO(body)))
    assert row["title"] == "'=2+5+cmd"
