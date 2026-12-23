"""Delta D20 phase 2: project navigation and execution interaction UI."""

import re
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.models import (TMBuild, TMInventoryItem, TMPlan,
                                        TMPlatform, TMProject, TMProjectMember,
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


@pytest.fixture
def scenario(client, app):
    with app.app_context():
        project = TMProject(code="UIX", name="UI execution", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.commit()
        project_id = project.id
    login(client, "admin")
    for number in (1, 2):
        client.post(f"/tm/projects/{project_id}/cases/new", data={
            "title": f"Keyboard case {number}",
            "summary": f"Summary {number}",
            "preconditions": f"Precondition {number}",
            "importance": "high", "execution_type": "manual",
            "step_action": [f"action {number}"],
            "step_expected": [f"expected {number}"]},
            follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/new",
                data={"name": "Keyboard plan"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=project_id).one()
        cases = TMTestCase.query.filter_by(project_id=project_id).order_by(
            TMTestCase.identifier).all()
        ids = {"project": project_id, "plan": plan.id,
               "cases": [case.id for case in cases],
               "identifiers": [case.identifier for case in cases]}
    client.post(f"/tm/projects/{project_id}/plans/{ids['plan']}/entries/add",
                data={"case_ids": ids["cases"]}, follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/{ids['plan']}/state",
                data={"action": "activate", "reason": "test lifecycle reason"}, follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/{ids['plan']}/builds/new",
                data={"name": "build one"}, follow_redirects=True)
    with app.app_context():
        ids["build"] = TMBuild.query.filter_by(plan_id=ids["plan"]).one().id
    return ids


def _project_tab_labels(text):
    match = re.search(
        r'<nav class="tab-bar project-tabs" aria-label="Project areas">(?P<body>.*?)</nav>',
        text, re.DOTALL)
    assert match, "unified project tab bar missing"
    return re.findall(r'<a class="tab[^>]*>([^<]+)</a>', match.group("body"))


def test_unified_project_header_and_area_indexes(client, scenario):
    project_id = scenario["project"]
    pages = [
        (f"/tm/projects/{project_id}", "Overview"),
        (f"/tm/projects/{project_id}/requirements", "Requirements"),
        (f"/tm/projects/{project_id}/plans", "Test Plans"),
        (f"/tm/projects/{project_id}/spec", "Test Cases"),
    ]
    for path, active in pages:
        page = client.get(path)
        assert page.status_code == 200, (path, page.status_code)
        text = page.data.decode()
        assert 'class="project-header"' in text
        assert 'aria-label="Project areas"' in text
        assert _project_tab_labels(text) == [
            "Overview", "Requirements", "Test Plans", "Test Cases", "Settings"]
        assert f'aria-current="page">{active}</a>' in text
        assert 'class="content content-wide"' in text
        assert "←" not in text
        assert ">Specification</a>" not in text
        assert ">Plans</a>" not in text


def test_project_level_pages_keep_deep_links_and_overview_active(client, scenario):
    project_id = scenario["project"]
    for path in (
            f"/tm/projects/{project_id}/baselines",
            f"/tm/projects/{project_id}/executions",
            f"/tm/projects/{project_id}/reports"):
        page = client.get(path)
        assert page.status_code == 200, (path, page.status_code)
        text = page.data.decode()
        assert _project_tab_labels(text) == [
            "Overview", "Requirements", "Test Plans", "Test Cases", "Settings"]
        assert 'aria-current="page">Overview</a>' in text


def test_secondary_areas_live_in_project_settings_and_keep_deep_links(client, scenario):
    project_id = scenario["project"]
    settings = client.get(f"/tm/projects/{project_id}/settings")
    assert settings.status_code == 200
    text = settings.data.decode()
    assert _project_tab_labels(text) == [
        "Overview", "Requirements", "Test Plans", "Test Cases", "Settings"]
    tab_bar = re.search(
        r'<nav class="tab-bar project-tabs" aria-label="Project areas">(?P<body>.*?)</nav>',
        text, re.DOTALL).group("body")
    assert 'aria-current="page">Settings</a>' in tab_bar
    assert 'aria-current="page">Project settings</a>' in text
    for label in ("Keywords", "Platforms", "Inventory", "Members"):
        assert f">{label}</h3>" in text

    for area in ("keywords", "platforms", "inventory", "members"):
        page = client.get(f"/tm/projects/{project_id}/{area}")
        assert page.status_code == 200, (area, page.status_code)
        area_text = page.data.decode()
        assert _project_tab_labels(area_text) == [
            "Overview", "Requirements", "Test Plans", "Test Cases", "Settings"]
        area_tab_bar = re.search(
            r'<nav class="tab-bar project-tabs" aria-label="Project areas">(?P<body>.*?)</nav>',
            area_text, re.DOTALL).group("body")
        assert 'aria-current="page">Settings</a>' in area_tab_bar
        assert 'aria-current="page">Project settings</a>' in area_text
        assert '>Project settings</a>' in area_text
        assert f'<span aria-current="page">{area.capitalize()}</span>' in area_text
        assert 'class="content content-wide"' in area_text


def test_moved_area_entries_respect_project_feature_switches(client, app, scenario):
    project_id = scenario["project"]
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        project.opt_platforms = False
        project.opt_inventory = False
        db.session.commit()

    settings = client.get(f"/tm/projects/{project_id}/settings")
    assert settings.status_code == 200
    text = settings.data.decode()
    assert f'href="/tm/projects/{project_id}/platforms"' not in text
    assert f'href="/tm/projects/{project_id}/inventory"' not in text
    assert client.get(f"/tm/projects/{project_id}/platforms").status_code == 404
    assert client.get(f"/tm/projects/{project_id}/inventory").status_code == 404


def test_moved_members_entry_keeps_permission_gate(client, app, scenario):
    project_id = scenario["project"]
    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.add(TMProjectMember(
            project_id=project_id, user_id=tester.id,
            project_role="tester", added_by="admin"))
        db.session.commit()

    login(client, "tester")
    settings = client.get(f"/tm/projects/{project_id}/settings")
    assert settings.status_code == 200
    text = settings.data.decode()
    assert ">Keywords</h3>" in text
    assert ">Platforms</h3>" in text
    assert ">Inventory</h3>" in text
    assert ">Members</h3>" not in text
    for area in ("keywords", "platforms", "inventory"):
        assert client.get(f"/tm/projects/{project_id}/{area}").status_code == 200
    assert client.get(f"/tm/projects/{project_id}/members").status_code == 403


def test_project_tabs_are_single_row_scrollable_and_single_border():
    css = Path("testorchestrator/static/css/app.css").read_text(
        encoding="utf-8")

    def rule(selector):
        match = re.search(
            rf"{re.escape(selector)}\s*\{{(?P<body>.*?)\}}",
            css, re.DOTALL)
        assert match, f"{selector} rule missing"
        return match.group("body")

    header = rule(".project-header")
    assert "padding-bottom: 0" in header
    assert "border-bottom: 0" in header

    tabs = rule(".project-tabs")
    assert "flex-wrap: nowrap" in tabs
    assert "overflow-x: auto" in tabs
    assert "overflow-y: hidden" in tabs
    assert "margin-bottom: 0" in tabs
    assert "border-bottom: 1px solid var(--border)" in tabs
    assert "scrollbar-width: thin" in tabs

    tab = rule(".project-tabs .tab")
    assert "flex: 0 0 auto" in tab
    assert "white-space: nowrap" in tab
    assert "padding: calc(var(--space-1) * 1.5) var(--space-1)" in tab
    assert "font-size: var(--fs-sm)" in tab
    assert "font-weight: 500" in tab
    assert "gap: var(--space-1)" in tabs
    focus = rule(".project-tabs .tab:focus-visible")
    assert "box-shadow: inset var(--focus-ring)" in focus


def test_project_header_active_tabs_and_breadcrumbs_on_deeper_pages(client, scenario):
    project_id = scenario["project"]
    plan_id = scenario["plan"]
    case_id = scenario["cases"][0]
    pages = [
        (f"/tm/projects/{project_id}/cases/{case_id}", "Test Cases"),
        (f"/tm/projects/{project_id}/plans/{plan_id}", "Test Plans"),
        (f"/tm/projects/{project_id}/plans/{plan_id}/execute?build={scenario['build']}", "Test Plans"),
        (f"/tm/projects/{project_id}/plans/{plan_id}/reports", "Test Plans"),
    ]
    for path, active in pages:
        page = client.get(path)
        assert page.status_code == 200, (path, page.status_code)
        text = page.data.decode()
        assert f'aria-current="page">{active}</a>' in text
        assert 'class="project-breadcrumb"' in text
        assert "←" not in text

    edit_page = client.get(f"/tm/projects/{project_id}/edit")
    assert edit_page.status_code == 200
    edit_text = edit_page.data.decode()
    assert 'aria-current="page">Settings</a>' in edit_text
    assert 'aria-current="page">Project settings</a>' in edit_text
    assert "Project settings" in edit_text


def test_execute_two_pane_run_panel_and_keyboard_contract(client, scenario):
    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}/execute"
        f"?build={scenario['build']}")
    assert page.status_code == 200
    text = page.data.decode()
    assert "data-execution-screen" in text
    assert 'class="execution-layout"' in text
    assert 'class="execution-list"' in text
    assert 'class="execution-run-panel"' in text
    assert 'data-result-shortcut="passed"' in text
    assert 'data-result-shortcut="failed"' in text
    assert 'data-result-shortcut="blocked"' in text
    assert 'data-result-shortcut="skipped"' in text
    assert "data-next-not-run" in text
    assert "data-autosave-notes" in text
    assert "data-keyboard-help" in text
    assert "selection-action-bar" in text
    assert "Precondition 1" in text
    assert "action 1" in text
    first_identifier = scenario["identifiers"][0]
    assert f'data-case-id="{scenario["cases"][0]}"' in text
    assert f'aria-current="true"'.encode() in page.data
    assert first_identifier in text
    assert "Record result</summary>" not in text


def test_result_buttons_use_semantic_classes_symbols_and_keys(client, scenario):
    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}/execute"
        f"?build={scenario['build']}")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    expected = {
        "passed": ("Passed", "✓", "P"),
        "failed": ("Failed", "✕", "F"),
        "blocked": ("Blocked", "⊘", "B"),
        "skipped": ("Skipped", "↷", "S"),
    }
    for status, (label, symbol, key) in expected.items():
        match = re.search(
            rf'<button type="submit" name="status" value="{status}" '
            rf'class="button result-action-{status}" '
            rf'data-result-shortcut="{status}">(?P<body>.*?)</button>',
            text)
        assert match, f"semantic result button missing for {status}"
        body = match.group("body")
        assert (
            f'<span class="result-icon" aria-hidden="true">{symbol}</span>'
            in body)
        assert f"<span>{label}</span>" in body
        assert f'<kbd class="result-action-key">{key}</kbd>' in body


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


