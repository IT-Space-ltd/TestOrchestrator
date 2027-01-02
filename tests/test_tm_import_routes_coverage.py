"""Behavioral coverage for CSV and extension import/export routes."""

import csv
import io
import json
from types import SimpleNamespace

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, ElectronicSignature, User
from testorchestrator.tm import extension_svc, import_routes
from testorchestrator.tm.keyword_svc import (keyword_names_of_version,
                                             replace_version_keywords)
from testorchestrator.tm.models import (
    TMCaseRelationType, TMKeyword, TMProject, TMProjectStatus, TMStep,
    TMSuite, TMTestCase, TMTestCaseRelation, TMTestCaseVersion)
from testorchestrator.tm.relation_svc import RelationError
from testorchestrator.tm.repo_svc import RepositoryError
from tests.conftest import login
from tests.tm_import_route_helpers import (
    add_member, confirm_payload, grant_tm_access, make_case, make_project,
    make_relation, make_suite, preview_payload)


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


@pytest.fixture
def admin_client(client):
    login(client, "admin")
    return client


def _upload_preview(client, project_id, content=b"title\nA case\n",
                    policy="create", format_key="csv", filename="cases.csv"):
    return client.post(
        f"/tm/projects/{project_id}/spec/import",
        data={"stage": "preview", "policy": policy, "format": format_key,
              "csvfile": (io.BytesIO(content), filename)},
        content_type="multipart/form-data")


def _parse_row(**values):
    return import_routes._parse_case_row(values)


def test_csv_cells_and_keyword_escaping_roundtrip():
    assert import_routes._csv_export_cell(None) == ""
    assert import_routes._csv_export_cell("ordinary") == "ordinary"
    assert import_routes._csv_export_cell(12) == "12"
    for prefix in ("=", "+", "-", "@", "\t", "\r"):
        assert import_routes._csv_export_cell(prefix + "x") == "'" + prefix + "x"

    escaped = import_routes._escape_keyword_name(r"comma\,and\slash")
    assert escaped == r"comma\\\,and\\slash"
    names = import_routes._split_keyword_names(
        "alpha\\,beta,gamma\\\\,delta\\")
    assert names == ["alpha,beta", "gamma\\", "delta\\"]
    assert import_routes._split_keyword_names("") == [""]


def test_case_export_row_relations_signatures_and_csv_response(app):
    with app.app_context():
        project_id = make_project("XCSV", "CSV export project")
        suite_id = make_suite(project_id, "Exported suite")
        first = make_case(project_id, title="=formula title", suite_id=suite_id)
        second = make_case(project_id, title="Related target", suite_id=suite_id)
        make_relation(project_id, first["id"], second["id"])
        version = db.session.get(TMTestCaseVersion, first["version_id"])
        db.session.add(TMStep(version_id=version.id, order=0,
                              action="Open form", expected="Form is shown"))
        keyword = TMKeyword(project_id=project_id, name="comma,key",
                            description="")
        db.session.add(keyword)
        db.session.flush()
        replace_version_keywords(db.session.get(TMProject, project_id),
                                 version, [keyword.id])
        signer = User.query.filter_by(username="admin").one()
        db.session.add(ElectronicSignature(
            signer_user_id=signer.id, signer_username="admin",
            signer_printed_name="Administrator", meaning="approved",
            action="test-sign", object_type="case", object_id=first["id"],
            object_version="1", object_identifier=first["identifier"],
            project_id=project_id, content_hash="a" * 64,
            auth_method="password"))
        db.session.add(ElectronicSignature(
            signer_user_id=signer.id, signer_username="admin",
            signer_printed_name="Administrator", meaning="obsolete",
            action="test-sign", object_type="case", object_id=first["id"],
            object_version="0", object_identifier=first["identifier"],
            project_id=project_id, content_hash="b" * 64,
            auth_method="password"))
        db.session.commit()

        project = db.session.get(TMProject, project_id)
        case = db.session.get(TMTestCase, first["id"])
        exported = import_routes._case_export_row(case)
        assert exported[0] == first["identifier"]
        assert exported[1] == "Exported suite"
        assert exported[2] == "=formula title"
        assert "Open form | Form is shown" in exported[6]
        assert exported[11] == "comma\\,key"
        assert exported[12] == f"depends_on:{second['identifier']}"
        assert import_routes._case_relations_export(case) == exported[12]

        signature_values = import_routes._case_signature_export_values(case)
        assert signature_values[0] == "approved"
        assert signature_values[1] == "Administrator (admin)"
        assert signature_values[2]
        assert signature_values[3] == "a" * 64
        rows = import_routes._case_export_dicts(project, suite_id)
        assert len(rows) == 2
        assert rows[0]["signature_meanings"] == "approved"

        response = import_routes._csv_export_response(project, suite_id)
        body = response.get_data(as_text=True)
        assert response.mimetype == "text/csv"
        assert "XCSV-cases.csv" in response.headers["Content-Disposition"]
        assert "signature_content_hashes" in body
        assert "'=formula title" in body
        assert "comma\\,key" in body

        rows_without_suite = import_routes._case_export_dicts(
            project, "missing-suite")
        assert rows_without_suite == []
        unsigned = db.session.get(TMTestCase, second["id"])
        assert import_routes._case_signature_export_values(unsigned) == [
            "", "", "", ""]
        no_version = SimpleNamespace(version_row=lambda _number=None: None)
        assert import_routes._case_signature_export_values(no_version) == [
            "", "", "", ""]


