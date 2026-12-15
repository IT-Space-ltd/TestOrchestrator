"""Requirement copying for delta D1 phase 2 (CPY-70..75).

The planner in this module is a dry run in the same sense as the suite/case
planner: it performs no writes.  Execution consumes that exact plan inside
one transaction so specifications, groups, requirements, typed relations,
covering cases and coverage links either all appear or none do.
"""

from __future__ import annotations

from typing import Iterable

from ..extensions import db
from ..models import User
from .copy_engine import (CopyValidationError, NormalizedCopyOptions,
                          _append_copy_item, _copy_max_objects,
                          _custom_field_dependencies, _attachment_dependencies,
                          _execute_atomic_copy, _execute_spec_copy_items,
                          _existing_copy, _process_dependencies,
                          _remap_attachment_refs, _resolve_name, _set_origin,
                          _requirement_keyword_dependencies,
                          build_spec_copy_plan, normalize_options)
from .copy_models import TMCopyRun
from .models import (TMProjectMember, TMProjectStatus, TMReqCaseLink,
                     TMRequirement, TMRequirementGroup,
                     TMRequirementRelation, TMRequirementRelationType,
                     TMRequirementSpecification,
                     TMRequirementSpecificationStatus,
                     TMRequirementSpecificationType, TMRequirementStatus,
                     TMRequirementVersion, TMSuite, TMTestCase)
from .permissions import can


def _spec_source_key(spec) -> str:
    # Requirement specifications have no ID-01 human identifier; the stable
    # internal id is their origin key, as it is for suites and groups.
    return spec.id


def _group_source_key(group) -> str:
    return group.id


def _target_key(item, prefix: str) -> str | None:
    if item["outcome"] == "copied":
        return f"{prefix}:planned:{item['key']}"
    if item["outcome"] == "reused":
        return f"{prefix}:existing:{item['existing_target_id']}"
    return None


def _existing_spec_titles(project_id) -> set[str]:
    return {row.title for row in TMRequirementSpecification.query.filter_by(
        project_id=project_id).all()}


def _group_parent_parts(parent_key: str):
    if not parent_key or parent_key == "root":
        return None, None, None
    container, existence, value = parent_key.split(":", 2)
    return container, existence, value


def _existing_group_names(project_id, parent_key) -> set[str]:
    container, existence, value = _group_parent_parts(parent_key)
    if existence != "existing":
        return set()
    query = TMRequirementGroup.query.filter_by(project_id=project_id)
    if container == "spec":
        rows = query.filter_by(specification_id=value, parent_id=None).all()
    else:
        rows = query.filter_by(parent_id=value).all()
    return {row.name for row in rows}


def _existing_requirement_titles(project_id, parent_key) -> set[str]:
    container, existence, value = _group_parent_parts(parent_key)
    if existence != "existing":
        return set()
    query = TMRequirement.query.filter_by(project_id=project_id)
    if container == "spec":
        rows = query.filter_by(specification_id=value, group_id=None).all()
    else:
        rows = query.filter_by(group_id=value).all()
    titles = set()
    for row in rows:
        version = row.version_row()
        if version is not None:
            titles.add(version.title)
    return titles


def _taken_names(project_id, parent_key, reserved: dict, loader):
    if parent_key in reserved:
        return reserved[parent_key]
    names = set(loader(project_id, parent_key))
    reserved[parent_key] = names
    return names


def _copied_req_versions(req, version_mode: str):
    versions = TMRequirementVersion.query.filter_by(
        requirement_id=req.id).order_by(TMRequirementVersion.version).all()
    if version_mode == "full":
        return versions
    current = req.version_row()
    if current is not None:
        return [current]
    return versions[-1:] if versions else []


def _member_user(username: str, target_project):
    if not username:
        return None
    user = User.query.filter_by(username=username).first()
    if user is None:
        return None
    member = TMProjectMember.query.filter_by(
        project_id=target_project.id, user_id=user.id).first()
    return user if member is not None else None


def _owner_dependency(req, target_project, copying_user) -> tuple[str, list[dict]]:
    """CPY-48 user matching for the plain-text requirement owner field."""
    if not req.owner:
        return copying_user.username, []
    if _member_user(req.owner, target_project) is not None:
        return req.owner, [{
            "type": "user", "source_id": req.owner,
            "source_identifier": req.owner, "outcome": "copied",
            "note": "owner is a member of the target project",
        }]
    return copying_user.username, [{
        "type": "user", "source_id": req.owner,
        "source_identifier": req.owner, "outcome": "dropped",
        "note": "owner is not a member of the target project; the copying user becomes owner",
    }]


def _title_matched_requirement(source_req, target_project):
    """CPY-46 exact-title requirement match in the target project."""
    if source_req.project_id == target_project.id:
        return source_req
    source_version = source_req.version_row()
    title = source_version.title if source_version else ""
    matches = []
    for candidate in TMRequirement.query.filter_by(
            project_id=target_project.id).all():
        version = candidate.version_row()
        if version is not None and version.title == title:
            matches.append(candidate)
    return matches[0] if len(matches) == 1 else None


