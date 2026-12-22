"""Project settings landing-page layout regressions (T65)."""

import re
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.models import (TMProject, TMProjectMember,
                                        TMProjectStatus)
from tests.conftest import login


ACTOR = "test"
ADMIN = "admin"
TESTER = "tester"
AREA_HEADING = 'id="project-settings-areas-heading"'
ADMIN_HEADING = 'id="project-settings-administration-heading"'
TILE_CLASS = 'class="card link-card project-settings-tile"'
AREA_LINKS = (
    ("Electronic signatures", "/settings/signatures"),
    ("Custom fields", "/settings/custom-fields"),
    ("Keywords", "/keywords"),
    ("Platforms", "/platforms"),
    ("Inventory", "/inventory"),
    ("Members", "/members"),
    ("Text templates", "/templates"),
    ("Copy history", "/copy-runs"),
    ("Arktos Firn links", "/links"),
    ("Issue tracker mapping", "/issue-tracker/mapping"),
    ("Repository connections", "/repository-connections"),
    ("XML exchange", "/xml-exchange"),
)


@pytest.fixture(autouse=True)
def _module_cache_reset():
    modules.invalidate_cache()
    yield
    modules.invalidate_cache()


@pytest.fixture(autouse=True)
def _both_modules_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, ACTOR)
        modules.set_enabled(modules.MODULE_TO, True, ACTOR)
        modules.invalidate_cache()


@pytest.fixture
def project_id(app):
    with app.app_context():
        project = TMProject(code="PSET", name="Project settings layout",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.commit()
        return project.id


def _settings_html(client, project_id):
    page = client.get(f"/tm/projects/{project_id}/settings")
    assert page.status_code == 200
    return page.get_data(as_text=True)


def _section(html, start_marker, end_marker=None):
    start = html.index(start_marker)
    end = html.index(end_marker, start) if end_marker else len(html)
    return html[start:end]


def test_project_settings_uses_wide_grouped_uniform_tile_layout(client, project_id):
    login(client, ADMIN)
    html = _settings_html(client, project_id)

    assert 'class="content content-wide"' in html
    assert AREA_HEADING in html
    assert ADMIN_HEADING in html
    areas = _section(html, AREA_HEADING, ADMIN_HEADING)
    administration = _section(html, ADMIN_HEADING)

    assert 'class="project-settings-card-grid"' in areas
    assert 'class="project-settings-card-grid project-admin-grid"' in administration
    assert areas.count(TILE_CLASS) == len(AREA_LINKS)
    assert 'class="form-actions"' not in areas
    assert 'class="form-actions"' not in administration

    for label, suffix in AREA_LINKS:
        href = f"/tm/projects/{project_id}{suffix}"
        tile_pattern = (
            r'<a class="card link-card project-settings-tile" href="'
            + re.escape(href)
            + r'">\s*<div class="project-settings-tile-content">\s*<h3>'
            + re.escape(label)
            + r'</h3>')
        assert re.search(tile_pattern, areas), label

    for action in ("Edit project", "Put on hold", "Close (read-only)", "Archive"):
        assert action in administration
    assert administration.count("project-admin-action") == 4


def test_project_settings_hides_administration_without_permission(client, app, project_id):
    with app.app_context():
        tester = User.query.filter_by(username=TESTER).one()
        tester.tm_access = True
        db.session.add(TMProjectMember(
            project_id=project_id, user_id=tester.id,
            project_role="tester", added_by="admin"))
        db.session.commit()

    login(client, TESTER)
    html = _settings_html(client, project_id)

    assert AREA_HEADING in html
    assert ADMIN_HEADING not in html
    assert "Put on hold" not in html
    assert "Close (read-only)" not in html
    assert "Archive" not in html
    assert "Edit project" not in html

    assert "Keywords" in html
    assert "Platforms" in html
    assert "Inventory" in html
    assert "Arktos Firn links" in html
    assert "Members" not in html
    assert "Text templates" not in html
    assert "Copy history" not in html
    assert "Issue tracker mapping" not in html
    assert "Repository connections" not in html
    assert "XML exchange" not in html
    assert "Electronic signatures" not in html


def test_archived_project_administration_tiles_restore_and_delete(
        client, app, project_id):
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        project.status = TMProjectStatus.ARCHIVED
        db.session.commit()

    login(client, ADMIN)
    html = _settings_html(client, project_id)
    administration = _section(html, ADMIN_HEADING)

    assert "Edit project" not in administration
    assert "Restore" in administration
    assert "Delete permanently" in administration
    assert 'data-reason-description="Deletion is permanent and cannot be undone. Enter the audited reason and type the project code to confirm."' in administration
    assert re.search(
        r'<form method="post" action="/tm/projects/[^/]+/delete" '
        r'class="card project-settings-tile project-admin-action project-admin-delete"',
        administration)
    assert 'id="confirm_code" name="confirm_code"' in administration
    assert "Type <span" in administration
    assert administration.count("project-admin-action") == 2


def test_project_settings_grid_css_is_deliberate_token_based_and_responsive():
    css = Path("testorchestrator/static/css/app.css").read_text(encoding="utf-8")

    def rule(selector):
        match = re.search(
            rf"{re.escape(selector)}\s*\{{(?P<body>.*?)\}}",
            css, re.DOTALL)
        assert match, f"{selector} rule missing"
        return match.group("body")

    grid = rule(".project-settings-card-grid")
    assert "repeat(4, minmax(0, 1fr))" in grid
    assert "grid-auto-rows: 1fr" in grid
    assert "gap: var(--space-4)" in grid

    tile = rule(".project-settings-tile")
    assert "display: flex" in tile
    assert "min-height: 9rem" in tile
    assert "margin-bottom: 0" in tile
    assert "border-color: var(--border)" in tile
    assert "background: var(--panel)" in tile
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", tile)

    content = rule(".project-settings-tile-content")
    assert "display: flex" in content
    assert "flex-direction: column" in content
    assert "flex: 1 1 auto" in content

    desktop_title = re.search(
        r"@media\s*\(min-width:\s*80rem\)\s*\{\s*\.project-settings-tile h3\s*\{(?P<body>.*?)\}\s*\}",
        css, re.DOTALL)
    assert desktop_title, "full-HD title no-wrap rule missing"
    assert "white-space: nowrap" in desktop_title.group("body")
    assert "@media (max-width: 72rem)" in css
    assert "@media (max-width: 44rem)" in css