def test_case_export_row_tolerates_missing_suite_and_version(app):
    with app.app_context():
        project_id = make_project("XEMP", "Empty export project")
        project = db.session.get(TMProject, project_id)
        case = TMTestCase(project_id=project_id,
                          identifier=project.next_identifier("TC"),
                          owner="", created_by="admin")
        db.session.add(case)
        db.session.commit()
        values = import_routes._case_export_row(case)
        assert values[:7] == [case.identifier, "", "", "", "", "", ""]
        assert values[11:] == ["", "", ""]


def test_extension_format_lookup_is_fault_isolated(monkeypatch):
    def broken(_kind):
        raise RuntimeError("extension registry unavailable")

    monkeypatch.setattr(extension_svc, "extension_contributions", broken)
    assert import_routes.extension_import_formats() == {}
    assert import_routes.extension_export_formats() == {}

    monkeypatch.setattr(extension_svc, "extension_contributions",
                        lambda kind: {kind: {"label": "enabled"}})
    assert import_routes.extension_import_formats() == {
        "import_formats": {"label": "enabled"}}
    assert import_routes.extension_export_formats() == {
        "export_formats": {"label": "enabled"}}


def test_safe_download_component_boundaries():
    assert import_routes._safe_download_component(
        '../unsafe name?.csv') == "unsafe-name-.csv"
    assert import_routes._safe_download_component("") == "export"
    assert import_routes._safe_download_component("---") == "export"
    assert len(import_routes._safe_download_component("x" * 100)) == 80


def _install_extension_invoke(monkeypatch, failures_as_false=True):
    monkeypatch.setattr(extension_svc, "service_for",
                        lambda key, actor_username=None: {
                            "key": key, "actor": actor_username})

    def invoke(_key, _description, callback):
        try:
            return True, callback()
        except ValueError:
            if failures_as_false:
                return False, None
            raise

    monkeypatch.setattr(extension_svc, "invoke_extension", invoke)


def _export_contribution(exporter):
    return {"extension": "fake", "format": "lines", "exporter": exporter,
            "content_type": "text/plain", "file_extension": ".lines"}


