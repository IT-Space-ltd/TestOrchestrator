"""Attachment routes and object integration helpers (spec §7.12)."""

import re
from datetime import datetime, timezone

from flask import (abort, flash, redirect, render_template, request,
                   send_file, url_for)
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .attachment_models import (EVIDENCE_OBJECT_TYPES, OBJECT_TYPES,
                                AttachmentValidationError, TMAttachment,
                                allowed_type_patterns, delete_stored_file,
                                evidence_retention_days, expired_evidence,
                                max_attachment_bytes, new_id, open_stored_file,
                                prune_expired_evidence, store_upload)
from .storage_jobs import queue_storage_deletion
from .storage_svc import (PURPOSE_ATTACHMENT, TMStorageError,
                          TMStorageObjectMissing, configured_destination,
                          record_storage_failure)
from .exec_models import TMExecution, TMExecutionStep
from .models import (TMBuild, TMBuildState, TMPlan, TMPlanEntry,
                     TMRequirement, TMRequirementSpecification, TMStep,
                     TMSuite, TMTestCase, TMTestCaseVersion, plan_visible_to,
                     role_in_plan, tm_set_setting, tm_setting)
from .permissions import MATRIX, can, role_in_project
from .routes import _get_project_or_404

SPEC_EDIT_PERMISSION = "spec.edit"
ATTACHMENT_MANAGER_ENDPOINT = "tm.attachment_manager"

OBJECT_CAPABILITIES = {
    "suite": SPEC_EDIT_PERMISSION,
    "case": SPEC_EDIT_PERMISSION,
    "step": SPEC_EDIT_PERMISSION,
    "requirement": "requirements.manage",
    "requirement_specification": "requirements.manage",
    "plan": "plans.edit",
    "build": "plans.edit",
    "execution": "execute",
    "execution_step": "execute",
}
OBJECT_LABELS = {
    "suite": "test suite",
    "case": "test case",
    "step": "test case step",
    "requirement": "requirement",
    "requirement_specification": "requirement specification",
    "plan": "test plan",
    "build": "build",
    "execution": "execution",
    "execution_step": "execution step",
}


def _resolve_suite_attachment(project, object_id):
    obj = db.session.get(TMSuite, object_id)
    if obj is not None and obj.project_id == project.id:
        return obj, f"Suite {obj.name}"
    return None, "test suite"


def _resolve_case_attachment(project, object_id):
    obj = db.session.get(TMTestCase, object_id)
    if obj is not None and obj.project_id == project.id:
        version = obj.version_row()
        title = version.title if version else ""
        return obj, f"{obj.identifier} {title}".strip()
    return None, "test case"


def _resolve_step_attachment(project, object_id):
    obj = db.session.get(TMStep, object_id)
    version = db.session.get(TMTestCaseVersion, obj.version_id) \
        if obj is not None else None
    case = db.session.get(TMTestCase, version.case_id) \
        if version is not None else None
    if case is not None and case.project_id == project.id:
        return obj, f"{case.identifier} step {obj.order + 1}"
    return None, "test case step"


def _resolve_requirement_attachment(project, object_id):
    obj = db.session.get(TMRequirement, object_id)
    if obj is not None and obj.project_id == project.id:
        return obj, f"Requirement {obj.identifier}"
    return None, "requirement"


def _resolve_requirement_specification_attachment(project, object_id):
    obj = db.session.get(TMRequirementSpecification, object_id)
    if obj is not None and obj.project_id == project.id:
        return obj, f"Requirement specification {obj.title}"
    return None, "requirement specification"


def _resolve_plan_attachment(project, object_id):
    obj = db.session.get(TMPlan, object_id)
    if obj is not None and obj.project_id == project.id:
        return obj, f"Plan {obj.identifier} — {obj.name}"
    return None, "test plan"


def _resolve_build_attachment(project, object_id):
    obj = db.session.get(TMBuild, object_id)
    plan = db.session.get(TMPlan, obj.plan_id) if obj is not None else None
    if plan is not None and plan.project_id == project.id:
        return obj, f"Build {obj.name} ({plan.identifier})"
    return None, "build"


