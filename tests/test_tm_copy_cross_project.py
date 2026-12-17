"""Delta D1 phase 2 — cross-project and requirement copying."""

import io

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm import requirement_copy
from testorchestrator.tm.copy_models import TMCopyRun
from testorchestrator.tm.models import (
    TMCaseVersionKeyword, TMCustomField, TMCustomFieldProject, TMCustomFieldValue,
    TMKeyword, TMMainStatus, TMProject, TMProjectMember,
    TMProjectStatus, TMReqCaseLink, TMRequirement, TMRequirementGroup,
    TMRequirementRelation, TMRequirementRelationType,
    TMRequirementSpecification, TMRequirementSpecificationStatus,
    TMRequirementSpecificationType, TMRequirementStatus,
    TMRequirementKeyword, TMRequirementVersion, TMStep, TMSuite, TMTestCase,
    TMTestCaseVersion)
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


def _project(app, code, name, status=TMProjectStatus.ACTIVE):
    with app.app_context():
        row = TMProject(code=code, name=name, owner="admin",
                        created_by="admin", status=status)
        db.session.add(row)
        db.session.commit()
        return row.id


@pytest.fixture
def projects(client, app):
    source = _project(app, "CPS", "Copy source")
    target = _project(app, "CPT", "Copy target")
    login(client, "admin")
    return source, target


def _case(app, project_id, title="Portable case", suite_id=None,
          status=TMMainStatus.APPROVED):
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        case = TMTestCase(project_id=project_id, suite_id=suite_id,
                          status=status, owner="author", created_by="author",
                          current_version=1)
        case.identifier = project.next_identifier("TC")
        db.session.add(case)
        db.session.flush()
        version = TMTestCaseVersion(
            case_id=case.id, version=1, title=title,
            summary="portable summary", preconditions="pre",
            postconditions="post", author="author", change_note="created")
        db.session.add(version)
        db.session.flush()
        db.session.add(TMStep(version_id=version.id, order=0,
                              action="act", expected="expected"))
        db.session.commit()
        return {"id": case.id, "identifier": case.identifier,
                "version": version.id}


def _spec_fixture(app, project_id):
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        spec = TMRequirementSpecification(
            project_id=project_id, title="Customer Requirements",
            scope="portable scope",
            type=TMRequirementSpecificationType.FUNCTIONAL,
            status=TMRequirementSpecificationStatus.VALID,
            created_by="admin")
        db.session.add(spec)
        db.session.flush()
        group = TMRequirementGroup(
            project_id=project_id, specification_id=spec.id,
            name="Authentication", order=2)
        db.session.add(group)
        db.session.flush()
        req1 = TMRequirement(
            project_id=project_id, specification_id=spec.id,
            group_id=group.id, type="functional",
            status=TMRequirementStatus.VALID, priority="high",
            owner="admin", external_ref="EXT-1", current_version=2,
            created_by="admin")
        req1.identifier = project.next_identifier("REQ")
        req2 = TMRequirement(
            project_id=project_id, specification_id=spec.id,
            group_id=group.id, type="functional",
            status=TMRequirementStatus.VALID, priority="medium",
            owner="", external_ref="EXT-2", current_version=1,
            created_by="admin")
        req2.identifier = project.next_identifier("REQ")
        db.session.add_all([req1, req2])
        db.session.flush()
        db.session.add(TMRequirementVersion(
            requirement_id=req1.id, version=1, title="User logs in old",
            description="old", author="author", change_note="created"))
        db.session.add(TMRequirementVersion(
            requirement_id=req1.id, version=2, title="User logs in",
            description="current **markdown**", author="author",
            change_note="revised"))
        db.session.add(TMRequirementVersion(
            requirement_id=req2.id, version=1, title="Password reset",
            description="reset description", author="author",
            change_note="created"))
        db.session.add(TMRequirementRelation(
            project_id=project_id, requirement_id=req1.id,
            related_requirement_id=req2.id,
            relation_type=TMRequirementRelationType.DEPENDS_ON,
            created_by="admin"))
        db.session.commit()
        return {"spec_id": spec.id, "group_id": group.id,
                "req1_id": req1.id, "req2_id": req2.id,
                "req1_identifier": req1.identifier,
                "req2_identifier": req2.identifier}


