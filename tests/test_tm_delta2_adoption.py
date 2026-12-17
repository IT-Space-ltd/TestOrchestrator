"""Delta-2 VER-20..27 plan version adoption focused tests."""

from datetime import timedelta

import pytest

from testorchestrator import modules
from testorchestrator.execution import Project as TOProject
from testorchestrator.execution import Release
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm.adoption_models import (TMAdoptionRun,
                                                  TMAdoptionRunEntry)
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.assign_models import TMAssignment
from testorchestrator.tm.exec_models import (TMExecution, TMResultOrigin,
                                             TMResultStatus,
                                             effective_execution)
from testorchestrator.tm.link_models import (LINK_ACTIVE, TMObjectLink,
                                             TMProjectLink)
from testorchestrator.tm.link_reports import release_readiness_report
from testorchestrator.tm.models import (TMBuild, TMBuildState, TMMainStatus,
                                        TMPlan, TMPlanEntry, TMPlanStatus,
                                        TMProject, TMProjectMember, TMSuite,
                                        TMTestCase, TMTestCaseVersion,
                                        tm_set_setting, utcnow)
from testorchestrator.tm.plan_routes import plan_progress
from testorchestrator.tm.version_adoption import (newest_eligible_version,
                                                  select_adoption_candidates)
from tests.conftest import login


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        tm_set_setting("review.require_approved", "0")
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        db.session.commit()
        modules.invalidate_cache()


def _add_version(case, number, title=None):
    version = TMTestCaseVersion(
        case_id=case.id, version=number,
        title=title or f"{case.identifier} v{number}", author="admin",
        change_note=f"version {number}")
    db.session.add(version)
    db.session.flush()
    case.current_version = max(case.current_version, number)
    case.version_seq = max(case.version_seq, number)
    return version


def _case(project, title="Adoption case", status=TMMainStatus.DRAFT,
          suite_id=None):
    case = TMTestCase(project_id=project.id,
                      identifier=project.next_identifier("TC"),
                      status=status, suite_id=suite_id,
                      created_by="admin")
    db.session.add(case)
    db.session.flush()
    v1 = _add_version(case, 1, title)
    v2 = _add_version(case, 2, f"{title} revised")
    return case, v1, v2


def _scenario(auto_adopt=False, case_status=TMMainStatus.DRAFT):
    project = TMProject(code="ADOP", name="Adoption", owner="admin",
                        created_by="admin")
    db.session.add(project)
    db.session.flush()
    case, v1, v2 = _case(project, status=case_status)
    plan = TMPlan(project_id=project.id, identifier="ADOP-PLAN-0001",
                  name="Adoption plan", status=TMPlanStatus.ACTIVE,
                  auto_adopt_newer_versions=auto_adopt,
                  owner="admin", created_by="admin")
    db.session.add(plan)
    db.session.flush()
    entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                        pinned_version_id=v1.id, position=1)
    build = TMBuild(plan_id=plan.id, name="Build 1", created_by="admin")
    db.session.add_all([entry, build])
    db.session.commit()
    return {"project": project.id, "case": case.id, "v1": v1.id,
            "v2": v2.id, "plan": plan.id, "entry": entry.id,
            "build": build.id}


def _adoption_url(ids):
    return f"/tm/projects/{ids['project']}/plans/{ids['plan']}/adopt-versions"


def _token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    db.session.add(TMAPIToken(
        user_id=user.id, name="adoption api test",
        token_hash=TMAPIToken.digest(secret),
        expires_at=utcnow() + timedelta(days=1)))
    db.session.commit()
    return {"Authorization": f"Bearer {secret}"}


def test_ver20_newest_eligible_version_review_rule(app):
    with app.app_context():
        ids = _scenario()
        project = db.session.get(TMProject, ids["project"])
        case = db.session.get(TMTestCase, ids["case"])
        assert newest_eligible_version(case, project).id == ids["v2"]

        project.opt_review_required = True
        assert newest_eligible_version(case, project) is None
        case.status = TMMainStatus.APPROVED
        assert newest_eligible_version(case, project).id == ids["v2"]

        project.opt_review_required = False
        case.status = TMMainStatus.OBSOLETE
        assert newest_eligible_version(case, project) is None
        case.status = TMMainStatus.FUTURE
        assert newest_eligible_version(case, project) is None


