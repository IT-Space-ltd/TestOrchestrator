"""Delta2 VER core predicates and version-number/deletion semantics."""

from sqlalchemy import func

from ..extensions import db
from .exec_models import TMExecution
from .models import (TMCaseVersionKeyword, TMPlanEntry, TMReqCaseLink,
                     TMRequirement, TMRequirementStatus, TMRequirementVersion,
                     TMReviewComment, TMStep, TMTestCase, TMTestCaseVersion,
                     TMMainStatus)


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
        return "missing version"
    if case_version_has_results(version):
        return "execution results"
    if case_version_in_baseline(version):
        return "a baseline"
    if _version_signature_exists("case", version.case_id, version.version):
        return "an electronic signature"
    if TMPlanEntry.query.filter_by(pinned_version_id=version.id).count():
        return "a plan entry reference"
    case = db.session.get(TMTestCase, version.case_id)
    versions = TMTestCaseVersion.query.filter_by(case_id=version.case_id).all()
    if len(versions) <= 1:
        return "the case's only version"
    newest = max(row.version for row in versions)
    if version.version != newest:
        return "not the newest version"
    if case is None:
        return "missing test case"
    return ""


def requirement_version_delete_blocker(version) -> str:
    if version is None:
        return "missing version"
    from .ers_models import TMRequirementSourceItem
    if TMRequirementSourceItem.query.filter_by(
            requirement_id=version.requirement_id).first() is not None:
        return "the external requirement source is the master"
    if requirement_version_locked(version):
        return "coverage links or a baseline"
    if _version_signature_exists(
            "requirement", version.requirement_id, version.version):
        return "an electronic signature"
    requirement = db.session.get(TMRequirement, version.requirement_id)
    versions = TMRequirementVersion.query.filter_by(
        requirement_id=version.requirement_id).all()
    if len(versions) <= 1:
        return "the requirement's only version"
    newest = max(row.version for row in versions)
    if version.version != newest:
        return "not the newest version"
    if requirement is None:
        return "missing requirement"
    return ""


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
