"""Automated result-intake service (main spec §8.6).

TO is the authority for automated results. This module projects terminal
TO ``TestResult`` rows into immutable-style TM execution records with
idempotent provenance, durable intake counts and explicit unmapped rows.
It deliberately performs no bulk definition replication (SYN-01/04).
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from ..branding import TO_DISPLAY_NAME
from ..execution import (Artifact, ArtifactStore, CaseStatus, DiscoveredItem,
                         Execution, ExecutionState, TestResult)
from ..extensions import db
from ..models import User
from ..modules import both_enabled
from .attachment_models import (AttachmentValidationError, TMAttachment,
                                delete_stored_file, store_upload)
from .exec_models import TMExecution, TMResultOrigin, TMResultStatus
from .intake_models import TMResultIntakeItem, TMResultIntakeRun
from .link_models import LINK_ACTIVE, TMObjectLink, TMProjectLink
from .models import (TMBuild, TMBuildState, TMPlan, TMPlanEntry, TMProject,
                     TMTestCase, new_id, utcnow)
from .signatures import (SignatureAuthenticationError, execution_content_hash,
                         object_has_signature, prepare_signature, sign_object,
                         signature_comment, signature_required)


class IntakeError(ValueError):
    """User/project configuration problem preventing result projection."""


TERMINAL_PROJECTABLE_STATES = {
    ExecutionState.COMPLETED, ExecutionState.FAILED, ExecutionState.CANCELED,
}
STATUS_VALUES = {status.value: status for status in TMResultStatus}


def _naive_utc(value):
    if value is None:
        return None
    if getattr(value, "tzinfo", None) is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _iso(value):
    if value is None:
        return ""
    if getattr(value, "tzinfo", None) is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _clean_token(value: str) -> str:
    return (value or "").strip().lower().replace("\\", "/")


def _token_variants(value: str) -> set[str]:
    base = _clean_token(value)
    if not base:
        return set()
    base = re.sub(r"^\./", "", base)
    noext = re.sub(r"\.(py|robot|feature|ts|tsx|js|jsx|java|tc)$", "", base)
    variants = {base, noext, base.replace("/", "."), noext.replace("/", ".")}
    return {item for item in variants if item}


def _result_tokens(result: TestResult) -> set[str]:
    out = set()
    for value in (result.case_ref, result.classname, result.case_name):
        out.update(_token_variants(value))
    return out


def _item_tokens(item: DiscoveredItem) -> set[str]:
    out = set()
    for value in (item.path, item.name, item.node_id):
        out.update(_token_variants(value))
    return out


def _token_match_score(result_tokens: set[str], item_tokens: set[str]) -> int:
    best = 0
    for token in result_tokens:
        for candidate in item_tokens:
            if token == candidate:
                best = max(best, len(candidate) + 1000)
            elif len(token) >= 5 and (
                    token.endswith("/" + candidate) or
                    token.endswith("." + candidate) or
                    candidate.endswith("/" + token) or
                    candidate.endswith("." + token)):
                best = max(best, len(candidate))
    return best


def _logical_result_token(_execution: Execution, result: TestResult) -> str:
    """Stable identity of one logical test result inside one TO execution.

    Attempt rows have different database ids, but LNK-45 defines them as
    newer authoritative data for the same result projection. The key
    therefore uses the source identity triple plus iteration, never the
    mutable per-attempt row id.
    """
    raw = "\0".join([
        result.case_ref or "", result.classname or "",
        result.case_name or "", str(result.iteration or 0)])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _automation_key(execution: Execution, result: TestResult,
                    every_attempt: bool) -> str:
    key = f"{execution.id}:{_logical_result_token(execution, result)}"
    if every_attempt:
        key = f"{key}:a{int(result.attempt or 0)}"
    return key[:96]


def _legacy_automation_key(execution: Execution, result: TestResult) -> str:
    # Interim phase-2 rows used the attempt row id. Looking them up once
    # lets republication upgrade them in place instead of duplicating them.
    return f"{execution.id}:{result.id}"


def _grouped_results(execution: Execution):
    groups = {}
    order = []
    for result in execution.results:
        key = (result.case_ref or "", result.classname or "",
               result.case_name or "", result.iteration or 0)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(result)
    out = []
    for key in order:
        rows = sorted(groups[key], key=lambda row: row.attempt or 0)
        out.append((rows[-1], rows))
    return out


def _selected_results(execution: Execution, project_every_attempt: bool):
    grouped = _grouped_results(execution)
    if not project_every_attempt:
        return grouped
    out = []
    for _final, rows in grouped:
        out.extend((row, rows) for row in rows)
    return out


def _all_case_inventory(project_id: str):
    return DiscoveredItem.query.filter_by(
        project_id=project_id, kind="case").all()


def _discovered_for_result(execution: Execution, result: TestResult,
                           candidates: list[DiscoveredItem]):
    """Best-effort identity resolution for a result row.

    A direct case-target run is authoritative. Otherwise result identity is
    compared only with inventory identity fields (path/name/node id); no
    guessed link is written — failure becomes an explicit unmapped row.
    """
    if execution.source_item_id:
        direct = db.session.get(DiscoveredItem, execution.source_item_id)
        if direct is not None and direct.kind == "case" and \
                direct.project_id == execution.project_id:
            return direct
    result_tokens = _result_tokens(result)
    best = None
    best_score = 0
    for item in candidates:
        score = _token_match_score(result_tokens, _item_tokens(item))
        if score > best_score:
            best = item
            best_score = score
    return best


def _active_case_links(project_link: TMProjectLink):
    rows = TMObjectLink.query.filter_by(
        project_link_id=project_link.id, kind="case",
        state=LINK_ACTIVE).all()
    by_item = {}
    by_case = {}
    for row in rows:
        item = db.session.get(DiscoveredItem, row.to_object_id)
        case = db.session.get(TMTestCase, row.tm_object_id)
        if item is None or case is None:
            continue
        by_item.setdefault(item.id, []).append(case)
        by_case.setdefault(case.id, []).append(item)
    return by_item, by_case


def _map_status(result: TestResult, settings: dict):
    value = getattr(result.status, "value", str(result.status or ""))
    if value == CaseStatus.PASSED.value:
        return TMResultStatus.PASSED
    if value == CaseStatus.FAILED.value:
        return TMResultStatus.FAILED
    if value == CaseStatus.SKIPPED.value:
        return TMResultStatus.SKIPPED
    if value == CaseStatus.ERROR.value:
        return (TMResultStatus.FAILED
                if settings.get("error_status") == "failed"
                else TMResultStatus.BLOCKED)
    if value in {"cancelled", "canceled", "timeout"}:
        return TMResultStatus.BLOCKED
    return None  # unknown -> no record (LNK-42)


def _attempt_payload(rows: list[TestResult]) -> list[dict]:
    return [{"attempt": row.attempt,
             "status": getattr(row.status, "value", str(row.status or "")),
             "duration_s": row.duration_s,
             "message": row.message[:500]} for row in rows]


def _automation_payload(execution: Execution, result: TestResult,
                        attempts: list[TestResult], item) -> dict:
    runtime = execution.runtime.name if execution.runtime else ""
    target = execution.runner.name if execution.runner else ""
    return {
        "to_execution_id": execution.id,
        "to_result_id": result.id,
        "logical_result_key": _logical_result_token(execution, result),
        "attempt": result.attempt,
        "started_at": _iso(execution.started_at),
        "finished_at": _iso(execution.finished_at),
        "duration_s": result.duration_s,
        "runtime": runtime,
        "target": target,
        "case_ref": result.case_ref,
        "case_name": result.case_name,
        "classname": result.classname,
        "discovered_item_id": item.id if item else "",
        "discovered_path": item.path if item else "",
        "execution_url": f"/executions/{execution.id}",
        "report_url": f"/executions/{execution.id}/report",
        "artifacts_url": f"/executions/{execution.id}/artifacts.zip",
        "deep_link": f"/executions/{execution.id}",
        "attempts": _attempt_payload(attempts),
    }


def _notes_for(execution: Execution, result: TestResult, status) -> str:
    message = (result.message or "").strip()
    prefix = (f"Automated result projected from Arktos Firn execution "
              f"{execution.id}; attempt {result.attempt}; "
              f"source status {getattr(result.status, 'value', result.status)}; "
              f"effective TM status {status.value}. "
              f"Open /executions/{execution.id} for the authoritative result, "
              f"report and artifact links.")
    return f"{prefix}\n\n{message}" if message else prefix


def _entries_by_case(plan: TMPlan) -> dict[str, TMPlanEntry]:
    # Query rather than relying on the possibly stale ``plan.entries``
    # relationship collection: remediation can append a case immediately
    # before re-running projection in the same session.
    rows = TMPlanEntry.query.filter_by(plan_id=plan.id, detached=False).all()
    return {entry.case_id: entry for entry in rows}


def validate_projection_target(project_link: TMProjectLink,
                               execution: Execution, plan: TMPlan,
                               build: TMBuild) -> None:
    if project_link.state != LINK_ACTIVE:
        raise IntakeError("Result intake requires an active project link.")
    if not both_enabled():
        raise IntakeError("Result intake is unavailable while either module is off.")
    settings = project_link.settings()
    if not settings.get("link_executions", True):
        raise IntakeError("Execution links are disabled in the project link settings.")
    if execution.project_id != project_link.to_project_id:
        raise IntakeError("The selected execution is outside the linked project pair.")
    if execution.finished_at is None or execution.state not in TERMINAL_PROJECTABLE_STATES:
        raise IntakeError("Only finished terminal Arktos Firn executions can be projected.")
    if plan.project_id != project_link.tm_project_id:
        raise IntakeError("The selected Arktos Drumlin plan is outside the linked project pair.")
    if build.plan_id != plan.id:
        raise IntakeError("The selected build does not belong to the selected plan.")
    if build.state != TMBuildState.OPEN:
        raise IntakeError("Closed builds are locked and cannot receive automated results.")
    if not build.active:
        raise IntakeError("Inactive builds cannot receive new automated results.")


def _item_for(project_link, execution: Execution, result: TestResult,
              case_id: str):
    return TMResultIntakeItem.query.filter_by(
        project_link_id=project_link.id, to_execution_id=execution.id,
        to_result_id=result.id, tm_case_id=case_id).first()


def _item_for_projection(project_link, execution: Execution,
                         result: TestResult, case_id: str,
                         *, every_attempt: bool):
    """Find the durable projection row for a result.

    Final-attempt mode collapses retries onto one logical result row so a
    late final attempt updates rather than duplicates. Every-attempt mode
    intentionally keeps separate rows for separate attempt result ids.
    """
    exact = _item_for(project_link, execution, result, case_id)
    if exact is not None or every_attempt:
        return exact
    token = _logical_result_token(execution, result)
    rows = TMResultIntakeItem.query.filter_by(
        project_link_id=project_link.id, to_execution_id=execution.id,
        tm_case_id=case_id).all()
    for row in rows:
        if row.payload().get("logical_result_key") == token:
            return row
    return None


def _write_item(run, execution: Execution, result: TestResult, item,
                case_id: str, tm_execution_id: str, action: str,
                message: str, payload: dict, *, every_attempt: bool = False):
    row = _item_for_projection(run.project_link, execution, result, case_id,
                               every_attempt=every_attempt)
    if row is None and case_id:
        # Consume a previous unmapped projection row for this result when
        # the user remediated it through link/create. This keeps the result
        # link singleton without leaving a stale unmapped row behind.
        unmapped = _item_for_projection(
            run.project_link, execution, result, "",
            every_attempt=every_attempt)
        if unmapped is not None:
            row = unmapped
            row.tm_case_id = case_id
    if row is None:
        row = TMResultIntakeItem(
            id=new_id(), project_link_id=run.project_link_id,
            to_execution_id=execution.id, to_result_id=result.id,
            tm_case_id=case_id)
        db.session.add(row)
    row.run_id = run.id
    row.to_result_id = result.id  # late final attempts replace earlier ids
    row.discovered_item_id = item.id if item else ""
    row.tm_execution_id = tm_execution_id or ""
    row.action = action
    row.message = message[:512]
    row.payload_json = json.dumps(payload, sort_keys=True)
    row.updated_at = utcnow()
    return row


def _execution_rows_for_key(case_id: str, build_id: str, key: str,
                            legacy_key: str = ""):
    rows = TMExecution.query.filter_by(
        case_id=case_id, build_id=build_id, automation_key=key).order_by(
        TMExecution.sequence, TMExecution.recorded_at, TMExecution.id).all()
    if not rows and legacy_key:
        rows = TMExecution.query.filter_by(
            case_id=case_id, build_id=build_id,
            automation_key=legacy_key).order_by(
            TMExecution.sequence, TMExecution.recorded_at, TMExecution.id).all()
    return rows


KEY_ARTIFACT_KINDS = {"log", "screenshot", "video", "har"}


def _copy_artifact_filename(artifact: Artifact) -> str:
    base = Path(artifact.rel_path or "").name or f"artifact-{artifact.id}"
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base)[:190] or "artifact"
    return f"to-{artifact.id}-{base}"[:255]


def _open_artifact_stream(execution: Execution, artifact: Artifact):
    """Open the authoritative bytes for one artifact without copying its
    path semantics into TM. Durable local/mounted stores are read through
    their backend; object stores expose a stream; staged files stay
    contained below the execution report directory.
    """
    if artifact.storage_state == "stored" and artifact.store_id and \
            artifact.storage_ref:
        store = db.session.get(ArtifactStore, artifact.store_id)
        if store is not None:
            from ..storage import backend_for
            backend = backend_for(store)
            try:
                path = backend.path(artifact.storage_ref)
            except AttributeError:
                return backend.open(artifact.storage_ref)
            return open(path, "rb")
    root = Path(execution.report_dir or "").resolve()
    target = (root / (artifact.rel_path or "")).resolve()
    if target != root and root not in target.parents:
        raise AttachmentValidationError("artifact path escapes the execution report directory")
    if not target.is_file():
        raise AttachmentValidationError("artifact bytes are no longer available")
    return open(target, "rb")


def _copy_key_artifacts(plan, tm_execution, execution: Execution,
                        result: TestResult, actor: str):
    """Copy result-mapped key evidence into TM attachment storage (LNK-43).

    Only artifacts already mapped by Test Orchestrator to this logical
    result/attempt are copied; run-level unmapped evidence remains linked
    rather than being duplicated onto every projected case. Filenames carry
    the immutable TO artifact id, making republication naturally
    idempotent. Copy failures are metadata in the projection, never a
    reason to suppress the authoritative result itself.
    """
    artifacts = Artifact.query.filter(
        Artifact.execution_id == execution.id,
        Artifact.result_id == result.id,
        Artifact.kind.in_(tuple(sorted(KEY_ARTIFACT_KINDS)))).order_by(
        Artifact.rel_path).all()
    copied = []
    failures = []
    for artifact in artifacts:
        filename = _copy_artifact_filename(artifact)
        existing = TMAttachment.query.filter_by(
            project_id=plan.project_id, object_type="execution",
            object_id=tm_execution.id, filename=filename).first()
        if existing is not None:
            copied.append({
                "artifact_id": artifact.id, "attachment_id": existing.id,
                "filename": existing.filename,
                "content_type": existing.content_type,
                "size": existing.size_bytes,
                "sha256": existing.checksum_sha256})
            continue
        row = TMAttachment(
            id=new_id(), project_id=plan.project_id, object_type="execution",
            object_id=tm_execution.id, filename=filename,
            content_type="application/octet-stream", size_bytes=0,
            checksum_sha256="", storage_path="",
            description=(
                f"Copied key artifact from Arktos Firn execution "
                f"{execution.id}, result {result.id}, artifact {artifact.id}."
            ), uploaded_by=actor or TO_DISPLAY_NAME, uploaded_by_id=None)
        stream = None
        try:
            stream = _open_artifact_stream(execution, artifact)
            content_type, size, checksum, relative, destination = store_upload(
                stream, filename, plan.project_id, row.id)
            if artifact.sha256 and checksum != artifact.sha256:
                row.storage_path = relative
                row.storage_destination = destination
                delete_stored_file(row)
                raise AttachmentValidationError(
                    "artifact checksum mismatch; copy refused")
            row.content_type = content_type
            row.size_bytes = size
            row.checksum_sha256 = checksum
            row.storage_path = relative
            row.storage_destination = destination
            db.session.add(row)
            db.session.flush()
            copied.append({
                "artifact_id": artifact.id, "attachment_id": row.id,
                "filename": row.filename, "content_type": content_type,
                "size": size, "sha256": checksum})
        except Exception as exc:  # evidence copy must not suppress the result
            failures.append({"artifact_id": artifact.id,
                             "rel_path": artifact.rel_path,
                             "error": str(exc)[:300]})
        finally:
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
    return copied, failures


def _projection_targets(plan: TMPlan) -> list[str | None]:
    return [platform.id for platform in plan.platforms] or [None]


def _new_projection_execution(plan, build, entry, case, platform_id,
                              status, executor, executed_at, duration,
                              notes, key, payload_json):
    row = TMExecution(
        id=new_id(), plan_id=plan.id, case_id=case.id,
        build_id=build.id, platform_id=platform_id,
        case_version_id=entry.pinned_version_id,
        status=status, origin=TMResultOrigin.AUTOMATED,
        executor=executor, executed_at=executed_at,
        duration_seconds=duration, notes=notes,
        automation_key=key, automation_json=payload_json)
    db.session.add(row)
    db.session.flush()
    return row


def _projection_row_changed(row, entry, status, executor, executed_at,
                            duration, notes, key, payload_json) -> bool:
    return (row.status != status or row.executor != executor or
            row.executed_at != executed_at or
            row.duration_seconds != duration or row.notes != notes or
            row.automation_json != payload_json or
            row.case_version_id != entry.pinned_version_id or
            row.automation_key != key)


def _update_projection_row(row, entry, status, executor, executed_at,
                           duration, notes, key, payload_json):
    row.automation_key = key
    row.status = status
    row.executor = executor
    row.executed_at = executed_at
    row.duration_seconds = duration
    row.notes = notes
    row.case_version_id = entry.pinned_version_id
    row.automation_json = payload_json


def _correction_projection_row(plan, build, entry, case, platform_id,
                               previous, status, executor, executed_at,
                               duration, notes, key, payload_json):
    """Append the authoritative successor for a changed signed projection."""
    row = _new_projection_execution(
        plan, build, entry, case, platform_id, status, executor,
        executed_at, duration, notes, key, payload_json)
    row.corrections = int(previous.corrections or 0) + 1
    return row


def _upsert_projection_rows(plan, build, entry, case, existing, status,
                            executor, executed_at, duration, notes, key,
                            payload_json):
    # Republication may already have produced correction successors with the
    # same stable automation key. Iterating in ascending sequence and letting
    # later rows overwrite the platform slot selects the current successor.
    by_platform = {}
    for existing_row in existing:
        by_platform[existing_row.platform_id] = existing_row
    ids = []
    touched_rows = []
    created_rows = []
    mutated_rows = []
    changed = False
    created = False
    for platform_id in _projection_targets(plan):
        row = by_platform.get(platform_id)
        if row is None:
            row = _new_projection_execution(
                plan, build, entry, case, platform_id, status, executor,
                executed_at, duration, notes, key, payload_json)
            created = True
            created_rows.append(row)
            mutated_rows.append(row)
        elif _projection_row_changed(
                row, entry, status, executor, executed_at, duration,
                notes, key, payload_json):
            if object_has_signature("execution", row.id):
                row = _correction_projection_row(
                    plan, build, entry, case, platform_id, row, status,
                    executor, executed_at, duration, notes, key, payload_json)
                created_rows.append(row)
            else:
                _update_projection_row(
                    row, entry, status, executor, executed_at, duration,
                    notes, key, payload_json)
            changed = True
            mutated_rows.append(row)
        ids.append(row.id)
        touched_rows.append(row)
    return ids, touched_rows, created, changed, created_rows, mutated_rows


def _copy_projection_artifacts(plan, touched_rows, execution, result,
                               executor, payload, created, changed):
    # Every platform-specific TM execution is an independent immutable
    # result record, so evidence attachment ids are stored per row.
    # In the common no-platform/one-platform case the flat fields are
    # retained for simple inspection; multi-platform rows additionally
    # expose the row-keyed mapping in the durable intake item payload.
    row_payloads = {}
    for tm_row in touched_rows:
        copied_rows, failed_rows = _copy_key_artifacts(
            plan, tm_row, execution, result, executor)
        row_payload = dict(payload)
        row_payload["copied_artifacts"] = copied_rows
        row_payload["artifact_copy_failures"] = failed_rows
        row_payloads[tm_row.id] = row_payload
        row_payload_json = json.dumps(row_payload, sort_keys=True)
        if tm_row.automation_json != row_payload_json and \
                not object_has_signature("execution", tm_row.id):
            tm_row.automation_json = row_payload_json
            changed = changed or not created
    if len(row_payloads) == 1:
        payload.update(next(iter(row_payloads.values())))
    else:
        payload["platform_artifact_copies"] = row_payloads
    return payload, changed


SIGNED_PROJECTION_CORRECTION_REASON = (
    "authoritative automated source data changed; the signed original "
    "execution remains immutable")


def _audit_signed_projection_correction(project_id, row, signature_auth):
    from ..audit_foundation import write_audit_record
    write_audit_record(
        signature_auth.user.username, "tm.execution.corrected",
        f"execution #{row.sequence}: signed automated projection superseded "
        "because authoritative source data changed",
        actor_user=signature_auth.user, object_type="execution_result",
        object_id=row.id, project_id=project_id,
        reason=SIGNED_PROJECTION_CORRECTION_REASON,
        changes={"corrections": {"old": max(0, int(row.corrections or 0) - 1),
                                 "new": int(row.corrections or 0)}},
        enforce_reason=True)


def _sign_projection_executions(project_id, rows, signature_auth,
                                created_rows=None):
    if signature_auth is None:
        return
    correction_ids = {row.id for row in (created_rows or [])
                      if int(row.corrections or 0) > 0}
    for row in rows:
        db.session.flush()
        if row.id in correction_ids:
            _audit_signed_projection_correction(project_id, row, signature_auth)
        sign_object(
            signature_auth.user, signature_auth, action="result_recording",
            object_type="execution", object_id=row.id,
            object_version=row.sequence,
            object_identifier=f"execution #{row.sequence}",
            content_hash=execution_content_hash(row), project_id=project_id,
            comment=signature_comment(),
            content_reference=f"tm.execution/{row.id}")


def _create_or_update_tm_executions(plan, build, entry, case, execution,
                                    result, attempts, item, status,
                                    executor: str, *, every_attempt: bool,
                                    copy_key_artifacts: bool,
                                    signature_auth=None):
    key = _automation_key(execution, result, every_attempt)
    payload = _automation_payload(execution, result, attempts, item)
    payload_json = json.dumps(payload, sort_keys=True)
    notes = _notes_for(execution, result, status)
    executed_at = _naive_utc(execution.finished_at) or datetime.now(timezone.utc).replace(tzinfo=None)
    duration = int(round(result.duration_s or 0))
    existing = _execution_rows_for_key(
        case.id, build.id, key, _legacy_automation_key(execution, result))
    ids, touched_rows, created, changed, created_rows, mutated_rows = \
        _upsert_projection_rows(
            plan, build, entry, case, existing, status, executor, executed_at,
            duration, notes, key, payload_json)
    if copy_key_artifacts:
        payload, changed = _copy_projection_artifacts(
            plan, touched_rows, execution, result, executor, payload,
            created, changed)
    _sign_projection_executions(plan.project_id, mutated_rows, signature_auth,
                                created_rows=created_rows)
    payload["tm_execution_ids"] = ids
    return ids, created, changed, payload, created_rows


def preview_execution(project_link: TMProjectLink,
                      execution: Execution) -> list[dict]:
    """Manual-publish preview: final effective rows plus explicit mapping."""
    settings = project_link.settings()
    linked_by_item, _linked_by_case = _active_case_links(project_link)
    inventory = _all_case_inventory(execution.project_id)
    rows = []
    for result, attempts in _selected_results(
            execution, bool(settings.get("project_every_attempt"))):
        item = _discovered_for_result(execution, result, inventory)
        cases = list(linked_by_item.get(item.id, [])) if item else []
        status = _map_status(result, settings)
        rows.append({
            "result": result, "item": item, "cases": cases,
            "status": status, "attempts": attempts,
            "mapped": bool(cases), "projected": bool(cases and status),
        })
    return rows


def _write_intake_skip(run, execution, result, item, case_id,
                       execution_id, message, payload, every_attempt):
    run.skipped_count += 1
    _write_item(run, execution, result, item, case_id, execution_id,
                "skipped", message, payload, every_attempt=every_attempt)


def _different_build_projection(run, execution, result, item, case,
                                existing, payload, every_attempt) -> bool:
    if existing is None or not existing.tm_execution_id:
        return False
    existing_execution = db.session.get(
        TMExecution, existing.tm_execution_id)
    if existing_execution is None or existing_execution.build_id == run.tm_build_id:
        return False
    _write_intake_skip(
        run, execution, result, item, case.id, existing.tm_execution_id,
        "already projected into a different build; idempotence prevents duplicates",
        payload, every_attempt)
    return True


def _projection_action(created, changed):
    if created:
        return "projected", "projected automated result"
    if changed:
        return "updated", "projection updated from authoritative TO data"
    return "skipped", "projection already current"


def _record_projection_count(run, created, changed):
    if created:
        run.projected_count += 1
    elif changed:
        run.updated_count += 1
    else:
        run.skipped_count += 1


def _project_case_result(run, execution, result, attempts, item, case,
                         status, payload, ctx):
    case_payload = dict(payload)
    case_payload["tm_case_identifier"] = case.identifier
    existing = _item_for_projection(
        ctx["project_link"], execution, result, case.id,
        every_attempt=ctx["every_attempt"])
    if _different_build_projection(
            run, execution, result, item, case, existing,
            case_payload, ctx["every_attempt"]):
        return
    entry = ctx["entries"].get(case.id)
    if entry is None:
        _write_intake_skip(
            run, execution, result, item, case.id, "",
            "linked case is not in the selected plan",
            case_payload, ctx["every_attempt"])
        return
    ids, created, changed, case_payload, created_rows = \
        _create_or_update_tm_executions(
            ctx["plan"], ctx["build"], entry, case, execution, result,
            attempts, item, status, ctx["executor"],
            every_attempt=ctx["every_attempt"],
            copy_key_artifacts=bool(ctx["settings"].get("copy_key_artifacts")),
            signature_auth=ctx.get("signature_auth"))
    ctx["created_executions"].extend(created_rows)
    action, message = _projection_action(created, changed)
    _record_projection_count(run, created, changed)
    _write_item(run, execution, result, item, case.id,
                ids[0] if ids else "", action, message, case_payload,
                every_attempt=ctx["every_attempt"])


def _project_one_result(run, execution, result, attempts, state, ctx):
    item = _discovered_for_result(execution, result, ctx["inventory"])
    payload = _automation_payload(execution, result, attempts, item)
    state["item"] = item
    state["payload"] = payload
    status = _map_status(result, ctx["settings"])
    if status is None:
        _write_intake_skip(
            run, execution, result, item, "", "",
            "unknown result status maps to no TM record", payload,
            ctx["every_attempt"])
        return
    cases = list(ctx["linked_by_item"].get(item.id, [])) if item else []
    if not cases:
        run.unmapped_count += 1
        _write_item(run, execution, result, item, "", "", "unmapped",
                    "no active Arktos Drumlin case automation link", payload,
                    every_attempt=ctx["every_attempt"])
        return
    for case in cases:
        _project_case_result(
            run, execution, result, attempts, item, case, status,
            payload, ctx)


def _projection_signature_auth(plan, actor, mode):
    """Authenticate interactive publication when result signatures are required.

    Automatic intake has no person who can freshly re-authenticate, so a
    signature-required project fails closed instead of silently accepting
    unsigned automated evidence. Manual publication uses the normal signing
    ceremony immediately before the intake transaction mutates anything.
    """
    project = db.session.get(TMProject, plan.project_id)
    if not signature_required(project, "result_recording"):
        return None
    if mode != "manual":
        raise IntakeError(
            "This project requires an electronic signature for test result "
            "recording; automatic result intake is refused because it cannot "
            "perform a fresh user signing ceremony. Publish the result "
            "interactively or disable the project signature requirement.")
    user = User.query.filter_by(username=actor).first()
    if user is None:
        raise IntakeError(
            "This project requires an electronic signature for test result "
            "recording, but the publishing user could not be resolved.")
    try:
        return prepare_signature(
            user, project, "result_recording",
            object_type="test_plan", object_id=plan.id)
    except SignatureAuthenticationError as exc:
        raise IntakeError(str(exc)) from exc


def project_to_execution(project_link: TMProjectLink, execution: Execution,
                         plan: TMPlan, build: TMBuild, *, actor: str,
                         mode: str = "manual") -> TMResultIntakeRun:
    """Project one terminal TO execution idempotently (LNK-40/44/45/49).

    The caller owns the transaction boundary. Validation errors are raised
    before any row is written; per-result failures become error items and do
    not block the rest of the intake (LNK-46/49).
    """
    validate_projection_target(project_link, execution, plan, build)
    signature_auth = _projection_signature_auth(plan, actor, mode)
    settings = project_link.settings()
    run = TMResultIntakeRun(
        id=new_id(), project_link_id=project_link.id,
        to_execution_id=execution.id, tm_plan_id=plan.id,
        tm_build_id=build.id, mode=mode, status="running",
        actor=actor or "system", started_at=utcnow())
    db.session.add(run)
    db.session.flush()

    entries = _entries_by_case(plan)
    linked_by_item, _linked_by_case = _active_case_links(project_link)
    inventory = _all_case_inventory(execution.project_id)
    executor = (actor or TO_DISPLAY_NAME) \
        if settings.get("user_mapping") == "triggering_user" else TO_DISPLAY_NAME

    every_attempt = bool(settings.get("project_every_attempt"))
    selected = _selected_results(execution, every_attempt)
    ctx = {
        "project_link": project_link, "entries": entries, "plan": plan,
        "build": build, "inventory": inventory,
        "linked_by_item": linked_by_item, "executor": executor,
        "settings": settings, "every_attempt": every_attempt,
        "created_executions": [], "signature_auth": signature_auth,
    }
    for result, attempts in selected:
        state = {"item": None, "payload": {}}
        try:
            _project_one_result(run, execution, result, attempts, state, ctx)
        except Exception as exc:  # one bad row never blocks intake (LNK-46)
            # Expected item-level failures happen before database writes.
            # The outer transaction remains owned by the caller; recording
            # the error item is preferable to discarding already projected
            # rows from unrelated tests.
            run.error_count += 1
            _write_item(run, execution, result, state["item"], "", "", "error",
                        str(exc)[:512], state["payload"], every_attempt=every_attempt)
    run.status = "completed"
    run.finished_at = utcnow()
    db.session.flush()
    run._extension_created_executions = list(ctx["created_executions"])
    return run


def notify_created_intake_results(run, actor_username=None):
    """Fire PLG after-result observers for newly projected rows.

    Callers invoke this only after their owning transaction has committed, so
    observers never see rolled-back intake content.
    """
    from .extension_svc import notify_after_result
    for execution in getattr(run, "_extension_created_executions", []):
        notify_after_result(execution, actor_username=actor_username)


def failed_intake_run(project_link: TMProjectLink, execution: Execution,
                      plan, build, *, actor: str, mode: str,
                      error: str) -> TMResultIntakeRun:
    run = TMResultIntakeRun(
        id=new_id(), project_link_id=project_link.id,
        to_execution_id=execution.id,
        tm_plan_id=plan.id if plan else None,
        tm_build_id=build.id if build else None,
        mode=mode, status="failed", actor=actor or "system",
        error_count=1, error=error[:4000], finished_at=utcnow())
    db.session.add(run)
    db.session.flush()
    return run


def automatic_target_for(project_link: TMProjectLink, execution: Execution):
    """Resolve the automatic release-linked build target, when configured."""
    if not execution.release_id:
        return None, None
    links = TMObjectLink.query.filter_by(
        project_link_id=project_link.id, kind="release",
        to_object_type="release", to_object_id=execution.release_id,
        state=LINK_ACTIVE).order_by(TMObjectLink.created_at).all()
    candidates = []
    for link in links:
        build = db.session.get(TMBuild, link.tm_object_id)
        if build is None:
            continue
        plan = db.session.get(TMPlan, build.plan_id)
        if plan is not None and plan.project_id == project_link.tm_project_id:
            candidates.append((plan, build))
    # A release may map several builds. Automatic intake must prefer a
    # build that can actually receive results; otherwise one closed/stale
    # link would permanently mask a valid later link. If no writable build
    # exists, return the first candidate so validation records an honest
    # failed intake instead of silently dropping the terminal event.
    for plan, build in candidates:
        if build.state == TMBuildState.OPEN and build.active:
            return plan, build
    return candidates[0] if candidates else (None, None)


def automatic_run_exists(project_link: TMProjectLink, execution: Execution) -> bool:
    return TMResultIntakeRun.query.filter_by(
        project_link_id=project_link.id, to_execution_id=execution.id,
        mode="automatic").first() is not None


def _automatic_execution_rows(link, limit):
    return Execution.query.filter(
        Execution.project_id == link.to_project_id,
        Execution.finished_at.isnot(None),
        Execution.state.in_(tuple(TERMINAL_PROJECTABLE_STATES)),
        Execution.role != "parent").order_by(
        Execution.finished_at.desc()).limit(max(10, limit * 4)).all()


def _automatic_candidates_for_link(link, limit, out):
    settings = link.settings()
    if not settings.get("link_executions", True) or \
            settings.get("execution_mode") != "automatic":
        return False
    for execution in _automatic_execution_rows(link, limit):
        if automatic_run_exists(link, execution):
            continue
        plan, build = automatic_target_for(link, execution)
        if plan is None or build is None:
            continue  # not in a linked release/plan scope (LNK-41)
        out.append((link, execution, plan, build))
        if len(out) >= limit:
            return True
    return False


def automatic_candidates(limit: int = 10):
    """Yield ``(link, execution, plan, build)`` automatic projections due."""
    if not both_enabled():
        return []
    out = []
    links = TMProjectLink.query.filter_by(state=LINK_ACTIVE).order_by(
        TMProjectLink.created_at).all()
    for link in links:
        if _automatic_candidates_for_link(link, limit, out):
            return out
    return out


def process_automatic_result_intake(limit: int = 5) -> int:
    """Worker-tick slice for LNK-41 automatic mode.

    The sweep is event-equivalent and idempotent: each terminal execution is
    projected at most once automatically; manual republication remains the
    explicit repair path for later link remediation.
    """
    processed = 0
    for link, execution, plan, build in automatic_candidates(limit):
        run = None
        try:
            run = project_to_execution(link, execution, plan, build,
                                       actor=TO_DISPLAY_NAME, mode="automatic")
        except IntakeError as exc:
            failed_intake_run(link, execution, plan, build,
                              actor=TO_DISPLAY_NAME, mode="automatic",
                              error=str(exc))
        db.session.commit()
        if run is not None:
            notify_created_intake_results(run, actor_username=TO_DISPLAY_NAME)
        processed += 1
    return processed
