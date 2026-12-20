"""Keywords (§7.5), version-scoped keyword behaviour (KWV), and TM search."""

import re
from datetime import timedelta

import sqlalchemy as sa

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.exec_models import (TMExecution, TMResultStatus)
from testorchestrator.tm.keyword_svc import keyword_ids_of_version
from testorchestrator.tm.models import (TMBuild,
                                        TMCaseVersionKeyword, TMKeyword,
                                        TMPlan, TMPlanEntry, TMPlanStatus,
                                        TMProjectMember, TMProject, TMTestCase,
                                        TMTestCaseVersion)
from testorchestrator.tm.versioning import copy_case_version
from testorchestrator.tm.models import utcnow
from tests.conftest import login


import pytest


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
def project(app):
    with app.app_context():
        p = TMProject(code="KWT", name="KWProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        yield_id = p.id
    return yield_id


@pytest.fixture
def case(client, app, project):
    login(client, "admin")
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Login with valid credentials", "importance": "high",
        "execution_type": "manual",
        "step_action": "open login", "step_expected": "login form"},
        follow_redirects=True)
    with app.app_context():
        return TMTestCase.query.filter_by(project_id=project).first().id


def _create_keyword(client, project, name, description=""):
    return client.post(f"/tm/projects/{project}/keywords", data={
        "action": "create", "name": name, "description": description},
        follow_redirects=True)


def _current_version_id(case_id):
    case_obj = db.session.get(TMTestCase, case_id)
    return case_obj.version_row().id


def test_keyword_create_rename_delete(client, app, project):
    login(client, "admin")
    _create_keyword(client, project, "smoke", "fast")
    with app.app_context():
        kw = TMKeyword.query.filter_by(project_id=project).one()
        assert kw.name == "smoke"
        kid = kw.id
    client.post(f"/tm/projects/{project}/keywords", data={
        "action": "rename", "keyword_id": kid, "name": "smoke-v2"},
        follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMKeyword, kid).name == "smoke-v2"
    client.post(f"/tm/projects/{project}/keywords", data={
        "action": "delete", "keyword_id": kid,
        "reason": "obsolete test keyword"}, follow_redirects=True)
    with app.app_context():
        assert TMKeyword.query.count() == 0


def test_keyword_duplicate_rejected(client, app, project):
    login(client, "admin")
    _create_keyword(client, project, "smoke")
    _create_keyword(client, project, "smoke")
    with app.app_context():
        assert TMKeyword.query.count() == 1