def _spec_options(**overrides):
    values = {
        "target_project_id": "", "target_suite_id": "", "include_cases": "1",
        "status_filter": "", "keyword_filter": "", "wrapper_suite": "0",
        "keep_origin": "1", "version_mode": "latest", "status_mode": "keep",
        "keep_original_author": "0", "copy_attachments": "1",
        "keyword_missing": "create", "enable_custom_fields": "0",
        "already_copied": "reuse", "name_conflict": "suffix",
        "invalid_policy": "atomic", "match_links_by_title": "0",
    }
    values.update(overrides)
    return values


def _req_options(**overrides):
    values = {
        "target_project_id": "", "target_specification_id": "",
        "target_group_id": "", "copy_covering_cases": "0",
        "covering_target_suite_id": "", "keep_origin": "1",
        "version_mode": "latest", "status_mode": "keep",
        "keep_original_author": "0", "copy_attachments": "1",
        "enable_custom_fields": "0", "already_copied": "reuse",
        "name_conflict": "suffix", "invalid_policy": "atomic",
        "match_links_by_title": "0",
    }
    values.update(overrides)
    return values


def _payload(step, options, **lists):
    data = dict(options)
    data["step"] = step
    for key, values in lists.items():
        if values:
            data[key] = list(values)
    return data


def test_cross_project_case_copy_matches_keywords_by_name_resets_status_and_audits(
        client, app, projects):
    source, target = projects
    made = _case(app, source)
    with app.app_context():
        keyword = TMKeyword(project_id=source, name="smoke")
        db.session.add(keyword)
        db.session.flush()
        db.session.add(TMCaseVersionKeyword(
            keyword_id=keyword.id, version_id=made["version"]))
        target_suite = TMSuite(project_id=target, name="Target area")
        db.session.add(target_suite)
        db.session.commit()
        target_suite_id = target_suite.id
        before_identifier = db.session.get(TMTestCase, made["id"]).identifier

    options = _spec_options(target_project_id=target,
                            target_suite_id=target_suite_id,
                            status_mode="")
    data = _payload("preview", options, case_ids=[made["id"]])
    preview = client.post(f"/tm/projects/{source}/copy/specification", data=data)
    assert preview.status_code == 200
    assert b"Dry run only" in preview.data
    with app.app_context():
        assert TMTestCase.query.filter_by(project_id=target).count() == 0
    confirm = client.post(
        f"/tm/projects/{source}/copy/specification",
        data=_payload("confirm", options, case_ids=[made["id"]]))
    assert confirm.status_code == 302

    with app.app_context():
        copied = TMTestCase.query.filter_by(project_id=target).one()
        assert copied.identifier != before_identifier
        assert copied.identifier.startswith("CPT-TC-")
        assert copied.status == TMMainStatus.DRAFT
        assert copied.origin_project_code == "CPS"
        assert copied.origin_identifier == before_identifier
        target_keyword = TMKeyword.query.filter_by(
            project_id=target, name="smoke").one()
        assert TMCaseVersionKeyword.query.filter_by(
            keyword_id=target_keyword.id,
            version_id=copied.version_row().id).count() == 1
        source_case = TMTestCase.query.filter_by(project_id=source).one()
        assert source_case.status == TMMainStatus.APPROVED
        run = TMCopyRun.query.filter_by(status="completed").one()
        assert run.source_project_id == source
        assert run.target_project_id == target
        assert run.counts()["case"]["copied"] == 1
        assert AuditEvent.query.filter_by(event="tm.copy.completed").count() == 2


def test_second_cross_project_copy_reuses_earlier_case(client, app, projects):
    source, target = projects
    made = _case(app, source)
    options = _spec_options(target_project_id=target)
    for step in ("preview", "confirm"):
        resp = client.post(
            f"/tm/projects/{source}/copy/specification",
            data=_payload(step, options, case_ids=[made["id"]]))
        assert resp.status_code == (200 if step == "preview" else 302)
    for step in ("preview", "confirm"):
        resp = client.post(
            f"/tm/projects/{source}/copy/specification",
            data=_payload(step, options, case_ids=[made["id"]]))
        assert resp.status_code == (200 if step == "preview" else 302)
    with app.app_context():
        assert TMTestCase.query.filter_by(project_id=target).count() == 1
        runs = TMCopyRun.query.filter_by(status="completed").order_by(
            TMCopyRun.created_at).all()
        assert len(runs) == 2
        assert runs[-1].counts()["case"]["reused"] == 1
        assert runs[-1].counts()["case"]["copied"] == 0


