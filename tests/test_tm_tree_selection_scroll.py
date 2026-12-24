"""Scroll preservation for selection navigation in TM tree pages."""

from pathlib import Path
import threading

import pytest
import werkzeug.serving

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.models import (
    TMMainStatus, TMProject, TMRequirement, TMRequirementGroup,
    TMRequirementSpecification, TMRequirementSpecificationStatus,
    TMRequirementVersion, TMSuite, TMTestCase, TMTestCaseVersion)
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


def _long_text(label):
    return "\n\n".join(
        f"{label} paragraph {index} keeps the detail pane tall enough "
        "for window scrolling."
        for index in range(28))


@pytest.fixture
def tree_scenario(client, app):
    with app.app_context():
        project = TMProject(code="SCR", name="Scroll trees", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.flush()
        upper_suite = TMSuite(project_id=project.id, name="Upper suite",
                              order=0,
                              details=_long_text("Upper suite detail"))
        db.session.add(upper_suite)
        db.session.flush()
        for index in range(1, 21):
            upper_case = TMTestCase(project_id=project.id,
                                    suite_id=upper_suite.id,
                                    status=TMMainStatus.DRAFT,
                                    created_by="admin", order=index)
            upper_case.identifier = project.next_identifier("TC")
            db.session.add(upper_case)
            db.session.flush()
            db.session.add(TMTestCaseVersion(
                case_id=upper_case.id, version=1,
                title=f"Upper collapsible case {index:02d}",
                summary=_long_text(f"Upper case {index:02d} detail"),
                author="admin"))

        suite = TMSuite(project_id=project.id, name="Deep suite", order=1,
                        details=_long_text("Suite detail"))
        db.session.add(suite)
        db.session.flush()
        case_ids = []
        for index in range(1, 45):
            case = TMTestCase(project_id=project.id, suite_id=suite.id,
                              status=TMMainStatus.DRAFT, created_by="admin",
                              order=index)
            case.identifier = project.next_identifier("TC")
            db.session.add(case)
            db.session.flush()
            db.session.add(TMTestCaseVersion(
                case_id=case.id, version=1,
                title=f"Scroll target case {index:02d}",
                summary=_long_text(f"Case {index:02d} detail"),
                author="admin"))
            case_ids.append(case.id)

        spec = TMRequirementSpecification(
            project_id=project.id, title="Scroll requirements",
            scope=_long_text("Requirement specification scope"),
            status=TMRequirementSpecificationStatus.VALID,
            created_by="admin")
        db.session.add(spec)
        db.session.flush()
        group = TMRequirementGroup(project_id=project.id,
                                   specification_id=spec.id,
                                   name="Deep requirement group", order=1)
        db.session.add(group)
        db.session.flush()
        requirement_ids = []
        for index in range(1, 45):
            req = TMRequirement(project_id=project.id,
                                specification_id=spec.id, group_id=group.id,
                                priority="medium", created_by="admin",
                                order=index)
            req.identifier = project.next_identifier("REQ")
            db.session.add(req)
            db.session.flush()
            db.session.add(TMRequirementVersion(
                requirement_id=req.id, version=1,
                title=f"Scroll target requirement {index:02d}",
                description=_long_text(f"Requirement {index:02d} detail"),
                author="admin"))
            requirement_ids.append(req.id)
        db.session.commit()
        ids = {"project": project.id, "suite": suite.id,
               "upper_suite": upper_suite.id,
               "cases": case_ids, "requirements": requirement_ids,
               "group": group.id, "specification": spec.id}
    login(client, "admin")
    return ids


def test_selection_scroll_markup_is_scoped_to_the_two_tm_trees(
        client, tree_scenario):
    spec_page = client.get(f"/tm/projects/{tree_scenario['project']}/spec")
    assert spec_page.status_code == 200
    spec_text = spec_page.get_data(as_text=True)
    assert 'data-tree-selection-scroll="tm-specification"' in spec_text
    assert spec_text.count("data-tree-selection-link") >= 44

    req_page = client.get(
        f"/tm/projects/{tree_scenario['project']}/requirements")
    assert req_page.status_code == 200
    req_text = req_page.get_data(as_text=True)
    assert 'data-tree-selection-scroll="tm-requirements"' in req_text
    assert req_text.count("data-tree-selection-link") >= 44

    template_paths = [
        path for path in Path("testorchestrator").rglob("*.html")
        if "data-tree-selection-scroll" in path.read_text(encoding="utf-8")
    ]
    assert sorted(path.as_posix() for path in template_paths) == [
        "testorchestrator/tm/templates/tm/req_tree.html",
        "testorchestrator/tm/templates/tm/spec_tree.html",
    ]

    script = Path("testorchestrator/static/js/test-tree.js").read_text(
        encoding="utf-8")
    assert "data-tree-selection-scroll" in script
    assert "data-tree-selection-link" in script
    assert "memory.readStoredState" in script
    assert "memory.writeStoredState" in script
    assert "scrollTop" in script
    assert "scrollTo" in script
    assert "scrollIntoView" in script
    assert "scrollRestoration" not in script

    memory_script = Path(
        "testorchestrator/static/js/scroll-memory.js").read_text(
        encoding="utf-8")
    assert "sessionStorage" in memory_script
    assert "removeItem" in memory_script
    assert "requestAnimationFrame" in memory_script
    assert "scrollRestoration" not in memory_script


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


def _scroll_metrics(page):
    return page.evaluate(
        """() => {
            const area = document.querySelector('.spec-tree-scroll');
            return {
                x: window.scrollX,
                y: window.scrollY,
                treeX: area ? area.scrollLeft : 0,
                treeY: area ? area.scrollTop : 0,
                viewportH: window.innerHeight,
                documentH: document.documentElement.scrollHeight
            };
        }""")


def _link_visible_in_tree_and_viewport(link):
    return link.evaluate(
        """link => {
            const area = link.closest('.spec-tree-scroll');
            if (!area) { return false; }
            const rect = link.getBoundingClientRect();
            const areaRect = area.getBoundingClientRect();
            return rect.top >= areaRect.top - 1 &&
                rect.bottom <= areaRect.bottom + 1 &&
                rect.bottom > 0 && rect.top < window.innerHeight;
        }""")


def _click_after_real_tree_scroll(page, link):
    """Put a deep link in view with real scrolling, then mouse-click it.

    The measurements are taken immediately before the click. Navigation must
    reproduce exactly these positions rather than resetting either scroller.
    """
    link.scroll_into_view_if_needed()
    page.wait_for_timeout(100)
    metrics = _scroll_metrics(page)
    spare_window_scroll = metrics["documentH"] - metrics["viewportH"]
    if spare_window_scroll > 80 and metrics["y"] < 40:
        page.evaluate("() => window.scrollTo(0, 80)")
        page.wait_for_timeout(60)
        metrics = _scroll_metrics(page)
    box = link.bounding_box()
    assert box, "the deep tree link must be visible before clicking"
    assert 0 <= box["y"] < metrics["viewportH"]
    assert metrics["treeY"] > 120, (
        f"test setup did not scroll the tree deeply enough: {metrics}")
    assert metrics["y"] > 20, (
        f"test setup did not scroll the window far enough: {metrics}")
    with page.expect_navigation(wait_until="domcontentloaded", timeout=5000):
        page.mouse.click(box["x"] + box["width"] / 2,
                         box["y"] + box["height"] / 2)
    page.wait_for_load_state("networkidle")
    return metrics


def _exercise_tree_selection_scroll(page, tree_url, link_selector):
    page.goto(tree_url)
    page.wait_for_load_state("networkidle")
    link = page.locator(link_selector).first
    before = _click_after_real_tree_scroll(page, link)
    after = _scroll_metrics(page)
    assert abs(after["treeY"] - before["treeY"]) <= 2, (before, after)
    assert abs(after["treeX"] - before["treeX"]) <= 2, (before, after)
    assert abs(after["y"] - before["y"]) <= 2, (before, after)
    assert abs(after["x"] - before["x"]) <= 2, (before, after)
    return after


def test_browser_tree_selection_restores_window_and_tree_scroll(
        app, tree_scenario):
    """Live-browser regression for sibling selection in both TM trees."""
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
            page = browser.new_page(viewport={"width": 1400, "height": 520})
            page_errors = []
            page.on("pageerror", lambda error: page_errors.append(error))
            try:
                page.goto(f"{base_url}/login")
                page.fill("input[name=username]", "admin")
                page.fill("input[name=password]", "TestPassword-12345")
                page.click("button[type=submit],input[type=submit]")
                page.wait_for_timeout(300)

                project_id = tree_scenario["project"]
                case_id = tree_scenario["cases"][34]
                spec_positions = _exercise_tree_selection_scroll(
                    page,
                    f"{base_url}/tm/projects/{project_id}/spec",
                    f".spec-tree a.spec-case-link[href*='case={case_id}']")
                assert spec_positions["treeY"] > 120
                assert f"case={case_id}" in page.url
                assert page.locator(
                    f".spec-tree a.spec-case-link[href*='case={case_id}']"
                    "[aria-current='true']").count() == 1

                other_case = tree_scenario["cases"][10]
                page.goto(
                    f"{base_url}/tm/projects/{project_id}/spec?case={other_case}")
                page.wait_for_load_state("networkidle")
                direct_positions = _scroll_metrics(page)
                assert direct_positions["treeY"] == 0

                page.goto(f"{base_url}/tm/projects/{project_id}/spec")
                page.wait_for_load_state("networkidle")
                upper_item = page.locator(
                    f"[data-suite-id='{tree_scenario['upper_suite']}']")
                upper_toggle = upper_item.locator(
                    ":scope > .spec-tree-row .tree-toggle")
                upper_toggle.click()
                assert upper_item.get_attribute("aria-expanded") == "false"
                collapsed_link = page.locator(
                    f".spec-tree a.spec-case-link[href*='case={case_id}']").first
                _click_after_real_tree_scroll(page, collapsed_link)
                assert _link_visible_in_tree_and_viewport(collapsed_link)

                req_id = tree_scenario["requirements"][34]
                req_positions = _exercise_tree_selection_scroll(
                    page,
                    f"{base_url}/tm/projects/{project_id}/requirements",
                    f".spec-tree a.spec-case-link[href*='req={req_id}']")
                assert req_positions["treeY"] > 120
                assert f"req={req_id}" in page.url
                assert page.locator(
                    f".spec-tree a.spec-case-link[href*='req={req_id}']"
                    "[aria-current='true']").count() == 1
                assert not page_errors
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
