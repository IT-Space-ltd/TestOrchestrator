"""Structured document content builders for delta D12 output formats."""

from __future__ import annotations

import json

from .attachment_models import TMAttachment
from .cf_routes import fields_for
from .document_exports import labels_for
from .models import (TMCaseKeyword, TMCustomFieldValue, TMKeyword,
                     TMReqCaseLink, TMRequirement, TMRequirementRelation,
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


def _case_keywords(project, case_ids) -> dict:
    if not case_ids:
        return {}
    links = TMCaseKeyword.query.filter(TMCaseKeyword.case_id.in_(case_ids)).all()
    keyword_ids = {link.keyword_id for link in links}
    keywords = {kw.id: kw for kw in TMKeyword.query.filter(
        TMKeyword.id.in_(keyword_ids)).all()} if keyword_ids else {}
    out = {}
    for link in links:
        keyword = keywords.get(link.keyword_id)
        if keyword is not None:
            out.setdefault(link.case_id, []).append(keyword.name)
    for names in out.values():
        names.sort(key=str.lower)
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


def _add_export_row(rows, section, case, field, value, version=None):
    if value in (None, "", []):
        return
    rows.append([section, case.identifier if case is not None else "",
                 version.title if version is not None else "",
                 field, str(value)])


def build_test_specification_content(project, selection=None, options=None) -> dict:
    from .spec_routes import _suite_tree

    options = options or {}
    labels = labels_for(options.get("language"))
    selection = selection or {}
    tree, root_cases, all_cases = _suite_tree(project.id)
    suites_by_id = {row["suite"].id: row["suite"] for row in tree}
    requested = [sid for sid in selection.get("suite_ids", []) if sid]
    invalid = [sid for sid in requested if sid not in suites_by_id]
    if invalid:
        raise ValueError("selected suite does not exist in this project")

    explicit = bool(requested)
    included_suite_ids = set(suites_by_id)
    if explicit:
        children = {}
        for row in tree:
            suite = row["suite"]
            if suite.parent_id:
                children.setdefault(suite.parent_id, []).append(suite.id)
        included_suite_ids = set()
        stack = list(dict.fromkeys(requested))
        while stack:
            sid = stack.pop()
            if sid in included_suite_ids:
                continue
            included_suite_ids.add(sid)
            stack.extend(children.get(sid, []))

    visible_cases = []
    for case in all_cases:
        if explicit and case.suite_id not in included_suite_ids:
            continue
        if not explicit or case.suite_id in included_suite_ids:
            visible_cases.append(case)
    visible_cases = _ordered_cases(visible_cases)
    cases_by_suite = {}
    for case in visible_cases:
        cases_by_suite.setdefault(case.suite_id, []).append(case)

    case_ids = [case.id for case in visible_cases]
    keyword_map = _case_keywords(project, case_ids)
    requirement_map = _case_requirements(case_ids)
    case_attachments = _attachment_lines(project.id, "case", case_ids) \
        if options.get("attachments") else {}
    suite_attachments = _attachment_lines(
        project.id, "suite", list(included_suite_ids)) \
        if options.get("attachments") else {}
    version_rows = TMTestCaseVersion.query.filter(
        TMTestCaseVersion.case_id.in_(case_ids)).all() if case_ids else []
    versions_by_key = {(row.case_id, row.version): row for row in version_rows}
    versions = {case.id: versions_by_key.get((case.id, case.current_version))
                for case in visible_cases}
    step_rows = TMStep.query.filter(TMStep.version_id.in_(
        [version.id for version in versions.values() if version is not None]
    )).order_by(TMStep.order).all() if versions else []
    steps_by_version = {}
    for step in step_rows:
        steps_by_version.setdefault(step.version_id, []).append(step)
    step_ids = [step.id for step in step_rows]
    step_attachments = _attachment_lines(project.id, "step", step_ids) \
        if options.get("attachments") else {}
    custom_fields = [field for field in fields_for(project.id, "case")
                     if field.show_in_spec] \
        if project.opt_custom_fields and options.get("custom_fields") else []
    custom_values = _case_custom_values(case_ids) if custom_fields else {}

    title = f"{project.name} — {labels['test_specification']}"
    content = {
        "title": title,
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
    export_rows = content["export_table"]["rows"]
    section_counter = 0

    def add_export_row(rows, section, case, field, value):
        version = versions.get(case.id) if case is not None else None
        _add_export_row(rows, section, case, field, value, version=version)

    def case_section(case, suite_name, depth):
        nonlocal section_counter
        section_counter += 1
        version = versions.get(case.id)
        title_text = version.title if version is not None else "—"
        heading = f"{case.identifier} — {title_text}"
        paragraphs = []
        tables = []
        base_rows = [
            ["Status", case.status.label],
            ["Execution type", case.execution_type.label],
            ["Importance", case.importance.label],
            ["Owner", case.owner or "—"],
            ["Version", str(case.current_version)],
        ]
        if case.estimated_minutes is not None:
            base_rows.append(["Estimated duration", f"{case.estimated_minutes} min"])
        tables.append({"headers": ["Attribute", "Value"], "rows": base_rows})
        for label, value in base_rows:
            add_export_row(export_rows, suite_name, case, label, value)

        if options.get("summary") and version is not None and version.summary:
            paragraphs.append(f"**{labels['summary']}.**\n\n{version.summary}")
            add_export_row(export_rows, suite_name, case,
                            labels["summary"], version.summary)
        if options.get("preconditions") and version is not None and version.preconditions:
            paragraphs.append(f"**{labels['preconditions']}.**\n\n{version.preconditions}")
            add_export_row(export_rows, suite_name, case,
                            labels["preconditions"], version.preconditions)
        case_steps = steps_by_version.get(version.id, []) \
            if version is not None else []
        if case_steps and (options.get("steps") or
                           options.get("expected_results") or
                           options.get("attachments")):
            if options.get("steps"):
                paragraphs.append(f"**{labels['steps']}**")
            for step in case_steps:
                if options.get("steps"):
                    paragraphs.append(f"**{step.order + 1}.** {step.action}")
                    add_export_row(export_rows, suite_name, case,
                                    f"{labels['steps']} {step.order + 1}", step.action)
                if options.get("expected_results") and step.expected:
                    paragraphs.append(f"**{labels['expected_result']}.** {step.expected}")
                    add_export_row(export_rows, suite_name, case,
                                    f"{labels['expected_result']} {step.order + 1}",
                                    step.expected)
                if options.get("attachments") and step_attachments.get(step.id):
                    attachments = "; ".join(step_attachments[step.id])
                    paragraphs.append(f"**{labels['attachments']}.** {attachments}")
                    add_export_row(export_rows, suite_name, case,
                                    f"{labels['attachments']} step {step.order + 1}",
                                    attachments)
        if options.get("postconditions") and version is not None and version.postconditions:
            paragraphs.append(f"**{labels['postconditions']}.**\n\n{version.postconditions}")
            add_export_row(export_rows, suite_name, case,
                            labels["postconditions"], version.postconditions)
        if options.get("keywords") and keyword_map.get(case.id):
            value = ", ".join(keyword_map[case.id])
            paragraphs.append(f"**{labels['keywords']}.** {value}")
            add_export_row(export_rows, suite_name, case, labels["keywords"], value)
        if options.get("requirements") and requirement_map.get(case.id):
            value = ", ".join(requirement_map[case.id])
            paragraphs.append(f"**{labels['requirements']}.** {value}")
            add_export_row(export_rows, suite_name, case, labels["requirements"], value)
        if custom_fields:
            values = custom_values.get(case.id, {})
            rows = []
            for field in custom_fields:
                value = values.get(field.id, "")
                if value:
                    rows.append([field.label, value])
                    add_export_row(export_rows, suite_name, case,
                                    f"{labels['custom_fields']}: {field.label}", value)
            if rows:
                paragraphs.append(f"**{labels['custom_fields']}**")
                tables.append({"headers": ["Field", "Value"], "rows": rows})
        if options.get("attachments") and case_attachments.get(case.id):
            value = "; ".join(case_attachments[case.id])
            paragraphs.append(f"**{labels['attachments']}.** {value}")
            add_export_row(export_rows, suite_name, case, labels["attachments"], value)
        if options.get("origin"):
            value = origin_reference_text(case)
            if value:
                paragraphs.append(f"**{labels['origin']}.** {value}")
                add_export_row(export_rows, suite_name, case, labels["origin"], value)
        return {"heading": heading, "level": min(4, depth + 2),
                "anchor": f"case-{case.id}", "paragraphs": paragraphs,
                "tables": tables}

    def suite_section(row):
        suite = row["suite"]
        paragraphs = []
        if suite.description:
            paragraphs.append(suite.description)
        if suite.details:
            paragraphs.append(suite.details)
        if options.get("attachments") and suite_attachments.get(suite.id):
            paragraphs.append(f"**{labels['attachments']}.** " +
                              "; ".join(suite_attachments[suite.id]))
        if options.get("origin"):
            origin = origin_reference_text(suite)
            if origin:
                paragraphs.append(f"**{labels['origin']}.** {origin}")
        return {"heading": suite.name, "level": min(3, row["depth"] + 1),
                "anchor": f"suite-{suite.id}", "paragraphs": paragraphs,
                "tables": []}

    for row in tree:
        suite = row["suite"]
        if suite.id not in included_suite_ids:
            continue
        content["sections"].append(suite_section(row))
        for case in cases_by_suite.get(suite.id, []):
            content["sections"].append(case_section(case, suite.name, row["depth"]))

    root_visible = [] if explicit else cases_by_suite.get(None, [])
    if root_visible:
        content["sections"].append({
            "heading": labels["cases_without_suite"], "level": 1,
            "anchor": "cases-without-suite", "paragraphs": [], "tables": []})
        for case in root_visible:
            content["sections"].append(
                case_section(case, labels["cases_without_suite"], 0))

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


def build_requirement_specification_content(project, spec: TMRequirementSpecification) -> dict:
    from .req_routes import _tree_for_specification, requirement_specification_stats

    labels = labels_for("en")
    tree, ungrouped = _tree_for_specification(spec)
    reqs = TMRequirement.query.filter_by(specification_id=spec.id).all()
    req_ids = [req.id for req in reqs]
    req_by_id = {req.id: req for req in reqs}
    version_rows = TMRequirementVersion.query.filter(
        TMRequirementVersion.requirement_id.in_(req_ids)).all() if req_ids else []
    versions_by_key = {(row.requirement_id, row.version): row
                       for row in version_rows}
    versions = {req.id: versions_by_key.get((req.id, req.current_version))
                for req in reqs}
    stats = requirement_specification_stats(project, spec)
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
    relations = _relation_map(req_ids)

    content = {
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
    export_rows = content["export_table"]["rows"]

    if spec.scope:
        content["sections"].append({
            "heading": labels["scope"], "level": 1, "anchor": "scope",
            "paragraphs": [spec.scope], "tables": []})

    def requirement_section(req, group_name, depth):
        version = versions.get(req.id)
        title_text = version.title if version is not None else "—"
        rows = [
            ["Status", req.status.label], ["Type", req.type.label],
            ["Priority", req.priority], ["Owner", req.owner or "—"],
            ["Revision", str(req.current_version)],
        ]
        if req.external_ref:
            rows.append(["External reference", req.external_ref])
        if links.get(req.id):
            rows.append(["Covering cases", ", ".join(links[req.id])])
        relation_text = "; ".join(relations.get(req.id, []))
        if relation_text:
            rows.append(["Relations", relation_text])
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
                "tables": [{"headers": ["Attribute", "Value"], "rows": rows}]}

    for item in tree:
        group = item["group"]
        group_name = group.name
        content["sections"].append({
            "heading": group_name, "level": min(3, item["depth"] + 1),
            "anchor": f"req-group-{group.id}", "paragraphs": [], "tables": []})
        for req in item["reqs"]:
            content["sections"].append(
                requirement_section(req, group_name, item["depth"]))
    if ungrouped:
        group_name = labels["ungrouped_requirements"]
        content["sections"].append({
            "heading": group_name, "level": 1, "anchor": "ungrouped-requirements",
            "paragraphs": [], "tables": []})
        for req in ungrouped:
            content["sections"].append(requirement_section(req, group_name, 0))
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
            ("Counting rule", "latest result per case, build and platform unless the report states otherwise"),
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