def _resolve_execution_attachment(project, object_id):
    obj = db.session.get(TMExecution, object_id)
    plan = db.session.get(TMPlan, obj.plan_id) if obj is not None else None
    if plan is not None and plan.project_id == project.id:
        return obj, f"Execution {obj.executed_at} by {obj.executor}"
    return None, "execution"


def _resolve_execution_step_attachment(project, object_id):
    obj = db.session.get(TMExecutionStep, object_id)
    execution = db.session.get(TMExecution, obj.execution_id) \
        if obj is not None else None
    plan = db.session.get(TMPlan, execution.plan_id) \
        if execution is not None else None
    if plan is not None and plan.project_id == project.id:
        return obj, f"Execution step {obj.position + 1} ({obj.execution_id[:8]})"
    return None, "execution step"


ATTACHMENT_OBJECT_RESOLVERS = {
    "suite": _resolve_suite_attachment,
    "case": _resolve_case_attachment,
    "step": _resolve_step_attachment,
    "requirement": _resolve_requirement_attachment,
    "requirement_specification": _resolve_requirement_specification_attachment,
    "plan": _resolve_plan_attachment,
    "build": _resolve_build_attachment,
    "execution": _resolve_execution_attachment,
    "execution_step": _resolve_execution_step_attachment,
}


def resolve_attachment_object(project, object_type, object_id):
    """Resolve a polymorphic attachment target inside exactly this project.

    Returns ``(object, human_label)``; ``object`` is None when the target is
    missing/deleted. No cross-project object is ever returned.
    """
    if object_type not in OBJECT_TYPES:
        return None, ""
    resolver = ATTACHMENT_OBJECT_RESOLVERS.get(object_type)
    if resolver is None:
        return None, ""
    return resolver(project, object_id)


def _plan_for_object(object_type, obj):
    if obj is None:
        return None
    if object_type == "plan":
        return obj
    if object_type == "build":
        return db.session.get(TMPlan, obj.plan_id)
    if object_type == "execution":
        return db.session.get(TMPlan, obj.plan_id)
    if object_type == "execution_step":
        execution = db.session.get(TMExecution, obj.execution_id)
        return db.session.get(TMPlan, execution.plan_id) \
            if execution is not None else None
    return None


def _execution_for_evidence(object_type, obj):
    if object_type == "execution":
        return obj
    if object_type == "execution_step" and obj is not None:
        return db.session.get(TMExecution, obj.execution_id)
    return None


def _build_for_evidence(object_type, obj):
    execution = _execution_for_evidence(object_type, obj)
    return db.session.get(TMBuild, execution.build_id) \
        if execution is not None else None


def _effective_role(user, project, plan=None):
    """Project role with the ACC-31 per-plan override applied."""
    role = role_in_project(user, project.id)
    if role is not None and plan is not None:
        role = role_in_plan(user, plan, role)
    return role


def _capability_allowed(user, project, capability, plan=None) -> bool:
    """Fixed-matrix check using the effective role in a plan context.

    ``can()`` intentionally knows only project roles; attachments on plans,
    builds and executions are plan-scoped objects, so ACC-31 overrides must
    be applied here without weakening the project visibility gate.
    """
    if not can(user, project, "view"):
        return False
    role = _effective_role(user, project, plan)
    return role in MATRIX.get(capability, set())


def attachment_object_visible(user, project, object_type, obj) -> bool:
    """Visibility of one attachment target beyond project sight.

    ACC-30 hides restricted plans and everything hanging below them as
    404. ACC-32 additionally limits Tester-role users to evidence for
    executions assigned to them when that project option is enabled.
    Orphaned rows whose object was deleted return True here; their project
    gate still applies and their retention is deliberate.
    """
    if obj is None:
        return True
    plan = _plan_for_object(object_type, obj)
    if plan is not None and not plan_visible_to(user, plan):
        return False
    if object_type not in EVIDENCE_OBJECT_TYPES or \
            not project.opt_tester_assigned_only:
        return True
    execution = _execution_for_evidence(object_type, obj)
    if execution is None:
        return True
    if _effective_role(user, project, plan) != "tester":
        return True
    entry = TMPlanEntry.query.filter_by(
        plan_id=execution.plan_id, case_id=execution.case_id).first()
    if entry is None:
        return False
    from .assign_models import assignment_for
    assignment = assignment_for(
        entry.id, execution.build_id, execution.platform_id)
    return assignment is not None and assignment.user_id == user.id