def test_requirement_copy_with_relations_covering_cases_and_report(
        client, app, projects):
    source, target = projects
    fixture = _spec_fixture(app, source)
    case = _case(app, source, title="Login coverage")
    with app.app_context():
        req = db.session.get(TMRequirement, fixture["req1_id"])
        db.session.add(TMReqCaseLink(
            requirement_id=req.id, case_id=case["id"],
            requirement_version=req.current_version))
        db.session.commit()

    options = _req_options(target_project_id=target,
                           copy_covering_cases="1", status_mode="")
    preview = client.post(
        f"/tm/projects/{source}/copy/requirements",
        data=_payload("preview", options,
                      specification_ids=[fixture["spec_id"]]))
    assert preview.status_code == 200
    html = preview.get_data(as_text=True)
    assert "Requirement copy preview" in html
    assert "coverage_link" in html
    with app.app_context():
        assert TMRequirement.query.filter_by(project_id=target).count() == 0
        assert TMTestCase.query.filter_by(project_id=target).count() == 0

    confirm = client.post(
        f"/tm/projects/{source}/copy/requirements",
        data=_payload("confirm", options,
                      specification_ids=[fixture["spec_id"]]))
    assert confirm.status_code == 302, confirm.get_data(as_text=True)

    with app.app_context():
        copied_spec = TMRequirementSpecification.query.filter_by(
            project_id=target).one()
        assert copied_spec.title == "Customer Requirements"
        assert copied_spec.status == TMRequirementSpecificationStatus.DRAFT
        assert copied_spec.origin_project_code == "CPS"
        copied_group = TMRequirementGroup.query.filter_by(
            project_id=target).one()
        assert copied_group.specification_id == copied_spec.id
        assert copied_group.origin_project_code == "CPS"
        copied_reqs = TMRequirement.query.filter_by(project_id=target).order_by(
            TMRequirement.identifier).all()
        assert len(copied_reqs) == 2
        assert all(row.identifier.startswith("CPT-REQ-") for row in copied_reqs)
        assert all(row.status == TMRequirementStatus.DRAFT for row in copied_reqs)
        assert all(row.group_id == copied_group.id for row in copied_reqs)
        copied_req1 = TMRequirement.query.filter_by(
            project_id=target, origin_identifier=fixture["req1_identifier"]).one()
        copied_req2 = TMRequirement.query.filter_by(
            project_id=target, origin_identifier=fixture["req2_identifier"]).one()
        assert copied_req1.current_version == 1
        assert copied_req1.version_row().title == "User logs in"
        assert copied_req1.version_row().description == "current **markdown**"
        assert TMRequirementRelation.query.filter_by(
            project_id=target, requirement_id=copied_req1.id,
            related_requirement_id=copied_req2.id,
            relation_type=TMRequirementRelationType.DEPENDS_ON).count() == 1
        copied_case = TMTestCase.query.filter_by(project_id=target).one()
        assert copied_case.status == TMMainStatus.DRAFT
        covering_suite = db.session.get(TMSuite, copied_case.suite_id)
        assert covering_suite.name == "Customer Requirements covering cases"
        link = TMReqCaseLink.query.filter_by(
            requirement_id=copied_req1.id, case_id=copied_case.id).one()
        assert link.requirement_version == copied_req1.current_version
        # Results are never copied; the target starts with traceability only.
        assert copied_case.origin_project_code == "CPS"
        run = TMCopyRun.query.filter_by(status="completed").one()
        assert run.content_mode == "requirements"
        counts = run.counts()
        assert counts["requirement"]["copied"] == 2
        assert counts["requirement_relation"]["copied"] == 1
        assert counts["coverage_link"]["copied"] == 1
        assert counts["case"]["copied"] == 1
        report = client.get(f"/tm/projects/{target}/copy-runs/{run.id}")
        assert report.status_code == 200
        assert fixture["req1_identifier"] in report.get_data(as_text=True)

    tree = client.get(f"/tm/projects/{target}/requirements")
    assert tree.status_code == 200
    assert b"Copied from CPS-" in tree.data
    assert b"read-only; no live synchronisation" in tree.data


