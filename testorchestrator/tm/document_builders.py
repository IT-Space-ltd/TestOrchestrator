"""Structured document content builders for delta D12 output formats."""

from __future__ import annotations

import json

from .attachment_models import TMAttachment
from .cf_routes import fields_for
from .document_exports import labels_for
from .keyword_svc import keyword_map_for_versions
from .models import (TMCustomFieldValue, TMReqCaseLink, TMRequirement,
                     TMRequirementRelation,
                     TMRequirementSpecification, TMRequirementVersion, TMStep,
                     TMTestCase, TMTestCaseVersion,
                     origin_reference_text, utcnow)


def _multi_values(values, key) -> list[str]:
    if hasattr(values, "getlist"):
        return [str(value) for value in values.getlist(key) if str(value)]
    value = values.get(key, []) if hasattr(values, "get") else []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if str(item)]
    return [str(value)] if value else []


def selected_suite_ids(values) -> list[str]:
    return _multi_values(values, "suite_id")


def _ordered_cases(cases):
    return sorted(cases, key=lambda case: ((case.order or 0), case.identifier))


def _attachment_lines(project_id, object_type, object_ids) -> dict:
    ids = [str(value) for value in object_ids if value]
    if not ids:
        return {}
    rows = TMAttachment.query.filter_by(
        project_id=project_id, object_type=object_type,
        file_state="stored").filter(TMAttachment.object_id.in_(ids)).all()
    out = {}
    for row in rows:
        out.setdefault(row.object_id, []).append(
            f"{row.filename} ({row.content_type}, {row.human_size})")
    return out


def _case_keywords(_project, versions) -> dict:
    """case id -> keyword names on the document's selected version."""
    version_ids = [version.id for version in versions.values()
                   if version is not None]
    by_version = keyword_map_for_versions(version_ids)
    out = {}
    for case_id, version in versions.items():
        if version is None:
            continue
        names = [keyword.name for keyword in by_version.get(version.id, [])]
        if names:
            out[case_id] = sorted(names, key=str.lower)
    return out


def _case_custom_values(case_ids) -> dict:
    if not case_ids:
        return {}
    out = {}
    rows = TMCustomFieldValue.query.filter_by(object_type="case").filter(
        TMCustomFieldValue.object_id.in_(case_ids)).all()
    for row in rows:
        out.setdefault(row.object_id, {})[row.field_id] = row.value
    return out


def _case_requirements(case_ids) -> dict:
    if not case_ids:
        return {}
    links = TMReqCaseLink.query.filter(TMReqCaseLink.case_id.in_(case_ids)).all()
    req_ids = {link.requirement_id for link in links}
    requirements = {req.id: req for req in TMRequirement.query.filter(
        TMRequirement.id.in_(req_ids)).all()} if req_ids else {}
    out = {}
    for link in links:
        req = requirements.get(link.requirement_id)
        if req is not None:
            label = req.identifier
            if link.requirement_version != req.current_version:
                label += (f" (covered at revision {link.requirement_version}, "
                          f"current revision {req.current_version})")
            out.setdefault(link.case_id, []).append(label)
    return out


def _signature_display_lines(rows) -> list[str]:
    return [
        f"{row.meaning} — {row.signer_printed_name} ({row.signer_username}), "
        f"{row.signed_at.isoformat() if row.signed_at else ''}, "
        f"SHA-256 {row.content_hash}"
        for row in rows or []]


def _versioned_signature_map(object_type, object_ids, version_attr) -> dict:
    from .signatures import signatures_for_objects
    grouped = signatures_for_objects(object_type, object_ids)
    return {object_id: [row for row in rows
                        if row.object_version == str(version_attr(object_id))]
            for object_id, rows in grouped.items()}


def _add_export_row(rows, section, case, field, value, version=None):
    if value in (None, "", []):
        return
    rows.append([section, case.identifier if case is not None else "",
                 version.title if version is not None else "",
                 field, str(value)])


