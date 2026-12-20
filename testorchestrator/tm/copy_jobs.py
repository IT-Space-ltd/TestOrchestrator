"""Durable background execution for D1 copy operations (CPY-23/53).

Copy jobs reuse the existing TestOrchestrator worker loop (INF-08).  A
confirmed wizard operation above the configured threshold is first stored as
a queued CopyRun with its selection/options payload; the worker atomically
claims it, rebuilds the dry-run plan and executes it in the normal atomic
copy transaction.  Cancellation is signalled through both the database row
and an instance-local marker file so a web request can still signal a worker
whose copy transaction already holds the SQLite write lock.
"""

from __future__ import annotations

import json
from pathlib import Path

from flask import current_app

from ..extensions import db
from ..logs import emit as emit_operational
from ..models import User
from .copy_engine import (CopyExecutionError, CopyValidationError,
                          build_spec_copy_plan, execute_spec_copy)
from .copy_models import TMCopyRun
from .models import TMPlan, TMProject, tm_setting, utcnow
from .permissions import can, can_view_project
from .plan_copy import build_plan_copy_plan, execute_plan_copy
from .requirement_copy import (build_requirement_copy_plan,
                               execute_requirement_copy)

COPY_CREATE_RIGHTS_LOST_MESSAGE = "copying user no longer has target create rights"


def copy_background_threshold() -> int:
    try:
        return max(1, int(tm_setting("copy.background_threshold", "200") or 200))
    except (TypeError, ValueError):
        return 200


def copy_operation_size(plan) -> int:
    if plan.get("object_count"):
        return int(plan["object_count"])
    total = 0
    for row in (plan.get("counts") or {}).values():
        total += int(row.get("total", 0) or 0)
    return max(1, total)


def copy_progress_total(plan) -> int:
    total = sum(int(row.get("total", 0) or 0)
                for row in (plan.get("counts") or {}).values())
    return total or copy_operation_size(plan)


def should_run_background(plan) -> bool:
    return copy_operation_size(plan) > copy_background_threshold()


def queue_copy_job(kind: str, plan, selection: dict,
                   *, commit: bool = True) -> TMCopyRun:
    """Persist a confirmed operation for the existing worker loop."""
    user = plan["user"]
    source_project = plan["source_project"]
    target_project = plan["target_project"]
    payload = {
        "kind": kind,
        "user_id": getattr(user, "id", None),
        "source_project_id": source_project.id,
        "target_project_id": target_project.id,
        "selection": selection,
        "options": plan["options"],
    }
    progress_total = copy_progress_total(plan)
    run = TMCopyRun(
        source_project_id=source_project.id,
        target_project_id=target_project.id,
        content_mode=(plan.get("content_mode") or kind),
        options_json=json.dumps(plan["options"], sort_keys=True),
        status="queued", counts_json=json.dumps(plan.get("counts") or {},
                                                sort_keys=True),
        created_by=user.username, created_by_id=getattr(user, "id", None),
        payload_json=json.dumps(payload, sort_keys=True),
        progress_total=progress_total, progress_done=0,
        progress_message="queued for the background worker")
    db.session.add(run)
    if commit:
        db.session.commit()
    return run


def _cancel_dir() -> Path:
    path = Path(current_app.instance_path) / "tm-copy-cancellation"
    path.mkdir(parents=True, exist_ok=True)
    return path


def cancellation_marker_path(run_id: str) -> Path:
    return _cancel_dir() / f"{run_id}.cancel"


def write_cancellation_marker(run_id: str) -> None:
    cancellation_marker_path(run_id).write_text("cancelled\n")


def clear_cancellation_marker(run_id: str) -> None:
    try:
        cancellation_marker_path(run_id).unlink()
    except OSError:
        pass


def cancellation_requested(run_id: str) -> bool:
    try:
        if cancellation_marker_path(run_id).is_file():
            return True
    except OSError:
        pass
    try:
        row = db.session.get(TMCopyRun, run_id)
        return bool(row is not None and row.cancel_requested)
    except Exception:
        return False