def _ordered_groups(groups, included_ids):
    by_parent: dict[str | None, list] = {}
    by_id = {row.id: row for row in groups}
    for row in groups:
        if row.id in included_ids:
            by_parent.setdefault(row.parent_id, []).append(row)
    for rows in by_parent.values():
        rows.sort(key=lambda row: (row.order, row.name.lower(), row.id))
    ordered = []

    def walk(group):
        if group.id in seen:
            return
        seen.add(group.id)
        ordered.append(group)
        for child in by_parent.get(group.id, []):
            walk(child)

    seen = set()
    roots = [row for row in by_id.values() if row.id in included_ids
             and row.parent_id not in included_ids]
    roots.sort(key=lambda row: (row.order, row.name.lower(), row.id))
    for root in roots:
        walk(root)
    return ordered


def _summarize_requirement_plan(plan) -> dict:
    counts: dict[str, dict[str, int]] = {}

    def add(object_type, outcome):
        row = counts.setdefault(object_type, {
            "copied": 0, "reused": 0, "skipped": 0, "dropped": 0,
            "total": 0})
        row[outcome] = row.get(outcome, 0) + 1
        row["total"] += 1

    def add_item(item):
        if item.get("source_id") or item.get("wrapper"):
            add(item["type"], item["outcome"])
        for dep in item.get("dependencies", []):
            add(dep["type"], dep["outcome"])

    for item in (plan["specification_items"] + plan["group_items"]
                 + plan["requirement_items"]):
        add_item(item)
    for item in plan["relation_items"] + plan["coverage_items"]:
        add(item["type"], item["outcome"])
    case_plan = plan.get("case_plan")
    if case_plan is not None:
        for item in case_plan["suite_items"] + case_plan["case_items"]:
            add_item(item)
    return counts


