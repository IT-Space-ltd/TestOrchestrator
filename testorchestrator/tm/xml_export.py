"""Canonical TM XML exchange export builders (Delta2 XCH-01/05/08)."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from pathlib import PurePosixPath

from lxml import etree

from ..extensions import db
from ..models import User
from .assign_models import TMAssignment
from .attachment_models import TMAttachment, open_stored_file
from .exec_models import TMExecution
from .keyword_svc import keyword_names_of_version
from .models import (TMBuild, TMCustomField,
                     TMCustomFieldProject, TMCustomFieldValue, TMInventoryItem,
                     TMKeyword, TMMilestone, TMPlan, TMPlatform,
                     TMReqCaseLink, TMRequirement, TMRequirementGroup,
                     TMRequirementKeyword, TMRequirementRelation,
                     TMRequirementSpecification, TMRequirementVersion, TMSuite, TMTestCase,
                     TMTestCaseRelation, TMTestCaseVersion)
from .repo_models import TMCaseScriptLink
from .xml_format import (FORMAT_KINDS, FORMAT_PLANS, FORMAT_PROJECT,
                         FORMAT_REQUIREMENTS, FORMAT_RESULTS,
                         FORMAT_SPECIFICATION, MAX_ARCHIVE_BYTES,
                         MAX_ARCHIVE_TOTAL_BYTES, MAX_XML_BYTES, ROOTS,
                         XMLExchangeError, XML_FORMAT_VERSION,
                         build_exchange_archive, serialize_xml,
                         validate_schema)

ATTACHMENT_EMBEDDED = "embedded"
ATTACHMENT_ARCHIVE = "archive"
ATTACHMENT_NONE = "none"
ATTR_CREATED_AT = "created-at"
ATTACHMENT_MODES = (ATTACHMENT_EMBEDDED, ATTACHMENT_ARCHIVE, ATTACHMENT_NONE)
REFERENCE_SECTIONS = ("keywords", "platforms", "inventory", "custom_fields")
EXPORT_SECTIONS = {
    FORMAT_PROJECT: ("keywords", "platforms", "inventory", "custom_fields",
                     "specification", "requirements", "plans", "results"),
    FORMAT_SPECIFICATION: ("keywords", "custom_fields", "specification"),
    FORMAT_REQUIREMENTS: ("keywords", "custom_fields", "requirements"),
    FORMAT_PLANS: ("platforms", "custom_fields", "plans"),
    FORMAT_RESULTS: ("inventory", "results"),
}


def _iso(value):
    return value.isoformat() if value is not None else ""


def _sub(parent, tag, text="", **attrs):
    element = etree.SubElement(parent, tag)
    for key, value in attrs.items():
        if value is not None and value != "":
            element.set(key.replace("_", "-"), str(value))
    if text not in (None, ""):
        element.text = str(text)
    return element


def _bool(value):
    return "true" if value else "false"


def _safe_archive_name(attachment):
    filename = PurePosixPath(attachment.filename or "attachment").name
    filename = "".join(ch if ch.isalnum() or ch in ".-_" else "_"
                       for ch in filename)[:180] or "attachment"
    return f"attachments/{attachment.id}-{filename}"


def _attachment_bytes(attachment):
    try:
        stream = open_stored_file(attachment)
        try:
            return stream.read()
        finally:
            close = getattr(stream, "close", None)
            if close is not None:
                close()
    except Exception as exc:
        raise XMLExchangeError(
            f"attachment {attachment.filename} cannot be read for export: {exc}") from exc


def _attachment_export_attrs(row, mode):
    return {
        "filename": row.filename,
        "content-type": row.content_type,
        "size": row.size_bytes,
        "checksum-sha256": row.checksum_sha256,
        "description": row.description,
        "uploaded-by": row.uploaded_by,
        ATTR_CREATED_AT: _iso(row.created_at),
        "storage": mode,
    }


def _check_attachment_total(archive_total):
    if archive_total > MAX_ARCHIVE_TOTAL_BYTES:
        raise XMLExchangeError(
            "attachments exceed the supported archive uncompressed size limit")


def _append_export_attachment(container, row, data, mode, archive_files):
    attrs = _attachment_export_attrs(row, mode)
    attrs["key"] = row.id
    if mode == ATTACHMENT_ARCHIVE:
        href = _safe_archive_name(row)
        attrs["href"] = href
        archive_files.append((href, data))
    item = etree.SubElement(container, "attachment")
    for key, value in attrs.items():
        if value not in (None, ""):
            item.set(key, str(value))
    if mode == ATTACHMENT_EMBEDDED:
        etree.SubElement(item, "data").text = base64.b64encode(data).decode("ascii")


def _stored_attachments(object_type, object_id):
    rows = TMAttachment.query.filter_by(
        object_type=object_type, object_id=object_id).order_by(
        TMAttachment.created_at, TMAttachment.id).all()
    return [row for row in rows if row.file_state == "stored"]


def _add_attachments(parent, object_type, object_id, mode, archive_files,
                     archive_total):
    rows = _stored_attachments(object_type, object_id)
    if not rows or mode == ATTACHMENT_NONE:
        return archive_total
    container = etree.SubElement(parent, "attachments")
    for row in rows:
        data = _attachment_bytes(row)
        archive_total += len(data)
        _check_attachment_total(archive_total)
        _append_export_attachment(container, row, data, mode, archive_files)
    return archive_total


def _enabled_custom_fields(project):
    rows = []
    links = TMCustomFieldProject.query.filter_by(project_id=project.id).all()
    for link in links:
        field = db.session.get(TMCustomField, link.field_id)
        if field is not None:
            rows.append(field)
    rows.sort(key=lambda row: (row.position, row.name))
    return rows


def _add_keywords(root, project):
    rows = TMKeyword.query.filter_by(project_id=project.id).order_by(
        TMKeyword.name).all()
    if not rows:
        return
    container = etree.SubElement(root, "keywords")
    for row in rows:
        _sub(container, "keyword", name=row.name, description=row.description)


def _add_platforms(root, project):
    rows = TMPlatform.query.filter_by(project_id=project.id).order_by(
        TMPlatform.name).all()
    if not rows:
        return
    container = etree.SubElement(root, "platforms")
    for row in rows:
        _sub(container, "platform", name=row.name,
             description=row.description, active=_bool(row.active))


def _add_inventory(root, project):
    rows = TMInventoryItem.query.filter_by(project_id=project.id).order_by(
        TMInventoryItem.name).all()
    if not rows:
        return
    container = etree.SubElement(root, "inventory-items")
    for row in rows:
        owner = row.owner.username if row.owner is not None else ""
        _sub(container, "item", name=row.name, address=row.address,
             purpose=row.purpose, hardware=row.hardware, notes=row.notes,
             owner=owner, active=_bool(row.active))


def _add_custom_field_definitions(root, project):
    rows = _enabled_custom_fields(project)
    if not rows:
        return
    container = etree.SubElement(root, "custom-field-definitions")
    for row in rows:
        _sub(container, "field", name=row.name, label=row.label,
             type=row.type, applies_to=row.applies_to,
             required=_bool(row.required), position=row.position,
             default=row.default_value, options=row.options,
             retired=_bool(row.retired),
             validation_pattern=row.validation_pattern,
             min_length=row.min_length, max_length=row.max_length,
             min_value=row.min_value, max_value=row.max_value,
             show_in_spec=_bool(row.show_in_spec),
             show_in_execution=_bool(row.show_in_execution),
             editable_in_execution=_bool(row.editable_in_execution))


def _add_custom_values(parent, object_type, object_id):
    values = TMCustomFieldValue.query.filter_by(
        object_type=object_type, object_id=object_id).all()
    if not values:
        return
    container = etree.SubElement(parent, "custom-fields")
    for value in sorted(values, key=lambda row: row.field_id):
        field = db.session.get(TMCustomField, value.field_id)
        if field is not None:
            _sub(container, "custom-field", value.value, field=field.name)


def _suites_in_tree_order(project):
    suites = TMSuite.query.filter_by(project_id=project.id).all()
    children = {}
    for suite in suites:
        children.setdefault(suite.parent_id, []).append(suite)
    for rows in children.values():
        rows.sort(key=lambda row: (row.order, row.name, row.id))
    ordered = []

    def walk(parent_id):
        for suite in children.get(parent_id, []):
            ordered.append(suite)
            walk(suite.id)

    walk(None)
    emitted = {row.id for row in ordered}
    for suite in sorted(suites, key=lambda row: (row.order, row.name, row.id)):
        if suite.id not in emitted:
            ordered.append(suite)
    return ordered


def _add_suite(parent, suite, mode, archive_files, archive_total):
    element = etree.SubElement(parent, "suite")
    element.set("key", suite.id)
    if suite.parent_id:
        element.set("parent-key", suite.parent_id)
    element.set("name", suite.name)
    element.set("order", str(suite.order or 0))
    _sub(element, "description", suite.description)
    _sub(element, "details", suite.details)
    _add_custom_values(element, "suite", suite.id)
    return _add_attachments(element, "suite", suite.id, mode,
                            archive_files, archive_total)


def _add_signatures(parent, object_type, object_id, object_version=None):
    """Append export-only immutable signature evidence.

    XML import intentionally does not consume these elements: a signature can
    never be copied onto a copied object. They exist so every exchange export
    of a signed record carries the signer, UTC time, meaning and binding hash
    required for human/audit review.
    """
    from .signatures import signatures_for_object
    rows = signatures_for_object(object_type, object_id, object_version)
    if not rows:
        return
    container = etree.SubElement(parent, "signatures")
    for row in rows:
        attrs = {
            "meaning": row.meaning, "action": row.action,
            "signer-user-id": row.signer_user_id,
            "signer-username": row.signer_username,
            "signer-printed-name": row.signer_printed_name,
            "signed-at": _iso(row.signed_at),
            "object-version": row.object_version,
            "content-hash": row.content_hash,
            "auth-method": row.auth_method,
            "comment": row.comment,
        }
        _sub(container, "signature", **attrs)


def _add_step(parent, step, mode, archive_files, archive_total):
    element = etree.SubElement(parent, "step")
    element.set("order", str(step.order or 0))
    _sub(element, "action", step.action)
    _sub(element, "expected", step.expected)
    return _add_attachments(element, "step", step.id, mode,
                            archive_files, archive_total)


def _add_script_links(parent, version):
    rows = TMCaseScriptLink.query.filter_by(version_id=version.id).order_by(
        TMCaseScriptLink.created_at, TMCaseScriptLink.id).all()
    if not rows:
        return
    container = etree.SubElement(parent, "script-links")
    for row in rows:
        attrs = {"connection": row.connection.name if row.connection else "",
                 "path": row.path, "ref_type": row.ref_type,
                 "ref_value": row.ref_value,
                 "automation_item": row.discovered_item_id}
        _sub(container, "script-link", **attrs)


def _add_case_version(parent, version, mode, archive_files, archive_total):
    element = etree.SubElement(parent, "version")
    element.set("number", str(version.version))
    element.set("execution-type", version.execution_type.value)
    element.set("importance", version.importance.value)
    if version.author:
        element.set("author", version.author)
    if version.change_note:
        element.set("change-note", version.change_note)
    if version.created_at:
        element.set(ATTR_CREATED_AT, _iso(version.created_at))
    _sub(element, "title", version.title)
    _sub(element, "summary", version.summary)
    _sub(element, "preconditions", version.preconditions)
    _sub(element, "postconditions", version.postconditions)
    steps_element = etree.SubElement(element, "steps")
    for step in version.steps:
        archive_total = _add_step(steps_element, step, mode,
                                  archive_files, archive_total)
    names = keyword_names_of_version(version)
    if names:
        keywords = etree.SubElement(element, "keywords")
        for name in names:
            _sub(keywords, "keyword-ref", name=name)
    _add_script_links(element, version)
    _add_signatures(element, "case", version.case_id, str(version.version))
    return archive_total


def _add_case(parent, case, mode, archive_files, archive_total):
    element = etree.SubElement(parent, "case")
    element.set("identifier", case.identifier)
    if case.suite_id:
        element.set("suite-key", case.suite_id)
    element.set("status", case.status.value)
    element.set("execution-type", case.execution_type.value)
    element.set("importance", case.importance.value)
    for key, value in (("owner", case.owner),
                       ("estimated-minutes", case.estimated_minutes),
                       ("order", case.order), ("current-version", case.current_version),
                       ("not-automatable", _bool(case.not_automatable)),
                       ("not-automatable-reason", case.not_automatable_reason),
                       ("created-by", case.created_by),
                       (ATTR_CREATED_AT, _iso(case.created_at))):
        if value not in (None, ""):
            element.set(key, str(value))
    for version in sorted(case.versions, key=lambda row: row.version):
        archive_total = _add_case_version(
            element, version, mode, archive_files, archive_total)
    _add_custom_values(element, "case", case.id)
    return _add_attachments(element, "case", case.id, mode,
                            archive_files, archive_total)


def _add_case_relations(parent, project):
    rows = TMTestCaseRelation.query.filter_by(project_id=project.id).order_by(
        TMTestCaseRelation.created_at, TMTestCaseRelation.id).all()
    if not rows:
        return
    container = etree.SubElement(parent, "case-relations")
    for row in rows:
        if row.case is not None and row.related_case is not None:
            _sub(container, "relation", type=row.relation_type.value,
                 source=row.case.identifier,
                 target=row.related_case.identifier)


def _add_requirement_links(parent, project):
    rows = TMReqCaseLink.query.join(
        TMRequirement, TMReqCaseLink.requirement_id == TMRequirement.id).filter(
        TMRequirement.project_id == project.id).all()
    if not rows:
        return
    container = etree.SubElement(parent, "requirement-links")
    for row in rows:
        req = db.session.get(TMRequirement, row.requirement_id)
        case = db.session.get(TMTestCase, row.case_id)
        if req is not None and case is not None:
            _sub(container, "link", requirement=req.identifier,
                 case=case.identifier,
                 requirement_version=row.requirement_version)


def _add_specification(root, project, mode, archive_files, archive_total):
    container = etree.SubElement(root, "specification")
    for suite in _suites_in_tree_order(project):
        archive_total = _add_suite(container, suite, mode,
                                   archive_files, archive_total)
    cases = TMTestCase.query.filter_by(project_id=project.id).order_by(
        TMTestCase.identifier).all()
    for case in cases:
        archive_total = _add_case(container, case, mode,
                                  archive_files, archive_total)
    _add_case_relations(container, project)
    _add_requirement_links(container, project)
    return archive_total


def _req_keywords(parent, requirement):
    rows = TMRequirementKeyword.query.filter_by(
        requirement_id=requirement.id).all()
    if not rows:
        return
    container = etree.SubElement(parent, "keywords")
    for link in rows:
        keyword = db.session.get(TMKeyword, link.keyword_id)
        if keyword is not None:
            _sub(container, "keyword-ref", name=keyword.name)


def _add_requirement(parent, requirement, mode, archive_files, archive_total):
    element = etree.SubElement(parent, "requirement")
    element.set("identifier", requirement.identifier)
    if requirement.group_id:
        element.set("group-key", requirement.group_id)
    element.set("type", requirement.type.value)
    element.set("status", requirement.status.value)
    for key, value in (("priority", requirement.priority),
                       ("owner", requirement.owner),
                       ("external-ref", requirement.external_ref),
                       ("current-version", requirement.current_version),
                       ("order", requirement.order)):
        if value not in (None, ""):
            element.set(key, str(value))
    versions = TMRequirementVersion.query.filter_by(
        requirement_id=requirement.id).order_by(TMRequirementVersion.version).all()
    for version in versions:
        ver = etree.SubElement(element, "version")
        ver.set("number", str(version.version))
        if version.author:
            ver.set("author", version.author)
        if version.change_note:
            ver.set("change-note", version.change_note)
        if version.created_at:
            ver.set(ATTR_CREATED_AT, _iso(version.created_at))
        _sub(ver, "title", version.title)
        _sub(ver, "description", version.description)
        _add_signatures(ver, "requirement", requirement.id,
                        str(version.version))
    _req_keywords(element, requirement)
    _add_custom_values(element, "requirement", requirement.id)
    return _add_attachments(element, "requirement", requirement.id, mode,
                            archive_files, archive_total)


def _groups_in_tree_order(specification):
    groups = TMRequirementGroup.query.filter_by(
        specification_id=specification.id).all()
    children = {}
    for group in groups:
        children.setdefault(group.parent_id, []).append(group)
    for rows in children.values():
        rows.sort(key=lambda row: (row.order, row.name, row.id))
    ordered = []

    def walk(parent_id):
        for group in children.get(parent_id, []):
            ordered.append(group)
            walk(group.id)

    walk(None)
    emitted = {row.id for row in ordered}
    for group in sorted(groups, key=lambda row: (row.order, row.name, row.id)):
        if group.id not in emitted:
            ordered.append(group)
    return ordered


def _add_specification_groups(element, specification):
    for group in _groups_in_tree_order(specification):
        attrs = {"key": group.id, "parent_key": group.parent_id,
                 "name": group.name, "order": group.order}
        _sub(element, "group", **attrs)


def _requirement_export_relations(project, requirements):
    requirement_ids = {row.id for row in requirements}
    return [row for row in TMRequirementRelation.query.filter_by(
        project_id=project.id).all()
        if row.requirement_id in requirement_ids]


def _add_requirement_relations(element, project, requirements):
    relations = _requirement_export_relations(project, requirements)
    if not relations:
        return
    container = etree.SubElement(element, "requirement-relations")
    emitted = set()
    for row in relations:
        if row.id in emitted or row.requirement is None \
                or row.related_requirement is None:
            continue
        emitted.add(row.id)
        _sub(container, "relation", type=row.relation_type.value,
             source=row.requirement.identifier,
             target=row.related_requirement.identifier)


def _add_requirement_specification(parent, specification, project, mode,
                                   archive_files, archive_total):
    element = etree.SubElement(parent, "specification")
    element.set("key", specification.id)
    element.set("title", specification.title)
    element.set("type", specification.type.value)
    element.set("status", specification.status.value)
    element.set("order", str(specification.order or 0))
    _sub(element, "scope", specification.scope)
    _sub(element, "acceptance-criteria", specification.acceptance_criteria)
    archive_total = _add_attachments(
        element, "requirement_specification", specification.id, mode,
        archive_files, archive_total)
    _add_specification_groups(element, specification)
    requirements = TMRequirement.query.filter_by(
        specification_id=specification.id).order_by(
        TMRequirement.identifier).all()
    for requirement in requirements:
        archive_total = _add_requirement(
            element, requirement, mode, archive_files, archive_total)
    _add_requirement_relations(element, project, requirements)
    return archive_total

def _add_requirements(root, project, mode, archive_files, archive_total):
    container = etree.SubElement(root, "requirement-specifications")
    rows = TMRequirementSpecification.query.filter_by(
        project_id=project.id).order_by(
        TMRequirementSpecification.order, TMRequirementSpecification.title).all()
    for specification in rows:
        archive_total = _add_requirement_specification(
            container, specification, project, mode, archive_files,
            archive_total)
    return archive_total


def _add_plan_entries(parent, plan):
    if not plan.entries:
        return
    container = etree.SubElement(parent, "entries")
    for entry in plan.entries:
        case = db.session.get(TMTestCase, entry.case_id)
        version = db.session.get(TMTestCaseVersion, entry.pinned_version_id)
        if case is None or version is None:
            continue
        _sub(container, "entry", case=case.identifier,
             pinned_version=version.version, position=entry.position,
             urgency=entry.urgency, detached=_bool(entry.detached))


def _add_plan_builds(parent, plan, mode, archive_files, archive_total):
    if not plan.builds:
        return archive_total
    container = etree.SubElement(parent, "builds")
    for build in sorted(plan.builds, key=lambda row: (row.created_at, row.name)):
        element = etree.SubElement(container, "build")
        element.set("name", build.name)
        element.set("state", build.state.value)
        for key, value in (("release-date", build.release_date),
                           ("product-version", build.product_version),
                           ("carry-forward", _bool(build.carry_forward)),
                           ("active", _bool(build.active))):
            if value not in (None, ""):
                element.set(key, str(value))
        _sub(element, "description", build.description)
        _add_signatures(element, "build", build.id)
        _add_custom_values(element, "build", build.id)
        archive_total = _add_attachments(
            element, "build", build.id, mode, archive_files, archive_total)
    return archive_total


def _assignment_objects(entries, row):
    entry = entries.get(row.entry_id)
    if entry is None:
        return None
    case = db.session.get(TMTestCase, entry.case_id)
    build = db.session.get(TMBuild, row.build_id)
    platform = db.session.get(TMPlatform, row.platform_id) if row.platform_id else None
    user = db.session.get(User, row.user_id)
    if case is None or build is None or user is None:
        return None
    return case, build, platform, user


def _assignment_attrs(case, build, platform, user, row):
    return {"case": case.identifier, "build": build.name,
            "platform": platform.name if platform else "",
            "user": user.username, "due_date": row.due_date,
            "assigned_by": row.assigned_by}


def _add_plan_assignments(parent, plan):
    entries = {entry.id: entry for entry in plan.entries}
    if not entries:
        return
    rows = TMAssignment.query.filter(TMAssignment.entry_id.in_(entries)).all()
    if not rows:
        return
    container = etree.SubElement(parent, "assignments")
    for row in rows:
        objects = _assignment_objects(entries, row)
        if objects is None:
            continue
        case, build, platform, user = objects
        _sub(container, "assignment",
             **_assignment_attrs(case, build, platform, user, row))

def _add_plan_milestones(parent, plan):
    rows = TMMilestone.query.filter_by(plan_id=plan.id).order_by(
        TMMilestone.position, TMMilestone.name).all()
    if not rows:
        return
    container = etree.SubElement(parent, "milestones")
    for row in rows:
        element = etree.SubElement(container, "milestone")
        element.set("name", row.name)
        for key, value in (("target-date", row.target_date),
                           ("goal-basis", row.goal_basis),
                           ("goal-overall", row.goal_overall),
                           ("goal-high", row.goal_high),
                           ("goal-medium", row.goal_medium),
                           ("goal-low", row.goal_low),
                           ("position", row.position)):
            if value not in (None, ""):
                element.set(key, str(value))
        _sub(element, "description", row.description)


def _add_plan(parent, plan, mode, archive_files, archive_total):
    element = etree.SubElement(parent, "plan")
    element.set("identifier", plan.identifier)
    element.set("name", plan.name)
    element.set("status", plan.status.value)
    for key, value in (("planned-start", plan.planned_start),
                       ("planned-end", plan.planned_end),
                       ("owner", plan.owner),
                       ("auto-adopt", _bool(plan.auto_adopt_newer_versions)),
                       ("created-by", plan.created_by),
                       (ATTR_CREATED_AT, _iso(plan.created_at))):
        if value not in (None, ""):
            element.set(key, str(value))
    _sub(element, "description", plan.description)
    _add_signatures(element, "plan", plan.id)
    if plan.platforms:
        platforms = etree.SubElement(element, "platforms")
        for platform in sorted(plan.platforms, key=lambda row: row.name):
            _sub(platforms, "platform-ref", name=platform.name)
    _add_plan_entries(element, plan)
    archive_total = _add_plan_builds(element, plan, mode,
                                     archive_files, archive_total)
    _add_plan_assignments(element, plan)
    _add_plan_milestones(element, plan)
    _add_custom_values(element, "plan", plan.id)
    return _add_attachments(element, "plan", plan.id, mode,
                            archive_files, archive_total)


def _add_plans(root, project, mode, archive_files, archive_total):
    container = etree.SubElement(root, "plans")
    rows = TMPlan.query.filter_by(project_id=project.id).order_by(
        TMPlan.identifier).all()
    for plan in rows:
        archive_total = _add_plan(container, plan, mode,
                                  archive_files, archive_total)
    return archive_total


def _add_execution_steps(parent, execution, mode, archive_files, archive_total):
    if not execution.step_results:
        return archive_total
    container = etree.SubElement(parent, "steps")
    for step in execution.step_results:
        element = etree.SubElement(container, "step")
        element.set("position", str(step.position))
        if step.status is not None:
            element.set("status", step.status.value)
        _sub(element, "actual", step.actual)
        archive_total = _add_attachments(
            element, "execution_step", step.id, mode,
            archive_files, archive_total)
    return archive_total


def _add_result(parent, execution, mode, archive_files, archive_total):
    plan = db.session.get(TMPlan, execution.plan_id)
    case = db.session.get(TMTestCase, execution.case_id)
    build = db.session.get(TMBuild, execution.build_id)
    platform = db.session.get(TMPlatform, execution.platform_id) \
        if execution.platform_id else None
    version = db.session.get(TMTestCaseVersion, execution.case_version_id)
    if plan is None or case is None or build is None:
        return archive_total
    element = etree.SubElement(parent, "result")
    element.set("case", case.identifier)
    element.set("plan", plan.name)
    element.set("build", build.name)
    if platform is not None:
        element.set("platform", platform.name)
    if version is not None:
        element.set("case-version", str(version.version))
    element.set("status", execution.status.value)
    element.set("origin", execution.origin.value)
    element.set("executor", execution.executor)
    element.set("executed-at", _iso(execution.executed_at))
    if execution.duration_seconds is not None:
        element.set("duration-seconds", str(execution.duration_seconds))
    if execution.corrections:
        element.set("corrections", str(execution.corrections))
    if execution.inventory_item is not None:
        element.set("inventory-item", execution.inventory_item.name)
    _sub(element, "notes", execution.notes)
    archive_total = _add_execution_steps(
        element, execution, mode, archive_files, archive_total)
    _add_signatures(element, "execution", execution.id)
    _add_custom_values(element, "execution", execution.id)
    return _add_attachments(element, "execution", execution.id, mode,
                            archive_files, archive_total)


def _add_results(root, project, mode, archive_files, archive_total):
    container = etree.SubElement(root, "execution-results")
    plan_ids = [row.id for row in TMPlan.query.filter_by(project_id=project.id).all()]
    if not plan_ids:
        return archive_total
    rows = TMExecution.query.filter(TMExecution.plan_id.in_(plan_ids)).order_by(
        TMExecution.sequence, TMExecution.id).all()
    for execution in rows:
        archive_total = _add_result(container, execution, mode,
                                    archive_files, archive_total)
    return archive_total


def _add_reference_section(section, root, project):
    if section == "keywords":
        _add_keywords(root, project)
    elif section == "platforms":
        _add_platforms(root, project)
    elif section == "inventory":
        _add_inventory(root, project)
    elif section == "custom_fields":
        _add_custom_field_definitions(root, project)
    else:
        raise XMLExchangeError(f"unknown XML export reference section: {section}")


def _add_graph_section(section, root, project, mode, archive_files,
                       archive_total):
    if section == "specification":
        return _add_specification(root, project, mode, archive_files, archive_total)
    if section == "requirements":
        return _add_requirements(root, project, mode, archive_files, archive_total)
    if section == "plans":
        return _add_plans(root, project, mode, archive_files, archive_total)
    if section == "results":
        return _add_results(root, project, mode, archive_files, archive_total)
    raise XMLExchangeError(f"unknown XML export graph section: {section}")


def _add_export_sections(root, project, kind, mode, archive_files):
    archive_total = 0
    for section in EXPORT_SECTIONS[kind]:
        if section in REFERENCE_SECTIONS:
            _add_reference_section(section, root, project)
        else:
            archive_total = _add_graph_section(
                section, root, project, mode, archive_files, archive_total)
    return archive_total


def _validated_export_bytes(root):
    validate_schema(root)
    xml_bytes = serialize_xml(root)
    if len(xml_bytes) > MAX_XML_BYTES:
        raise XMLExchangeError(
            "the export XML exceeds the supported size limit; "
            "use archive or no-attachment mode")
    return xml_bytes


def _export_payload(xml_bytes, archive_files, attachment_mode):
    if attachment_mode != ATTACHMENT_ARCHIVE or not archive_files:
        return xml_bytes, "application/xml", "xml"
    archive = build_exchange_archive(xml_bytes, archive_files)
    if len(archive) > MAX_ARCHIVE_BYTES:
        raise XMLExchangeError(
            "the attachment archive exceeds the supported compressed size limit")
    return archive, "application/zip", "zip"


def export_exchange_xml(project, kind=FORMAT_PROJECT,
                        attachment_mode=ATTACHMENT_EMBEDDED):
    """Build one canonical exchange document or zip archive.

    Returns ``(payload_bytes, media_type, filename_extension)``. The project
    format is the XCH-08 complete graph; the narrower roots carry their
    object graph plus the reference data needed to interpret it.
    """
    if kind not in FORMAT_KINDS:
        raise XMLExchangeError(f"unknown XML export format: {kind}")
    if attachment_mode not in ATTACHMENT_MODES:
        raise XMLExchangeError(f"unknown attachment export mode: {attachment_mode}")
    root = etree.Element(ROOTS[kind])
    root.set("version", XML_FORMAT_VERSION)
    root.set("source-project", project.code)
    root.set("exported-at", datetime.now(timezone.utc).isoformat())
    archive_files = []
    _add_export_sections(root, project, kind, attachment_mode, archive_files)
    xml_bytes = _validated_export_bytes(root)
    return _export_payload(xml_bytes, archive_files, attachment_mode)