def _theme_token_block(css, theme):
    pattern = re.compile(
        rf'html\[data-theme="{theme}"\]\s*\{{(?P<body>.*?)\}}',
        re.DOTALL)
    for match in pattern.finditer(css):
        if "--tm-result-passed-action-bg" in match.group("body"):
            return match.group("body")
    raise AssertionError(f"TM result tokens missing for {theme} theme")


def _token(block, name):
    match = re.search(
        rf"--{re.escape(name)}:\s*(#[0-9A-Fa-f]{{6}})\s*;", block)
    assert match, f"token --{name} missing"
    return match.group(1)


def test_result_semantic_tokens_are_theme_aware_and_contrast_checked():
    css = Path("testorchestrator/static/css/app.css").read_text(
        encoding="utf-8")
    tm_block = css[css.index("Arktos Drumlin components"):]
    assert "--tm-result-passed-action-bg" in tm_block
    assert 'html[data-theme="light"]' in tm_block
    assert 'html[data-theme="dark"]' in tm_block
    assert "@media (prefers-color-scheme: dark)" in tm_block

    light = _theme_token_block(css, "light")
    dark = _theme_token_block(css, "dark")
    statuses = ("passed", "failed", "blocked", "skipped")
    for status in statuses:
        assert re.search(
            rf"\.result-{status}\s*\{{[^}}]*"
            rf"background:\s*var\(--tm-result-{status}-surface\)[^}}]*"
            rf"color:\s*var\(--tm-result-{status}-text\)[^}}]*"
            rf"border-color:\s*var\(--tm-result-{status}-border\)",
            css, re.DOTALL)
        assert re.search(
            rf"\.button\.result-action-{status}\s*\{{[^}}]*"
            rf"background:\s*var\(--tm-result-{status}-action-bg\)[^}}]*"
            rf"color:\s*var\(--tm-result-{status}-action-fg\)[^}}]*"
            rf"border-color:\s*var\(--tm-result-{status}-action-border\)",
            css, re.DOTALL)
        for theme, block in (("light", light), ("dark", dark)):
            foreground = _token(block, f"tm-result-{status}-action-fg")
            background = _token(block, f"tm-result-{status}-action-bg")
            ratio = _contrast_ratio(foreground, background)
            assert ratio >= 4.5, (
                f"{status} {theme} action contrast is {ratio:.2f}:1")
            chip_foreground = _token(block, f"tm-result-{status}-text")
            chip_background = _token(block, f"tm-result-{status}-surface")
            chip_ratio = _contrast_ratio(chip_foreground, chip_background)
            assert chip_ratio >= 4.5, (
                f"{status} {theme} chip contrast is {chip_ratio:.2f}:1")