def _evidence_modify_allowed(user, project, plan, object_type, obj,
                             attachment, deleting) -> bool:
    """Evidence-specific open-build and delete-ownership constraints."""
    build = _build_for_evidence(object_type, obj)
    if build is None or build.state != TMBuildState.OPEN:
        return False
    if deleting and attachment is not None:
        role = _effective_role(user, project, plan)
        if role not in ("admin", "test_manager") and \
                attachment.uploaded_by != user.username:
            return False
    return True


def can_modify_attachment(user, project, object_type, obj, attachment=None,
                          deleting=False) -> bool:
    """Write gate for attachments, layered on the fixed TM matrix.

    Object type determines which object-management capability applies. For
    execution evidence a Tester may manage only their own files; Test
    Managers and Admins may moderate all evidence. Read-only projects and
    plans reject every write; closed builds reject new/changed execution
    evidence because results are locked (BLD-02).
    """
    capability = OBJECT_CAPABILITIES.get(object_type)
    if capability is None or project.is_readonly:
        return False
    plan = _plan_for_object(object_type, obj)
    if not attachment_object_visible(user, project, object_type, obj):
        return False
    if not _capability_allowed(user, project, capability, plan):
        return False
    if plan is not None and plan.is_readonly:
        return False
    if object_type in EVIDENCE_OBJECT_TYPES:
        return _evidence_modify_allowed(
            user, project, plan, object_type, obj, attachment, deleting)
    return True


def annotate_attachments(user, project, object_type, rows):
    """Template rows with per-row delete permission."""
    out = []
    for attachment in rows:
        obj, _label = resolve_attachment_object(
            project, object_type, attachment.object_id)
        out.append({
            "attachment": attachment,
            "can_delete": can_modify_attachment(
                user, project, object_type, obj, attachment,
                deleting=True),
        })
    return out


def attachment_rows(user, project, object_type, object_id):
    rows = TMAttachment.query.filter_by(
        project_id=project.id, object_type=object_type,
        object_id=object_id).order_by(TMAttachment.created_at).all()
    return annotate_attachments(user, project, object_type, rows)


def attachment_map(user, project, object_type, object_ids):
    """Batch object-page helper returning ``{object_id: annotated rows}``."""
    ids = [oid for oid in dict.fromkeys(object_ids) if oid]
    if not ids:
        return {}
    rows = TMAttachment.query.filter(
        TMAttachment.project_id == project.id,
        TMAttachment.object_type == object_type,
        TMAttachment.object_id.in_(ids)).order_by(
        TMAttachment.created_at).all()
    grouped = {oid: [] for oid in ids}
    for row in rows:
        grouped.setdefault(row.object_id, []).append(row)
    return {oid: annotate_attachments(user, project, object_type, values)
            for oid, values in grouped.items()}


