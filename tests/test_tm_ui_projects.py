"""Projects list layout, filtering, privacy and theme regressions (T77)."""

import html as html_lib
import re
from datetime import datetime
from pathlib import Path
import threading

import pytest
import werkzeug.serving

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.exec_models import TMExecution, TMResultStatus
from testorchestrator.tm.models import (TMBuild, TMMemberPlan, TMPlan,
                                        TMPlanStatus, TMProject,
                                        TMProjectMember,
                                        TMProjectStatus, TMRequirement,
                                        TMTestCase, TMTestCaseVersion,
                                        TMVisibility)
from tests.conftest import login

ADMIN = "admin"
TEST_MANAGER = "test_manager"
TESTER = "tester"
PROJECTS_URL = "/tm/projects"
ARCHIVED_PARAM = "archived"
ARCHIVED_PROJECT_NAME = "Archived Archive"
PAGE_PROJECT_PREFIX = "PageProject"
PAGE_PROJECT_LAST = PAGE_PROJECT_PREFIX + "051"
SORT_ALPHA = "Alpha Sort"
SORT_BETA = "Beta Sort"
SORT_GAMMA = "Gamma Sort"
EMPTY_FILTER_TEXT = "No projects match the current filters"
EXPECTED_WIDTHS = (28, 16, 8, 12, 8, 18, 10)
RESTRICTED_FACTS_PROJECT = "Restricted Plan Facts"
STYLESHEET = Path(__file__).resolve().parents[1] / "testorchestrator" / \
    "static" / "css" / "app.css"


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _add_project(code, name, status=TMProjectStatus.ACTIVE,
                 visibility=TMVisibility.PRIVATE, owner=ADMIN, members=()):
    project = TMProject(code=code, name=name, owner=owner, created_by=ADMIN,
                        status=status, visibility=visibility)
    db.session.add(project)
    db.session.flush()
    for username in members:
        user = User.query.filter_by(username=username).one()
        db.session.add(TMProjectMember(
            project_id=project.id, user_id=user.id, added_by=ADMIN))
    return project


def _add_content(project, cases=0, requirements=0, plan_statuses=()):
    for index in range(cases):
        db.session.add(TMTestCase(
            project_id=project.id,
            identifier=f"{project.code}-TC-{index + 1:04d}",
            created_by=ADMIN))
    for index in range(requirements):
        db.session.add(TMRequirement(
            project_id=project.id,
            identifier=f"{project.code}-REQ-{index + 1:04d}",
            created_by=ADMIN))
    for index, status in enumerate(plan_statuses):
        db.session.add(TMPlan(
            project_id=project.id,
            identifier=f"{project.code}-PLAN-{index + 1:04d}",
            name=f"{project.name} plan {index + 1}", status=status,
            created_by=ADMIN))


def _add_execution(project, plan=None):
    case = TMTestCase(project_id=project.id,
                      identifier=f"{project.code}-TC-9000",
                      created_by=ADMIN)
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(case_id=case.id, version=1,
                                title="Executed case", author=ADMIN)
    if plan is None:
        plan = TMPlan(project_id=project.id,
                      identifier=f"{project.code}-PLAN-9000",
                      name=f"{project.name} execution plan",
                      status=TMPlanStatus.ACTIVE, created_by=ADMIN)
    db.session.add_all((version, plan))
    db.session.flush()
    build = TMBuild(plan_id=plan.id, name="execution build",
                    created_by=ADMIN)
    db.session.add(build)
    db.session.flush()
    db.session.add(TMExecution(
        plan_id=plan.id, case_id=case.id, build_id=build.id,
        case_version_id=version.id, status=TMResultStatus.PASSED,
        executor=ADMIN, recorded_at=datetime(2026, 3, 5, 12, 30)))


@pytest.fixture
def project_list_scenario(app):
    with app.app_context():
        alpha = _add_project(
            "ALP", "Alpha Operations", visibility=TMVisibility.INTERNAL,
            members=(ADMIN, TESTER))
        _add_content(alpha, cases=2, requirements=2,
                     plan_statuses=(TMPlanStatus.DRAFT,))
        _add_execution(alpha)
        beta = _add_project(
            "BETA", "Beta Holdout", status=TMProjectStatus.ON_HOLD,
            visibility=TMVisibility.INTERNAL, members=(TEST_MANAGER,))
        _add_content(beta, cases=1, requirements=1)
        closed = _add_project(
            "CLS", "Closed Compliance", status=TMProjectStatus.CLOSED,
            visibility=TMVisibility.PRIVATE)
        archived = _add_project(
            "ARC", ARCHIVED_PROJECT_NAME, status=TMProjectStatus.ARCHIVED,
            visibility=TMVisibility.INTERNAL)
        db.session.commit()
        return {
            "alpha": alpha.id, "beta": beta.id,
            "closed": closed.id, "archived": archived.id,
        }


