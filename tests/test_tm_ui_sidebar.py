"""Regression contracts for workspace sidebar identity and project context."""

import re
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.models import TMProject
from tests.conftest import login


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _create_project():
    project = TMProject(code="SHOP", name="Webshop expansion",
                        owner="admin", created_by="admin")
    db.session.add(project)
    db.session.commit()
    return project.id


def _current_project_group(text):
    match = re.search(
        r'<details class="nav-sub nav-current-project" open>(?P<body>.*?)</details>',
        text, re.DOTALL)
    assert match is not None
    return match.group("body")


EXPECTED_DRUMLIN_PRIMARY_NAV = (
    ("/tm/home", "Home"),
    ("/tm/projects", "Projects"),
    ("/tm/search", "Search"),
    ("/tm/my-executions", "My executions"),
    ("/tm/watched-changes", "Watched changes"),
    ("/tm/templates/personal", "My templates"),
)

_SIDEBAR_LINK_RE = re.compile(
    r'<li><a\s+class="[^\"]*"\s+href="(?P<href>[^\"]+)"[^>]*>'
    r'(?P<label>.*?)</a>',
    re.DOTALL)


def _main_nav(text):
    match = re.search(
        r'<nav aria-label="Main navigation">(?P<nav>.*?)</nav>',
        text, re.DOTALL)
    assert match is not None
    return match.group("nav")


def _visible_link_label(markup):
    return " ".join(re.sub(r"<[^>]+>", "", markup).split())


def _primary_nav_entries(text):
    entries = []
    for match in _SIDEBAR_LINK_RE.finditer(_main_nav(text)):
        entries.append((match.group("href"),
                        _visible_link_label(match.group("label"))))
    return entries[:len(EXPECTED_DRUMLIN_PRIMARY_NAV)]


def _assert_stable_drumlin_primary_nav(text):
    assert _primary_nav_entries(text) == list(EXPECTED_DRUMLIN_PRIMARY_NAV)


def test_project_sidebar_shows_selected_project_under_module_section(client, app):
    with app.app_context():
        project_id = _create_project()
    login(client, "admin")

    page = client.get(f"/tm/projects/{project_id}/spec")
    assert page.status_code == 200
    text = page.get_data(as_text=True)

    nav = _main_nav(text)
    badge_pos = text.index('class="workspace-badge"')
    group_pos = nav.index('class="nav-sub nav-current-project"')
    home_pos = nav.index('>Home</a>')
    templates_pos = nav.index('>My templates</a>')
    assert badge_pos < text.index('>Home</a>')
    assert home_pos < templates_pos < group_pos
    _assert_stable_drumlin_primary_nav(text)

    group = _current_project_group(text)
    assert "<summary>Current project</summary>" in group
    link = re.search(
        rf'<a class="nav-current-project-link(?P<active>[^\"]*)" '
        rf'href="/tm/projects/{project_id}"(?P<attrs>[^>]*)>(?P<body>.*?)</a>',
        group, re.DOTALL)
    assert link is not None
    body = " ".join(link.group("body").split())
    assert 'class="nav-current-project-name"' in body
    assert "Webshop expansion" in body
    assert 'class="nav-current-project-code"' in body
    assert "SHOP" in body
    assert 'aria-current="page"' not in link.group("attrs")
    assert 'aria-current="page">Test Cases</a>' in group


def test_primary_sidebar_entries_are_stable_across_contexts(client, app):
    with app.app_context():
        project_id = _create_project()
    login(client, "admin")

    project_paths = (
        f"/tm/projects/{project_id}",
        f"/tm/projects/{project_id}/requirements",
        f"/tm/projects/{project_id}/plans",
        f"/tm/projects/{project_id}/spec",
        f"/tm/projects/{project_id}/settings",
    )
    paths = (
        "/tm/home",
        "/tm/projects",
        "/tm/search",
        "/tm/my-executions",
        "/tm/watched-changes",
        "/tm/templates/personal",
        *project_paths,
        "/system/settings",
        "/tm/settings/review",
    )
    for path in paths:
        page = client.get(path)
        assert page.status_code == 200, path
        text = page.get_data(as_text=True)
        _assert_stable_drumlin_primary_nav(text)
        if path in project_paths:
            nav = _main_nav(text)
            assert nav.index('>My templates</a>') < nav.index(
                'class="nav-sub nav-current-project"'), path