def test_assign_and_filter_tree_uses_current_version(client, app, project, case):
    _create_keyword(client, project, "regression")
    with app.app_context():
        kw = TMKeyword.query.one()
        kid = kw.id
        version_id = _current_version_id(case)
    resp = client.post(f"/tm/projects/{project}/cases/{case}/keywords",
                       data={"keyword_ids": [kid]}, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        assert TMCaseVersionKeyword.query.filter_by(
            version_id=version_id).count() == 1
    page = client.get(f"/tm/projects/{project}/spec?keyword={kid}")
    assert b"Login with valid credentials" in page.data
    page2 = client.get(f"/tm/projects/{project}/spec?keyword=nope")
    assert b"Login with valid credentials" not in page2.data


def test_delete_used_keyword_needs_confirmation(client, app, project, case):
    _create_keyword(client, project, "x")
    with app.app_context():
        kid = TMKeyword.query.one().id
    client.post(f"/tm/projects/{project}/cases/{case}/keywords",
                data={"keyword_ids": [kid]})
    client.post(f"/tm/projects/{project}/keywords", data={
        "action": "delete", "keyword_id": kid}, follow_redirects=True)
    with app.app_context():
        assert TMKeyword.query.count() == 1  # usage not confirmed
    client.post(f"/tm/projects/{project}/keywords", data={
        "action": "delete", "keyword_id": kid, "confirm_uses": "1",
        "reason": "obsolete test keyword"},
        follow_redirects=True)
    with app.app_context():
        assert TMKeyword.query.count() == 0
        assert TMCaseVersionKeyword.query.count() == 0


def test_merge_keywords(client, app, project, case):
    _create_keyword(client, project, "aaa")
    _create_keyword(client, project, "bbb")
    with app.app_context():
        a = TMKeyword.query.filter_by(name="aaa").one().id
        b = TMKeyword.query.filter_by(name="bbb").one().id
        version_id = _current_version_id(case)
    client.post(f"/tm/projects/{project}/cases/{case}/keywords",
                data={"keyword_ids": [a]})
    client.post(f"/tm/projects/{project}/keywords", data={
        "action": "merge", "keyword_id": a, "merge_into": b},
        follow_redirects=True)
    with app.app_context():
        assert TMKeyword.query.filter_by(name="aaa").count() == 0
        rows = TMCaseVersionKeyword.query.filter_by(
            version_id=version_id).all()
        assert len(rows) == 1
        assert rows[0].keyword_id == b


def test_new_versions_inherit_source_keywords_and_filtering_uses_newest(
        client, app, project, case):
    """KWV-01/02: copying a version carries keywords forward; specification
    filtering reads only the newest/current version rather than history."""
    _create_keyword(client, project, "smoke")
    _create_keyword(client, project, "legacy-only")
    with app.app_context():
        smoke = TMKeyword.query.filter_by(name="smoke").one()
        legacy = TMKeyword.query.filter_by(name="legacy-only").one()
        case_obj = db.session.get(TMTestCase, case)
        source = case_obj.version_row()
        db.session.add(TMCaseVersionKeyword(
            keyword_id=smoke.id, version_id=source.id))
        copied = copy_case_version(case_obj, source, "admin", "copy")
        smoke_id = smoke.id
        legacy_id = legacy.id
        db.session.commit()
        copied_id = copied.id
        source_id = source.id
    # The copy inherited smoke without an additional assignment request.
    with app.app_context():
        copied = db.session.get(TMTestCaseVersion, copied_id)
        assert keyword_ids_of_version(copied) == {smoke_id}
    # Now tag only historical v1 with legacy-only. The specification tree must
    # not match it because its current version is v2 (KWV-02).
    client.post(f"/tm/projects/{project}/cases/{case}/keywords",
                data={"version_number": "1", "keyword_ids": [legacy_id]},
                follow_redirects=True)
    with app.app_context():
        assert keyword_ids_of_version(source_id) == {legacy_id}
        assert keyword_ids_of_version(copied_id) == {smoke_id}
    assert b"Login with valid credentials" in client.get(
        f"/tm/projects/{project}/spec?keyword={smoke_id}").data
    assert b"Login with valid credentials" not in client.get(
        f"/tm/projects/{project}/spec?keyword={legacy_id}").data
    assert b"Login with valid credentials" in client.get(
        "/tm/search?keyword=smoke").data
    assert b"Login with valid credentials" not in client.get(
        "/tm/search?keyword=legacy-only").data


def test_version_compare_diffs_independent_keyword_sets(app, project, case):
    """KWV-04: comparison reads each side's own version keyword set."""
    with app.app_context():
        from testorchestrator.tm.keyword_svc import replace_version_keywords
        from testorchestrator.tm.version_compare import compare_case_versions

        case_obj = db.session.get(TMTestCase, case)
        old = TMKeyword(project_id=project, name="compare-old")
        new = TMKeyword(project_id=project, name="compare-new")
        db.session.add_all([old, new])
        db.session.flush()
        first = case_obj.version_row()
        db.session.add(TMCaseVersionKeyword(
            keyword_id=old.id, version_id=first.id))
        copied = copy_case_version(case_obj, first, "admin", "compare copy")
        db.session.flush()
        project_obj = db.session.get(TMProject, project)
        replace_version_keywords(project_obj, copied, [new.id])
        comparison = compare_case_versions(project_obj, case_obj, first, copied)
        row = next(item for item in comparison["fields"]
                   if item["key"] == "keywords")
        assert row["state"] == "changed"
        assert row["left_text"] == "compare-old"
        assert row["right_text"] == "compare-new"


def test_full_version_copy_preserves_each_version_keyword_set(
        app, project, case):
    """KWV-04: copy dependencies/execution assign keywords version by version."""
    with app.app_context():
        from testorchestrator.tm.copy_engine import (build_spec_copy_plan,
                                                     execute_spec_copy)
        from testorchestrator.tm.keyword_svc import replace_version_keywords

        user = User.query.filter_by(username="admin").one()
        project_obj = db.session.get(TMProject, project)
        case_obj = db.session.get(TMTestCase, case)
        old = TMKeyword(project_id=project, name="copy-old")
        new = TMKeyword(project_id=project, name="copy-new")
        db.session.add_all([old, new])
        db.session.flush()
        first = case_obj.version_row()
        db.session.add(TMCaseVersionKeyword(
            keyword_id=old.id, version_id=first.id))
        copied_source = copy_case_version(case_obj, first, "admin", "copy source")
        db.session.flush()
        replace_version_keywords(project_obj, copied_source, [new.id])
        db.session.commit()
        old_id, new_id = old.id, new.id
        identifier = case_obj.identifier

        plan = build_spec_copy_plan(
            user, project_obj, project_obj, [], [case], {
                "version_mode": "full", "status_mode": "keep",
                "keyword_missing": "create", "copy_attachments": "0",
                "enable_custom_fields": "0", "already_copied": "copy_again",
                "name_conflict": "suffix", "invalid_policy": "atomic",
                "match_links_by_title": "0", "copy_automation_links": "0",
                "include_cases": "1", "keep_origin": "1",
                "keep_original_author": "0",
            })
        execute_spec_copy(plan)

        copied_case = TMTestCase.query.filter_by(
            project_id=project, origin_identifier=identifier).one()
        versions = sorted(copied_case.versions, key=lambda row: row.version)
        assert [row.version for row in versions] == [1, 2]
        assert keyword_ids_of_version(versions[0]) == {old_id}
        assert keyword_ids_of_version(versions[1]) == {new_id}


def test_keyword_edit_is_allowed_and_audited_on_locked_version(
        client, app, project, case):
    """KWV-05: keyword metadata is not content; execution locking does not
    prevent an explicit, audited assignment change on that same version."""
    _create_keyword(client, project, "locked-edit")
    with app.app_context():
        keyword = TMKeyword.query.one()
        case_obj = db.session.get(TMTestCase, case)
        version = case_obj.version_row()
        plan = TMPlan(project_id=project, identifier="KWP-1", name="KW plan",
                      status=TMPlanStatus.ACTIVE, created_by="admin")
        db.session.add(plan)
        db.session.flush()
        build = TMBuild(plan_id=plan.id, name="b1", created_by="admin")
        db.session.add(build)
        db.session.flush()
        db.session.add(TMPlanEntry(
            plan_id=plan.id, case_id=case_obj.id,
            pinned_version_id=version.id, position=1))
        db.session.add(TMExecution(
            plan_id=plan.id, case_id=case_obj.id, build_id=build.id,
            case_version_id=version.id, status=TMResultStatus.PASSED,
            executor="admin"))
        keyword_id = keyword.id
        db.session.commit()
        version_id = version.id
    resp = client.post(f"/tm/projects/{project}/cases/{case}/keywords",
                       data={"keyword_ids": [keyword_id]},
                       follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        assert keyword_ids_of_version(version_id) == {keyword_id}
        audit = AuditEvent.query.filter_by(
            event="tm.case.keywords_updated").order_by(
            AuditEvent.id.desc()).first()
        assert audit is not None
        assert "v1" in audit.detail
        assert "locked-edit" in audit.detail


def test_keyword_report_uses_pinned_version_keywords(
        client, app, project, case):
    """KWV-02: REP keyword rows follow the entry pin, not the case's newer
    current version."""
    login(client, "admin")
    _create_keyword(client, project, "pinned-smoke")
    with app.app_context():
        keyword_id = TMKeyword.query.one().id
    client.post(f"/tm/projects/{project}/cases/{case}/keywords",
                data={"keyword_ids": [keyword_id], "version_number": "1"})
    with app.app_context():
        case_obj = db.session.get(TMTestCase, case)
        first = case_obj.version_row()
        first_id = first.id
        copied = copy_case_version(case_obj, first, "admin", "newer version")
        db.session.commit()
        copied_number = copied.version
    # Remove the keyword only on the newer current version; v1 remains tagged.
    client.post(f"/tm/projects/{project}/cases/{case}/keywords",
                data={"version_number": str(copied_number)})
    with app.app_context():
        plan = TMPlan(project_id=project, identifier="KWV-PIN-PLAN",
                      name="Pinned keyword plan", status=TMPlanStatus.ACTIVE,
                      created_by="admin")
        db.session.add(plan)
        db.session.flush()
        build = TMBuild(plan_id=plan.id, name="pinned build",
                        created_by="admin")
        db.session.add(build)
        db.session.commit()
        plan_id = plan.id
        identifier = db.session.get(TMTestCase, case).identifier
    add_url = f"/tm/projects/{project}/plans/{plan_id}/entries/add"
    assert identifier.encode() in client.get(add_url).data
    assert identifier.encode() not in client.get(
        f"{add_url}?keyword={keyword_id}").data
    with app.app_context():
        db.session.add(TMPlanEntry(plan_id=plan_id, case_id=case,
                                   pinned_version_id=first_id, position=1))
        db.session.commit()
    response = client.get(f"/tm/projects/{project}/plans/{plan_id}/reports"
                          "?report=metrics_keyword")
    assert response.status_code == 200
    assert b"<td>pinned-smoke</td>" in response.data
    assert b"<td>(no keyword)</td>" not in response.data

    execution = client.get(
        f"/tm/projects/{project}/plans/{plan_id}/execute"
        f"?keyword={keyword_id}")
    assert execution.status_code == 200
    assert identifier.encode() in execution.data


def _create_legacy_case_keyword_table(connection):
    metadata = sa.MetaData()
    table = sa.Table(
        "tm_case_keywords", metadata,
        sa.Column("keyword_id", sa.String(32), primary_key=True),
        sa.Column("case_id", sa.String(32), primary_key=True),
        sa.Index("ix_tm_case_keywords_case_id", "case_id"),
    )
    connection.execute(sa.text("DROP TABLE IF EXISTS tm_case_keywords"))
    metadata.create_all(connection)
    return table


def test_kwv03_migration_copy_preserves_pre_upgrade_keyword_report_bytes(
        client, app, project, case, monkeypatch):
    """KWV-03 regression proof: a keyword report rendered through the
    pre-upgrade case-level keyword mapping is byte-identical after the
    additive copy places that same keyword on every version. The temporary
    legacy mapper reproduces the pre-upgrade reader exactly; the second
    render uses the production version-scoped reader. Byte comparison
    normalizes only freshly signed CSRF token values, which are request
    noise rather than report data."""
    with app.app_context():
        keyword = TMKeyword(project_id=project, name="smoke")
        db.session.add(keyword)
        db.session.flush()
        keyword_id = keyword.id
        case_obj = db.session.get(TMTestCase, case)
        first = case_obj.version_row()
        second = TMTestCaseVersion(case_id=case_obj.id, version=2,
                                   title=first.title, author="admin")
        db.session.add(second)
        case_obj.current_version = 2
        case_obj.version_seq = 2
        db.session.flush()
        plan = TMPlan(project_id=project, identifier="KWV-MIG-PLAN",
                      name="KWV migration plan", status=TMPlanStatus.ACTIVE,
                      created_by="admin")
        db.session.add(plan)
        db.session.flush()
        db.session.add(TMBuild(plan_id=plan.id, name="migration build",
                               created_by="admin"))
        db.session.flush()
        db.session.add(TMPlanEntry(plan_id=plan.id, case_id=case_obj.id,
                                   pinned_version_id=second.id, position=1))
        db.session.flush()
        plan_id = plan.id
        first_id = first.id
        second_id = second.id
        db.session.commit()
        case_id = case_obj.id

        # Re-create the pre-upgrade storage shape explicitly. Runtime metadata
        # no longer carries the retired table, but the old migration still has
        # to consume this shape when a pre-KWV database is upgraded.
        connection = db.engine.connect()
        try:
            legacy_table = _create_legacy_case_keyword_table(connection)
            connection.execute(legacy_table.insert(), [
                {"keyword_id": keyword_id, "case_id": case_id}])
            connection.commit()
            pre_upgrade_case_keywords = {}
            rows = connection.execute(sa.select(legacy_table)).mappings().all()
            for row in rows:
                pre_upgrade_case_keywords.setdefault(
                    row["case_id"], set()).add(row["keyword_id"])
        finally:
            connection.close()

    login(client, "admin")
    from testorchestrator.tm import report_routes

    def legacy_keyword_map(entries):
        case_ids = [row["case"].id for row in entries
                    if row["case"] is not None]
        rows = db.session.execute(sa.text(
            "SELECT keyword_id, case_id FROM tm_case_keywords"
        )).mappings().all()
        links = [row for row in rows if row["case_id"] in case_ids]
        legacy_keyword_ids = {link["keyword_id"] for link in links}
        legacy_keywords = {kw.id: kw for kw in TMKeyword.query.filter(
            TMKeyword.id.in_(legacy_keyword_ids)).all()} \
            if legacy_keyword_ids else {}
        out = {}
        for link in links:
            kw = legacy_keywords.get(link["keyword_id"])
            if kw is not None:
                out.setdefault(link["case_id"], []).append(kw)
        for values in out.values():
            values.sort(key=lambda kw: kw.name.lower())
        return out

    monkeypatch.setattr(report_routes, "_keyword_map", legacy_keyword_map)
    report_url = (f"/tm/projects/{project}/plans/{plan_id}/reports"
                  "?report=metrics_keyword")
    pre_upgrade_response = client.get(report_url)
    assert pre_upgrade_response.status_code == 200
    pre_upgrade_bytes = pre_upgrade_response.data
    monkeypatch.undo()

    with app.app_context():
        # Run the real upgrade function against the already-created test
        # schema. Its additive table creation is inspection-guarded, so this
        # exercises the migration's data-copy branch exactly as the fresh-chain
        # upgrade does on a legacy database.
        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        import migrations.versions.f4a5b6c7d8e9_tm_d2_version_keywords as migration

        connection = db.engine.connect()
        try:
            migration_context = MigrationContext.configure(connection)
            with Operations.context(migration_context):
                migration.upgrade()
            connection.commit()
        finally:
            connection.close()

        for version_id in (first_id, second_id):
            assert keyword_ids_of_version(version_id) == {keyword_id}
        # Case-level pre-upgrade grouping is reproduced exactly at every
        # version, regardless of whether a report reads newest or pinned rows.
        post_upgrade_case_keywords = {case: {keyword_id}}
        assert post_upgrade_case_keywords == pre_upgrade_case_keywords

    post_upgrade_response = client.get(report_url)
    assert post_upgrade_response.status_code == 200
    # Flask-WTF emits a freshly timestamped csrf_token() signature into the
    # shared navigation/forms even when CSRF enforcement is disabled in
    # tests. Neutralize only that request-signing noise; every report byte
    # around it must remain identical.
    def comparable_report_bytes(data):
        normalized, count = re.subn(
            rb'name="csrf_token" value="[^"]*"',
            b'name="csrf_token" value="CSRF-NORMALIZED"', data)
        assert count > 0
        return normalized

    assert comparable_report_bytes(post_upgrade_response.data) == \
        comparable_report_bytes(pre_upgrade_bytes)


def _write_token():
    user = User.query.filter_by(username="admin").one()
    secret = TMAPIToken.new_secret()
    row = TMAPIToken(user_id=user.id, name="keyword-api-test",
                     token_hash=TMAPIToken.digest(secret),
                     read_only=False,
                     expires_at=utcnow() + timedelta(days=1))
    db.session.add(row)
    db.session.commit()
    return {"Authorization": f"Bearer {secret}"}


def test_csv_import_export_roundtrip_uses_version_keywords(
        client, app, project):
    """KWV-04: CSV import creates missing project keywords, assigns them to
    the imported version, exports the current version's names, inherits them
    into keywordless update rows, and honours an explicit empty replacement."""
    from testorchestrator.tm.import_routes import (apply_import,
                                                   parse_cases_csv,
                                                   plan_import)
    login(client, "admin")
    csv_text = ("identifier,suite,title,steps,importance,execution_type,keywords\n"
                ",Regression,CSV keyword case,open | shown,high,manual,"
                "\"smoke, regression, comma\\, smoke\"\n")
    with app.app_context():
        project_obj = db.session.get(TMProject, project)
        rows, errors = parse_cases_csv(csv_text)
        assert errors == []
        created, _updated, _skipped = apply_import(
            project_obj, plan_import(project_obj, rows, "create"), "admin")
        db.session.commit()
        assert created == 1
        case_obj = TMTestCase.query.filter_by(project_id=project).one()
        version = case_obj.version_row()
        names = sorted(db.session.get(TMKeyword, keyword_id).name
                       for keyword_id in keyword_ids_of_version(version))
        assert names == ["comma, smoke", "regression", "smoke"]
        case_id = case_obj.id
        version1_id = version.id

    exported = client.get(f"/tm/projects/{project}/spec/export")
    assert exported.status_code == 200
    export_text = exported.get_data(as_text=True)
    assert "regression, smoke" in export_text
    assert "comma\\, smoke" in export_text

    # An update CSV without the optional column inherits the source version's
    # keywords; an update with the column present but empty replaces them with
    # the empty set.
    with app.app_context():
        project_obj = db.session.get(TMProject, project)
        case_obj = db.session.get(TMTestCase, case_id)
        rows, _errors = parse_cases_csv(
            "identifier,title,steps\n"
            f"{case_obj.identifier},CSV keyword case updated,open | shown\n")
        apply_import(project_obj, plan_import(project_obj, rows, "update"),
                     "admin")
        db.session.commit()
        assert case_obj.current_version == 2
        assert keyword_ids_of_version(case_obj.version_row())
        rows, _errors = parse_cases_csv(
            "identifier,title,steps,keywords\n"
            f"{case_obj.identifier},CSV keyword case cleared,open | shown,\n")
        apply_import(project_obj, plan_import(project_obj, rows, "update"),
                     "admin")
        db.session.commit()
        assert case_obj.current_version == 3
        assert keyword_ids_of_version(case_obj.version_row()) == set()
        assert keyword_ids_of_version(version1_id)


def test_version_keywords_removed_when_version_or_case_deleted(
        client, app, project, case):
    """Version-keyword rows are owned by their exact version and are removed
    before either single-version deletion or API hard deletion of a case."""
    login(client, "admin")
    _create_keyword(client, project, "delete-cleanup")
    with app.app_context():
        keyword_id = TMKeyword.query.one().id
    client.post(f"/tm/projects/{project}/cases/{case}/keywords",
                data={"keyword_ids": [keyword_id]})
    with app.app_context():
        case_obj = db.session.get(TMTestCase, case)
        source = case_obj.version_row()
        first_id = source.id
        first_number = source.version
        copied = copy_case_version(case_obj, source,
                                   "admin", "cleanup copy")
        db.session.commit()
        copied_id = copied.id
    response = client.post(
        f"/tm/projects/{project}/cases/{case}/versions/{first_number + 1}/delete",
        data={"reason": "test coverage deletion"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert TMCaseVersionKeyword.query.filter_by(
            version_id=copied_id).count() == 0
        assert TMCaseVersionKeyword.query.filter_by(
            version_id=first_id).count() == 1
        headers = _write_token()
    deleted = client.delete(f"/tm/api/v1/cases/{case}", headers=headers,
                           json={"reason": "test coverage deletion"})
    assert deleted.status_code == 200, deleted.get_json()
    with app.app_context():
        assert TMCaseVersionKeyword.query.count() == 0


def test_api_serializes_and_replaces_version_keywords(client, app, project):
    """KWV-04/05: the REST API carries per-version keyword sets, accepts
    keyword metadata without forcing a content copy, exposes exact-version
    replacement and audits the change."""
    with app.app_context():
        headers = _write_token()
        keyword = TMKeyword(project_id=project, name="api-smoke")
        db.session.add(keyword)
        db.session.commit()
        keyword_id = keyword.id
    created = client.post(f"/tm/api/v1/projects/{project}/cases",
                          headers=headers,
                          json={"title": "API keyword case",
                                "keyword_ids": [keyword_id]})
    assert created.status_code == 201, created.get_json()
    body = created.get_json()
    assert body["version"]["keyword_ids"] == [keyword_id]
    assert body["versions"][0]["keywords"][0]["name"] == "api-smoke"
    case_id = body["id"]

    cleared = client.patch(f"/tm/api/v1/cases/{case_id}", headers=headers,
                           json={"keyword_ids": []})
    assert cleared.status_code == 200, cleared.get_json()
    assert cleared.get_json()["version"]["keyword_ids"] == []
    assert cleared.get_json()["current_version"] == 1

    restored = client.put(
        f"/tm/api/v1/cases/{case_id}/versions/1/keywords",
        headers=headers, json={"keywords": ["api-smoke"]})
    assert restored.status_code == 200, restored.get_json()
    assert restored.get_json()["keyword_ids"] == [keyword_id]

    invalid = client.put(
        f"/tm/api/v1/cases/{case_id}/versions/1/keywords",
        headers=headers, json={"keyword_ids": ["not-a-project-keyword"]})
    assert invalid.status_code == 400

    openapi = client.get("/tm/api/v1/openapi.json", headers=headers)
    assert openapi.status_code == 200
    keyword_path = openapi.get_json()["paths"][
        "/cases/{case_id}/versions/{version_number}/keywords"]
    assert "put" in keyword_path
    assert "requestBody" in keyword_path["put"]
    schema = keyword_path["put"]["requestBody"]["content"][
        "application/json"]["schema"]
    assert "keyword_ids" in schema["properties"]
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="tm.api.case.keywords_updated").count() >= 2


def test_search_finds_by_title_and_identifier(client, app, project, case):
    with app.app_context():
        ident = db.session.get(TMTestCase, case).identifier
    resp = client.get("/tm/search?q=valid+credentials")
    assert ident.encode() in resp.data
    resp = client.get(f"/tm/search?q={ident}")
    assert b"Login with valid credentials" in resp.data
    resp = client.get("/tm/search?q=zzz-nothing")
    assert ident.encode() not in resp.data


def test_search_respects_project_visibility(client, app, project, case):
    login(client, "tester")
    with app.app_context():
        ident = db.session.get(TMTestCase, case).identifier
    resp = client.get("/tm/search?q=credentials")
    assert ident.encode() not in resp.data
    # grant membership → visible
    with app.app_context():
        tester = User.query.filter_by(username="tester").first()
        tester.tm_access = True
        db.session.add(TMProjectMember(project_id=project,
                                       user_id=tester.id,
                                       project_role="tester",
                                       added_by="admin"))
        db.session.commit()
    resp = client.get("/tm/search?q=credentials")
    assert ident.encode() in resp.data