def _filter_form(html):
    for match in re.finditer(
            r'<form\b(?P<attrs>[^>]*)>(?P<body>.*?)</form>',
            html, re.DOTALL):
        if "projects-filter" in match.group("attrs"):
            return match
    raise AssertionError("projects filter form missing")


def _rows(html):
    return re.findall(r'<tr class="projects-row">(?P<body>.*?)</tr>',
                      html, re.DOTALL)


def _text(fragment):
    return html_lib.unescape(re.sub(r"\s+", " ", re.sub(
        r"<[^>]+>", " ", fragment))).strip()


def _row_for(html, name):
    matches = [row for row in _rows(html) if name in row]
    assert len(matches) == 1
    return matches[0]


def _project_names(html):
    names = []
    for row in _rows(html):
        match = re.search(r'class="projects-name"[^>]*>([^<]+)</a>', row)
        assert match, "project row missing its primary link"
        names.append(match.group(1))
    return names


def test_projects_list_uses_wide_enriched_modern_layout(
        client, project_list_scenario):
    login(client, ADMIN)
    response = client.get(PROJECTS_URL)
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert 'class="content content-wide"' in html
    form = _filter_form(html)
    body = form.group("body")
    assert html.count('type="search"') == 1
    assert body.count('type="search"') == 1
    assert body.count('name="q"') == 1
    assert body.count('name="status"') == 1
    assert body.count('name="archived"') == 1
    assert ">Show archived<" not in html
    assert ">Hide archived<" not in html
    assert 'class="data-table projects-table"' in html

    alpha = _row_for(html, "Alpha Operations")
    assert "projects-status-badge success" in alpha
    assert "projects-visibility-badge" in alpha
    assert "Internal" in alpha
    assert re.search(r'projects-member-count">2<', alpha)
    assert re.findall(r'projects-count-value">(\d+)<', alpha) == ["3", "2"]
    assert re.search(r'projects-plan-count">1<', alpha)
    assert "projects-execution-time" in alpha
    assert "Closed Compliance" in html
    assert ARCHIVED_PROJECT_NAME not in html


def test_project_directory_counts_pluralize_and_timestamp_is_structured(
        client, project_list_scenario):
    login(client, ADMIN)
    html = client.get(PROJECTS_URL).get_data(as_text=True)

    beta = _row_for(html, "Beta Holdout")
    assert re.search(
        r'projects-member-count">1</strong>\s*'
        r'<span class="projects-count-label">member</span>', beta)
    beta_text = _text(beta)
    assert "1 member" in beta_text
    assert "1 members" not in beta_text
    assert "1 case" in beta_text
    assert "1 cases" not in beta_text
    assert "1 requirement" in beta_text
    assert "1 requirements" not in beta_text

    alpha = _row_for(html, "Alpha Operations")
    alpha_text = _text(alpha)
    assert "2 members" in alpha_text
    assert "3 cases" in alpha_text
    assert "2 requirements" in alpha_text
    assert re.search(
        r'projects-count-label">case</span>', alpha) is None

    assert 'class="projects-execution-time"' in alpha
    segments = [_text(segment) for segment in re.findall(
        r'<span class="projects-execution-segment[^>]*>(.*?)</span>',
        alpha, re.DOTALL)]
    assert segments == ["2026-03-05 12:30", "+00:00 UTC"]


