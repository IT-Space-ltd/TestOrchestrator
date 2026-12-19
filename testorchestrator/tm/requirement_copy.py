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
                          include_project_templates_in_plan,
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

ALREADY_COPIED_REASON = "already copied from this source object"
COPY_AGAIN_REASON = "copied before; copy-again option selected"
NAME_CONFLICT_REASON = "name conflict at target location"
RENAMED_CONFLICT_REASON = "renamed because of a target name conflict"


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


class RequirementCopyPlanner:
    """Dry-run planner for requirement copy operations."""

    def __init__(self, user, source_project, target_project,
                 specification_ids, group_ids, requirement_ids, raw_options):
        self.user = user
        self.source_project = source_project
        self.target_project = target_project
        self.raw_options = raw_options
        self.options = normalize_options(
            raw_options, source_project.id == target_project.id)
        self.plan = {
            "source_project": source_project, "target_project": target_project,
            "user": user, "options": self.options.as_dict(),
            "normalized_options": self.options,
            "specification_items": [], "group_items": [], "requirement_items": [],
            "relation_items": [], "coverage_items": [], "case_plan": None,
            "errors": [], "counts": {},
        }
        self.explicit_spec_ids = list(dict.fromkeys(
            x for x in (specification_ids or []) if x))
        self.explicit_group_ids = list(dict.fromkeys(
            x for x in (group_ids or []) if x))
        self.explicit_req_ids = list(dict.fromkeys(
            x for x in (requirement_ids or []) if x))
        self.specs = []
        self.groups = []
        self.requirements = []
        self.spec_by_id = {}
        self.group_by_id = {}
        self.req_by_id = {}
        self.target_spec = None
        self.target_group = None
        self.initial_parent_key = "root"
        self.copied_spec_ids = set()
        self.copied_group_ids = set()
        self.copied_req_ids = set()
        self.children = {}
        self.reserved_spec_titles: dict[str, set[str]] = {}
        self.reserved_group_names: dict[str, set[str]] = {}
        self.reserved_req_titles: dict[str, set[str]] = {}
        self.spec_actions: dict[str, tuple[str, str | None]] = {}
        self.group_actions: dict[str, tuple[str, str | None]] = {}
        self.requirement_actions: dict[str, tuple[str, str | None]] = {}
        self.keyword_state: dict[str, bool] = {}
        self.reused_requirement_targets = {}

    def _validate_basic(self):
        if self.target_project.status != TMProjectStatus.ACTIVE:
            self.plan["errors"].append("The target project must be Active.")
            return False
        if not self.target_project.opt_requirements:
            self.plan["errors"].append("Requirements are disabled in the target project.")
            return False
        if self.options.enable_custom_fields and not can(
                self.user, self.target_project, "project.edit"):
            self.plan["errors"].append(
                "Only Admin or Test Manager users may enable missing custom "
                "fields in the target project.")
            return False
        if not self.explicit_spec_ids and not self.explicit_group_ids \
                and not self.explicit_req_ids:
            self.plan["errors"].append("Select at least one requirement specification, group or requirement.")
            return False
        return True

    def _load_source_rows(self):
        self.specs = TMRequirementSpecification.query.filter_by(
            project_id=self.source_project.id).order_by(
            TMRequirementSpecification.order,
            TMRequirementSpecification.title).all()
        self.groups = TMRequirementGroup.query.filter_by(
            project_id=self.source_project.id).all()
        self.requirements = TMRequirement.query.filter_by(
            project_id=self.source_project.id).all()
        self.spec_by_id = {row.id: row for row in self.specs}
        self.group_by_id = {row.id: row for row in self.groups}
        self.req_by_id = {row.id: row for row in self.requirements}

    def _validate_source_rows(self):
        if any(sid not in self.spec_by_id for sid in self.explicit_spec_ids):
            self.plan["errors"].append("Some selected requirement specifications no longer exist.")
        if any(gid not in self.group_by_id for gid in self.explicit_group_ids):
            self.plan["errors"].append("Some selected requirement groups no longer exist.")
        if any(rid not in self.req_by_id for rid in self.explicit_req_ids):
            self.plan["errors"].append("Some selected requirements no longer exist.")
        return not self.plan["errors"]

    def _validate_target_container(self):
        # Validate the target container. Root means the target project's default
        # specification for loose groups/requirements; copied specifications
        # themselves always become top-level target specifications.
        if self.options.target_specification_id:
            self.target_spec = db.session.get(
                TMRequirementSpecification, self.options.target_specification_id)
            if self.target_spec is None or \
                    self.target_spec.project_id != self.target_project.id:
                self.plan["errors"].append("Target requirement specification is not in the target project.")
                return False
        if self.options.target_group_id:
            self.target_group = db.session.get(TMRequirementGroup, self.options.target_group_id)
            if self.target_group is None or \
                    self.target_group.project_id != self.target_project.id:
                self.plan["errors"].append("Target requirement group is not in the target project.")
                return False
            if self.target_spec is not None and \
                    self.target_group.specification_id != self.target_spec.id:
                self.plan["errors"].append("Target group does not belong to the selected target specification.")
                return False
        if self.target_group is not None:
            self.initial_parent_key = f"group:existing:{self.target_group.id}"
        elif self.target_spec is not None:
            self.initial_parent_key = f"spec:existing:{self.target_spec.id}"
        else:
            self.initial_parent_key = "root"
        return True

    def _include_group_tree(self, group_id):
        if group_id in self.copied_group_ids:
            return
        self.copied_group_ids.add(group_id)
        for child in self.children.get(group_id, []):
            self._include_group_tree(child.id)

    def _expand_selection(self):
        self.copied_spec_ids = set(self.explicit_spec_ids)
        self.copied_group_ids = set()
        self.copied_req_ids = set(self.explicit_req_ids)
        self.children: dict[str | None, list[TMRequirementGroup]] = {}
        for group in self.groups:
            self.children.setdefault(group.parent_id, []).append(group)
        for spec_id in self.copied_spec_ids:
            for group in self.groups:
                if group.specification_id == spec_id:
                    self._include_group_tree(group.id)
        for group_id in self.explicit_group_ids:
            self._include_group_tree(group_id)
        for req in self.requirements:
            if req.specification_id in self.copied_spec_ids or \
                    req.group_id in self.copied_group_ids:
                self.copied_req_ids.add(req.id)

    def _spec_is_copied(self, spec_id):
        return spec_id in self.copied_spec_ids

    def _loose_content(self):
        return any(
            self.group_by_id[gid].specification_id not in self.copied_spec_ids
            for gid in self.copied_group_ids) or any(
            self.req_by_id[rid].specification_id not in self.copied_spec_ids
            for rid in self.copied_req_ids)

    def _apply_default_target_container(self):
        # Project-root target locations are represented by the target project's
        # first/default specification because D8 requires requirements to live
        # inside a specification. If none exists, a structural target specification
        # is planned and reported as part of the atomic operation.
        if self.initial_parent_key != "root" or not self._loose_content():
            return
        existing_target_spec = TMRequirementSpecification.query.filter_by(
            project_id=self.target_project.id).order_by(
            TMRequirementSpecification.order,
            TMRequirementSpecification.title).first()
        if existing_target_spec is not None:
            self.initial_parent_key = f"spec:existing:{existing_target_spec.id}"
            return
        self.initial_parent_key = "spec:planned:target-default"
        self.plan["specification_items"].append({
            "type": "requirement_specification", "key": "target-default",
            "source": None, "source_id": "", "source_identifier": "",
            "outcome": "copied",
            "note": "default target specification created for project-root copy",
            "existing_target_id": "", "existing_target_identifier": "",
            "title": "Requirements", "scope": "Default requirement specification.",
            "acceptance_criteria": "",
            "spec_type": TMRequirementSpecificationType.FUNCTIONAL,
            "status": TMRequirementSpecificationStatus.VALID,
            "order": 0, "dependencies": [], "wrapper": True,
        })

    def _object_copy_outcome(self, existing):
        if existing is not None and self.options.already_copied == "reuse":
            return "reused", ALREADY_COPIED_REASON
        if existing is not None and self.options.already_copied == "skip":
            return "skipped", ALREADY_COPIED_REASON
        if existing is not None:
            return "copied", COPY_AGAIN_REASON
        return "copied", ""

    def _resolve_copy_name(self, desired, taken, outcome, note):
        if outcome != "copied":
            return desired, outcome, note
        name, conflicted, skip = _resolve_name(
            desired, taken, self.options.name_conflict)
        if skip:
            return name, "skipped", NAME_CONFLICT_REASON
        if conflicted and self.options.name_conflict == "suffix":
            note = (note + "; " if note else "") + RENAMED_CONFLICT_REASON
        return name, outcome, note

    def _plan_specification_item(self, spec):
        key = f"spec:{spec.id}"
        existing = _existing_copy(
            TMRequirementSpecification, self.target_project.id,
            self.source_project.code, _spec_source_key(spec))
        outcome, note = self._object_copy_outcome(existing)
        title = spec.title
        if outcome == "copied":
            taken = _taken_names(
                self.target_project.id, "root", self.reserved_spec_titles,
                lambda pid, _key: _existing_spec_titles(pid))
            title, outcome, note = self._resolve_copy_name(
                spec.title, taken, outcome, note)
        item = {
            "type": "requirement_specification", "key": key, "source": spec,
            "source_id": spec.id, "source_identifier": _spec_source_key(spec),
            "outcome": outcome, "note": note,
            "existing_target_id": existing.id if existing else "",
            "existing_target_identifier": existing.id if existing else "",
            "title": title if outcome == "copied" else spec.title,
            "scope": spec.scope,
            "acceptance_criteria": spec.acceptance_criteria,
            "spec_type": spec.type,
            "status": spec.status, "order": spec.order,
            "dependencies": (_attachment_dependencies(
                "requirement_specification", spec.id,
                self.options.copy_attachments)
                if outcome == "copied" else []),
            "wrapper": False,
        }
        if outcome == "reused":
            item["title"] = existing.title
        self.plan["specification_items"].append(item)
        self.spec_actions[spec.id] = (outcome, _target_key(item, "spec"))

    def _plan_specifications(self):
        # Specifications are top-level objects in the target regardless of the
        # container chosen for loose groups/requirements.
        for spec in [row for row in self.specs if row.id in self.copied_spec_ids]:
            self._plan_specification_item(spec)

    def _group_parent_state(self, group):
        if group.parent_id in self.group_actions:
            parent_outcome, parent_target_key = self.group_actions[group.parent_id]
            return parent_target_key or self.initial_parent_key, \
                parent_outcome == "skipped"
        if self._spec_is_copied(group.specification_id):
            spec_outcome, spec_key = self.spec_actions.get(
                group.specification_id, ("skipped", None))
            return spec_key or self.initial_parent_key, \
                spec_outcome == "skipped"
        return self.initial_parent_key, False

    def _container_copy_outcome(self, existing, inherited_skip, skip_note):
        if inherited_skip:
            return "skipped", skip_note
        return self._object_copy_outcome(existing)

    def _plan_group_item(self, group):
        key = f"group:{group.id}"
        parent_key, inherited_skip = self._group_parent_state(group)
        existing = _existing_copy(
            TMRequirementGroup, self.target_project.id,
            self.source_project.code, _group_source_key(group))
        outcome, note = self._container_copy_outcome(
            existing, inherited_skip, "ancestor container was skipped")
        item_name = existing.name if existing is not None and outcome == "reused" else group.name
        if outcome == "copied":
            taken = _taken_names(self.target_project.id, parent_key,
                                 self.reserved_group_names,
                                 _existing_group_names)
            item_name, outcome, note = self._resolve_copy_name(
                group.name, taken, outcome, note)
        item = {
            "type": "requirement_group", "key": key, "source": group,
            "source_id": group.id, "source_identifier": _group_source_key(group),
            "parent_key": parent_key, "outcome": outcome, "note": note,
            "existing_target_id": existing.id if existing else "",
            "existing_target_identifier": existing.id if existing else "",
            "name": item_name, "order": group.order,
            "dependencies": [], "wrapper": False,
        }
        self.plan["group_items"].append(item)
        self.group_actions[group.id] = (outcome, _target_key(item, "group"))

    def _plan_groups(self):
        for group in _ordered_groups(self.groups, self.copied_group_ids):
            self._plan_group_item(group)

    def _requirement_parent_state(self, req):
        if req.group_id in self.group_actions:
            parent_outcome, parent_target_key = self.group_actions[req.group_id]
            return parent_target_key or self.initial_parent_key, \
                parent_outcome == "skipped"
        if self._spec_is_copied(req.specification_id):
            spec_outcome, spec_key = self.spec_actions.get(
                req.specification_id, ("skipped", None))
            return spec_key or self.initial_parent_key, \
                spec_outcome == "skipped"
        return self.initial_parent_key, False

    def _requirement_dependencies(self, req, owner_deps):
        return (_attachment_dependencies(
            "requirement", req.id, self.options.copy_attachments)
            + _custom_field_dependencies(
                "requirement", req.id, self.target_project,
                self.options.enable_custom_fields)
            + _requirement_keyword_dependencies(
                req, self.target_project, self.options.keyword_missing,
                self.keyword_state)
            + owner_deps)

    def _plan_requirement_item(self, req):
        parent_key, inherited_skip = self._requirement_parent_state(req)
        existing = _existing_copy(
            TMRequirement, self.target_project.id, self.source_project.code,
            req.identifier)
        outcome, note = self._container_copy_outcome(
            existing, inherited_skip,
            "containing group or specification was skipped")
        version = req.version_row()
        title = version.title if version else req.identifier
        item_title = title
        if outcome == "copied":
            taken = _taken_names(self.target_project.id, parent_key,
                                 self.reserved_req_titles,
                                 _existing_requirement_titles)
            item_title, outcome, note = self._resolve_copy_name(
                title, taken, outcome, note)
        owner, owner_deps = _owner_dependency(req, self.target_project, self.user)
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
            item["dependencies"] = self._requirement_dependencies(req, owner_deps)
        self.plan["requirement_items"].append(item)
        self.requirement_actions[req.id] = (outcome, _target_key(item, "spec"))

    def _plan_requirements(self):
        ordered_requirements = [row for row in self.requirements
                                if row.id in self.copied_req_ids]
        ordered_requirements.sort(key=lambda row: (row.order, row.identifier))
        for req in ordered_requirements:
            self._plan_requirement_item(req)
        self.reused_requirement_targets = {
            item["source_id"]: item["existing_target_id"]
            for item in self.plan["requirement_items"]
            if item["outcome"] == "reused" and item["existing_target_id"]}

    def _requirement_available(self, req_id):
        action = self.requirement_actions.get(req_id)
        return action is not None and action[0] in ("copied", "reused")

    def _inside_relation_endpoint(self, endpoint, target_attr,
                                  left_target, right_target, missing):
        if not self._requirement_available(endpoint.id):
            missing.append(f"{endpoint.identifier} is not copied or reused")
            return left_target, right_target
        reused_id = self.reused_requirement_targets.get(endpoint.id, "")
        if reused_id:
            if target_attr == "left":
                left_target = reused_id
            else:
                right_target = reused_id
        return left_target, right_target

    def _outside_relation_endpoint(self, endpoint, target_attr,
                                   left_target, right_target, missing):
        matched = _title_matched_requirement(endpoint, self.target_project) \
            if self.options.match_links_by_title else None
        if matched is not None:
            if target_attr == "left":
                left_target = matched.id
            else:
                right_target = matched.id
        else:
            missing.append(
                f"{endpoint.identifier} is outside the copied object set"
                + (" and has no unambiguous exact-title match"
                   if self.options.match_links_by_title else ""))
        return left_target, right_target

    def _relation_endpoint_targets(self, left, right, left_in, right_in):
        left_target = ""
        right_target = ""
        missing = []
        for endpoint, inside, target_attr in (
                (left, left_in, "left"), (right, right_in, "right")):
            if inside:
                left_target, right_target = self._inside_relation_endpoint(
                    endpoint, target_attr, left_target, right_target, missing)
            else:
                left_target, right_target = self._outside_relation_endpoint(
                    endpoint, target_attr, left_target, right_target, missing)
        return left_target, right_target, missing

    def _plan_relation_item(self, rel):
        left_in = rel.requirement_id in self.copied_req_ids
        right_in = rel.related_requirement_id in self.copied_req_ids
        if not left_in and not right_in:
            return
        left = db.session.get(TMRequirement, rel.requirement_id)
        right = db.session.get(TMRequirement, rel.related_requirement_id)
        left_target, right_target, missing = self._relation_endpoint_targets(
            left, right, left_in, right_in)
        outcome = "copied"
        note = "relation will be re-created among copied objects"
        if missing:
            outcome = "dropped"
            note = "; ".join(missing)
        elif left_target and right_target and _find_relation(
                self.target_project, left_target, right_target,
                rel.relation_type) is not None:
            outcome = "reused"
            note = "relation already exists in target"
        source_label = f"{left.identifier}->{right.identifier}:{rel.relation_type.value}"
        self.plan["relation_items"].append({
            "type": "requirement_relation", "source_id": rel.id,
            "source_identifier": source_label,
            "left_source_id": rel.requirement_id,
            "right_source_id": rel.related_requirement_id,
            "left_target_id": left_target, "right_target_id": right_target,
            "relation_type": rel.relation_type,
            "outcome": outcome, "note": note,
        })

    def _plan_relations(self):
        # REQ-11 relations are copied when both endpoints belong to the same
        # operation; outside endpoints follow the CPY-46 exact-title option.
        relations = TMRequirementRelation.query.filter_by(
            project_id=self.source_project.id).all()
        for rel in relations:
            self._plan_relation_item(rel)

    def _covering_case_ids(self):
        covering_links = [link for link in TMReqCaseLink.query.all()
                          if link.requirement_id in self.copied_req_ids]
        case_ids = []
        for link in covering_links:
            if link.case_id not in case_ids:
                case_ids.append(link.case_id)
        cases = [db.session.get(TMTestCase, cid) for cid in case_ids]
        return [case.id for case in cases
                if case is not None and case.project_id == self.source_project.id]

    def _build_covering_case_plan(self, case_ids):
        case_raw = dict(self.raw_options or {})
        case_raw["target_suite_id"] = self.options.covering_target_suite_id or ""
        case_raw["include_cases"] = "1"
        case_raw["wrapper_suite"] = "0"
        return build_spec_copy_plan(
            self.user, self.source_project, self.target_project, [],
            case_ids, case_raw, include_project_templates=False)

    def _deduplicate_covering_dependencies(self, case_plan):
        # Requirement coverage is recreated below. Remove the generic
        # outside-operation drops so the report contains one precise
        # coverage outcome per source link rather than duplicates.
        for item in case_plan["case_items"]:
            item["dependencies"] = [
                dep for dep in item["dependencies"]
                if dep["type"] != "coverage_link"]
        requirement_keyword_copies = {
            dep.get("keyword_name", "")
            for item in self.plan["requirement_items"]
            for dep in item.get("dependencies", [])
            if dep["type"] == "keyword" and dep["outcome"] == "copied"}
        for item in case_plan["case_items"]:
            for dep in item.get("dependencies", []):
                if dep["type"] == "keyword" and dep["outcome"] == "copied" \
                        and dep.get("keyword_name", "") in requirement_keyword_copies:
                    dep["outcome"] = "reused"
                    dep["note"] = "created earlier in this copy run"

    def _covering_suite_base(self):
        first_spec = next(
            (item for item in self.plan["specification_items"]
             if item.get("source_id")), None)
        if first_spec is not None:
            return first_spec["source"].title
        first_req = next(
            (self.req_by_id[rid] for rid in sorted(self.copied_req_ids)
             if rid in self.req_by_id), None)
        source_spec = (self.spec_by_id.get(first_req.specification_id)
                       if first_req is not None else None)
        return (source_spec.title if source_spec is not None
                else f"{self.source_project.code} copied covering cases")

    def _add_covering_suite_wrapper(self, case_plan):
        base = self._covering_suite_base()
        taken = {row.name for row in TMSuite.query.filter_by(
            project_id=self.target_project.id, parent_id=None).all()}
        suite_name, _conflicted, skip = _resolve_name(
            f"{base} covering cases"[:255], taken,
            self.options.name_conflict)
        if skip:
            self.plan["errors"].append(
                "The generated covering-case suite conflicts at the target location.")
            return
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

    def _coverage_requirement_target(self, req, missing):
        req_target = ""
        if req.id in self.copied_req_ids:
            if not self._requirement_available(req.id):
                missing.append(f"{req.identifier} is not copied or reused")
            else:
                req_target = self.reused_requirement_targets.get(req.id, "")
            return req_target
        matched = _title_matched_requirement(req, self.target_project) \
            if self.options.match_links_by_title else None
        if matched is not None:
            req_target = matched.id
        else:
            missing.append(
                f"{req.identifier} is outside the copied object set"
                + (" and has no unambiguous exact-title match"
                   if self.options.match_links_by_title else ""))
        return req_target

    def _coverage_link_outcome(self, req_target, case, reused_case_targets,
                               missing):
        outcome = "copied"
        note = "coverage link will be re-created among copied objects"
        if missing:
            return "dropped", "; ".join(missing)
        reused_case_id = reused_case_targets.get(case.id, "")
        if req_target and reused_case_id and \
                TMReqCaseLink.query.filter_by(
                    requirement_id=req_target,
                    case_id=reused_case_id).first() is not None:
            outcome = "reused"
            note = "coverage link already exists in target"
        return outcome, note

    def _plan_coverage_link(self, link, case_actions, reused_case_targets):
        req = db.session.get(TMRequirement, link.requirement_id)
        case = db.session.get(TMTestCase, link.case_id)
        if req is None or case is None:
            return
        missing = []
        req_target = self._coverage_requirement_target(req, missing)
        if case_actions.get(case.id) not in ("copied", "reused"):
            missing.append(f"{case.identifier} is not copied or reused")
        outcome, note = self._coverage_link_outcome(
            req_target, case, reused_case_targets, missing)
        self.plan["coverage_items"].append({
            "type": "coverage_link", "source_id": f"{link.requirement_id}:{link.case_id}",
            "source_identifier": f"{case.identifier}->{req.identifier}",
            "source_requirement_id": link.requirement_id,
            "source_case_id": link.case_id,
            "target_requirement_id": req_target,
            "outcome": outcome, "note": note,
        })

    def _plan_covering_case_links(self, case_plan, case_ids):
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
            self._plan_coverage_link(link, case_actions, reused_case_targets)

    def _plan_covering_cases(self):
        # CPY-74: optionally copy every test case covering any selected
        # requirement. Coverage rows are centrally planned here rather than in the
        # embedded case plan because links must connect objects of this same run.
        if not self.options.copy_covering_cases:
            return
        case_ids = self._covering_case_ids()
        if not case_ids:
            return
        case_plan = self._build_covering_case_plan(case_ids)
        if case_plan["errors"]:
            self.plan["errors"].extend(
                f"Covering test cases: {error}" for error in case_plan["errors"])
            return
        self._deduplicate_covering_dependencies(case_plan)
        if not self.options.covering_target_suite_id:
            self._add_covering_suite_wrapper(case_plan)
        self.plan["case_plan"] = case_plan
        self._plan_covering_case_links(case_plan, case_ids)

    def _validate_final_plan(self, selected_count):
        if selected_count > _copy_max_objects():
            self.plan["errors"].append(
                f"The selection contains {selected_count} objects, above the "
                f"configured maximum of {_copy_max_objects()} — split the selection.")
        if self.options.invalid_policy != "atomic":
            return
        skipped = [item for item in (self.plan["specification_items"]
                                     + self.plan["group_items"]
                                     + self.plan["requirement_items"])
                   if item.get("source_id") and item["outcome"] == "skipped"]
        if skipped:
            self.plan["errors"].append(
                "Atomic copy cannot complete every selected object; choose "
                "'copy valid items, skip the rest' or adjust the copy options.")

    def build(self):
        if not self._validate_basic():
            return self.plan
        self._load_source_rows()
        if not self._validate_source_rows():
            return self.plan
        if not self._validate_target_container():
            return self.plan
        self._expand_selection()
        self._apply_default_target_container()
        self._plan_specifications()
        self._plan_groups()
        self._plan_requirements()
        self._plan_relations()
        self._plan_covering_cases()
        selected_count = (len(self.copied_spec_ids) + len(self.copied_group_ids)
                          + len(self.copied_req_ids))
        if self.plan["case_plan"] is not None:
            selected_count += len(self.plan["case_plan"]["case_items"])
        self._validate_final_plan(selected_count)
        self.plan["counts"] = _summarize_requirement_plan(self.plan)
        self.plan["object_count"] = selected_count
        return self.plan


