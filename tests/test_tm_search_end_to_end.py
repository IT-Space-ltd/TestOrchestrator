"""End-to-end search-criteria and legacy keyword-retirement regressions."""

import json
import re

import pytest
import sqlalchemy as sa

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.keyword_svc import keyword_ids_of_version
from testorchestrator.tm.models import (
    TMCaseRelationType, TMCaseVersionKeyword, TMCustomField,
    TMCustomFieldProject, TMCustomFieldValue, TMKeyword, TMReqCaseLink,
    TMRequirement, TMSearchFilter, TMStep, TMTestCase, TMTestCaseRelation,
    TMTestCaseVersion, TMProject)
from tests.conftest import login

ADMIN = "admin"


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _case(project_id, identifier, title, *, version=1, status="draft",
          importance="medium", execution_type="manual", owner="",
          summary="", preconditions="", postconditions="",
          step_action="", step_expected="", origin=False):
    case = TMTestCase(
        project_id=project_id, identifier=identifier, status=status,
        importance=importance, execution_type=execution_type, owner=owner,
        current_version=version)
    if origin:
        case.origin_project_code = "SRC"
        case.origin_identifier = "SRC-TC-0042"
        case.origin_version = 5
        case.origin_copied_by = "copier"
    db.session.add(case)
    db.session.flush()
    version_row = TMTestCaseVersion(
        case_id=case.id, version=version, title=title, summary=summary,
        preconditions=preconditions, postconditions=postconditions,
        author=ADMIN)
    db.session.add(version_row)
    db.session.flush()
    if step_action or step_expected:
        db.session.add(TMStep(version_id=version_row.id, order=1,
                              action=step_action, expected=step_expected))
    db.session.flush()
    return case


@pytest.fixture
def search_scenario(client, app):
    with app.app_context():
        project = TMProject(code="SEA", name="Search audit", owner=ADMIN,
                            created_by=ADMIN)
        db.session.add(project)
        db.session.flush()
        alpha = _case(
            project.id, "SEA-TC-0001", "Alpha checkout", version=2,
            status="approved", importance="high", execution_type="manual",
            owner="jane", summary="payment summary marker",
            preconditions="clean precondition marker",
            postconditions="cleanup postcondition marker",
            step_action="stepwise unique action",
            step_expected="stepwise unique expectation", origin=True)
        beta = _case(
            project.id, "SEA-TC-0002", "Beta import", status="draft",
            importance="low", execution_type="automated", owner="bob",
            summary="slow backend import")
        gamma = _case(
            project.id, "SEA-TC-0003", "Gamma export", status="rework",
            importance="medium", execution_type="both", owner="alice",
            summary="plain gamma notes")
        field = TMCustomField(name="component", label="Component",
                              type="text", applies_to="case")
        db.session.add(field)
        db.session.flush()
        db.session.add(TMCustomFieldProject(field_id=field.id,
                                            project_id=project.id))
        db.session.add(TMCustomFieldValue(
            field_id=field.id, object_type="case", object_id=alpha.id,
            value="ui"))
        db.session.add(TMCustomFieldValue(
            field_id=field.id, object_type="case", object_id=beta.id,
            value="backend"))
        regression = TMKeyword(project_id=project.id, name="regression")
        smoke = TMKeyword(project_id=project.id, name="smoke")
        db.session.add_all((regression, smoke))
        db.session.flush()
        for keyword in (regression, smoke):
            db.session.add(TMCaseVersionKeyword(
                keyword_id=keyword.id, version_id=alpha.version_row().id))
        db.session.add(TMCaseVersionKeyword(
            keyword_id=smoke.id, version_id=beta.version_row().id))
        requirement = TMRequirement(project_id=project.id,
                                    identifier="SEA-REQ-0001")
        db.session.add(requirement)
        db.session.flush()
        db.session.add(TMReqCaseLink(
            requirement_id=requirement.id, case_id=alpha.id,
            requirement_version=1))
        db.session.add(TMTestCaseRelation(
            project_id=project.id, case_id=alpha.id, related_case_id=beta.id,
            relation_type=TMCaseRelationType.DEPENDS_ON, created_by=ADMIN))
        db.session.commit()
        ids = {
            "project": project.id, "alpha": alpha.id, "beta": beta.id,
            "gamma": gamma.id, "field": field.id,
            "regression": regression.id, "smoke": smoke.id,
            "requirement": requirement.id,
        }
    login(client, ADMIN)
    return ids


