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
from .models import (TMCaseKeyword, TMCustomField, TMCustomFieldProject,
                     TMCustomFieldValue, TMKeyword, TMMainStatus,
                     TMProjectStatus, TMReqCaseLink, TMRequirement,
                     TMRequirementKeyword, TMStep, TMSuite, TMTestCase,
                     TMTestCaseVersion, new_id, tm_setting, utcnow)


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
        }


def normalize_options(raw: dict | None, same_project: bool) -> NormalizedCopyOptions:
    raw = raw or {}

    def truth(key, default=False):
        value = raw.get(key, default)
        if isinstance(value, str):
            return value in ("1", "true", "yes", "on")
        return bool(value)

    def choice(key, default, allowed):
        value = raw.get(key) or default
        return value if value in allowed else default

    configured_conflict = tm_setting(
        "copy.default_name_conflict", "suffix") or "suffix"
    if configured_conflict not in ("suffix", "skip", "allow"):
        configured_conflict = "suffix"
    if same_project:
        default_status = "keep"
    else:
        configured_reset = tm_setting("copy.default_reset_status", "1")
        default_status = "keep" if configured_reset in ("0", "false", "no") else "reset"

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
    if parent_key.startswith("existing:"):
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
        return "existing:" + item["existing_target_id"]
    return None


def _attachment_dependencies(object_type: str, object_id: str, copy_files: bool,
                             owner_step_source_id: str = "") -> list[dict]:
    rows = TMAttachment.query.filter_by(
        object_type=object_type, object_id=object_id).order_by(
        TMAttachment.created_at).all()
    deps = []
    limit = max_attachment_bytes()
    for row in rows:
        outcome = "copied"
        note = ""
        if not copy_files:
            outcome, note = "dropped", "attachments disabled for this copy"
        else:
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
        deps.append({
            "type": "attachment", "source_id": row.id,
            "source_identifier": row.filename, "outcome": outcome,
            "note": note, "owner_step_source_id": owner_step_source_id,
        })
    return deps


def _custom_field_dependencies(object_type: str, object_id: str,
                               target_project, enable_missing: bool) -> list[dict]:
    enabled = {row.field_id for row in TMCustomFieldProject.query.filter_by(
        project_id=target_project.id).all()}
    deps = []
    for value in TMCustomFieldValue.query.filter_by(
            object_type=object_type, object_id=object_id).all():
        field = db.session.get(TMCustomField, value.field_id)
        outcome, note = "copied", ""
        if not target_project.opt_custom_fields:
            outcome, note = "dropped", "custom fields are disabled in the target project"
        elif field is None or field.retired:
            outcome, note = "dropped", "custom field no longer exists or is retired"
        elif object_type not in field.applies_to.split(","):
            outcome, note = "dropped", "custom field does not apply to this object type"
        elif field.id not in enabled and not enable_missing:
            outcome, note = "dropped", "custom field is not enabled in the target project"
        elif validate_value(field, value.value):
            outcome, note = "dropped", validate_value(field, value.value)
        elif field.id not in enabled:
            note = "custom field will be enabled in the target project"
        deps.append({
            "type": "custom_field_value", "source_id": value.id,
            "source_identifier": field.name if field else value.field_id,
            "field_id": value.field_id, "value": value.value,
            "outcome": outcome, "note": note,
        })
    return deps


def _keyword_dependencies_for_links(keyword_links, target_project,
                                    missing_mode: str,
                                    keyword_state: dict) -> list[dict]:
    deps = []
    for link in keyword_links:
        keyword = db.session.get(TMKeyword, link.keyword_id)
        if keyword is None:
            deps.append({
                "type": "keyword", "source_id": link.keyword_id,
                "source_identifier": link.keyword_id, "keyword_name": "",
                "outcome": "dropped", "note": "source keyword no longer exists",
            })
            continue
        existing = TMKeyword.query.filter_by(
            project_id=target_project.id, name=keyword.name).first()
        state_key = keyword.name
        if existing is not None:
            outcome, note = "reused", "matched by name in target"
        elif state_key in keyword_state:
            outcome, note = "reused", "created earlier in this copy run"
        elif missing_mode == "create":
            outcome, note = "copied", "missing keyword will be created in target"
            keyword_state[state_key] = True
        else:
            outcome, note = "dropped", "missing keywords are dropped by option"
        deps.append({
            "type": "keyword", "source_id": keyword.id,
            "source_identifier": keyword.name, "keyword_name": keyword.name,
            "keyword_description": keyword.description,
            "outcome": outcome, "note": note,
        })
    return deps