def save_attachment_upload(project, object_type, object_id, upload,
                           description="", *, commit=True):
    """Validate, store and write one already permission-checked upload.

    Returns ``(attachment, error)``. The helper deliberately performs no
    permission decision itself: web callers must first pass the object through
    ``can_modify_attachment`` so plan visibility, role overrides, read-only
    state and evidence rules remain centralized. Bytes are streamed through
    the normal ATT-02/04 storage validation and are never written to a silent
    fallback destination. By default the historical standalone-upload
    transaction is committed here; execution recording passes ``commit=False``
    so evidence, result, audit and signature rows share one database
    transaction.
    """
    filename = upload.filename.split("\\")[-1].split("/")[-1].strip()[:255]
    if not filename:
        filename = "attachment"
    attachment = TMAttachment(
        id=new_id(), project_id=project.id, object_type=object_type,
        object_id=object_id, filename=filename,
        content_type="application/octet-stream", size_bytes=0,
        checksum_sha256="", storage_path="",
        description=(description or "").strip()[:2000],
        uploaded_by=current_user.username, uploaded_by_id=current_user.id)
    try:
        content_type, size, checksum, relative, destination = store_upload(
            upload.stream, filename, project.id, attachment.id)
    except AttachmentValidationError as exc:
        return None, str(exc)
    except TMStorageError as exc:
        record_storage_failure(
                "upload", configured_destination(PURPOSE_ATTACHMENT),
                "attachment", exc)
        return None, ("Attachment storage is unavailable — the file was not "
                      "saved. No local fallback was used; retry when the "
                      "destination recovers.")
    except OSError:
        return None, ("Attachment storage is unavailable — the file was not "
                      "saved.")
    attachment.content_type = content_type
    attachment.size_bytes = size
    attachment.checksum_sha256 = checksum
    attachment.storage_path = relative
    attachment.storage_destination = destination
    db.session.add(attachment)
    try:
        from ..audit_foundation import write_audit_record
        db.session.flush()
        write_audit_record(
            current_user.username, "tm.attachment.uploaded",
            f"{project.code}: {object_type}/{object_id} {filename} "
            f"({size} bytes, {content_type})",
            actor_user=current_user, object_type="attachment",
            object_id=attachment.id, project_id=project.id,
            changes={"attachment": {"old": "", "new": filename},
                     "size_bytes": {"old": 0, "new": size},
                     "content_type": {"old": "", "new": content_type}})
        if commit:
            db.session.commit()
    except Exception:
        db.session.rollback()
        delete_stored_file(attachment)
        raise
    return attachment, ""


def _safe_redirect_target(default_endpoint, **values):
    target = (request.form.get("next") or "").strip()
    if target.startswith("/") and not target.startswith("//"):
        return target
    return url_for(default_endpoint, **values)