def test_requirement_copy_drops_outside_relation_and_closed_target_is_refused(
        client, app, projects):
    source, target = projects
    fixture = _spec_fixture(app, source)
    with app.app_context():
        project = db.session.get(TMProject, source)
        other_spec = TMRequirementSpecification(
            project_id=source, title="Outside spec", created_by="admin")
        db.session.add(other_spec)
        db.session.flush()
        outside = TMRequirement(
            project_id=source, specification_id=other_spec.id,
            status=TMRequirementStatus.VALID, created_by="admin")
        outside.identifier = project.next_identifier("REQ")
        db.session.add(outside)
        db.session.flush()
        db.session.add(TMRequirementVersion(
            requirement_id=outside.id, version=1, title="Outside requirement",
            description="", author="admin", change_note="created"))
        db.session.add(TMRequirementRelation(
            project_id=source, requirement_id=fixture["req1_id"],
            related_requirement_id=outside.id,
            relation_type=TMRequirementRelationType.RELATED,
            created_by="admin"))
        db.session.commit()
        outside_id = outside.id

    with app.app_context():
        user = User.query.filter_by(username="admin").first()
        source_row = db.session.get(TMProject, source)
        target_row = db.session.get(TMProject, target)
        plan = requirement_copy.build_requirement_copy_plan(
            user, source_row, target_row, [fixture["spec_id"]], [], [],
            _req_options(target_project_id=target))
        assert not plan["errors"]
        dropped = [row for row in plan["relation_items"]
                   if row["outcome"] == "dropped"]
        assert dropped
        assert "outside the copied object set" in dropped[0]["note"]
        run = requirement_copy.execute_requirement_copy(plan)
        assert run.counts()["requirement_relation"]["dropped"] == 1
        assert TMRequirementRelation.query.filter_by(
            project_id=target).count() == 1  # only the in-operation depends_on
        copied_outside = TMRequirement.query.filter_by(
            project_id=target, origin_identifier="CPS-REQ-0003").count()
        assert copied_outside == 0

    closed = _project(app, "CLO", "Closed target", TMProjectStatus.CLOSED)
    options = _req_options(target_project_id=closed)
    response = client.post(
        f"/tm/projects/{source}/copy/requirements",
        data=_payload("preview", options,
                      specification_ids=[fixture["spec_id"]]),
        follow_redirects=True)
    assert "target project must be Active" in response.get_data(as_text=True)
    with app.app_context():
        assert TMRequirement.query.filter_by(project_id=closed).count() == 0


def test_second_requirement_copy_reuses_structure_cases_and_links_without_duplicates(
        client, app, projects):
    source, target = projects
    fixture = _spec_fixture(app, source)
    case = _case(app, source, title="Reuse coverage")
    with app.app_context():
        req = db.session.get(TMRequirement, fixture["req1_id"])
        db.session.add(TMReqCaseLink(
            requirement_id=req.id, case_id=case["id"],
            requirement_version=req.current_version))
        db.session.commit()
    options = _req_options(target_project_id=target,
                           copy_covering_cases="1", status_mode="")
    payload = _payload("preview", options,
                       specification_ids=[fixture["spec_id"]])
    for _round in range(2):
        preview = client.post(
            f"/tm/projects/{source}/copy/requirements", data=payload)
        assert preview.status_code == 200
        confirm = client.post(
            f"/tm/projects/{source}/copy/requirements",
            data=_payload("confirm", options,
                          specification_ids=[fixture["spec_id"]]))
        assert confirm.status_code == 302
    with app.app_context():
        assert TMRequirementSpecification.query.filter_by(project_id=target).count() == 1
        assert TMRequirementGroup.query.filter_by(project_id=target).count() == 1
        assert TMRequirement.query.filter_by(project_id=target).count() == 2
        assert TMTestCase.query.filter_by(project_id=target).count() == 1
        assert TMRequirementRelation.query.filter_by(project_id=target).count() == 1
        target_case = TMTestCase.query.filter_by(project_id=target).one()
        assert TMReqCaseLink.query.filter_by(case_id=target_case.id).count() == 1
        second = TMCopyRun.query.filter_by(status="completed").order_by(
            TMCopyRun.created_at.desc()).first()
        counts = second.counts()
        assert counts["requirement_specification"]["reused"] == 1
        assert counts["requirement_group"]["reused"] == 1
        assert counts["requirement"]["reused"] == 2
        assert counts["case"]["reused"] == 1
        assert counts["requirement_relation"]["reused"] == 1
        assert counts["coverage_link"]["reused"] == 1
        assert counts["requirement"]["copied"] == 0

        user = User.query.filter_by(username="admin").first()
        source_row = db.session.get(TMProject, source)
        target_row = db.session.get(TMProject, target)
        predicted = requirement_copy.build_requirement_copy_plan(
            user, source_row, target_row, [fixture["spec_id"]], [], [],
            options)
        assert not predicted["errors"]
        third = requirement_copy.execute_requirement_copy(predicted)
        assert third.counts() == predicted["counts"]