def test_ver21_indicators_in_plan_detail_execution_screen_and_plan_list(
        client, app):
    login(client, "admin")
    with app.app_context():
        ids = _scenario()

    body = client.get(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}").get_data(
        as_text=True)
    assert "newer version available" in body
    assert "pinned v1" in body
    assert "newest v2" in body

    body = client.get(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}/execute").get_data(
        as_text=True)
    assert "newer version available" in body

    body = client.get(f"/tm/projects/{ids['project']}/plans").get_data(
        as_text=True)
    assert "1 newer version" in body


def test_ver22_preview_confirms_one_entry_preserves_assignment_and_audits_once(
        client, app):
    login(client, "admin")
    with app.app_context():
        ids = _scenario()
        user = User.query.filter_by(username="tester").one()
        db.session.add(TMAssignment(
            entry_id=ids["entry"], build_id=ids["build"], user_id=user.id,
            assigned_by="admin"))
        db.session.commit()

    preview = client.get(
        _adoption_url(ids) + f"?preview=1&scope=entry&entry_ids={ids['entry']}")
    assert preview.status_code == 200
    body = preview.get_data(as_text=True)
    assert "Nothing will change yet" in body
    assert "v1 → v2" in body
    assert "/compare?from=1&to=2" in body
    with app.app_context():
        entry = db.session.get(TMPlanEntry, ids["entry"])
        assert entry.pinned_version_id == ids["v1"]

    response = client.post(_adoption_url(ids), data={
        "action": "confirm", "entry_ids": [ids["entry"]],
    })
    assert response.status_code == 302
    with app.app_context():
        entry = db.session.get(TMPlanEntry, ids["entry"])
        assert entry.pinned_version_id == ids["v2"]
        assignments = TMAssignment.query.filter_by(entry_id=entry.id).all()
        assert len(assignments) == 1
        events = AuditEvent.query.filter_by(
            event="tm.plan.version_adoption").all()
        assert len(events) == 1
        run = TMAdoptionRun.query.filter_by(plan_id=ids["plan"]).one()
        assert run.source == "browser"
        assert run.entry_count == 1
        rows = TMAdoptionRunEntry.query.filter_by(
            adoption_run_id=run.id).all()
        assert len(rows) == 1
        assert rows[0].plan_entry_id == ids["entry"]
        assert rows[0].case_identifier == "ADOP-TC-0001"
        assert rows[0].from_version == 1
        assert rows[0].to_version == 2
        assert run.id in events[0].detail
        assert "1 entry adopted" in events[0].detail


def test_ver25_all_outdated_scale_run_record_lists_every_changed_entry(
        client, app):
    login(client, "admin")
    with app.app_context():
        ids = _scenario()
        project = db.session.get(TMProject, ids["project"])
        plan = db.session.get(TMPlan, ids["plan"])
        case = db.session.get(TMTestCase, ids["case"])
        expected = {ids["entry"]: {
            "case_id": case.id, "case_identifier": case.identifier,
            "from_version_id": ids["v1"], "to_version_id": ids["v2"],
        }}
        for position in range(2, 16):
            scale_case, scale_v1, scale_v2 = _case(
                project, title=f"Scale case {position}")
            scale_entry = TMPlanEntry(
                plan_id=plan.id, case_id=scale_case.id,
                pinned_version_id=scale_v1.id, position=position)
            db.session.add(scale_entry)
            db.session.flush()
            expected[scale_entry.id] = {
                "case_id": scale_case.id,
                "case_identifier": scale_case.identifier,
                "from_version_id": scale_v1.id,
                "to_version_id": scale_v2.id,
            }
        db.session.commit()

    response = client.post(_adoption_url(ids), data={
        "action": "confirm", "scope": "all",
    })
    assert response.status_code == 302
    legacy_inline_rows = "; ".join(
        f"{row['case_identifier']}: v1 -> v2" for row in expected.values())
    assert len(legacy_inline_rows) > 256
    with app.app_context():
        events = AuditEvent.query.filter_by(
            event="tm.plan.version_adoption").all()
        assert len(events) == 1
        run = TMAdoptionRun.query.filter_by(plan_id=ids["plan"]).one()
        assert run.entry_count == len(expected)
        assert run.source == "browser"
        assert run.actor == "admin"
        rows = TMAdoptionRunEntry.query.filter_by(
            adoption_run_id=run.id).order_by(
            TMAdoptionRunEntry.position).all()
        assert len(rows) == len(expected)
        assert [row.position for row in rows] == list(
            range(1, len(expected) + 1))
        for row in rows:
            wanted = expected[row.plan_entry_id]
            assert row.case_id == wanted["case_id"]
            assert row.case_identifier == wanted["case_identifier"]
            assert row.from_version_id == wanted["from_version_id"]
            assert row.from_version == 1
            assert row.to_version_id == wanted["to_version_id"]
            assert row.to_version == 2
            assert "/versions/compare?from=1&to=2" in row.comparison_url
        detail = events[0].detail
        assert run.id in detail
        assert f"{len(expected)} entries adopted" in detail
        assert len(detail) <= 256


