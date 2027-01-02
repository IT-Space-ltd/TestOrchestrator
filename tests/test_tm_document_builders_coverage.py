"""Behavioral coverage for generated-document content assembly."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from werkzeug.datastructures import MultiDict

from testorchestrator.extensions import db
from testorchestrator.models import ElectronicSignature, User
from testorchestrator.tm.attachment_models import TMAttachment
from testorchestrator.tm.document_builders import (
    _add_export_row, _append_ungrouped_requirement_sections,
    _attachment_lines, _case_custom_values, _case_requirements,
    _multi_values, _relation_map, _requirement_document_context,
    _spec_case_base_rows, build_report_content,
    build_requirement_specification_content,
    build_test_specification_content)
from testorchestrator.tm.document_exports import labels_for
from testorchestrator.tm.models import (
    TMCaseVersionKeyword, TMCustomField, TMCustomFieldProject,
    TMCustomFieldValue, TMKeyword, TMMainStatus, TMProject, TMReqCaseLink,
    TMRequirement, TMRequirementGroup, TMRequirementRelation,
    TMRequirementRelationType, TMRequirementSpecification,
    TMRequirementSpecificationStatus, TMRequirementSpecificationType,
    TMRequirementStatus, TMRequirementVersion, TMStep, TMSuite, TMTestCase,
    TMTestCaseVersion)


def _project(code, name, custom_fields=True):
    row = TMProject(code=code, name=name, owner="admin", created_by="admin",
                    opt_custom_fields=custom_fields)
    db.session.add(row)
    db.session.flush()
    return row


def _suite(project, name, description="", details="", order=0,
           origin=False):
    row = TMSuite(project_id=project.id, name=name, description=description,
                  details=details, order=order)
    if origin:
        row.origin_project_code = "SRC"
        row.origin_identifier = "suite-root"
        row.origin_version = 2
        row.origin_copied_at = datetime(2026, 12, 31, tzinfo=timezone.utc)
        row.origin_copied_by = "copier"
    db.session.add(row)
    db.session.flush()
    return row


def _case(project, title, suite_id=None, estimated_minutes=None,
          include_version=True, origin=False):
    row = TMTestCase(project_id=project.id, suite_id=suite_id,
                     status=TMMainStatus.APPROVED, owner="author",
                     estimated_minutes=estimated_minutes, created_by="author",
                     current_version=1)
    row.identifier = project.next_identifier("TC")
    if origin:
        row.origin_project_code = "SRC"
        row.origin_identifier = "TC-0007"
        row.origin_version = 4
        row.origin_copied_at = datetime(2026, 12, 30, tzinfo=timezone.utc)
        row.origin_copied_by = "copier"
    db.session.add(row)
    db.session.flush()
    version = None
    if include_version:
        version = TMTestCaseVersion(
            case_id=row.id, version=1, title=title,
            summary="Summary **markdown**", preconditions=" Preconditions ",
            postconditions="Postconditions", author="author",
            change_note="created")
        db.session.add(version)
        db.session.flush()
    return row, version


def _attachment(project, object_type, object_id, filename, size_bytes=12):
    row = TMAttachment(
        project_id=project.id, object_type=object_type, object_id=object_id,
        filename=filename, content_type="text/plain", size_bytes=size_bytes,
        checksum_sha256="0" * 64,
        storage_path=f"{project.id}/{object_type}/{object_id}/{filename}",
        uploaded_by="admin")
    db.session.add(row)
    db.session.flush()
    return row


def _signature(project, object_type, object_id, version):
    signer = User.query.filter_by(username="admin").one()
    action = ("case_approval" if object_type == "case"
              else "requirement_approval")
    row = ElectronicSignature(
        signer_user_id=signer.id, signer_username="admin",
        signer_printed_name="Ada Admin",
        signed_at=datetime(2027, 1, 1, 12, 30, tzinfo=timezone.utc),
        meaning="Approved", action=action,
        object_type=object_type, object_id=object_id,
        object_version=str(version), project_id=project.id,
        object_identifier="documented object", content_hash="a" * 64,
        auth_method="password")
    db.session.add(row)
    db.session.flush()
    return row


def _requirement(project, spec, title, group_id=None, current_version=1,
                 external_ref="", owner="requirements owner"):
    row = TMRequirement(
        project_id=project.id, specification_id=spec.id, group_id=group_id,
        type="functional", status=TMRequirementStatus.VALID, priority="high",
        owner=owner, external_ref=external_ref,
        current_version=current_version, created_by="admin")
    row.identifier = project.next_identifier("REQ")
    db.session.add(row)
    db.session.flush()
    versions = []
    for number in range(1, current_version + 1):
        version = TMRequirementVersion(
            requirement_id=row.id, version=number,
            title=title if number == current_version else f"{title} v{number}",
            description=f"description for {title} v{number}",
            author="author", change_note="created")
        db.session.add(version)
        db.session.flush()
        versions.append(version)
    return row, versions


def test_selection_and_export_row_helpers_preserve_only_meaningful_values():
    multidict = MultiDict([("suite_id", "suite-a"), ("suite_id", ""),
                           ("suite_id", "suite-b")])
    assert _multi_values(multidict, "suite_id") == ["suite-a", "suite-b"]
    assert _multi_values({"suite_id": ["one", "", "two"]},
                         "suite_id") == ["one", "two"]
    assert _multi_values({"suite_id": ("one", "two")}, "suite_id") == [
        "one", "two"]
    assert _multi_values({"suite_id": "single"}, "suite_id") == ["single"]
    assert _multi_values({"suite_id": ""}, "suite_id") == []
    assert _multi_values({"other": "single"}, "suite_id") == []
    assert _multi_values(object(), "suite_id") == []

    rows = []
    case = SimpleNamespace(identifier="PRJ-TC-0001")
    version = SimpleNamespace(title="Documented version")
    _add_export_row(rows, "Suite", case, "Status", "Approved", version)
    assert rows == [["Suite", "PRJ-TC-0001", "Documented version", "Status",
                     "Approved"]]
    for empty in (None, "", []):
        _add_export_row(rows, "Suite", case, "Ignored", empty, version)
    assert len(rows) == 1
    _add_export_row(rows, "Suite", None, "Project", "Native")
    assert rows[-1] == ["Suite", "", "", "Project", "Native"]


def test_case_base_rows_include_duration_and_version_bound_signature_evidence():
    case = SimpleNamespace(
        status=SimpleNamespace(label="Approved"),
        execution_type=SimpleNamespace(label="Manual"),
        importance=SimpleNamespace(label="High"), owner="case owner",
        current_version=3, estimated_minutes=25)
    signature = SimpleNamespace(
        meaning="Approved", signer_printed_name="Ada Admin",
        signer_username="admin",
        signed_at=datetime(2027, 1, 1, 12, 30, tzinfo=timezone.utc),
        content_hash="b" * 64)

    rows = _spec_case_base_rows(case, [signature])

    assert ["Estimated duration", "25 min"] in rows
    signature_rows = [row for row in rows if row[0] == "Electronic signature"]
    assert len(signature_rows) == 1
    assert "Ada Admin" in signature_rows[0][1]
    assert "2027-01-01T12:30:00+00:00" in signature_rows[0][1]
    case.estimated_minutes = None
    rows = _spec_case_base_rows(case, [])
    assert all(row[0] != "Estimated duration" for row in rows)
    assert all(row[0] != "Electronic signature" for row in rows)


def test_attachment_custom_field_and_coverage_query_helpers_handle_real_rows(app):
    with app.app_context():
        project = _project("DQH", "Document query helpers")
        case, _version = _case(project, "Covered case")
        other_case, _other_version = _case(project, "Uncovered case")
        spec = TMRequirementSpecification(
            project_id=project.id, title="Helper specification",
            type=TMRequirementSpecificationType.FUNCTIONAL,
            status=TMRequirementSpecificationStatus.VALID,
            created_by="admin")
        db.session.add(spec)
        db.session.flush()
        requirement, versions = _requirement(
            project, spec, "Pinned coverage requirement", current_version=2)
        db.session.add(TMReqCaseLink(
            requirement_id=requirement.id, case_id=case.id,
            requirement_version=1))
        field = TMCustomField(name="documented_component",
                              label="Documented component", type="text",
                              applies_to="case")
        db.session.add(field)
        db.session.flush()
        db.session.add(TMCustomFieldValue(
            field_id=field.id, object_type="case", object_id=case.id,
            value="document renderer"))
        first = _attachment(project, "case", case.id, "first.txt",
                            size_bytes=1024)
        second = _attachment(project, "case", case.id, "second.txt",
                             size_bytes=2048)
        pruned = _attachment(project, "case", case.id, "pruned.txt")
        pruned.file_state = "pruned"
        db.session.commit()

        attachment_lines = _attachment_lines(
            project.id, "case", [case.id, "", None])
        assert list(attachment_lines) == [case.id]
        assert attachment_lines[case.id] == [
            f"{first.filename} (text/plain, 1.0 KiB)",
            f"{second.filename} (text/plain, 2.0 KiB)"]
        assert "pruned.txt" not in str(attachment_lines)
        assert _attachment_lines(project.id, "case", []) == {}

        assert _case_custom_values([]) == {}
        assert _case_custom_values([case.id]) == {
            case.id: {field.id: "document renderer"}}

        assert _case_requirements([]) == {}
        requirement_lines = _case_requirements([case.id, other_case.id])
        expected = (f"{requirement.identifier} (covered at revision 1, "
                    "current revision 2)")
        assert requirement_lines == {case.id: [expected]}
        assert versions[1].title == "Pinned coverage requirement"


def test_specification_document_composes_options_origin_attachments_and_root_cases(app):
    with app.app_context():
        project = _project("DGS", "Documented specification")
        root = _suite(project, "Regression root", description="Suite summary",
                      details="Suite **details**", order=1, origin=True)
        excluded = _suite(project, "Excluded suite", order=2)
        case, version = _case(project, "Login document case", suite_id=root.id,
                              estimated_minutes=15, origin=True)
        rootless, _missing_version = _case(project, "Rootless native case",
                                           include_version=False)
        excluded_case, _excluded_version = _case(
            project, "Excluded document case", suite_id=excluded.id)
        step = TMStep(version_id=version.id, order=0,
                      action="Open the login page",
                      expected="The login page is shown")
        db.session.add(step)
        db.session.flush()
        keyword = TMKeyword(project_id=project.id, name="documentation")
        db.session.add(keyword)
        db.session.flush()
        db.session.add(TMCaseVersionKeyword(
            version_id=version.id, keyword_id=keyword.id))
        field = TMCustomField(name="document_component", label="Component",
                              type="text", applies_to="case")
        hidden = TMCustomField(name="hidden_document_component",
                               label="Hidden component", type="text",
                               applies_to="case", show_in_spec=False)
        db.session.add_all([field, hidden])
        db.session.flush()
        db.session.add_all([
            TMCustomFieldProject(field_id=field.id, project_id=project.id),
            TMCustomFieldProject(field_id=hidden.id, project_id=project.id),
            TMCustomFieldValue(field_id=field.id, object_type="case",
                               object_id=case.id, value="documents"),
            TMCustomFieldValue(field_id=hidden.id, object_type="case",
                               object_id=case.id, value="hidden value"),
        ])
        _attachment(project, "suite", root.id, "suite-notes.txt")
        _attachment(project, "case", case.id, "case-notes.txt")
        _attachment(project, "step", step.id, "step-evidence.txt")
        _signature(project, "case", case.id, case.current_version)
        db.session.commit()

        options = {"summary": True, "preconditions": True, "steps": True,
                   "expected_results": True, "postconditions": True,
                   "keywords": True, "requirements": True,
                   "custom_fields": True, "attachments": True,
                   "origin": True, "toc": True, "language": "en"}
        selected = build_test_specification_content(
            project, selection={"suite_ids": [root.id]}, options=options)
        selected_headings = [section["heading"]
                             for section in selected["sections"]]
        assert "Regression root" in selected_headings
        assert f"{case.identifier} — Login document case" in selected_headings
        assert "Cases without suite" not in selected_headings
        assert all(excluded_case.identifier not in heading
                   for heading in selected_headings)

        suite_section = next(section for section in selected["sections"]
                             if section["heading"] == "Regression root")
        suite_text = "\n".join(suite_section["paragraphs"])
        assert "Suite summary" in suite_text
        assert "Suite **details**" in suite_text
        assert "suite-notes.txt" in suite_text
        assert "Copied from SRC-suite-root, version 2" in suite_text

        case_section = next(
            section for section in selected["sections"]
            if section["heading"] == f"{case.identifier} — Login document case")
        case_text = "\n".join(case_section["paragraphs"])
        assert "Summary **markdown**" in case_text
        assert "Open the login page" in case_text
        assert "The login page is shown" in case_text
        assert "documentation" in case_text
        assert "case-notes.txt" in case_text
        assert "step-evidence.txt" in case_text
        assert "Copied from SRC-TC-0007, version 4" in case_text
        assert "hidden value" not in case_text
        attribute_rows = case_section["tables"][0]["rows"]
        assert ["Estimated duration", "15 min"] in attribute_rows
        signature_rows = [row for row in attribute_rows
                          if row[0] == "Electronic signature"]
        assert len(signature_rows) == 1
        assert "Ada Admin" in signature_rows[0][1]
        assert case_section["tables"][1]["rows"] == [["Component", "documents"]]
        row_values = [tuple(row) for row in selected["export_table"]["rows"]]
        assert (root.name, case.identifier, "Login document case",
                "Attachments", "case-notes.txt (text/plain, 12 B)") in row_values
        assert selected["estimated_rows"] == len(
            selected["export_table"]["rows"])

        whole_project = build_test_specification_content(project, options=options)
        whole_headings = [section["heading"]
                          for section in whole_project["sections"]]
        assert "Cases without suite" in whole_headings
        assert f"{rootless.identifier} — —" in whole_headings
        assert f"{excluded_case.identifier} — Excluded document case" in whole_headings
        with pytest.raises(ValueError, match="selected suite does not exist"):
            build_test_specification_content(
                project, selection={"suite_ids": ["missing-suite"]},
                options=options)


def test_requirement_document_composes_tree_ungrouped_traceability_relations_and_signatures(app):
    with app.app_context():
        project = _project("DRQ", "Documented requirements")
        spec = TMRequirementSpecification(
            project_id=project.id, title="Product requirements",
            scope="Scope **markdown**",
            acceptance_criteria="Acceptance **criteria**",
            type=TMRequirementSpecificationType.FUNCTIONAL,
            status=TMRequirementSpecificationStatus.VALID,
            created_by="admin")
        db.session.add(spec)
        db.session.flush()
        group = TMRequirementGroup(project_id=project.id,
                                   specification_id=spec.id,
                                   name="Authentication", order=1)
        db.session.add(group)
        db.session.flush()
        dependent, _dependent_versions = _requirement(
            project, spec, "User logs in", group_id=group.id,
            current_version=2, external_ref="JIRA-123")
        dependency, _dependency_versions = _requirement(
            project, spec, "Password policy", group_id=group.id)
        ungrouped, _ungrouped_versions = _requirement(
            project, spec, "Audit retention")
        case, _case_version = _case(project, "Login coverage case")
        db.session.add(TMReqCaseLink(
            requirement_id=dependent.id, case_id=case.id,
            requirement_version=1))
        db.session.add(TMRequirementRelation(
            project_id=project.id, requirement_id=dependent.id,
            related_requirement_id=dependency.id,
            relation_type=TMRequirementRelationType.DEPENDS_ON,
            created_by="admin"))
        _signature(project, "requirement", dependent.id,
                   dependent.current_version)
        db.session.commit()

        content = build_requirement_specification_content(project, spec)

        headings = [section["heading"] for section in content["sections"]]
        assert "Scope" in headings
        assert "Acceptance criteria" in headings
        assert "Authentication" in headings
        assert "Ungrouped requirements" in headings
        assert f"{dependent.identifier} — User logs in" in headings
        assert f"{ungrouped.identifier} — Audit retention" in headings
        requirement_section = next(
            section for section in content["sections"]
            if section["heading"] == f"{dependent.identifier} — User logs in")
        rows = requirement_section["tables"][0]["rows"]
        assert ["External reference", "JIRA-123"] in rows
        covering_rows = [row for row in rows if row[0] == "Covering cases"]
        assert len(covering_rows) == 1
        assert case.identifier in covering_rows[0][1]
        assert "covered at revision 1, current revision 2" in covering_rows[0][1]
        relation_rows = [row for row in rows if row[0] == "Relations"]
        assert len(relation_rows) == 1
        assert f"depends on {dependency.identifier}" in relation_rows[0][1]
        signature_rows = [row for row in rows
                          if row[0] == "Electronic signature"]
        assert len(signature_rows) == 1
        assert "Ada Admin" in signature_rows[0][1]
        dependency_section = next(
            section for section in content["sections"]
            if section["heading"] == f"{dependency.identifier} — Password policy")
        dependency_rows = dependency_section["tables"][0]["rows"]
        inverse_rows = [row for row in dependency_rows if row[0] == "Relations"]
        assert len(inverse_rows) == 1
        assert f"depended on by {dependent.identifier}" in inverse_rows[0][1]
        assert any(section["paragraphs"] == ["description for Audit retention v1"]
                   for section in content["sections"]
                   if section["heading"] == f"{ungrouped.identifier} — Audit retention")
        export_values = [tuple(row) for row in content["export_table"]["rows"]]
        assert ("Authentication", dependent.identifier, "User logs in",
                "External reference", "JIRA-123") in export_values
        assert content["estimated_rows"] == len(
            content["export_table"]["rows"])

        empty_content = {"sections": []}
        export_rows = []
        _append_ungrouped_requirement_sections(
            empty_content, {}, labels_for("en"), [], export_rows)
        assert empty_content == {"sections": []}
        assert export_rows == []
        assert _requirement_document_context([]) == {
            "versions": {}, "links": {}, "relations": {}, "signatures": {}}
        assert _relation_map([]) == {}


def test_report_content_preserves_filters_tables_and_safe_metadata_shape():
    project = SimpleNamespace(code="RPT", name="Report project")
    plan = SimpleNamespace(identifier="RPT-PLAN-0001", name="Regression")
    args = MultiDict([
        ("report", "case_overview"), ("format", "csv"),
        ("csrf_token", "secret"), ("action", "export"),
        ("keyword", "  documentation  "), ("empty", "   "),
        ("long", "x" * 520),
    ])
    data = {"headers": ["identifier", "result"],
            "rows": [["RPT-TC-0001", "Passed"]],
            "result_definition": "latest result per case"}

    content = build_report_content(
        project, plan, "case_overview", "Test case overview", data, args)

    assert content["filename_stem"] == "RPT-PLAN-0001-case_overview"
    assert content["export_table"] == {
        "headers": ["identifier", "result"],
        "rows": [["RPT-TC-0001", "Passed"]]}
    metadata = dict(content["metadata"])
    assert metadata["Rows"] == "1"
    assert metadata["Counting rule"] == "latest result per case"
    assert "documentation" in metadata["Filters"]
    assert "x" * 512 in metadata["Filters"]
    assert "x" * 513 not in metadata["Filters"]
    assert "secret" not in metadata["Filters"]
    assert "case_overview" not in metadata["Filters"]
    assert "empty" not in metadata["Filters"]

    unfiltered = build_report_content(
        project, plan, "empty", "Empty report", {}, object())
    assert dict(unfiltered["metadata"])["Filters"] == "none"
    assert dict(unfiltered["metadata"])["Rows"] == "0"
    assert unfiltered["sections"][0]["tables"] == [
        {"headers": [], "rows": []}]
    assert unfiltered["estimated_rows"] == 0
