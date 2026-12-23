"""Add-cases-to-plan picker empty-state and suite-availability regression tests."""

from html.parser import HTMLParser

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.models import (TMPlan, TMPlanEntry, TMProject,
                                        TMSuite, TMTestCase,
                                        TMTestCaseVersion)
from tests.conftest import login


ALREADY_IN_PLAN_MARKER = 'data-empty-reason="already-in-plan"'
FILTER_NO_MATCH_MARKER = 'data-empty-reason="filter-no-match"'
ALREADY_IN_PLAN_TITLE = "Everything matching is already in this plan"
CLEAR_FILTERS_LABEL = "Clear filters"
DISABLED_ATTR = "disabled"


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _make_case(project, title, suite=None):
    case = TMTestCase(project_id=project.id, suite_id=suite.id if suite else None,
                      created_by="admin")
    case.identifier = project.next_identifier("TC")
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(case_id=case.id, version=1, title=title,
                                author="admin", change_note="initial")
    db.session.add(version)
    db.session.flush()
    return case, version


def _add_plan_entry(plan, case, version, position):
    db.session.add(TMPlanEntry(plan_id=plan.id, case_id=case.id,
                               pinned_version_id=version.id,
                               position=position))


@pytest.fixture
def scenario(client, app):
    with app.app_context():
        project = TMProject(code="PEP", name="Picker project", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.flush()
        covered_suite = TMSuite(project_id=project.id, name="Already complete")
        partial_suite = TMSuite(project_id=project.id, name="Partially covered")
        empty_suite = TMSuite(project_id=project.id, name="Empty suite")
        db.session.add_all((covered_suite, partial_suite, empty_suite))
        db.session.flush()
        nested_suite = TMSuite(project_id=project.id, name="Nested covered",
                               parent_id=partial_suite.id)
        db.session.add(nested_suite)
        db.session.flush()

        covered, covered_version = _make_case(
            project, "Covered case", covered_suite)
        available, available_version = _make_case(
            project, "Available case", partial_suite)
        nested, nested_version = _make_case(
            project, "Nested covered case", nested_suite)
        plan = TMPlan(project_id=project.id, identifier="PEP-PLAN-0001",
                      name="Picker plan", created_by="admin")
        db.session.add(plan)
        db.session.flush()
        _add_plan_entry(plan, covered, covered_version, 1)
        _add_plan_entry(plan, nested, nested_version, 2)
        db.session.commit()
        ids = {
            "project": project.id,
            "plan": plan.id,
            "covered_suite": covered_suite.id,
            "partial_suite": partial_suite.id,
            "empty_suite": empty_suite.id,
            "covered": covered.id,
            "available": available.id,
            "available_version": available_version.id,
            "nested": nested.id,
        }
    login(client, "admin")
    return ids


def _add_url(scenario):
    return (f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
            "/entries/add")


class _FormStructure(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms = []
        self._open = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self._open = {"attrs": attrs, "inputs": [], "buttons": []}
        elif self._open is not None and tag == "input":
            self._open["inputs"].append(attrs)
        elif self._open is not None and tag == "button":
            self._open["buttons"].append(attrs)

    def handle_endtag(self, tag):
        if tag == "form" and self._open is not None:
            self.forms.append(self._open)
            self._open = None


class _SuiteInputs(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.inputs = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input" and attrs.get("name") == "suite_ids":
            self.inputs[attrs.get("value")] = attrs


def test_suite_rows_show_remaining_counts_and_disable_exhausted_suites(
        client, scenario):
    body = client.get(_add_url(scenario)).get_data(as_text=True)

    assert "Available case" in body
    assert "Covered case" not in body
    assert "Nested covered case" not in body
    assert "1 case addable · 1 already in plan" in body
    assert "Nothing addable · 1 already in plan" in body
    assert "All matching cases are already in the plan." in body
    assert "This suite has no test cases." in body

    parser = _SuiteInputs()
    parser.feed(body)
    partial = parser.inputs[scenario["partial_suite"]]
    covered = parser.inputs[scenario["covered_suite"]]
    empty = parser.inputs[scenario["empty_suite"]]
    assert DISABLED_ATTR not in partial
    assert DISABLED_ATTR in covered
    assert DISABLED_ATTR in empty


def test_everything_added_state_is_explicit_and_next_to_cases(client, app,
                                                              scenario):
    with app.app_context():
        available = db.session.get(TMTestCase, scenario["available"])
        db.session.add(TMPlanEntry(
            plan_id=scenario["plan"], case_id=available.id,
            pinned_version_id=scenario["available_version"], position=3))
        db.session.commit()

    body = client.get(_add_url(scenario)).get_data(as_text=True)

    assert ALREADY_IN_PLAN_MARKER in body
    assert ALREADY_IN_PLAN_TITLE in body
    assert "Every case that can be selected from this project is already a plan entry" in body
    assert FILTER_NO_MATCH_MARKER not in body
    assert "No test cases match the current filters" not in body
    assert "Nothing addable · 1 already in plan" in body
    assert (body.index("<h2>Cases</h2>")
            < body.index(ALREADY_IN_PLAN_MARKER)
            < body.index("<h2>Suites</h2>"))

    filtered = client.get(f"{_add_url(scenario)}?q=Covered").get_data(
        as_text=True)
    assert ALREADY_IN_PLAN_MARKER in filtered
    assert "The active filters match only cases that are already plan entries" in filtered
    assert filtered.count(CLEAR_FILTERS_LABEL) == 2


def test_filter_no_match_state_is_distinct_and_offers_clearing(client,
                                                               scenario):
    body = client.get(f"{_add_url(scenario)}?q=no-such-case").get_data(
        as_text=True)

    assert FILTER_NO_MATCH_MARKER in body
    assert "No test cases match the current filters" in body
    assert "Nothing in this project matches the active filter combination" in body
    assert ALREADY_IN_PLAN_MARKER not in body
    assert ALREADY_IN_PLAN_TITLE not in body
    assert body.count(CLEAR_FILTERS_LABEL) == 2
    assert "No cases in this suite match the current filters." in body


def test_filter_search_input_is_inside_explicit_get_form_with_submit(
        client, scenario):
    url = _add_url(scenario)
    body = client.get(url).get_data(as_text=True)
    parser = _FormStructure()
    parser.feed(body)

    filter_forms = [form for form in parser.forms
                    if "data-plan-entry-filter" in form["attrs"]]
    assert len(filter_forms) == 1
    form = filter_forms[0]
    assert form["attrs"].get("method", "").lower() == "get"
    assert form["attrs"].get("action") == url
    assert any(item.get("name") == "q" and item.get("type") == "search"
               for item in form["inputs"])
    assert any(item.get("type") == "submit" for item in form["buttons"])

    filtered = client.get(f"{url}?q=Available").get_data(as_text=True)
    assert "Available case" in filtered
    assert ALREADY_IN_PLAN_MARKER not in filtered
    assert FILTER_NO_MATCH_MARKER not in filtered