def test_project_timestamp_parts_preserve_nonutc_compliance_information(
        client, app, project_list_scenario):
    with app.app_context():
        admin = User.query.filter_by(username=ADMIN).one()
        admin.timezone = "Europe/Budapest"
        db.session.commit()
    login(client, ADMIN)

    html = client.get(PROJECTS_URL).get_data(as_text=True)
    alpha = _row_for(html, "Alpha Operations")
    segments = [_text(segment) for segment in re.findall(
        r'<span class="projects-execution-segment[^>]*>(.*?)</span>',
        alpha, re.DOTALL)]
    assert segments == [
        "2026-03-05 13:30",
        "+01:00 Europe/Budapest",
        "UTC 2026-03-05 12:30 +00:00",
    ]
    created_lines = [_text(line) for line in re.findall(
        r'<span class="projects-created-line[^>]*>(.*?)</span>',
        alpha, re.DOTALL)]
    assert len(created_lines) == 3
    assert created_lines[0].startswith("Created ")
    assert created_lines[1] == "+01:00 Europe/Budapest"
    assert re.fullmatch(
        r"UTC \d{4}-\d{2}-\d{2} \d{2}:\d{2} \+00:00",
        created_lines[2])


def test_search_matches_name_or_code_and_treats_wildcards_literally(
        client, app):
    with app.app_context():
        _add_project("ALX", "Alpha Regression",
                     visibility=TMVisibility.INTERNAL)
        _add_project("BET", "Beta API", visibility=TMVisibility.INTERNAL)
        _add_project("ZULU", "Gamma Release",
                     visibility=TMVisibility.INTERNAL)
        _add_project("PCT", "100% Coverage",
                     visibility=TMVisibility.INTERNAL)
        db.session.commit()
    login(client, ADMIN)

    by_name = client.get(PROJECTS_URL, query_string={"q": "alpha"}) \
        .get_data(as_text=True)
    assert _project_names(by_name) == ["Alpha Regression"]
    by_code = client.get(PROJECTS_URL, query_string={"q": "zul"}) \
        .get_data(as_text=True)
    assert _project_names(by_code) == ["Gamma Release"]
    literal = client.get(PROJECTS_URL, query_string={"q": "%"}) \
        .get_data(as_text=True)
    assert _project_names(literal) == ["100% Coverage"]


def test_archived_control_status_filter_and_search_compose(
        client, project_list_scenario):
    login(client, ADMIN)

    default_html = client.get(PROJECTS_URL).get_data(as_text=True)
    assert ARCHIVED_PROJECT_NAME not in default_html
    included_html = client.get(
        PROJECTS_URL, query_string={ARCHIVED_PARAM: "1"}).get_data(as_text=True)
    assert ARCHIVED_PROJECT_NAME in included_html

    searched = client.get(
        PROJECTS_URL,
        query_string={"q": "archive", ARCHIVED_PARAM: "1"}).get_data(as_text=True)
    assert _project_names(searched) == [ARCHIVED_PROJECT_NAME]
    on_hold = client.get(
        PROJECTS_URL, query_string={"status": "on_hold"}).get_data(as_text=True)
    assert _project_names(on_hold) == ["Beta Holdout"]
    archived = client.get(
        PROJECTS_URL, query_string={"status": TMProjectStatus.ARCHIVED.value}).get_data(as_text=True)
    assert _project_names(archived) == [ARCHIVED_PROJECT_NAME]


def test_private_projects_never_leak_through_search_or_archived_results(
        client, app):
    with app.app_context():
        _add_project("SEC", "Secret Private Project",
                     visibility=TMVisibility.PRIVATE)
        _add_project("OLD", "Secret Archived Private",
                     status=TMProjectStatus.ARCHIVED,
                     visibility=TMVisibility.PRIVATE)
        _add_project("PUB", "Public Internal Project",
                     visibility=TMVisibility.INTERNAL)
        db.session.commit()
    login(client, TEST_MANAGER)

    html = client.get(
        PROJECTS_URL,
        query_string={"q": "secret", ARCHIVED_PARAM: "1"}).get_data(as_text=True)
    assert "Secret Private Project" not in html
    assert "Secret Archived Private" not in html
    assert EMPTY_FILTER_TEXT in html
    visible = client.get(PROJECTS_URL).get_data(as_text=True)
    assert "Public Internal Project" in visible


def test_archived_only_empty_state_offers_integrated_inclusion(client, app):
    with app.app_context():
        _add_project("ONLY", ARCHIVED_PROJECT_NAME,
                     status=TMProjectStatus.ARCHIVED,
                     visibility=TMVisibility.INTERNAL)
        db.session.commit()
    login(client, ADMIN)

    html = client.get(PROJECTS_URL).get_data(as_text=True)
    assert not _rows(html)
    assert "No non-archived projects visible" in html
    assert 'href="/tm/projects?archived=1"' in html
    included = client.get(
        PROJECTS_URL, query_string={ARCHIVED_PARAM: "1"})
    assert _project_names(included.get_data(as_text=True)) == [
        ARCHIVED_PROJECT_NAME]