def _keyword_dependencies(case, target_project, missing_mode: str,
                          keyword_state: dict) -> list[dict]:
    return _keyword_dependencies_for_links(
        TMCaseKeyword.query.filter_by(case_id=case.id).all(),
        target_project, missing_mode, keyword_state)


def _requirement_keyword_dependencies(req, target_project, missing_mode: str,
                                      keyword_state: dict) -> list[dict]:
    return _keyword_dependencies_for_links(
        TMRequirementKeyword.query.filter_by(requirement_id=req.id).all(),
        target_project, missing_mode, keyword_state)


def _coverage_dependencies(case, target_project, match_by_title: bool) -> list[dict]:
    deps = []
    if not target_project.opt_requirements:
        for link in TMReqCaseLink.query.filter_by(case_id=case.id).all():
            req = db.session.get(TMRequirement, link.requirement_id)
            deps.append({
                "type": "coverage_link", "source_id": link.requirement_id,
                "source_identifier": req.identifier if req else link.requirement_id,
                "outcome": "dropped",
                "note": "requirements are disabled in the target project",
            })
        return deps
    for link in TMReqCaseLink.query.filter_by(case_id=case.id).all():
        source_req = db.session.get(TMRequirement, link.requirement_id)
        if source_req is None:
            deps.append({
                "type": "coverage_link", "source_id": link.requirement_id,
                "source_identifier": link.requirement_id, "outcome": "dropped",
                "note": "source requirement no longer exists",
            })
            continue
        target_req = None
        note = ""
        if match_by_title:
            if source_req.project_id == target_project.id:
                target_req = source_req
            else:
                source_version = source_req.version_row()
                title = source_version.title if source_version else ""
                matches = []
                for candidate in TMRequirement.query.filter_by(
                        project_id=target_project.id).all():
                    version = candidate.version_row()
                    if version is not None and version.title == title:
                        matches.append(candidate)
                if len(matches) == 1:
                    target_req = matches[0]
                elif len(matches) > 1:
                    note = "exact-title match is ambiguous in target"
                else:
                    note = "no exact-title requirement match in target"
        else:
            note = "links outside the copied object set are dropped by option"
        if target_req is not None:
            deps.append({
                "type": "coverage_link", "source_id": source_req.id,
                "source_identifier": source_req.identifier,
                "target_requirement_id": target_req.id,
                "target_identifier": target_req.identifier,
                "outcome": "copied", "note": "matched by exact title in target",
            })
        else:
            deps.append({
                "type": "coverage_link", "source_id": source_req.id,
                "source_identifier": source_req.identifier,
                "outcome": "dropped", "note": note,
            })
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
        return None, "source and target projects are not both linked to Test Orchestrator"
    if source_link.to_project_id != target_link.to_project_id:
        return None, "source and target projects are not linked to the same Test Orchestrator project"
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
        case, target_project, options.keyword_missing, keyword_state))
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


def _summarize_plan(plan) -> dict:
    counts: dict[str, dict[str, int]] = {}

    def add(object_type, outcome):
        row = counts.setdefault(object_type, {
            "copied": 0, "reused": 0, "skipped": 0, "dropped": 0, "total": 0})
        row[outcome] = row.get(outcome, 0) + 1
        row["total"] += 1

    for item in plan["suite_items"] + plan["case_items"]:
        if item.get("source_id") or item.get("wrapper"):
            add(item["type"], item["outcome"])
        for dep in item.get("dependencies", []):
            add(dep["type"], dep["outcome"])
    return counts