def test_ver22_scope_resolution_for_selection_suite_and_all(app):
    with app.app_context():
        ids = _scenario()
        project = db.session.get(TMProject, ids["project"])
        plan = db.session.get(TMPlan, ids["plan"])
        suite = TMSuite(project_id=project.id, name="Parent", order=1)
        db.session.add(suite)
        db.session.flush()
        child = TMSuite(project_id=project.id, name="Child", parent_id=suite.id,
                        order=1)
        db.session.add(child)
        db.session.flush()
        outside_case, outside_v1, _outside_v2 = _case(
            project, title="Outside case")
        in_case, in_v1, _in_v2 = _case(project, title="Suite case",
                                       suite_id=child.id)
        outside_entry = TMPlanEntry(
            plan_id=plan.id, case_id=outside_case.id,
            pinned_version_id=outside_v1.id, position=2)
        in_entry = TMPlanEntry(
            plan_id=plan.id, case_id=in_case.id,
            pinned_version_id=in_v1.id, position=3)
        db.session.add_all([outside_entry, in_entry])
        db.session.flush()

        selected = select_adoption_candidates(
            plan, project, scope="selection",
            entry_ids=[ids["entry"], outside_entry.id])
        assert {row.entry.id for row in selected} == {ids["entry"], outside_entry.id}
        suite_rows = select_adoption_candidates(
            plan, project, scope="suite", suite_id=suite.id)
        assert [row.entry.id for row in suite_rows] == [in_entry.id]
        all_rows = select_adoption_candidates(plan, project, scope="all")
        assert {row.entry.id for row in all_rows} == {
            ids["entry"], outside_entry.id, in_entry.id}
        one = select_adoption_candidates(
            plan, project, scope="entry", entry_ids=[outside_entry.id])
        assert [row.entry.id for row in one] == [outside_entry.id]


def test_ver23_ver24_open_build_flags_older_result_without_rewriting_it(
        client, app):
    login(client, "admin")
    with app.app_context():
        ids = _scenario()
        db.session.add(TMExecution(
            plan_id=ids["plan"], case_id=ids["case"], build_id=ids["build"],
            case_version_id=ids["v1"], status=TMResultStatus.PASSED,
            origin=TMResultOrigin.MANUAL, executor="tester"))
        db.session.commit()

    response = client.post(_adoption_url(ids), data={
        "action": "confirm", "entry_ids": [ids["entry"]],
    })
    assert response.status_code == 302
    with app.app_context():
        execution = effective_execution(ids["plan"], ids["case"], ids["build"], None)
        assert execution.status == TMResultStatus.PASSED
        assert execution.case_version_id == ids["v1"]
        progress = plan_progress(db.session.get(TMPlan, ids["plan"]))
        assert progress["counts"]["passed"] == 1
        assert progress["counts"]["not run"] == 0

    body = client.get(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}/execute").get_data(
        as_text=True)
    assert "result is for an earlier version" in body

    with app.app_context():
        build = db.session.get(TMBuild, ids["build"])
        build.state = TMBuildState.CLOSED
        db.session.commit()
    body = client.get(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}/execute?build={ids['build']}"
    ).get_data(as_text=True)
    assert "result is for an earlier version" not in body
    with app.app_context():
        execution = effective_execution(ids["plan"], ids["case"], ids["build"], None)
        assert execution.status == TMResultStatus.PASSED
        assert execution.case_version_id == ids["v1"]