def _require_target_create_right(user, target, permission):
    if not can(user, target, permission):
        raise CopyValidationError(COPY_CREATE_RIGHTS_LOST_MESSAGE)


def _rebuild_specification_plan(user, source, target, selection, options):
    _require_target_create_right(user, target, "spec.edit")
    return build_spec_copy_plan(
        user, source, target, selection.get("suite_ids") or [],
        selection.get("case_ids") or [], options)


def _rebuild_requirements_plan(user, source, target, selection, options):
    _require_target_create_right(user, target, "requirements.manage")
    return build_requirement_copy_plan(
        user, source, target,
        selection.get("specification_ids") or [],
        selection.get("group_ids") or [],
        selection.get("requirement_ids") or [], options)


def _rebuild_test_plan_copy(user, source, target, selection, options):
    _require_target_create_right(user, target, "plans.edit")
    source_plan = db.session.get(TMPlan, selection.get("plan_id") or "")
    if source_plan is None or source_plan.project_id != source.id:
        raise CopyValidationError("source plan no longer exists")
    return build_plan_copy_plan(user, source, target, source_plan, options)


def _rebuild_plan(payload: dict):
    kind = payload.get("kind")
    user = db.session.get(User, payload.get("user_id") or 0)
    source = db.session.get(TMProject, payload.get("source_project_id") or "")
    target = db.session.get(TMProject, payload.get("target_project_id") or "")
    if user is None or source is None or target is None:
        raise CopyValidationError("copy user or project no longer exists")
    if not can_view_project(user, source):
        raise CopyValidationError("copying user no longer has source read access")
    selection = payload.get("selection") or {}
    options = payload.get("options") or {}
    if kind == "specification":
        return kind, _rebuild_specification_plan(
            user, source, target, selection, options)
    if kind == "requirements":
        return kind, _rebuild_requirements_plan(
            user, source, target, selection, options)
    if kind == "plan":
        return kind, _rebuild_test_plan_copy(
            user, source, target, selection, options)
    raise CopyValidationError("unknown copy job kind")


def _execute_rebuilt(kind: str, plan, run: TMCopyRun):
    checker = lambda: cancellation_requested(run.id)
    if kind == "specification":
        return execute_spec_copy(plan, existing_run=run,
                                 cancel_checker=checker)
    if kind == "requirements":
        return execute_requirement_copy(plan, existing_run=run,
                                        cancel_checker=checker)
    return execute_plan_copy(plan, existing_run=run,
                             cancel_checker=checker)


def process_copy_jobs(limit: int = 1) -> int:
    """Claim and process queued copy runs. Called by the existing worker."""
    processed = 0
    candidates = TMCopyRun.query.filter_by(status="queued").order_by(
        TMCopyRun.created_at).limit(limit).all()
    for candidate in candidates:
        claimed = db.session.query(TMCopyRun).filter(
            TMCopyRun.id == candidate.id,
            TMCopyRun.status == "queued").update({
                "status": "running",
                "started_at": utcnow(),
                "progress_message": "claimed by background worker",
            }, synchronize_session=False)
        db.session.commit()
        if not claimed:
            continue
        run = db.session.get(TMCopyRun, candidate.id)
        try:
            payload = run.payload()
            kind, plan = _rebuild_plan(payload)
            if plan.get("errors"):
                raise CopyValidationError("; ".join(plan["errors"]))
            run.progress_total = copy_progress_total(plan)
            run.progress_message = "running atomic copy"
            db.session.commit()
            _execute_rebuilt(kind, plan, run)
        except CopyExecutionError:
            # _execute_atomic_copy already recorded the terminal failure row.
            pass
        except Exception as exc:
            db.session.rollback()
            failed = db.session.get(TMCopyRun, candidate.id)
            if failed is not None:
                failed.status = "failed"
                failed.error = str(exc)[:4000]
                failed.progress_message = "failed before atomic execution"
                failed.finished_at = utcnow()
                db.session.commit()
            emit_operational(
                "tm.copy", f"background copy failed before execution: {exc}",
                severity="error", category="system",
                project_id=candidate.target_project_id)
        finally:
            clear_cancellation_marker(candidate.id)
        processed += 1
    return processed