def build_spec_copy_plan(user, source_project, target_project,
                         suite_ids: Iterable[str], case_ids: Iterable[str],
                         raw_options: dict | None,
                         preserve_case_hierarchy: bool = False,
                         pinned_versions: dict | None = None) -> dict:
    """Build the mandatory dry-run plan without changing any source/target
    object. The same plan object shape is consumed by execution."""
    options = normalize_options(raw_options, source_project.id == target_project.id)
    plan = {
        "source_project": source_project, "target_project": target_project,
        "user": user, "options": options.as_dict(),
        "normalized_options": options,
        "suite_items": [], "case_items": [], "errors": [], "counts": {},
    }
    if target_project.status != TMProjectStatus.ACTIVE:
        plan["errors"].append("The target project must be Active.")
        return plan
    if options.enable_custom_fields and not can(user, target_project, "project.edit"):
        plan["errors"].append(
            "Only Admin or Test Manager users may enable missing custom "
            "fields in the target project.")
        return plan

    target_suite = None
    if options.target_suite_id:
        target_suite = db.session.get(TMSuite, options.target_suite_id)
        if target_suite is None or target_suite.project_id != target_project.id:
            plan["errors"].append("Target suite is not in the target project.")
            return plan
    initial_parent_key = (f"existing:{target_suite.id}" if target_suite else "root")

    explicit_suite_ids = list(dict.fromkeys(
        sid for sid in (suite_ids or []) if sid))
    explicit_case_ids = list(dict.fromkeys(
        cid for cid in (case_ids or []) if cid))
    if not explicit_suite_ids and not explicit_case_ids:
        plan["errors"].append("Select at least one suite or test case.")
        return plan

    all_suites = TMSuite.query.filter_by(project_id=source_project.id).all()
    suite_by_id = {row.id: row for row in all_suites}
    children: dict[str | None, list] = {}
    for row in all_suites:
        children.setdefault(row.parent_id, []).append(row)
    missing_suites = [sid for sid in explicit_suite_ids if sid not in suite_by_id]
    if missing_suites:
        plan["errors"].append("Some selected suites no longer exist.")

    # Copying a suite into itself or its descendant would create a cycle.
    def marks_subtree(root_id, needle):
        if root_id == needle:
            return True
        return any(marks_subtree(child.id, needle)
                   for child in children.get(root_id, []))

    if target_suite is not None and source_project.id == target_project.id:
        if any(marks_subtree(sid, target_suite.id)
               for sid in explicit_suite_ids if sid in suite_by_id):
            plan["errors"].append(
                "A suite cannot be copied into itself or its own descendant.")
            return plan

    cases = TMTestCase.query.filter_by(project_id=source_project.id).all()
    case_by_id = {row.id: row for row in cases}
    cases_by_suite: dict[str | None, list] = {}
    for row in cases:
        cases_by_suite.setdefault(row.suite_id, []).append(row)
    for rows in cases_by_suite.values():
        rows.sort(key=lambda row: (row.order, row.identifier))
    missing_cases = [cid for cid in explicit_case_ids if cid not in case_by_id]
    if missing_cases:
        plan["errors"].append("Some selected test cases no longer exist.")
    if plan["errors"]:
        return plan

    reserved_suites: dict[str, set[str]] = {}
    reserved_cases: dict[str, set[str]] = {}
    keyword_state: dict[str, bool] = {}
    ordered_case_ids: list[str] = []
    suite_actions: dict[str, tuple[str, str | None]] = {}

    def plan_suite_item(suite, key, parent_key, outcome, note="", existing=None):
        item = {
            "type": "suite", "key": key, "source": suite,
            "source_id": suite.id if suite else "",
            "source_identifier": _suite_source_key(suite) if suite else "",
            "parent_key": parent_key, "outcome": outcome, "note": note,
            "existing_target_id": existing.id if existing else "",
            "existing_target_identifier": existing.id if existing else "",
            "name": suite.name if suite else "", "description": suite.description if suite else "",
            "details": suite.details if suite else "", "order": suite.order if suite else 0,
            "dependencies": [], "wrapper": False,
        }
        if outcome == "copied" and suite is not None:
            item["dependencies"] = (
                _attachment_dependencies("suite", suite.id, options.copy_attachments)
                + _custom_field_dependencies(
                    "suite", suite.id, target_project,
                    options.enable_custom_fields))
        plan["suite_items"].append(item)
        return item

    def plan_selected_suite(suite, parent_key, inherited_skip=False):
        key = f"suite:{suite.id}"
        outcome, note, existing = "copied", "", None
        if inherited_skip:
            outcome, note = "skipped", "ancestor suite was skipped"
        else:
            existing = _existing_copy(
                TMSuite, target_project.id, source_project.code,
                _suite_source_key(suite))
            if existing is not None and options.already_copied == "reuse":
                outcome, note = "reused", "already copied from this source object"
            elif existing is not None and options.already_copied == "skip":
                outcome, note = "skipped", "already copied from this source object"
            elif existing is not None:
                note = "copied before; copy-again option selected"
        if outcome == "copied":
            taken = _taken_suite_names(target_project.id, parent_key, reserved_suites)
            name, conflicted, skip = _resolve_name(
                suite.name, taken, options.name_conflict)
            if skip:
                outcome, note = "skipped", "name conflict at target location"
            else:
                item_name = name
                if conflicted and options.name_conflict == "suffix":
                    note = (note + "; " if note else "") + "renamed because of a target name conflict"
        else:
            item_name = existing.name if existing is not None and outcome == "reused" else suite.name
        item = plan_suite_item(suite, key, parent_key, outcome, note, existing)
        item["name"] = item_name if outcome == "copied" else suite.name
        if outcome == "reused":
            item["name"] = existing.name
        target_key = _target_key_for_suite(item)
        suite_actions[suite.id] = (outcome, target_key)
        return item

    def walk_suite(suite, inherited, nearest_parent_key, ancestor_skip):
        selected = inherited or suite.id in explicit_suite_ids
        child_nearest = nearest_parent_key
        child_inherited = inherited
        child_skip = ancestor_skip
        if selected:
            item = plan_selected_suite(
                suite, nearest_parent_key, ancestor_skip)
            child_inherited = True
            child_skip = ancestor_skip or item["outcome"] == "skipped"
            key = _target_key_for_suite(item)
            if key is not None:
                child_nearest = key
            if options.include_cases:
                for case in cases_by_suite.get(suite.id, []):
                    if options.status_filter and case.status.value != options.status_filter:
                        continue
                    if options.keyword_filter:
                        linked = {row.keyword_id for row in TMCaseKeyword.query.filter_by(case_id=case.id)}
                        if options.keyword_filter not in linked:
                            continue
                    ordered_case_ids.append(case.id)
        for child in _ordered_children(children, suite.id):
            walk_suite(child, child_inherited, child_nearest, child_skip)

    if options.wrapper_suite:
        if len(explicit_suite_ids) == 1:
            wrapper_base = suite_by_id[explicit_suite_ids[0]].name
        else:
            wrapper_base = f"{source_project.code} specification copy"
        taken = _taken_suite_names(target_project.id, initial_parent_key, reserved_suites)
        wrapper_name, conflicted, wrapper_skip = _resolve_name(
            wrapper_base, taken, options.name_conflict)
        if wrapper_skip:
            plan["errors"].append("Wrapper suite conflicts at the target location.")
            return plan
        wrapper = {
            "type": "suite", "key": "wrapper", "source": None, "source_id": "",
            "source_identifier": "", "parent_key": initial_parent_key,
            "outcome": "copied", "note": "wrapper suite created by option",
            "existing_target_id": "", "existing_target_identifier": "",
            "name": wrapper_name, "description": "", "details": "", "order": 0,
            "dependencies": [], "wrapper": True,
        }
        plan["suite_items"].append(wrapper)
        initial_for_selection = "planned:wrapper"
    else:
        initial_for_selection = initial_parent_key

    for root in _ordered_children(children, None):
        walk_suite(root, False, initial_for_selection, False)

    # Explicitly selected cases are appended after suite-contained cases;
    # containment wins when both were selected so hierarchy is preserved.
    for cid in explicit_case_ids:
        if cid not in ordered_case_ids:
            ordered_case_ids.append(cid)
    ordered_case_ids = list(dict.fromkeys(ordered_case_ids))

    if preserve_case_hierarchy:
        # Plan-copy mode b copies only the cases pinned in the plan, but may
        # still recreate their original suite chain beneath the chosen target
        # location.  Reuse suite_actions across cases so shared ancestors are
        # planned exactly once and parent items always precede children.
        def source_chain(suite):
            chain = []
            seen = set()
            current = suite
            while current is not None and current.id not in seen:
                chain.append(current)
                seen.add(current.id)
                current = suite_by_id.get(current.parent_id)
            return list(reversed(chain))

        for cid in ordered_case_ids:
            case = case_by_id[cid]
            if not case.suite_id or case.suite_id not in suite_by_id:
                continue
            parent_key = initial_for_selection
            inherited_skip = False
            for suite in source_chain(suite_by_id[case.suite_id]):
                if suite.id in suite_actions:
                    outcome, target_key = suite_actions[suite.id]
                else:
                    item = plan_selected_suite(
                        suite, parent_key, inherited_skip)
                    outcome, target_key = suite_actions[suite.id]
                if outcome == "skipped":
                    inherited_skip = True
                elif target_key is not None:
                    parent_key = target_key

    selected_object_count = len([i for i in plan["suite_items"] if not i.get("wrapper")]) + len(ordered_case_ids)
    if selected_object_count > _copy_max_objects():
        plan["errors"].append(
            f"The selection contains {selected_object_count} objects, above the "
            f"configured maximum of {_copy_max_objects()} — split the selection.")
        return plan

    for cid in ordered_case_ids:
        case = case_by_id[cid]
        parent_key = initial_for_selection
        inherited_skip = False
        if case.suite_id in suite_actions:
            suite_outcome, suite_target_key = suite_actions[case.suite_id]
            if suite_outcome == "skipped":
                inherited_skip = True
            elif suite_target_key is not None:
                parent_key = suite_target_key
        existing = _existing_copy(
            TMTestCase, target_project.id, source_project.code,
            _case_source_key(case))
        outcome, note = "copied", ""
        if inherited_skip:
            outcome, note = "skipped", "containing suite was skipped"
        elif existing is not None and options.already_copied == "reuse":
            outcome, note = "reused", "already copied from this source object"
        elif existing is not None and options.already_copied == "skip":
            outcome, note = "skipped", "already copied from this source object"
        elif existing is not None:
            note = "copied before; copy-again option selected"
        pinned_version_number = (pinned_versions or {}).get(cid)
        pinned_row = None
        if pinned_version_number is not None:
            pinned_row = next((row for row in case.versions
                               if row.version == pinned_version_number), None)
        version = pinned_row or case.version_row()
        title = version.title if version else case.identifier
        item_name = title
        if outcome == "copied":
            taken = _taken_case_titles(target_project.id, parent_key, reserved_cases)
            item_name, conflicted, skip = _resolve_name(
                title, taken, options.name_conflict)
            if skip:
                outcome, note = "skipped", "name conflict at target location"
            elif conflicted and options.name_conflict == "suffix":
                note = (note + "; " if note else "") + "renamed because of a target name conflict"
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
                case, source_project, target_project, options, keyword_state,
                pinned_version_number=pinned_version_number)
        plan["case_items"].append(item)

    if options.invalid_policy == "atomic":
        skipped = [i for i in plan["suite_items"] + plan["case_items"]
                   if i.get("source_id") and i["outcome"] == "skipped"]
        if skipped:
            plan["errors"].append(
                "Atomic copy cannot complete every selected object; choose "
                "'copy valid items, skip the rest' or adjust the copy options.")

    plan["counts"] = _summarize_plan(plan)
    plan["object_count"] = selected_object_count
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


