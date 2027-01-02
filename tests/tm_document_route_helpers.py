"""Shared real-database helpers for generated-document route tests."""

from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.document_jobs import store_completed_document
from testorchestrator.tm.document_models import TMGeneratedDocument
from testorchestrator.tm.models import (
    TMMainStatus, TMMemberPlan, TMPlan, TMPlanStatus, TMProject,
    TMProjectMember, TMProjectStatus, TMSuite, TMTestCase, TMTestCaseVersion,
    TMVisibility)


def make_project(code, name, status=TMProjectStatus.ACTIVE,
                 visibility=TMVisibility.PRIVATE):
    row = TMProject(code=code, name=name, owner="admin", created_by="admin",
                    status=status, visibility=visibility)
    db.session.add(row)
    db.session.commit()
    return row.id


def add_member(project_id, username, project_role, plan_access="all"):
    user = User.query.filter_by(username=username).one()
    row = TMProjectMember(project_id=project_id, user_id=user.id,
                          project_role=project_role, plan_access=plan_access,
                          added_by="admin")
    db.session.add(row)
    db.session.commit()
    return row.id


def grant_plan(member_id, plan_id):
    row = TMMemberPlan(member_id=member_id, plan_id=plan_id)
    db.session.add(row)
    db.session.commit()
    return row


def make_suite(project_id, name, order=1, parent_id=None):
    row = TMSuite(project_id=project_id, parent_id=parent_id, name=name,
                  order=order, description=f"Description for {name}")
    db.session.add(row)
    db.session.commit()
    return row.id


def make_case(project_id, title="Documented route case", suite_id=None):
    project = db.session.get(TMProject, project_id)
    case = TMTestCase(project_id=project_id, suite_id=suite_id,
                      status=TMMainStatus.APPROVED, owner="author",
                      created_by="author", current_version=1)
    case.identifier = project.next_identifier("TC")
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(
        case_id=case.id, version=1, title=title,
        summary=f"Summary for {title}", preconditions="Prepared test data",
        postconditions="Clean up test data", author="author",
        change_note="created")
    db.session.add(version)
    db.session.commit()
    return {"id": case.id, "identifier": case.identifier,
            "version_id": version.id}


def make_plan(project_id, name, status=TMPlanStatus.ACTIVE):
    project = db.session.get(TMProject, project_id)
    row = TMPlan(project_id=project_id, name=name, status=status,
                 owner="admin", created_by="admin")
    row.identifier = project.next_identifier("PLAN")
    db.session.add(row)
    db.session.commit()
    return row.id


def make_generated_document(project_id, title, *, plan_id=None,
                            status="completed", fmt="html", keep_file=False,
                            storage_path="", created_by="admin"):
    row = TMGeneratedDocument(
        project_id=project_id, plan_id=plan_id, kind="test_specification",
        title=title, format=fmt, status=status, keep_file=keep_file,
        storage_path=storage_path or None, created_by=created_by)
    db.session.add(row)
    db.session.commit()
    return row.id


def make_stored_document(project_id, title="Stored route document", *,
                         fmt="html", data=b"<html>stored document bytes</html>",
                         keep_file=False, username="admin"):
    user = User.query.filter_by(username=username).one()
    project = db.session.get(TMProject, project_id)
    row = store_completed_document(
        user, project, "test_specification", title, fmt,
        {"project_id": project_id}, data, commit=False)
    row.keep_file = keep_file
    db.session.commit()
    return row.id


def specification_post_payload(suite_id=None, fmt="html", **overrides):
    values = {
        "options_present": "1", "summary": "1", "steps": "1",
        "expected_results": "1", "language": "en", "format": fmt,
    }
    if suite_id:
        values["suite_id"] = suite_id
    values.update(overrides)
    return values
