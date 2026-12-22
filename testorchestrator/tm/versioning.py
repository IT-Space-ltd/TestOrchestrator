"""Delta2 VER core predicates and version-number/deletion semantics."""

from sqlalchemy import func

from ..extensions import db
from .exec_models import TMExecution
from .models import (TMCaseVersionKeyword, TMPlanEntry, TMReqCaseLink,
                     TMRequirement, TMRequirementStatus, TMRequirementVersion,
                     TMReviewComment, TMStep, TMTestCase, TMTestCaseVersion,
                     TMMainStatus)

_VERSION_BLOCKER_MISSING = "missing version"
_VERSION_BLOCKER_RESULTS = "execution results"
_VERSION_BLOCKER_BASELINE = "a baseline"
_VERSION_BLOCKER_SIGNATURE = "an electronic signature"
_VERSION_BLOCKER_PLAN_ENTRY = "a plan entry reference"
_VERSION_BLOCKER_ONLY_CASE = "the case's only version"
_VERSION_BLOCKER_NOT_NEWEST = "not the newest version"
_VERSION_BLOCKER_MISSING_CASE = "missing test case"
_VERSION_BLOCKER_EXTERNAL_MASTER = (
    "the external requirement source is the master")
_VERSION_BLOCKER_COVERAGE_OR_BASELINE = "coverage links or a baseline"
_VERSION_BLOCKER_ONLY_REQUIREMENT = "the requirement's only version"
_VERSION_BLOCKER_MISSING_REQUIREMENT = "missing requirement"


def _content_hash_payload(payload) -> str:
    import hashlib
    import json
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def case_version_content_reference(version) -> str:
    return f"tm.test_case_version/{version.id}"


def case_version_content_hash(version) -> str:
    """Hash the immutable case-version content referenced by an audit row."""
    return _content_hash_payload({
        "case_id": version.case_id,
        "version": version.version,
        "title": version.title,
        "summary": version.summary,
        "preconditions": version.preconditions,
        "postconditions": version.postconditions,
        "execution_type": getattr(version.execution_type, "value",
                                  version.execution_type),
        "importance": getattr(version.importance, "value", version.importance),
        "steps": [{"order": step.order, "action": step.action,
                   "expected": step.expected}
                  for step in sorted(version.steps, key=lambda row: row.order)],
    })


def requirement_version_content_reference(version) -> str:
    return f"tm.requirement_version/{version.id}"


def requirement_version_content_hash(version) -> str:
    """Hash the immutable requirement-version content referenced by audit."""
    return _content_hash_payload({
        "requirement_id": version.requirement_id,
        "version": version.version,
        "title": version.title,
        "description": version.description,
    })


def case_version_has_results(version) -> bool:
    if version is None or not version.id:
        return False
    return db.session.query(TMExecution.id).filter_by(
        case_version_id=version.id).first() is not None


_case_baseline_membership_checkers = []


def register_case_baseline_checker(checker) -> None:
    """T40 registers exact case-version baseline membership here."""
    _case_baseline_membership_checkers.append(checker)


def case_version_in_baseline(version) -> bool:
    """Whether an exact case version is contained in any baseline."""
    if version is None or not version.id:
        return False
    return any(checker(version)
               for checker in tuple(_case_baseline_membership_checkers))


def case_version_locked(version) -> bool:
    """VER-01/BSL-05: executions or baseline membership lock content."""
    return case_version_has_results(version) or case_version_in_baseline(version)


_baseline_membership_checkers = []


def register_requirement_baseline_checker(checker) -> None:
    """T40 registers exact baseline membership here; VER-06 callers stay central."""
    _baseline_membership_checkers.append(checker)


def requirement_version_in_baseline(version) -> bool:
    """T40 baseline hook; kept central so VER-06 callers do not change."""
    if version is None or not version.id:
        return False
    return any(checker(version)
               for checker in tuple(_baseline_membership_checkers))


def requirement_version_locked(version) -> bool:
    """VER-06: exact-version coverage links and baselines lock content."""
    if version is None:
        return False
    linked = db.session.query(TMReqCaseLink.requirement_id).filter_by(
        requirement_id=version.requirement_id,
        requirement_version=version.version).first() is not None
    return linked or requirement_version_in_baseline(version)