def build_requirement_copy_plan(user, source_project, target_project,
                                specification_ids: Iterable[str],
                                group_ids: Iterable[str],
                                requirement_ids: Iterable[str],
                                raw_options: dict | None) -> dict:
    """Build the mandatory dry-run requirement copy plan (CPY-70..75)."""
    options = normalize_options(raw_options, source_project.id == target_project.id)
    plan = {
        "source_project": source_project, "target_project": target_project,
        "user": user, "options": options.as_dict(),
        "normalized_options": options,
        "specification_items": [], "group_items": [], "requirement_items": [],
        "relation_items": [], "coverage_items": [], "case_plan": None,
        "errors": [], "counts": {},
    }
    if target_project.status != TMProjectStatus.ACTIVE:
        plan["errors"].append("The target project must be Active.")
        return plan
    if not target_project.opt_requirements:
        plan["errors"].append("Requirements are disabled in the target project.")
        return plan
    if options.enable_custom_fields and not can(user, target_project, "project.edit"):
        plan["errors"].append(
            "Only Admin or Test Manager users may enable missing custom "
            "fields in the target project.")
        return plan

    explicit_spec_ids = list(dict.fromkeys(x for x in (specification_ids or []) if x))
    explicit_group_ids = list(dict.fromkeys(x for x in (group_ids or []) if x))
    explicit_req_ids = list(dict.fromkeys(x for x in (requirement_ids or []) if x))
    if not explicit_spec_ids and not explicit_group_ids and not explicit_req_ids:
        plan["errors"].append("Select at least one requirement specification, group or requirement.")
        return plan

    specs = TMRequirementSpecification.query.filter_by(
        project_id=source_project.id).order_by(
        TMRequirementSpecification.order,
        TMRequirementSpecification.title).all()
    groups = TMRequirementGroup.query.filter_by(
        project_id=source_project.id).all()
    requirements = TMRequirement.query.filter_by(
        project_id=source_project.id).all()
    spec_by_id = {row.id: row for row in specs}
    group_by_id = {row.id: row for row in groups}
    req_by_id = {row.id: row for row in requirements}
    if any(sid not in spec_by_id for sid in explicit_spec_ids):
        plan["errors"].append("Some selected requirement specifications no longer exist.")
    if any(gid not in group_by_id for gid in explicit_group_ids):
        plan["errors"].append("Some selected requirement groups no longer exist.")
    if any(rid not in req_by_id for rid in explicit_req_ids):
        plan["errors"].append("Some selected requirements no longer exist.")
    if plan["errors"]:
        return plan

    # Validate the target container. Root means the target project's default
    # specification for loose groups/requirements; copied specifications
    # themselves always become top-level target specifications.
    target_spec = None
    target_group = None
    if options.target_specification_id:
        target_spec = db.session.get(
            TMRequirementSpecification, options.target_specification_id)
        if target_spec is None or target_spec.project_id != target_project.id:
            plan["errors"].append("Target requirement specification is not in the target project.")
            return plan
    if options.target_group_id:
        target_group = db.session.get(TMRequirementGroup, options.target_group_id)
        if target_group is None or target_group.project_id != target_project.id:
            plan["errors"].append("Target requirement group is not in the target project.")
            return plan
        if target_spec is not None and target_group.specification_id != target_spec.id:
            plan["errors"].append("Target group does not belong to the selected target specification.")
            return plan
    if target_group is not None:
        initial_parent_key = f"group:existing:{target_group.id}"
    elif target_spec is not None:
        initial_parent_key = f"spec:existing:{target_spec.id}"
    else:
        initial_parent_key = "root"

    copied_spec_ids = set(explicit_spec_ids)
    copied_group_ids = set()
    copied_req_ids = set(explicit_req_ids)

    children: dict[str | None, list[TMRequirementGroup]] = {}
    for group in groups:
        children.setdefault(group.parent_id, []).append(group)

    def include_group_tree(group_id):
        if group_id in copied_group_ids:
            return
        copied_group_ids.add(group_id)
        for child in children.get(group_id, []):
            include_group_tree(child.id)

    for spec_id in copied_spec_ids:
        for group in groups:
            if group.specification_id == spec_id:
                include_group_tree(group.id)
    for group_id in explicit_group_ids:
        include_group_tree(group_id)
    for req in requirements:
        if req.specification_id in copied_spec_ids or req.group_id in copied_group_ids:
            copied_req_ids.add(req.id)

    def spec_is_copied(spec_id):
        return spec_id in copied_spec_ids

    loose_content = any(
        group_by_id[gid].specification_id not in copied_spec_ids
        for gid in copied_group_ids) or any(
        req_by_id[rid].specification_id not in copied_spec_ids
        for rid in copied_req_ids)

    # Project-root target locations are represented by the target project's
    # first/default specification because D8 requires requirements to live
    # inside a specification. If none exists, a structural target specification
    # is planned and reported as part of the atomic operation.
    if initial_parent_key == "root" and loose_content:
        existing_target_spec = TMRequirementSpecification.query.filter_by(
            project_id=target_project.id).order_by(
            TMRequirementSpecification.order,
            TMRequirementSpecification.title).first()
        if existing_target_spec is not None:
            initial_parent_key = f"spec:existing:{existing_target_spec.id}"
        else:
            initial_parent_key = "spec:planned:target-default"
            plan["specification_items"].append({
                "type": "requirement_specification", "key": "target-default",
                "source": None, "source_id": "", "source_identifier": "",
                "outcome": "copied",
                "note": "default target specification created for project-root copy",
                "existing_target_id": "", "existing_target_identifier": "",
                "title": "Requirements", "scope": "Default requirement specification.",
                "spec_type": TMRequirementSpecificationType.FUNCTIONAL,
                "status": TMRequirementSpecificationStatus.VALID,
                "order": 0, "dependencies": [], "wrapper": True,
            })

    reserved_spec_titles: dict[str, set[str]] = {}
    reserved_group_names: dict[str, set[str]] = {}
    reserved_req_titles: dict[str, set[str]] = {}
    spec_actions: dict[str, tuple[str, str | None]] = {}
    group_actions: dict[str, tuple[str, str | None]] = {}

    # Specifications are top-level objects in the target regardless of the
    # container chosen for loose groups/requirements.
    for spec in [row for row in specs if row.id in copied_spec_ids]:
        key = f"spec:{spec.id}"
        existing = _existing_copy(
            TMRequirementSpecification, target_project.id,
            source_project.code, _spec_source_key(spec))
        outcome, note = "copied", ""
        if existing is not None and options.already_copied == "reuse":
            outcome, note = "reused", "already copied from this source object"
        elif existing is not None and options.already_copied == "skip":
            outcome, note = "skipped", "already copied from this source object"
        elif existing is not None:
            note = "copied before; copy-again option selected"
        title = spec.title
        if outcome == "copied":
            taken = _taken_names(target_project.id, "root", reserved_spec_titles,
                                 lambda pid, _key: _existing_spec_titles(pid))
            title, conflicted, skip = _resolve_name(
                spec.title, taken, options.name_conflict)
            if skip:
                outcome, note = "skipped", "name conflict at target location"
            elif conflicted and options.name_conflict == "suffix":
                note = (note + "; " if note else "") + "renamed because of a target name conflict"
        item = {
            "type": "requirement_specification", "key": key, "source": spec,
            "source_id": spec.id, "source_identifier": _spec_source_key(spec),
            "outcome": outcome, "note": note,
            "existing_target_id": existing.id if existing else "",
            "existing_target_identifier": existing.id if existing else "",
            "title": title if outcome == "copied" else spec.title,
            "scope": spec.scope, "spec_type": spec.type,
            "status": spec.status, "order": spec.order,
            "dependencies": [], "wrapper": False,
        }
        if outcome == "reused":
            item["title"] = existing.title
        plan["specification_items"].append(item)
        spec_actions[spec.id] = (outcome, _target_key(item, "spec"))

    def spec_target_key(spec_id):
        action = spec_actions.get(spec_id)
        if action is not None and action[1] is not None:
            return action[1]
        return initial_parent_key

    for group in _ordered_groups(groups, copied_group_ids):
        key = f"group:{group.id}"
        if group.parent_id in group_actions:
            parent_outcome, parent_target_key = group_actions[group.parent_id]
            inherited_skip = parent_outcome == "skipped"
            parent_key = parent_target_key or initial_parent_key
        elif spec_is_copied(group.specification_id):
            spec_outcome, spec_key = spec_actions.get(
                group.specification_id, ("skipped", None))
            inherited_skip = spec_outcome == "skipped"
            parent_key = spec_key or initial_parent_key
        else:
            inherited_skip = False
            parent_key = initial_parent_key
        existing = _existing_copy(
            TMRequirementGroup, target_project.id,
            source_project.code, _group_source_key(group))
        outcome, note = "copied", ""
        if inherited_skip:
            outcome, note = "skipped", "ancestor container was skipped"
        elif existing is not None and options.already_copied == "reuse":
            outcome, note = "reused", "already copied from this source object"
        elif existing is not None and options.already_copied == "skip":
            outcome, note = "skipped", "already copied from this source object"
        elif existing is not None:
            note = "copied before; copy-again option selected"
        if outcome == "copied":
            taken = _taken_names(target_project.id, parent_key,
                                 reserved_group_names,
                                 _existing_group_names)
            name, conflicted, skip = _resolve_name(
                group.name, taken, options.name_conflict)
            if skip:
                outcome, note = "skipped", "name conflict at target location"
            else:
                item_name = name
                if conflicted and options.name_conflict == "suffix":
                    note = (note + "; " if note else "") + "renamed because of a target name conflict"
        else:
            item_name = existing.name if existing is not None and outcome == "reused" else group.name
        item = {
            "type": "requirement_group", "key": key, "source": group,
            "source_id": group.id, "source_identifier": _group_source_key(group),
            "parent_key": parent_key, "outcome": outcome, "note": note,
            "existing_target_id": existing.id if existing else "",
            "existing_target_identifier": existing.id if existing else "",
            "name": item_name, "order": group.order,
            "dependencies": [], "wrapper": False,
        }
        plan["group_items"].append(item)
        group_actions[group.id] = (outcome, _target_key(item, "group"))

    ordered_requirements = [row for row in requirements if row.id in copied_req_ids]
    ordered_requirements.sort(key=lambda row: (row.order, row.identifier))
    requirement_actions: dict[str, tuple[str, str | None]] = {}
    keyword_state: dict[str, bool] = {}
    for req in ordered_requirements:
        if req.group_id in group_actions:
            parent_outcome, parent_target_key = group_actions[req.group_id]
            inherited_skip = parent_outcome == "skipped"
            parent_key = parent_target_key or initial_parent_key
        elif spec_is_copied(req.specification_id):
            spec_outcome, spec_key = spec_actions.get(
                req.specification_id, ("skipped", None))
            inherited_skip = spec_outcome == "skipped"
            parent_key = spec_key or initial_parent_key
        else:
            inherited_skip = False
            parent_key = initial_parent_key
        existing = _existing_copy(
            TMRequirement, target_project.id, source_project.code,
            req.identifier)
        outcome, note = "copied", ""
        if inherited_skip:
            outcome, note = "skipped", "containing group or specification was skipped"
        elif existing is not None and options.already_copied == "reuse":
            outcome, note = "reused", "already copied from this source object"
        elif existing is not None and options.already_copied == "skip":
            outcome, note = "skipped", "already copied from this source object"
        elif existing is not None:
            note = "copied before; copy-again option selected"
        version = req.version_row()
        title = version.title if version else req.identifier
        item_title = title
        if outcome == "copied":
            taken = _taken_names(target_project.id, parent_key,
                                 reserved_req_titles,
                                 _existing_requirement_titles)
            item_title, conflicted, skip = _resolve_name(
                title, taken, options.name_conflict)
            if skip:
                outcome, note = "skipped", "name conflict at target location"
            elif conflicted and options.name_conflict == "suffix":
                note = (note + "; " if note else "") + "renamed because of a target name conflict"
        owner, owner_deps = _owner_dependency(req, target_project, user)
        item = {
            "type": "requirement", "key": f"req:{req.id}", "source": req,
            "source_id": req.id, "source_identifier": req.identifier,
            "parent_key": parent_key, "outcome": outcome, "note": note,
            "existing_target_id": existing.id if existing else "",
            "existing_target_identifier": existing.identifier if existing else "",
            "title": item_title if outcome == "copied" else title,
            "req_type": req.type, "status": req.status,
            "priority": req.priority, "owner": owner,
            "external_ref": req.external_ref, "order": req.order,
            "dependencies": [], "wrapper": False,
        }
        if outcome == "copied":
            item["dependencies"] = (
                _attachment_dependencies(
                    "requirement", req.id, options.copy_attachments)
                + _custom_field_dependencies(
                    "requirement", req.id, target_project,
                    options.enable_custom_fields)
                + _requirement_keyword_dependencies(
                    req, target_project, options.keyword_missing,
                    keyword_state)
                + owner_deps)
        plan["requirement_items"].append(item)
        requirement_actions[req.id] = (outcome, _target_key(item, "spec"))

    def requirement_available(req_id):
        action = requirement_actions.get(req_id)
        return action is not None and action[0] in ("copied", "reused")

    reused_requirement_targets = {
        item["source_id"]: item["existing_target_id"]
        for item in plan["requirement_items"]
        if item["outcome"] == "reused" and item["existing_target_id"]}

    # REQ-11 relations are copied when both endpoints belong to the same
    # operation; outside endpoints follow the CPY-46 exact-title option.
    relations = TMRequirementRelation.query.filter_by(
        project_id=source_project.id).all()
    for rel in relations:
        left_in = rel.requirement_id in copied_req_ids
        right_in = rel.related_requirement_id in copied_req_ids
        if not left_in and not right_in:
            continue
        left = db.session.get(TMRequirement, rel.requirement_id)
        right = db.session.get(TMRequirement, rel.related_requirement_id)
        left_target = ""
        right_target = ""
        missing = []
        for endpoint, inside, target_attr in (
                (left, left_in, "left"), (right, right_in, "right")):
            if inside:
                if not requirement_available(endpoint.id):
                    missing.append(f"{endpoint.identifier} is not copied or reused")
                    continue
                reused_id = reused_requirement_targets.get(endpoint.id, "")
                if reused_id:
                    if target_attr == "left":
                        left_target = reused_id
                    else:
                        right_target = reused_id
                continue
            matched = _title_matched_requirement(endpoint, target_project) \
                if options.match_links_by_title else None
            if matched is not None:
                if target_attr == "left":
                    left_target = matched.id
                else:
                    right_target = matched.id
            else:
                missing.append(
                    f"{endpoint.identifier} is outside the copied object set"
                    + (" and has no unambiguous exact-title match"
                       if options.match_links_by_title else ""))
        outcome = "copied"
        note = "relation will be re-created among copied objects"
        if missing:
            outcome = "dropped"
            note = "; ".join(missing)
        elif left_target and right_target and _find_relation(
                target_project, left_target, right_target,
                rel.relation_type) is not None:
            outcome = "reused"
            note = "relation already exists in target"
        source_label = f"{left.identifier}->{right.identifier}:{rel.relation_type.value}"
        plan["relation_items"].append({
            "type": "requirement_relation", "source_id": rel.id,
            "source_identifier": source_label,
            "left_source_id": rel.requirement_id,
            "right_source_id": rel.related_requirement_id,
            "left_target_id": left_target, "right_target_id": right_target,
            "relation_type": rel.relation_type,
            "outcome": outcome, "note": note,
        })

    # CPY-74: optionally copy every test case covering any selected
    # requirement. Coverage rows are centrally planned here rather than in the
    # embedded case plan because links must connect objects of this same run.
    if options.copy_covering_cases:
        covering_links = [link for link in TMReqCaseLink.query.all()
                          if link.requirement_id in copied_req_ids]
        case_ids = []
        for link in covering_links:
            if link.case_id not in case_ids:
                case_ids.append(link.case_id)
        cases = [db.session.get(TMTestCase, cid) for cid in case_ids]
        case_ids = [case.id for case in cases
                    if case is not None and case.project_id == source_project.id]
        if case_ids:
            case_raw = dict(raw_options or {})
            case_raw["target_suite_id"] = options.covering_target_suite_id or ""
            case_raw["include_cases"] = "1"
            case_raw["wrapper_suite"] = "0"
            case_plan = build_spec_copy_plan(
                user, source_project, target_project, [], case_ids, case_raw)
            if case_plan["errors"]:
                plan["errors"].extend(
                    f"Covering test cases: {error}" for error in case_plan["errors"])
            else:
                # Requirement coverage is recreated below. Remove the generic
                # outside-operation drops so the report contains one precise
                # coverage outcome per source link rather than duplicates.
                for item in case_plan["case_items"]:
                    item["dependencies"] = [
                        dep for dep in item["dependencies"]
                        if dep["type"] != "coverage_link"]
                requirement_keyword_copies = {
                    dep.get("keyword_name", "")
                    for item in plan["requirement_items"]
                    for dep in item.get("dependencies", [])
                    if dep["type"] == "keyword" and dep["outcome"] == "copied"}
                for item in case_plan["case_items"]:
                    for dep in item.get("dependencies", []):
                        if dep["type"] == "keyword" and dep["outcome"] == "copied"                                 and dep.get("keyword_name", "") in requirement_keyword_copies:
                            dep["outcome"] = "reused"
                            dep["note"] = "created earlier in this copy run"
                if not options.covering_target_suite_id:
                    first_spec = next(
                        (item for item in plan["specification_items"]
                         if item.get("source_id")), None)
                    if first_spec is not None:
                        base = first_spec["source"].title
                    else:
                        first_req = next(
                            (req_by_id[rid] for rid in sorted(copied_req_ids)
                             if rid in req_by_id), None)
                        source_spec = (spec_by_id.get(first_req.specification_id)
                                       if first_req is not None else None)
                        base = (source_spec.title if source_spec is not None
                                else f"{source_project.code} copied covering cases")
                    taken = {row.name for row in TMSuite.query.filter_by(
                        project_id=target_project.id, parent_id=None).all()}
                    suite_name, _conflicted, skip = _resolve_name(
                        f"{base} covering cases"[:255], taken,
                        options.name_conflict)
                    if skip:
                        plan["errors"].append(
                            "The generated covering-case suite conflicts at the target location.")
                    else:
                        wrapper = {
                            "type": "suite", "key": "covering-suite",
                            "source": None, "source_id": "",
                            "source_identifier": "", "parent_key": "root",
                            "outcome": "copied",
                            "note": "suite created for covering test cases",
                            "existing_target_id": "",
                            "existing_target_identifier": "",
                            "name": suite_name, "description": "",
                            "details": "", "order": 0,
                            "dependencies": [], "wrapper": True,
                        }
                        case_plan["suite_items"].insert(0, wrapper)
                        for item in case_plan["case_items"]:
                            if item["parent_key"] == "root":
                                item["parent_key"] = "planned:covering-suite"
                plan["case_plan"] = case_plan

                case_actions = {
                    item["source_id"]: item["outcome"]
                    for item in case_plan["case_items"]}
                reused_case_targets = {
                    item["source_id"]: item["existing_target_id"]
                    for item in case_plan["case_items"]
                    if item["outcome"] == "reused" and item["existing_target_id"]}
                all_links = [link for link in TMReqCaseLink.query.all()
                             if link.case_id in case_ids]
                for link in all_links:
                    req = db.session.get(TMRequirement, link.requirement_id)
                    case = db.session.get(TMTestCase, link.case_id)
                    if req is None or case is None:
                        continue
                    req_in = req.id in copied_req_ids
                    req_target = ""
                    missing = []
                    if req_in:
                        if not requirement_available(req.id):
                            missing.append(f"{req.identifier} is not copied or reused")
                        else:
                            req_target = reused_requirement_targets.get(req.id, "")
                    else:
                        matched = _title_matched_requirement(req, target_project) \
                            if options.match_links_by_title else None
                        if matched is not None:
                            req_target = matched.id
                        else:
                            missing.append(
                                f"{req.identifier} is outside the copied object set"
                                + (" and has no unambiguous exact-title match"
                                   if options.match_links_by_title else ""))
                    if case_actions.get(case.id) not in ("copied", "reused"):
                        missing.append(f"{case.identifier} is not copied or reused")
                    outcome = "copied"
                    note = "coverage link will be re-created among copied objects"
                    if missing:
                        outcome = "dropped"
                        note = "; ".join(missing)
                    else:
                        reused_case_id = reused_case_targets.get(case.id, "")
                        if req_target and reused_case_id and \
                                TMReqCaseLink.query.filter_by(
                                    requirement_id=req_target,
                                    case_id=reused_case_id).first() is not None:
                            outcome = "reused"
                            note = "coverage link already exists in target"
                    plan["coverage_items"].append({
                        "type": "coverage_link", "source_id": f"{link.requirement_id}:{link.case_id}",
                        "source_identifier": f"{case.identifier}->{req.identifier}",
                        "source_requirement_id": link.requirement_id,
                        "source_case_id": link.case_id,
                        "target_requirement_id": req_target,
                        "outcome": outcome, "note": note,
                    })

    selected_count = (len(copied_spec_ids) + len(copied_group_ids)
                      + len(copied_req_ids))
    if plan["case_plan"] is not None:
        selected_count += len(plan["case_plan"]["case_items"])
    if selected_count > _copy_max_objects():
        plan["errors"].append(
            f"The selection contains {selected_count} objects, above the "
            f"configured maximum of {_copy_max_objects()} — split the selection.")

    if options.invalid_policy == "atomic":
        skipped = [item for item in (plan["specification_items"]
                                     + plan["group_items"]
                                     + plan["requirement_items"])
                   if item.get("source_id") and item["outcome"] == "skipped"]
        if skipped:
            plan["errors"].append(
                "Atomic copy cannot complete every selected object; choose "
                "'copy valid items, skip the rest' or adjust the copy options.")

    plan["counts"] = _summarize_requirement_plan(plan)
    plan["object_count"] = selected_count
    return plan