def test_ver24_readiness_report_counts_needs_retest_separately(app):
    with app.app_context():
        ids = _scenario()
        project = db.session.get(TMProject, ids["project"])
        to_project = TOProject(name="Adoption automation", description="")
        db.session.add(to_project)
        db.session.flush()
        release = Release(project_id=to_project.id, name="Adoption release",
                          status="in_progress")
        db.session.add(release)
        db.session.flush()
        link = TMProjectLink(
            tm_project_id=project.id, to_project_id=to_project.id,
            active_tm_key=project.id, active_to_key=to_project.id,
            state=LINK_ACTIVE, created_by="admin")
        db.session.add(link)
        db.session.flush()
        db.session.add(TMObjectLink(
            project_link_id=link.id, kind="release", tm_object_type="build",
            tm_object_id=ids["build"], to_object_type="release",
            to_object_id=release.id, state=LINK_ACTIVE,
            created_by="admin"))
        db.session.add(TMExecution(
            plan_id=ids["plan"], case_id=ids["case"], build_id=ids["build"],
            case_version_id=ids["v1"], status=TMResultStatus.PASSED,
            origin=TMResultOrigin.MANUAL, executor="tester"))
        entry = db.session.get(TMPlanEntry, ids["entry"])
        entry.pinned_version_id = ids["v2"]
        db.session.commit()

        data = release_readiness_report(project, link, user=User.query.filter_by(
            username="admin").one())
        row = data["readiness_rows"][0]
        assert row["manual_counts"]["passed"] == 1
        assert row["manual_needs_retest"] == 1
        assert "manual needs re-test" in data["headers"]
        build = db.session.get(TMBuild, ids["build"])
        build.state = TMBuildState.CLOSED
        db.session.commit()
        data = release_readiness_report(project, link, user=User.query.filter_by(
            username="admin").one())
        assert data["readiness_rows"][0]["manual_needs_retest"] == 0


