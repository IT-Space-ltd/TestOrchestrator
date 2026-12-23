"""Specification tree drag-and-drop move backend and UI contract tests."""

from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm.exec_models import (TMExecution, TMResultOrigin,
                                             TMResultStatus)
from testorchestrator.tm.models import (TMBuild, TMMainStatus, TMPlan,
                                        TMProject, TMProjectMember, TMSuite,
                                        TMTestCase, TMTestCaseVersion)
from testorchestrator.tm.versioning import case_version_locked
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
        project = TMProject(code="DND", name="Drag moves", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.flush()
        root = TMSuite(project_id=project.id, name="Root suite", order=1)
        db.session.add(root)
        db.session.flush()
        child = TMSuite(project_id=project.id, parent_id=root.id,
                        name="Child suite", order=1)
        other = TMSuite(project_id=project.id, name="Other suite", order=2)
        db.session.add_all((child, other))
        db.session.flush()
        made = {}
        for key, title, suite_id, status in (
                ("alpha", "Alpha approved", child.id, TMMainStatus.APPROVED),
                ("beta", "Beta draft", child.id, TMMainStatus.DRAFT),
                ("rootcase", "Root smoke", None, TMMainStatus.DRAFT)):
            case = TMTestCase(project_id=project.id, suite_id=suite_id,
                              status=status, created_by="admin")
            case.identifier = project.next_identifier("TC")
            db.session.add(case)
            db.session.flush()
            db.session.add(TMTestCaseVersion(
                case_id=case.id, version=1, title=title, author="admin"))
            db.session.flush()
            made[key] = case.id
        db.session.commit()
        ids = {"project": project.id, "root_suite": root.id,
               "child_suite": child.id, "other_suite": other.id,
               "cases": made}
    login(client, "admin")
    return ids


def _case(app, case_id):
    return db.session.get(TMTestCase, case_id)


def test_case_move_endpoint_moves_multiple_cases_and_audits_without_versioning(
        client, app, scenario):
    alpha = scenario["cases"]["alpha"]
    beta = scenario["cases"]["beta"]
    response = client.post(
        f"/tm/projects/{scenario['project']}/spec/cases/move",
        data={"case_ids": [alpha, beta],
              "target_suite_id": scenario["root_suite"]},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert response.status_code == 200
    assert response.json["ok"] is True
    assert response.json["moved"] == 2
    with app.app_context():
        moved = [_case(app, alpha), _case(app, beta)]
        assert all(case.suite_id == scenario["root_suite"] for case in moved)
        approved = moved[0]
        assert approved.status == TMMainStatus.APPROVED
        assert approved.current_version == 1
        assert len(approved.versions) == 1
        audits = AuditEvent.query.filter_by(event="tm.case.moved").all()
        assert len(audits) == 2
        detail = "\n".join(row.detail for row in audits)
        assert "admin moved the test case:" in detail
        assert "DND-TC-0001" in detail
        assert "DND-TC-0002" in detail
        assert "Child suite -> Root suite" in detail

    repeat_response = client.post(
        f"/tm/projects/{scenario['project']}/spec/cases/move",
        data={"case_ids": [alpha, beta],
              "target_suite_id": scenario["root_suite"]},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert repeat_response.status_code == 200
    assert repeat_response.json["moved"] == 0
    with app.app_context():
        assert AuditEvent.query.filter_by(event="tm.case.moved").count() == 2


def test_executed_locked_case_move_preserves_exact_version_history(
        client, app, scenario):
    alpha = scenario["cases"]["alpha"]
    with app.app_context():
        project = db.session.get(TMProject, scenario["project"])
        case = _case(app, alpha)
        version = case.version_row()
        plan = TMPlan(project_id=project.id,
                      identifier=project.next_identifier("PLAN"),
                      name="Move locking plan", created_by="admin")
        db.session.add(plan)
        db.session.flush()
        build = TMBuild(plan_id=plan.id, name="locking build",
                        created_by="admin")
        db.session.add(build)
        db.session.flush()
        db.session.add(TMExecution(
            plan_id=plan.id, case_id=case.id, build_id=build.id,
            case_version_id=version.id, status=TMResultStatus.PASSED,
            origin=TMResultOrigin.MANUAL, executor="admin"))
        db.session.commit()
        version_id = version.id

    response = client.post(
        f"/tm/projects/{scenario['project']}/spec/cases/move",
        data={"case_ids": [alpha], "target_suite_id": scenario["root_suite"]},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert response.status_code == 200
    with app.app_context():
        case = _case(app, alpha)
        version = db.session.get(TMTestCaseVersion, version_id)
        assert case.suite_id == scenario["root_suite"]
        assert case.current_version == 1
        assert len(case.versions) == 1
        assert case_version_locked(version)


def test_case_move_endpoint_returns_case_to_specification_root(
        client, app, scenario):
    alpha = scenario["cases"]["alpha"]
    response = client.post(
        f"/tm/projects/{scenario['project']}/spec/cases/move",
        data={"case_ids": [alpha], "target_suite_id": ""},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert response.status_code == 200
    assert response.json["target_suite_id"] is None
    with app.app_context():
        assert _case(app, alpha).suite_id is None
        audit = AuditEvent.query.filter_by(event="tm.case.moved").one()
        assert "Child suite -> tree root" in audit.detail


def test_case_move_with_anchor_reorders_cases_truthfully_in_target_suite(
        client, app, scenario):
    """A positional drop writes the sibling order that the tree renders."""
    with app.app_context():
        project = db.session.get(TMProject, scenario["project"])
        made = []
        for title, order in (("Target first", 1), ("Target second", 2)):
            case = TMTestCase(
                project_id=project.id, suite_id=scenario["other_suite"],
                status=TMMainStatus.DRAFT, created_by="admin", order=order)
            case.identifier = project.next_identifier("TC")
            db.session.add(case)
            db.session.flush()
            db.session.add(TMTestCaseVersion(
                case_id=case.id, version=1, title=title, author="admin"))
            made.append(case.id)
        db.session.commit()
        first_id, second_id = made

    alpha = scenario["cases"]["alpha"]
    response = client.post(
        f"/tm/projects/{scenario['project']}/spec/cases/move",
        data={"case_ids": [alpha],
              "target_suite_id": scenario["other_suite"],
              "anchor_case_id": second_id,
              "drop_position": "before"},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert response.status_code == 200
    assert response.json["moved"] == 1
    assert response.json["anchor_case_id"] == second_id
    assert response.json["drop_position"] == "before"

    with app.app_context():
        rows = TMTestCase.query.filter_by(
            project_id=scenario["project"],
            suite_id=scenario["other_suite"]).order_by(
                TMTestCase.order, TMTestCase.identifier).all()
        assert [row.id for row in rows] == [first_id, alpha, second_id]
        assert [row.order for row in rows] == [1, 2, 3]

    page = client.get(f"/tm/projects/{scenario['project']}/spec")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    first_pos = text.index(f'data-case-id="{first_id}"')
    alpha_pos = text.index(f'data-case-id="{alpha}"')
    second_pos = text.index(f'data-case-id="{second_id}"')
    assert first_pos < alpha_pos < second_pos


def test_case_move_with_anchor_reorders_within_same_suite(client, app, scenario):
    alpha = scenario["cases"]["alpha"]
    beta = scenario["cases"]["beta"]
    response = client.post(
        f"/tm/projects/{scenario['project']}/spec/cases/move",
        data={"case_ids": [alpha],
              "target_suite_id": scenario["child_suite"],
              "anchor_case_id": beta,
              "drop_position": "after"},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert response.status_code == 200
    with app.app_context():
        rows = TMTestCase.query.filter_by(
            project_id=scenario["project"],
            suite_id=scenario["child_suite"]).order_by(
                TMTestCase.order, TMTestCase.identifier).all()
        assert [row.id for row in rows] == [beta, alpha]


def test_case_move_rejects_positional_anchor_outside_target_or_selection(
        client, app, scenario):
    alpha = scenario["cases"]["alpha"]
    beta = scenario["cases"]["beta"]
    wrong_suite = client.post(
        f"/tm/projects/{scenario['project']}/spec/cases/move",
        data={"case_ids": [alpha],
              "target_suite_id": scenario["root_suite"],
              "anchor_case_id": beta,
              "drop_position": "before"},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert wrong_suite.status_code == 400
    selected_anchor = client.post(
        f"/tm/projects/{scenario['project']}/spec/cases/move",
        data={"case_ids": [alpha, beta],
              "target_suite_id": scenario["child_suite"],
              "anchor_case_id": beta,
              "drop_position": "before"},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert selected_anchor.status_code == 400
    bad_position = client.post(
        f"/tm/projects/{scenario['project']}/spec/cases/move",
        data={"case_ids": [alpha],
              "target_suite_id": scenario["child_suite"],
              "anchor_case_id": beta,
              "drop_position": "middle"},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert bad_position.status_code == 400
    with app.app_context():
        assert _case(app, alpha).suite_id == scenario["child_suite"]
        assert _case(app, beta).suite_id == scenario["child_suite"]


def test_suite_move_with_anchor_reorders_sibling_suites(client, app, scenario):
    child = scenario["child_suite"]
    other = scenario["other_suite"]
    response = client.post(
        f"/tm/projects/{scenario['project']}/suites/{child}/move",
        data={"parent_id": "", "anchor_suite_id": other,
              "drop_position": "before"},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert response.status_code == 200
    assert response.json["moved"] == 1
    assert response.json["parent_id"] is None
    with app.app_context():
        rows = TMSuite.query.filter_by(
            project_id=scenario["project"], parent_id=None).order_by(
                TMSuite.order, TMSuite.name).all()
        assert [row.id for row in rows] == [
            scenario["root_suite"], child, other]
        assert [row.order for row in rows] == [1, 2, 3]

    page = client.get(f"/tm/projects/{scenario['project']}/spec")
    text = page.get_data(as_text=True)
    assert text.index(f'data-suite-id="{scenario["root_suite"]}"') < \
        text.index(f'data-suite-id="{child}"') < \
        text.index(f'data-suite-id="{other}"')


def test_suite_move_rejects_positional_anchor_outside_parent(
        client, app, scenario):
    child = scenario["child_suite"]
    response = client.post(
        f"/tm/projects/{scenario['project']}/suites/{child}/move",
        data={"parent_id": scenario["other_suite"],
              "anchor_suite_id": scenario["root_suite"],
              "drop_position": "before"},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert response.status_code == 400
    with app.app_context():
        assert db.session.get(TMSuite, child).parent_id == scenario["root_suite"]


def test_drag_append_reorders_case_to_end_without_an_anchor(
        client, app, scenario):
    alpha = scenario["cases"]["alpha"]
    beta = scenario["cases"]["beta"]
    response = client.post(
        f"/tm/projects/{scenario['project']}/spec/cases/move",
        data={"case_ids": [alpha],
              "target_suite_id": scenario["child_suite"],
              "append_at_end": "1"},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert response.status_code == 200
    assert response.json["moved"] == 1
    with app.app_context():
        rows = TMTestCase.query.filter_by(
            project_id=scenario["project"],
            suite_id=scenario["child_suite"]).order_by(
                TMTestCase.order, TMTestCase.identifier).all()
        assert [row.id for row in rows] == [beta, alpha]

    repeat = client.post(
        f"/tm/projects/{scenario['project']}/spec/cases/move",
        data={"case_ids": [alpha],
              "target_suite_id": scenario["child_suite"],
              "append_at_end": "1"},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert repeat.status_code == 200
    assert repeat.json["moved"] == 0


def test_drag_append_reorders_root_suite_to_end_without_an_anchor(
        client, app, scenario):
    root = scenario["root_suite"]
    other = scenario["other_suite"]
    response = client.post(
        f"/tm/projects/{scenario['project']}/suites/{root}/move",
        data={"parent_id": "", "append_at_end": "1"},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert response.status_code == 200
    assert response.json["moved"] == 1
    with app.app_context():
        rows = TMSuite.query.filter_by(
            project_id=scenario["project"], parent_id=None).order_by(
                TMSuite.order, TMSuite.name).all()
        assert [row.id for row in rows] == [other, root]


def test_move_endpoints_deny_tester_and_leave_tree_unchanged(client, app, scenario):
    with app.app_context():
        tester = User.query.filter_by(username="tester").first()
        tester.tm_access = True
        db.session.add(TMProjectMember(project_id=scenario["project"],
                                       user_id=tester.id,
                                       project_role="tester",
                                       added_by="admin"))
        db.session.commit()
    login(client, "tester")
    alpha = scenario["cases"]["alpha"]
    response = client.post(
        f"/tm/projects/{scenario['project']}/spec/cases/move",
        data={"case_ids": [alpha], "target_suite_id": scenario["root_suite"]},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert response.status_code == 403
    assert response.json["ok"] is False
    direct_response = client.post(
        f"/tm/projects/{scenario['project']}/spec/cases/move",
        data={"case_ids": [alpha], "target_suite_id": scenario["root_suite"]})
    assert direct_response.status_code == 403
    suite_response = client.post(
        f"/tm/projects/{scenario['project']}/suites/{scenario['child_suite']}/move",
        data={"parent_id": scenario["other_suite"]},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert suite_response.status_code == 403
    with app.app_context():
        assert _case(app, alpha).suite_id == scenario["child_suite"]
        assert db.session.get(TMSuite, scenario["child_suite"]).parent_id == scenario["root_suite"]


def test_suite_move_endpoint_reparents_subtree_and_returns_to_root(
        client, app, scenario):
    child = scenario["child_suite"]
    response = client.post(
        f"/tm/projects/{scenario['project']}/suites/{child}/move",
        data={"parent_id": scenario["other_suite"]},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert response.status_code == 200
    assert response.json["moved"] == 1
    with app.app_context():
        assert db.session.get(TMSuite, child).parent_id == scenario["other_suite"]
        assert db.session.get(TMSuite, scenario["root_suite"]).parent_id is None
        audit = AuditEvent.query.filter_by(event="tm.suite.moved").one()
        assert audit.detail.startswith("admin moved the test suite:")
        assert "Child suite" in audit.detail
        assert "Root suite -> Other suite" in audit.detail

    root_response = client.post(
        f"/tm/projects/{scenario['project']}/suites/{child}/move",
        data={"parent_id": ""}, follow_redirects=True)
    assert root_response.status_code == 200
    assert b"Moved suite Child suite to tree root." in root_response.data
    with app.app_context():
        assert db.session.get(TMSuite, child).parent_id is None


def test_suite_move_endpoint_rejects_self_and_descendant_cycles(
        client, app, scenario):
    root = scenario["root_suite"]
    child = scenario["child_suite"]
    for target in (root, child):
        response = client.post(
            f"/tm/projects/{scenario['project']}/suites/{root}/move",
            data={"parent_id": target},
            headers={"X-Requested-With": "XMLHttpRequest"})
        assert response.status_code == 409
        assert "descendant" in response.json["message"]
    with app.app_context():
        assert db.session.get(TMSuite, root).parent_id is None
        assert AuditEvent.query.filter_by(event="tm.suite.moved").count() == 0


def test_move_endpoints_reject_cross_project_targets(client, app, scenario):
    with app.app_context():
        other_project = TMProject(code="DND2", name="Other project",
                                  owner="admin", created_by="admin")
        db.session.add(other_project)
        db.session.flush()
        foreign_suite = TMSuite(project_id=other_project.id,
                                name="Foreign suite")
        db.session.add(foreign_suite)
        db.session.commit()
        foreign_id = foreign_suite.id
    case_response = client.post(
        f"/tm/projects/{scenario['project']}/spec/cases/move",
        data={"case_ids": [scenario["cases"]["alpha"]],
              "target_suite_id": foreign_id},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert case_response.status_code == 400
    suite_response = client.post(
        f"/tm/projects/{scenario['project']}/suites/{scenario['child_suite']}/move",
        data={"parent_id": foreign_id},
        headers={"X-Requested-With": "XMLHttpRequest"})
    assert suite_response.status_code == 400
    with app.app_context():
        assert _case(app, scenario["cases"]["alpha"]).suite_id == scenario["child_suite"]
        assert db.session.get(TMSuite, scenario["child_suite"]).parent_id == scenario["root_suite"]


def test_non_drag_case_move_form_uses_same_endpoint(client, app, scenario):
    rootcase = scenario["cases"]["rootcase"]
    response = client.post(
        f"/tm/projects/{scenario['project']}/spec/cases/move",
        data={"case_ids": [rootcase],
              "target_suite_id": scenario["other_suite"]},
        follow_redirects=True)
    assert response.status_code == 200
    assert b"Moved 1 test case" in response.data
    with app.app_context():
        assert _case(app, rootcase).suite_id == scenario["other_suite"]


def test_specification_tree_drag_affordances_create_button_and_keyboard_alternative(
        client, scenario):
    page = client.get(
        f"/tm/projects/{scenario['project']}/spec?case={scenario['cases']['alpha']}")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "js/spec-tree-dnd.js" in text
    assert "data-spec-dnd" in text
    assert "data-case-move-url" in text
    assert "data-drag-kind=\"case\"" in text
    assert "data-drag-kind=\"suite\"" in text
    assert "data-spec-drag-handle" not in text
    assert "spec-drag-handle" not in text
    assert "data-spec-drag-row" in text
    assert "spec-case-drag-space" in text
    assert text.count('draggable="true"') >= 4
    assert 'class="spec-case-check" type="checkbox" draggable="false"' in text
    assert 'tabindex="-1" draggable="false"' in text
    assert 'class="tree-toggle" tabindex="-1" draggable="false"' in text
    assert 'class="tree-name spec-suite-link" draggable="false"' in text
    assert "data-drop-suite-id" in text
    assert "data-spec-root-drop" in text
    assert "data-spec-dnd-error" in text
    assert 'id="move-case-dialog"' in text
    assert 'data-dialog-open="move-case-dialog"' in text
    assert "without changing its workflow status or version history" in text

    suite_page = client.get(
        f"/tm/projects/{scenario['project']}/spec?suite={scenario['child_suite']}")
    assert suite_page.status_code == 200
    suite_text = suite_page.get_data(as_text=True)
    assert 'id="move-suite-dialog"' in suite_text
    assert 'data-dialog-open="move-suite-dialog"' in suite_text
    assert "together with its whole subtree" in suite_text
    assert 'name="parent_id"' in suite_text

    help_text = "Arrow keys move through the tree"
    create_button = 'data-dialog-open="create-suite-dialog"'
    assert text.count(create_button) == 1
    assert text.index(help_text) < text.index(create_button)

    script = Path("testorchestrator/static/js/spec-tree-dnd.js").read_text(
        encoding="utf-8")
    assert "dragstart" in script
    assert "dragover" in script
    assert "drop" in script
    assert "fetch" in script
    assert "spec-drop-target" in script
    assert "spec-drop-position" in script
    assert "spec-case-check:checked" in script
    assert "data-spec-drag-row" in script
    assert "beganOnInteractiveControl" in script
    assert "interactiveSelector" in script
    assert "dragOrigin" not in script
    assert "pointerdown" not in script
    assert "mousedown" not in script
    assert "pointerPosition" in script
    assert "anchor_case_id" in script
    assert "anchor_suite_id" in script
    assert "drop_position" in script
    assert "append_at_end" in script
    assert "insertionReference" in script
    assert "data-spec-drag-handle" not in script
    assert "window.location.reload" in script

    stylesheet = Path("testorchestrator/static/css/app.css").read_text(
        encoding="utf-8")
    assert ".spec-drag-handle" not in stylesheet
    assert ".spec-drop-position" in stylesheet
    assert "cursor: grab" in stylesheet
    assert "cursor: grabbing" in stylesheet
    assert "border-top: 3px solid var(--accent)" in stylesheet
    assert "user-select: none" in stylesheet


def _available_chromium_executable(playwright_context):
    """Return an installed Chromium/Chrome executable for optional live-browser tests."""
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


def _mouse_drag_html5(page, source, target, target_y_fraction=0.5):
    """Perform enough real mouse motion for Chromium's HTML5 drag pipeline."""
    source.scroll_into_view_if_needed()
    target.scroll_into_view_if_needed()
    source_box = source.bounding_box()
    target_box = target.bounding_box()
    assert source_box
    assert target_box
    start_x = source_box["x"] + source_box["width"] / 2
    start_y = source_box["y"] + source_box["height"] / 2
    end_x = target_box["x"] + target_box["width"] / 2
    end_y = target_box["y"] + target_box["height"] * target_y_fraction
    page.mouse.move(start_x, start_y)
    page.mouse.down()
    page.wait_for_timeout(100)
    steps = 14
    for step in range(1, steps + 1):
        page.mouse.move(
            start_x + (end_x - start_x) * step / steps,
            start_y + (end_y - start_y) * step / steps)
        page.wait_for_timeout(25)
    page.mouse.move(end_x + 1, end_y)
    page.wait_for_timeout(35)
    page.mouse.move(end_x, end_y)
    page.wait_for_timeout(350)
    return end_x, end_y


def test_browser_drag_case_onto_existing_case_moves_to_containing_suite(
        app, scenario, monkeypatch):
    """Live-browser regression for row-body dragging and suite targeting.

    Dropping on an existing case inside a suite is a drop on that suite: the
    case rows occupy most of an expanded suite, so treating only the suite's
    header row as valid made the common gesture silently do nothing. The drag
    starts with real mouse movement over the case-title link text rather than
    a handle, proves that native drag resolution chooses the row, uses real
    CSRF validation, and checks the visible insertion line at the lower
    boundary of the hovered row. It is optional because
    Chromium is not a Python-test dependency; set TO_TEST_BROWSER_EXECUTABLE
    when no standard browser installation exists.
    """
    pytest.importorskip("playwright.sync_api", reason="playwright not installed")
    from playwright.sync_api import sync_playwright
    import threading
    import werkzeug.serving

    monkeypatch.setitem(app.config, "WTF_CSRF_ENABLED", True)
    with app.app_context():
        project = db.session.get(TMProject, scenario["project"])
        target_case = TMTestCase(
            project_id=project.id, suite_id=scenario["other_suite"],
            status=TMMainStatus.DRAFT, created_by="admin")
        target_case.identifier = project.next_identifier("TC")
        db.session.add(target_case)
        db.session.flush()
        db.session.add(TMTestCaseVersion(
            case_id=target_case.id, version=1, title="Existing target case",
            author="admin"))
        db.session.commit()
        target_case_id = target_case.id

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
            page = browser.new_page(viewport={"width": 1400, "height": 1400})
            page_errors = []
            page.on("pageerror", lambda error: page_errors.append(error))
            try:
                page.goto(f"{base_url}/login")
                page.fill("input[name=username]", "admin")
                page.fill("input[name=password]", "TestPassword-12345")
                page.click("button[type=submit],input[type=submit]")
                page.wait_for_timeout(300)
                page.goto(f"{base_url}/tm/projects/{scenario['project']}/spec")
                page.wait_for_load_state("networkidle")
                assert page.locator("[data-spec-drag-handle]").count() == 0
                source_case_row = page.locator(
                    f"[data-case-id='{scenario['cases']['alpha']}']")
                source_link = source_case_row.locator(".spec-case-link")
                source_checkbox = source_case_row.locator(".spec-case-check")
                source_link.click()
                page.wait_for_timeout(250)
                assert f"case={scenario['cases']['alpha']}" in page.url
                page.goto(f"{base_url}/tm/projects/{scenario['project']}/spec")
                page.wait_for_load_state("networkidle")
                page.evaluate(
                    """() => {
                        window.specDragEvents = [];
                        document.querySelector('[data-spec-dnd]').addEventListener(
                            'dragstart',
                            event => window.specDragEvents.push({
                                tag: event.target instanceof Element ? event.target.tagName : '',
                                caseId: event.target instanceof Element ?
                                    event.target.getAttribute('data-case-id') : null,
                                targetIsDragRow: event.target instanceof Element &&
                                    event.target.hasAttribute('data-spec-drag-row')
                            }),
                            true);
                    }""")
                source_checkbox.check()
                assert source_checkbox.is_checked()
                source_checkbox.uncheck()
                target_suite_item = page.locator(
                    f"[data-suite-id='{scenario['other_suite']}']")
                target_toggle = target_suite_item.locator(
                    ":scope > .spec-tree-row .tree-toggle")
                target_toggle.click()
                assert target_suite_item.get_attribute("aria-expanded") == "false"
                target_toggle.click()
                assert target_suite_item.get_attribute("aria-expanded") == "true"

                source = source_case_row.locator(".spec-tree-case-title")
                source_box = source.bounding_box()
                assert source_box
                layout_metrics = source_case_row.evaluate(
                    """row => ({
                        badge: row.querySelector('.badge').getBoundingClientRect().width,
                        space: row.querySelector('.spec-case-drag-space').getBoundingClientRect().width
                    })""")
                assert (layout_metrics["badge"] +
                        layout_metrics["space"]) >= 72
                target_case_row = page.locator(
                    f"[data-case-id='{target_case_id}']")
                target_suite_row = page.locator(
                    f"[data-drop-suite-id='{scenario['other_suite']}']")
                indicator = page.locator(".spec-drop-position")

                root_suite_row = page.locator(
                    f"[data-drop-suite-id='{scenario['root_suite']}']")
                child_suite_drop_row = page.locator(
                    f"[data-drop-suite-id='{scenario['child_suite']}']")
                root_suite_source = root_suite_row.locator(".spec-count").first
                _mouse_drag_html5(
                    page, root_suite_source, child_suite_drop_row,
                    target_y_fraction=0.5)
                assert "spec-drop-invalid" in (
                    child_suite_drop_row.get_attribute("class") or "")
                assert not indicator.is_visible()
                page.mouse.up()
                page.wait_for_timeout(400)
                with app.app_context():
                    unmoved_suite = db.session.get(
                        TMSuite, scenario["root_suite"])
                    assert unmoved_suite.parent_id is None

                source_checkbox.check()
                beta_checkbox = page.locator(
                    f"[data-case-id='{scenario['cases']['beta']}'] "
                    ".spec-case-check")
                beta_checkbox.check()
                move_path = f"/tm/projects/{scenario['project']}/spec/cases/move"
                with page.expect_response(
                        lambda response: response.request.method == "POST"
                        and move_path in response.url,
                        timeout=5000) as response_info:
                    drag_x, drag_y = _mouse_drag_html5(
                        page, source, target_case_row, target_y_fraction=0.25)
                    drag_events = page.evaluate("window.specDragEvents")
                    assert any(
                        event["targetIsDragRow"] and
                        event["caseId"] == str(scenario["cases"]["alpha"])
                        for event in drag_events), drag_events
                    assert "spec-drop-target" in (
                        target_suite_row.get_attribute("class") or "")
                    assert indicator.is_visible()
                    target_box = target_case_row.bounding_box()
                    indicator_box = indicator.bounding_box()
                    assert target_box
                    assert indicator_box
                    assert abs(indicator_box["y"] - target_box["y"]) < 5
                    assert abs(indicator_box["x"] - target_box["x"]) < 3
                    assert indicator_box["width"] > 64

                    lower_y = target_box["y"] + target_box["height"] * 0.75
                    for step in range(1, 5):
                        page.mouse.move(
                            drag_x, drag_y + (lower_y - drag_y) * step / 4)
                        page.wait_for_timeout(30)
                    page.wait_for_timeout(150)
                    indicator_box = indicator.bounding_box()
                    assert indicator_box
                    expected_bottom = target_box["y"] + target_box["height"]
                    assert abs(indicator_box["y"] - expected_bottom) < 5
                    page.mouse.up()
                response = response_info.value
                assert response.status == 200

                page.wait_for_timeout(500)
                page.wait_for_load_state("networkidle")
                ordered_target_cases = target_suite_item.locator(
                    ":scope > ul[role='group'] > .spec-case-node").evaluate_all(
                    "rows => rows.map(row => row.getAttribute('data-case-id'))")
                assert ordered_target_cases == [
                    target_case_id, scenario["cases"]["alpha"],
                    scenario["cases"]["beta"]]
                child_suite_row = page.locator(
                    f"[data-drop-suite-id='{scenario['child_suite']}']")
                suite_source = child_suite_row.locator(".spec-suite-link")
                root_drop = page.locator("[data-spec-root-drop]")
                suite_move_path = (
                    f"/tm/projects/{scenario['project']}/suites/"
                    f"{scenario['child_suite']}/move")
                with page.expect_response(
                        lambda response: response.request.method == "POST"
                        and suite_move_path in response.url,
                        timeout=5000) as suite_response_info:
                    _mouse_drag_html5(page, suite_source, root_drop)
                    assert indicator.is_visible()
                    indicator_box = indicator.bounding_box()
                    other_suite_box = target_suite_item.bounding_box()
                    assert indicator_box
                    assert other_suite_box
                    expected_suite_end = (
                        other_suite_box["y"] + other_suite_box["height"])
                    assert abs(indicator_box["y"] - expected_suite_end) < 5
                    page.mouse.up()
                suite_response = suite_response_info.value
                assert suite_response.status == 200
                page.wait_for_timeout(500)
                page.wait_for_load_state("networkidle")
                root_suite_order = page.locator(
                    "[data-spec-dnd] > ul.tree-root > "
                    "[data-drag-kind='suite']").evaluate_all(
                    "rows => rows.map(row => row.getAttribute('data-suite-id'))")
                assert root_suite_order == [
                    scenario["root_suite"], scenario["other_suite"],
                    scenario["child_suite"]]

                with page.expect_response(
                        lambda response: response.request.method == "POST"
                        and suite_move_path in response.url,
                        timeout=5000) as sibling_response_info:
                    _mouse_drag_html5(
                        page, suite_source, target_suite_row,
                        target_y_fraction=0.2)
                    assert indicator.is_visible()
                    indicator_box = indicator.bounding_box()
                    target_header_box = target_suite_row.bounding_box()
                    assert indicator_box
                    assert target_header_box
                    assert abs(indicator_box["y"] - target_header_box["y"]) < 5
                    page.mouse.up()
                sibling_response = sibling_response_info.value
                assert sibling_response.status == 200
                page.wait_for_timeout(500)
                page.wait_for_load_state("networkidle")
                root_suite_order = page.locator(
                    "[data-spec-dnd] > ul.tree-root > "
                    "[data-drag-kind='suite']").evaluate_all(
                    "rows => rows.map(row => row.getAttribute('data-suite-id'))")
                assert root_suite_order == [
                    scenario["root_suite"], scenario["child_suite"],
                    scenario["other_suite"]]
                assert not page_errors
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    with app.app_context():
        moved = db.session.get(TMTestCase, scenario["cases"]["alpha"])
        assert moved.suite_id == scenario["other_suite"]
        moved_beta = db.session.get(TMTestCase, scenario["cases"]["beta"])
        assert moved_beta.suite_id == scenario["other_suite"]
        moved_suite = db.session.get(TMSuite, scenario["child_suite"])
        assert moved_suite.parent_id is None