def test_extension_export_response_validates_stream_contract(app, monkeypatch):
    _install_extension_invoke(monkeypatch)
    project = SimpleNamespace(id="project-1", code="XEXT")
    user = SimpleNamespace(username="admin")

    with app.test_request_context():
        response = import_routes._extension_export_response(
            project, _export_contribution(
                lambda _service, **_kwargs: "plain text"),
            None, user)
        assert response.status_code == 200
        assert response.get_data(as_text=True) == "plain text"
        assert response.mimetype == "text/plain"
        assert response.headers["Content-Disposition"].endswith(
            "XEXT-cases.lines")

        custom = import_routes._extension_export_response(
            project, _export_contribution(
                lambda _service, **_kwargs: {
                    "content": b"bytes", "content_type": "application/x-test",
                    "filename": "../unsafe name.bin"}),
            None, user)
        assert custom.mimetype == "application/x-test"
        assert custom.headers["Content-Disposition"].endswith(
            "unsafe-name.bin")

        for bad_result in ({}, {"content": object()}):
            failed = import_routes._extension_export_response(
                project, _export_contribution(
                    lambda _service, result=bad_result, **_kwargs: result),
                None, user)
            assert failed.status_code == 302
            assert "/spec/import" in failed.headers["Location"]

        large = import_routes._extension_export_response(
            project, _export_contribution(
                lambda _service, **_kwargs:
                {"content": b"x" * (50 * 1024 * 1024 + 1)}),
            None, user)
        assert large.status_code == 302

    monkeypatch.setattr(extension_svc, "invoke_extension",
                        lambda _key, _description, _callback: (False, None))
    with app.test_request_context():
        failed = import_routes._extension_export_response(
            project, _export_contribution(
                lambda _service, **_kwargs: b"never reached"),
            None, user)
        assert failed.status_code == 302


def test_parse_steps_case_rows_and_csv_errors(monkeypatch):
    steps = import_routes._parse_step_lines(
        " open | shown\n\naction only\n a | b | c\n")
    assert steps == [
        {"action": "open", "expected": "shown"},
        {"action": "action only", "expected": ""},
        {"action": "a", "expected": "b | c"}]

    row = import_routes._parse_case_row({
        "title": "  Imported title  ", "importance": "unexpected",
        "execution_type": "bogus", "keywords": "one\\,two,three\\",
        "relations": "depends_on:EXT-TC-0001; related_to:EXT-TC-0002",
        "estimated_minutes": " 12 "})
    assert row["title"] == "Imported title"
    assert row["importance"] == "medium"
    assert row["execution_type"] == "manual"
    assert row["keywords"] == ["one,two", "three\\"]
    assert row["keywords_present"] is True
    assert row["relations"] == [
        "depends_on:EXT-TC-0001", "related_to:EXT-TC-0002"]
    assert row["relations_present"] is True
    assert row["script_links_present"] is False

    minimal = import_routes._parse_case_row({"title": "Minimal"})
    assert minimal["keywords_present"] is False
    assert minimal["relations_present"] is False
    with pytest.raises(RepositoryError, match="script_links must be a JSON array"):
        import_routes._parse_case_row(
            {"title": "Bad links", "script_links": "not-json"})

    rows, errors = import_routes.parse_cases_csv(
        "title,script_links\nValid,\nBad,not-json\n,\n")
    assert [item["title"] for item in rows] == ["Valid"]
    assert any("script_links must be a JSON array" in item
               for item in errors)
    assert any("missing title" in item for item in errors)

    rows, errors = import_routes.parse_cases_csv("not-title\nvalue\n")
    assert rows == []
    assert errors == ["CSV must carry a header row with at least the title column."]

    def broken_reader(*_args, **_kwargs):
        raise csv.Error("malformed csv")

    monkeypatch.setattr(import_routes.csv, "DictReader", broken_reader)
    rows, errors = import_routes.parse_cases_csv("title\nvalue\n")
    assert rows == []
    assert errors == ["CSV parse error: malformed csv"]


def test_plan_import_classifies_duplicate_policies(app):
    with app.app_context():
        project_id = make_project("XPLN", "Import policy project")
        existing = make_case(project_id, title="Existing")
        project = db.session.get(TMProject, project_id)
        rows = [{"identifier": existing["identifier"]},
                {"identifier": "missing-identifier"},
                {"identifier": ""}]
        assert [item["action"] for item in
                import_routes.plan_import(project, rows, "skip")] == [
            "skip", "create", "create"]
        assert [item["action"] for item in
                import_routes.plan_import(project, rows, "update")] == [
            "update", "create", "create"]
        assert [item["action"] for item in
                import_routes.plan_import(project, rows, "create")] == [
            "create", "create", "create"]
        update_item = import_routes.plan_import(
            project, rows[:1], "update")[0]
        assert update_item["case"].identifier == existing["identifier"]