def _process_dependencies(deps, target_project, object_type, object_id, user,
                          run, written_files, keyword_map,
                          attachment_map_out, step_source_id=""):
    for dep in deps:
        if step_source_id:
            if dep.get("owner_step_source_id") != step_source_id:
                continue
        elif dep.get("owner_step_source_id"):
            continue
        outcome = dep["outcome"]
        note = dep.get("note", "")
        new_identifier, new_object_id = "", ""
        if dep["type"] == "attachment" and outcome == "copied":
            try:
                copied = _copy_one_attachment(
                    dep, target_project, object_type, object_id, user,
                    written_files)
                new_identifier, new_object_id = copied.filename, copied.id
                attachment_map_out[dep["source_id"]] = copied.id
            except (AttachmentValidationError, OSError, TMStorageError) as exc:
                outcome, note = "dropped", str(exc)
        elif dep["type"] == "custom_field_value" and outcome == "copied":
            field = db.session.get(TMCustomField, dep["field_id"])
            if field is not None:
                if TMCustomFieldProject.query.filter_by(
                        project_id=target_project.id, field_id=field.id).first() is None:
                    db.session.add(TMCustomFieldProject(
                        project_id=target_project.id, field_id=field.id))
                db.session.add(TMCustomFieldValue(
                    field_id=field.id, object_type=object_type,
                    object_id=object_id, value=dep.get("value", "")))
                new_identifier, new_object_id = field.name, field.id
            else:
                outcome, note = "dropped", "custom field no longer exists"
        elif dep["type"] == "keyword" and outcome in ("copied", "reused"):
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
                if object_type == "case":
                    if TMCaseKeyword.query.filter_by(
                            keyword_id=keyword.id, case_id=object_id).first() is None:
                        db.session.add(TMCaseKeyword(
                            keyword_id=keyword.id, case_id=object_id))
                elif object_type == "requirement":
                    if TMRequirementKeyword.query.filter_by(
                            keyword_id=keyword.id,
                            requirement_id=object_id).first() is None:
                        db.session.add(TMRequirementKeyword(
                            keyword_id=keyword.id,
                            requirement_id=object_id))
                else:
                    outcome, note = "dropped", "keywords cannot be assigned to this object type"
                if outcome in ("copied", "reused"):
                    new_identifier, new_object_id = keyword.name, keyword.id
            else:
                outcome, note = "dropped", "keyword could not be created in target"
        elif dep["type"] == "coverage_link" and outcome == "copied":
            req = db.session.get(TMRequirement, dep.get("target_requirement_id", ""))
            if req is not None and req.project_id == target_project.id:
                if TMReqCaseLink.query.filter_by(
                        requirement_id=req.id, case_id=object_id).first() is None:
                    db.session.add(TMReqCaseLink(
                        requirement_id=req.id, case_id=object_id,
                        requirement_version=req.current_version))
                new_identifier, new_object_id = req.identifier, req.id
            else:
                outcome, note = "dropped", "matched requirement no longer exists in target"
        elif dep["type"] == "automation_link" and outcome == "copied":
            project_link = db.session.get(
                TMProjectLink, dep.get("target_project_link_id", ""))
            valid_bridge = project_link is not None and \
                project_link.state == LINK_ACTIVE and \
                project_link.tm_project_id == target_project.id
            if valid_bridge:
                duplicate = TMObjectLink.query.filter_by(
                    project_link_id=project_link.id, kind="case",
                    tm_object_type="case", tm_object_id=object_id,
                    to_object_type=dep.get("to_object_type", ""),
                    to_object_id=dep.get("to_object_id", "")).filter(
                    TMObjectLink.state != LINK_DETACHED).first()
                if duplicate is not None:
                    outcome, note = "reused", "target case already has this automation link"
                    new_identifier = dep.get("source_identifier", "")
                    new_object_id = duplicate.id
                else:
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
                    new_identifier = dep.get("source_identifier", "")
                    new_object_id = copied_link.id
            else:
                outcome, note = "dropped", "shared Test Orchestrator project bridge is no longer active"
        elif dep["type"] == "user" and outcome == "copied":
            # User dependencies are mapping decisions made while planning;
            # object ownership is applied by the object copier itself.
            new_identifier = dep.get("source_identifier", "")
        _append_copy_item(
            run, dep["type"], dep.get("source_identifier", ""),
            dep.get("source_id", ""), new_identifier, new_object_id,
            outcome, note)