def _included_spec_suite_ids(tree, requested, explicit):
    included_suite_ids = {row["suite"].id for row in tree}
    if not explicit:
        return included_suite_ids
    children = {}
    for row in tree:
        suite = row["suite"]
        if suite.parent_id:
            children.setdefault(suite.parent_id, []).append(suite.id)
    included_suite_ids = set()
    stack = list(dict.fromkeys(requested))
    while stack:
        suite_id = stack.pop()
        if suite_id in included_suite_ids:
            continue
        included_suite_ids.add(suite_id)
        stack.extend(children.get(suite_id, []))
    return included_suite_ids


def _visible_spec_cases(all_cases, included_suite_ids, explicit):
    visible_cases = []
    for case in all_cases:
        if explicit and case.suite_id not in included_suite_ids:
            continue
        if not explicit or case.suite_id in included_suite_ids:
            visible_cases.append(case)
    return _ordered_cases(visible_cases)


def _spec_document_versions(visible_cases):
    case_ids = [case.id for case in visible_cases]
    version_rows = TMTestCaseVersion.query.filter(
        TMTestCaseVersion.case_id.in_(case_ids)).all() if case_ids else []
    versions_by_key = {(row.case_id, row.version): row for row in version_rows}
    return {case.id: versions_by_key.get((case.id, case.current_version))
            for case in visible_cases}


def _spec_document_steps(versions):
    version_ids = [version.id for version in versions.values()
                   if version is not None]
    step_rows = TMStep.query.filter(TMStep.version_id.in_(version_ids)) \
        .order_by(TMStep.order).all() if version_ids else []
    steps_by_version = {}
    for step in step_rows:
        steps_by_version.setdefault(step.version_id, []).append(step)
    return step_rows, steps_by_version


def _spec_document_context(project, visible_cases, included_suite_ids, options):
    case_ids = [case.id for case in visible_cases]
    versions = _spec_document_versions(visible_cases)
    step_rows, steps_by_version = _spec_document_steps(versions)
    custom_fields = [field for field in fields_for(project.id, "case")
                     if field.show_in_spec] \
        if project.opt_custom_fields and options.get("custom_fields") else []
    return {
        "options": options,
        "labels": labels_for(options.get("language")),
        "versions": versions,
        "steps_by_version": steps_by_version,
        "keyword_map": _case_keywords(project, versions),
        "requirement_map": _case_requirements(case_ids),
        "case_attachments": _attachment_lines(project.id, "case", case_ids)
            if options.get("attachments") else {},
        "suite_attachments": _attachment_lines(
            project.id, "suite", list(included_suite_ids))
            if options.get("attachments") else {},
        "step_attachments": _attachment_lines(
            project.id, "step", [step.id for step in step_rows])
            if options.get("attachments") else {},
        "custom_fields": custom_fields,
        "custom_values": _case_custom_values(case_ids) if custom_fields else {},
        "signatures": _versioned_signature_map(
            "case", case_ids,
            lambda case_id: next((case.current_version for case in visible_cases
                                  if case.id == case_id), "")),
    }


def _spec_content_shell(project, labels, explicit, options):
    return {
        "title": f"{project.name} — {labels['test_specification']}",
        "toc": bool(options.get("toc")),
        "toc_label": labels["table_of_contents"],
        "generated_at": utcnow(),
        "metadata": [
            (labels["project"], f"{project.code} — {project.name}"),
            ("Selection", "selected suites" if explicit else "whole project"),
        ],
        "sections": [],
        "export_table": {
            "headers": ["section", "identifier", "title", "field", "value"],
            "rows": [],
        },
    }


def _spec_add_export_row(ctx, export_rows, section, case, field, value):
    version = ctx["versions"].get(case.id) if case is not None else None
    _add_export_row(export_rows, section, case, field, value, version=version)


def _spec_case_base_rows(case, signature_rows=None):
    rows = [
        ["Status", case.status.label],
        ["Execution type", case.execution_type.label],
        ["Importance", case.importance.label],
        ["Owner", case.owner or "—"],
        ["Version", str(case.current_version)],
    ]
    if case.estimated_minutes is not None:
        rows.append(["Estimated duration", f"{case.estimated_minutes} min"])
    for line in _signature_display_lines(signature_rows):
        rows.append(["Electronic signature", line])
    return rows