def test_atomic_import_creates_suite_steps_keywords_and_relations(app):
    with app.app_context():
        project_id = make_project("XCRT", "Atomic create project")
        project = db.session.get(TMProject, project_id)
        rows = [
            _parse_row(identifier="EXT-TC-0001", suite="Imported suite",
                       title="Prerequisite", steps="open | shown",
                       keywords="alpha\\,beta,gamma",
                       estimated_minutes="not-a-number"),
            _parse_row(identifier="EXT-TC-0002", suite="Imported suite",
                       title="Dependent", steps="run | done",
                       relations="depends_on:EXT-TC-0001"),
        ]
        report = import_routes.apply_import_report(
            project, import_routes.plan_import(project, rows, "create"),
            "admin")
        db.session.commit()
        assert report == {"created": 2, "updated": 0, "skipped": 0,
                          "relations": 1, "relation_errors": []}
        cases = TMTestCase.query.filter_by(project_id=project_id).order_by(
            TMTestCase.identifier).all()
        assert [case.identifier for case in cases] == [
            "XCRT-TC-0001", "XCRT-TC-0002"]
        assert db.session.get(TMSuite, cases[0].suite_id).name == \
            "Imported suite"
        assert cases[0].estimated_minutes is None
        first_version = cases[0].version_row()
        assert first_version.author == "admin"
        assert first_version.change_note == "imported"
        assert [(step.order, step.action, step.expected)
                for step in first_version.steps] == [
            (0, "open", "shown")]
        assert keyword_names_of_version(first_version) == [
            "alpha,beta", "gamma"]
        relation = TMTestCaseRelation.query.one()
        assert relation.case_id == cases[1].id
        assert relation.related_case_id == cases[0].id
        assert relation.relation_type == TMCaseRelationType.DEPENDS_ON


def test_update_import_preserves_history_keywords_and_minutes_fallback(app):
    with app.app_context():
        project_id = make_project("XUPD", "Import update project")
        made = make_case(project_id, title="Original")
        project = db.session.get(TMProject, project_id)
        keyword = TMKeyword(project_id=project_id, name="kept", description="")
        db.session.add(keyword)
        db.session.flush()
        source_version = db.session.get(TMTestCaseVersion, made["version_id"])
        replace_version_keywords(project, source_version, [keyword.id])
        db.session.commit()

        row = _parse_row(identifier=made["identifier"], title="Updated once",
                         estimated_minutes="bad")
        report = import_routes.apply_import_report(
            project, import_routes.plan_import(project, [row], "update"),
            "admin")
        assert report["updated"] == 1
        db.session.commit()
        case = db.session.get(TMTestCase, made["id"])
        assert case.current_version == 2
        assert case.estimated_minutes is None
        assert case.version_row(1).title == "Original"
        assert case.version_row().title == "Updated once"
        assert case.version_row().change_note == "imported update"
        assert keyword_names_of_version(case.version_row()) == ["kept"]

        replacement = _parse_row(identifier=made["identifier"],
                                 title="Updated twice", keywords="fresh")
        import_routes.apply_import_report(
            project, import_routes.plan_import(project, [replacement], "update"),
            "admin")
        db.session.commit()
        db.session.expire(case)
        assert case.current_version == 3
        assert keyword_names_of_version(case.version_row()) == ["fresh"]
        assert TMKeyword.query.filter_by(project_id=project_id,
                                         name="fresh").count() == 1

        cleared = _parse_row(identifier=made["identifier"],
                             title="Updated clear", keywords="")
        import_routes.apply_import_report(
            project, import_routes.plan_import(project, [cleared], "update"),
            "admin")
        db.session.commit()
        db.session.expire(case)
        assert keyword_names_of_version(case.version_row()) == []
        assert import_routes.apply_import(
            project, import_routes.plan_import(project, [], "create"),
            "admin") == (0, 0, 0)


