"""Delta2 BSL baseline snapshot, checksum, comparison and export service."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
from collections import Counter
from contextlib import closing

from ..extensions import db
from ..models import User
from .assign_models import TMAssignment
from .baseline_models import (BASELINE_KIND_PLAN,
                              BASELINE_KIND_SPECIFICATION, BASELINE_KINDS,
                              BASELINE_OBJECT_CASE_VERSION,
                              BASELINE_OBJECT_REQUIREMENT_VERSION,
                              BASELINE_STORAGE_DATABASE,
                              BASELINE_STORAGE_OBJECT, TMBaseline,
                              TMBaselineVersion)
from .exec_models import (NOT_RUN_STATUS, effective_results_for_build,
                          result_counts_for_build)
from .keyword_svc import keyword_map_for_versions
from .models import (TMBuild, TMKeyword, TMPlanEntry, TMPlatform,
                     TMReqCaseLink, TMRequirement, TMRequirementGroup,
                     TMRequirementKeyword, TMRequirementRelation,
                     TMRequirementSpecification, TMRequirementVersion,
                     TMSuite, TMTestCase, TMTestCaseRelation,
                     TMTestCaseVersion, new_id, utcnow)
from .storage_svc import (DATABASE_DESTINATION, PURPOSE_BASELINE,
                          TMStorageError, configured_destination,
                          copy_stream_to_destination, non_guessable_key,
                          open_object)

SNAPSHOT_FORMAT = "tm-baseline/v1"
TARGET_CURRENT = "current"
MAX_COMPRESSED_BYTES = 50 * 1024 * 1024
MAX_DECOMPRESSED_BYTES = 100 * 1024 * 1024
ACTION_ADDED = "added"
ACTION_REMOVED = "removed"
ACTION_CHANGED = "changed"
OBJECT_LABEL_UNKNOWN = "object"
OBJECT_TYPE_TEST_CASE = "test case"
INVALID_BASELINE_TYPE_MESSAGE = "Choose a valid baseline type."
VERSION_COMPARE_LINK = "version_compare"
_NOT_GIVEN = object()


class BaselineError(RuntimeError):
    """User/actionable baseline failure with an HTTP-style status."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _enum_value(value) -> str:
    return getattr(value, "value", value or "")


def _iso(value) -> str:
    return value.isoformat() if value is not None else ""


def _text(value) -> str:
    return str(value or "")


def _bounded_text(value, limit=500) -> str:
    value = _text(value)
    return value if len(value) <= limit else value[:limit - 1] + "…"