def _spec_add_long_text(ctx, export_rows, suite_name, case, version,
                        paragraphs, option, label, text):
    if ctx["options"].get(option) and version is not None and text:
        paragraphs.append(f"**{label}.**\n\n{text}")
        _spec_add_export_row(ctx, export_rows, suite_name, case,
                             label, text)


def _spec_case_step_rows(ctx, export_rows, suite_name, case, case_steps,
                         paragraphs):
    options = ctx["options"]
    if not case_steps or not (options.get("steps") or
                              options.get("expected_results") or
                              options.get("attachments")):
        return
    labels = ctx["labels"]
    if options.get("steps"):
        paragraphs.append(f"**{labels['steps']}**")
    for step in case_steps:
        if options.get("steps"):
            paragraphs.append(f"**{step.order + 1}.** {step.action}")
            _spec_add_export_row(ctx, export_rows, suite_name, case,
                                 f"{labels['steps']} {step.order + 1}",
                                 step.action)
        if options.get("expected_results") and step.expected:
            paragraphs.append(f"**{labels['expected_result']}.** {step.expected}")
            _spec_add_export_row(ctx, export_rows, suite_name, case,
                                 f"{labels['expected_result']} {step.order + 1}",
                                 step.expected)
        if options.get("attachments") and ctx["step_attachments"].get(step.id):
            attachments = "; ".join(ctx["step_attachments"][step.id])
            paragraphs.append(f"**{labels['attachments']}.** {attachments}")
            _spec_add_export_row(ctx, export_rows, suite_name, case,
                                 f"{labels['attachments']} step {step.order + 1}",
                                 attachments)


def _spec_case_name_list(ctx, export_rows, suite_name, case, paragraphs,
                         option, label, values):
    if ctx["options"].get(option) and values:
        value = ", ".join(values)
        paragraphs.append(f"**{label}.** {value}")
        _spec_add_export_row(ctx, export_rows, suite_name, case, label, value)


def _spec_case_custom_fields(ctx, export_rows, suite_name, case,
                             paragraphs, tables):
    if not ctx["custom_fields"]:
        return
    labels = ctx["labels"]
    values = ctx["custom_values"].get(case.id, {})
    rows = []
    for field in ctx["custom_fields"]:
        value = values.get(field.id, "")
        if value:
            rows.append([field.label, value])
            _spec_add_export_row(ctx, export_rows, suite_name, case,
                                 f"{labels['custom_fields']}: {field.label}",
                                 value)
    if rows:
        paragraphs.append(f"**{labels['custom_fields']}**")
        tables.append({"headers": ["Field", "Value"], "rows": rows})


def _spec_case_attachments_origin(ctx, export_rows, suite_name, case,
                                  paragraphs):
    labels = ctx["labels"]
    options = ctx["options"]
    if options.get("attachments") and ctx["case_attachments"].get(case.id):
        value = "; ".join(ctx["case_attachments"][case.id])
        paragraphs.append(f"**{labels['attachments']}.** {value}")
        _spec_add_export_row(ctx, export_rows, suite_name, case,
                             labels["attachments"], value)
    if options.get("origin"):
        value = origin_reference_text(case)
        if value:
            paragraphs.append(f"**{labels['origin']}.** {value}")
            _spec_add_export_row(ctx, export_rows, suite_name, case,
                                 labels["origin"], value)


