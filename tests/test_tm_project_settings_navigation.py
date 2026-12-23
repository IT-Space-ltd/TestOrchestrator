"""Project-settings navigation discoverability regressions (T105)."""

import re

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.models import (TMProject, TMProjectMember,
                                        TMVisibility)
from tests.conftest import login

SIDEBAR_TAB_LIST_PATTERN = (
    r'<ul class="nav-sub-list nav-project-tab-list">(?P<body>.*?)</ul>')
PRIMARY_TAB_LABELS = ["Overview", "Requirements", "Test Plans", "Test Cases"]
SETTINGS_TAB_LABELS = [*PRIMARY_TAB_LABELS, "Settings"]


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
def project_id(app):
    with app.app_context():
        project = TMProject(code="PNAV", name="Project navigation",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.commit()
        return project.id


def _project_tab_bar(html):
    match = re.search(
        r'<nav class="tab-bar project-tabs" aria-label="Project areas">(?P<body>.*?)</nav>',
        html, re.DOTALL)
    assert match, "unified project tab bar missing"
    return match.group("body")


def _sidebar_project_tab_list(html):
    match = re.search(SIDEBAR_TAB_LIST_PATTERN, html, re.DOTALL)
    assert match, "nested sidebar project tab list missing"
    return match.group("body")


def _tab_labels(tab_bar):
    return re.findall(r'<a class="tab[^>]*>([^<]+)</a>', tab_bar)


def _sidebar_project_tab_labels(html):
    return re.findall(r'<a class="[^>]*" href="[^"]+"[^>]*>([^<]+)</a>',
                      _sidebar_project_tab_list(html))


def _assert_settings_tab_targets_overview(html, project_id):
    href = f'/tm/projects/{project_id}/settings'
    assert f'href="{href}"' in _project_tab_bar(html)
    assert f'href="{href}"' in _sidebar_project_tab_list(html)


def test_settings_tab_is_shared_by_page_and_sidebar_navigation(
        client, project_id):
    login(client, "admin")
    page = client.get(f"/tm/projects/{project_id}")
    assert page.status_code == 200
    html = page.get_data(as_text=True)

    assert _tab_labels(_project_tab_bar(html)) == SETTINGS_TAB_LABELS
    assert _sidebar_project_tab_labels(html) == SETTINGS_TAB_LABELS
    _assert_settings_tab_targets_overview(html, project_id)
    assert 'aria-current="page">Overview</a>' in html
    assert 'aria-current="page">Settings</a>' not in html


@pytest.mark.parametrize("role,expected_tabs", [
    ("test_manager", SETTINGS_TAB_LABELS),
    ("test_designer", SETTINGS_TAB_LABELS),
    ("tester", PRIMARY_TAB_LABELS),
    ("viewer", PRIMARY_TAB_LABELS),
])
def test_settings_tab_follows_project_settings_capabilities(
        client, app, project_id, role, expected_tabs):
    with app.app_context():
        user = User.query.filter_by(username="po").one()
        user.tm_access = True
        db.session.add(TMProjectMember(
            project_id=project_id, user_id=user.id, project_role=role,
            added_by="admin"))
        db.session.commit()

    login(client, "po")
    page = client.get(f"/tm/projects/{project_id}")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert _tab_labels(_project_tab_bar(html)) == expected_tabs
    assert _sidebar_project_tab_labels(html) == expected_tabs
    if "Settings" in expected_tabs:
        _assert_settings_tab_targets_overview(html, project_id)
    else:
        settings_href = f'/tm/projects/{project_id}/settings'
        assert settings_href not in _project_tab_bar(html)
        assert settings_href not in _sidebar_project_tab_list(html)
        assert '>Project settings</a>' not in html


def test_settings_tab_remains_when_requirements_option_is_off(
        client, app, project_id):
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        project.opt_requirements = False
        db.session.commit()

    login(client, "admin")
    page = client.get(f"/tm/projects/{project_id}")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    expected = ["Overview", "Test Plans", "Test Cases", "Settings"]
    assert _tab_labels(_project_tab_bar(html)) == expected
    assert _sidebar_project_tab_labels(html) == expected


def test_internal_visibility_without_project_role_does_not_advertise_settings(
        client, app, project_id):
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        project.visibility = TMVisibility.INTERNAL
        db.session.commit()

    login(client, "test_manager")
    page = client.get(f"/tm/projects/{project_id}")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert _tab_labels(_project_tab_bar(html)) == PRIMARY_TAB_LABELS
    assert _sidebar_project_tab_labels(html) == PRIMARY_TAB_LABELS


def test_settings_subpages_mark_settings_active_in_tab_bar_and_sidebar(
        client, project_id):
    login(client, "admin")
    paths = (
        f"/tm/projects/{project_id}/settings",
        f"/tm/projects/{project_id}/settings/signatures",
        f"/tm/projects/{project_id}/edit",
        f"/tm/projects/{project_id}/settings/custom-fields",
        f"/tm/projects/{project_id}/keywords",
        f"/tm/projects/{project_id}/platforms",
        f"/tm/projects/{project_id}/inventory",
        f"/tm/projects/{project_id}/members",
        f"/tm/projects/{project_id}/templates",
        f"/tm/projects/{project_id}/copy-runs",
        f"/tm/projects/{project_id}/links",
        f"/tm/projects/{project_id}/issue-tracker/mapping",
        f"/tm/projects/{project_id}/repository-connections",
        f"/tm/projects/{project_id}/xml-exchange",
        f"/tm/projects/{project_id}/xml-mapping-profiles",
    )
    for path in paths:
        page = client.get(path)
        assert page.status_code == 200, (path, page.status_code)
        html = page.get_data(as_text=True)
        tab_bar = _project_tab_bar(html)
        assert 'aria-current="page">Settings</a>' in tab_bar, path
        assert 'aria-current="page">Overview</a>' not in tab_bar, path
        sidebar = _sidebar_project_tab_list(html)
        assert 'aria-current="page">Settings</a>' in sidebar, path
        assert 'aria-current="page">Overview</a>' not in sidebar, path