def build_requirement_copy_plan(user, source_project, target_project,
                                specification_ids: Iterable[str],
                                group_ids: Iterable[str],
                                requirement_ids: Iterable[str],
                                raw_options: dict | None) -> dict:
    """Build the mandatory dry-run requirement copy plan (CPY-70..75)."""
    planner = RequirementCopyPlanner(
        user, source_project, target_project, specification_ids,
        group_ids, requirement_ids, raw_options)
    return include_project_templates_in_plan(planner.build())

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


def _requirement_execution_context(plan, run, written_files):
    return {
        "source_project": plan["source_project"],
        "target_project": plan["target_project"],
        "user": plan["user"],
        "options": plan["normalized_options"],
        "run": run,
        "written_files": written_files,
        "created_spec_keys": {},
        "created_group_keys": {},
        "keyword_map": {},
    }


def _execute_copied_specification_item(item, ctx, specification_map):
    source = item["source"]
    spec = TMRequirementSpecification(
        project_id=ctx["target_project"].id, title=item["title"][:255],
        scope=item["scope"], acceptance_criteria=item["acceptance_criteria"],
        type=item["spec_type"],
        status=(item["status"] if ctx["options"].status_mode == "keep"
                or source is None
                else TMRequirementSpecificationStatus.DRAFT),
        order=item["order"], created_by=ctx["user"].username)
    db.session.add(spec)
    db.session.flush()
    ctx["created_spec_keys"][item["key"]] = spec.id
    attachment_map = {}
    _process_dependencies(
        item["dependencies"], ctx["target_project"],
        "requirement_specification", spec.id, ctx["user"], ctx["run"],
        ctx["written_files"], ctx["keyword_map"], attachment_map)
    spec.scope = _remap_attachment_refs(spec.scope, attachment_map)
    spec.acceptance_criteria = _remap_attachment_refs(
        spec.acceptance_criteria, attachment_map)
    if source is not None:
        specification_map[source.id] = spec
        if ctx["options"].keep_origin:
            _set_origin(spec, ctx["source_project"], _spec_source_key(source),
                        None, ctx["user"], ctx["run"])
    _append_copy_item(
        ctx["run"], "requirement_specification", item["source_identifier"],
        item["source_id"], spec.id, spec.id, "copied", item["note"])