def test_import_relation_validation_duplicates_and_error_chains(app):
    with app.app_context():
        project_id = make_project("XREL", "Import relation project")
        first = make_case(project_id, title="First relation case")
        second = make_case(project_id, title="Second relation case")
        project = db.session.get(TMProject, project_id)
        first_case = db.session.get(TMTestCase, first["id"])
        second_case = db.session.get(TMTestCase, second["id"])

        relation_type, identifier = import_routes._parse_import_relation_spec(
            "depends_on:XREL-TC-0001")
        assert relation_type == TMCaseRelationType.DEPENDS_ON
        assert identifier == "XREL-TC-0001"
        for invalid in ("", "depends_on", ":XREL-TC-0001", "depends_on:"):
            with pytest.raises(RelationError, match="invalid relation"):
                import_routes._parse_import_relation_spec(invalid)
        with pytest.raises(RelationError, match="Unknown relation type"):
            import_routes._parse_import_relation_spec("unknown:XREL-TC-0001")

        targets = {first["identifier"]: first_case,
                   second["identifier"]: second_case}
        seen = set()
        assert import_routes._create_import_relation(
            project, targets, seen, first_case,
            f"depends_on:{second['identifier']}", "admin") is True
        db.session.flush()
        assert import_routes._create_import_relation(
            project, targets, seen, first_case,
            f"depends_on:{second['identifier']}", "admin") is False
        with pytest.raises(RelationError, match="was not found"):
            import_routes._create_import_relation(
                project, targets, seen, first_case,
                "depends_on:missing", "admin")

        row = {"identifier": first["identifier"],
               "relations": [f"depends_on:{second['identifier']}"]}
        assert import_routes._apply_import_row_relations(
            project, targets, set(), row, first_case, "admin") == 0
        bad_row = {"identifier": first["identifier"],
                   "title": "First", "relations": ["depends_on:missing"]}
        empty_seen = set()
        with pytest.raises(RelationError, match="relation target") as raised:
            import_routes._apply_import_row_relations(
                project, targets, empty_seen, bad_row, first_case, "admin")
        assert first["identifier"] in raised.value.message


def test_apply_import_relations_second_pass_and_atomic_failure(app):
    with app.app_context():
        project_id = make_project("XATM", "Atomic relation project")
        project = db.session.get(TMProject, project_id)
        valid = _parse_row(identifier="EXT-A", title="Valid A")
        broken = _parse_row(identifier="EXT-B", title="Broken B",
                            relations="depends_on:missing")
        atomic_plan = import_routes.plan_import(
            project, [valid, broken], "create")
        with pytest.raises(RelationError, match="EXT-B"):
            import_routes.apply_import_report(project, atomic_plan, "admin")
        db.session.rollback()
        assert TMTestCase.query.filter_by(project_id=project_id).count() == 0

        rows = [_parse_row(identifier="EXT-A", title="Valid A"),
                _parse_row(identifier="EXT-B", title="Valid B",
                           relations="depends_on:EXT-A")]
        case_by_row = {}
        for row in rows:
            case_by_row[id(row)] = import_routes._create_import_case(
                project, row, "admin")
        created, errors = import_routes._apply_import_relations(
            project, rows, case_by_row, "admin")
        assert (created, errors) == (1, [])
        db.session.rollback()