def _resolve_requirement_parent(parent_key, created_spec_keys, created_group_keys):
    container, existence, value = _group_parent_parts(parent_key)
    if existence == "planned":
        if container == "spec":
            return created_spec_keys.get(value), None
        group_id = created_group_keys.get(value)
        group = db.session.get(TMRequirementGroup, group_id) if group_id else None
        return (group.specification_id if group else None), group_id
    if existence == "existing":
        if container == "spec":
            return value, None
        group = db.session.get(TMRequirementGroup, value)
        return (group.specification_id if group else None), value
    return None, None


def _copy_requirement_versions(source_req, new_req, user, options,
                               attachment_map, title_override=""):
    versions = _copied_req_versions(source_req, options.version_mode)
    full = options.version_mode == "full"
    for source_version in versions:
        number = source_version.version if full else 1
        if full:
            change_note = source_version.change_note
        else:
            change_note = (f"Copied from {source_req.identifier} "
                           f"v{source_version.version}")
        author = source_version.author if options.keep_original_author else user.username
        title = (title_override if title_override and
                 number == new_req.current_version else source_version.title)
        db.session.add(TMRequirementVersion(
            requirement_id=new_req.id, version=number,
            title=_remap_attachment_refs(title, attachment_map),
            description=_remap_attachment_refs(
                source_version.description, attachment_map),
            author=author, change_note=change_note))