def _execute_specification_item(item, ctx, specification_map):
    if item["outcome"] == "copied":
        _execute_copied_specification_item(item, ctx, specification_map)
        return
    if item["outcome"] == "reused":
        existing = db.session.get(
            TMRequirementSpecification, item["existing_target_id"])
        if existing is not None:
            specification_map[item["source_id"]] = existing
        _append_copy_item(
            ctx["run"], "requirement_specification", item["source_identifier"],
            item["source_id"], item["existing_target_identifier"],
            item["existing_target_id"], "reused", item["note"])
        return
    _append_copy_item(
        ctx["run"], "requirement_specification", item["source_identifier"],
        item["source_id"], "", "", "skipped", item["note"])


def _execute_copied_group_item(item, ctx, group_map):
    spec_id, parent_group_id = _resolve_requirement_parent(
        item["parent_key"], ctx["created_spec_keys"],
        ctx["created_group_keys"])
    source = item["source"]
    group = TMRequirementGroup(
        project_id=ctx["target_project"].id, specification_id=spec_id,
        parent_id=parent_group_id, name=item["name"][:255],
        order=item["order"])
    db.session.add(group)
    db.session.flush()
    ctx["created_group_keys"][item["key"]] = group.id
    group_map[source.id] = group
    if ctx["options"].keep_origin:
        _set_origin(group, ctx["source_project"], _group_source_key(source),
                    None, ctx["user"], ctx["run"])
    _append_copy_item(
        ctx["run"], "requirement_group", item["source_identifier"],
        item["source_id"], group.id, group.id, "copied", item["note"])