def test_ver26_auto_adopt_at_approval_only_in_open_opted_in_plans(client, app):
    login(client, "admin")
    with app.app_context():
        ids = _scenario(auto_adopt=True, case_status=TMMainStatus.IN_REVIEW)
        project = db.session.get(TMProject, ids["project"])
        case = db.session.get(TMTestCase, ids["case"])
        manual_plan = TMPlan(
            project_id=project.id, identifier="ADOP-PLAN-0002",
            name="Manual adoption plan", status=TMPlanStatus.ACTIVE,
            auto_adopt_newer_versions=False, owner="admin", created_by="admin")
        closed_plan = TMPlan(
            project_id=project.id, identifier="ADOP-PLAN-0003",
            name="Completed plan", status=TMPlanStatus.COMPLETED,
            auto_adopt_newer_versions=True, owner="admin", created_by="admin")
        db.session.add_all([manual_plan, closed_plan])
        db.session.flush()
        manual_entry = TMPlanEntry(
            plan_id=manual_plan.id, case_id=case.id,
            pinned_version_id=ids["v1"], position=1)
        closed_entry = TMPlanEntry(
            plan_id=closed_plan.id, case_id=case.id,
            pinned_version_id=ids["v1"], position=1)
        db.session.add_all([manual_entry, closed_entry])
        db.session.commit()
        manual_entry_id = manual_entry.id
        closed_entry_id = closed_entry.id

    response = client.post(
        f"/tm/projects/{ids['project']}/cases/{ids['case']}/transition",
        data={"action": "approve", "comment": "approved for adoption"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMPlanEntry, ids["entry"]).pinned_version_id == ids["v2"]
        assert db.session.get(TMPlanEntry, manual_entry_id).pinned_version_id == ids["v1"]
        assert db.session.get(TMPlanEntry, closed_entry_id).pinned_version_id == ids["v1"]
        events = AuditEvent.query.filter_by(
            event="tm.plan.version_adoption").all()
        assert len(events) == 1
        run = TMAdoptionRun.query.filter_by(plan_id=ids["plan"]).one()
        assert run.source == "approval"
        assert run.actor == "admin"
        assert run.entry_count == 1
        rows = TMAdoptionRunEntry.query.filter_by(
            adoption_run_id=run.id).all()
        assert len(rows) == 1
        assert rows[0].plan_entry_id == ids["entry"]
        assert rows[0].case_identifier == "ADOP-TC-0001"
        assert "ADOP-PLAN-0001" in events[0].detail
        assert run.id in events[0].detail


def test_ver27_obsolete_pin_stays_flagged_in_plan_health(client, app):
    login(client, "admin")
    with app.app_context():
        ids = _scenario()
        case = db.session.get(TMTestCase, ids["case"])
        case.status = TMMainStatus.OBSOLETE
        db.session.commit()

    response = client.get(f"/tm/projects/{ids['project']}/plans/{ids['plan']}")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Plan health" in body
    assert "pinned version obsolete" in body
    assert "ADOP-TC-0001" in body
    with app.app_context():
        assert db.session.get(TMPlanEntry, ids["entry"]) is not None


def test_api_exposes_indicators_preview_confirm_and_openapi(client, app):
    with app.app_context():
        ids = _scenario()
        headers = _token()

    detail = client.get(f"/tm/api/v1/plans/{ids['plan']}", headers=headers)
    assert detail.status_code == 200
    payload = detail.get_json()
    assert payload["auto_adopt_newer_versions"] is False
    assert payload["newer_version_count"] == 1
    entry_payload = payload["entries"][0]
    assert entry_payload["newest_eligible_version"] == 2
    assert entry_payload["newer_version_available"] is True
    assert entry_payload["pinned_version_obsolete"] is False

    preview = client.post(
        f"/tm/api/v1/plans/{ids['plan']}/adopt-versions", headers=headers,
        json={"dry_run": True, "scope": "all"})
    assert preview.status_code == 200
    preview_payload = preview.get_json()
    assert preview_payload["dry_run"] is True
    assert preview_payload["count"] == 1
    assert preview_payload["changes"][0]["from_version"] == 1
    assert preview_payload["changes"][0]["to_version"] == 2
    with app.app_context():
        assert db.session.get(TMPlanEntry, ids["entry"]).pinned_version_id == ids["v1"]

    confirm = client.post(
        f"/tm/api/v1/plans/{ids['plan']}/adopt-versions", headers=headers,
        json={"dry_run": False, "scope": "all"})
    assert confirm.status_code == 200
    confirm_payload = confirm.get_json()
    assert confirm_payload["count"] == 1
    assert confirm_payload["adoption_run_id"]
    with app.app_context():
        assert db.session.get(TMPlanEntry, ids["entry"]).pinned_version_id == ids["v2"]
        run = db.session.get(TMAdoptionRun,
                             confirm_payload["adoption_run_id"])
        assert run.source == "api"
        assert run.entry_count == 1
        assert len(run.entries) == 1

    openapi = client.get("/tm/api/v1/openapi.json", headers=headers).get_json()
    operation = openapi["paths"]["/plans/{plan_id}/adopt-versions"]["post"]
    assert "Adopt newer versions" in operation["summary"]
    schema = operation["requestBody"]["content"]["application/json"]["schema"]
    assert "dry_run" in schema["properties"]


def test_ver22_permission_matrix_blocks_test_designer(app):
    with app.app_context():
        ids = _scenario()
        project = db.session.get(TMProject, ids["project"])
        user = User.query.filter_by(username="po").one()
        user.tm_access = True
        user.tm_role = "test_designer"
        db.session.add(TMProjectMember(
            project_id=project.id, user_id=user.id,
            project_role="test_designer", added_by="admin"))
        db.session.commit()
        from testorchestrator.tm.permissions import can
        assert not can(user, project, "plans.adopt_versions")


def test_ver26_auto_adopt_option_is_off_by_default_and_editable_in_browser_and_api(
        client, app):
    login(client, "admin")
    with app.app_context():
        project = TMProject(code="ADOPOPT", name="Adoption options",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.commit()
        project_id = project.id
        headers = _token()

    response = client.post(f"/tm/projects/{project_id}/plans/new", data={
        "name": "Browser auto plan", "auto_adopt_newer_versions": "1",
    })
    assert response.status_code == 302
    with app.app_context():
        browser_plan = TMPlan.query.filter_by(name="Browser auto plan").one()
        assert browser_plan.auto_adopt_newer_versions is True
        browser_plan_id = browser_plan.id

    response = client.post(
        f"/tm/projects/{project_id}/plans/{browser_plan_id}/edit", data={
            "name": "Browser auto plan", "owner": "admin",
        })
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMPlan, browser_plan_id).auto_adopt_newer_versions is False

    created = client.post(f"/tm/api/v1/projects/{project_id}/plans",
                          headers=headers, json={
                              "name": "API auto plan",
                              "auto_adopt_newer_versions": True,
                          })
    assert created.status_code == 201
    api_plan = created.get_json()
    assert api_plan["auto_adopt_newer_versions"] is True
    updated = client.patch(f"/tm/api/v1/plans/{api_plan['id']}",
                           headers=headers,
                           json={"auto_adopt_newer_versions": False})
    assert updated.status_code == 200
    assert updated.get_json()["auto_adopt_newer_versions"] is False