def test_individual_requirement_at_project_root_uses_or_creates_target_specification(
        client, app, projects):
    source, target = projects
    fixture = _spec_fixture(app, source)
    options = _req_options(target_project_id=target, status_mode="")
    preview = client.post(
        f"/tm/projects/{source}/copy/requirements",
        data=_payload("preview", options,
                      requirement_ids=[fixture["req1_id"]]))
    assert preview.status_code == 200
    confirm = client.post(
        f"/tm/projects/{source}/copy/requirements",
        data=_payload("confirm", options,
                      requirement_ids=[fixture["req1_id"]]))
    assert confirm.status_code == 302
    with app.app_context():
        spec = TMRequirementSpecification.query.filter_by(
            project_id=target).one()
        assert spec.title == "Requirements"
        req = TMRequirement.query.filter_by(project_id=target).one()
        assert req.specification_id == spec.id
        assert req.group_id is None
        assert req.origin_identifier == fixture["req1_identifier"]
        run = TMCopyRun.query.filter_by(status="completed").one()
        assert run.counts()["requirement_specification"]["copied"] == 1
        assert run.counts()["requirement"]["copied"] == 1


def test_exact_title_option_maps_outside_requirement_relation_unambiguously(
        client, app, projects):
    source, target = projects
    fixture = _spec_fixture(app, source)
    with app.app_context():
        source_project = db.session.get(TMProject, source)
        outside_spec = TMRequirementSpecification(
            project_id=source, title="Outside spec", created_by="admin")
        db.session.add(outside_spec)
        db.session.flush()
        outside = TMRequirement(
            project_id=source, specification_id=outside_spec.id,
            status=TMRequirementStatus.VALID, created_by="admin")
        outside.identifier = source_project.next_identifier("REQ")
        db.session.add(outside)
        db.session.flush()
        db.session.add(TMRequirementVersion(
            requirement_id=outside.id, version=1, title="Shared outside title",
            description="", author="admin", change_note="created"))
        db.session.add(TMRequirementRelation(
            project_id=source, requirement_id=fixture["req1_id"],
            related_requirement_id=outside.id,
            relation_type=TMRequirementRelationType.RELATED,
            created_by="admin"))

        target_project = db.session.get(TMProject, target)
        target_spec = TMRequirementSpecification(
            project_id=target, title="Native target spec", created_by="admin")
        db.session.add(target_spec)
        db.session.flush()
        target_req = TMRequirement(
            project_id=target, specification_id=target_spec.id,
            status=TMRequirementStatus.VALID, created_by="admin")
        target_req.identifier = target_project.next_identifier("REQ")
        db.session.add(target_req)
        db.session.flush()
        db.session.add(TMRequirementVersion(
            requirement_id=target_req.id, version=1,
            title="Shared outside title", description="", author="admin",
            change_note="created"))
        db.session.commit()
        target_req_id = target_req.id

        user = User.query.filter_by(username="admin").first()
        plan = requirement_copy.build_requirement_copy_plan(
            user, source_project, target_project, [fixture["spec_id"]], [], [],
            _req_options(target_project_id=target, match_links_by_title="1"))
        assert not plan["errors"]
        assert any(row["outcome"] == "copied"
                   and row["relation_type"] == TMRequirementRelationType.RELATED
                   for row in plan["relation_items"])
        run = requirement_copy.execute_requirement_copy(plan)
        assert run.counts()["requirement_relation"]["copied"] == 2
        copied_req1 = TMRequirement.query.filter_by(
            project_id=target,
            origin_identifier=fixture["req1_identifier"]).one()
        assert TMRequirementRelation.query.filter_by(
            project_id=target, requirement_id=copied_req1.id,
            related_requirement_id=target_req_id,
            relation_type=TMRequirementRelationType.RELATED).count() == 1