def _execute_group_item(item, ctx, group_map):
    if item["outcome"] == "copied":
        _execute_copied_group_item(item, ctx, group_map)
        return
    if item["outcome"] == "reused":
        existing = db.session.get(TMRequirementGroup,
                                  item["existing_target_id"])
        if existing is not None:
            ctx["created_group_keys"][item["key"]] = existing.id
            group_map[item["source_id"]] = existing
        _append_copy_item(
            ctx["run"], "requirement_group", item["source_identifier"],
            item["source_id"], item["existing_target_identifier"],
            item["existing_target_id"], "reused", item["note"])
        return
    _append_copy_item(
        ctx["run"], "requirement_group", item["source_identifier"],
        item["source_id"], "", "", "skipped", item["note"])


def _new_copied_requirement(item, source, ctx, spec_id, group_id):
    req = TMRequirement(
        project_id=ctx["target_project"].id, specification_id=spec_id,
        group_id=group_id, type=item["req_type"],
        status=(item["status"] if ctx["options"].status_mode == "keep"
                else TMRequirementStatus.DRAFT),
        priority=item["priority"], owner=item["owner"],
        external_ref=item["external_ref"],
        current_version=(source.current_version
                         if ctx["options"].version_mode == "full" else 1),
        order=item["order"], created_by=ctx["user"].username)
    req.identifier = ctx["target_project"].next_identifier("REQ")
    db.session.add(req)
    db.session.flush()
    return req