def test_run_panel_step_layout_is_two_column_with_aligned_controls(client, scenario):
    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}/execute"
        f"?build={scenario['build']}")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert 'class="execution-step-list"' in text
    assert 'class="execution-step-layout"' in text
    assert "execution-step-action" in text
    assert "execution-step-expected" in text
    assert "Expected result" in text
    assert text.index("execution-step-action") < text.index(
        "execution-step-expected") < text.index("execution-step-input")
    assert re.search(r'for="step-status-[^"]+"', text)
    assert re.search(r'for="step-actual-[^"]+"', text)

    css = Path("testorchestrator/static/css/app.css").read_text(
        encoding="utf-8")
    layout = re.search(r"\.execution-step-layout\s*\{(?P<body>.*?)\}",
                       css, re.DOTALL)
    assert layout, "execution step layout rule missing"
    layout_body = layout.group("body")
    assert "display: grid" in layout_body
    assert re.search(
        r"grid-template-columns:\s*minmax\(0,\s*1fr\)\s+minmax\(0,\s*1fr\)",
        layout_body)
    controls = re.search(r"\.execution-step-input\s*\{(?P<body>.*?)\}",
                         css, re.DOTALL)
    assert controls, "execution step controls rule missing"
    assert "grid-column: 1 / -1" in controls.group("body")
    assert "@media(max-width: 44rem)" in css