def test_requirement_attachments_and_custom_fields_copy_with_dependency_options(
        client, app, projects):
    source, target = projects
    fixture = _spec_fixture(app, source)
    png = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
           b"\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89")
    upload = client.post(
        f"/tm/projects/{source}/attachments/requirement/{fixture['req1_id']}/upload",
        data={"file": (io.BytesIO(png), "evidence.png", "image/png")},
        content_type="multipart/form-data", follow_redirects=True)
    assert upload.status_code == 200
    with app.app_context():
        from testorchestrator.tm.attachment_models import TMAttachment
        attachment = TMAttachment.query.filter_by(
            object_type="requirement", object_id=fixture["req1_id"]).one()
        req = db.session.get(TMRequirement, fixture["req1_id"])
        version = req.version_row()
        version.description = f"![evidence](attachment:{attachment.id})"
        field = TMCustomField(name="req-copy-field", label="Req copy field",
                              type="text", applies_to="requirement")
        db.session.add(field)
        db.session.flush()
        db.session.add(TMCustomFieldProject(
            project_id=source, field_id=field.id))
        db.session.add(TMCustomFieldValue(
            field_id=field.id, object_type="requirement",
            object_id=req.id, value="portable requirement value"))
        db.session.commit()
        old_attachment_id = attachment.id
        field_id = field.id

    options = _req_options(target_project_id=target,
                           enable_custom_fields="1", status_mode="")
    for step in ("preview", "confirm"):
        response = client.post(
            f"/tm/projects/{source}/copy/requirements",
            data=_payload(step, options,
                          requirement_ids=[fixture["req1_id"]]))
        assert response.status_code == (200 if step == "preview" else 302)
    with app.app_context():
        from testorchestrator.tm.attachment_models import TMAttachment
        copied = TMRequirement.query.filter_by(project_id=target).one()
        copied_attachment = TMAttachment.query.filter_by(
            object_type="requirement", object_id=copied.id).one()
        assert copied_attachment.id != old_attachment_id
        assert copied_attachment.storage_path != \
            db.session.get(TMAttachment, old_attachment_id).storage_path
        assert f"attachment:{copied_attachment.id}" in copied.version_row().description
        assert str(old_attachment_id) not in copied.version_row().description
        assert TMCustomFieldProject.query.filter_by(
            project_id=target, field_id=field_id).count() == 1
        assert TMCustomFieldValue.query.filter_by(
            field_id=field_id, object_type="requirement",
            object_id=copied.id, value="portable requirement value").count() == 1
        run = TMCopyRun.query.filter_by(status="completed").one()
        assert run.counts()["attachment"]["copied"] == 1
        assert run.counts()["custom_field_value"]["copied"] == 1