def _execute_copied_requirement_item(item, ctx, requirement_map):
    spec_id, group_id = _resolve_requirement_parent(
        item["parent_key"], ctx["created_spec_keys"],
        ctx["created_group_keys"])
    source = item["source"]
    req = _new_copied_requirement(item, source, ctx, spec_id, group_id)
    requirement_map[source.id] = req
    if ctx["options"].keep_origin:
        _set_origin(req, ctx["source_project"], source.identifier,
                    source.current_version, ctx["user"], ctx["run"])
    attachment_map: dict[str, str] = {}
    _process_dependencies(
        item["dependencies"], ctx["target_project"], "requirement", req.id,
        ctx["user"], ctx["run"], ctx["written_files"],
        ctx["keyword_map"], attachment_map)
    _copy_requirement_versions(
        source, req, ctx["user"], ctx["options"], attachment_map,
        title_override=item["title"])
    _append_copy_item(
        ctx["run"], "requirement", source.identifier, source.id,
        req.identifier, req.id, "copied", item["note"])


def _execute_requirement_item(item, ctx, requirement_map):
    if item["outcome"] == "copied":
        _execute_copied_requirement_item(item, ctx, requirement_map)
        return
    if item["outcome"] == "reused":
        existing = db.session.get(TMRequirement,
                                  item["existing_target_id"])
        if existing is not None:
            requirement_map[item["source_id"]] = existing
        _append_copy_item(
            ctx["run"], "requirement", item["source_identifier"],
            item["source_id"], item["existing_target_identifier"],
            item["existing_target_id"], "reused", item["note"])
        return
    _append_copy_item(
        ctx["run"], "requirement", item["source_identifier"],
        item["source_id"], "", "", "skipped", item["note"])