def _resolve_parent_suite_id(parent_key, created_suite_keys):
    if parent_key == "root":
        return None
    if parent_key.startswith("existing:"):
        return parent_key.split(":", 1)[1]
    if parent_key.startswith("planned:"):
        return created_suite_keys.get(parent_key.split(":", 1)[1])
    return None


def _copy_versions(source_case, new_case, user, options, run, target_project,
                   written_files, keyword_map, case_attachment_map,
                   title_override="", pinned_version_number=None):
    versions = _copied_versions(source_case, options.version_mode,
                                pinned_version_number)
    full = options.version_mode == "full"
    for copied_index, source_version in enumerate(versions):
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
            author=author, change_note=change_note)
        db.session.add(new_version)
        db.session.flush()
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


def _execute_spec_copy_items(plan, run, written_files):
    """Create/reuse the suite and case rows of a specification plan inside
    an already-open copy-run transaction. Returns source-object → target-object
    maps so composite copies can recreate links across object types."""
    source_project = plan["source_project"]
    target_project = plan["target_project"]
    user = plan["user"]
    options: NormalizedCopyOptions = plan["normalized_options"]
    created_suite_keys: dict[str, str] = {}
    keyword_map: dict[str, TMKeyword] = {}
    suite_map: dict[str, TMSuite] = {}
    case_map: dict[str, TMTestCase] = {}

    for item in plan["suite_items"]:
        parent_id = _resolve_parent_suite_id(
            item["parent_key"], created_suite_keys)
        if item["outcome"] == "copied":
            source = item["source"]
            suite = TMSuite(
                project_id=target_project.id, parent_id=parent_id,
                name=item["name"][:255], description=item["description"],
                details=item["details"], order=item["order"])
            db.session.add(suite)
            db.session.flush()
            created_suite_keys[item["key"]] = suite.id
            if source is not None:
                suite_map[source.id] = suite
                if options.keep_origin:
                    _set_origin(suite, source_project,
                                _suite_source_key(source), None, user, run)
            attachment_map: dict[str, str] = {}
            _process_dependencies(
                item["dependencies"], target_project, "suite", suite.id,
                user, run, written_files, keyword_map, attachment_map)
            suite.description = _remap_attachment_refs(
                suite.description, attachment_map)
            suite.details = _remap_attachment_refs(
                suite.details, attachment_map)
            _append_copy_item(
                run, "suite", item["source_identifier"], item["source_id"],
                suite.id, suite.id, "copied", item["note"])
        elif item["outcome"] == "reused":
            created_suite_keys[item["key"]] = item["existing_target_id"]
            existing = db.session.get(TMSuite, item["existing_target_id"])
            if existing is not None and item["source_id"]:
                suite_map[item["source_id"]] = existing
            _append_copy_item(
                run, "suite", item["source_identifier"], item["source_id"],
                item["existing_target_identifier"], item["existing_target_id"],
                "reused", item["note"])
        else:
            _append_copy_item(
                run, "suite", item["source_identifier"], item["source_id"],
                "", "", "skipped", item["note"])

    for item in plan["case_items"]:
        source = item["source"]
        if item["outcome"] == "copied":
            parent_id = _resolve_parent_suite_id(
                item["parent_key"], created_suite_keys)
            case = TMTestCase(
                project_id=target_project.id, suite_id=parent_id,
                execution_type=source.execution_type,
                importance=source.importance,
                status=(source.status if options.status_mode == "keep"
                        else TMMainStatus.DRAFT),
                owner=user.username,
                estimated_minutes=source.estimated_minutes,
                order=source.order,
                current_version=(source.current_version
                                 if options.version_mode == "full" else 1),
                not_automatable=source.not_automatable,
                not_automatable_reason=source.not_automatable_reason,
                created_by=user.username)
            case.identifier = target_project.next_identifier("TC")
            db.session.add(case)
            db.session.flush()
            case_map[source.id] = case
            if options.keep_origin:
                origin_version = (source.current_version
                                  if options.version_mode == "full"
                                  else (item.get("pinned_version_number")
                                        or source.current_version))
                _set_origin(case, source_project, source.identifier,
                            origin_version, user, run)
            # Dependency rows are carried on the transient ORM object for
            # step-version copying; it is never persisted as a column.
            case._copy_dependencies = item["dependencies"]
            case_attachment_map: dict[str, str] = {}
            case_level_attachments = [
                dep for dep in item["dependencies"]
                if dep["type"] == "attachment"
                and not dep.get("owner_step_source_id")]
            _process_dependencies(
                case_level_attachments, target_project, "case", case.id,
                user, run, written_files, keyword_map, case_attachment_map)
            _copy_versions(
                source, case, user, options, run, target_project,
                written_files, keyword_map, case_attachment_map,
                title_override=item["title"],
                pinned_version_number=item.get("pinned_version_number"))
            non_attachment_deps = [
                dep for dep in item["dependencies"]
                if dep["type"] != "attachment"]
            empty_map: dict[str, str] = {}
            _process_dependencies(
                non_attachment_deps, target_project, "case", case.id,
                user, run, written_files, keyword_map, empty_map)
            _append_copy_item(
                run, "case", source.identifier, source.id,
                case.identifier, case.id, "copied", item["note"])
        elif item["outcome"] == "reused":
            existing = db.session.get(TMTestCase, item["existing_target_id"])
            if existing is not None:
                case_map[source.id] = existing
            _append_copy_item(
                run, "case", item["source_identifier"], item["source_id"],
                item["existing_target_identifier"], item["existing_target_id"],
                "reused", item["note"])
        else:
            _append_copy_item(
                run, "case", item["source_identifier"], item["source_id"],
                "", "", "skipped", item["note"])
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
            run_bounded(lambda: backend.delete(relative))
        except Exception:
            pass