@tm_bp.route("/projects/<project_id>/attachments/<object_type>/<object_id>")
@login_required
def attachment_manager(project_id, object_type, object_id):
    project = _get_project_or_404(project_id)
    obj, label = resolve_attachment_object(project, object_type, object_id)
    if obj is None or not attachment_object_visible(
            current_user, project, object_type, obj):
        abort(404)
    rows = attachment_rows(current_user, project, object_type, object_id)
    return render_template(
        "tm/attachments.html", project=project, object_type=object_type,
        object_id=object_id, object_label=label,
        type_label=OBJECT_LABELS.get(object_type, object_type), rows=rows,
        can_upload=can_modify_attachment(current_user, project, object_type,
                                         obj),
        max_mib=max(1, max_attachment_bytes() // (1024 * 1024)),
        allowed_types=", ".join(allowed_type_patterns()))


@tm_bp.route(
    "/projects/<project_id>/attachments/<object_type>/<object_id>/upload",
    methods=["POST"])
@login_required
def attachment_upload(project_id, object_type, object_id):
    project = _get_project_or_404(project_id)
    obj, _label = resolve_attachment_object(project, object_type, object_id)
    if obj is None or not attachment_object_visible(
            current_user, project, object_type, obj):
        abort(404)
    if not can_modify_attachment(current_user, project, object_type, obj):
        abort(403)
    redirect_target = _safe_redirect_target(
        ATTACHMENT_MANAGER_ENDPOINT, project_id=project.id,
        object_type=object_type, object_id=object_id)
    upload = request.files.get("file")
    if upload is None or not (upload.filename or "").strip():
        flash("Choose a file to upload.", "error")
        return redirect(redirect_target)
    attachment, error = save_attachment_upload(
        project, object_type, object_id, upload,
        request.form.get("description") or "")
    if error:
        flash(error, "error")
        return redirect(redirect_target)
    flash(f"Attachment {attachment.filename} uploaded.", "info")
    return redirect(redirect_target)


def _get_attachment_or_404(project, attachment_id):
    attachment = db.session.get(TMAttachment, attachment_id)
    if attachment is None or attachment.project_id != project.id:
        abort(404)
    return attachment


@tm_bp.route("/projects/<project_id>/attachments/<attachment_id>/download")
@login_required
def attachment_download(project_id, attachment_id):
    project = _get_project_or_404(project_id)
    attachment = _get_attachment_or_404(project, attachment_id)
    obj, _label = resolve_attachment_object(
        project, attachment.object_type, attachment.object_id)
    if obj is not None and not attachment_object_visible(
            current_user, project, attachment.object_type, obj):
        abort(404)
    if attachment.file_state != "stored":
        abort(410)
    try:
        stream = open_stored_file(attachment)
    except TMStorageObjectMissing:
        abort(404)
    except TMStorageError as exc:
        record_storage_failure(
            "download", attachment.storage_destination, "attachment", exc)
        abort(503, description="Attachment storage is temporarily unavailable; "
              "retry when the configured destination recovers.")
    response = send_file(stream, mimetype=attachment.content_type,
                         as_attachment=True,
                         download_name=attachment.filename)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


@tm_bp.route("/projects/<project_id>/attachments/<attachment_id>/thumbnail")
@login_required
def attachment_thumbnail(project_id, attachment_id):
    project = _get_project_or_404(project_id)
    attachment = _get_attachment_or_404(project, attachment_id)
    obj, _label = resolve_attachment_object(
        project, attachment.object_type, attachment.object_id)
    if obj is not None and not attachment_object_visible(
            current_user, project, attachment.object_type, obj):
        abort(404)
    if attachment.file_state != "stored" or not attachment.is_image:
        abort(404)
    try:
        stream = open_stored_file(attachment)
    except TMStorageObjectMissing:
        abort(404)
    except TMStorageError as exc:
        record_storage_failure(
            "thumbnail", attachment.storage_destination, "attachment", exc)
        abort(503, description="Attachment storage is temporarily unavailable; "
              "retry when the configured destination recovers.")
    response = send_file(stream, mimetype=attachment.content_type,
                         as_attachment=False,
                         download_name=attachment.filename)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "private, max-age=60"
    return response


@tm_bp.route("/projects/<project_id>/attachments/<attachment_id>/delete",
             methods=["POST"])
@login_required
def attachment_delete(project_id, attachment_id):
    project = _get_project_or_404(project_id)
    attachment = _get_attachment_or_404(project, attachment_id)
    obj, _label = resolve_attachment_object(
        project, attachment.object_type, attachment.object_id)
    if obj is not None and not attachment_object_visible(
            current_user, project, attachment.object_type, obj):
        abort(404)
    if obj is None:
        # The metadata survives object deletion deliberately. Moderation of
        # such orphaned rows is restricted to the manager-level capability
        # for the object type; execution evidence additionally requires a
        # manager because its execution state can no longer be established.
        capability = OBJECT_CAPABILITIES.get(attachment.object_type)
        allowed = capability is not None and can(
            current_user, project, capability) and not project.is_readonly
        if attachment.object_type in EVIDENCE_OBJECT_TYPES:
            allowed = allowed and role_in_project(current_user, project.id) \
                in ("admin", "test_manager")
    else:
        allowed = can_modify_attachment(
            current_user, project, attachment.object_type, obj, attachment,
            deleting=True)
    if not allowed:
        abort(403)
    from ..audit_foundation import (AuditReasonRequired, require_valid_reason,
                                    write_audit_record)
    try:
        reason = require_valid_reason(
            "tm.object_deleted", request.form.get("reason"))
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(_safe_redirect_target(
            ATTACHMENT_MANAGER_ENDPOINT, project_id=project.id,
            object_type=attachment.object_type, object_id=attachment.object_id))
    filename = attachment.filename
    object_type = attachment.object_type
    object_id = attachment.object_id
    if attachment.file_state == "stored" and attachment.storage_path:
        # The deletion request is committed atomically with the metadata
        # removal. Byte deletion itself is performed by the bounded worker
        # and retried from this durable row if the destination is down.
        queue_storage_deletion(attachment, "attachment")
    db.session.delete(attachment)
    write_audit_record(
        current_user.username, "tm.attachment.deleted",
        f"{project.code}: {object_type}/{object_id} {filename}",
        actor_user=current_user, object_type="attachment",
        object_id=attachment_id, project_id=project.id, reason=reason,
        changes={"attachment": {"old": filename, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    flash(f"Attachment {filename} deleted.", "info")
    return redirect(_safe_redirect_target(
        ATTACHMENT_MANAGER_ENDPOINT, project_id=project.id,
        object_type=object_type, object_id=object_id))


def _valid_type_list(raw):
    parts = [part.strip().lower() for part in raw.split(",") if part.strip()]
    mime = r"[a-z0-9][a-z0-9.+-]*"
    valid = bool(parts)
    for part in parts:
        if part in ("*", "*/*"):
            continue
        if part.endswith("/*"):
            if not re.fullmatch(mime, part[:-2]):
                valid = False
        elif not re.fullmatch(mime + "/" + mime, part):
            valid = False
    return valid, parts


def _save_attachment_settings():
    """Validate and persist upload type, size and retention settings."""
    raw_types = request.form.get("allowed_types") or ""
    valid, parts = _valid_type_list(raw_types)
    try:
        max_mib = int(request.form.get("max_mib") or 0)
        retention_days = int(
            request.form.get("evidence_retention_days") or 0)
    except ValueError:
        max_mib, retention_days = 0, -1
    if not valid:
        flash("Enter a comma-separated list of MIME types or "
              "wildcards such as image/*.", "error")
    elif not 1 <= max_mib <= 1024:
        flash("Maximum size must be between 1 and 1024 MiB.", "error")
    elif not 0 <= retention_days <= 36500:
        flash("Evidence retention must be between 0 and 36500 days.",
              "error")
    else:
        from ..audit_foundation import (AuditReasonRequired,
                                        require_submitted_reason,
                                        write_audit_record)
        try:
            reason = require_submitted_reason("settings.changed")
        except AuditReasonRequired as exc:
            flash(str(exc), "error")
            return
        before = {
            "allowed_types": tm_setting("attachment.allowed_types", ""),
            "max_bytes": tm_setting("attachment.max_bytes", ""),
            "evidence_retention_days": tm_setting("attachment.evidence_retention_days", ""),
        }
        max_bytes = str(max_mib * 1024 * 1024)
        allowed_types = ",".join(parts)
        tm_set_setting("attachment.allowed_types", allowed_types)
        tm_set_setting("attachment.max_bytes", max_bytes)
        tm_set_setting("attachment.evidence_retention_days",
                       str(retention_days))
        write_audit_record(
            current_user.username, "tm.attachments.settings", "updated",
            event_code="settings.changed", object_type="settings",
            object_id="tm.attachments", reason=reason,
            changes={
                "allowed_types": {"old": before["allowed_types"], "new": allowed_types},
                "max_bytes": {"old": before["max_bytes"], "new": max_bytes},
                "evidence_retention_days": {"old": before["evidence_retention_days"], "new": str(retention_days)},
            }, enforce_reason=True)
        db.session.commit()
        flash("Attachment settings saved.", "info")


def _prune_attachment_evidence():
    """Run the explicitly confirmed evidence-retention prune."""
    if request.form.get("confirm") != "1":
        flash("Confirm evidence pruning explicitly.", "error")
        return
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason,
                                    write_audit_record)
    try:
        reason = require_submitted_reason("system.retention_swept")
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return
    result = prune_expired_evidence(commit=False)
    write_audit_record(
        current_user.username, "tm.attachments.pruned",
        f"eligible={result['eligible']} pruned={result['pruned']} "
        f"errors={result['errors']}",
        event_code="system.retention_swept", object_type="attachment_evidence",
        object_id="expired", reason=reason,
        changes={"pruned_count": {"old": 0, "new": result["pruned"]}},
        enforce_reason=True)
    db.session.commit()
    flash(f"Evidence pruning finished: {result['pruned']} files "
          f"pruned, {result['errors']} errors.", "info")


@tm_bp.route("/settings/attachments", methods=["GET", "POST"])
@login_required
def attachment_settings():
    """ATT-02/06 administrator settings plus explicit evidence pruning."""
    if not getattr(current_user, "is_admin", False):
        abort(403)
    if request.method == "POST":
        action = request.form.get("action") or "settings"
        if action == "settings":
            _save_attachment_settings()
        elif action == "prune":
            _prune_attachment_evidence()
        return redirect(url_for("tm.attachment_settings"))
    max_bytes = max_attachment_bytes()
    return render_template(
        "tm/attachment_settings.html",
        allowed_types=", ".join(allowed_type_patterns()),
        max_mib=max(1, max_bytes // (1024 * 1024)),
        evidence_retention_days=evidence_retention_days(),
        eligible_count=len(expired_evidence(datetime.now(timezone.utc))))