def _execute_requirement_copy_items(plan, run, written_files):
    ctx = _requirement_execution_context(plan, run, written_files)
    specification_map: dict[str, TMRequirementSpecification] = {}
    group_map: dict[str, TMRequirementGroup] = {}
    requirement_map: dict[str, TMRequirement] = {}
    for item in plan["specification_items"]:
        _execute_specification_item(item, ctx, specification_map)
    for item in plan["group_items"]:
        _execute_group_item(item, ctx, group_map)
    for item in plan["requirement_items"]:
        _execute_requirement_item(item, ctx, requirement_map)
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


def _relation_endpoint(item, requirement_map, source_key, target_key):
    endpoint = requirement_map.get(item[source_key])
    if endpoint is None and item.get(target_key):
        endpoint = db.session.get(TMRequirement, item[target_key])
    return endpoint


def _relation_copy_endpoints(item, requirement_map, target_project):
    left = _relation_endpoint(
        item, requirement_map, "left_source_id", "left_target_id")
    right = _relation_endpoint(
        item, requirement_map, "right_source_id", "right_target_id")
    if left is None or right is None or \
            left.project_id != target_project.id or \
            right.project_id != target_project.id:
        return None, None
    return left, right


def _write_relation_copy_item(item, left, right, target_project, user):
    existing = _find_relation(target_project, left.id, right.id,
                              item["relation_type"])
    identifier = f"{left.identifier}->{right.identifier}:{item['relation_type'].value}"
    if existing is not None:
        return "reused", "relation already exists in target", identifier, existing.id
    rel = TMRequirementRelation(
        project_id=target_project.id, requirement_id=left.id,
        related_requirement_id=right.id,
        relation_type=item["relation_type"],
        created_by=user.username)
    db.session.add(rel)
    db.session.flush()
    return item["outcome"], item["note"], identifier, rel.id