def _execute_requirement_copy_items(plan, run, written_files):
    source_project = plan["source_project"]
    target_project = plan["target_project"]
    user = plan["user"]
    options: NormalizedCopyOptions = plan["normalized_options"]
    created_spec_keys: dict[str, str] = {}
    created_group_keys: dict[str, str] = {}
    specification_map: dict[str, TMRequirementSpecification] = {}
    group_map: dict[str, TMRequirementGroup] = {}
    requirement_map: dict[str, TMRequirement] = {}
    keyword_map: dict[str, object] = {}

    for item in plan["specification_items"]:
        if item["outcome"] == "copied":
            source = item["source"]
            spec = TMRequirementSpecification(
                project_id=target_project.id, title=item["title"][:255],
                scope=item["scope"], type=item["spec_type"],
                status=(item["status"] if options.status_mode == "keep"
                        or source is None
                        else TMRequirementSpecificationStatus.DRAFT),
                order=item["order"], created_by=user.username)
            db.session.add(spec)
            db.session.flush()
            created_spec_keys[item["key"]] = spec.id
            if source is not None:
                specification_map[source.id] = spec
                if options.keep_origin:
                    _set_origin(spec, source_project, _spec_source_key(source),
                                None, user, run)
            _append_copy_item(
                run, "requirement_specification", item["source_identifier"],
                item["source_id"], spec.id, spec.id, "copied", item["note"])
        elif item["outcome"] == "reused":
            existing = db.session.get(
                TMRequirementSpecification, item["existing_target_id"])
            if existing is not None:
                specification_map[item["source_id"]] = existing
            _append_copy_item(
                run, "requirement_specification", item["source_identifier"],
                item["source_id"], item["existing_target_identifier"],
                item["existing_target_id"], "reused", item["note"])
        else:
            _append_copy_item(
                run, "requirement_specification", item["source_identifier"],
                item["source_id"], "", "", "skipped", item["note"])

    for item in plan["group_items"]:
        if item["outcome"] == "copied":
            spec_id, parent_group_id = _resolve_requirement_parent(
                item["parent_key"], created_spec_keys, created_group_keys)
            source = item["source"]
            group = TMRequirementGroup(
                project_id=target_project.id, specification_id=spec_id,
                parent_id=parent_group_id, name=item["name"][:255],
                order=item["order"])
            db.session.add(group)
            db.session.flush()
            created_group_keys[item["key"]] = group.id
            group_map[source.id] = group
            if options.keep_origin:
                _set_origin(group, source_project, _group_source_key(source),
                            None, user, run)
            _append_copy_item(
                run, "requirement_group", item["source_identifier"],
                item["source_id"], group.id, group.id, "copied", item["note"])
        elif item["outcome"] == "reused":
            existing = db.session.get(TMRequirementGroup,
                                      item["existing_target_id"])
            if existing is not None:
                created_group_keys[item["key"]] = existing.id
                group_map[item["source_id"]] = existing
            _append_copy_item(
                run, "requirement_group", item["source_identifier"],
                item["source_id"], item["existing_target_identifier"],
                item["existing_target_id"], "reused", item["note"])
        else:
            _append_copy_item(
                run, "requirement_group", item["source_identifier"],
                item["source_id"], "", "", "skipped", item["note"])

    for item in plan["requirement_items"]:
        if item["outcome"] == "copied":
            spec_id, group_id = _resolve_requirement_parent(
                item["parent_key"], created_spec_keys, created_group_keys)
            source = item["source"]
            req = TMRequirement(
                project_id=target_project.id, specification_id=spec_id,
                group_id=group_id, type=item["req_type"],
                status=(item["status"] if options.status_mode == "keep"
                        else TMRequirementStatus.DRAFT),
                priority=item["priority"], owner=item["owner"],
                external_ref=item["external_ref"],
                current_version=(source.current_version
                                 if options.version_mode == "full" else 1),
                order=item["order"], created_by=user.username)
            req.identifier = target_project.next_identifier("REQ")
            db.session.add(req)
            db.session.flush()
            requirement_map[source.id] = req
            if options.keep_origin:
                _set_origin(req, source_project, source.identifier,
                            source.current_version, user, run)
            attachment_map: dict[str, str] = {}
            _process_dependencies(
                item["dependencies"], target_project, "requirement", req.id,
                user, run, written_files, keyword_map, attachment_map)
            _copy_requirement_versions(
                source, req, user, options, attachment_map,
                title_override=item["title"])
            _append_copy_item(
                run, "requirement", source.identifier, source.id,
                req.identifier, req.id, "copied", item["note"])
        elif item["outcome"] == "reused":
            existing = db.session.get(TMRequirement,
                                      item["existing_target_id"])
            if existing is not None:
                requirement_map[item["source_id"]] = existing
            _append_copy_item(
                run, "requirement", item["source_identifier"],
                item["source_id"], item["existing_target_identifier"],
                item["existing_target_id"], "reused", item["note"])
        else:
            _append_copy_item(
                run, "requirement", item["source_identifier"],
                item["source_id"], "", "", "skipped", item["note"])

    return {"specifications": specification_map, "groups": group_map,
            "requirements": requirement_map}