def test_project_facts_respect_selected_plan_visibility(client, app):
    with app.app_context():
        project = _add_project("RPL", RESTRICTED_FACTS_PROJECT,
                               visibility=TMVisibility.INTERNAL)
        tester = User.query.filter_by(username=TESTER).one()
        tester.tm_access = True
        member = TMProjectMember(
            project_id=project.id, user_id=tester.id,
            project_role="tester", plan_access="selected", added_by=ADMIN)
        db.session.add(member)
        hidden_plan = TMPlan(
            project_id=project.id, identifier="RPL-PLAN-HIDDEN",
            name="Restricted hidden plan", status=TMPlanStatus.ACTIVE,
            created_by=ADMIN)
        visible_plan = TMPlan(
            project_id=project.id, identifier="RPL-PLAN-VISIBLE",
            name="Restricted visible plan", status=TMPlanStatus.ACTIVE,
            created_by=ADMIN)
        db.session.add_all((hidden_plan, visible_plan))
        db.session.flush()
        db.session.add(TMMemberPlan(member_id=member.id,
                                    plan_id=visible_plan.id))
        _add_execution(project, hidden_plan)
        db.session.commit()

    login(client, TESTER)
    tester_html = client.get(PROJECTS_URL).get_data(as_text=True)
    tester_row = _row_for(tester_html, RESTRICTED_FACTS_PROJECT)
    assert re.search(r'projects-plan-count">1<', tester_row)
    assert "projects-no-execution" in tester_row

    login(client, ADMIN)
    admin_html = client.get(PROJECTS_URL).get_data(as_text=True)
    admin_row = _row_for(admin_html, RESTRICTED_FACTS_PROJECT)
    assert re.search(r'projects-plan-count">2<', admin_row)
    assert "projects-execution-time" in admin_row


def test_project_list_paginates_after_fifty_and_preserves_filters(
        client, app):
    with app.app_context():
        for index in range(51):
            status = (TMProjectStatus.ARCHIVED if index == 50
                      else TMProjectStatus.ACTIVE)
            _add_project(f"P{index:03d}", f"{PAGE_PROJECT_PREFIX}{index + 1:03d}",
                         status=status, visibility=TMVisibility.INTERNAL)
        db.session.commit()
    login(client, ADMIN)

    first = client.get(
        PROJECTS_URL,
        query_string={"q": PAGE_PROJECT_PREFIX, ARCHIVED_PARAM: "1"})
    first_html = first.get_data(as_text=True)
    assert len(_rows(first_html)) == 50
    assert "Page 1 of 2" in first_html
    assert "page=2" in first_html
    assert ARCHIVED_PARAM + "=1" in first_html
    assert "q=PageProject" in first_html

    second = client.get(
        PROJECTS_URL,
        query_string={"q": PAGE_PROJECT_PREFIX, ARCHIVED_PARAM: "1", "page": "2"})
    second_html = second.get_data(as_text=True)
    assert len(_rows(second_html)) == 1
    assert PAGE_PROJECT_LAST in second_html
    assert "Page 2 of 2" in second_html


def test_project_list_sorting_and_filter_empty_state(client, app):
    with app.app_context():
        _add_project("AAA", SORT_ALPHA, owner="zoe",
                     visibility=TMVisibility.INTERNAL)
        _add_project("BBB", SORT_BETA, owner="amy",
                     visibility=TMVisibility.INTERNAL)
        _add_project("CCC", SORT_GAMMA, owner="mike",
                     visibility=TMVisibility.INTERNAL)
        db.session.commit()
    login(client, ADMIN)

    ascending = client.get(
        PROJECTS_URL,
        query_string={"sort": "owner", "direction": "asc"})
    assert _project_names(ascending.get_data(as_text=True)) == [
        SORT_BETA, SORT_GAMMA, SORT_ALPHA]
    descending = client.get(
        PROJECTS_URL,
        query_string={"sort": "owner", "direction": "desc"})
    assert _project_names(descending.get_data(as_text=True)) == [
        SORT_ALPHA, SORT_GAMMA, SORT_BETA]

    empty = client.get(PROJECTS_URL, query_string={"q": "missing"})
    empty_html = empty.get_data(as_text=True)
    assert EMPTY_FILTER_TEXT in empty_html
    assert "Clear filters" in empty_html
    assert 'class="empty-state projects-empty-state"' in empty_html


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


