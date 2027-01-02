"""Shared real-database helpers for CSV import/export route tests."""

import html
import json
import re

from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.models import (
    TMCaseRelationType, TMMainStatus, TMProject, TMProjectMember,
    TMProjectStatus, TMSuite, TMTestCase, TMTestCaseRelation,
    TMTestCaseVersion, TMVisibility)


def make_project(code, name, status=TMProjectStatus.ACTIVE,
                 visibility=TMVisibility.PRIVATE):
    row = TMProject(code=code, name=name, owner="admin", created_by="admin",
                    status=status, visibility=visibility)
    db.session.add(row)
    db.session.commit()
    return row.id


def add_member(project_id, username, project_role):
    user = User.query.filter_by(username=username).one()
    row = TMProjectMember(project_id=project_id, user_id=user.id,
                          project_role=project_role, added_by="admin")
    db.session.add(row)
    db.session.commit()
    return row.id


def grant_tm_access(username):
    user = User.query.filter_by(username=username).one()
    user.tm_access = True
    db.session.commit()
    return user.id


def make_suite(project_id, name="Import suite"):
    row = TMSuite(project_id=project_id, name=name, order=1)
    db.session.add(row)
    db.session.commit()
    return row.id


def make_case(project_id, title="Import coverage case", suite_id=None,
              status=TMMainStatus.APPROVED):
    project = db.session.get(TMProject, project_id)
    case = TMTestCase(project_id=project_id, suite_id=suite_id,
                      status=status, owner="author", created_by="author",
                      current_version=1)
    case.identifier = project.next_identifier("TC")
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(
        case_id=case.id, version=1, title=title,
        summary=f"Summary for {title}", preconditions="prepared",
        postconditions="cleaned", author="author", change_note="created")
    db.session.add(version)
    db.session.commit()
    return {"id": case.id, "identifier": case.identifier,
            "version_id": version.id}


def make_relation(project_id, case_id, other_id,
                  relation_type=TMCaseRelationType.DEPENDS_ON):
    row = TMTestCaseRelation(
        project_id=project_id, case_id=case_id, related_case_id=other_id,
        relation_type=relation_type, created_by="admin")
    db.session.add(row)
    db.session.commit()
    return row.id


def preview_payload(response):
    match = re.search(r'name="payload" value="([^"]+)"',
                      response.get_data(as_text=True))
    assert match, "preview must carry the explicit confirm payload"
    return html.unescape(match.group(1))


def confirm_payload(rows, policy="create"):
    return json.dumps({"rows": rows, "policy": policy})