def _canonical_json(snapshot: dict) -> bytes:
    return json.dumps(snapshot, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def encode_snapshot(snapshot: dict) -> tuple[bytes, str]:
    raw = _canonical_json(snapshot)
    if len(raw) > MAX_DECOMPRESSED_BYTES:
        raise BaselineError("The baseline snapshot exceeds the safety limit.", 413)
    compressed = gzip.compress(raw, compresslevel=9, mtime=0)
    if len(compressed) > MAX_COMPRESSED_BYTES:
        raise BaselineError("The compressed baseline exceeds the safety limit.", 413)
    return compressed, hashlib.sha256(compressed).hexdigest()


def _read_limited(stream, limit: int, label: str) -> bytes:
    chunks = []
    total = 0
    with closing(stream):
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise BaselineError(f"The baseline {label} exceeds the safety limit.",
                                    413)
            chunks.append(chunk)
    return b"".join(chunks)


def _database_payload(baseline: TMBaseline) -> bytes:
    blob = baseline.payload_blob
    if isinstance(blob, memoryview):
        blob = blob.tobytes()
    return bytes(blob or b"")


def payload_bytes_for_baseline(baseline: TMBaseline) -> bytes:
    """Read the compressed payload bytes without silently falling back."""
    if baseline.storage_mode == BASELINE_STORAGE_DATABASE:
        return _database_payload(baseline)
    stream = open_object(baseline, PURPOSE_BASELINE)
    return _read_limited(stream, MAX_COMPRESSED_BYTES + 1, "compressed payload")


def decode_snapshot_payload(payload: bytes, baseline: TMBaseline) -> dict:
    if len(payload) > MAX_COMPRESSED_BYTES:
        raise BaselineError("The compressed baseline exceeds the safety limit.", 413)
    if len(payload) != int(baseline.size_bytes or 0):
        raise BaselineError("Baseline payload size does not match its metadata.", 409)
    checksum = hashlib.sha256(payload).hexdigest()
    if checksum != baseline.checksum_sha256:
        raise BaselineError("Baseline checksum verification failed.", 409)
    with closing(gzip.GzipFile(fileobj=io.BytesIO(payload), mode="rb")) as stream:
        raw = _read_limited(stream, MAX_DECOMPRESSED_BYTES + 1, "snapshot")
    try:
        snapshot = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise BaselineError("The baseline payload is not valid JSON.", 409) from exc
    if not isinstance(snapshot, dict) or \
            snapshot.get("snapshot_format") != SNAPSHOT_FORMAT:
        raise BaselineError("The baseline payload has an unsupported format.", 409)
    if snapshot.get("kind") != baseline.kind:
        raise BaselineError("The baseline payload kind does not match its metadata.",
                            409)
    return snapshot


def load_baseline_snapshot(baseline: TMBaseline) -> dict:
    return decode_snapshot_payload(payload_bytes_for_baseline(baseline), baseline)


def _project_payload(project) -> dict:
    return {"id": project.id, "code": project.code, "name": project.name}


def _base_snapshot(project, kind: str, created_at) -> dict:
    return {
        "snapshot_format": SNAPSHOT_FORMAT,
        "kind": kind,
        "created_at": _iso(created_at),
        "project": _project_payload(project),
        "exact_versions": [],
    }


def _add_exact_version(rows, object_type: str, version, identifier: str) -> None:
    if version is None:
        return
    rows.append({
        "object_type": object_type,
        "object_id": version.id,
        "object_identifier": identifier,
        "object_number": int(version.version or 0),
    })


def _deduplicated_exact_versions(rows) -> list[dict]:
    unique = {}
    for row in rows:
        key = (row["object_type"], row["object_id"])
        unique[key] = row
    return sorted(unique.values(), key=lambda row: (
        row["object_type"], row["object_identifier"], row["object_number"],
        row["object_id"]))


def _keyword_names_for_versions(versions) -> dict:
    by_version = keyword_map_for_versions([row.id for row in versions])
    return {version_id: [keyword.name for keyword in rows]
            for version_id, rows in by_version.items()}


def _case_version_payload(version, keyword_names) -> dict:
    steps = sorted(version.steps, key=lambda row: (row.order or 0, row.id))
    return {
        "id": version.id,
        "version": int(version.version or 0),
        "title": version.title,
        "summary": version.summary,
        "preconditions": version.preconditions,
        "postconditions": version.postconditions,
        "execution_type": _enum_value(version.execution_type),
        "importance": _enum_value(version.importance),
        "author": version.author,
        "change_note": version.change_note,
        "created_at": _iso(version.created_at),
        "keywords": sorted(keyword_names.get(version.id, []), key=str.lower),
        "steps": [{"order": int(step.order or 0), "action": step.action,
                   "expected": step.expected} for step in steps],
    }


def _requirement_version_payload(version) -> dict:
    return {
        "id": version.id,
        "version": int(version.version or 0),
        "title": version.title,
        "description": version.description,
        "author": version.author,
        "change_note": version.change_note,
        "created_at": _iso(version.created_at),
    }


def _requirement_keyword_names(project_id) -> dict:
    links = TMRequirementKeyword.query.all()
    keyword_ids = {row.keyword_id for row in links}
    keywords = {row.id: row.name for row in TMKeyword.query.filter_by(
        project_id=project_id).filter(TMKeyword.id.in_(keyword_ids)).all()} \
        if keyword_ids else {}
    out = {}
    for link in links:
        name = keywords.get(link.keyword_id)
        if name:
            out.setdefault(link.requirement_id, []).append(name)
    for names in out.values():
        names.sort(key=str.lower)
    return out


def _suite_rows(project) -> list[dict]:
    suites = TMSuite.query.filter_by(project_id=project.id).order_by(
        TMSuite.parent_id, TMSuite.order, TMSuite.name, TMSuite.id).all()
    return [{
        "key": suite.id,
        "id": suite.id,
        "parent_id": suite.parent_id or "",
        "name": suite.name,
        "description": suite.description,
        "details": suite.details,
        "order": int(suite.order or 0),
    } for suite in suites]


def _case_rows(project, exact_rows) -> list[dict]:
    cases = TMTestCase.query.filter_by(project_id=project.id).order_by(
        TMTestCase.identifier).all()
    versions = TMTestCaseVersion.query.filter(
        TMTestCaseVersion.case_id.in_([case.id for case in cases])).all() \
        if cases else []
    keyword_names = _keyword_names_for_versions(versions)
    by_case = {}
    for version in versions:
        by_case.setdefault(version.case_id, []).append(version)
    rows = []
    for case in cases:
        case_versions = sorted(by_case.get(case.id, []),
                               key=lambda row: row.version)
        for version in case_versions:
            _add_exact_version(exact_rows, BASELINE_OBJECT_CASE_VERSION,
                               version, case.identifier)
        rows.append({
            "key": case.identifier,
            "id": case.id,
            "identifier": case.identifier,
            "suite_id": case.suite_id or "",
            "status": _enum_value(case.status),
            "owner": case.owner,
            "execution_type": _enum_value(case.execution_type),
            "importance": _enum_value(case.importance),
            "estimated_minutes": case.estimated_minutes,
            "order": int(case.order or 0),
            "current_version": int(case.current_version or 0),
            "versions": [_case_version_payload(version, keyword_names)
                         for version in case_versions],
        })
    return rows


def _specification_rows(project) -> list[dict]:
    specs = TMRequirementSpecification.query.filter_by(
        project_id=project.id).order_by(TMRequirementSpecification.order,
                                        TMRequirementSpecification.title,
                                        TMRequirementSpecification.id).all()
    return [{
        "key": spec.id,
        "id": spec.id,
        "title": spec.title,
        "scope": spec.scope,
        "acceptance_criteria": spec.acceptance_criteria,
        "type": _enum_value(spec.type),
        "status": _enum_value(spec.status),
        "order": int(spec.order or 0),
    } for spec in specs]


def _requirement_group_rows(project) -> list[dict]:
    groups = TMRequirementGroup.query.filter_by(project_id=project.id).order_by(
        TMRequirementGroup.specification_id, TMRequirementGroup.parent_id,
        TMRequirementGroup.order, TMRequirementGroup.name,
        TMRequirementGroup.id).all()
    return [{
        "key": group.id,
        "id": group.id,
        "specification_id": group.specification_id or "",
        "parent_id": group.parent_id or "",
        "name": group.name,
        "order": int(group.order or 0),
    } for group in groups]


def _requirement_rows(project, exact_rows) -> list[dict]:
    requirements = TMRequirement.query.filter_by(project_id=project.id).order_by(
        TMRequirement.identifier).all()
    keyword_names = _requirement_keyword_names(project.id)
    rows = []
    for requirement in requirements:
        versions = TMRequirementVersion.query.filter_by(
            requirement_id=requirement.id).order_by(
            TMRequirementVersion.version).all()
        for version in versions:
            _add_exact_version(exact_rows, BASELINE_OBJECT_REQUIREMENT_VERSION,
                               version, requirement.identifier)
        rows.append({
            "key": requirement.identifier,
            "id": requirement.id,
            "identifier": requirement.identifier,
            "specification_id": requirement.specification_id or "",
            "group_id": requirement.group_id or "",
            "type": _enum_value(requirement.type),
            "status": _enum_value(requirement.status),
            "priority": requirement.priority,
            "owner": requirement.owner,
            "external_ref": requirement.external_ref,
            "order": int(requirement.order or 0),
            "current_version": int(requirement.current_version or 0),
            "keywords": keyword_names.get(requirement.id, []),
            "versions": [_requirement_version_payload(version)
                         for version in versions],
        })
    return rows


def _case_relation_rows(project) -> list[dict]:
    relations = TMTestCaseRelation.query.filter_by(project_id=project.id).all()
    case_ids = {row.case_id for row in relations} | {
        row.related_case_id for row in relations}
    cases = {row.id: row for row in TMTestCase.query.filter(
        TMTestCase.id.in_(case_ids)).all()} if case_ids else {}
    rows = []
    for relation in relations:
        case = cases.get(relation.case_id)
        related = cases.get(relation.related_case_id)
        source = case.identifier if case else relation.case_id
        target = related.identifier if related else relation.related_case_id
        rows.append({
            "key": f"{source}|{_enum_value(relation.relation_type)}|{target}",
            "case": source,
            "related_case": target,
            "relation_type": _enum_value(relation.relation_type),
        })
    return sorted(rows, key=lambda row: row["key"])


def _requirement_relation_rows(project) -> list[dict]:
    relations = TMRequirementRelation.query.filter_by(project_id=project.id).all()
    requirement_ids = {row.requirement_id for row in relations} | {
        row.related_requirement_id for row in relations}
    requirements = {row.id: row for row in TMRequirement.query.filter(
        TMRequirement.id.in_(requirement_ids)).all()} if requirement_ids else {}
    rows = []
    for relation in relations:
        requirement = requirements.get(relation.requirement_id)
        related = requirements.get(relation.related_requirement_id)
        source = requirement.identifier if requirement else relation.requirement_id
        target = related.identifier if related else relation.related_requirement_id
        rows.append({
            "key": f"{source}|{_enum_value(relation.relation_type)}|{target}",
            "requirement": source,
            "related_requirement": target,
            "relation_type": _enum_value(relation.relation_type),
        })
    return sorted(rows, key=lambda row: row["key"])


def _req_case_link_rows(project) -> list[dict]:
    links = TMReqCaseLink.query.join(
        TMRequirement, TMReqCaseLink.requirement_id == TMRequirement.id).filter(
        TMRequirement.project_id == project.id).all()
    requirement_ids = {row.requirement_id for row in links}
    case_ids = {row.case_id for row in links}
    requirements = {row.id: row for row in TMRequirement.query.filter(
        TMRequirement.id.in_(requirement_ids)).all()} if requirement_ids else {}
    cases = {row.id: row for row in TMTestCase.query.filter(
        TMTestCase.id.in_(case_ids)).all()} if case_ids else {}
    rows = []
    for link in links:
        requirement = requirements.get(link.requirement_id)
        case = cases.get(link.case_id)
        req_label = requirement.identifier if requirement else link.requirement_id
        case_label = case.identifier if case else link.case_id
        rows.append({
            "key": f"{req_label}|{case_label}",
            "requirement": req_label,
            "case": case_label,
            "requirement_version": int(link.requirement_version or 0),
        })
    return sorted(rows, key=lambda row: row["key"])


def build_specification_snapshot(project, created_at=None) -> dict:
    """BSL-02 exact immutable specification structure and versions."""
    created_at = created_at or utcnow()
    snapshot = _base_snapshot(project, BASELINE_KIND_SPECIFICATION, created_at)
    exact_rows = []
    snapshot.update({
        "suites": _suite_rows(project),
        "cases": _case_rows(project, exact_rows),
        "requirement_specifications": _specification_rows(project),
        "requirement_groups": _requirement_group_rows(project),
        "requirements": _requirement_rows(project, exact_rows),
        "case_relations": _case_relation_rows(project),
        "requirement_relations": _requirement_relation_rows(project),
        "requirement_case_links": _req_case_link_rows(project),
        "keywords": [
            {"key": row.id, "id": row.id, "name": row.name,
             "description": row.description}
            for row in TMKeyword.query.filter_by(project_id=project.id)
            .order_by(TMKeyword.name).all()],
        # Reserved schema position for custom result statuses. The current
        # application has base result statuses only; keeping the key makes
        # the snapshot format forward compatible without inventing rows.
        "custom_statuses": [],
    })
    snapshot["exact_versions"] = _deduplicated_exact_versions(exact_rows)
    return snapshot


def _plan_payload(plan) -> dict:
    return {
        "id": plan.id,
        "identifier": plan.identifier,
        "name": plan.name,
        "description": plan.description,
        "status": _enum_value(plan.status),
        "planned_start": plan.planned_start,
        "planned_end": plan.planned_end,
        "owner": plan.owner,
        "auto_adopt_newer_versions": bool(plan.auto_adopt_newer_versions),
    }


def _platform_rows(plan) -> list[dict]:
    platforms = sorted(plan.platforms, key=lambda row: (row.name.lower(), row.id))
    return [{"key": row.id, "id": row.id, "name": row.name,
             "description": row.description, "active": bool(row.active)}
            for row in platforms]


def _entry_rows(plan, exact_rows) -> tuple[list[dict], dict]:
    entries = TMPlanEntry.query.filter_by(plan_id=plan.id).order_by(
        TMPlanEntry.position, TMPlanEntry.id).all()
    case_ids = [entry.case_id for entry in entries]
    version_ids = [entry.pinned_version_id for entry in entries]
    cases = {row.id: row for row in TMTestCase.query.filter(
        TMTestCase.id.in_(case_ids)).all()} if case_ids else {}
    versions = {row.id: row for row in TMTestCaseVersion.query.filter(
        TMTestCaseVersion.id.in_(version_ids)).all()} if version_ids else {}
    rows = []
    entries_by_case = {}
    for entry in entries:
        case = cases.get(entry.case_id)
        version = versions.get(entry.pinned_version_id)
        identifier = case.identifier if case else entry.case_id
        entries_by_case[entry.case_id] = entry
        if version is not None:
            _add_exact_version(exact_rows, BASELINE_OBJECT_CASE_VERSION,
                               version, identifier)
        rows.append({
            "key": identifier,
            "id": entry.id,
            "case_id": entry.case_id,
            "case_identifier": identifier,
            "case_status": _enum_value(case.status) if case else "",
            "pinned_version_id": entry.pinned_version_id,
            "pinned_version_number": int(version.version or 0) if version else 0,
            "pinned_version_title": version.title if version else "",
            "position": int(entry.position or 0),
            "urgency": entry.urgency,
            "detached": bool(entry.detached),
        })
    return rows, entries_by_case


def _build_rows(plan) -> tuple[list[dict], dict]:
    builds = TMBuild.query.filter_by(plan_id=plan.id).order_by(
        TMBuild.created_at, TMBuild.name, TMBuild.id).all()
    rows = []
    by_id = {}
    for build in builds:
        counts = result_counts_for_build(plan, build.id)
        row = {
            "key": build.name,
            "id": build.id,
            "name": build.name,
            "description": build.description,
            "release_date": build.release_date,
            "state": _enum_value(build.state),
            "active": bool(build.active),
            "product_version": build.product_version,
            "carry_forward": bool(build.carry_forward),
            "created_at": _iso(build.created_at),
            "result_summary": {key: int(counts.get(key, 0))
                               for key in sorted(counts)},
        }
        rows.append(row)
        by_id[build.id] = row
    return rows, by_id


def _result_rows(plan, entry_rows, platforms) -> list[dict]:
    builds = TMBuild.query.filter_by(plan_id=plan.id).order_by(
        TMBuild.created_at, TMBuild.name, TMBuild.id).all()
    platform_rows = platforms or [{"id": None, "name": ""}]
    rows = []
    for build in builds:
        effective = effective_results_for_build(plan, build.id)
        for entry in entry_rows:
            if entry["detached"]:
                continue
            for platform in platform_rows:
                platform_id = platform["id"]
                status = effective.get((entry["case_id"], platform_id),
                                       NOT_RUN_STATUS)
                rows.append({
                    "key": f"{build.name}|{entry['case_identifier']}|{platform['name']}",
                    "build": build.name,
                    "case": entry["case_identifier"],
                    "platform": platform["name"],
                    "status": status,
                })
    return sorted(rows, key=lambda row: row["key"])


def _assignment_rows(entry_rows, builds_by_id, platform_rows) -> list[dict]:
    entry_ids = [row["id"] for row in entry_rows]
    assignments = TMAssignment.query.filter(
        TMAssignment.entry_id.in_(entry_ids)).all() if entry_ids else []
    user_ids = {row.user_id for row in assignments}
    users = {row.id: row for row in User.query.filter(
        User.id.in_(user_ids)).all()} if user_ids else {}
    entries_by_id = {row["id"]: row for row in entry_rows}
    platforms_by_id = {row["id"]: row for row in platform_rows}
    rows = []
    for assignment in assignments:
        entry = entries_by_id.get(assignment.entry_id)
        build = builds_by_id.get(assignment.build_id)
        if entry is None or build is None:
            continue
        platform = platforms_by_id.get(assignment.platform_id)
        user = users.get(assignment.user_id)
        username = user.username if user else str(assignment.user_id)
        rows.append({
            "key": (f"{build['name']}|{entry['case_identifier']}|"
                    f"{platform['name'] if platform else ''}"),
            "build": build["name"],
            "case": entry["case_identifier"],
            "platform": platform["name"] if platform else "",
            "assignee_username": username,
            "due_date": assignment.due_date,
            "assigned_by": assignment.assigned_by,
        })
    return sorted(rows, key=lambda row: row["key"])


def _coverage_source_rows(project):
    requirements = TMRequirement.query.filter_by(project_id=project.id).order_by(
        TMRequirement.identifier).all()
    requirement_ids = [row.id for row in requirements]
    links = TMReqCaseLink.query.filter(
        TMReqCaseLink.requirement_id.in_(requirement_ids)).all() \
        if requirement_ids else []
    case_ids = {link.case_id for link in links}
    cases = {row.id: row for row in TMTestCase.query.filter(
        TMTestCase.id.in_(case_ids)).all()} if case_ids else {}
    links_by_requirement = {}
    for link in links:
        links_by_requirement.setdefault(link.requirement_id, []).append(link)
    return requirements, links_by_requirement, cases


def _coverage_link_state(requirement_links, entries_by_case, cases):
    covering = []
    linked_versions = []
    for link in requirement_links:
        entry = entries_by_case.get(link.case_id)
        case = cases.get(link.case_id)
        if entry is not None and not entry.detached and case is not None:
            covering.append(case.identifier)
        linked_versions.append(int(link.requirement_version or 0))
    return sorted(set(covering)), sorted(set(linked_versions))


def _coverage_row(requirement, requirement_links, entries_by_case, cases,
                  exact_rows) -> dict:
    version = requirement.version_row()
    if version is not None:
        _add_exact_version(exact_rows, BASELINE_OBJECT_REQUIREMENT_VERSION,
                           version, requirement.identifier)
    covering, linked_versions = _coverage_link_state(
        requirement_links, entries_by_case, cases)
    return {
        "key": requirement.identifier,
        "requirement": requirement.identifier,
        "requirement_status": _enum_value(requirement.status),
        "requirement_version": int(requirement.current_version or 0),
        "requirement_version_id": version.id if version else "",
        "linked_versions": linked_versions,
        "covered": bool(covering),
        "covering_cases": covering,
    }


def _coverage_rows(project, entries_by_case, exact_rows) -> list[dict]:
    requirements, links_by_requirement, cases = _coverage_source_rows(project)
    rows = []
    for requirement in requirements:
        requirement_links = links_by_requirement.get(requirement.id, [])
        if not requirement_links:
            continue
        rows.append(_coverage_row(requirement, requirement_links,
                                  entries_by_case, cases, exact_rows))
    return rows


def build_plan_snapshot(project, plan, created_at=None) -> dict:
    """BSL-01 exact immutable plan structure and execution state."""
    if plan is None or plan.project_id != project.id:
        raise BaselineError("Choose a test plan for a plan baseline.", 400)
    created_at = created_at or utcnow()
    snapshot = _base_snapshot(project, BASELINE_KIND_PLAN, created_at)
    exact_rows = []
    entry_rows, entries_by_case = _entry_rows(plan, exact_rows)
    build_rows, builds_by_id = _build_rows(plan)
    platform_rows = _platform_rows(plan)
    snapshot.update({
        "plan": _plan_payload(plan),
        "platforms": platform_rows,
        "entries": entry_rows,
        "builds": build_rows,
        "results": _result_rows(plan, entry_rows, platform_rows),
        "assignments": _assignment_rows(entry_rows, builds_by_id,
                                        platform_rows),
        "coverage": _coverage_rows(project, entries_by_case, exact_rows),
    })
    snapshot["exact_versions"] = _deduplicated_exact_versions(exact_rows)
    return snapshot


def build_snapshot(project, kind: str, plan=None, created_at=None) -> dict:
    if kind == BASELINE_KIND_PLAN:
        return build_plan_snapshot(project, plan, created_at=created_at)
    if kind == BASELINE_KIND_SPECIFICATION:
        return build_specification_snapshot(project, created_at=created_at)
    raise BaselineError(INVALID_BASELINE_TYPE_MESSAGE, 400)


def _validate_baseline_request(project, kind: str, plan, name: str) -> str:
    if kind not in BASELINE_KINDS:
        raise BaselineError(INVALID_BASELINE_TYPE_MESSAGE, 400)
    if kind == BASELINE_KIND_PLAN and (plan is None or plan.project_id != project.id):
        raise BaselineError("Choose a test plan for a plan baseline.", 400)
    if kind == BASELINE_KIND_SPECIFICATION:
        plan = None
    name = (name or "").strip()
    if not name:
        raise BaselineError("Baseline name is required.", 400)
    if len(name) > 255:
        raise BaselineError("Baseline name is too long.", 400)
    return name


def _write_payload_object(project, baseline_id: str, payload: bytes,
                          checksum: str):
    destination = configured_destination(PURPOSE_BASELINE)
    if destination == DATABASE_DESTINATION:
        return BASELINE_STORAGE_DATABASE, "", "", payload
    key = non_guessable_key(project.id, baseline_id)
    try:
        ref, size, stored_checksum = copy_stream_to_destination(
            io.BytesIO(payload), key, destination, PURPOSE_BASELINE, checksum)
    except TMStorageError:
        raise
    except Exception as exc:
        raise BaselineError(f"Baseline storage failed: {exc}", 502) from exc
    if size != len(payload) or stored_checksum != checksum:
        raise BaselineError("Baseline storage verification failed.", 502)
    return BASELINE_STORAGE_OBJECT, destination, ref, None


def _persist_version_memberships(baseline: TMBaseline, snapshot: dict) -> None:
    seen = set()
    for row in snapshot.get("exact_versions", []):
        key = (row.get("object_type"), row.get("object_id"))
        if not all(key) or key in seen:
            continue
        seen.add(key)
        db.session.add(TMBaselineVersion(
            baseline_id=baseline.id,
            object_type=row["object_type"],
            object_id=row["object_id"],
            object_identifier=_text(row.get("object_identifier"))[:64],
            object_number=int(row.get("object_number") or 0)))


def create_baseline(user, project, kind: str, *, name: str,
                    description: str = "", plan=None, automatic=False,
                    auto_trigger: str = "") -> TMBaseline:
    """Create one immutable checksummed baseline in the caller's transaction."""
    name = _validate_baseline_request(project, kind, plan, name)
    created_at = utcnow()
    snapshot = build_snapshot(project, kind, plan=plan, created_at=created_at)
    payload, checksum = encode_snapshot(snapshot)
    baseline_id = new_id()
    storage_mode, destination, storage_path, blob = _write_payload_object(
        project, baseline_id, payload, checksum)
    baseline = TMBaseline(
        id=baseline_id, project_id=project.id,
        plan_id=plan.id if kind == BASELINE_KIND_PLAN and plan is not None else None,
        kind=kind, name=name, description=(description or "")[:20000],
        creator=getattr(user, "username", "system"), created_at=created_at,
        automatic=bool(automatic), auto_trigger=(auto_trigger or "")[:32],
        storage_mode=storage_mode, storage_destination=destination,
        storage_path=storage_path, payload_blob=blob,
        checksum_sha256=checksum, size_bytes=len(payload))
    db.session.add(baseline)
    db.session.flush()
    _persist_version_memberships(baseline, snapshot)
    return baseline


def automatic_plan_baseline(user, plan, trigger: str):
    """Create the BSL-03 automatic plan baseline when the project opted in."""
    from .models import TMProject
    project = db.session.get(TMProject, plan.project_id)
    if project is None or not getattr(project, "opt_auto_baselines", False):
        return None
    trigger_label = "build close" if trigger == "build_close" else "plan completion"
    name = f"{plan.identifier} automatic {trigger_label} baseline"
    return create_baseline(user, project, BASELINE_KIND_PLAN, name=name,
                           description=f"Automatic baseline on {trigger_label}.",
                           plan=plan, automatic=True, auto_trigger=trigger)


def delete_baseline(baseline: TMBaseline) -> None:
    """Delete metadata inside the caller's transaction and retire object bytes.

    BSL-06: an automatic baseline is protected while its project's automatic
    baseline rule is still enabled; the rule must be switched off first.
    """
    from .models import TMProject
    project = db.session.get(TMProject, baseline.project_id)
    if baseline.automatic and project is not None and \
            getattr(project, "opt_auto_baselines", False):
        raise BaselineError(
            "This baseline was created by the project's automatic baseline rule. "
            "Disable automatic baselines in the project before deleting it.", 409)
    if baseline.storage_mode == BASELINE_STORAGE_OBJECT and baseline.storage_path:
        from .storage_jobs import queue_storage_deletion
        queue_storage_deletion(baseline, PURPOSE_BASELINE)
    db.session.delete(baseline)


def _baseline_signatures_json(baseline: TMBaseline) -> list[dict]:
    from .signatures import signature_json_list, signatures_for_object
    return signature_json_list(signatures_for_object("baseline", baseline.id))


def baseline_descriptor(baseline: TMBaseline) -> dict:
    return {
        "id": baseline.id,
        "project_id": baseline.project_id,
        "plan_id": baseline.plan_id,
        "kind": baseline.kind,
        "name": baseline.name,
        "description": baseline.description,
        "creator": baseline.creator,
        "created_at": _iso(baseline.created_at),
        "automatic": bool(baseline.automatic),
        "auto_trigger": baseline.auto_trigger,
        "storage_mode": baseline.storage_mode,
        "storage_destination": baseline.storage_destination,
        "checksum_sha256": baseline.checksum_sha256,
        "size_bytes": int(baseline.size_bytes or 0),
        "version_count": TMBaselineVersion.query.filter_by(
            baseline_id=baseline.id).count(),
        "signatures": _baseline_signatures_json(baseline),
    }


def snapshot_for_comparison(project, kind: str, target: str, *,
                            baseline=None, plan=None) -> tuple[str, dict]:
    """Resolve ``current`` or a baseline id/name target into a verified snapshot."""
    if target == TARGET_CURRENT:
        return "Current state", build_snapshot(project, kind, plan=plan)
    row = baseline
    if row is None:
        row = db.session.get(TMBaseline, target)
    if row is None or row.project_id != project.id or row.kind != kind:
        raise BaselineError("Baseline not found for this comparison.", 404)
    return row.name, load_baseline_snapshot(row)


def _normalized(value):
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"))
    if value is None:
        return ""
    return str(value)


def _display(value) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if value in (None, "", []):
        return "—"
    return _bounded_text(_normalized(value), 240)


def _comparison_row(area, action, object_type, object_key, field="",
                    left=_NOT_GIVEN, right=_NOT_GIVEN, detail="",
                    metadata=None) -> dict:
    row = {
        "area": area,
        "action": action,
        "object_type": object_type,
        "object": object_key or OBJECT_LABEL_UNKNOWN,
        "field": field,
        "left": "" if left is _NOT_GIVEN else _display(left),
        "right": "" if right is _NOT_GIVEN else _display(right),
        "detail": detail,
        "metadata": metadata or {},
    }
    return row


def _object_label(row: dict, key: str) -> str:
    for field in ("case_identifier", "case", "requirement", "identifier", "name",
                  "title"):
        if row.get(field):
            return str(row[field])
    return str(key)


def _compare_collection(left_rows, right_rows, area: str, object_type: str,
                        fields: tuple[str, ...], rows: list[dict]) -> None:
    left_map = {row.get("key", ""): row for row in left_rows}
    right_map = {row.get("key", ""): row for row in right_rows}
    for key in sorted(set(left_map) | set(right_map)):
        left = left_map.get(key)
        right = right_map.get(key)
        label = _object_label(left or right or {}, key)
        if left is None:
            rows.append(_comparison_row(area, ACTION_ADDED, object_type, label,
                                        right=right.get("name") or right.get("title")
                                        or label))
            continue
        if right is None:
            rows.append(_comparison_row(area, ACTION_REMOVED, object_type, label,
                                        left=left.get("name") or left.get("title")
                                        or label))
            continue
        for field in fields:
            if _normalized(left.get(field)) == _normalized(right.get(field)):
                continue
            rows.append(_comparison_row(
                area, ACTION_CHANGED, object_type, label, field=field,
                left=left.get(field), right=right.get(field)))


def _version_change_metadata(object_type: str, identifier: str, left: dict,
                             right: dict, object_id: str = "") -> dict:
    return {
        VERSION_COMPARE_LINK: {
            "object_type": object_type,
            "object_id": object_id,
            "identifier": identifier,
            "left_version": left.get("version", 0),
            "right_version": right.get("version", 0),
            "left_version_id": left.get("version_id", ""),
            "right_version_id": right.get("version_id", ""),
        }
    }


def _compare_version_field(left_map, right_map, area: str, object_type: str,
                           left_field: str, number_field: str, rows: list[dict],
                           version_object_type: str) -> None:
    for key in sorted(set(left_map) & set(right_map)):
        left = left_map[key]
        right = right_map[key]
        if left.get(left_field) == right.get(left_field):
            continue
        identifier = _object_label(left, key)
        metadata = _version_change_metadata(
            version_object_type, identifier,
            {"version": left.get(number_field, 0),
             "version_id": left.get(left_field, "")},
            {"version": right.get(number_field, 0),
             "version_id": right.get(left_field, "")},
            object_id=left.get("case_id", ""))
        rows.append(_comparison_row(
            area, ACTION_CHANGED, object_type, identifier, field="version",
            left=f"v{left.get(number_field, 0)}",
            right=f"v{right.get(number_field, 0)}",
            detail="Exact version changed", metadata=metadata))


def _index(rows) -> dict:
    return {row.get("key", ""): row for row in rows}


def compare_plan_snapshots(left: dict, right: dict) -> dict:
    rows = []
    _compare_collection(left.get("entries", []), right.get("entries", []),
                        "Plan entries", OBJECT_TYPE_TEST_CASE,
                        ("position", "urgency", "detached", "case_status"), rows)
    _compare_version_field(_index(left.get("entries", [])),
                           _index(right.get("entries", [])), "Plan entries",
                           OBJECT_TYPE_TEST_CASE, "pinned_version_id",
                           "pinned_version_number", rows,
                           BASELINE_OBJECT_CASE_VERSION)
    _compare_collection(left.get("platforms", []), right.get("platforms", []),
                        "Platforms", "platform",
                        ("name", "description", "active"), rows)
    _compare_collection(left.get("builds", []), right.get("builds", []),
                        "Builds", "build",
                        ("description", "release_date", "state", "active",
                         "product_version", "carry_forward", "result_summary"),
                        rows)
    _compare_collection(left.get("results", []), right.get("results", []),
                        "Results", "result", ("status",), rows)
    _compare_collection(left.get("assignments", []), right.get("assignments", []),
                        "Assignments", "assignment",
                        ("assignee_username", "due_date"), rows)
    _compare_collection(left.get("coverage", []), right.get("coverage", []),
                        "Coverage", "requirement",
                        ("requirement_status", "requirement_version",
                         "linked_versions", "covered", "covering_cases"), rows)
    return {"kind": BASELINE_KIND_PLAN, "rows": rows,
            "summary": comparison_summary(rows)}


def compare_specification_snapshots(left: dict, right: dict) -> dict:
    rows = []
    _compare_collection(left.get("suites", []), right.get("suites", []),
                        "Test case tree", "suite",
                        ("parent_id", "name", "description", "details", "order"),
                        rows)
    _compare_collection(left.get("cases", []), right.get("cases", []),
                        "Test cases", OBJECT_TYPE_TEST_CASE,
                        ("suite_id", "status", "owner", "execution_type",
                         "importance", "estimated_minutes", "order"), rows)
    case_index_left = _index(left.get("cases", []))
    case_index_right = _index(right.get("cases", []))
    _compare_case_current_versions(case_index_left, case_index_right, rows)
    _compare_collection(left.get("requirement_specifications", []),
                        right.get("requirement_specifications", []),
                        "Requirement specifications", "requirement specification",
                        ("title", "scope", "acceptance_criteria", "type",
                         "status", "order"), rows)
    _compare_collection(left.get("requirement_groups", []),
                        right.get("requirement_groups", []),
                        "Requirement tree", "requirement group",
                        ("specification_id", "parent_id", "name", "order"), rows)
    _compare_collection(left.get("requirements", []), right.get("requirements", []),
                        "Requirements", "requirement",
                        ("specification_id", "group_id", "type", "status",
                         "priority", "owner", "external_ref", "order", "keywords"),
                        rows)
    requirement_index_left = _index(left.get("requirements", []))
    requirement_index_right = _index(right.get("requirements", []))
    _compare_requirement_current_versions(requirement_index_left,
                                          requirement_index_right, rows)
    _compare_collection(left.get("case_relations", []),
                        right.get("case_relations", []), "Case relations",
                        "case relation", (), rows)
    _compare_collection(left.get("requirement_relations", []),
                        right.get("requirement_relations", []),
                        "Requirement relations", "requirement relation", (), rows)
    _compare_collection(left.get("requirement_case_links", []),
                        right.get("requirement_case_links", []),
                        "Coverage links", "coverage link",
                        ("requirement_version",), rows)
    _compare_collection(left.get("keywords", []), right.get("keywords", []),
                        "Keywords", "keyword", ("name", "description"), rows)
    return {"kind": BASELINE_KIND_SPECIFICATION, "rows": rows,
            "summary": comparison_summary(rows)}


def _compare_case_current_versions(left_map, right_map, rows) -> None:
    for key in sorted(set(left_map) & set(right_map)):
        left = left_map[key]
        right = right_map[key]
        if int(left.get("current_version") or 0) == \
                int(right.get("current_version") or 0):
            continue
        metadata = _version_change_metadata(
            BASELINE_OBJECT_CASE_VERSION, key,
            {"version": left.get("current_version", 0)},
            {"version": right.get("current_version", 0)},
            object_id=left.get("id", ""))
        rows.append(_comparison_row(
            "Test cases", ACTION_CHANGED, OBJECT_TYPE_TEST_CASE, key, field="current_version",
            left=f"v{left.get('current_version', 0)}",
            right=f"v{right.get('current_version', 0)}",
            detail="Current exact case version changed", metadata=metadata))


def _compare_requirement_current_versions(left_map, right_map, rows) -> None:
    for key in sorted(set(left_map) & set(right_map)):
        left = left_map[key]
        right = right_map[key]
        if int(left.get("current_version") or 0) == \
                int(right.get("current_version") or 0):
            continue
        metadata = _version_change_metadata(
            BASELINE_OBJECT_REQUIREMENT_VERSION, key,
            {"version": left.get("current_version", 0)},
            {"version": right.get("current_version", 0)},
            object_id=left.get("id", ""))
        rows.append(_comparison_row(
            "Requirements", ACTION_CHANGED, "requirement", key,
            field="current_version", left=f"v{left.get('current_version', 0)}",
            right=f"v{right.get('current_version', 0)}",
            detail="Current exact requirement version changed", metadata=metadata))


def comparison_summary(rows: list[dict]) -> dict:
    actions = Counter(row["action"] for row in rows)
    areas = Counter(row["area"] for row in rows)
    return {
        "total": len(rows),
        "added": int(actions.get(ACTION_ADDED, 0)),
        "removed": int(actions.get(ACTION_REMOVED, 0)),
        "changed": int(actions.get(ACTION_CHANGED, 0)),
        "by_area": {key: int(areas[key]) for key in sorted(areas)},
    }


def compare_snapshots(kind: str, left: dict, right: dict) -> dict:
    if left.get("kind") != kind or right.get("kind") != kind:
        raise BaselineError("The two comparison sides have different baseline types.",
                            400)
    if kind == BASELINE_KIND_PLAN:
        return compare_plan_snapshots(left, right)
    if kind == BASELINE_KIND_SPECIFICATION:
        return compare_specification_snapshots(left, right)
    raise BaselineError(INVALID_BASELINE_TYPE_MESSAGE, 400)


def comparison_export_content(project, left_name: str, right_name: str,
                              comparison: dict) -> dict:
    """Structured content consumable by every existing document output format."""
    rows = comparison.get("rows", [])
    summary = comparison.get("summary", {})
    headers = ["area", "action", "object type", "object", "field", "left", "right"]
    export_rows = [[row["area"], row["action"], row["object_type"], row["object"],
                    row["field"], row["left"], row["right"]] for row in rows]
    sections = []
    areas = sorted({row["area"] for row in rows})
    for index, area in enumerate(areas, start=1):
        area_rows = [row for row in rows if row["area"] == area]
        sections.append({
            "anchor": f"area-{index}",
            "level": 2,
            "heading": area,
            "paragraphs": [f"{len(area_rows)} difference(s) in this area."],
            "tables": [{"headers": headers, "rows": [
                [row["area"], row["action"], row["object_type"], row["object"],
                 row["field"], row["left"], row["right"]]
                for row in area_rows]}],
        })
    if not sections:
        sections.append({
            "anchor": "no-differences", "level": 2,
            "heading": "No differences",
            "paragraphs": ["The compared states are identical in the snapshot scope."],
            "tables": [],
        })
    return {
        "title": f"{project.name} — baseline comparison",
        "filename_stem": f"{project.code}-baseline-comparison",
        "toc": True,
        "toc_label": "Table of contents",
        "generated_at": utcnow(),
        "metadata": [
            ("Project", f"{project.code} — {project.name}"),
            ("Baseline type", comparison.get("kind", "")),
            ("Left", left_name),
            ("Right", right_name),
            ("Differences", str(summary.get("total", len(rows)))),
            ("Added / removed / changed",
             f"{summary.get('added', 0)} / {summary.get('removed', 0)} / "
             f"{summary.get('changed', 0)}"),
        ],
        "sections": sections,
        "export_table": {"headers": headers, "rows": export_rows},
        "estimated_rows": len(export_rows),
    }


def case_has_baseline_versions(case) -> bool:
    version_ids = [row.id for row in case.versions]
    if not version_ids:
        return False
    return db.session.query(TMBaselineVersion.id).filter_by(
        object_type=BASELINE_OBJECT_CASE_VERSION).filter(
        TMBaselineVersion.object_id.in_(version_ids)).first() is not None


def requirement_has_baseline_versions(requirement) -> bool:
    return db.session.query(TMBaselineVersion.id).filter_by(
        object_type=BASELINE_OBJECT_REQUIREMENT_VERSION).join(
        TMRequirementVersion,
        TMBaselineVersion.object_id == TMRequirementVersion.id).filter(
        TMRequirementVersion.requirement_id == requirement.id).first() is not None