def _explicit_theme_tokens(css, theme):
    pattern = re.compile(
        rf'html\[data-theme="{theme}"\]\s*\{{(?P<body>.*?)\}}',
        re.DOTALL)
    for match in pattern.finditer(css):
        if "--panel" in match.group("body"):
            return match.group("body")
    raise AssertionError(f"core tokens missing for explicit {theme} theme")


def _token(block, name):
    match = re.search(
        rf"--{re.escape(name)}:\s*(#[0-9A-Fa-f]{{6}})\s*;", block)
    assert match, f"token --{name} missing"
    return match.group(1)


def test_project_list_styles_are_token_based_responsive_and_theme_safe():
    css = STYLESHEET.read_text(encoding="utf-8")
    start = css.index("/* Projects list page layout")
    projects_css = css[start:]
    next_component = projects_css.find("/*", 10)
    if next_component != -1:
        projects_css = projects_css[:next_component]
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", projects_css)
    assert "grid-template-columns" in projects_css
    assert "overflow-x: auto" in projects_css
    assert "min-width: 60rem" in projects_css
    assert "font-size: var(--fs-sm)" in projects_css
    assert "padding: 0.65rem 0.75rem" in projects_css
    assert "vertical-align: top" in projects_css
    assert "var(--panel)" in projects_css
    assert "var(--border)" in projects_css
    for index, width in enumerate(EXPECTED_WIDTHS, start=1):
        column_rules = re.search(
            rf"\.projects-table th:nth-child\({index}\),\s*"
            rf"\.projects-table td:nth-child\({index}\)\s*\{{(?P<body>[^}}]+)\}}",
            projects_css)
        assert column_rules, f"projects column {index} width rule missing"
        assert f"width: {width}%" in column_rules.group("body")
    assert ".projects-badge-list" in projects_css
    assert ".projects-stat-head" in projects_css
    assert ".projects-stat-cell" in projects_css
    assert "text-align: center" in projects_css
    assert ".projects-execution-segment" in projects_css
    assert "white-space: nowrap" in projects_css
    assert re.search(
        r"@media \(max-width: 44rem\).*?\.projects-header\s*\{[^}]*"
        r"flex-direction:\s*column", css, re.DOTALL)

