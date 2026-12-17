"""Test-plan copying for delta D1 phase 3 (CPY-80..87).

The planner is a dry run: it calculates plan/platform/milestone/build/
entry/assignment outcomes and, for content mode b, embeds a specification
copy plan for only the cases pinned in the source plan.  Execution consumes
that plan inside the same atomic copy-run transaction used by the other D1
copy types.  Results and execution attachments are never copied.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from ..extensions import db
from ..models import User
from .assign_models import TMAssignment
from .copy_engine import (CopyValidationError, _append_copy_item,
                          _attachment_dependencies,
                          include_project_templates_in_plan,
                          _copy_max_objects, _custom_field_dependencies,
                          _execute_atomic_copy, _execute_spec_copy_items,
                          _existing_copy, _process_dependencies,
                          _remap_attachment_refs, _resolve_name, _set_origin,
                          build_spec_copy_plan, normalize_options)
from .copy_models import TMCopyRun
from .models import (TMBuild, TMBuildState, TMMainStatus, TMMilestone,
                     TMPlan, TMPlanEntry, TMPlanStatus, TMPlatform,
                     TMProjectMember, TMProjectStatus, TMTestCase,
                     TMTestCaseVersion, plan_visible_to)
from .permissions import can

CONTENT_MODES = ("plan_only", "with_cases", "mapped_existing")
URGENCY_OPTION_OFF_NOTE = (
    "urgency dropped because prioritization is disabled in the target project")
PRIORITY_GOALS_OPTION_OFF_NOTE = (
    "priority-class goals dropped because prioritization is disabled in the "
    "target project")


def _join_note(*parts) -> str:
    return "; ".join(part for part in parts if part)


def _note_without(note: str, exact: str) -> str:
    return "; ".join(part.strip() for part in (note or "").split(";")
                     if part.strip() and part.strip() != exact)


def _truth(raw, key, default=False):
    value = raw.get(key, default)
    if isinstance(value, str):
        return value in ("1", "true", "yes", "on")
    return bool(value)


def _choice(raw, key, default, allowed):
    value = raw.get(key) or default
    return value if value in allowed else default


def normalize_plan_options(raw: dict | None, same_project: bool):
    """Return (base specification-copy options, complete option dict)."""
    raw = raw or {}
    base = normalize_options(raw, same_project)
    data = base.as_dict()
    data.update({
        "content_mode": _choice(raw, "content_mode", "plan_only", CONTENT_MODES),
        "case_placement": _choice(raw, "case_placement", "recreate",
                                  ("recreate", "flat")),
        "copy_execution_order": _truth(raw, "copy_execution_order", True),
        "copy_urgency": _truth(raw, "copy_urgency", True),
        "copy_assignments": _truth(raw, "copy_assignments", False),
        "copy_builds": _truth(raw, "copy_builds", False),
        "copy_platforms": _truth(raw, "copy_platforms", True),
        "platform_missing": _choice(raw, "platform_missing", "create",
                                    ("create", "drop")),
        "copy_milestones": _truth(raw, "copy_milestones", True),
        "milestone_date_shift": str(raw.get("milestone_date_shift") or "0").strip(),
        "exclude_obsolete": _truth(raw, "exclude_obsolete", False),
        "match_cases_by_title": _truth(raw, "match_cases_by_title", False),
    })
    return base, data


def default_plan_options(target_project_id="", target_suite_id="") -> dict:
    return {
        "target_project_id": target_project_id,
        "target_suite_id": target_suite_id,
        "content_mode": "plan_only", "case_placement": "recreate",
        "keep_origin": "1", "version_mode": "latest", "status_mode": "keep",
        "keep_original_author": "0", "copy_attachments": "1",
        "keyword_missing": "create", "enable_custom_fields": "0",
        "already_copied": "reuse", "name_conflict": "suffix",
        "invalid_policy": "atomic", "match_links_by_title": "0",
        "copy_automation_links": "0", "copy_templates": "0",
        "copy_execution_order": "1", "copy_urgency": "1",
        "copy_assignments": "0", "copy_builds": "0",
        "copy_platforms": "1", "platform_missing": "create",
        "copy_milestones": "1", "milestone_date_shift": "0",
        "exclude_obsolete": "0", "match_cases_by_title": "0",
    }


def _member_or_admin(username: str, target_project):
    if not username:
        return None
    user = User.query.filter_by(username=username, is_active=True).first()
    if user is None:
        return None
    if getattr(user, "is_admin", False):
        return user
    member = TMProjectMember.query.filter_by(
        project_id=target_project.id, user_id=user.id).first()
    return user if member is not None else None


def _execution_user(username: str, target_project):
    user = _member_or_admin(username, target_project)
    if user is not None and can(user, target_project, "execute"):
        return user
    return None


def _shift_iso_date(value: str, days: int) -> str:
    if not value or not days:
        return value or ""
    try:
        return (datetime.strptime(value, "%Y-%m-%d") +
                timedelta(days=days)).date().isoformat()
    except ValueError:
        return value


def _version_rows(case):
    return sorted(case.versions, key=lambda row: row.version)


def _target_version_for_pin(case, pinned_number: int, allow_sole=False,
                            trust_version_numbers=False):
    """Locate the copied target version representing the source pin.

    Full-history copies keep source numbers.  Latest-only plan copies contain
    the pinned source version as version 1 and store that source version in
    the origin reference.  For exact-title fallback mappings a sole target
    version is the only defensible pin and is reported as such by the caller.
    """
    versions = _version_rows(case)
    latest_only_copy = bool(case.origin_project_code) and \
        len(versions) == 1 and case.current_version == 1
    if trust_version_numbers or (case.origin_project_code and not latest_only_copy):
        for row in versions:
            if row.version == pinned_number:
                return row, "same version number"
    if len(versions) == 1:
        only = versions[0]
        if case.origin_version == pinned_number:
            return only, "latest-only copy containing the pinned source version"
        if allow_sole:
            return only, "sole target version used"
    return None, "the mapped target case does not contain the pinned source version"


def _latest_copy_of_case(source_project, target_project, source_case):
    return _existing_copy(TMTestCase, target_project.id,
                          source_project.code, source_case.identifier)


def _title_matched_case(source_pinned_version, source_case, target_project):
    source_version = source_pinned_version or source_case.version_row()
    title = source_version.title if source_version else ""
    if not title:
        return None, "the source case has no title to match"
    matches = []
    for candidate in TMTestCase.query.filter_by(project_id=target_project.id).all():
        version = candidate.version_row()
        if version is not None and version.title == title:
            matches.append(candidate)
    if len(matches) == 1:
        return matches[0], "matched by exact title in target"
    if len(matches) > 1:
        return None, "exact-title match is ambiguous in target"
    return None, "no copied case or exact-title match in target"


def _add_count(counts, object_type, outcome):
    row = counts.setdefault(object_type, {
        "copied": 0, "reused": 0, "skipped": 0, "dropped": 0, "total": 0})
    row[outcome] = row.get(outcome, 0) + 1
    row["total"] += 1


def _count_item_with_deps(counts, item):
    if item.get("source_id") or item.get("type") == "plan":
        _add_count(counts, item["type"], item["outcome"])
    for dep in item.get("dependencies", []):
        _add_count(counts, dep["type"], dep["outcome"])


def _summarize_plan_copy(plan):
    counts = {}
    _count_item_with_deps(counts, plan["plan_item"])
    for collection in ("platform_items", "milestone_items", "build_items",
                       "entry_items", "assignment_items"):
        for item in plan[collection]:
            _add_count(counts, item["type"], item["outcome"])
    case_plan = plan.get("case_plan")
    if case_plan is not None:
        for item in case_plan["suite_items"] + case_plan["case_items"]:
            _count_item_with_deps(counts, item)
    return counts


def _plan_copy_object_count(plan) -> int:
    total = 1 + len(plan["entry_items"])
    case_plan = plan.get("case_plan")
    if case_plan is not None:
        total += len([i for i in case_plan["suite_items"]
                      if not i.get("wrapper")])
        total += len(case_plan["case_items"])
    return total


class PlanCopyPlanner:
    """Dry-run planner for one test-plan copy operation."""

    def __init__(self, user, source_project, target_project, source_plan,
                 raw_options):
        self.user = user
        self.source_project = source_project
        self.target_project = target_project
        self.source_plan = source_plan
        self.base_options, self.option_data = normalize_plan_options(
            raw_options, source_project.id == target_project.id)
        self.content_mode = self.option_data["content_mode"]
        self.plan = {
            "source_project": source_project, "target_project": target_project,
            "user": user, "source_plan": source_plan,
            "content_mode": self.content_mode,
            "options": self.option_data, "normalized_options": self.base_options,
            "plan_item": None, "platform_items": [], "milestone_items": [],
            "build_items": [], "entry_items": [], "assignment_items": [],
            "case_plan": None, "errors": [], "counts": {}, "object_count": 1,
            "obsolete_items": [],
        }
        self.milestone_shift = 0
        self.active_entries = []
        self.pinned_versions = {}

    def _validate(self):
        if self.target_project.status != TMProjectStatus.ACTIVE:
            self.plan["errors"].append("The target project must be Active.")
            return False
        if not plan_visible_to(self.user, self.source_plan):
            self.plan["errors"].append("The source plan is not visible to this user.")
            return False
        if self.base_options.enable_custom_fields and not can(
                self.user, self.target_project, "project.edit"):
            self.plan["errors"].append(
                "Only Admin or Test Manager users may enable missing custom fields in the target project.")
            return False
        try:
            self.milestone_shift = int(
                self.option_data.get("milestone_date_shift") or "0")
        except (TypeError, ValueError):
            self.plan["errors"].append(
                "Milestone date shift must be a whole number of days.")
            return False
        return True

    def _plan_object_outcome(self, existing_plan):
        outcome, note, existing = "copied", "", None
        if existing_plan is not None and self.base_options.already_copied == "reuse":
            outcome = "reused"
            note = "already copied from this source plan"
            existing = existing_plan
        elif existing_plan is not None and self.base_options.already_copied == "skip":
            outcome = "skipped"
            note = "already copied from this source plan"
            existing = existing_plan
        elif existing_plan is not None:
            note = "copied before; copy-again option selected"
        return outcome, note, existing

    def _resolve_plan_name(self, outcome, note):
        target_name = self.source_plan.name
        if outcome != "copied":
            return target_name, outcome, note
        taken = {row.name for row in TMPlan.query.filter_by(
            project_id=self.target_project.id).all()}
        target_name, conflicted, skip = _resolve_name(
            self.source_plan.name, taken, self.base_options.name_conflict)
        if skip:
            return target_name, "skipped", "name conflict at target project"
        if conflicted and self.base_options.name_conflict == "suffix":
            note = (note + "; " if note else "") + \
                "renamed because of a target name conflict"
        return target_name, outcome, note

    def _owner_and_dependencies(self):
        owner = self.source_plan.owner or self.user.username
        dependencies = []
        if self.source_plan.owner:
            if _member_or_admin(self.source_plan.owner,
                                self.target_project) is not None:
                dependencies.append({
                    "type": "user", "source_id": self.source_plan.owner,
                    "source_identifier": self.source_plan.owner,
                    "outcome": "copied",
                    "note": "owner is available in the target project"})
            else:
                owner = self.user.username
                dependencies.append({
                    "type": "user", "source_id": self.source_plan.owner,
                    "source_identifier": self.source_plan.owner,
                    "outcome": "dropped",
                    "note": "owner is not a member of the target project; the copying user becomes owner"})
        dependencies.extend(_attachment_dependencies(
            "plan", self.source_plan.id, self.base_options.copy_attachments))
        dependencies.extend(_custom_field_dependencies(
            "plan", self.source_plan.id, self.target_project,
            self.base_options.enable_custom_fields))
        return owner, dependencies

    def _plan_plan_item(self):
        existing_plan = _existing_copy(
            TMPlan, self.target_project.id, self.source_project.code,
            self.source_plan.identifier)
        outcome, note, existing = self._plan_object_outcome(existing_plan)
        target_name, outcome, note = self._resolve_plan_name(outcome, note)
        owner, dependencies = self._owner_and_dependencies()
        self.plan["plan_item"] = {
            "type": "plan", "source": self.source_plan,
            "source_id": self.source_plan.id,
            "source_identifier": self.source_plan.identifier,
            "outcome": outcome, "note": note,
            "existing_target_id": existing.id if existing else "",
            "existing_target_identifier": existing.identifier if existing else "",
            "name": target_name, "description": self.source_plan.description,
            "planned_start": self.source_plan.planned_start,
            "planned_end": self.source_plan.planned_end, "owner": owner,
            "dependencies": dependencies,
        }
        return outcome == "copied"

    def _plan_one_platform(self, platform):
        item = {"type": "platform", "source": platform,
                "source_id": platform.id, "source_identifier": platform.name,
                "outcome": "copied", "note": "", "existing_target_id": ""}
        existing_platform = TMPlatform.query.filter_by(
            project_id=self.target_project.id, name=platform.name).first()
        if not self.option_data["copy_platforms"]:
            item.update(outcome="skipped", note="platform copy option disabled")
        elif not self.target_project.opt_platforms:
            item.update(outcome="dropped",
                        note="platforms are disabled in the target project")
        elif existing_platform is not None:
            item.update(outcome="reused",
                        existing_target_id=existing_platform.id,
                        note="matched by name in target")
        elif self.option_data["platform_missing"] == "drop":
            item.update(outcome="dropped",
                        note="missing platforms are dropped by option")
        else:
            item["note"] = "missing platform will be created in target"
        self.plan["platform_items"].append(item)

    def _plan_platforms(self):
        for platform in self.source_plan.platforms:
            self._plan_one_platform(platform)

    def _plan_one_milestone(self, milestone):
        note = "" if self.option_data["copy_milestones"] else \
            "milestone copy option disabled"
        has_priority_goals = any(
            getattr(milestone, f"goal_{level}") is not None
            for level in ("high", "medium", "low"))
        if (self.option_data["copy_milestones"]
                and not self.target_project.opt_prioritization
                and has_priority_goals):
            note = _join_note(note, PRIORITY_GOALS_OPTION_OFF_NOTE)
        item = {
            "type": "milestone", "source": milestone,
            "source_id": milestone.id, "source_identifier": milestone.name,
            "outcome": "copied" if self.option_data["copy_milestones"] else "skipped",
            "note": note,
            "target_date": _shift_iso_date(milestone.target_date,
                                           self.milestone_shift)}
        self.plan["milestone_items"].append(item)

    def _plan_milestones(self):
        milestones = sorted(self.source_plan.milestones,
                            key=lambda row: (row.position, row.name))
        for milestone in milestones:
            self._plan_one_milestone(milestone)

    def _plan_builds(self):
        builds = sorted(self.source_plan.builds,
                        key=lambda row: (row.created_at, row.name))
        for build in builds:
            copy_builds = self.option_data["copy_builds"]
            item = {
                "type": "build", "source": build, "source_id": build.id,
                "source_identifier": build.name,
                "outcome": "copied" if copy_builds else "skipped",
                "note": ("empty shell; results are never copied" if copy_builds
                         else "build copy option disabled")}
            self.plan["build_items"].append(item)

    def _entry_obsolete_reasons(self, source_case, pinned_version):
        obsolete_reasons = []
        if source_case.status == TMMainStatus.OBSOLETE:
            obsolete_reasons.append("obsolete case")
        if (pinned_version is not None
                and pinned_version.version < source_case.current_version):
            obsolete_reasons.append(
                f"pinned version {pinned_version.version} is superseded "
                f"by current version {source_case.current_version}")
        return obsolete_reasons

    def _mark_entry_obsolete(self, item, obsolete_reasons):
        if not obsolete_reasons:
            return
        reason_text = "; ".join(obsolete_reasons)
        self.plan["obsolete_items"].append(item)
        item["note"] = f"{reason_text} flagged by preview"
        if self.option_data["exclude_obsolete"]:
            item.update(outcome="skipped",
                        note=f"{reason_text} excluded by option")

    def _plan_one_entry(self, entry):
        source_case = db.session.get(TMTestCase, entry.case_id)
        pinned_version = db.session.get(TMTestCaseVersion,
                                        entry.pinned_version_id)
        pinned_number = pinned_version.version if pinned_version else 1
        item = {
            "type": "plan_entry", "source": entry,
            "source_id": entry.id,
            "source_identifier": (source_case.identifier if source_case
                                  else entry.case_id),
            "source_case": source_case, "pinned_version": pinned_version,
            "pinned_version_number": pinned_number,
            "position": entry.position, "urgency": entry.urgency,
            "outcome": "copied", "note": "", "target_case_id": "",
            "target_version_id": ""}
        if entry.detached:
            item.update(outcome="dropped",
                        note="detached source entries are not copied")
        elif source_case is None or pinned_version is None:
            item.update(outcome="dropped",
                        note="source case or pinned version no longer exists")
        elif source_case is not None:
            reasons = self._entry_obsolete_reasons(source_case, pinned_version)
            self._mark_entry_obsolete(item, reasons)
        if (item["outcome"] == "copied" and entry.urgency
                and self.option_data["copy_urgency"]
                and not self.target_project.opt_prioritization):
            item["note"] = _join_note(item["note"], URGENCY_OPTION_OFF_NOTE)
        self.plan["entry_items"].append(item)
        if item["outcome"] == "copied" and source_case is not None:
            self.active_entries.append(item)
            self.pinned_versions[source_case.id] = pinned_number

    def _plan_entries(self):
        entries = sorted(self.source_plan.entries,
                         key=lambda row: (row.position, row.id))
        for entry in entries:
            self._plan_one_entry(entry)

    def _apply_plan_only_mode(self):
        for item in self.plan["entry_items"]:
            if item["outcome"] == "copied":
                item.update(outcome="skipped", note="content mode is plan only")

    def _with_cases_copy_plan(self, case_ids):
        spec_raw = dict(self.base_options.as_dict())
        spec_raw.update({
            "target_project_id": self.target_project.id,
            "target_suite_id": self.base_options.target_suite_id or "",
            "include_cases": "1", "status_filter": "", "keyword_filter": "",
            "wrapper_suite": "0",
        })
        return build_spec_copy_plan(
            self.user, self.source_project, self.target_project, [], case_ids,
            spec_raw,
            preserve_case_hierarchy=(
                self.option_data["case_placement"] == "recreate"),
            pinned_versions=self.pinned_versions,
            include_project_templates=False)

    def _reused_entry_version(self, item, case_item):
        reused_case = db.session.get(
            TMTestCase, case_item["existing_target_id"])
        if reused_case:
            return _target_version_for_pin(
                reused_case, item["pinned_version_number"])
        return None, "reused target case no longer exists"

    def _apply_case_outcomes(self, case_plan):
        case_items = {item["source_id"]: item
                      for item in case_plan["case_items"]}
        case_outcomes = {source_id: item["outcome"]
                         for source_id, item in case_items.items()}
        for item in self.active_entries:
            case_outcome = case_outcomes.get(item["source_case"].id)
            if case_outcome == "skipped":
                item.update(
                    outcome="skipped",
                    note="copied case is skipped by the specification copy preview")
            elif case_outcome == "reused":
                target_version, version_note = self._reused_entry_version(
                    item, case_items[item["source_case"].id])
                if target_version is None:
                    item.update(
                        outcome="dropped",
                        note=f"reused case cannot satisfy the pinned version: {version_note}")
                else:
                    item["note"] = "; ".join(
                        x for x in (item["note"], version_note) if x)

    def _apply_with_cases_mode(self):
        case_ids = []
        for item in self.active_entries:
            if item["source_case"].id not in case_ids:
                case_ids.append(item["source_case"].id)
        if not case_ids:
            return
        case_plan = self._with_cases_copy_plan(case_ids)
        self.plan["case_plan"] = case_plan
        for error in case_plan["errors"]:
            if error not in self.plan["errors"]:
                self.plan["errors"].append(error)
        self._apply_case_outcomes(case_plan)

    def _map_existing_entry(self, item):
        source_case = item["source_case"]
        target_case = _latest_copy_of_case(
            self.source_project, self.target_project, source_case)
        match_note = "matched earlier copy by origin reference"
        if target_case is None and self.option_data["match_cases_by_title"]:
            target_case, match_note = _title_matched_case(
                item["pinned_version"], source_case, self.target_project)
        if target_case is None:
            item.update(
                outcome="dropped",
                note="unmapped entry: no earlier copy or unambiguous exact-title case in target")
            return
        target_version, version_note = _target_version_for_pin(
            target_case, item["pinned_version_number"],
            allow_sole=not target_case.origin_project_code,
            trust_version_numbers=(
                match_note == "matched by exact title in target"))
        if target_version is None:
            item.update(outcome="dropped", note=f"unmapped entry: {version_note}")
            return
        item["target_case_id"] = target_case.id
        item["target_version_id"] = target_version.id
        item["note"] = "; ".join(
            x for x in (item["note"], match_note, version_note) if x)

    def _apply_mapped_existing_mode(self):
        for item in self.active_entries:
            self._map_existing_entry(item)

    def _apply_content_mode(self):
        if self.content_mode == "plan_only":
            self._apply_plan_only_mode()
        elif self.content_mode == "with_cases":
            self._apply_with_cases_mode()
        elif self.content_mode == "mapped_existing":
            self._apply_mapped_existing_mode()

    def _assignment_item(self, entry_item, assignment, username):
        return {
            "type": "assignment", "source": assignment,
            "source_id": assignment.id, "source_identifier": username,
            "source_entry_id": entry_item["source"].id,
            "source_build_id": assignment.build_id,
            "source_platform_id": assignment.platform_id or "",
            "outcome": "copied", "note": "",
            "target_user_id": assignment.user_id,
            "due_date": assignment.due_date}

    def _apply_assignment_rules(self, item, entry_item, assignment, source_user,
                                username, build_copied_ids, platform_outcomes):
        if entry_item["outcome"] != "copied":
            item.update(outcome="dropped", note="source plan entry is not copied")
        elif not self.target_project.opt_assignments:
            item.update(outcome="dropped",
                        note="assignments are disabled in the target project")
        elif assignment.build_id not in build_copied_ids:
            item.update(outcome="dropped",
                        note="assignments require copied empty-shell builds")
        elif source_user is None or _execution_user(
                username, self.target_project) is None:
            item.update(
                outcome="dropped",
                note="assignee has no execution rights or membership in the target project")
        elif assignment.platform_id:
            platform_item = platform_outcomes.get(assignment.platform_id)
            if platform_item is None or platform_item["outcome"] not in (
                    "copied", "reused"):
                item.update(
                    outcome="dropped",
                    note="assignment platform is unavailable in the target plan")

    def _plan_assignments(self):
        # CPY-83 assignments. They are meaningful only when build shells exist,
        # because the assignment model is build-scoped.
        if not self.option_data["copy_assignments"]:
            return
        build_copied_ids = {item["source_id"] for item in self.plan["build_items"]
                            if item["outcome"] == "copied"}
        platform_outcomes = {item["source_id"]: item
                             for item in self.plan["platform_items"]}
        for entry_item in self.plan["entry_items"]:
            entry = entry_item["source"]
            assignments = TMAssignment.query.filter_by(entry_id=entry.id).all()
            for assignment in assignments:
                source_user = db.session.get(User, assignment.user_id)
                username = (source_user.username if source_user
                            else str(assignment.user_id))
                item = self._assignment_item(entry_item, assignment, username)
                self._apply_assignment_rules(
                    item, entry_item, assignment, source_user, username,
                    build_copied_ids, platform_outcomes)
                self.plan["assignment_items"].append(item)

    def _finish(self):
        count = _plan_copy_object_count(self.plan)
        if count > _copy_max_objects():
            self.plan["errors"].append(
                f"The plan copy contains {count} objects, above the configured maximum of {_copy_max_objects()} — split the selection.")
        self.plan["counts"] = _summarize_plan_copy(self.plan)
        self.plan["object_count"] = count
        return self.plan

    def build(self):
        if not self._validate():
            return self.plan
        if not self._plan_plan_item():
            # CPY-40 reuse/skip is explicit for the plan object itself; child
            # objects are intentionally not planned because no new plan shell exists.
            self.plan["counts"] = _summarize_plan_copy(self.plan)
            self.plan["object_count"] = 1
            return self.plan
        self._plan_platforms()
        self._plan_milestones()
        self._plan_builds()
        self._plan_entries()
        self._apply_content_mode()
        self._plan_assignments()
        return self._finish()


def build_plan_copy_plan(user, source_project, target_project, source_plan,
                         raw_options: dict | None) -> dict:
    """Build the mandatory dry-run plan-copy preview (CPY-20/21/80..87)."""
    planner = PlanCopyPlanner(
        user, source_project, target_project, source_plan, raw_options)
    return include_project_templates_in_plan(planner.build())

def _execute_platforms(plan, run, new_plan):
    target_project = plan["target_project"]
    platform_map = {}
    for item in plan["platform_items"]:
        outcome, note = item["outcome"], item["note"]
        new_identifier, new_object_id = "", ""
        platform = None
        if outcome == "copied":
            source = item["source"]
            platform = TMPlatform(project_id=target_project.id,
                                  name=source.name[:128],
                                  description=source.description,
                                  active=source.active)
            db.session.add(platform)
            db.session.flush()
        elif outcome == "reused":
            platform = db.session.get(TMPlatform, item["existing_target_id"])
        if platform is not None and platform.project_id == target_project.id:
            platform_map[item["source_id"]] = platform
            if not any(row.id == platform.id for row in new_plan.platforms):
                new_plan.platforms.append(platform)
            new_identifier, new_object_id = platform.name, platform.id
        elif outcome in ("copied", "reused"):
            outcome, note = "dropped", "matched platform no longer exists in target"
        _append_copy_item(run, "platform", item["source_identifier"],
                          item["source_id"], new_identifier, new_object_id,
                          outcome, note)
    return platform_map


def _copy_milestone_row(item, note, new_plan, target_project, user):
    source = item["source"]
    has_priority_goals = any(
        getattr(source, f"goal_{level}") is not None
        for level in ("high", "medium", "low"))
    keep_priority_goals = target_project.opt_prioritization
    if has_priority_goals and not keep_priority_goals:
        note = _join_note(note, PRIORITY_GOALS_OPTION_OFF_NOTE)
    row = TMMilestone(
        plan_id=new_plan.id, name=source.name,
        target_date=item["target_date"], description=source.description,
        goal_basis=source.goal_basis, goal_overall=source.goal_overall,
        goal_high=source.goal_high if keep_priority_goals else None,
        goal_medium=source.goal_medium if keep_priority_goals else None,
        goal_low=source.goal_low if keep_priority_goals else None,
        position=source.position,
        created_by=user.username)
    db.session.add(row)
    db.session.flush()
    return row, note


def _execute_milestones(plan, run, new_plan):
    user = plan["user"]
    target_project = plan["target_project"]
    for item in plan["milestone_items"]:
        outcome, note = item["outcome"], item["note"]
        note = _note_without(note, PRIORITY_GOALS_OPTION_OFF_NOTE)
        new_identifier, new_object_id = "", ""
        if outcome == "copied":
            row, note = _copy_milestone_row(
                item, note, new_plan, target_project, user)
            new_identifier, new_object_id = row.name, row.id
        _append_copy_item(run, "milestone", item["source_identifier"],
                          item["source_id"], new_identifier, new_object_id,
                          outcome, note)


def _execute_builds(plan, run, new_plan):
    user = plan["user"]
    build_map = {}
    for item in plan["build_items"]:
        outcome, note = item["outcome"], item["note"]
        new_identifier, new_object_id = "", ""
        if outcome == "copied":
            source = item["source"]
            row = TMBuild(plan_id=new_plan.id, name=source.name,
                          description=source.description,
                          release_date=source.release_date,
                          state=TMBuildState.OPEN, active=True,
                          created_by=user.username)
            db.session.add(row)
            db.session.flush()
            build_map[item["source_id"]] = row
            new_identifier, new_object_id = row.name, row.id
        _append_copy_item(run, "build", item["source_identifier"],
                          item["source_id"], new_identifier, new_object_id,
                          outcome, note)
    return build_map


def _execution_entry_target(item, plan, case_map):
    source_case = item.get("source_case")
    target_case = None
    target_version = None
    version_note = ""
    if plan["content_mode"] == "with_cases":
        target_case = case_map.get(source_case.id)
        if target_case is not None:
            target_version, version_note = _target_version_for_pin(
                target_case, item["pinned_version_number"], allow_sole=True,
                trust_version_numbers=True)
    elif plan["content_mode"] == "mapped_existing":
        target_case = db.session.get(TMTestCase, item["target_case_id"])
        target_version = db.session.get(TMTestCaseVersion,
                                        item["target_version_id"])
    return target_case, target_version, version_note


def _copy_entry_row(item, plan, new_plan, target_project, target_case,
                    target_version, next_position):
    position = (item["position"] if plan["options"]["copy_execution_order"]
                else next_position)
    copy_urgency = bool(plan["options"]["copy_urgency"])
    keep_urgency = copy_urgency and target_project.opt_prioritization
    note = ""
    if copy_urgency and item["urgency"] and not target_project.opt_prioritization:
        note = URGENCY_OPTION_OFF_NOTE
    row = TMPlanEntry(
        plan_id=new_plan.id, case_id=target_case.id,
        pinned_version_id=target_version.id, position=position,
        urgency=(item["urgency"] if keep_urgency else ""))
    db.session.add(row)
    db.session.flush()
    return row, note


def _execute_entries(plan, run, new_plan, case_map):
    target_project = plan["target_project"]
    entry_map = {}
    next_position = 0
    for item in plan["entry_items"]:
        outcome, note = item["outcome"], item["note"]
        note = _note_without(note, URGENCY_OPTION_OFF_NOTE)
        new_identifier, new_object_id = "", ""
        source_case = item.get("source_case")
        if outcome == "copied" and source_case is not None:
            target_case, target_version, version_note = \
                _execution_entry_target(item, plan, case_map)
            note = "; ".join(x for x in (note, version_note) if x)
            if target_case is None or target_case.project_id != target_project.id:
                outcome, note = "dropped", "target case is unavailable at execution time"
            elif target_version is None or target_version.case_id != target_case.id:
                outcome, note = "dropped", "target pinned version is unavailable at execution time"
            else:
                next_position += 1
                row, urgency_note = _copy_entry_row(
                    item, plan, new_plan, target_project, target_case,
                    target_version, next_position)
                note = _join_note(note, urgency_note)
                entry_map[item["source_id"]] = row
                new_identifier, new_object_id = target_case.identifier, row.id
        _append_copy_item(run, "plan_entry", item["source_identifier"],
                          item["source_id"], new_identifier, new_object_id,
                          outcome, note)
    return entry_map


def _execute_assignments(plan, run, entry_map, build_map, platform_map):
    user = plan["user"]
    for item in plan["assignment_items"]:
        outcome, note = item["outcome"], item["note"]
        new_identifier, new_object_id = "", ""
        if outcome == "copied":
            entry = entry_map.get(item["source_entry_id"])
            build = build_map.get(item["source_build_id"])
            platform = platform_map.get(item["source_platform_id"]) \
                if item["source_platform_id"] else None
            assignee = db.session.get(User, item["target_user_id"])
            if entry is None or build is None or assignee is None:
                outcome, note = "dropped", "assignment endpoint is unavailable at execution time"
            else:
                row = TMAssignment(
                    entry_id=entry.id, build_id=build.id,
                    platform_id=platform.id if platform else None,
                    user_id=assignee.id, due_date=item["due_date"],
                    assigned_by=user.username)
                db.session.add(row)
                db.session.flush()
                new_identifier, new_object_id = assignee.username, row.id
        _append_copy_item(run, "assignment", item["source_identifier"],
                          item["source_id"], new_identifier, new_object_id,
                          outcome, note)


def execute_plan_copy(plan, existing_run=None, cancel_checker=None) -> TMCopyRun:
    """Execute one confirmed plan-copy dry run atomically."""
    if plan.get("errors"):
        raise CopyValidationError("; ".join(plan["errors"]))

    def worker(run, written_files):
        source_project = plan["source_project"]
        target_project = plan["target_project"]
        user = plan["user"]
        source_plan = plan["source_plan"]
        item = plan["plan_item"]
        if item["outcome"] != "copied":
            _append_copy_item(
                run, "plan", item["source_identifier"], item["source_id"],
                item["existing_target_identifier"], item["existing_target_id"],
                item["outcome"], item["note"])
            return

        new_plan = TMPlan(
            project_id=target_project.id,
            identifier=target_project.next_identifier("PLAN"),
            name=item["name"][:255], description=item["description"],
            status=TMPlanStatus.DRAFT,
            planned_start=item["planned_start"], planned_end=item["planned_end"],
            owner=item["owner"],
            auto_adopt_newer_versions=source_plan.auto_adopt_newer_versions,
            created_by=user.username)
        db.session.add(new_plan)
        db.session.flush()
        if plan["normalized_options"].keep_origin:
            _set_origin(new_plan, source_project, source_plan.identifier,
                        None, user, run)
        attachment_map = {}
        _process_dependencies(item["dependencies"], target_project, "plan",
                              new_plan.id, user, run, written_files, {},
                              attachment_map)
        new_plan.description = _remap_attachment_refs(
            new_plan.description, attachment_map)
        _append_copy_item(run, "plan", source_plan.identifier, source_plan.id,
                          new_plan.identifier, new_plan.id, "copied", item["note"])

        platform_map = _execute_platforms(plan, run, new_plan)
        _execute_milestones(plan, run, new_plan)
        build_map = _execute_builds(plan, run, new_plan)
        case_map = {}
        if plan.get("case_plan") is not None:
            case_map = _execute_spec_copy_items(
                plan["case_plan"], run, written_files)["cases"]
        entry_map = _execute_entries(plan, run, new_plan, case_map)
        _execute_assignments(plan, run, entry_map, build_map, platform_map)

    return _execute_atomic_copy(
        plan, plan["content_mode"], worker, existing_run=existing_run,
        cancel_checker=cancel_checker)
