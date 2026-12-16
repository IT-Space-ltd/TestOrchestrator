"""CPY-47 automation-link behaviour during specification copying."""

import pytest

from testorchestrator import modules
from testorchestrator.execution import DiscoveredItem, GitBinding, Project
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.copy_engine import (build_spec_copy_plan,
                                             execute_spec_copy)
from testorchestrator.tm.copy_models import TMCopyRun
from testorchestrator.tm.link_models import (LINK_ACTIVE, TMObjectLink,
                                             TMProjectLink)
from testorchestrator.tm.models import (TMMainStatus, TMProject, TMTestCase,
                                        TMTestCaseVersion, new_id, utcnow)


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        if not modules.is_enabled(modules.MODULE_TO):
            modules.set_enabled(modules.MODULE_TO, True, "teardown")
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _linked_world(app, *, target_linked_to_other=False):
    """Create one linked source case and optionally a target linked elsewhere."""
    with app.app_context():
        source = TMProject(code="CPS", name="Copy automation source",
                           owner="admin", created_by="admin")
        target = TMProject(code="CPT", name="Copy automation target",
                           owner="admin", created_by="admin")
        to_project = Project(name="Shared automation", description="")
        other_to = Project(name="Other automation", description="")
        db.session.add_all([source, target, to_project, other_to])
        db.session.flush()
        binding = GitBinding(project_id=to_project.id, name="repo",
                             url="/tmp/repo", ref="main")
        db.session.add(binding)
        db.session.flush()
        item = DiscoveredItem(project_id=to_project.id, binding_id=binding.id,
                              sha="abc123", kind="case",
                              path="tests/test_login.py", name="test_login")
        db.session.add(item)
        case = TMTestCase(project_id=source.id, status=TMMainStatus.APPROVED,
                          created_by="admin", current_version=1)
        case.identifier = source.next_identifier("TC")
        db.session.add(case)
        db.session.flush()
        db.session.add(TMTestCaseVersion(
            case_id=case.id, version=1, title="Login copy source",
            author="admin"))
        project_link = TMProjectLink(
            id=new_id(), tm_project_id=source.id, to_project_id=to_project.id,
            active_tm_key=source.id, active_to_key=to_project.id,
            state=LINK_ACTIVE, created_by="admin")
        project_link.set_settings({})
        db.session.add(project_link)
        db.session.flush()
        object_link = TMObjectLink(
            id=new_id(), project_link_id=project_link.id, kind="case",
            tm_object_type="case", tm_object_id=case.id,
            to_object_type="discovered_item", to_object_id=item.id,
            state=LINK_ACTIVE, last_verified_at=utcnow(), created_by="admin")
        db.session.add(object_link)
        target_link_id = ""
        if target_linked_to_other:
            other_binding = GitBinding(project_id=other_to.id, name="otherrepo",
                                       url="/tmp/other", ref="main")
            db.session.add(other_binding)
            target_link = TMProjectLink(
                id=new_id(), tm_project_id=target.id,
                to_project_id=other_to.id, active_tm_key=target.id,
                active_to_key=other_to.id, state=LINK_ACTIVE,
                created_by="admin")
            target_link.set_settings({})
            db.session.add(target_link)
            db.session.flush()
            target_link_id = target_link.id
        db.session.commit()
        return {
            "source": source.id, "target": target.id,
            "to_project": to_project.id, "item": item.id,
            "case": case.id, "case_identifier": case.identifier,
            "project_link": project_link.id,
            "object_link": object_link.id,
            "target_link": target_link_id,
        }


def _options(target_project_id, copy_automation_links="0"):
    return {
        "target_project_id": target_project_id, "target_suite_id": "",
        "include_cases": "1", "status_filter": "", "keyword_filter": "",
        "wrapper_suite": "0", "keep_origin": "1", "version_mode": "latest",
        "status_mode": "keep", "keep_original_author": "0",
        "copy_attachments": "1", "keyword_missing": "create",
        "enable_custom_fields": "0", "already_copied": "reuse",
        "name_conflict": "suffix", "invalid_policy": "atomic",
        "match_links_by_title": "0",
        "copy_automation_links": copy_automation_links,
    }


def _copy_one_case(app, ids, target_id, copy_automation_links):
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        source = db.session.get(TMProject, ids["source"])
        target = db.session.get(TMProject, target_id)
        plan = build_spec_copy_plan(
            user, source, target, [], [ids["case"]],
            _options(target_id, copy_automation_links))
        assert not plan["errors"]
        dependencies = plan["case_items"][0]["dependencies"]
        automation = [row for row in dependencies
                      if row["type"] == "automation_link"]
        assert len(automation) == 1
        run = execute_spec_copy(plan)
        return plan, run.id, automation[0]


def test_automation_link_dropped_by_default_and_reported(app):
    ids = _linked_world(app)
    _plan, run_id, dependency = _copy_one_case(
        app, ids, ids["source"], "0")
    assert dependency["outcome"] == "dropped"
    assert "not copied by default" in dependency["note"]
    with app.app_context():
        copied_case = TMTestCase.query.filter(
            TMTestCase.project_id == ids["source"],
            TMTestCase.id != ids["case"]).one()
        assert TMObjectLink.query.filter_by(
            tm_object_id=copied_case.id).count() == 0
        run = db.session.get(TMCopyRun, run_id)
        report_rows = [row for row in run.items
                       if row.object_type == "automation_link"]
        assert len(report_rows) == 1
        assert report_rows[0].outcome == "dropped"


def test_automation_link_copied_only_by_explicit_option_in_shared_bridge(app):
    ids = _linked_world(app)
    _plan, run_id, dependency = _copy_one_case(
        app, ids, ids["source"], "1")
    assert dependency["outcome"] == "copied"
    with app.app_context():
        copied_case = TMTestCase.query.filter(
            TMTestCase.project_id == ids["source"],
            TMTestCase.id != ids["case"]).one()
        copied_link = TMObjectLink.query.filter_by(
            tm_object_id=copied_case.id).one()
        assert copied_link.project_link_id == ids["project_link"]
        assert copied_link.to_object_id == ids["item"]
        assert copied_link.state == LINK_ACTIVE
        assert copied_link.id != ids["object_link"]
        run = db.session.get(TMCopyRun, run_id)
        report_rows = [row for row in run.items
                       if row.object_type == "automation_link"]
        assert len(report_rows) == 1
        assert report_rows[0].outcome == "copied"
        assert report_rows[0].new_object_id == copied_link.id


def test_automation_link_never_crosses_to_a_different_orchestrator_project(app):
    ids = _linked_world(app, target_linked_to_other=True)
    _plan, run_id, dependency = _copy_one_case(
        app, ids, ids["target"], "1")
    assert dependency["outcome"] == "dropped"
    assert "same Test Orchestrator project" in dependency["note"]
    with app.app_context():
        copied_case = TMTestCase.query.filter_by(
            project_id=ids["target"]).one()
        assert copied_case.id != ids["case"]
        assert TMObjectLink.query.filter_by(
            tm_object_id=copied_case.id).count() == 0
        run = db.session.get(TMCopyRun, run_id)
        report_rows = [row for row in run.items
                       if row.object_type == "automation_link"]
        assert len(report_rows) == 1
        assert report_rows[0].outcome == "dropped"