def _results_html(body):
    match = re.search(
        r'<section class="card search-results-panel".*?</section>',
        body, re.DOTALL)
    assert match, "active search did not render its results panel"
    return match.group(0)


def _result_flags(client, query):
    response = client.get("/tm/search", query_string=query)
    assert response.status_code == 200
    results_html = _results_html(response.get_data(as_text=True))
    return tuple(title in results_html for title in (
        "Alpha checkout", "Beta import", "Gamma export"))


def _get_form_html(html):
    match = re.search(r'<form method="get".*?</form>', html, re.DOTALL)
    assert match, "search GET form missing"
    return match.group(0)


def _assert_saved_criteria_repopulate_form(html, criteria):
    form_html = _get_form_html(html)
    for key in ("q", "identifier", "version", "text", "owner", "keyword",
                "requirement", "cf_value", "origin"):
        assert re.search(
            rf'\bname="{key}"[^>]*\bvalue="{re.escape(criteria[key])}"',
            form_html), key
    for key in ("status", "importance", "execution_type", "keyword_mode",
                "relation_type", "cf_field"):
        assert re.search(
            rf'<select[^>]*\bname="{key}"[^>]*>.*?'
            rf'<option value="{re.escape(criteria[key])}"[^>]*\sselected',
            form_html, re.DOTALL), key


@pytest.mark.parametrize(("query", "expected"), (
    ({"q": "Alpha checkout"}, (True, False, False)),
    ({"identifier": "SEA-TC-0001"}, (True, False, False)),
    ({"version": "2"}, (True, False, False)),
    ({"text": "Alpha checkout"}, (True, False, False)),
    ({"text": "payment summary marker"}, (True, False, False)),
    ({"text": "clean precondition marker"}, (True, False, False)),
    ({"text": "cleanup postcondition marker"}, (True, False, False)),
    ({"text": "stepwise unique action"}, (True, False, False)),
    ({"text": "stepwise unique expectation"}, (True, False, False)),
    ({"status": "approved"}, (True, False, False)),
    ({"importance": "high"}, (True, False, False)),
    ({"execution_type": "manual"}, (True, False, False)),
    ({"owner": "jane"}, (True, False, False)),
    ({"keyword": "regression", "keyword_mode": "any"}, (True, False, False)),
    ({"keyword": "regression,smoke", "keyword_mode": "all"},
     (True, False, False)),
    ({"keyword": "smoke", "keyword_mode": "any"}, (True, True, False)),
    ({"requirement": "SEA-REQ-0001"}, (True, False, False)),
    ({"relation_type": "depends_on"}, (True, True, False)),
    ({"origin": "SRC-TC-0042"}, (True, False, False)),
    ({"q": "definitely absent content"}, (False, False, False)),
    ({"identifier": "SEA-TC-9999"}, (False, False, False)),
    ({"version": "1"}, (False, True, True)),
    ({"text": "definitely absent content"}, (False, False, False)),
    ({"status": "draft"}, (False, True, False)),
    ({"importance": "low"}, (False, True, False)),
    ({"execution_type": "automated"}, (False, True, False)),
    ({"execution_type": "both"}, (False, False, True)),
    ({"owner": "bob"}, (False, True, False)),
    ({"requirement": "SEA-REQ-9999"}, (False, False, False)),
    ({"relation_type": "blocks"}, (False, False, False)),
    ({"origin": "OTHER-TC-9999"}, (False, False, False)),
), ids=(
    "quick-search", "identifier", "version", "text-title",
    "text-summary", "text-preconditions", "text-postconditions", "text-step-action",
    "text-step-expected", "status", "importance", "execution-type", "owner",
    "keyword-any", "keyword-all", "keyword-any-shared", "requirement",
    "relation-type", "origin", "quick-search-negative",
    "identifier-negative", "version-negative", "text-negative",
    "status-negative", "importance-negative", "execution-type-negative",
    "execution-type-both", "owner-negative", "requirement-negative",
    "relation-type-negative", "origin-negative",
))
def test_search_criteria_include_positive_rows_and_exclude_negative_rows(
        client, search_scenario, query, expected):
    assert _result_flags(client, query) == expected