def _process_relation_copy_item(item, requirement_map, target_project, user):
    left, right = _relation_copy_endpoints(
        item, requirement_map, target_project)
    if left is None or right is None:
        return "dropped", "a relation endpoint is unavailable in the target", "", ""
    return _write_relation_copy_item(item, left, right, target_project, user)


def _execute_relation_items(plan, run, requirement_map):
    target_project = plan["target_project"]
    user = plan["user"]
    for item in plan["relation_items"]:
        outcome = item["outcome"]
        note = item["note"]
        new_identifier = ""
        new_object_id = ""
        if outcome == "copied":
            outcome, note, new_identifier, new_object_id = \
                _process_relation_copy_item(
                    item, requirement_map, target_project, user)
        _append_copy_item(run, "requirement_relation",
                          item["source_identifier"], item["source_id"],
                          new_identifier, new_object_id, outcome, note)


def _coverage_copy_endpoints(item, requirement_map, case_map, target_project):
    req = requirement_map.get(item["source_requirement_id"])
    case = case_map.get(item["source_case_id"])
    if req is None and item.get("target_requirement_id"):
        req = db.session.get(TMRequirement,
                             item["target_requirement_id"])
    if req is None or case is None or \
            req.project_id != target_project.id or \
            case.project_id != target_project.id:
        return None, None
    return req, case