def _spec_case_section(ctx, export_rows, case, suite_name, depth):
    version = ctx["versions"].get(case.id)
    title_text = version.title if version is not None else "—"
    paragraphs = []
    tables = []
    base_rows = _spec_case_base_rows(
        case, ctx["signatures"].get(case.id, []))
    tables.append({"headers": ["Attribute", "Value"], "rows": base_rows})
    for label, value in base_rows:
        _spec_add_export_row(ctx, export_rows, suite_name, case, label, value)

    labels = ctx["labels"]
    _spec_add_long_text(
        ctx, export_rows, suite_name, case, version, paragraphs,
        "summary", labels["summary"],
        version.summary if version is not None else "")
    _spec_add_long_text(
        ctx, export_rows, suite_name, case, version, paragraphs,
        "preconditions", labels["preconditions"],
        version.preconditions if version is not None else "")
    case_steps = ctx["steps_by_version"].get(version.id, []) \
        if version is not None else []
    _spec_case_step_rows(ctx, export_rows, suite_name, case, case_steps,
                         paragraphs)
    _spec_add_long_text(
        ctx, export_rows, suite_name, case, version, paragraphs,
        "postconditions", labels["postconditions"],
        version.postconditions if version is not None else "")
    _spec_case_name_list(
        ctx, export_rows, suite_name, case, paragraphs, "keywords",
        labels["keywords"], ctx["keyword_map"].get(case.id))
    _spec_case_name_list(
        ctx, export_rows, suite_name, case, paragraphs, "requirements",
        labels["requirements"], ctx["requirement_map"].get(case.id))
    _spec_case_custom_fields(ctx, export_rows, suite_name, case,
                             paragraphs, tables)
    _spec_case_attachments_origin(ctx, export_rows, suite_name, case,
                                  paragraphs)
    return {"heading": f"{case.identifier} — {title_text}",
            "level": min(4, depth + 2),
            "anchor": f"case-{case.id}", "paragraphs": paragraphs,
            "tables": tables}


def _spec_suite_section(ctx, row):
    suite = row["suite"]
    labels = ctx["labels"]
    paragraphs = []
    if suite.description:
        paragraphs.append(suite.description)
    if suite.details:
        paragraphs.append(suite.details)
    if ctx["options"].get("attachments") and \
            ctx["suite_attachments"].get(suite.id):
        paragraphs.append(f"**{labels['attachments']}.** " +
                          "; ".join(ctx["suite_attachments"][suite.id]))
    if ctx["options"].get("origin"):
        origin = origin_reference_text(suite)
        if origin:
            paragraphs.append(f"**{labels['origin']}.** {origin}")
    return {"heading": suite.name, "level": min(3, row["depth"] + 1),
            "anchor": f"suite-{suite.id}", "paragraphs": paragraphs,
            "tables": []}


def _append_spec_tree_sections(content, ctx, tree, cases_by_suite,
                               included_suite_ids, export_rows):
    for row in tree:
        suite = row["suite"]
        if suite.id not in included_suite_ids:
            continue
        content["sections"].append(_spec_suite_section(ctx, row))
        for case in cases_by_suite.get(suite.id, []):
            content["sections"].append(_spec_case_section(
                ctx, export_rows, case, suite.name, row["depth"]))


def _append_spec_root_sections(content, ctx, cases_by_suite, explicit,
                               export_rows):
    labels = ctx["labels"]
    root_visible = [] if explicit else cases_by_suite.get(None, [])
    if not root_visible:
        return
    content["sections"].append({
        "heading": labels["cases_without_suite"], "level": 1,
        "anchor": "cases-without-suite", "paragraphs": [], "tables": []})
    for case in root_visible:
        content["sections"].append(_spec_case_section(
            ctx, export_rows, case, labels["cases_without_suite"], 0))


def build_test_specification_content(project, selection=None, options=None) -> dict:
    from .spec_routes import _suite_tree

    options = options or {}
    labels = labels_for(options.get("language"))
    selection = selection or {}
    tree, _root_cases, all_cases = _suite_tree(project.id)
    suites_by_id = {row["suite"].id: row["suite"] for row in tree}
    requested = [sid for sid in selection.get("suite_ids", []) if sid]
    invalid = [sid for sid in requested if sid not in suites_by_id]
    if invalid:
        raise ValueError("selected suite does not exist in this project")

    explicit = bool(requested)
    included_suite_ids = _included_spec_suite_ids(tree, requested, explicit)
    visible_cases = _visible_spec_cases(all_cases, included_suite_ids, explicit)
    cases_by_suite = {}
    for case in visible_cases:
        cases_by_suite.setdefault(case.suite_id, []).append(case)
    ctx = _spec_document_context(
        project, visible_cases, included_suite_ids, options)
    content = _spec_content_shell(project, labels, explicit, options)
    export_rows = content["export_table"]["rows"]
    _append_spec_tree_sections(
        content, ctx, tree, cases_by_suite, included_suite_ids, export_rows)
    _append_spec_root_sections(
        content, ctx, cases_by_suite, explicit, export_rows)
    content["estimated_rows"] = len(export_rows)
    return content


