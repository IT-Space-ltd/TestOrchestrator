"""Shared real-database fixtures for copy-route unit and pytest-bdd tests."""

import json

from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.copy_models import TMCopyItem, TMCopyRun
from testorchestrator.tm.models import (
    TMMainStatus, TMMilestone, TMPlan, TMPlanEntry, TMPlanStatus, TMPlatform,
    TMProject, TMProjectMember, TMProjectStatus, TMRequirement,
    TMRequirementGroup, TMRequirementSpecification,
    TMRequirementSpecificationStatus, TMRequirementSpecificationType,
    TMRequirementStatus, TMRequirementVersion, TMSuite, TMTestCase,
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


def make_suite_tree(project_id, root_name="Regression root",
                    child_name="Nested browser child"):
    root = TMSuite(project_id=project_id, name=root_name, order=1)
    db.session.add(root)
    db.session.flush()
    child = TMSuite(project_id=project_id, parent_id=root.id,
                    name=child_name, order=1)
    db.session.add(child)
    db.session.commit()
    return {"root_id": root.id, "child_id": child.id}


def make_case(project_id, title="Portable copy case", suite_id=None,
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
        summary=f"summary for {title}", preconditions="preconditions",
        postconditions="postconditions", author="author",
        change_note="created")
    db.session.add(version)
    db.session.commit()
    return {"id": case.id, "identifier": case.identifier,
            "version_id": version.id}


def spec_options(target_project_id="", target_suite_id="", **overrides):
    values = {
        "target_project_id": target_project_id,
        "target_suite_id": target_suite_id,
        "include_cases": "1", "status_filter": "", "keyword_filter": "",
        "wrapper_suite": "0", "keep_origin": "1", "version_mode": "latest",
        "status_mode": "keep", "keep_original_author": "0",
        "copy_attachments": "1", "keyword_missing": "create",
        "enable_custom_fields": "0", "already_copied": "reuse",
        "name_conflict": "suffix", "invalid_policy": "atomic",
        "match_links_by_title": "0", "copy_automation_links": "0",
        "copy_templates": "0",
    }
    values.update(overrides)
    return values


def form_payload(step, options, **lists):
    data = dict(options)
    data["step"] = step
    for key, values in lists.items():
        if values:
            data[key] = list(values)
    return data


def make_requirement_world(project_id):
    project = db.session.get(TMProject, project_id)
    spec = TMRequirementSpecification(
        project_id=project_id, title="Customer requirements",
        scope="copy route scope",
        type=TMRequirementSpecificationType.FUNCTIONAL,
        status=TMRequirementSpecificationStatus.VALID,
        created_by="admin")
    db.session.add(spec)
    db.session.flush()
    group = TMRequirementGroup(
        project_id=project_id, specification_id=spec.id,
        name="Authentication", order=1)
    db.session.add(group)
    db.session.flush()
    valid = TMRequirement(
        project_id=project_id, specification_id=spec.id, group_id=group.id,
        type="functional", status=TMRequirementStatus.VALID,
        priority="high", owner="admin", external_ref="EXT-COPY-1",
        current_version=1, created_by="admin")
    valid.identifier = project.next_identifier("REQ")
    draft = TMRequirement(
        project_id=project_id, specification_id=spec.id, group_id=group.id,
        type="functional", status=TMRequirementStatus.DRAFT,
        priority="medium", owner="", external_ref="EXT-COPY-2",
        current_version=1, created_by="admin")
    draft.identifier = project.next_identifier("REQ")
    db.session.add_all([valid, draft])
    db.session.flush()
    db.session.add(TMRequirementVersion(
        requirement_id=valid.id, version=1, title="User logs in",
        description="login description", author="author",
        change_note="created"))
    db.session.add(TMRequirementVersion(
        requirement_id=draft.id, version=1, title="Password reset",
        description="reset description", author="author",
        change_note="created"))
    db.session.commit()
    return {"spec_id": spec.id, "group_id": group.id,
            "valid_id": valid.id, "draft_id": draft.id,
            "valid_identifier": valid.identifier,
            "draft_identifier": draft.identifier}


def req_options(target_project_id="", **overrides):
    values = {
        "target_project_id": target_project_id,
        "target_specification_id": "", "target_group_id": "",
        "copy_covering_cases": "0", "covering_target_suite_id": "",
        "keep_origin": "1", "version_mode": "latest", "status_mode": "keep",
        "keep_original_author": "0", "copy_attachments": "1",
        "keyword_missing": "create", "enable_custom_fields": "0",
        "already_copied": "reuse", "name_conflict": "suffix",
        "invalid_policy": "atomic", "match_links_by_title": "0",
        "copy_automation_links": "0", "copy_templates": "0",
    }
    values.update(overrides)
    return values


def make_plan_world(source_project_id):
    source = db.session.get(TMProject, source_project_id)
    platform = TMPlatform(project_id=source_project_id, name="Linux/Firefox")
    db.session.add(platform)
    db.session.flush()
    case = TMTestCase(project_id=source_project_id,
                      status=TMMainStatus.APPROVED, owner="author",
                      created_by="author", current_version=1)
    case.identifier = source.next_identifier("TC")
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(
        case_id=case.id, version=1, title="Planned checkout",
        summary="plan copy route case", author="author",
        change_note="created")
    db.session.add(version)
    db.session.flush()
    plan = TMPlan(project_id=source_project_id, name="Release regression",
                  description="copy route plan", status=TMPlanStatus.ACTIVE,
                  planned_start="2027-01-01", planned_end="2027-01-31",
                  owner="admin", created_by="admin")
    plan.identifier = source.next_identifier("PLAN")
    db.session.add(plan)
    db.session.flush()
    entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                        pinned_version_id=version.id, position=1,
                        urgency="high")
    milestone = TMMilestone(plan_id=plan.id, name="Release candidate",
                            target_date="2027-01-20", goal_basis="executed",
                            goal_overall=100, position=1, created_by="admin")
    db.session.add_all([entry, milestone])
    db.session.commit()
    return {"plan_id": plan.id, "identifier": plan.identifier,
            "platform_id": platform.id, "milestone_id": milestone.id,
            "case_id": case.id, "case_identifier": case.identifier,
            "version_id": version.id, "entry_id": entry.id}


def plan_options(target_project_id="", **overrides):
    from testorchestrator.tm.plan_copy import default_plan_options
    values = default_plan_options(target_project_id)
    values.update(overrides)
    return values


def make_copy_run(source_project_id, target_project_id, status="completed",
                  username="admin", formula_note=False):
    user = User.query.filter_by(username=username).one()
    run = TMCopyRun(
        source_project_id=source_project_id,
        target_project_id=target_project_id,
        content_mode="specification", status=status,
        counts_json=json.dumps({"case": {"copied": 1, "total": 1}}),
        options_json=json.dumps({"copy_attachments": "1"}),
        created_by=username, created_by_id=user.id,
        progress_total=4 if status == "running" else 1,
        progress_done=2 if status == "running" else 0,
        progress_message="worker is copying" if status == "running" else "")
    db.session.add(run)
    db.session.flush()
    note = "=cmd|'/c calc'!A1" if formula_note else "ordinary copy note"
    db.session.add(TMCopyItem(
        copy_run_id=run.id, position=1, object_type="case",
        source_identifier="SRC-TC-0001", new_identifier="TGT-TC-0001",
        outcome="copied", note=note))
    db.session.commit()
    return run.id