def _write_coverage_copy_item(item, req, case):
    existing = TMReqCaseLink.query.filter_by(
        requirement_id=req.id, case_id=case.id).first()
    identifier = f"{case.identifier}->{req.identifier}"
    if existing is not None:
        return "reused", "coverage link already exists in target", \
            identifier, existing.requirement_id + ":" + existing.case_id
    db.session.add(TMReqCaseLink(
        requirement_id=req.id, case_id=case.id,
        requirement_version=req.current_version))
    db.session.flush()
    return item["outcome"], item["note"], identifier, req.id + ":" + case.id


def _process_coverage_copy_item(item, requirement_map, case_map,
                                target_project):
    req, case = _coverage_copy_endpoints(
        item, requirement_map, case_map, target_project)
    if req is None or case is None:
        return "dropped", "a coverage endpoint is unavailable in the target", "", ""
    return _write_coverage_copy_item(item, req, case)


def _execute_coverage_items(plan, run, requirement_map, case_map):
    target_project = plan["target_project"]
    for item in plan["coverage_items"]:
        outcome = item["outcome"]
        note = item["note"]
        new_identifier = ""
        new_object_id = ""
        if outcome == "copied":
            outcome, note, new_identifier, new_object_id = \
                _process_coverage_copy_item(
                    item, requirement_map, case_map, target_project)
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