def test_import_route_permission_visibility_readonly_and_stage_validation(
        admin_client, app):
    with app.app_context():
        project_id = make_project("XPER", "Permissioned import project")
        closed_id = make_project("XCLS", "Closed import project",
                                 status=TMProjectStatus.CLOSED)
        add_member(project_id, "tester", "tester")
        grant_tm_access("tester")
        grant_tm_access("po")

    login(admin_client, "tester")
    assert admin_client.get(
        f"/tm/projects/{project_id}/spec/import").status_code == 403
    assert admin_client.get(
        f"/tm/projects/{project_id}/spec/export").status_code == 403

    login(admin_client, "po")
    assert admin_client.get(
        f"/tm/projects/{project_id}/spec/import").status_code == 404
    assert admin_client.get(
        f"/tm/projects/{project_id}/spec/export").status_code == 404

    login(admin_client, "admin")
    assert admin_client.get(
        f"/tm/projects/{closed_id}/spec/import").status_code == 403
    form = admin_client.get(f"/tm/projects/{project_id}/spec/import")
    assert form.status_code == 200
    assert "Download current cases as a template" in form.get_data(as_text=True)
    assert admin_client.post(
        f"/tm/projects/{project_id}/spec/import",
        data={"stage": "unknown"}).status_code == 200
    assert admin_client.post(
        f"/tm/projects/{project_id}/spec/import",
        data={"stage": "confirm", "payload": "not-json"}).status_code == 400


def test_preview_requires_file_supported_format_and_carries_counts(
        admin_client, app):
    with app.app_context():
        project_id = make_project("XPRE", "Preview import project")
        make_case(project_id, title="Already present")

    missing = admin_client.post(
        f"/tm/projects/{project_id}/spec/import", data={"stage": "preview"},
        follow_redirects=True)
    assert missing.status_code == 200
    assert "Choose an import file." in missing.get_data(as_text=True)

    unsupported = _upload_preview(
        admin_client, project_id, format_key="unknown", filename="cases.txt")
    assert unsupported.status_code == 302

    csv_body = (
        "identifier,title,steps\n"
        "XPRE-TC-0001,Existing update,x | y\n"
        ",New create,a | b\n"
    ).encode()
    update = _upload_preview(admin_client, project_id, csv_body,
                             policy="update")
    assert update.status_code == 200
    page = update.get_data(as_text=True)
    assert "1</strong> to update" in page
    assert "1</strong> to create" in page
    payload = json.loads(preview_payload(update))
    assert payload["policy"] == "update"
    assert [row["title"] for row in payload["rows"]] == [
        "Existing update", "New create"]

    skip = _upload_preview(admin_client, project_id, csv_body, policy="skip")
    assert "1</strong> to skip" in skip.get_data(as_text=True)


def test_route_confirm_relation_failure_is_atomic(admin_client, app):
    with app.app_context():
        project_id = make_project("XROL", "Atomic route project")
    content = (
        "identifier,title,relations\n"
        "EXT-A,Valid row,\n"
        "EXT-B,Bad relation,depends_on:missing\n"
    ).encode()
    preview = _upload_preview(admin_client, project_id, content)
    response = admin_client.post(
        f"/tm/projects/{project_id}/spec/import",
        data={"stage": "confirm", "payload": preview_payload(preview)},
        follow_redirects=True)
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "Import failed — nothing was imported (atomic)" in page
    assert "missing" in page
    with app.app_context():
        assert TMTestCase.query.filter_by(project_id=project_id).count() == 0
        assert AuditEvent.query.filter_by(event="tm.spec.imported").count() == 0


def test_route_confirm_generic_failure_is_atomic(admin_client, app, monkeypatch):
    with app.app_context():
        project_id = make_project("XGEN", "Generic failure project")
    row = _parse_row(title="Would import")
    payload = confirm_payload([row])

    def broken_apply(*_args, **_kwargs):
        raise RuntimeError("database write failed")

    monkeypatch.setattr(import_routes, "apply_import_report", broken_apply)
    response = admin_client.post(
        f"/tm/projects/{project_id}/spec/import",
        data={"stage": "confirm", "payload": payload}, follow_redirects=True)
    assert response.status_code == 200
    assert "Import failed — nothing was imported (atomic)." in \
        response.get_data(as_text=True)
    with app.app_context():
        assert TMTestCase.query.filter_by(project_id=project_id).count() == 0


def test_route_confirm_reports_warning_relation_errors(admin_client, app,
                                                       monkeypatch):
    with app.app_context():
        project_id = make_project("XWRN", "Warning import project")
    row = _parse_row(title="Warning row")
    monkeypatch.setattr(
        import_routes, "apply_import_report",
        lambda _project, _plan, _user: {
            "created": 1, "updated": 0, "skipped": 0, "relations": 0,
            "relation_errors": ["one", "two", "three", "four", "five"]})
    response = admin_client.post(
        f"/tm/projects/{project_id}/spec/import",
        data={"stage": "confirm", "payload": confirm_payload([row])},
        follow_redirects=True)
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "relation problems: one; two; three; four" in page
    assert "five" not in page