def _find_relation(target_project, left_id, right_id, relation_type):
    existing = TMRequirementRelation.query.filter_by(
        project_id=target_project.id, requirement_id=left_id,
        related_requirement_id=right_id, relation_type=relation_type).first()
    if existing is None and relation_type in (
            TMRequirementRelationType.RELATED,
            TMRequirementRelationType.DUPLICATE):
        existing = TMRequirementRelation.query.filter_by(
            project_id=target_project.id, requirement_id=right_id,
            related_requirement_id=left_id,
            relation_type=relation_type).first()
    return existing


def _execute_relation_items(plan, run, requirement_map):
    target_project = plan["target_project"]
    user = plan["user"]
    for item in plan["relation_items"]:
        outcome = item["outcome"]
        note = item["note"]
        new_identifier = ""
        new_object_id = ""
        if outcome == "copied":
            left = requirement_map.get(item["left_source_id"])
            right = requirement_map.get(item["right_source_id"])
            if left is None and item.get("left_target_id"):
                left = db.session.get(TMRequirement, item["left_target_id"])
            if right is None and item.get("right_target_id"):
                right = db.session.get(TMRequirement, item["right_target_id"])
            if left is None or right is None or \
                    left.project_id != target_project.id or \
                    right.project_id != target_project.id:
                outcome, note = "dropped", "a relation endpoint is unavailable in the target"
            else:
                existing = _find_relation(target_project, left.id, right.id,
                                          item["relation_type"])
                if existing is not None:
                    outcome = "reused"
                    note = "relation already exists in target"
                    new_identifier = f"{left.identifier}->{right.identifier}:{item['relation_type'].value}"
                    new_object_id = existing.id
                else:
                    rel = TMRequirementRelation(
                        project_id=target_project.id, requirement_id=left.id,
                        related_requirement_id=right.id,
                        relation_type=item["relation_type"],
                        created_by=user.username)
                    db.session.add(rel)
                    db.session.flush()
                    new_identifier = f"{left.identifier}->{right.identifier}:{item['relation_type'].value}"
                    new_object_id = rel.id
        _append_copy_item(run, "requirement_relation",
                          item["source_identifier"], item["source_id"],
                          new_identifier, new_object_id, outcome, note)


