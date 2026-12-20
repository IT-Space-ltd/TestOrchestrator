"""Copy engine core (delta D1 phases 1-2).

The engine is deliberately shared by the wizard preview and the confirming
execution: the preview is a real dry-run plan built by the same dependency,
conflict and already-copied rules that execution then consumes.  Phase 2
generalises suite/case copying across projects; requirement_copy builds on
these primitives for specifications, groups, requirements, typed relations
and covering-test-case operations in one atomic copy run.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Iterable

from ..extensions import db
from ..logs import emit as emit_operational
from ..models import record_audit
from ..storage import run_bounded
from .attachment_models import (AttachmentValidationError, TMAttachment,
                                max_attachment_bytes, type_is_allowed)
from .storage_svc import (PURPOSE_ATTACHMENT, TMStorageError,
                          TMStorageObjectMissing, backend_for_destination,
                          copy_attachment_file, object_exists)
from .cf_routes import validate_value
from .copy_models import TMCopyItem, TMCopyRun
from .copy_progress import clear_copy_progress, write_copy_progress
from .link_models import (LINK_ACTIVE, LINK_DETACHED, TMLinkEvent,
                          TMObjectLink, TMProjectLink)
from .permissions import can
from .template_models import TMTextTemplate
from .template_svc import (TEMPLATE_COPY_DEFAULT_CONFLICT_NOTE,
                           copy_project_template)
from .keyword_svc import keyword_ids_of_version
from .models import (TMCaseVersionKeyword, TMCustomField, TMCustomFieldProject,
                     TMCustomFieldValue, TMKeyword, TMMainStatus,
                     TMProjectStatus, TMReqCaseLink, TMRequirement,
                     TMRequirementKeyword, TMStep, TMSuite, TMTestCase,
                     TMTestCaseRelation, TMTestCaseVersion, new_id,
                     tm_setting, utcnow)
from .versioning import sync_case_classification_from_version

EXISTING_PREFIX = "existing:"
ALREADY_COPIED_REASON = "already copied from this source object"
TM_COPY_PERMISSION = "tm.copy"


class CopyValidationError(ValueError):
    """User-correctable copy selection/option failure."""


class CopyExecutionError(RuntimeError):
    """Atomic copy execution failure after rollback."""


class CopyCancelled(RuntimeError):
    """Cancellation requested before the atomic transaction committed."""


@dataclass
class NormalizedCopyOptions:
    target_project_id: str | None
    target_suite_id: str | None
    target_specification_id: str | None
    target_group_id: str | None
    copy_covering_cases: bool
    covering_target_suite_id: str | None
    include_cases: bool
    status_filter: str
    keyword_filter: str
    wrapper_suite: bool
    keep_origin: bool
    version_mode: str
    status_mode: str
    keep_original_author: bool
    copy_attachments: bool
    keyword_missing: str
    enable_custom_fields: bool
    already_copied: str
    name_conflict: str
    invalid_policy: str
    match_links_by_title: bool
    copy_automation_links: bool
    copy_templates: bool

    def as_dict(self) -> dict:
        return {
            "target_project_id": self.target_project_id or "",
            "target_suite_id": self.target_suite_id or "",
            "target_specification_id": self.target_specification_id or "",
            "target_group_id": self.target_group_id or "",
            "copy_covering_cases": self.copy_covering_cases,
            "covering_target_suite_id": self.covering_target_suite_id or "",
            "include_cases": self.include_cases,
            "status_filter": self.status_filter,
            "keyword_filter": self.keyword_filter,
            "wrapper_suite": self.wrapper_suite,
            "keep_origin": self.keep_origin,
            "version_mode": self.version_mode,
            "status_mode": self.status_mode,
            "keep_original_author": self.keep_original_author,
            "copy_attachments": self.copy_attachments,
            "keyword_missing": self.keyword_missing,
            "enable_custom_fields": self.enable_custom_fields,
            "already_copied": self.already_copied,
            "name_conflict": self.name_conflict,
            "invalid_policy": self.invalid_policy,
            "match_links_by_title": self.match_links_by_title,
            "copy_automation_links": self.copy_automation_links,
            "copy_templates": self.copy_templates,
        }


def _raw_option_truth(raw, key, default=False):
    value = raw.get(key, default)
    if isinstance(value, str):
        return value in ("1", "true", "yes", "on")
    return bool(value)


def _raw_option_choice(raw, key, default, allowed):
    value = raw.get(key) or default
    return value if value in allowed else default


def _configured_name_conflict():
    configured_conflict = tm_setting(
        "copy.default_name_conflict", "suffix") or "suffix"
    if configured_conflict not in ("suffix", "skip", "allow"):
        return "suffix"
    return configured_conflict


def _default_copy_status_mode(same_project):
    if same_project:
        return "keep"
    configured_reset = tm_setting("copy.default_reset_status", "1")
    return "keep" if configured_reset in ("0", "false", "no") else "reset"


def normalize_options(raw: dict | None, same_project: bool) -> NormalizedCopyOptions:
    raw = raw or {}

    def truth(key, default=False):
        return _raw_option_truth(raw, key, default)

    def choice(key, default, allowed):
        return _raw_option_choice(raw, key, default, allowed)

    configured_conflict = _configured_name_conflict()
    default_status = _default_copy_status_mode(same_project)

    return NormalizedCopyOptions(
        target_project_id=(raw.get("target_project_id") or "").strip() or None,
        target_suite_id=(raw.get("target_suite_id") or "").strip() or None,
        target_specification_id=(raw.get("target_specification_id") or "").strip() or None,
        target_group_id=(raw.get("target_group_id") or "").strip() or None,
        copy_covering_cases=truth("copy_covering_cases", False),
        covering_target_suite_id=(raw.get("covering_target_suite_id") or "").strip() or None,
        include_cases=truth("include_cases", True),
        status_filter=(raw.get("status_filter") or "").strip(),
        keyword_filter=(raw.get("keyword_filter") or "").strip(),
        wrapper_suite=truth("wrapper_suite", False),
        keep_origin=truth("keep_origin", True),
        version_mode=choice("version_mode", "latest", ("latest", "full")),
        status_mode=choice(
            "status_mode", default_status,
            ("keep", "reset")),
        keep_original_author=truth("keep_original_author", False),
        copy_attachments=truth("copy_attachments", True),
        keyword_missing=choice("keyword_missing", "create", ("create", "drop")),
        enable_custom_fields=truth("enable_custom_fields", False),
        already_copied=choice(
            "already_copied", "reuse", ("reuse", "copy_again", "skip")),
        name_conflict=choice(
            "name_conflict", configured_conflict, ("suffix", "skip", "allow")),
        invalid_policy=choice(
            "invalid_policy", "atomic", ("atomic", "skip_invalid")),
        match_links_by_title=truth("match_links_by_title", False),
        copy_automation_links=truth("copy_automation_links", False),
        copy_templates=truth("copy_templates", False),
    )


def _copy_max_objects() -> int:
    try:
        return max(1, int(tm_setting("copy.max_objects", "10000") or 10000))
    except (TypeError, ValueError):
        return 10000


def _ordered_children(children, parent_id):
    return sorted(children.get(parent_id, []),
                  key=lambda row: (row.order, row.name.lower(), row.id))


def _suite_source_key(suite) -> str:
    # Suites deliberately have no ID-01 human identifier in the main spec;
    # their immutable internal id is the stable origin key.
    return suite.id


def _case_source_key(case) -> str:
    return case.identifier


def _existing_copy(model, project_id, source_project_code, source_identifier):
    rows = model.query.filter_by(
        project_id=project_id, origin_project_code=source_project_code,
        origin_identifier=source_identifier).all()
    rows.sort(key=lambda row: row.origin_copied_at or utcnow(), reverse=True)
    return rows[0] if rows else None


def _existing_suite_names(project_id, parent_id):
    return {row.name for row in TMSuite.query.filter_by(
        project_id=project_id, parent_id=parent_id).all()}


def _existing_case_titles(project_id, suite_id):
    out = set()
    for row in TMTestCase.query.filter_by(
            project_id=project_id, suite_id=suite_id).all():
        version = row.version_row()
        if version is not None:
            out.add(version.title)
    return out


def _copy_suffix(base: str, taken: set[str]) -> str:
    candidate = f"{base} (copy)"[:255]
    if candidate not in taken:
        return candidate
    index = 2
    while True:
        suffix = f" (copy {index})"
        candidate = f"{base[:255 - len(suffix)]}{suffix}"
        if candidate not in taken:
            return candidate
        index += 1


def _resolve_name(desired: str, taken: set[str], rule: str):
    """Return (name, conflicted, skip). ``taken`` is mutated for copies."""
    conflicted = desired in taken
    if not conflicted or rule == "allow":
        taken.add(desired)
        return desired, conflicted, False
    if rule == "suffix":
        name = _copy_suffix(desired, taken)
        taken.add(name)
        return name, True, False
    return desired, True, True


def _parent_existing_id(parent_key: str) -> str | None:
    if parent_key == "root":
        return None
    if parent_key.startswith(EXISTING_PREFIX):
        return parent_key.split(":", 1)[1]
    return None


def _taken_suite_names(project_id, parent_key, reserved):
    if parent_key in reserved:
        return reserved[parent_key]
    names = set(_existing_suite_names(project_id, _parent_existing_id(parent_key)))
    reserved[parent_key] = names
    return names


def _taken_case_titles(project_id, parent_key, reserved):
    if parent_key in reserved:
        return reserved[parent_key]
    names = set(_existing_case_titles(project_id, _parent_existing_id(parent_key)))
    reserved[parent_key] = names
    return names


def _target_key_for_suite(item) -> str | None:
    if item["outcome"] == "copied":
        return "planned:" + item["key"]
    if item["outcome"] == "reused":
        return EXISTING_PREFIX + item["existing_target_id"]
    return None


def _attachment_copy_outcome(row, copy_files, limit):
    """Classify whether one stored attachment can be copied."""
    if not copy_files:
        return "dropped", "attachments disabled for this copy"
    outcome, note = "copied", ""
    try:
        if row.file_state != "stored" or not object_exists(
                row, PURPOSE_ATTACHMENT):
            outcome, note = "dropped", "stored file is missing"
    except (AttachmentValidationError, OSError):
        outcome, note = "dropped", "stored file reference is invalid"
    except TMStorageObjectMissing:
        outcome, note = "dropped", "stored file is missing"
    except TMStorageError as exc:
        outcome, note = "dropped", f"stored file is unavailable: {exc}"
        emit_operational(
            "tm.storage",
            f"copy could not read attachment {row.id} from its configured destination: {exc}",
            severity="error", category="storage",
            project_id=row.project_id)
    if outcome == "copied" and row.size_bytes > limit:
        outcome, note = "dropped", "file exceeds the target attachment size limit"
    if outcome == "copied" and not type_is_allowed(row.content_type):
        outcome, note = "dropped", "file type is not allowed by the target attachment settings"
    return outcome, note


def _attachment_dependencies(object_type: str, object_id: str, copy_files: bool,
                             owner_step_source_id: str = "") -> list[dict]:
    rows = TMAttachment.query.filter_by(
        object_type=object_type, object_id=object_id).order_by(
        TMAttachment.created_at).all()
    deps = []
    limit = max_attachment_bytes()
    for row in rows:
        outcome, note = _attachment_copy_outcome(row, copy_files, limit)
        deps.append({
            "type": "attachment", "source_id": row.id,
            "source_identifier": row.filename, "outcome": outcome,
            "note": note, "owner_step_source_id": owner_step_source_id,
        })
    return deps


def _custom_field_copy_outcome(field, value, object_type, target_project,
                               enabled, enable_missing):
    """Classify one custom-field value for the copy plan."""
    if not target_project.opt_custom_fields:
        return "dropped", "custom fields are disabled in the target project"
    if field is None or field.retired:
        return "dropped", "custom field no longer exists or is retired"
    if object_type not in field.applies_to.split(","):
        return "dropped", "custom field does not apply to this object type"
    if field.id not in enabled and not enable_missing:
        return "dropped", "custom field is not enabled in the target project"
    validation_error = validate_value(field, value.value)
    if validation_error:
        return "dropped", validation_error
    if field.id not in enabled:
        return "copied", "custom field will be enabled in the target project"
    return "copied", ""


def _custom_field_dependencies(object_type: str, object_id: str,
                               target_project, enable_missing: bool) -> list[dict]:
    enabled = {row.field_id for row in TMCustomFieldProject.query.filter_by(
        project_id=target_project.id).all()}
    deps = []
    for value in TMCustomFieldValue.query.filter_by(
            object_type=object_type, object_id=object_id).all():
        field = db.session.get(TMCustomField, value.field_id)
        outcome, note = _custom_field_copy_outcome(
            field, value, object_type, target_project, enabled, enable_missing)
        deps.append({
            "type": "custom_field_value", "source_id": value.id,
            "source_identifier": field.name if field else value.field_id,
            "field_id": value.field_id, "value": value.value,
            "outcome": outcome, "note": note,
        })
    return deps


def _keyword_copy_outcome(keyword, target_project, missing_mode, keyword_state):
    """Classify reuse/create/drop for one keyword link."""
    existing = TMKeyword.query.filter_by(
        project_id=target_project.id, name=keyword.name).first()
    state_key = keyword.name
    if existing is not None:
        return "reused", "matched by name in target"
    if state_key in keyword_state:
        return "reused", "created earlier in this copy run"
    if missing_mode == "create":
        keyword_state[state_key] = True
        return "copied", "missing keyword will be created in target"
    return "dropped", "missing keywords are dropped by option"


def _missing_keyword_dependency(link):
    return {
        "type": "keyword", "source_id": link.keyword_id,
        "source_identifier": link.keyword_id, "keyword_name": "",
        "outcome": "dropped", "note": "source keyword no longer exists",
    }


def _keyword_dependency(keyword, outcome, note):
    return {
        "type": "keyword", "source_id": keyword.id,
        "source_identifier": keyword.name, "keyword_name": keyword.name,
        "keyword_description": keyword.description,
        "outcome": outcome, "note": note,
    }


def _keyword_dependencies_for_links(keyword_links, target_project,
                                    missing_mode: str,
                                    keyword_state: dict) -> list[dict]:
    deps = []
    for link in keyword_links:
        keyword = db.session.get(TMKeyword, link.keyword_id)
        if keyword is None:
            deps.append(_missing_keyword_dependency(link))
            continue
        outcome, note = _keyword_copy_outcome(
            keyword, target_project, missing_mode, keyword_state)
        deps.append(_keyword_dependency(keyword, outcome, note))
    return deps


def _keyword_dependencies(case, target_project, missing_mode: str,
                          keyword_state: dict, version_mode: str,
                          pinned_version_number=None) -> list[dict]:
    deps = []
    for version in _copied_versions(case, version_mode, pinned_version_number):
        links = TMCaseVersionKeyword.query.filter_by(version_id=version.id).all()
        version_deps = _keyword_dependencies_for_links(
            links, target_project, missing_mode, keyword_state)
        for dep in version_deps:
            dep["source_version_number"] = version.version
        deps.extend(version_deps)
    return deps


def _requirement_keyword_dependencies(req, target_project, missing_mode: str,
                                      keyword_state: dict) -> list[dict]:
    return _keyword_dependencies_for_links(
        TMRequirementKeyword.query.filter_by(requirement_id=req.id).all(),
        target_project, missing_mode, keyword_state)


def _disabled_coverage_dependencies(case):
    deps = []
    for link in TMReqCaseLink.query.filter_by(case_id=case.id).all():
        req = db.session.get(TMRequirement, link.requirement_id)
        deps.append({
            "type": "coverage_link", "source_id": link.requirement_id,
            "source_identifier": req.identifier if req else link.requirement_id,
            "outcome": "dropped",
            "note": "requirements are disabled in the target project",
        })
    return deps


def _exact_title_requirement_match(source_req, target_project):
    """Return ``(target_requirement, note)`` for exact-title matching."""
    if source_req.project_id == target_project.id:
        return source_req, ""
    source_version = source_req.version_row()
    title = source_version.title if source_version else ""
    matches = []
    for candidate in TMRequirement.query.filter_by(
            project_id=target_project.id).all():
        version = candidate.version_row()
        if version is not None and version.title == title:
            matches.append(candidate)
    if len(matches) == 1:
        return matches[0], ""
    if len(matches) > 1:
        return None, "exact-title match is ambiguous in target"
    return None, "no exact-title requirement match in target"


def _coverage_copy_target(source_req, target_project, match_by_title):
    if match_by_title:
        return _exact_title_requirement_match(source_req, target_project)
    return None, "links outside the copied object set are dropped by option"


def _coverage_link_dependency(source_req, target_req, note):
    dep = {
        "type": "coverage_link", "source_id": source_req.id,
        "source_identifier": source_req.identifier,
    }
    if target_req is not None:
        dep.update({
            "target_requirement_id": target_req.id,
            "target_identifier": target_req.identifier,
            "outcome": "copied", "note": "matched by exact title in target",
        })
    else:
        dep.update({"outcome": "dropped", "note": note})
    return dep


def _coverage_dependencies(case, target_project, match_by_title: bool) -> list[dict]:
    if not target_project.opt_requirements:
        return _disabled_coverage_dependencies(case)
    deps = []
    for link in TMReqCaseLink.query.filter_by(case_id=case.id).all():
        source_req = db.session.get(TMRequirement, link.requirement_id)
        if source_req is None:
            deps.append({
                "type": "coverage_link", "source_id": link.requirement_id,
                "source_identifier": link.requirement_id, "outcome": "dropped",
                "note": "source requirement no longer exists",
            })
            continue
        target_req, note = _coverage_copy_target(
            source_req, target_project, match_by_title)
        deps.append(_coverage_link_dependency(source_req, target_req, note))
    return deps


def _shared_automation_project_link(source_project, target_project):
    """Return the target project bridge when CPY-47 permits link copying.

    Project links are one-to-one in version 1, so in practice the only
    currently creatable shared bridge is a copy within the same linked TM
    project. The predicate is nevertheless written generically: if a future
    link model permits two TM projects to share one Orchestrator project,
    copies between them follow the same rule without weakening LNK-14.
    """
    if not source_project.opt_automation or not target_project.opt_automation:
        return None, "automation support is disabled in the source or target project"
    from ..modules import both_enabled
    if not both_enabled():
        return None, "automation links are unavailable while either module is off"
    source_link = TMProjectLink.query.filter_by(
        tm_project_id=source_project.id, state=LINK_ACTIVE).first()
    target_link = TMProjectLink.query.filter_by(
        tm_project_id=target_project.id, state=LINK_ACTIVE).first()
    if source_link is None or target_link is None:
        return None, "source and target projects are not both linked to Arktos Firn"
    if source_link.to_project_id != target_link.to_project_id:
        return None, "source and target projects are not linked to the same Arktos Firn project"
    return target_link, ""


def _automation_dependencies(case, source_project, target_project,
                             copy_links: bool) -> list[dict]:
    """Plan CPY-47 automation-link outcomes for one copied case.

    Active and broken non-detached links are listed so a forbidden or
    unhealthy link is explicitly reported rather than silently disappearing.
    Only active links inside a shared project bridge can be recreated.
    """
    rows = TMObjectLink.query.join(
        TMProjectLink, TMObjectLink.project_link_id == TMProjectLink.id).filter(
        TMProjectLink.tm_project_id == source_project.id,
        TMObjectLink.kind == "case",
        TMObjectLink.tm_object_type == "case",
        TMObjectLink.tm_object_id == case.id,
        TMObjectLink.state != LINK_DETACHED).order_by(
        TMObjectLink.created_at).all()
    if not rows:
        return []
    target_link, bridge_reason = _shared_automation_project_link(
        source_project, target_project)
    deps = []
    for row in rows:
        # resolve_to_object is the documented Link Bridge read interface;
        # labels make the dry-run/report row understandable without copying
        # Orchestrator data into TM.
        from .link_svc import resolve_to_object
        counterpart = resolve_to_object(
            row.kind, row.to_object_type, row.to_object_id)
        label = counterpart.label or row.to_object_id
        outcome, note = "copied", "automation link will be copied inside the shared project bridge"
        if not copy_links:
            outcome, note = "dropped", "automation links are not copied by default"
        elif target_link is None:
            outcome, note = "dropped", bridge_reason
        elif row.state != LINK_ACTIVE:
            outcome, note = "dropped", "source automation link is broken"
        deps.append({
            "type": "automation_link", "source_id": row.id,
            "source_identifier": label,
            "target_project_link_id": target_link.id if target_link else "",
            "to_object_type": row.to_object_type,
            "to_object_id": row.to_object_id,
            "outcome": outcome, "note": note,
        })
    return deps


def _copied_versions(case, version_mode: str, pinned_version_number=None):
    versions = sorted(case.versions, key=lambda row: row.version)
    if version_mode == "full":
        return versions
    if pinned_version_number is not None:
        pinned = [row for row in versions
                  if row.version == pinned_version_number]
        if pinned:
            return pinned
    current = case.version_row()
    if current is not None:
        return [current]
    return versions[-1:] if versions else []


def _case_dependencies(case, source_project, target_project,
                       options: NormalizedCopyOptions,
                       keyword_state: dict, pinned_version_number=None) -> list[dict]:
    deps = []
    deps.extend(_attachment_dependencies(
        "case", case.id, options.copy_attachments))
    deps.extend(_custom_field_dependencies(
        "case", case.id, target_project, options.enable_custom_fields))
    deps.extend(_keyword_dependencies(
        case, target_project, options.keyword_missing, keyword_state,
        options.version_mode, pinned_version_number))
    deps.extend(_coverage_dependencies(
        case, target_project, options.match_links_by_title))
    deps.extend(_automation_dependencies(
        case, source_project, target_project, options.copy_automation_links))
    for version in _copied_versions(case, options.version_mode,
                                    pinned_version_number):
        for step in version.steps:
            deps.extend(_attachment_dependencies(
                "step", step.id, options.copy_attachments,
                owner_step_source_id=step.id))
    return deps


def _planned_case_relation_outcome(target_project, relation, both_selected,
                                   left, right):
    """Resolve the dry-run outcome for one endpoint-aware relation item."""
    if not both_selected:
        return "dropped", "one relation endpoint is outside the copy set"
    copyable_outcomes = {"copied", "reused"}
    if (left.get("outcome") not in copyable_outcomes
            or right.get("outcome") not in copyable_outcomes):
        return "dropped", "one relation endpoint was not copied or reused"
    if left.get("outcome") == right.get("outcome") == "reused":
        from .relation_svc import find_duplicate_relation
        existing = find_duplicate_relation(
            target_project.id, left.get("existing_target_id"),
            right.get("existing_target_id"), relation.relation_type)
        if existing is not None:
            return "reused", "relation already exists in target"
    return "copied", "both relation endpoints are in the copy set"


def _case_relation_copy_items(source_project, target_project,
                              ordered_case_ids, case_items):
    """Plan REL-09 case-relation outcomes after endpoint outcomes are known.

    A relation is recreated only when both endpoint cases are part of the
    copy selection and both endpoints have a target representation (copied
    or reused). Every partial/uncopyable relation is still a dry-run/report
    item with outcome ``dropped`` rather than silently disappearing.
    """
    selected = set(ordered_case_ids)
    if not selected:
        return []
    rows = TMTestCaseRelation.query.filter(
        TMTestCaseRelation.project_id == source_project.id,
        (TMTestCaseRelation.case_id.in_(selected)) |
        (TMTestCaseRelation.related_case_id.in_(selected))).order_by(
        TMTestCaseRelation.created_at, TMTestCaseRelation.id).all()
    items = []
    item_by_source = {item.get("source_id"): item for item in case_items}
    for relation in rows:
        source = relation.case
        other = relation.related_case
        source_identifier = (
            f"{source.identifier if source else relation.case_id[:8]} "
            f"{relation.relation_type.forward_label} "
            f"{other.identifier if other else relation.related_case_id[:8]}")
        both_selected = (relation.case_id in selected
                         and relation.related_case_id in selected)
        left = item_by_source.get(relation.case_id, {})
        right = item_by_source.get(relation.related_case_id, {})
        outcome, note = _planned_case_relation_outcome(
            target_project, relation, both_selected, left, right)
        items.append({
            "type": "case_relation", "key": f"case_relation:{relation.id}",
            "source": relation, "source_id": relation.id,
            "source_identifier": source_identifier,
            "relation_type": relation.relation_type.value,
            "case_source_id": relation.case_id,
            "related_case_source_id": relation.related_case_id,
            "outcome": outcome, "note": note, "dependencies": [],
        })
    return items


def _summarize_plan(plan) -> dict:
    counts: dict[str, dict[str, int]] = {}

    def add(object_type, outcome):
        row = counts.setdefault(object_type, {
            "copied": 0, "reused": 0, "skipped": 0, "dropped": 0, "total": 0})
        row[outcome] = row.get(outcome, 0) + 1
        row["total"] += 1

    for item in (plan["suite_items"] + plan["case_items"]
                 + plan.get("relation_items", [])):
        if item.get("source_id") or item.get("wrapper"):
            add(item["type"], item["outcome"])
        for dep in item.get("dependencies", []):
            add(dep["type"], dep["outcome"])
    return counts


def _spec_copy_source_indexes(source_project):
    all_suites = TMSuite.query.filter_by(project_id=source_project.id).all()
    suite_by_id = {row.id: row for row in all_suites}
    children: dict[str | None, list] = {}
    for row in all_suites:
        children.setdefault(row.parent_id, []).append(row)
    cases = TMTestCase.query.filter_by(project_id=source_project.id).all()
    case_by_id = {row.id: row for row in cases}
    cases_by_suite: dict[str | None, list] = {}
    for row in cases:
        cases_by_suite.setdefault(row.suite_id, []).append(row)
    for rows in cases_by_suite.values():
        rows.sort(key=lambda row: (row.order, row.identifier))
    return suite_by_id, children, case_by_id, cases_by_suite


class SpecCopyPlanner:
    """Dry-run planner for suite/case copy operations."""

    def __init__(self, user, source_project, target_project, suite_ids,
                 case_ids, raw_options, pinned_versions):
        self.user = user
        self.source_project = source_project
        self.target_project = target_project
        self.pinned_versions = pinned_versions
        self.options = normalize_options(
            raw_options, source_project.id == target_project.id)
        self.plan = {
            "source_project": source_project, "target_project": target_project,
            "user": user, "options": self.options.as_dict(),
            "normalized_options": self.options,
            "suite_items": [], "case_items": [], "relation_items": [],
            "errors": [], "counts": {},
        }
        self.target_suite = self._target_suite()
        self.initial_parent_key = (
            f"existing:{self.target_suite.id}" if self.target_suite else "root")
        self.explicit_suite_ids = list(dict.fromkeys(
            sid for sid in (suite_ids or []) if sid))
        self.explicit_case_ids = list(dict.fromkeys(
            cid for cid in (case_ids or []) if cid))
        self.suite_by_id = {}
        self.children = {}
        self.case_by_id = {}
        self.cases_by_suite = {}
        self.reserved_suites: dict[str, set[str]] = {}
        self.reserved_cases: dict[str, set[str]] = {}
        self.keyword_state: dict[str, bool] = {}
        self.ordered_case_ids: list[str] = []
        self.suite_actions: dict[str, tuple[str, str | None]] = {}
        self.initial_for_selection = self.initial_parent_key

    def _target_suite(self):
        if not self.options.target_suite_id:
            return None
        return db.session.get(TMSuite, self.options.target_suite_id)

    def _validate_basic(self) -> bool:
        if self.target_project.status != TMProjectStatus.ACTIVE:
            self.plan["errors"].append("The target project must be Active.")
            return False
        if self.options.enable_custom_fields and not can(
                self.user, self.target_project, "project.edit"):
            self.plan["errors"].append(
                "Only Admin or Test Manager users may enable missing custom "
                "fields in the target project.")
            return False
        if self.options.target_suite_id and (
                self.target_suite is None or
                self.target_suite.project_id != self.target_project.id):
            self.plan["errors"].append("Target suite is not in the target project.")
            return False
        if not self.explicit_suite_ids and not self.explicit_case_ids:
            self.plan["errors"].append("Select at least one suite or test case.")
            return False
        return True

    def _load_source_rows(self):
        self.suite_by_id, self.children, self.case_by_id, self.cases_by_suite = \
            _spec_copy_source_indexes(self.source_project)

    def _marks_subtree(self, root_id, needle):
        if root_id == needle:
            return True
        return any(self._marks_subtree(child.id, needle)
                   for child in self.children.get(root_id, []))

    def _validate_source_rows(self) -> bool:
        missing_suites = [sid for sid in self.explicit_suite_ids
                          if sid not in self.suite_by_id]
        if missing_suites:
            self.plan["errors"].append("Some selected suites no longer exist.")
        if self.target_suite is not None and \
                self.source_project.id == self.target_project.id:
            if any(self._marks_subtree(sid, self.target_suite.id)
                   for sid in self.explicit_suite_ids if sid in self.suite_by_id):
                self.plan["errors"].append(
                    "A suite cannot be copied into itself or its own descendant.")
                return False
        missing_cases = [cid for cid in self.explicit_case_ids
                         if cid not in self.case_by_id]
        if missing_cases:
            self.plan["errors"].append("Some selected test cases no longer exist.")
        return not self.plan["errors"]

    def _append_suite_item(self, suite, key, parent_key, outcome, note="",
                           existing=None):
        item = {
            "type": "suite", "key": key, "source": suite,
            "source_id": suite.id if suite else "",
            "source_identifier": _suite_source_key(suite) if suite else "",
            "parent_key": parent_key, "outcome": outcome, "note": note,
            "existing_target_id": existing.id if existing else "",
            "existing_target_identifier": existing.id if existing else "",
            "name": suite.name if suite else "",
            "description": suite.description if suite else "",
            "details": suite.details if suite else "",
            "order": suite.order if suite else 0,
            "dependencies": [], "wrapper": False,
        }
        if outcome == "copied" and suite is not None:
            item["dependencies"] = (
                _attachment_dependencies(
                    "suite", suite.id, self.options.copy_attachments)
                + _custom_field_dependencies(
                    "suite", suite.id, self.target_project,
                    self.options.enable_custom_fields))
        self.plan["suite_items"].append(item)
        return item

    def _selected_suite_outcome(self, suite, inherited_skip):
        outcome, note, existing = "copied", "", None
        if inherited_skip:
            return "skipped", "ancestor suite was skipped", None
        existing = _existing_copy(
            TMSuite, self.target_project.id, self.source_project.code,
            _suite_source_key(suite))
        if existing is not None and self.options.already_copied == "reuse":
            outcome, note = "reused", ALREADY_COPIED_REASON
        elif existing is not None and self.options.already_copied == "skip":
            outcome, note = "skipped", ALREADY_COPIED_REASON
        elif existing is not None:
            note = "copied before; copy-again option selected"
        return outcome, note, existing

    def _resolve_selected_suite_name(self, suite, parent_key, outcome, note,
                                     existing):
        if outcome != "copied":
            if existing is not None and outcome == "reused":
                return existing.name, outcome, note
            return suite.name, outcome, note
        taken = _taken_suite_names(
            self.target_project.id, parent_key, self.reserved_suites)
        name, conflicted, skip = _resolve_name(
            suite.name, taken, self.options.name_conflict)
        if skip:
            return suite.name, "skipped", "name conflict at target location"
        if conflicted and self.options.name_conflict == "suffix":
            note = (note + "; " if note else "") + \
                "renamed because of a target name conflict"
        return name, outcome, note

    def _plan_selected_suite(self, suite, parent_key, inherited_skip=False):
        key = f"suite:{suite.id}"
        outcome, note, existing = self._selected_suite_outcome(
            suite, inherited_skip)
        item_name, outcome, note = self._resolve_selected_suite_name(
            suite, parent_key, outcome, note, existing)
        item = self._append_suite_item(
            suite, key, parent_key, outcome, note, existing)
        item["name"] = item_name if outcome == "copied" else suite.name
        if outcome == "reused":
            item["name"] = existing.name
        target_key = _target_key_for_suite(item)
        self.suite_actions[suite.id] = (outcome, target_key)
        return item

    def _case_matches_filters(self, case):
        if self.options.status_filter and \
                case.status.value != self.options.status_filter:
            return False
        if self.options.keyword_filter:
            version = case.version_row()
            linked = keyword_ids_of_version(version) if version is not None else set()
            if self.options.keyword_filter not in linked:
                return False
        return True

    def _walk_suite(self, suite, inherited, nearest_parent_key, ancestor_skip):
        selected = inherited or suite.id in self.explicit_suite_ids
        child_nearest = nearest_parent_key
        child_inherited = inherited
        child_skip = ancestor_skip
        if selected:
            item = self._plan_selected_suite(
                suite, nearest_parent_key, ancestor_skip)
            child_inherited = True
            child_skip = ancestor_skip or item["outcome"] == "skipped"
            key = _target_key_for_suite(item)
            if key is not None:
                child_nearest = key
            if self.options.include_cases:
                for case in self.cases_by_suite.get(suite.id, []):
                    if self._case_matches_filters(case):
                        self.ordered_case_ids.append(case.id)
        for child in _ordered_children(self.children, suite.id):
            self._walk_suite(child, child_inherited, child_nearest, child_skip)

    def _plan_wrapper_suite(self):
        if not self.options.wrapper_suite:
            return self.initial_parent_key
        if len(self.explicit_suite_ids) == 1:
            wrapper_base = self.suite_by_id[self.explicit_suite_ids[0]].name
        else:
            wrapper_base = f"{self.source_project.code} test case copy"
        taken = _taken_suite_names(
            self.target_project.id, self.initial_parent_key,
            self.reserved_suites)
        wrapper_name, _conflicted, wrapper_skip = _resolve_name(
            wrapper_base, taken, self.options.name_conflict)
        if wrapper_skip:
            return None
        wrapper = {
            "type": "suite", "key": "wrapper", "source": None, "source_id": "",
            "source_identifier": "", "parent_key": self.initial_parent_key,
            "outcome": "copied", "note": "wrapper suite created by option",
            "existing_target_id": "", "existing_target_identifier": "",
            "name": wrapper_name, "description": "", "details": "", "order": 0,
            "dependencies": [], "wrapper": True,
        }
        self.plan["suite_items"].append(wrapper)
        return "planned:wrapper"

    def _source_chain(self, suite):
        chain = []
        seen = set()
        current = suite
        while current is not None and current.id not in seen:
            chain.append(current)
            seen.add(current.id)
            current = self.suite_by_id.get(current.parent_id)
        return list(reversed(chain))

    def _plan_hierarchy_suite(self, suite, parent_key, inherited_skip):
        if suite.id in self.suite_actions:
            return self.suite_actions[suite.id]
        self._plan_selected_suite(suite, parent_key, inherited_skip)
        return self.suite_actions[suite.id]

    def _add_preserved_case_hierarchy(self):
        # Plan-copy mode b copies only the cases pinned in the plan, but may
        # still recreate their original suite chain beneath the chosen target
        # location.  Reuse suite_actions across cases so shared ancestors are
        # planned exactly once and parent items always precede children.
        for cid in self.ordered_case_ids:
            case = self.case_by_id[cid]
            if not case.suite_id or case.suite_id not in self.suite_by_id:
                continue
            parent_key = self.initial_for_selection
            inherited_skip = False
            for suite in self._source_chain(self.suite_by_id[case.suite_id]):
                outcome, target_key = self._plan_hierarchy_suite(
                    suite, parent_key, inherited_skip)
                if outcome == "skipped":
                    inherited_skip = True
                elif target_key is not None:
                    parent_key = target_key

    def _case_parent_state(self, case):
        parent_key = self.initial_for_selection
        inherited_skip = False
        if case.suite_id in self.suite_actions:
            suite_outcome, suite_target_key = self.suite_actions[case.suite_id]
            if suite_outcome == "skipped":
                inherited_skip = True
            elif suite_target_key is not None:
                parent_key = suite_target_key
        return parent_key, inherited_skip

    def _case_copy_outcome(self, inherited_skip, existing):
        if inherited_skip:
            return "skipped", "containing suite was skipped"
        if existing is not None and self.options.already_copied == "reuse":
            return "reused", ALREADY_COPIED_REASON
        if existing is not None and self.options.already_copied == "skip":
            return "skipped", ALREADY_COPIED_REASON
        if existing is not None:
            return "copied", "copied before; copy-again option selected"
        return "copied", ""

    def _pinned_case_version(self, case, pinned_version_number):
        pinned_row = None
        if pinned_version_number is not None:
            pinned_row = next((row for row in case.versions
                               if row.version == pinned_version_number), None)
        return pinned_row or case.version_row()

    def _resolve_case_copy_name(self, title, parent_key, outcome, note):
        if outcome != "copied":
            return title, outcome, note
        taken = _taken_case_titles(
            self.target_project.id, parent_key, self.reserved_cases)
        item_name, conflicted, skip = _resolve_name(
            title, taken, self.options.name_conflict)
        if skip:
            return item_name, "skipped", "name conflict at target location"
        if conflicted and self.options.name_conflict == "suffix":
            note = (note + "; " if note else "") + \
                "renamed because of a target name conflict"
        return item_name, outcome, note

    def _plan_case_copy_item(self, cid):
        case = self.case_by_id[cid]
        parent_key, inherited_skip = self._case_parent_state(case)
        existing = _existing_copy(
            TMTestCase, self.target_project.id, self.source_project.code,
            _case_source_key(case))
        outcome, note = self._case_copy_outcome(inherited_skip, existing)
        pinned_version_number = (self.pinned_versions or {}).get(cid)
        version = self._pinned_case_version(case, pinned_version_number)
        title = version.title if version else case.identifier
        item_name, outcome, note = self._resolve_case_copy_name(
            title, parent_key, outcome, note)
        item = {
            "type": "case", "key": f"case:{case.id}", "source": case,
            "source_id": case.id, "source_identifier": case.identifier,
            "parent_key": parent_key, "outcome": outcome, "note": note,
            "existing_target_id": existing.id if existing else "",
            "existing_target_identifier": existing.identifier if existing else "",
            "title": item_name if outcome == "copied" else title,
            "dependencies": [], "pinned_version_number": pinned_version_number,
        }
        if outcome == "copied":
            item["dependencies"] = _case_dependencies(
                case, self.source_project, self.target_project, self.options,
                self.keyword_state, pinned_version_number=pinned_version_number)
        self.plan["case_items"].append(item)

    def _validate_atomic_policy(self):
        if self.options.invalid_policy != "atomic":
            return
        skipped = [i for i in self.plan["suite_items"] + self.plan["case_items"]
                   if i.get("source_id") and i["outcome"] == "skipped"]
        if skipped:
            self.plan["errors"].append(
                "Atomic copy cannot complete every selected object; choose "
                "'copy valid items, skip the rest' or adjust the copy options.")

    def build(self, preserve_case_hierarchy=False):
        if not self._validate_basic():
            return self.plan
        self._load_source_rows()
        if not self._validate_source_rows():
            return self.plan

        self.initial_for_selection = self._plan_wrapper_suite()
        if self.initial_for_selection is None:
            self.plan["errors"].append(
                "Wrapper suite conflicts at the target location.")
            return self.plan

        for root in _ordered_children(self.children, None):
            self._walk_suite(root, False, self.initial_for_selection, False)

        # Explicitly selected cases are appended after suite-contained cases;
        # containment wins when both were selected so hierarchy is preserved.
        for cid in self.explicit_case_ids:
            if cid not in self.ordered_case_ids:
                self.ordered_case_ids.append(cid)
        self.ordered_case_ids = list(dict.fromkeys(self.ordered_case_ids))

        if preserve_case_hierarchy:
            self._add_preserved_case_hierarchy()

        selected_object_count = len([
            i for i in self.plan["suite_items"] if not i.get("wrapper")
        ]) + len(self.ordered_case_ids)
        if selected_object_count > _copy_max_objects():
            self.plan["errors"].append(
                f"The selection contains {selected_object_count} objects, above the "
                f"configured maximum of {_copy_max_objects()} — split the selection.")
            return self.plan

        for cid in self.ordered_case_ids:
            self._plan_case_copy_item(cid)
        self.plan["relation_items"] = _case_relation_copy_items(
            self.source_project, self.target_project, self.ordered_case_ids,
            self.plan["case_items"])
        self._validate_atomic_policy()
        self.plan["counts"] = _summarize_plan(self.plan)
        self.plan["object_count"] = selected_object_count
        return self.plan


def _increment_plan_count(plan, object_type, outcome):
    counts = plan.setdefault("counts", {})
    bucket = counts.setdefault(object_type, {
        "copied": 0, "reused": 0, "skipped": 0, "dropped": 0, "total": 0})
    bucket[outcome] = bucket.get(outcome, 0) + 1
    bucket["total"] = bucket.get("total", 0) + 1


def _template_copy_plan_state(row, target_project):
    existing = TMTextTemplate.query.filter_by(
        scope="project", project_id=target_project.id,
        target_field=row.target_field, name=row.name).first()
    if existing is not None:
        return existing, "reused", "template already exists in target project"

    note = "project template copied"
    target_default = None
    if row.is_default:
        target_default = TMTextTemplate.query.filter_by(
            scope="project", project_id=target_project.id,
            target_field=row.target_field, is_default=True).first()
    if target_default is not None:
        note = TEMPLATE_COPY_DEFAULT_CONFLICT_NOTE
    return None, "copied", note


def include_project_templates_in_plan(plan) -> dict:
    """Plan the optional TPL-06 project-template asset copy.

    Templates are project-level support data rather than selected content, so
    they do not count towards the copy object's selection-size limit. Reuse is
    keyed by the same target-field/name uniqueness rule used by template
    administration and never overwrites a target project's existing template.
    """
    plan["template_items"] = []
    options = plan.get("normalized_options")
    enabled = bool(getattr(options, "copy_templates", False)) if options \
        is not None else bool((plan.get("options") or {}).get("copy_templates"))
    if not enabled:
        return plan
    source_project = plan["source_project"]
    target_project = plan["target_project"]
    rows = TMTextTemplate.query.filter_by(
        scope="project", project_id=source_project.id).order_by(
        TMTextTemplate.target_field, TMTextTemplate.name).all()
    for row in rows:
        existing, outcome, note = _template_copy_plan_state(
            row, target_project)
        item = {
            "type": "text_template", "source_id": row.id,
            "source_identifier": row.name,
            "target_field": row.target_field,
            "existing_target_id": existing.id if existing else "",
            "outcome": outcome, "note": note,
        }
        plan["template_items"].append(item)
        _increment_plan_count(plan, "text_template", outcome)
    return plan


def _execute_project_template_items(plan, run):
    target_project = plan["target_project"]
    user = plan["user"]
    for item in plan.get("template_items") or []:
        outcome, note = item.get("outcome", "dropped"), item.get("note", "")
        new_identifier, new_object_id = "", ""
        source = db.session.get(TMTextTemplate, item.get("source_id") or "")
        if source is None:
            outcome, note = "dropped", "source template no longer exists"
        elif outcome in {"copied", "reused"}:
            copied, outcome, note = copy_project_template(
                source, target_project, user.username)
            new_identifier, new_object_id = copied.name, copied.id
        _append_copy_item(
            run, "text_template", item.get("source_identifier", ""),
            item.get("source_id", ""), new_identifier, new_object_id,
            outcome, note)


def build_spec_copy_plan(user, source_project, target_project,
                         suite_ids: Iterable[str], case_ids: Iterable[str],
                         raw_options: dict | None,
                         preserve_case_hierarchy: bool = False,
                         pinned_versions: dict | None = None,
                         include_project_templates: bool = True) -> dict:
    """Build the mandatory dry-run plan without changing any source/target
    object. The same plan object shape is consumed by execution."""
    planner = SpecCopyPlanner(
        user, source_project, target_project, suite_ids, case_ids,
        raw_options, pinned_versions)
    plan = planner.build(preserve_case_hierarchy)
    if include_project_templates:
        include_project_templates_in_plan(plan)
    return plan


def _append_copy_item(run, object_type, source_identifier, source_object_id,
                      new_identifier, new_object_id, outcome, note):
    # The relationship collection is loaded once and does not track rows
    # created only by foreign key, so keep an execution-local counter; report
    # ordering otherwise collapses to position zero for every row.
    position = getattr(run, "_copy_item_position", None)
    if position is None:
        position = len(run.items)
    run._copy_item_position = position + 1
    row = TMCopyItem(
        copy_run_id=run.id, position=position, object_type=object_type,
        source_identifier=(source_identifier or "")[:64],
        source_object_id=source_object_id or "",
        new_identifier=(new_identifier or "")[:64],
        new_object_id=new_object_id or "", outcome=outcome,
        note=note or "")
    db.session.add(row)
    run.items.append(row)
    done = position + 1
    run.progress_done = done
    if run.id and (done == 1 or done % 10 == 0):
        write_copy_progress(run.id, done, int(run.progress_total or 0))
    checker = getattr(run, "_copy_cancel_checker", None)
    if checker is not None and done % 10 == 0 and checker():
        raise CopyCancelled("copy cancellation requested")
    return row


def _set_origin(obj, source_project, source_identifier, source_version, user, run):
    obj.origin_project_code = source_project.code
    obj.origin_identifier = source_identifier
    obj.origin_version = source_version
    obj.origin_copied_at = utcnow()
    obj.origin_copied_by = user.username
    obj.origin_copy_run_id = run.id


def _remap_attachment_refs(text: str, id_map: dict[str, str]) -> str:
    if not text or not id_map:
        return text or ""

    def replace(match):
        old = match.group(1)
        return f"attachment:{id_map.get(old, old)}"

    return re.sub(r"attachment:([A-Za-z0-9]+)", replace, text)


def _copy_one_attachment(dep, target_project, object_type, object_id, user,
                         written_files):
    source = db.session.get(TMAttachment, dep["source_id"])
    if source is None:
        raise AttachmentValidationError("source attachment no longer exists")
    new_attachment_id = new_id()
    relative, destination = copy_attachment_file(
        source, target_project.id, new_attachment_id)
    # Register compensation immediately after the byte copy succeeds —
    # a database flush failure must not leave an unreferenced object.
    written_files.append((relative, destination))
    row = TMAttachment(
        id=new_attachment_id, project_id=target_project.id,
        object_type=object_type, object_id=object_id,
        filename=source.filename, content_type=source.content_type,
        size_bytes=source.size_bytes, checksum_sha256=source.checksum_sha256,
        storage_path=relative, storage_destination=destination,
        description=source.description, uploaded_by=user.username,
        uploaded_by_id=getattr(user, "id", None))
    db.session.add(row)
    db.session.flush()
    return row


def _process_attachment_dependency(dep, target_project, object_type, object_id,
                                   user, written_files, attachment_map_out,
                                   outcome, note):
    new_identifier, new_object_id = "", ""
    try:
        copied = _copy_one_attachment(
            dep, target_project, object_type, object_id, user,
            written_files)
        new_identifier, new_object_id = copied.filename, copied.id
        attachment_map_out[dep["source_id"]] = copied.id
    except (AttachmentValidationError, OSError, TMStorageError) as exc:
        outcome, note = "dropped", str(exc)
    return outcome, note, new_identifier, new_object_id


def _process_custom_field_dependency(dep, target_project, object_type,
                                     object_id, outcome, note):
    new_identifier, new_object_id = "", ""
    field = db.session.get(TMCustomField, dep["field_id"])
    if field is None:
        return "dropped", "custom field no longer exists", "", ""
    if TMCustomFieldProject.query.filter_by(
            project_id=target_project.id, field_id=field.id).first() is None:
        db.session.add(TMCustomFieldProject(
            project_id=target_project.id, field_id=field.id))
    db.session.add(TMCustomFieldValue(
        field_id=field.id, object_type=object_type,
        object_id=object_id, value=dep.get("value", "")))
    new_identifier, new_object_id = field.name, field.id
    return outcome, note, new_identifier, new_object_id


def _target_keyword(dep, target_project, outcome, keyword_map):
    name = dep.get("keyword_name", "")
    keyword = keyword_map.get(name)
    if keyword is None:
        keyword = TMKeyword.query.filter_by(
            project_id=target_project.id, name=name).first()
    if keyword is None and outcome == "copied":
        keyword = TMKeyword(
            project_id=target_project.id, name=name,
            description=dep.get("keyword_description", ""))
        db.session.add(keyword)
        db.session.flush()
    if keyword is not None:
        keyword_map[name] = keyword
    return name, keyword


def _assign_keyword_link(keyword, object_type, object_id):
    if object_type == "case_version":
        if TMCaseVersionKeyword.query.filter_by(
                keyword_id=keyword.id, version_id=object_id).first() is None:
            db.session.add(TMCaseVersionKeyword(
                keyword_id=keyword.id, version_id=object_id))
        return True
    if object_type == "requirement":
        if TMRequirementKeyword.query.filter_by(
                keyword_id=keyword.id,
                requirement_id=object_id).first() is None:
            db.session.add(TMRequirementKeyword(
                keyword_id=keyword.id,
                requirement_id=object_id))
        return True
    return False


def _process_keyword_dependency(dep, target_project, object_type, object_id,
                                keyword_map, outcome, note):
    _name, keyword = _target_keyword(dep, target_project, outcome, keyword_map)
    if keyword is None:
        return "dropped", "keyword could not be created in target", "", ""
    if not _assign_keyword_link(keyword, object_type, object_id):
        outcome, note = "dropped", "keywords cannot be assigned to this object type"
    if outcome in ("copied", "reused"):
        return outcome, note, keyword.name, keyword.id
    return outcome, note, "", ""


def _process_coverage_dependency(dep, target_project, object_id, outcome, note):
    req = db.session.get(TMRequirement, dep.get("target_requirement_id", ""))
    if req is None or req.project_id != target_project.id:
        return "dropped", "matched requirement no longer exists in target", "", ""
    if TMReqCaseLink.query.filter_by(
            requirement_id=req.id, case_id=object_id).first() is None:
        db.session.add(TMReqCaseLink(
            requirement_id=req.id, case_id=object_id,
            requirement_version=req.current_version))
    return outcome, note, req.identifier, req.id


def _active_target_project_link(dep, target_project):
    project_link = db.session.get(
        TMProjectLink, dep.get("target_project_link_id", ""))
    if project_link is None or project_link.state != LINK_ACTIVE or \
            project_link.tm_project_id != target_project.id:
        return None
    return project_link


def _duplicate_automation_link(project_link, dep, object_id):
    return TMObjectLink.query.filter_by(
        project_link_id=project_link.id, kind="case",
        tm_object_type="case", tm_object_id=object_id,
        to_object_type=dep.get("to_object_type", ""),
        to_object_id=dep.get("to_object_id", "")).filter(
        TMObjectLink.state != LINK_DETACHED).first()


def _copy_automation_dependency_link(project_link, dep, object_id, user):
    copied_link = TMObjectLink(
        id=new_id(), project_link_id=project_link.id,
        kind="case", tm_object_type="case",
        tm_object_id=object_id,
        to_object_type=dep.get("to_object_type", ""),
        to_object_id=dep.get("to_object_id", ""),
        state=LINK_ACTIVE, last_verified_at=utcnow(),
        created_by=user.username)
    db.session.add(copied_link)
    db.session.flush()
    db.session.add(TMLinkEvent(
        id=new_id(), project_link_id=project_link.id,
        object_link_id=copied_link.id,
        event="object.created", actor=user.username,
        detail=f"case automation link copied from {dep.get('source_identifier', '')}"[:512]))
    return copied_link


def _process_automation_dependency(dep, target_project, object_id, user,
                                   outcome, note):
    project_link = _active_target_project_link(dep, target_project)
    if project_link is None:
        return "dropped", "shared Arktos Firn project bridge is no longer active", "", ""
    duplicate = _duplicate_automation_link(project_link, dep, object_id)
    if duplicate is not None:
        return "reused", "target case already has this automation link", \
            dep.get("source_identifier", ""), duplicate.id
    copied_link = _copy_automation_dependency_link(
        project_link, dep, object_id, user)
    return outcome, note, dep.get("source_identifier", ""), copied_link.id


def _dependency_initial_state(dep):
    return dep["outcome"], dep.get("note", ""), "", ""


def _process_one_dependency(dep, target_project, object_type, object_id, user,
                            written_files, keyword_map, attachment_map_out):
    outcome, note, new_identifier, new_object_id = _dependency_initial_state(dep)
    if dep["type"] == "attachment" and outcome == "copied":
        return _process_attachment_dependency(
            dep, target_project, object_type, object_id, user,
            written_files, attachment_map_out, outcome, note)
    if dep["type"] == "custom_field_value" and outcome == "copied":
        return _process_custom_field_dependency(
            dep, target_project, object_type, object_id, outcome, note)
    if dep["type"] == "keyword" and outcome in ("copied", "reused"):
        return _process_keyword_dependency(
            dep, target_project, object_type, object_id,
            keyword_map, outcome, note)
    if dep["type"] == "coverage_link" and outcome == "copied":
        return _process_coverage_dependency(
            dep, target_project, object_id, outcome, note)
    if dep["type"] == "automation_link" and outcome == "copied":
        return _process_automation_dependency(
            dep, target_project, object_id, user, outcome, note)
    if dep["type"] == "user" and outcome == "copied":
        # User dependencies are mapping decisions made while planning;
        # object ownership is applied by the object copier itself.
        new_identifier = dep.get("source_identifier", "")
    return outcome, note, new_identifier, new_object_id


def _dependency_matches_step(dep, step_source_id):
    if step_source_id:
        return dep.get("owner_step_source_id") == step_source_id
    return not dep.get("owner_step_source_id")


def _process_dependencies(deps, target_project, object_type, object_id, user,
                          run, written_files, keyword_map,
                          attachment_map_out, step_source_id=""):
    processed_object_ids = {}
    for dep in deps:
        if not _dependency_matches_step(dep, step_source_id):
            continue
        outcome, note, new_identifier, new_object_id = \
            _process_one_dependency(
                dep, target_project, object_type, object_id, user,
                written_files, keyword_map, attachment_map_out)
        if new_object_id:
            processed_object_ids[(dep["type"], dep.get("source_id", ""))] = \
                new_object_id
        _append_copy_item(
            run, dep["type"], dep.get("source_identifier", ""),
            dep.get("source_id", ""), new_identifier, new_object_id,
            outcome, note)
    return processed_object_ids


def _resolve_parent_suite_id(parent_key, created_suite_keys):
    if parent_key == "root":
        return None
    if parent_key.startswith(EXISTING_PREFIX):
        return parent_key.split(":", 1)[1]
    if parent_key.startswith("planned:"):
        return created_suite_keys.get(parent_key.split(":", 1)[1])
    return None


def _version_keyword_dependencies(case_dependencies, source_version):
    return [dep for dep in case_dependencies
            if dep["type"] == "keyword"
            and dep.get("source_version_number") == source_version.version]


def _copy_versions(source_case, new_case, user, options, run, target_project,
                   written_files, keyword_map, case_attachment_map,
                   title_override="", pinned_version_number=None):
    versions = _copied_versions(source_case, options.version_mode,
                                pinned_version_number)
    version_pairs = []
    full = options.version_mode == "full"
    for source_version in versions:
        number = source_version.version if full else 1
        if full:
            change_note = source_version.change_note
        else:
            change_note = (f"Copied from {source_case.identifier} "
                           f"v{source_version.version}")
        author = source_version.author if options.keep_original_author else user.username
        use_title = (title_override if title_override and
                     number == new_case.current_version else source_version.title)
        new_version = TMTestCaseVersion(
            case_id=new_case.id, version=number,
            title=_remap_attachment_refs(use_title, case_attachment_map),
            summary=_remap_attachment_refs(source_version.summary, case_attachment_map),
            preconditions=_remap_attachment_refs(source_version.preconditions, case_attachment_map),
            postconditions=_remap_attachment_refs(source_version.postconditions, case_attachment_map),
            execution_type=source_version.execution_type,
            importance=source_version.importance,
            author=author, change_note=change_note)
        db.session.add(new_version)
        db.session.flush()
        version_pairs.append((source_version, new_version))
        version_keyword_deps = _version_keyword_dependencies(
            new_case._copy_dependencies, source_version)
        _process_dependencies(
            version_keyword_deps, target_project, "case_version",
            new_version.id, user, run, written_files, keyword_map, {})
        for step in source_version.steps:
            new_step = TMStep(
                version_id=new_version.id, order=step.order,
                action=step.action, expected=step.expected)
            db.session.add(new_step)
            db.session.flush()
            step_attachment_map: dict[str, str] = {}
            step_deps = [dep for dep in new_case._copy_dependencies
                         if dep["type"] == "attachment"]
            _process_dependencies(
                step_deps, target_project, "step", new_step.id, user, run,
                written_files, keyword_map, step_attachment_map,
                step_source_id=step.id)
            new_step.action = _remap_attachment_refs(
                new_step.action, step_attachment_map)
            new_step.expected = _remap_attachment_refs(
                new_step.expected, step_attachment_map)
    return version_pairs


def _spec_execution_context(plan, run, written_files):
    return {
        "source_project": plan["source_project"],
        "target_project": plan["target_project"],
        "user": plan["user"],
        "options": plan["normalized_options"],
        "run": run,
        "written_files": written_files,
        "created_suite_keys": {},
        "keyword_map": {},
    }


def _execute_copied_suite_item(item, ctx, suite_map, parent_id):
    source = item["source"]
    suite = TMSuite(
        project_id=ctx["target_project"].id, parent_id=parent_id,
        name=item["name"][:255], description=item["description"],
        details=item["details"], order=item["order"])
    db.session.add(suite)
    db.session.flush()
    ctx["created_suite_keys"][item["key"]] = suite.id
    if source is not None:
        suite_map[source.id] = suite
        if ctx["options"].keep_origin:
            _set_origin(suite, ctx["source_project"],
                        _suite_source_key(source), None, ctx["user"], ctx["run"])
    attachment_map: dict[str, str] = {}
    _process_dependencies(
        item["dependencies"], ctx["target_project"], "suite", suite.id,
        ctx["user"], ctx["run"], ctx["written_files"],
        ctx["keyword_map"], attachment_map)
    suite.description = _remap_attachment_refs(
        suite.description, attachment_map)
    suite.details = _remap_attachment_refs(
        suite.details, attachment_map)
    _append_copy_item(
        ctx["run"], "suite", item["source_identifier"], item["source_id"],
        suite.id, suite.id, "copied", item["note"])


def _execute_suite_item(item, ctx, suite_map):
    parent_id = _resolve_parent_suite_id(
        item["parent_key"], ctx["created_suite_keys"])
    if item["outcome"] == "copied":
        _execute_copied_suite_item(item, ctx, suite_map, parent_id)
        return
    if item["outcome"] == "reused":
        ctx["created_suite_keys"][item["key"]] = item["existing_target_id"]
        existing = db.session.get(TMSuite, item["existing_target_id"])
        if existing is not None and item["source_id"]:
            suite_map[item["source_id"]] = existing
        _append_copy_item(
            ctx["run"], "suite", item["source_identifier"], item["source_id"],
            item["existing_target_identifier"], item["existing_target_id"],
            "reused", item["note"])
        return
    _append_copy_item(
        ctx["run"], "suite", item["source_identifier"], item["source_id"],
        "", "", "skipped", item["note"])


def _new_copied_case(source, ctx, parent_id):
    options = ctx["options"]
    case = TMTestCase(
        project_id=ctx["target_project"].id, suite_id=parent_id,
        execution_type=source.execution_type,
        importance=source.importance,
        status=(source.status if options.status_mode == "keep"
                else TMMainStatus.DRAFT),
        owner=ctx["user"].username,
        estimated_minutes=source.estimated_minutes,
        order=source.order,
        current_version=(source.current_version
                         if options.version_mode == "full" else 1),
        not_automatable=source.not_automatable,
        not_automatable_reason=source.not_automatable_reason,
        created_by=ctx["user"].username)
    case.identifier = ctx["target_project"].next_identifier("TC")
    db.session.add(case)
    db.session.flush()
    return case


def _set_copied_case_origin(item, source, case, ctx):
    if not ctx["options"].keep_origin:
        return
    origin_version = (source.current_version
                      if ctx["options"].version_mode == "full"
                      else (item.get("pinned_version_number")
                            or source.current_version))
    _set_origin(case, ctx["source_project"], source.identifier,
                origin_version, ctx["user"], ctx["run"])


def _process_copied_case_dependencies(item, source, case, ctx):
    # Dependency rows are carried on the transient ORM object for
    # step-version copying; it is never persisted as a column.
    case._copy_dependencies = item["dependencies"]
    case_attachment_map: dict[str, str] = {}
    case_level_attachments = [
        dep for dep in item["dependencies"]
        if dep["type"] == "attachment"
        and not dep.get("owner_step_source_id")]
    _process_dependencies(
        case_level_attachments, ctx["target_project"], "case", case.id,
        ctx["user"], ctx["run"], ctx["written_files"],
        ctx["keyword_map"], case_attachment_map)
    version_pairs = _copy_versions(
        source, case, ctx["user"], ctx["options"], ctx["run"],
        ctx["target_project"], ctx["written_files"], ctx["keyword_map"],
        case_attachment_map, title_override=item["title"],
        pinned_version_number=item.get("pinned_version_number"))
    sync_case_classification_from_version(case, case.version_row())
    non_attachment_deps = [
        dep for dep in item["dependencies"]
        if dep["type"] not in {"attachment", "keyword"}]
    empty_map: dict[str, str] = {}
    processed = _process_dependencies(
        non_attachment_deps, ctx["target_project"], "case", case.id,
        ctx["user"], ctx["run"], ctx["written_files"],
        ctx["keyword_map"], empty_map)
    # Script links are version content, but their Firn provenance can only
    # point at the copied case's own object link after the case-level
    # automation dependency has been processed. Copy them now with that
    # explicit mapping; dropped automation links leave repository/path/ref
    # content without a cross-project source-object reference.
    automation_link_map = {}
    for (dep_type, source_link_id), mapped_id in processed.items():
        if dep_type != "automation_link":
            continue
        mapped_link = db.session.get(TMObjectLink, mapped_id)
        automation_link_map[source_link_id] = (
            mapped_id, mapped_link.to_object_id if mapped_link else "")
    from .repo_svc import copy_script_links
    for source_version, copied_version in version_pairs:
        copy_script_links(
            source_version, copied_version, preserve_automation=False,
            project_id=ctx["target_project"].id,
            automation_link_map=automation_link_map)


def _execute_copied_case_item(item, source, ctx, case_map):
    parent_id = _resolve_parent_suite_id(
        item["parent_key"], ctx["created_suite_keys"])
    case = _new_copied_case(source, ctx, parent_id)
    case_map[source.id] = case
    _set_copied_case_origin(item, source, case, ctx)
    _process_copied_case_dependencies(item, source, case, ctx)
    _append_copy_item(
        ctx["run"], "case", source.identifier, source.id,
        case.identifier, case.id, "copied", item["note"])


def _execute_case_item(item, ctx, case_map):
    source = item["source"]
    if item["outcome"] == "copied":
        _execute_copied_case_item(item, source, ctx, case_map)
        return
    if item["outcome"] == "reused":
        existing = db.session.get(TMTestCase, item["existing_target_id"])
        if existing is not None:
            case_map[source.id] = existing
        _append_copy_item(
            ctx["run"], "case", item["source_identifier"], item["source_id"],
            item["existing_target_identifier"], item["existing_target_id"],
            "reused", item["note"])
        return
    _append_copy_item(
        ctx["run"], "case", item["source_identifier"], item["source_id"],
        "", "", "skipped", item["note"])


def _case_relation_target_text(left, relation_type, right):
    return f"{left.identifier} {relation_type.forward_label} {right.identifier}"


def _recreate_case_relation(plan, relation, case_map):
    """Create or reuse one target relation; return outcome/note/label/id."""
    from .relation_svc import (RelationError, create_relation,
                               find_duplicate_relation)
    target_project = plan["target_project"]
    left = case_map.get(relation.case_id)
    right = case_map.get(relation.related_case_id)
    if left is None or right is None:
        return "dropped", "one relation endpoint has no target copy", "", ""
    existing = find_duplicate_relation(
        target_project.id, left.id, right.id, relation.relation_type)
    if existing is not None:
        return ("reused", "relation already exists in target",
                _case_relation_target_text(left, existing.relation_type, right),
                existing.id)
    try:
        created = create_relation(target_project, left, right,
                                  relation.relation_type,
                                  plan["user"].username)
        db.session.flush()
    except RelationError as exc:
        return "dropped", exc.message, "", ""
    return ("copied", "both relation endpoints are in the copy set",
            _case_relation_target_text(left, created.relation_type, right),
            created.id)


def _execute_case_relation_items(plan, run, case_map):
    """Recreate/report REL-09 relations after every endpoint case exists."""
    for item in plan.get("relation_items") or []:
        relation = db.session.get(
            TMTestCaseRelation, item.get("source_id") or "")
        outcome, note = item.get("outcome", "dropped"), item.get("note", "")
        new_identifier, new_object_id = "", ""
        if relation is None:
            outcome, note = "dropped", "source relation no longer exists"
        elif outcome in {"copied", "reused"}:
            outcome, note, new_identifier, new_object_id = (
                _recreate_case_relation(plan, relation, case_map))
        _append_copy_item(
            run, "case_relation", item.get("source_identifier", ""),
            item.get("source_id", ""), new_identifier, new_object_id,
            outcome, note)


def _execute_spec_copy_items(plan, run, written_files):
    """Create/reuse the suite and case rows of a specification plan inside
    an already-open copy-run transaction. Returns source-object → target-object
    maps so composite copies can recreate links across object types."""
    ctx = _spec_execution_context(plan, run, written_files)
    suite_map: dict[str, TMSuite] = {}
    case_map: dict[str, TMTestCase] = {}
    for item in plan["suite_items"]:
        _execute_suite_item(item, ctx, suite_map)
    for item in plan["case_items"]:
        _execute_case_item(item, ctx, case_map)
    _execute_case_relation_items(plan, run, case_map)
    return {"suites": suite_map, "cases": case_map}


def _store_run_counts(run):
    counts: dict[str, dict[str, int]] = {}
    for row in run.items:
        bucket = counts.setdefault(row.object_type, {
            "copied": 0, "reused": 0, "skipped": 0, "dropped": 0,
            "total": 0})
        bucket[row.outcome] = bucket.get(row.outcome, 0) + 1
        bucket["total"] += 1
    run.counts_json = json.dumps(counts, sort_keys=True)


def _discard_written_files(written_files):
    """Best-effort compensation for bytes written before an atomic-copy
    rollback. Entries are (storage reference, destination id); deletion
    failures are safe because the rows they would have belonged to were
    rolled back and the orphan maintenance check can report the object."""
    for relative, destination in written_files:
        try:
            backend = backend_for_destination(destination, PURPOSE_ATTACHMENT)
            run_bounded(lambda backend=backend, relative=relative: backend.delete(relative))
        except Exception:
            pass


def _copy_run_for_execution(plan, content_mode, existing_run, now):
    source_project = plan["source_project"]
    target_project = plan["target_project"]
    user = plan["user"]
    if existing_run is not None:
        run = db.session.get(TMCopyRun, existing_run.id)
        if run is None:
            raise CopyExecutionError("queued copy run no longer exists")
        run.content_mode = content_mode
        run.options_json = json.dumps(plan["options"], sort_keys=True)
        run.status = "running"
        run.error = ""
        run.started_at = run.started_at or now
        run.progress_message = "running atomic copy"
    else:
        run = TMCopyRun(
            source_project_id=source_project.id,
            target_project_id=target_project.id,
            content_mode=content_mode,
            options_json=json.dumps(plan["options"], sort_keys=True),
            status="running", created_by=user.username,
            created_by_id=getattr(user, "id", None), started_at=now,
            progress_message="running atomic copy")
    # These fields are inexpensive idempotent writes; setting them on both
    # immediate and worker-claimed rows keeps the report shape consistent.
    run.source_project_id = source_project.id
    run.target_project_id = target_project.id
    run.created_by = run.created_by or user.username
    run.created_by_id = run.created_by_id or getattr(user, "id", None)
    if not run.progress_total:
        run.progress_total = sum(int(row.get("total", 0) or 0)
                                 for row in (plan.get("counts") or {}).values())
    return run


def _complete_atomic_copy_run(plan, run, worker, written_files, cancel_checker):
    db.session.flush()
    worker(run, written_files)
    _execute_project_template_items(plan, run)
    if cancel_checker is not None and cancel_checker():
        raise CopyCancelled("copy cancellation requested")
    _store_run_counts(run)
    run.status = "completed"
    run.progress_done = run.progress_total or run.progress_done
    run.progress_message = "completed"
    run.finished_at = utcnow()
    _write_copy_completion_audit(plan, run)
    db.session.commit()
    clear_copy_progress(run.id)


def _rollback_copy_files(run, written_files):
    written_paths = list(written_files)
    db.session.rollback()
    _discard_written_files(written_paths)
    clear_copy_progress(run.id)


def _mark_run_cancelled(cancelled):
    cancelled.status = "cancelled"
    cancelled.cancel_requested = True
    cancelled.error = ""
    cancelled.progress_message = "cancelled before commit; no partial result"
    cancelled.finished_at = utcnow()


def _handle_copy_cancelled(exc, run, plan, existing_run, written_files):
    _rollback_copy_files(run, written_files)
    source_project = plan["source_project"]
    target_project = plan["target_project"]
    user = plan["user"]
    cancelled = (db.session.get(TMCopyRun, run.id)
                 if existing_run is not None else None)
    if cancelled is not None:
        _mark_run_cancelled(cancelled)
        record_audit(user.username, "tm.copy.cancelled",
                     f"{source_project.code}->{target_project.code}: no partial result")
        emit_operational(
            TM_COPY_PERMISSION, "copy cancelled before commit; no partial result",
            severity="warning", category="system",
            project_id=target_project.id)
        return cancelled
    emit_operational(
        TM_COPY_PERMISSION, "copy cancelled before commit; no partial result",
        severity="warning", category="system",
        project_id=target_project.id)
    raise CopyExecutionError(str(exc)) from exc


def _failure_copy_run(plan, content_mode, run, existing_run, now):
    source_project = plan["source_project"]
    target_project = plan["target_project"]
    user = plan["user"]
    failure = (db.session.get(TMCopyRun, run.id)
               if existing_run is not None else None)
    if failure is None:
        failure = TMCopyRun(
            source_project_id=source_project.id,
            target_project_id=target_project.id,
            content_mode=content_mode,
            options_json=json.dumps(plan["options"], sort_keys=True),
            created_by=user.username,
            created_by_id=getattr(user, "id", None), started_at=now)
        db.session.add(failure)
    return failure


def _handle_copy_failure(exc, run, plan, content_mode, existing_run,
                         written_files, now):
    _rollback_copy_files(run, written_files)
    failure = _failure_copy_run(
        plan, content_mode, run, existing_run, now)
    failure.content_mode = content_mode
    failure.options_json = json.dumps(plan["options"], sort_keys=True)
    failure.status = "failed"
    failure.error = str(exc)[:4000]
    failure.progress_message = "failed; transaction rolled back"
    failure.started_at = failure.started_at or now
    failure.finished_at = utcnow()
    db.session.commit()
    emit_operational(
        TM_COPY_PERMISSION, f"copy failed atomically: {exc}", severity="error",
        category="system", project_id=plan["target_project"].id)
    raise CopyExecutionError(str(exc)) from exc


def _write_copy_completion_audit(plan, run):
    source_project = plan["source_project"]
    target_project = plan["target_project"]
    user = plan["user"]
    copied = sum(row.outcome == "copied" for row in run.items)
    reused = sum(row.outcome == "reused" for row in run.items)
    skipped = sum(row.outcome in ("skipped", "dropped") for row in run.items)
    detail = (f"{source_project.code}->{target_project.code}: "
              f"{copied} copied, {reused} reused, {skipped} skipped/dropped")
    # The audit store is global rather than project-keyed; the source and
    # target halves of a cross-project operation are therefore explicit,
    # separate entries (CPY-52).
    from ..audit_foundation import write_audit_record
    changes={"copied": {"old": 0, "new": copied},
             "reused": {"old": 0, "new": reused},
             "skipped_or_dropped": {"old": 0, "new": skipped}}
    write_audit_record(
        user.username, "tm.copy.completed", f"source {detail}",
        actor_user=user, event_code="tm.object_copied",
        object_type="copy_run", object_id=run.id,
        project_id=source_project.id, changes=changes)
    if source_project.id != target_project.id:
        write_audit_record(
            user.username, "tm.copy.completed", f"target {detail}",
            actor_user=user, event_code="tm.object_copied",
            object_type="copy_run", object_id=run.id,
            project_id=target_project.id, changes=changes)


def _execute_atomic_copy(plan, content_mode: str, worker,
                         existing_run=None, cancel_checker=None) -> TMCopyRun:
    """Run one confirmed plan in a single database transaction. Attachment
    bytes written before a failure are removed because database rollback
    cannot undo filesystem storage. Background callers pass their already
    durable queued run as ``existing_run``; cancellation is checked before
    the final commit so a cancelled job also leaves no partial result."""
    if plan.get("errors"):
        raise CopyValidationError("; ".join(plan["errors"]))
    now = utcnow()
    run = _copy_run_for_execution(plan, content_mode, existing_run, now)
    run._copy_cancel_checker = cancel_checker
    db.session.add(run)
    written_files: list[str] = []
    try:
        _complete_atomic_copy_run(plan, run, worker, written_files, cancel_checker)
    except CopyCancelled as exc:
        return _handle_copy_cancelled(
            exc, run, plan, existing_run, written_files)
    except Exception as exc:
        _handle_copy_failure(
            exc, run, plan, content_mode, existing_run, written_files, now)
    return run


def execute_spec_copy(plan, existing_run=None, cancel_checker=None) -> TMCopyRun:
    """Execute a confirmed specification dry-run plan atomically."""
    def worker(run, written_files):
        _execute_spec_copy_items(plan, run, written_files)

    return _execute_atomic_copy(
        plan, "specification", worker, existing_run=existing_run,
        cancel_checker=cancel_checker)