def requirement_content_copy_required(version, previous_status,
                                      desired_status, content_changed) -> bool:
    """Central VER-06 copy-on-edit decision for requirement content."""
    review_copies = previous_status != TMRequirementStatus.DRAFT or \
        desired_status != TMRequirementStatus.DRAFT
    return bool(content_changed and
                (requirement_version_locked(version) or review_copies))


def newest_case_version(case):
    return TMTestCaseVersion.query.filter_by(case_id=case.id).order_by(
        TMTestCaseVersion.version.desc()).first()


def newest_requirement_version(requirement):
    return TMRequirementVersion.query.filter_by(
        requirement_id=requirement.id).order_by(
        TMRequirementVersion.version.desc()).first()


def allocate_next_case_version(case) -> int:
    highest = db.session.query(func.max(TMTestCaseVersion.version)).filter_by(
        case_id=case.id).scalar() or 0
    number = max(case.version_seq or 0, case.current_version or 0,
                 highest) + 1
    case.version_seq = number
    case.current_version = number
    return number


def allocate_next_requirement_version(requirement) -> int:
    highest = db.session.query(
        func.max(TMRequirementVersion.version)).filter_by(
        requirement_id=requirement.id).scalar() or 0
    number = max(requirement.version_seq or 0,
                 requirement.current_version or 0, highest) + 1
    requirement.version_seq = number
    requirement.current_version = number
    return number


def copy_case_version(case, source, author, change_note, steps=None):
    """Allocate and copy one case version, including ordered step content."""
    number = allocate_next_case_version(case)
    copied = TMTestCaseVersion(
        case_id=case.id, version=number, title=source.title,
        summary=source.summary, preconditions=source.preconditions,
        postconditions=source.postconditions,
        execution_type=source.execution_type,
        importance=source.importance,
        author=author, change_note=(change_note or "")[:512])
    db.session.add(copied)
    db.session.flush()
    from .keyword_svc import copy_case_version_keywords
    copy_case_version_keywords(source, copied)
    from .repo_svc import copy_script_links
    copy_script_links(source, copied)
    if steps is None:
        rows = [{"action": step.action, "expected": step.expected,
                 "order": step.order} for step in source.steps]
    else:
        rows = steps
    for index, row in enumerate(rows):
        db.session.add(TMStep(
            version_id=copied.id, order=row.get("order", index),
            action=row["action"][:4000], expected=row["expected"][:4000]))
    return copied


def sync_case_classification_from_version(case, version) -> None:
    if version is None:
        return
    if version.execution_type is not None:
        case.execution_type = version.execution_type
    if version.importance is not None:
        case.importance = version.importance


def initial_status_for_copied_case_version(_project):
    """Copied versions enter the workflow at its initial state.

    Draft is both the mandatory start under project-required review
    (WFL-03) and the only default state exposed by the current project
    model. Keeping the predicate central preserves one VER-02 decision
    point for browser, bulk, API and workflow-revival callers.
    """
    return TMMainStatus.DRAFT


def _version_signature_exists(object_type, object_id, version_number) -> bool:
    from ..models import ElectronicSignature
    return db.session.query(ElectronicSignature.id).filter_by(
        object_type=object_type, object_id=str(object_id),
        object_version=str(version_number)).first() is not None


def case_version_delete_blocker(version) -> str:
    if version is None:
        return _VERSION_BLOCKER_MISSING
    if case_version_has_results(version):
        return _VERSION_BLOCKER_RESULTS
    if case_version_in_baseline(version):
        return _VERSION_BLOCKER_BASELINE
    if _version_signature_exists("case", version.case_id, version.version):
        return _VERSION_BLOCKER_SIGNATURE
    if TMPlanEntry.query.filter_by(pinned_version_id=version.id).count():
        return _VERSION_BLOCKER_PLAN_ENTRY
    case = db.session.get(TMTestCase, version.case_id)
    versions = TMTestCaseVersion.query.filter_by(case_id=version.case_id).all()
    if len(versions) <= 1:
        return _VERSION_BLOCKER_ONLY_CASE
    newest = max(row.version for row in versions)
    if version.version != newest:
        return _VERSION_BLOCKER_NOT_NEWEST
    if case is None:
        return _VERSION_BLOCKER_MISSING_CASE
    return ""