def _relation_map(req_ids) -> dict:
    if not req_ids:
        return {}
    outgoing = TMRequirementRelation.query.filter(
        TMRequirementRelation.requirement_id.in_(req_ids)).all()
    incoming = TMRequirementRelation.query.filter(
        TMRequirementRelation.related_requirement_id.in_(req_ids)).all()
    other_ids = {rel.related_requirement_id for rel in outgoing}
    other_ids.update(rel.requirement_id for rel in incoming)
    others = {req.id: req for req in TMRequirement.query.filter(
        TMRequirement.id.in_(other_ids)).all()} if other_ids else {}
    out = {}
    for rel in outgoing:
        other = others.get(rel.related_requirement_id)
        if other is not None:
            out.setdefault(rel.requirement_id, []).append(
                f"{rel.relation_type.forward_label} {other.identifier}")
    for rel in incoming:
        other = others.get(rel.requirement_id)
        if other is not None:
            out.setdefault(rel.related_requirement_id, []).append(
                f"{rel.relation_type.inverse_label} {other.identifier}")
    return out


def _requirement_document_context(reqs):
    req_ids = [req.id for req in reqs]
    req_by_id = {req.id: req for req in reqs}
    version_rows = TMRequirementVersion.query.filter(
        TMRequirementVersion.requirement_id.in_(req_ids)).all() if req_ids else []
    versions_by_key = {(row.requirement_id, row.version): row
                       for row in version_rows}
    versions = {req.id: versions_by_key.get((req.id, req.current_version))
                for req in reqs}
    link_rows = TMReqCaseLink.query.filter(
        TMReqCaseLink.requirement_id.in_(req_ids)).all() if req_ids else []
    case_ids = {link.case_id for link in link_rows}
    cases = {case.id: case for case in TMTestCase.query.filter(
        TMTestCase.id.in_(case_ids)).all()} if case_ids else {}
    links = {}
    for link in link_rows:
        req = req_by_id.get(link.requirement_id)
        case = cases.get(link.case_id)
        if req is None or case is None:
            continue
        label = case.identifier
        if link.requirement_version != req.current_version:
            label += (f" (covered at revision {link.requirement_version}, "
                      f"current revision {req.current_version})")
        links.setdefault(link.requirement_id, []).append(label)
    return {"versions": versions, "links": links,
            "relations": _relation_map(req_ids),
            "signatures": _versioned_signature_map(
                "requirement", req_ids,
                lambda req_id: next((req.current_version for req in reqs
                                     if req.id == req_id), ""))}


def _requirement_content_shell(project, spec, labels, stats):
    return {
        "title": f"{spec.title} — {labels['requirement_specification']}",
        "toc": True,
        "toc_label": labels["table_of_contents"],
        "generated_at": utcnow(),
        "metadata": [
            (labels["project"], f"{project.code} — {project.name}"),
            ("Status", spec.status.label),
            ("Type", spec.type.label),
            (labels["coverage"],
             f"{stats['counts']['covered']} covered, {stats['counts']['uncovered']} uncovered, "
             f"{stats['counts']['not_testable']} not testable "
             f"({stats['coverage_percent']}% of testable requirements covered)"),
        ],
        "sections": [],
        "export_table": {
            "headers": ["group", "identifier", "title", "field", "value"],
            "rows": [],
        },
    }


def _requirement_attribute_rows(ctx, req):
    rows = [
        ["Status", req.status.label], ["Type", req.type.label],
        ["Priority", req.priority], ["Owner", req.owner or "—"],
        ["Revision", str(req.current_version)],
    ]
    if req.external_ref:
        rows.append(["External reference", req.external_ref])
    if ctx["links"].get(req.id):
        rows.append(["Covering cases", ", ".join(ctx["links"][req.id])])
    relation_text = "; ".join(ctx["relations"].get(req.id, []))
    if relation_text:
        rows.append(["Relations", relation_text])
    for line in _signature_display_lines(ctx["signatures"].get(req.id, [])):
        rows.append(["Electronic signature", line])
    return rows