def test_requirement_keywords_and_owner_user_mapping_follow_target_membership(
        client, app, projects):
    source, target = projects
    fixture = _spec_fixture(app, source)
    with app.app_context():
        from testorchestrator.models import Role
        outsider = User(username="copy-owner-out", role=Role.TESTER)
        outsider.set_password("TestPassword-12345")
        member = User(username="copy-owner-in", role=Role.TESTER)
        member.set_password("TestPassword-12345")
        db.session.add_all([outsider, member])
        db.session.flush()
        db.session.add(TMProjectMember(
            project_id=target, user_id=member.id, project_role="tester",
            added_by="admin"))
        req1 = db.session.get(TMRequirement, fixture["req1_id"])
        req2 = db.session.get(TMRequirement, fixture["req2_id"])
        req1.owner = outsider.username
        req2.owner = member.username
        keyword = TMKeyword(project_id=source, name="requirement-smoke",
                            description="portable requirement keyword")
        db.session.add(keyword)
        db.session.commit()
        keyword_id = keyword.id
        outsider_username = outsider.username
        member_username = member.username

    assign = client.post(
        f"/tm/projects/{source}/requirements/{fixture['req1_id']}/keywords",
        data={"keyword_ids": [keyword_id]})
    assert assign.status_code == 302

    options = _req_options(target_project_id=target, status_mode="")
    preview = client.post(
        f"/tm/projects/{source}/copy/requirements",
        data=_payload("preview", options,
                      specification_ids=[fixture["spec_id"]]))
    assert preview.status_code == 200
    assert b"not a member of the target project" in preview.data
    confirm = client.post(
        f"/tm/projects/{source}/copy/requirements",
        data=_payload("confirm", options,
                      specification_ids=[fixture["spec_id"]]))
    assert confirm.status_code == 302

    with app.app_context():
        copied_req1 = TMRequirement.query.filter_by(
            project_id=target,
            origin_identifier=fixture["req1_identifier"]).one()
        copied_req2 = TMRequirement.query.filter_by(
            project_id=target,
            origin_identifier=fixture["req2_identifier"]).one()
        assert copied_req1.owner == "admin"
        assert copied_req2.owner == member_username
        target_keyword = TMKeyword.query.filter_by(
            project_id=target, name="requirement-smoke").one()
        assert target_keyword.description == "portable requirement keyword"
        assert TMRequirementKeyword.query.filter_by(
            keyword_id=target_keyword.id,
            requirement_id=copied_req1.id).count() == 1
        assert TMRequirementKeyword.query.filter_by(
            keyword_id=target_keyword.id,
            requirement_id=copied_req2.id).count() == 0
        run = TMCopyRun.query.filter_by(status="completed").one()
        counts = run.counts()
        assert counts["keyword"]["copied"] == 1
        assert counts["user"]["copied"] == 1
        assert counts["user"]["dropped"] == 1
        user_items = [row for row in run.items if row.object_type == "user"]
        assert any(row.source_identifier == outsider_username
                   and row.outcome == "dropped" for row in user_items)
        assert any(row.source_identifier == member_username
                   and row.outcome == "copied" for row in user_items)


def test_user_without_target_create_rights_cannot_start_cross_project_copy(
        client, app, projects):
    source, target = projects
    made = _case(app, source)
    with app.app_context():
        from testorchestrator.models import Role
        from testorchestrator.tm.models import TMVisibility
        designer = User(username="copy-designer", role=Role.TESTER)
        designer.set_password("TestPassword-12345")
        designer.tm_access = True
        db.session.add(designer)
        db.session.flush()
        db.session.add(TMProjectMember(
            project_id=source, user_id=designer.id,
            project_role="test_designer", added_by="admin"))
        target_row = db.session.get(TMProject, target)
        target_row.visibility = TMVisibility.INTERNAL
        db.session.commit()

    login(client, "copy-designer")
    options = _spec_options(target_project_id=target)
    response = client.post(
        f"/tm/projects/{source}/copy/specification",
        data=_payload("preview", options, case_ids=[made["id"]]))
    assert response.status_code == 403
    with app.app_context():
        assert TMTestCase.query.filter_by(project_id=target).count() == 0
        assert TMCopyRun.query.count() == 0