def test_custom_field_name_and_value_criteria_filter_end_to_end(
        client, search_scenario):
    query = {"cf_field": search_scenario["field"], "cf_value": "ui"}
    assert _result_flags(client, query) == (True, False, False)


def test_custom_field_name_and_negative_value_criteria_filter_end_to_end(
        client, search_scenario):
    query = {"cf_field": search_scenario["field"], "cf_value": "backend"}
    assert _result_flags(client, query) == (False, True, False)


def test_custom_field_value_without_field_selection_filters_end_to_end(
        client, search_scenario):
    assert _result_flags(client, {"cf_value": "ui"}) == (True, False, False)


def test_custom_field_negative_value_without_field_selection_filters(
        client, search_scenario):
    assert _result_flags(client, {"cf_value": "backend"}) == (False, True, False)


def test_custom_field_selector_without_value_does_not_run_unfiltered_search(
        client, search_scenario):
    response = client.get("/tm/search", query_string={
        "cf_field": search_scenario["field"]})
    assert response.status_code == 200
    assert '<section class="card search-results-panel"' not in \
        response.get_data(as_text=True)


def test_custom_field_selector_without_value_cannot_be_saved_as_dead_filter(
        client, app, search_scenario):
    response = client.post("/tm/search/filters", data={
        "action": "save_filter", "name": "dead field selector",
        "scope": "personal", "cf_field": search_scenario["field"]},
        follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert TMSearchFilter.query.filter_by(
            name="dead field selector").count() == 0


def test_every_saved_filter_criterion_round_trips(client, app,
                                                  search_scenario):
    criteria = {
        "q": "Alpha", "identifier": "SEA-TC-0001", "version": "2",
        "text": "stepwise unique", "status": "approved",
        "importance": "high", "execution_type": "manual", "owner": "jane",
        "keyword": "regression,smoke", "keyword_mode": "all",
        "requirement": "SEA-REQ-0001", "relation_type": "depends_on",
        "origin": "SRC-TC-0042", "cf_field": search_scenario["field"],
        "cf_value": "ui",
    }
    payload = {"action": "save_filter", "name": "complete audit filter",
               "scope": "personal", **criteria}
    response = client.post("/tm/search/filters", data=payload,
                           follow_redirects=True)
    assert response.status_code == 200
    assert "Loaded filter: <strong>complete audit filter</strong>" in \
        response.get_data(as_text=True)
    _assert_saved_criteria_repopulate_form(
        response.get_data(as_text=True), criteria)
    with app.app_context():
        saved = TMSearchFilter.query.filter_by(
            name="complete audit filter").one()
        loaded = json.loads(saved.criteria_json)
        filter_id = saved.id
    assert all(loaded.get(key) == value for key, value in criteria.items())
    assert _result_flags(client, {"filter_id": filter_id}) == (True, False, False)


def _versioned_keyword_case(project_id, identifier, title):
    case = _case(project_id, identifier, title)
    first = case.version_row()
    second = TMTestCaseVersion(case_id=case.id, version=2, title=title,
                               author=ADMIN)
    db.session.add(second)
    case.current_version = 2
    case.version_seq = 2
    db.session.flush()
    return case, first, second


@pytest.fixture
def version_keyword_scenario(client, app):
    with app.app_context():
        project = TMProject(code="KWS", name="Keyword versions", owner=ADMIN,
                            created_by=ADMIN)
        db.session.add(project)
        db.session.flush()
        smoke = TMKeyword(project_id=project.id, name="smoke")
        regression = TMKeyword(project_id=project.id, name="regression")
        db.session.add_all((smoke, regression))
        db.session.flush()
        v1_only, v1_only_first, v1_only_second = _versioned_keyword_case(
            project.id, "KWS-TC-0001", "Version-one smoke case")
        all_versions, all_first, all_second = _versioned_keyword_case(
            project.id, "KWS-TC-0002", "All-version smoke case")
        for keyword in (smoke, regression):
            db.session.add(TMCaseVersionKeyword(
                keyword_id=keyword.id, version_id=v1_only_first.id))
            db.session.add(TMCaseVersionKeyword(
                keyword_id=keyword.id, version_id=all_first.id))
            db.session.add(TMCaseVersionKeyword(
                keyword_id=keyword.id, version_id=all_second.id))
        db.session.add(TMCaseVersionKeyword(
            keyword_id=regression.id, version_id=v1_only_second.id))
        db.session.commit()
        ids = {"project": project.id, "v1_only": v1_only.id,
               "all_versions": all_versions.id}
    login(client, ADMIN)
    return ids


def _version_result_flags(client, query):
    response = client.get("/tm/search", query_string=query)
    assert response.status_code == 200
    results_html = _results_html(response.get_data(as_text=True))
    return tuple(title in results_html for title in (
        "Version-one smoke case", "All-version smoke case"))


@pytest.mark.parametrize(("query", "expected"), (
    ({"keyword": "smoke", "keyword_mode": "any"}, (False, True)),
    ({"keyword": "regression", "keyword_mode": "any"}, (True, True)),
    ({"keyword": "smoke,regression", "keyword_mode": "all"}, (False, True)),
    ({"keyword": "regression,unknown", "keyword_mode": "all"}, (False, False)),
    ({"keyword": "regression,unknown", "keyword_mode": "any"}, (True, True)),
    ({"keyword": "unknown", "keyword_mode": "any"}, (False, False)),
), ids=("v1-only-invisible", "current-version-visible", "all-mode",
        "all-mode-unknown", "any-mode-unknown", "unknown-only"))
def test_keyword_search_uses_only_current_version_with_any_all_modes(
        client, version_keyword_scenario, query, expected):
    assert _version_result_flags(client, query) == expected


def test_legacy_case_keyword_table_is_not_part_of_runtime_metadata(app):
    with app.app_context():
        assert "tm_case_keywords" not in db.metadata.tables


def _create_legacy_keyword_table(connection):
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


def test_retire_legacy_keywords_copies_stragglers_to_current_version(app):
    with app.app_context():
        project_row = TMProject(code="LKW", name="Legacy keywords",
                                owner=ADMIN, created_by=ADMIN)
        db.session.add(project_row)
        db.session.flush()
        case = _case(project_row.id, "LKW-TC-0001", "Legacy keyword case")
        first = case.version_row()
        second = TMTestCaseVersion(case_id=case.id, version=2,
                                   title="Legacy keyword case", author=ADMIN)
        db.session.add(second)
        case.current_version = 2
        case.version_seq = 2
        smoke = TMKeyword(project_id=project_row.id, name="smoke")
        straggler = TMKeyword(project_id=project_row.id, name="straggler")
        db.session.add_all((smoke, straggler))
        db.session.flush()
        db.session.add(TMCaseVersionKeyword(
            keyword_id=smoke.id, version_id=second.id))
        db.session.commit()
        first_id = first.id
        second_id = second.id
        smoke_id = smoke.id
        straggler_id = straggler.id
        case_id = case.id

        connection = db.engine.connect()
        try:
            legacy_table = _create_legacy_keyword_table(connection)
            connection.execute(legacy_table.insert(), [
                {"keyword_id": smoke_id, "case_id": case_id},
                {"keyword_id": straggler_id, "case_id": case_id},
            ])
            connection.commit()

            from alembic.migration import MigrationContext
            from alembic.operations import Operations
            import migrations.versions.c77b92fbb6f1_tm_retire_legacy_case_keywords as migration

            migration_context = MigrationContext.configure(connection)
            with Operations.context(migration_context):
                migration.upgrade()
            connection.commit()
        finally:
            connection.close()

        inspector = sa.inspect(db.engine)
        assert "tm_case_keywords" not in inspector.get_table_names()
        assert keyword_ids_of_version(second_id) == {smoke_id, straggler_id}
        assert keyword_ids_of_version(first_id) == set()