def test_export_requires_permission_and_writes_audit(admin_client, app):
    with app.app_context():
        project_id = make_project("XAUD", "Audited export project")
        suite_id = make_suite(project_id, "Audit suite")
        make_case(project_id, title="Audited export case", suite_id=suite_id)

    response = admin_client.get(
        f"/tm/projects/{project_id}/spec/export?suite={suite_id}")
    assert response.status_code == 200
    with app.app_context():
        events = AuditEvent.query.filter_by(event="tm.spec.exported").all()
        assert len(events) == 1
        assert "XAUD" in events[0].detail
        assert "csv" in events[0].detail
        assert f"suite {suite_id}" in events[0].detail


def test_export_route_unknown_extension_and_extension_success_failure(
        admin_client, app, monkeypatch):
    with app.app_context():
        project_id = make_project("XXRT", "Extension export route project")
        make_case(project_id, title="Extension exported")

    assert admin_client.get(
        f"/tm/projects/{project_id}/spec/export?format=missing").status_code == 404

    _install_extension_invoke(monkeypatch)

    expected_project_id = project_id

    def exporter(service, project_id, rows):
        assert service["actor"] == "admin"
        assert project_id == expected_project_id
        assert len(rows) == 1
        return {"content": "line export", "filename": "../unsafe lines.txt"}

    contribution = _export_contribution(exporter)
    monkeypatch.setattr(import_routes, "extension_export_formats",
                        lambda: {"fake": contribution})
    response = admin_client.get(
        f"/tm/projects/{project_id}/spec/export?format=fake")
    assert response.status_code == 200
    assert response.get_data(as_text=True) == "line export"
    assert response.headers["Content-Disposition"].endswith("unsafe-lines.txt")
    with app.app_context():
        event = AuditEvent.query.filter_by(event="tm.spec.exported").one()
        assert "XXRT" in event.detail
        assert "fake" in event.detail

    def broken_exporter(_service, **_kwargs):
        raise ValueError("extension exploded")

    contribution["exporter"] = broken_exporter
    failed = admin_client.get(
        f"/tm/projects/{project_id}/spec/export?format=fake")
    assert failed.status_code == 302
    assert f"/tm/projects/{project_id}/spec/import" in failed.headers["Location"]


def test_extension_import_value_normalization_and_result_shapes():
    assert import_routes._extension_step_line("plain") == "plain"
    assert import_routes._extension_step_line(
        {"action": "open", "expected": "shown"}) == "open | shown"
    assert import_routes._extension_steps_cell(
        [{"action": "a", "expected": "b"}, "c"]) == "a | b\nc"
    assert import_routes._extension_keywords_cell(["one,two", "slash\\"]) == \
        "one\\,two,slash\\\\"
    assert import_routes._extension_relations_cell(["a:1", "b:2"]) == "a:1;b:2"
    assert json.loads(import_routes._extension_import_value(
        "script_links", [{"path": "tests/test.py"}])) == [
        {"path": "tests/test.py"}]
    assert import_routes._extension_import_value("estimated_minutes", 7) == "7"
    assert import_routes._extension_import_value("active", True) == "True"
    assert import_routes._extension_import_value("missing", None) == ""
    assert import_routes._extension_import_value("title", "text") == "text"

    row = import_routes._normalize_extension_import_row({
        "title": "Structured", "steps": [{"action": "open", "expected": "shown"}],
        "keywords": ["one,two"], "relations": ["depends_on:EXT-1"],
        "estimated_minutes": 5})
    assert row["steps"] == [{"action": "open", "expected": "shown"}]
    assert row["keywords"] == ["one,two"]
    assert row["relations"] == ["depends_on:EXT-1"]
    assert row["estimated_minutes"] == "5"
    with pytest.raises(ValueError, match="must be objects"):
        import_routes._normalize_extension_import_row("not-a-row")

    rows, errors = import_routes._extension_import_result_parts(([], ["e"]))
    assert (rows, errors) == ([], ["e"])
    rows, errors = import_routes._extension_import_result_parts(
        {"rows": [], "errors": ["e"]})
    assert (rows, errors) == ([], ["e"])
    for bad in (object(), {"rows": {}, "errors": []}, {"rows": [], "errors": {}},
                ("not-list", [])):
        with pytest.raises(ValueError, match="rows and errors|must be lists"):
            import_routes._extension_import_result_parts(bad)