def test_pull_entry_opens_filterable_source_tree_with_target_preselected(
        client, app, projects):
    source, target = projects
    wanted = _case(app, source, title="Portable login copy",
                   status=TMMainStatus.APPROVED)
    other = _case(app, source, title="Unrelated draft",
                  status=TMMainStatus.DRAFT)
    with app.app_context():
        keyword = TMKeyword(project_id=source, name="browser-filter")
        db.session.add(keyword)
        db.session.flush()
        db.session.add(TMCaseVersionKeyword(
            keyword_id=keyword.id, version_id=wanted["version"]))
        db.session.commit()
        keyword_id = keyword.id

    choose = client.get(f"/tm/projects/{target}/copy/pull/specification")
    assert choose.status_code == 200
    assert b"Copy source" in choose.data
    start = client.post(
        f"/tm/projects/{target}/copy/pull/specification",
        data={"source_project_id": source})
    assert start.status_code == 302
    assert f"/tm/projects/{source}/copy/specification" in start.headers["Location"]
    assert f"target_project_id={target}" in start.headers["Location"]

    base = (f"/tm/projects/{source}/copy/specification"
            f"?target_project_id={target}")
    text_filtered = client.get(base + "&filter_text=login")
    html = text_filtered.get_data(as_text=True)
    assert text_filtered.status_code == 200
    assert wanted["identifier"] in html
    assert other["identifier"] not in html
    assert f'value="{target}"' in html

    keyword_filtered = client.get(base + f"&filter_keyword={keyword_id}")
    html = keyword_filtered.get_data(as_text=True)
    assert wanted["identifier"] in html
    assert other["identifier"] not in html

    status_filtered = client.get(base + "&filter_status=draft")
    html = status_filtered.get_data(as_text=True)
    assert wanted["identifier"] not in html
    assert other["identifier"] in html


def test_requirement_pull_browser_filters_text_keyword_and_status(
        client, app, projects):
    source, target = projects
    fixture = _spec_fixture(app, source)
    with app.app_context():
        req2 = db.session.get(TMRequirement, fixture["req2_id"])
        req2.status = TMRequirementStatus.DRAFT
        keyword = TMKeyword(project_id=source, name="requirement-browser-filter")
        db.session.add(keyword)
        db.session.flush()
        db.session.add(TMRequirementKeyword(
            keyword_id=keyword.id, requirement_id=fixture["req1_id"]))
        db.session.commit()
        keyword_id = keyword.id

    choose = client.get(f"/tm/projects/{target}/copy/pull/requirements")
    assert choose.status_code == 200
    start = client.post(
        f"/tm/projects/{target}/copy/pull/requirements",
        data={"source_project_id": source})
    assert start.status_code == 302
    assert f"/tm/projects/{source}/copy/requirements" in start.headers["Location"]
    assert f"target_project_id={target}" in start.headers["Location"]

    base = (f"/tm/projects/{source}/copy/requirements"
            f"?target_project_id={target}")
    text_filtered = client.get(base + "&filter_text=logs")
    html = text_filtered.get_data(as_text=True)
    assert text_filtered.status_code == 200
    assert fixture["req1_identifier"] in html
    assert fixture["req2_identifier"] not in html
    assert f'value="{target}"' in html

    keyword_filtered = client.get(base + f"&filter_keyword={keyword_id}")
    html = keyword_filtered.get_data(as_text=True)
    assert fixture["req1_identifier"] in html
    assert fixture["req2_identifier"] not in html

    status_filtered = client.get(base + "&filter_status=draft")
    html = status_filtered.get_data(as_text=True)
    assert fixture["req1_identifier"] not in html
    assert fixture["req2_identifier"] in html


def test_requirement_full_version_history_preserves_numbers_notes_and_authors(
        client, app, projects):
    source, target = projects
    fixture = _spec_fixture(app, source)
    options = _req_options(target_project_id=target, version_mode="full",
                           keep_original_author="1", status_mode="")
    for step in ("preview", "confirm"):
        response = client.post(
            f"/tm/projects/{source}/copy/requirements",
            data=_payload(step, options,
                          requirement_ids=[fixture["req1_id"]]))
        assert response.status_code == (200 if step == "preview" else 302)
    with app.app_context():
        copied = TMRequirement.query.filter_by(project_id=target).one()
        assert copied.current_version == 2
        versions = TMRequirementVersion.query.filter_by(
            requirement_id=copied.id).order_by(
            TMRequirementVersion.version).all()
        assert [row.version for row in versions] == [1, 2]
        assert [row.title for row in versions] == [
            "User logs in old", "User logs in"]
        assert [row.change_note for row in versions] == ["created", "revised"]
        assert all(row.author == "author" for row in versions)
        assert copied.origin_version == 2