def test_execution_filters_are_grouped_in_aligned_grid_with_separate_outputs(client, app, scenario):
    with app.app_context():
        plan = db.session.get(TMPlan, scenario["plan"])
        platform = TMPlatform(project_id=scenario["project"], name="Chrome")
        item = TMInventoryItem(project_id=scenario["project"], name="Lab rig",
                               created_by="admin")
        db.session.add_all([platform, item])
        db.session.flush()
        plan.platforms.append(platform)
        db.session.commit()

    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}/execute"
        f"?build={scenario['build']}")
    assert page.status_code == 200
    text = page.get_data(as_text=True)

    assert 'id="execution-filters"' in text
    assert 'class="execution-filter-form"' in text
    group_expectations = (
        ("context", "Run context", (
            'name="build"', 'name="platform"', 'name="inventory_item"')),
        ("search", "Text search", ('name="q"', 'name="identifier"')),
        ("case", "Case filters", (
            'name="suite"', 'name="keyword"', 'name="importance"',
            'name="priority"', 'name="assignee"')),
        ("results", "Result filters", (
            'name="status"', 'name="latest_result"', 'name="show_latest"')),
    )
    position = text.index('id="execution-filters"')
    for name, legend, controls in group_expectations:
        marker = f"execution-filter-group-{name}"
        assert text.index(marker) > position
        position = text.index(marker)
        group_start = text.rfind("<fieldset", 0, position)
        group_end = text.index("</fieldset>", group_start)
        group = text[group_start:group_end]
        assert f"<legend>{legend}</legend>" in group
        for control in controls:
            assert control in group, f"{control} missing from {legend}"

    filter_form_end = text.index("</form>", text.index('id="execution-filters"'))
    actions_start = text.index('class="execution-filter-actions"')
    assert actions_start > filter_form_end
    assert 'type="submit" form="execution-filters"' in text
    outputs_start = text.index('class="execution-output-actions"')
    assert outputs_start > actions_start
    assert "Printable HTML" in text[outputs_start:]
    assert "Export CSV" in text[outputs_start:]

    css = Path("testorchestrator/static/css/app.css").read_text(
        encoding="utf-8")
    groups = re.search(r"\.execution-filter-groups\s*\{(?P<body>.*?)\}",
                       css, re.DOTALL)
    assert groups, "execution filter grid rule missing"
    assert "display: grid" in groups.group("body")
    assert "repeat(12" in groups.group("body")
    for selector, span in (
            ("execution-filter-group-context", "span 6"),
            ("execution-filter-group-search", "span 6"),
            ("execution-filter-group-case", "span 7"),
            ("execution-filter-group-results", "span 5")):
        rule = re.search(rf"\.{selector}\s*\{{(?P<body>.*?)\}}", css,
                         re.DOTALL)
        assert rule, f"{selector} grid placement missing"
        assert f"grid-column: {span}" in rule.group("body")
    actions = re.search(r"\.execution-filter-actions\s*\{(?P<body>.*?)\}",
                        css, re.DOTALL)
    outputs = re.search(r"\.execution-output-actions\s*\{(?P<body>.*?)\}",
                        css, re.DOTALL)
    assert actions, "execution filter actions rule missing"
    assert "border-top" in actions.group("body")
    assert outputs, "execution output actions rule missing"
    assert "border-left" in outputs.group("body")
    assert "@media(max-width: 70rem)" in css
    assert "@media(max-width: 44rem)" in css


def test_record_with_next_not_run_selects_following_case(client, scenario):
    response = client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute/{scenario['cases'][0]}/record",
        data={"build_id": scenario["build"], "status": "passed",
              "notes": "keyboard pass", "next_not_run": "1"})
    assert response.status_code in (302, 303)
    location = response.headers.get("Location", "")
    assert f"case={scenario['cases'][1]}" in location

    page = client.get(location)
    assert page.status_code == 200
    text = page.data.decode()
    assert "Precondition 2" in text
    assert "Keyboard case 2" in text


def test_execution_keyboard_behaviour_lives_in_shared_script():
    script = Path("testorchestrator/static/js/ui-inline.js").read_text(
        encoding="utf-8")
    assert "data-execution-screen" in script
    assert "data-result-shortcut" in script
    assert "data-next-not-run" in script
    assert "data-autosave-notes" in script
    assert "data-selection-bar" in script
    assert "ArrowDown" in script
    assert "ArrowUp" in script
    assert "localStorage" in script
