"""Regression contracts for workspace sidebar identity and project context."""

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.execution import Execution, Project
from testorchestrator.extensions import db
from testorchestrator.tm.models import (TMBuild, TMPlan, TMProject,
                                        TMTestCase)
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


class _NavNode:
    def __init__(self, tag, attrs, parent):
        self.tag = tag
        self.attrs = dict(attrs)
        self.parent = parent
        self.children = []

    def text(self):
        parts = []
        for child in self.children:
            if isinstance(child, str):
                parts.append(child)
            else:
                parts.append(child.text())
        return " ".join("".join(parts).split())


class _NavFragmentParser(HTMLParser):
    _VOID_TAGS = {"br", "hr", "img", "input", "link", "meta"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _NavNode("root", [], None)
        self._stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = _NavNode(tag, attrs, self._stack[-1])
        self._stack[-1].children.append(node)
        if tag not in self._VOID_TAGS:
            self._stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self._stack[-1].children.append(
            _NavNode(tag, attrs, self._stack[-1]))

    def handle_endtag(self, tag):
        for index in range(len(self._stack) - 1, 0, -1):
            if self._stack[index].tag == tag:
                del self._stack[index:]
                return

    def handle_data(self, data):
        self._stack[-1].children.append(data)


EXPECTED_DRUMLIN_PRIMARY_NAV = (
    ("/tm/home", "Home"),
    ("/tm/projects", "Projects"),
    ("/tm/search", "Search"),
    ("/tm/my-executions", "My executions"),
    ("/tm/reports", "Reports"),
    ("/tm/watched-changes", "Watched changes"),
    ("/tm/templates/personal", "My templates"),
)


EXPECTED_ADMINISTRATION_SIDEBAR_ENTRIES = (
    ("/system/audit", "Audit"),
    ("/system/logs", "Operational Logs"),
    ("/about/notices", "Third-party notices & licences"),
    ("/system/changelog", "Changelog"),
    ("/system/licence", "Licence"),
    ("/about", "About"),
)


def _main_nav(text):
    match = re.search(
        r'<nav aria-label="Main navigation">(?P<nav>.*?)</nav>',
        text, re.DOTALL)
    assert match is not None
    return match.group("nav")


def _parse_nav(text):
    parser = _NavFragmentParser()
    parser.feed(_main_nav(text))
    parser.close()
    return parser.root


def _has_class(node, class_name):
    return class_name in node.attrs.get("class", "").split()


def _direct_elements(node, tag):
    return [child for child in node.children
            if isinstance(child, _NavNode) and child.tag == tag]


def _descendants(node, tag=None):
    for child in node.children:
        if not isinstance(child, _NavNode):
            continue
        if tag is None or child.tag == tag:
            yield child
        yield from _descendants(child, tag)


def _is_descendant(node, ancestor):
    current = node.parent
    while current is not None:
        if current is ancestor:
            return True
        current = current.parent
    return False


def _nav_list(root):
    nav_lists = [node for node in _descendants(root, "ul")
                 if _has_class(node, "nav-list")]
    assert len(nav_lists) == 1
    return nav_lists[0]


def _direct_link(item):
    links = _direct_elements(item, "a")
    assert len(links) == 1
    return links[0]


def _primary_nav_entries(text):
    entries = []
    for item in _direct_elements(_nav_list(_parse_nav(text)), "li"):
        direct_links = _direct_elements(item, "a")
        if direct_links:
            entries.append((direct_links[0].attrs.get("href"),
                            direct_links[0].text()))
    return entries[:len(EXPECTED_DRUMLIN_PRIMARY_NAV)]


def _assert_stable_drumlin_primary_nav(text):
    assert _primary_nav_entries(text) == list(EXPECTED_DRUMLIN_PRIMARY_NAV)


def _projects_nav_item(root):
    for item in _direct_elements(_nav_list(root), "li"):
        direct_links = _direct_elements(item, "a")
        if direct_links and direct_links[0].attrs.get("href") == "/tm/projects":
            return item
    raise AssertionError("top-level Projects entry missing")


def _assert_project_nav_nested_under_projects(text, project_id):
    root = _parse_nav(text)
    projects_item = _projects_nav_item(root)
    projects_link = _direct_link(projects_item)
    assert projects_link.attrs.get("href") == "/tm/projects"

    trees = [node for node in _direct_elements(projects_item, "ul")
             if _has_class(node, "nav-project-tree")]
    assert len(trees) == 1
    details = [node for node in _descendants(trees[0], "details")
               if _has_class(node, "nav-current-project")]
    assert len(details) == 1
    detail = details[0]
    assert "open" in detail.attrs
    assert _is_descendant(detail, projects_item)
    all_project_details = [
        node for node in _descendants(_nav_list(root), "details")
        if _has_class(node, "nav-current-project")]
    assert all_project_details == [detail]

    summaries = _direct_elements(detail, "summary")
    assert len(summaries) == 1
    summary = summaries[0]
    assert summary.text() == "Webshop expansion SHOP"
    span_classes = {
        class_name
        for span in _descendants(summary, "span")
        for class_name in span.attrs.get("class", "").split()
    }
    assert "nav-current-project-name" in span_classes
    assert "nav-current-project-code" in span_classes
    assert "Current project" not in _main_nav(text)

    tab_lists = [node for node in _descendants(detail, "ul")
                 if _has_class(node, "nav-project-tab-list")]
    assert len(tab_lists) == 1
    tabs = []
    for item in _direct_elements(tab_lists[0], "li"):
        tabs.append(_direct_link(item))
    assert [(tab.text(), tab.attrs.get("href")) for tab in tabs] == [
        ("Overview", f"/tm/projects/{project_id}"),
        ("Requirements", f"/tm/projects/{project_id}/requirements"),
        ("Test Plans", f"/tm/projects/{project_id}/plans"),
        ("Test Cases", f"/tm/projects/{project_id}/spec"),
        ("Settings", f"/tm/projects/{project_id}/settings"),
    ]
    return detail, tabs


def _sidebar_header(text):
    match = re.search(
        r'<aside class="sidebar">(?P<header>.*?)<nav aria-label="Main navigation">',
        text, re.DOTALL)
    assert match is not None
    return match.group("header")


def _assert_sidebar_header_project_context(text, url, name, code=None):
    header = _sidebar_header(text)
    module_pos = header.index('class="sidebar-brand-subtitle"')
    context_pos = header.index('class="sidebar-project-context"')
    badge_pos = header.index('class="workspace-badge"')
    assert module_pos < context_pos < badge_pos

    link = re.search(
        rf'<a class="sidebar-project-context-link(?P<classrest>[^\"]*)" '
        rf'href="{re.escape(url)}"(?P<attrs>[^>]*)>(?P<body>.*?)</a>',
        header, re.DOTALL)
    assert link is not None
    body = " ".join(link.group("body").split())
    assert 'class="sidebar-project-context-name"' in body
    assert name in body
    if code is None:
        assert 'class="sidebar-project-context-code"' not in body
    else:
        assert 'class="sidebar-project-context-code"' in body
        assert code in body
    assert 'class="sidebar-project-context-label"' not in header
    assert "Current project" not in header


def _assert_sidebar_header_project(text, project_id):
    _assert_sidebar_header_project_context(
        text, f"/tm/projects/{project_id}", "Webshop expansion", "SHOP")


def test_project_sidebar_nests_selected_project_under_projects_entry(client, app):
    with app.app_context():
        project_id = _create_project()
    login(client, "admin")

    page = client.get(f"/tm/projects/{project_id}/spec")
    assert page.status_code == 200
    text = page.get_data(as_text=True)

    nav = _main_nav(text)
    badge_pos = text.index('class="workspace-badge"')
    projects_pos = nav.index('>Projects</a>')
    group_pos = nav.index('class="nav-sub nav-current-project"')
    search_pos = nav.index('>Search</a>')
    templates_pos = nav.index('>My templates</a>')
    assert badge_pos < text.index('>Home</a>')
    assert projects_pos < group_pos < search_pos < templates_pos
    _assert_stable_drumlin_primary_nav(text)

    _, tabs = _assert_project_nav_nested_under_projects(text, project_id)
    active_tabs = [tab for tab in tabs
                   if tab.attrs.get("aria-current") == "page"]
    assert len(active_tabs) == 1
    assert active_tabs[0].text() == "Test Cases"
    assert "active" in active_tabs[0].attrs.get("class", "").split()


def test_sidebar_header_project_line_across_project_pages_and_execution(client, app):
    with app.app_context():
        project_id = _create_project()
    login(client, "admin")

    client.post(f"/tm/projects/{project_id}/cases/new", data={
        "title": "Sidebar execution case", "importance": "high",
        "execution_type": "manual", "step_action": ["open checkout"],
        "step_expected": ["checkout opens"]}, follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/new",
                data={"name": "Sidebar plan"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=project_id).one()
        case = TMTestCase.query.filter_by(project_id=project_id).one()
        ids = {"plan": plan.id, "case": case.id}
    client.post(f"/tm/projects/{project_id}/plans/{ids['plan']}/entries/add",
                data={"case_ids": [ids["case"]]}, follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/{ids['plan']}/state",
                data={"action": "activate", "reason": "test lifecycle reason"}, follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/{ids['plan']}/builds/new",
                data={"name": "sidebar build"}, follow_redirects=True)
    with app.app_context():
        ids["build"] = TMBuild.query.filter_by(plan_id=ids["plan"]).one().id

    paths = (
        f"/tm/projects/{project_id}",
        f"/tm/projects/{project_id}/requirements",
        f"/tm/projects/{project_id}/plans",
        f"/tm/projects/{project_id}/spec",
        f"/tm/projects/{project_id}/settings",
        f"/tm/projects/{project_id}/plans/{ids['plan']}/execute"
        f"?build={ids['build']}",
    )
    for path in paths:
        page = client.get(path)
        assert page.status_code == 200, path
        _assert_sidebar_header_project(
            page.get_data(as_text=True), project_id)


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
            assert nav.index('>Projects</a>') < nav.index(
                'class="nav-sub nav-current-project"') < nav.index(
                '>Search</a>'), path


def test_project_overview_selection_marks_overview_tab_as_current(client, app):
    with app.app_context():
        project_id = _create_project()
    login(client, "admin")

    page = client.get(f"/tm/projects/{project_id}")
    assert page.status_code == 200
    _, tabs = _assert_project_nav_nested_under_projects(
        page.get_data(as_text=True), project_id)
    overview = tabs[0]
    assert overview.text() == "Overview"
    assert "active" in overview.attrs.get("class", "").split()
    assert overview.attrs.get("aria-current") == "page"


def test_sidebar_has_no_empty_current_project_artifact_outside_project(client):
    login(client, "admin")
    for path in ("/tm/home", "/tm/projects", "/tm/search"):
        page = client.get(path)
        assert page.status_code == 200, path
        text = page.get_data(as_text=True)
        assert 'class="workspace-badge"' in text
        assert "nav-current-project" not in text
        assert "sidebar-project-context" not in text
        assert "Current project" not in text


def test_firn_project_sidebar_header_follows_project_and_execution_context(
        client, app):
    with app.app_context():
        project = Project(name="Automation regression", description="")
        db.session.add(project)
        db.session.flush()
        execution = Execution(project_id=project.id, source_sha="abc",
                              created_by="admin")
        db.session.add(execution)
        db.session.commit()
        project_id = project.id
        execution_id = execution.id
    login(client, "admin")

    for path in (f"/projects/{project_id}", f"/executions/{execution_id}"):
        page = client.get(path)
        assert page.status_code == 200, path
        _assert_sidebar_header_project_context(
            page.get_data(as_text=True), f"/projects/{project_id}",
            "Automation regression")


def test_firn_workspace_uses_same_module_label_shell(client):
    login(client, "admin")
    page = client.get("/")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "Arktos Firn</span>" in text
    assert 'class="workspace-badge" aria-label="Current workspace">Arktos Firn</div>' in text
    assert "sidebar-project-context" not in text


def test_legacy_module_off_firn_project_shell_omits_workspace_context(client, app):
    with app.app_context():
        project = Project(name="Legacy automation", description="")
        db.session.add(project)
        db.session.commit()
        project_id = project.id
        modules.set_enabled(modules.MODULE_TM, False, "test")
        modules.invalidate_cache()
    login(client, "admin")

    page = client.get(f"/projects/{project_id}")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "sidebar-brand-subtitle" not in text
    assert "workspace-badge" not in text
    assert "sidebar-project-context" not in text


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


def test_current_project_group_is_visually_nested_with_sidebar_tokens():
    css = Path("testorchestrator/static/css/app.css").read_text(
        encoding="utf-8")
    tree_rule = re.search(r"\.nav-project-tree\s*\{(?P<body>.*?)\}", css,
                          re.DOTALL)
    group_rule = re.search(r"\.nav-current-project\s*\{(?P<body>.*?)\}",
                           css, re.DOTALL)
    summary_rule = re.search(
        r"\.nav-current-project\s*>\s*summary\s*\{(?P<body>.*?)\}",
        css, re.DOTALL)
    tab_rule = re.search(
        r"\.nav-project-tab-list\s+a\s*\{(?P<body>.*?)\}", css,
        re.DOTALL)
    assert tree_rule is not None
    assert group_rule is not None
    assert summary_rule is not None
    assert tab_rule is not None
    assert "list-style: none" in tree_rule.group("body")
    assert "border-left: 1px solid var(--sidebar-section-border)" in \
        group_rule.group("body")
    assert "padding-left: 1.2rem" in summary_rule.group("body")
    assert "padding-left: 2rem" in tab_rule.group("body")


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


def test_sidebar_header_project_context_uses_sidebar_tokens():
    css = Path("testorchestrator/static/css/app.css").read_text(
        encoding="utf-8")
    context_rule = re.search(
        r"\.sidebar-project-context\s*\{(?P<body>.*?)\}", css, re.DOTALL)
    link_rule = re.search(
        r"\.sidebar-project-context-link\s*\{(?P<body>.*?)\}", css,
        re.DOTALL)
    code_rule = re.search(
        r"\.sidebar-project-context-code\s*\{(?P<body>.*?)\}", css,
        re.DOTALL)
    assert context_rule is not None
    assert link_rule is not None
    assert code_rule is not None
    assert "color: var(--sidebar-fg)" in link_rule.group("body")
    assert "color: var(--sidebar-section-fg)" in code_rule.group("body")
    assert re.search(
        r"\.sidebar-project-context-link:focus-visible\s*\{[^}]*"
        r"box-shadow: var\(--focus-ring\)",
        css, re.DOTALL) is not None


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
        project_foreground = _token(block, "sidebar-fg")
        project_ratio = _contrast_ratio(project_foreground, background)
        assert project_ratio >= 4.5, (
            f"{theme} sidebar project text contrast is {project_ratio:.2f}:1")
        border = _token(block, "sidebar-section-border")
        border_ratio = _contrast_ratio(border, background)
        assert border_ratio >= 3.0, (
            f"{theme} sidebar section border contrast is {border_ratio:.2f}:1")


def _administration_details(text):
    root = _parse_nav(text)
    matches = [node for node in _descendants(root, "details")
               if "data-nav-admin" in node.attrs]
    assert len(matches) == 1
    return matches[0]


def _administration_direct_items(details):
    lists = _direct_elements(details, "ul")
    assert len(lists) == 1
    return _direct_elements(lists[0], "li")


def test_administration_sidebar_direct_entries_are_stable(client):
    login(client, "admin")

    page = client.get("/")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    administration = _administration_details(text)

    assert _summary_text(administration) == "Administration"
    items = _administration_direct_items(administration)
    assert len(items) == len(EXPECTED_ADMINISTRATION_SIDEBAR_ENTRIES) + 1
    settings_details = _direct_elements(items[0], "details")
    assert len(settings_details) == 1
    assert "data-nav-settings" in settings_details[0].attrs
    actual = [(link.attrs.get("href"), link.text())
              for link in [_direct_link(item) for item in items[1:]]]
    assert actual == list(EXPECTED_ADMINISTRATION_SIDEBAR_ENTRIES)


def test_user_menu_omits_duplicate_about_entry_and_dialog(client):
    login(client, "admin")

    page = client.get("/")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    menu_match = re.search(
        r'<ul id="user-menu-list".*?</ul>', text, re.DOTALL)
    assert menu_match is not None
    menu = menu_match.group(0)

    assert 'id="account-menu-item"' in menu
    assert "Sign out" in menu
    assert 'id="about-menu-item"' not in menu
    assert 'href="/about"' not in menu
    assert ">About</a>" not in menu
    assert 'id="about-dialog"' not in text
    assert 'id="about-close"' not in text
    assert "js/about.js" not in text
    assert not Path("testorchestrator/static/js/about.js").exists()


def _settings_details(text):
    root = _parse_nav(text)
    matches = [node for node in _descendants(root, "details")
               if "data-nav-settings" in node.attrs]
    assert len(matches) == 1
    return matches[0]


def _summary_text(details):
    summaries = _direct_elements(details, "summary")
    assert len(summaries) == 1
    return summaries[0].text()


def _details_link_entries(details):
    lists = _direct_elements(details, "ul")
    assert len(lists) == 1
    return [(link.attrs.get("href"), link.text())
            for link in _descendants(lists[0], "a")]


def _settings_group_details(text):
    settings = _settings_details(text)
    outer_lists = _direct_elements(settings, "ul")
    assert len(outer_lists) == 1
    groups = {}
    for item in _direct_elements(outer_lists[0], "li"):
        for details in _direct_elements(item, "details"):
            key = details.attrs.get("data-nav-settings-group")
            if key:
                groups[key] = details
    return settings, outer_lists[0], groups


EXPECTED_SETTINGS_SIDEBAR_GROUPS = {
    "general": (
        "General",
        [
            ("/system/modules", "Modules"),
            ("/system/network", "Network & certificates"),
            ("/system/database", "Database"),
            ("/system/backup", "Backup & restore"),
            ("/system/validation", "Validation"),
            ("/system/licence", "Licence"),
            ("/system/users", "Users"),
            ("/system/sso/", "SSO & authentication"),
            ("/system/secrets", "Credentials"),
            ("/system/health", "Health & services"),
            ("/system/audit-settings", "Audit settings"),
            ("/system/health#system-alarms", "Alarm settings"),
            ("/system/logs/retention", "Operational log retention"),
        ],
    ),
    "drumlin": (
        "Drumlin",
        [
            ("/tm/settings/attachments", "Attachment settings"),
            ("/tm/settings/storage", "Storage destinations"),
            ("/tm/settings/review", "Review workflow"),
            ("/tm/settings/project-options", "Project option defaults"),
            ("/tm/settings/copy", "Copy settings"),
            ("/tm/settings/documents", "Document settings"),
            ("/tm/settings/home-page", "Home page widgets"),
            ("/tm/settings/watching", "Watching"),
            ("/tm/settings/custom-fields", "Custom fields"),
            ("/tm/settings/issue-trackers", "Issue trackers"),
            ("/tm/settings/repositories", "Code repositories"),
            ("/tm/settings/requirement-sources", "Requirement sources"),
            ("/tm/settings/templates", "Text templates"),
            ("/tm/settings/api", "REST API settings"),
            ("/tm/settings/extensions", "Extensions"),
            ("/tm/settings/audit-review", "Audit review settings"),
        ],
    ),
    "firn": (
        "Firn",
        [
            ("/system/infrastructure", "Workers & runtimes"),
            ("/system/integrations", "Infrastructure"),
            ("/system/reporting", "Reports, storage & retention"),
            ("/reconciliation", "Reconciliation"),
        ],
    ),
}


def test_settings_sidebar_uses_module_groups_with_exact_destinations(client):
    login(client, "admin")

    page = client.get("/system/settings")
    assert page.status_code == 200
    settings, outer_list, groups = _settings_group_details(
        page.get_data(as_text=True))

    assert _summary_text(settings) == "Settings"
    direct_links = [link for item in _direct_elements(outer_list, "li")
                    for link in _direct_elements(item, "a")]
    assert [(link.attrs.get("href"), link.text()) for link in direct_links] == [
        ("/system/settings", "Overview")]
    assert list(groups) == ["general", "drumlin", "firn"]
    for key, (label, links) in EXPECTED_SETTINGS_SIDEBAR_GROUPS.items():
        assert _summary_text(groups[key]) == label
        assert _details_link_entries(groups[key]) == links


def test_settings_sidebar_group_visibility_follows_module_states(client, app):
    login(client, "admin")
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "test")
        modules.invalidate_cache()

    text = client.get("/system/settings").get_data(as_text=True)
    _, _, groups = _settings_group_details(text)
    assert list(groups) == ["general", "firn"]

    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.set_enabled(modules.MODULE_TO, False, "test")
        modules.invalidate_cache()
    text = client.get("/system/settings").get_data(as_text=True)
    _, _, groups = _settings_group_details(text)
    assert list(groups) == ["general", "drumlin"]

    with app.app_context():
        modules.set_enabled(modules.MODULE_TO, True, "test")
        modules.invalidate_cache()


def test_settings_sidebar_group_open_state_uses_per_group_cookies(client):
    login(client, "admin")
    client.set_cookie("to_settings_nav_drumlin_open", "1")

    text = client.get("/system/settings").get_data(as_text=True)
    _, _, groups = _settings_group_details(text)

    assert "open" not in groups["general"].attrs
    assert "open" in groups["drumlin"].attrs
    assert "open" not in groups["firn"].attrs


def test_settings_pages_render_module_group_breadcrumb(client):
    login(client, "admin")
    expectations = (
        ("/system/network", "General", "Network & certificates"),
        ("/tm/settings/copy", "Arktos Drumlin", "Copy settings"),
        ("/system/reporting", "Arktos Firn", "Reports, storage & retention"),
    )
    for path, group, label in expectations:
        page = client.get(path)
        assert page.status_code == 200, path
        text = page.get_data(as_text=True)
        assert 'class="settings-breadcrumb"' in text
        assert '>Settings</a>' in text
        assert group in text
        escaped_label = label.replace("&", "&amp;")
        assert f'aria-current="page">{escaped_label}</span>' in text