def _requirement_section(ctx, export_rows, req, group_name, depth):
    version = ctx["versions"].get(req.id)
    title_text = version.title if version is not None else "—"
    rows = _requirement_attribute_rows(ctx, req)
    for field, value in rows:
        export_rows.append([group_name, req.identifier, title_text, field, value])
    paragraphs = []
    if version is not None and version.description:
        paragraphs.append(version.description)
        export_rows.append([group_name, req.identifier, title_text,
                            "description", version.description])
    return {"heading": f"{req.identifier} — {title_text}",
            "level": min(4, depth + 2), "anchor": f"req-{req.id}",
            "paragraphs": paragraphs,
            "object_type": "requirement", "object_id": req.id,
            "tables": [{"headers": ["Attribute", "Value"], "rows": rows}]}


def _append_requirement_tree_sections(content, ctx, tree, export_rows):
    for item in tree:
        group = item["group"]
        group_name = group.name
        content["sections"].append({
            "heading": group_name, "level": min(3, item["depth"] + 1),
            "anchor": f"req-group-{group.id}", "paragraphs": [], "tables": []})
        for req in item["reqs"]:
            content["sections"].append(
                _requirement_section(ctx, export_rows, req, group_name,
                                     item["depth"]))


def _append_ungrouped_requirement_sections(content, ctx, labels, ungrouped,
                                           export_rows):
    if not ungrouped:
        return
    group_name = labels["ungrouped_requirements"]
    content["sections"].append({
        "heading": group_name, "level": 1, "anchor": "ungrouped-requirements",
        "paragraphs": [], "tables": []})
    for req in ungrouped:
        content["sections"].append(
            _requirement_section(ctx, export_rows, req, group_name, 0))


def build_requirement_specification_content(project, spec: TMRequirementSpecification) -> dict:
    from .req_routes import _tree_for_specification, requirement_specification_stats

    labels = labels_for("en")
    tree, ungrouped = _tree_for_specification(spec)
    reqs = TMRequirement.query.filter_by(specification_id=spec.id).all()
    ctx = _requirement_document_context(reqs)
    stats = requirement_specification_stats(project, spec)
    content = _requirement_content_shell(project, spec, labels, stats)
    export_rows = content["export_table"]["rows"]

    if spec.scope:
        content["sections"].append({
            "heading": labels["scope"], "level": 1, "anchor": "scope",
            "paragraphs": [spec.scope], "tables": [],
            "object_type": "requirement_specification", "object_id": spec.id})
    if spec.acceptance_criteria:
        content["sections"].append({
            "heading": labels["acceptance_criteria"], "level": 1,
            "anchor": "acceptance-criteria",
            "paragraphs": [spec.acceptance_criteria], "tables": [],
            "object_type": "requirement_specification", "object_id": spec.id})
    _append_requirement_tree_sections(content, ctx, tree, export_rows)
    _append_ungrouped_requirement_sections(
        content, ctx, labels, ungrouped, export_rows)
    content["estimated_rows"] = len(export_rows)
    return content


def build_report_content(project, plan, kind, report_label, data, args) -> dict:
    filters = {}
    if hasattr(args, "items"):
        for key, value in args.items():
            if key in ("report", "format", "csrf_token", "action"):
                continue
            text = str(value).strip()
            if text:
                filters[str(key)[:64]] = text[:512]
    headers = list(data.get("headers") or [])
    rows = [list(row) for row in (data.get("rows") or [])]
    title = f"{report_label} — {plan.identifier}"
    return {
        "title": title,
        "filename_stem": f"{plan.identifier}-{kind}",
        "toc": False,
        "generated_at": utcnow(),
        "metadata": [
            ("Project", f"{project.code} — {project.name}"),
            ("Plan", f"{plan.identifier} — {plan.name}"),
            ("Counting rule", data.get("result_definition") or "latest result per case, build and platform unless the report states otherwise"),
            ("Rows", str(len(rows))),
            ("Filters", json.dumps(filters, sort_keys=True, ensure_ascii=False) if filters else "none"),
        ],
        "sections": [{
            "heading": report_label, "level": 1, "anchor": "report-data",
            "paragraphs": [],
            "tables": [{"headers": headers, "rows": rows}],
        }],
        "export_table": {"headers": headers, "rows": rows},
        "estimated_rows": len(rows),
    }