def test_clean_extension_import_rows_and_parser_fault_boundary(monkeypatch):
    rows, errors = import_routes._clean_extension_import_rows(
        [{"title": "Valid", "steps": [{"action": "a", "expected": "b"}]},
         "not-an-object", {"title": ""}],
        ["x" * 600])
    assert len(rows) == 1
    assert rows[0]["steps"][0]["action"] == "a"
    assert len(errors) == 3
    assert len(errors[0]) == 512
    assert "row 2: extension import rows must be objects" in errors[1]
    assert errors[2] == "row 3: missing title — skipped"

    contribution = {"extension": "fake", "format": "structured"}
    project = SimpleNamespace(id="project-1")
    user = SimpleNamespace(username="admin")

    def parser(_service, project_id, content):
        assert project_id == "project-1"
        assert content == b"payload"
        return ([{"title": "Structured import"}], ["parser warning"])

    contribution["parser"] = parser
    _install_extension_invoke(monkeypatch)
    parsed, parse_errors = import_routes._parse_extension_import(
        project, contribution, b"payload", user)
    assert [row["title"] for row in parsed] == ["Structured import"]
    assert parse_errors == ["parser warning"]

    monkeypatch.setattr(extension_svc, "invoke_extension",
                        lambda _key, _description, _callback: (False, None))
    parsed, parse_errors = import_routes._parse_extension_import(
        project, contribution, b"payload", user)
    assert parsed == []
    assert parse_errors == [
        "The extension import parser failed; details are shown in Settings → Extensions."]


def test_extension_import_preview_uses_core_pipeline(admin_client, app,
                                                     monkeypatch):
    with app.app_context():
        project_id = make_project("XEIM", "Extension import project")
    _install_extension_invoke(monkeypatch)

    def parser(_service, **_kwargs):
        return ([{"title": "Structured route import",
                  "steps": [{"action": "open", "expected": "shown"}],
                  "keywords": ["extension,structured"],
                  "estimated_minutes": 6},
                 {"title": ""}], ["parser warning"])

    contribution = {"extension": "fake", "format": "structured",
                    "parser": parser}
    monkeypatch.setattr(import_routes, "extension_import_formats",
                        lambda: {"structured": contribution})
    preview = _upload_preview(admin_client, project_id, b"extension bytes",
                              format_key="structured", filename="cases.ext")
    assert preview.status_code == 200
    page = preview.get_data(as_text=True)
    assert "Structured route import" in page
    assert "parser warning" in page
    assert "missing title" in page

    response = admin_client.post(
        f"/tm/projects/{project_id}/spec/import",
        data={"stage": "confirm", "payload": preview_payload(preview)},
        follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project_id).one()
        assert case.version_row().title == "Structured route import"
        assert case.estimated_minutes == 6
        assert keyword_names_of_version(case.version_row()) == [
            "extension,structured"]


def test_import_form_lists_extension_formats(admin_client, app, monkeypatch):
    with app.app_context():
        project_id = make_project("XFRM", "Import form project")
    monkeypatch.setattr(import_routes, "extension_import_formats",
                        lambda: {"infmt": SimpleNamespace(label="Structured import")})
    monkeypatch.setattr(import_routes, "extension_export_formats",
                        lambda: {"outfmt": SimpleNamespace(label="Structured export")})
    response = admin_client.get(f"/tm/projects/{project_id}/spec/import")
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "Structured import" in page
    assert "Structured export" in page