def _available_chromium_executable(playwright_context):
    """Return an installed Chromium/Chrome executable for live-browser tests."""
    import os
    import shutil

    candidates = []
    explicit = os.environ.get("TO_TEST_BROWSER_EXECUTABLE")
    if explicit:
        candidates.append(Path(explicit))
    for command in ("chromium", "chromium-browser", "google-chrome", "chrome"):
        resolved = shutil.which(command)
        if resolved:
            candidates.append(Path(resolved))
    candidates.append(Path(playwright_context.chromium.executable_path))
    cache = Path.home() / ".cache" / "ms-playwright"
    if cache.is_dir():
        candidates.extend(sorted(
            cache.glob("chromium-*/chrome-linux*/chrome"), reverse=True))
        candidates.extend(sorted(
            cache.glob("chromium-*/chrome-linux/chrome"), reverse=True))
        candidates.extend(sorted(
            cache.glob(
                "chromium_headless_shell-*/chrome-headless-shell-linux*/"
                "chrome-headless-shell"),
            reverse=True))
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def test_browser_project_directory_table_geometry(
        app, project_list_scenario):
    """Live-browser regression for the balanced fixed-column directory."""
    with app.app_context():
        admin = User.query.filter_by(username=ADMIN).one()
        admin.timezone = "Europe/Budapest"
        db.session.commit()
    pytest.importorskip("playwright.sync_api", reason="playwright not installed")
    from playwright.sync_api import sync_playwright

    server = werkzeug.serving.make_server("127.0.0.1", 0, app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with sync_playwright() as playwright_context:
            executable = _available_chromium_executable(playwright_context)
            if not executable:
                pytest.skip("no Chromium/Chrome executable available")
            browser = playwright_context.chromium.launch(
                headless=True, executable_path=executable,
                args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 1366, "height": 760})
            try:
                page.goto(f"{base_url}/login")
                page.fill("input[name=username]", ADMIN)
                page.fill("input[name=password]", "TestPassword-12345")
                page.click("button[type=submit],input[type=submit]")
                page.wait_for_timeout(300)
                page.goto(f"{base_url}{PROJECTS_URL}")
                page.wait_for_load_state("networkidle")
                table_width = page.locator(".projects-table").bounding_box()["width"]
                header_widths = [
                    cell.bounding_box()["width"]
                    for cell in page.locator(".projects-table th").all()]
                wrap_width = page.locator(
                    ".projects-table-wrap").bounding_box()["width"]
                assert table_width <= wrap_width + 1
                assert len(header_widths) == len(EXPECTED_WIDTHS)
                for actual, expected in zip(header_widths, EXPECTED_WIDTHS):
                    assert abs((actual / table_width) - (expected / 100)) < 0.015
                assert header_widths[0] == max(header_widths)
                header_heights = [
                    cell.bounding_box()["height"]
                    for cell in page.locator(".projects-table th").all()]
                assert abs(header_heights[4] - header_heights[0]) <= 1
                vertical_alignment = page.eval_on_selector_all(
                    ".projects-table th,.projects-table td",
                    "cells => cells.map(cell => getComputedStyle(cell).verticalAlign)")
                assert vertical_alignment
                assert set(vertical_alignment) == {"top"}

                alpha = page.locator(
                    ".projects-row", has_text="Alpha Operations").first
                badge_boxes = [
                    badge.bounding_box()
                    for badge in alpha.locator(".projects-badge-list .badge").all()]
                assert len(badge_boxes) == 2
                assert abs(badge_boxes[0]["y"] - badge_boxes[1]["y"]) <= 1
                beta = page.locator(
                    ".projects-row", has_text="Beta Holdout").first
                beta_badge_boxes = [
                    badge.bounding_box()
                    for badge in beta.locator(".projects-badge-list .badge").all()]
                assert len(beta_badge_boxes) == 2
                assert abs(beta_badge_boxes[0]["y"] -
                           beta_badge_boxes[1]["y"]) <= 1

                latest_cell = alpha.locator(".projects-latest-cell")
                latest_box = latest_cell.bounding_box()
                segment_boxes = [
                    segment.bounding_box() for segment in
                    alpha.locator(".projects-execution-segment").all()]
                assert len(segment_boxes) == 3
                assert segment_boxes[0]["y"] < segment_boxes[1]["y"]
                for box in segment_boxes:
                    assert box["x"] >= latest_box["x"]
                    assert box["x"] + box["width"] <= (
                        latest_box["x"] + latest_box["width"] + 1)

                identity_box = alpha.locator(
                    ".projects-cell-identity").bounding_box()
                created_boxes = [
                    line.bounding_box() for line in
                    alpha.locator(".projects-created-line").all()]
                assert len(created_boxes) == 3
                assert created_boxes[0]["y"] < created_boxes[1]["y"]
                for box in created_boxes:
                    assert box["x"] >= identity_box["x"]
                    assert box["x"] + box["width"] <= (
                        identity_box["x"] + identity_box["width"] + 1)

                member_count = alpha.locator(".projects-count-inline").first
                member_text = " ".join(member_count.inner_text().split())
                assert member_text == "2 members"
                member_boxes = [
                    part.bounding_box() for part in
                    member_count.locator("strong,span").all()]
                assert abs(member_boxes[0]["y"] - member_boxes[1]["y"]) <= 1
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_project_components_use_readable_tokens_in_light_and_dark_themes():
    css = STYLESHEET.read_text(encoding="utf-8")
    for theme in ("light", "dark"):
        block = _explicit_theme_tokens(css, theme)
        panel = _token(block, "panel")
        text = _token(block, "text")
        muted = _token(block, "muted")
        border = _token(block, "border")
        assert _contrast_ratio(text, panel) >= 4.5, (
            f"{theme} projects text contrast is too low")
        assert _contrast_ratio(muted, panel) >= 4.5, (
            f"{theme} projects secondary-text contrast is too low")
        assert _contrast_ratio(border, panel) >= 1.2, (
            f"{theme} projects border disappears")