def test_project_overview_selection_uses_project_link_as_current_entry(client, app):
    with app.app_context():
        project_id = _create_project()
    login(client, "admin")

    page = client.get(f"/tm/projects/{project_id}")
    assert page.status_code == 200
    group = _current_project_group(page.get_data(as_text=True))
    link = re.search(
        rf'<a class="nav-current-project-link(?P<classrest>[^\"]*)" '
        rf'href="/tm/projects/{project_id}"(?P<attrs>[^>]*)>',
        group, re.DOTALL)
    assert link is not None
    assert " active" in link.group("classrest")
    assert 'aria-current="page"' in link.group("attrs")


def test_sidebar_has_no_empty_current_project_artifact_outside_project(client):
    login(client, "admin")
    page = client.get("/tm/home")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert 'class="workspace-badge"' in text
    assert "nav-current-project" not in text
    assert "Current project" not in text


def test_firn_workspace_uses_same_module_label_shell(client):
    login(client, "admin")
    page = client.get("/")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "Arktos Firn</span>" in text
    assert 'class="workspace-badge" aria-label="Current workspace">Arktos Firn</div>' in text


def test_legacy_module_off_firn_shell_stays_unbadged(client, app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "test")
        modules.invalidate_cache()
    login(client, "admin")
    page = client.get("/")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "sidebar-brand-subtitle" not in text
    assert "workspace-badge" not in text


def test_current_project_group_is_visually_separated_with_sidebar_tokens():
    css = Path("testorchestrator/static/css/app.css").read_text(
        encoding="utf-8")
    rule = re.search(r"\.nav-current-project\s*\{(?P<body>.*?)\}", css,
                     re.DOTALL)
    assert rule is not None
    body = rule.group("body")
    assert "margin-top:" in body
    assert "padding-top:" in body
    assert "border-top: 1px solid var(--sidebar-section-border)" in body


def _hex_luminance(value):
    channels = [int(value[index:index + 2], 16) / 255
                for index in (1, 3, 5)]

    def linear(channel):
        if channel <= 0.04045:
            return channel / 12.92
        return ((channel + 0.055) / 1.055) ** 2.4

    red, green, blue = [linear(channel) for channel in channels]
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast_ratio(first, second):
    lighter, darker = sorted(
        (_hex_luminance(first), _hex_luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def _explicit_theme_block(css, theme):
    pattern = re.compile(
        rf'html\[data-theme="{theme}"\]\s*\{{(?P<body>.*?)\}}',
        re.DOTALL)
    for match in pattern.finditer(css):
        if "--sidebar-bg" in match.group("body"):
            return match.group("body")
    raise AssertionError(f"sidebar tokens missing for explicit {theme} theme")


def _token(block, name):
    match = re.search(
        rf"--{re.escape(name)}:\s*(#[0-9A-Fa-f]{{6}})\s*;", block)
    assert match, f"token --{name} missing"
    return match.group(1)


def test_workspace_section_label_tokens_are_theme_aware_and_readable():
    css = Path("testorchestrator/static/css/app.css").read_text(
        encoding="utf-8")

    badge_rule = re.search(r"\.workspace-badge\s*\{(?P<body>.*?)\}", css,
                           re.DOTALL)
    nav_section_rule = re.search(r"\.nav-section\s*\{(?P<body>.*?)\}", css,
                                 re.DOTALL)
    assert badge_rule is not None
    assert nav_section_rule is not None
    assert "color: var(--sidebar-section-fg)" in badge_rule.group("body")
    assert "border: 1px solid var(--sidebar-section-border)" in \
        badge_rule.group("body")
    assert "color: var(--accent)" not in badge_rule.group("body")
    assert "color: var(--sidebar-section-fg)" in nav_section_rule.group("body")

    dark_media = re.search(
        r"@media \(prefers-color-scheme: dark\)\s*\{\s*:root\s*\{(?P<body>.*?)\}",
        css, re.DOTALL)
    assert dark_media is not None
    assert "--sidebar-section-fg" in dark_media.group("body")
    assert "--sidebar-section-border" in dark_media.group("body")

    for theme in ("light", "dark"):
        block = _explicit_theme_block(css, theme)
        foreground = _token(block, "sidebar-section-fg")
        background = _token(block, "sidebar-bg")
        ratio = _contrast_ratio(foreground, background)
        assert ratio >= 4.5, (
            f"{theme} sidebar section text contrast is {ratio:.2f}:1")
        border = _token(block, "sidebar-section-border")
        border_ratio = _contrast_ratio(border, background)
        assert border_ratio >= 3.0, (
            f"{theme} sidebar section border contrast is {border_ratio:.2f}:1")