def _execute_atomic_copy(plan, content_mode: str, worker,
                         existing_run=None, cancel_checker=None) -> TMCopyRun:
    """Run one confirmed plan in a single database transaction. Attachment
    bytes written before a failure are removed because database rollback
    cannot undo filesystem storage. Background callers pass their already
    durable queued run as ``existing_run``; cancellation is checked before
    the final commit so a cancelled job also leaves no partial result."""
    if plan.get("errors"):
        raise CopyValidationError("; ".join(plan["errors"]))
    source_project = plan["source_project"]
    target_project = plan["target_project"]
    user = plan["user"]
    now = utcnow()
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
    run._copy_cancel_checker = cancel_checker
    db.session.add(run)
    written_files: list[str] = []
    try:
        db.session.flush()
        worker(run, written_files)
        if cancel_checker is not None and cancel_checker():
            raise CopyCancelled("copy cancellation requested")
        _store_run_counts(run)
        run.status = "completed"
        run.progress_done = run.progress_total or run.progress_done
        run.progress_message = "completed"
        run.finished_at = utcnow()
        db.session.commit()
        clear_copy_progress(run.id)
    except CopyCancelled as exc:
        written_paths = list(written_files)
        db.session.rollback()
        _discard_written_files(written_paths)
        clear_copy_progress(run.id)
        cancelled = (db.session.get(TMCopyRun, run.id)
                     if existing_run is not None else None)
        if cancelled is not None:
            cancelled.status = "cancelled"
            cancelled.cancel_requested = True
            cancelled.error = ""
            cancelled.progress_message = "cancelled before commit; no partial result"
            cancelled.finished_at = utcnow()
            db.session.commit()
            emit_operational(
                "tm.copy", "copy cancelled before commit; no partial result",
                severity="warning", category="system",
                project_id=target_project.id)
            record_audit(user.username, "tm.copy.cancelled",
                         f"{source_project.code}->{target_project.code}: no partial result")
            return cancelled
        emit_operational(
            "tm.copy", "copy cancelled before commit; no partial result",
            severity="warning", category="system",
            project_id=target_project.id)
        raise CopyExecutionError(str(exc)) from exc
    except Exception as exc:
        written_paths = list(written_files)
        db.session.rollback()
        _discard_written_files(written_paths)
        clear_copy_progress(run.id)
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
        failure.content_mode = content_mode
        failure.options_json = json.dumps(plan["options"], sort_keys=True)
        failure.status = "failed"
        failure.error = str(exc)[:4000]
        failure.progress_message = "failed; transaction rolled back"
        failure.started_at = failure.started_at or now
        failure.finished_at = utcnow()
        db.session.commit()
        emit_operational(
            "tm.copy", f"copy failed atomically: {exc}", severity="error",
            category="system", project_id=target_project.id)
        raise CopyExecutionError(str(exc)) from exc

    copied = sum(row.outcome == "copied" for row in run.items)
    reused = sum(row.outcome == "reused" for row in run.items)
    skipped = sum(row.outcome in ("skipped", "dropped") for row in run.items)
    detail = (f"{source_project.code}->{target_project.code}: "
              f"{copied} copied, {reused} reused, {skipped} skipped/dropped")
    # The audit store is global rather than project-keyed; the source and
    # target halves of a cross-project operation are therefore explicit,
    # separate entries (CPY-52).
    record_audit(user.username, "tm.copy.completed",
                 f"source {detail}")
    if source_project.id != target_project.id:
        record_audit(user.username, "tm.copy.completed",
                     f"target {detail}")
    return run

def execute_spec_copy(plan, existing_run=None, cancel_checker=None) -> TMCopyRun:
    """Execute a confirmed specification dry-run plan atomically."""
    def worker(run, written_files):
        _execute_spec_copy_items(plan, run, written_files)

    return _execute_atomic_copy(
        plan, "specification", worker, existing_run=existing_run,
        cancel_checker=cancel_checker)