def requirement_version_delete_blocker(version) -> str:
    if version is None:
        return _VERSION_BLOCKER_MISSING
    from .ers_models import TMRequirementSourceItem
    if TMRequirementSourceItem.query.filter_by(
            requirement_id=version.requirement_id).first() is not None:
        return _VERSION_BLOCKER_EXTERNAL_MASTER
    if requirement_version_locked(version):
        return _VERSION_BLOCKER_COVERAGE_OR_BASELINE
    if _version_signature_exists(
            "requirement", version.requirement_id, version.version):
        return _VERSION_BLOCKER_SIGNATURE
    requirement = db.session.get(TMRequirement, version.requirement_id)
    versions = TMRequirementVersion.query.filter_by(
        requirement_id=version.requirement_id).all()
    if len(versions) <= 1:
        return _VERSION_BLOCKER_ONLY_REQUIREMENT
    newest = max(row.version for row in versions)
    if version.version != newest:
        return _VERSION_BLOCKER_NOT_NEWEST
    if requirement is None:
        return _VERSION_BLOCKER_MISSING_REQUIREMENT
    return ""


def version_delete_blocker_explanation(blocker: str) -> str:
    """Human-readable version-history explanation for a central delete
    blocker. The blocker values themselves remain stable machine/API
    strings; this presentation text turns them into a sentence fragment."""
    explanations = {
        _VERSION_BLOCKER_MISSING: "the version is missing",
        _VERSION_BLOCKER_RESULTS: "execution results preserve this version",
        _VERSION_BLOCKER_BASELINE: "a baseline includes this version",
        _VERSION_BLOCKER_SIGNATURE:
            "an electronic signature is bound to this version",
        _VERSION_BLOCKER_PLAN_ENTRY: "a plan entry pins this version",
        _VERSION_BLOCKER_ONLY_CASE: "it is the case's only version",
        _VERSION_BLOCKER_NOT_NEWEST:
            "only the newest unused version can be deleted",
        _VERSION_BLOCKER_MISSING_CASE: "the owning test case is missing",
        _VERSION_BLOCKER_EXTERNAL_MASTER:
            _VERSION_BLOCKER_EXTERNAL_MASTER,
        _VERSION_BLOCKER_COVERAGE_OR_BASELINE:
            "coverage links or a baseline preserve this version",
        _VERSION_BLOCKER_ONLY_REQUIREMENT:
            "it is the requirement's only version",
        _VERSION_BLOCKER_MISSING_REQUIREMENT: "the owning requirement is missing",
    }
    return explanations.get(blocker, blocker)


def retire_version_step_attachment_files(project_id, version) -> None:
    from .attachment_models import TMAttachment
    from .storage_jobs import retire_attachment_files
    step_ids = {step.id for step in version.steps}
    if not step_ids:
        return
    rows = TMAttachment.query.filter_by(
        project_id=project_id, object_type="step", file_state="stored").filter(
        TMAttachment.object_id.in_(step_ids)).all()
    retire_attachment_files(rows)


def delete_case_version(version):
    blocker = case_version_delete_blocker(version)
    if blocker:
        raise ValueError(blocker)
    case = db.session.get(TMTestCase, version.case_id)
    number = version.version
    TMCaseVersionKeyword.query.filter_by(version_id=version.id).delete(
        synchronize_session=False)
    for comment in TMReviewComment.query.filter_by(version_id=version.id).all():
        db.session.delete(comment)
    db.session.delete(version)
    db.session.flush()
    replacement = newest_case_version(case)
    if case.current_version == number and replacement is not None:
        case.current_version = replacement.version
        sync_case_classification_from_version(case, replacement)
    return replacement


def delete_requirement_version(version):
    blocker = requirement_version_delete_blocker(version)
    if blocker:
        raise ValueError(blocker)
    requirement = db.session.get(TMRequirement, version.requirement_id)
    number = version.version
    db.session.delete(version)
    db.session.flush()
    replacement = newest_requirement_version(requirement)
    if requirement.current_version == number and replacement is not None:
        requirement.current_version = replacement.version
    return replacement


def step_signature(steps) -> list[tuple[str, str]]:
    ordered = sorted(steps, key=lambda row: getattr(row, "order", 0))
    return [((getattr(row, "action", "") or ""),
             (getattr(row, "expected", "") or "")) for row in ordered]


def case_content_signature(version) -> dict:
    return {
        "title": version.title or "",
        "summary": version.summary or "",
        "preconditions": version.preconditions or "",
        "postconditions": version.postconditions or "",
        "execution_type": getattr(version.execution_type, "value",
                                  version.execution_type),
        "importance": getattr(version.importance, "value", version.importance),
        "steps": step_signature(version.steps),
    }