def _execute_coverage_items(plan, run, requirement_map, case_map):
    target_project = plan["target_project"]
    for item in plan["coverage_items"]:
        outcome = item["outcome"]
        note = item["note"]
        new_identifier = ""
        new_object_id = ""
        if outcome == "copied":
            req = requirement_map.get(item["source_requirement_id"])
            case = case_map.get(item["source_case_id"])
            if req is None and item.get("target_requirement_id"):
                req = db.session.get(TMRequirement,
                                     item["target_requirement_id"])
            if req is None or case is None or \
                    req.project_id != target_project.id or \
                    case.project_id != target_project.id:
                outcome, note = "dropped", "a coverage endpoint is unavailable in the target"
            else:
                existing = TMReqCaseLink.query.filter_by(
                    requirement_id=req.id, case_id=case.id).first()
                new_identifier = f"{case.identifier}->{req.identifier}"
                if existing is not None:
                    outcome = "reused"
                    note = "coverage link already exists in target"
                    new_object_id = existing.requirement_id + ":" + existing.case_id
                else:
                    db.session.add(TMReqCaseLink(
                        requirement_id=req.id, case_id=case.id,
                        requirement_version=req.current_version))
                    db.session.flush()
                    new_object_id = req.id + ":" + case.id
        _append_copy_item(run, "coverage_link", item["source_identifier"],
                          item["source_id"], new_identifier, new_object_id,
                          outcome, note)


def execute_requirement_copy(plan, existing_run=None, cancel_checker=None) -> TMCopyRun:
    """Execute a confirmed requirement dry-run plan atomically."""
    if plan.get("errors"):
        raise CopyValidationError("; ".join(plan["errors"]))

    def worker(run, written_files):
        maps = _execute_requirement_copy_items(plan, run, written_files)
        case_map = {}
        if plan.get("case_plan") is not None:
            spec_maps = _execute_spec_copy_items(
                plan["case_plan"], run, written_files)
            case_map = spec_maps["cases"]
        _execute_relation_items(plan, run, maps["requirements"])
        _execute_coverage_items(plan, run, maps["requirements"], case_map)

    return _execute_atomic_copy(
        plan, "requirements", worker, existing_run=existing_run,
        cancel_checker=cancel_checker)
