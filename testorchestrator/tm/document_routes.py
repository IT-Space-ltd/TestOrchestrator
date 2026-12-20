"""Routes for generated TM documents and document settings."""

from __future__ import annotations

from flask import (abort, flash, redirect, render_template, request, url_for)
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .document_builders import build_test_specification_content, selected_suite_ids
from .document_exports import (DOCUMENT_LANGUAGES, OUTPUT_FORMATS,
                               SPEC_CONTENT_OPTIONS, default_spec_options,
                               normalize_spec_options)
from .document_jobs import (deliver_document, read_generated_document,
                            remove_generated_file, safe_document_response,
                            validate_format)
from .document_models import TMGeneratedDocument
from .storage_svc import (PURPOSE_DOCUMENT, TMStorageError,
                          record_storage_failure)
from .models import TMPlan, plan_visible_to, tm_set_setting, tm_setting, utcnow
from .routes import _get_project_or_404


DOCUMENT_SETTINGS_ENDPOINT = "tm.document_settings"
DOCUMENT_COMPANY_NAME_SETTING = "document.company_name"
DOCUMENT_COPYRIGHT_TEXT_SETTING = "document.copyright_text"
DOCUMENT_CONFIDENTIALITY_SETTING = "document.confidentiality_statement"
DOCUMENT_KEEP_GENERATED_SETTING = "document.keep_generated"
DOCUMENT_BACKGROUND_THRESHOLD_SETTING = "document.background_threshold"


def _document_background_threshold():
    try:
        threshold = int(request.form.get("background_threshold") or 200)
    except (TypeError, ValueError):
        threshold = 0
    if not 1 <= threshold <= 1000000:
        flash("The background threshold must be a whole number between 1 and 1,000,000.", "error")
        return None
    return threshold


def _document_settings_reason():
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason)
    try:
        return require_submitted_reason("settings.changed")
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return None


def _save_document_settings():
    company = (request.form.get("company_name") or "").strip()[:128]
    copyright_text = (request.form.get("copyright_text") or "").strip()[:256]
    confidentiality = (request.form.get("confidentiality_statement") or "").strip()[:256]
    threshold = _document_background_threshold()
    if threshold is None:
        return redirect(url_for(DOCUMENT_SETTINGS_ENDPOINT))
    reason = _document_settings_reason()
    if reason is None:
        return redirect(url_for(DOCUMENT_SETTINGS_ENDPOINT))
    keys = (DOCUMENT_COMPANY_NAME_SETTING, DOCUMENT_COPYRIGHT_TEXT_SETTING,
            DOCUMENT_CONFIDENTIALITY_SETTING, DOCUMENT_KEEP_GENERATED_SETTING,
            DOCUMENT_BACKGROUND_THRESHOLD_SETTING)
    before = {key: tm_setting(key, "") for key in keys}
    keep_generated = "1" if request.form.get("keep_generated") == "1" else "0"
    tm_set_setting(DOCUMENT_COMPANY_NAME_SETTING, company)
    tm_set_setting(DOCUMENT_COPYRIGHT_TEXT_SETTING, copyright_text)
    tm_set_setting(DOCUMENT_CONFIDENTIALITY_SETTING, confidentiality)
    tm_set_setting(DOCUMENT_KEEP_GENERATED_SETTING, keep_generated)
    tm_set_setting(DOCUMENT_BACKGROUND_THRESHOLD_SETTING, str(threshold))
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username, "tm.settings.documents", "updated",
        event_code="settings.changed", object_type="settings",
        object_id="tm.documents", reason=reason,
        changes={
            "company_name": {"old": before[DOCUMENT_COMPANY_NAME_SETTING], "new": company},
            "copyright_text": {"old": before[DOCUMENT_COPYRIGHT_TEXT_SETTING], "new": copyright_text},
            "confidentiality_statement": {"old": before[DOCUMENT_CONFIDENTIALITY_SETTING], "new": confidentiality},
            "keep_generated": {"old": before[DOCUMENT_KEEP_GENERATED_SETTING], "new": keep_generated},
            "background_threshold": {"old": before[DOCUMENT_BACKGROUND_THRESHOLD_SETTING], "new": str(threshold)},
        }, enforce_reason=True)
    db.session.commit()
    flash("Document settings saved.", "info")
    return redirect(url_for(DOCUMENT_SETTINGS_ENDPOINT))


@tm_bp.route("/settings/documents", methods=["GET", "POST"])
@login_required
def document_settings():
    if not getattr(current_user, "is_admin", False):
        abort(403)
    if request.method == "POST":
        return _save_document_settings()
    return render_template(
        "tm/document_settings.html",
        company_name=tm_setting(DOCUMENT_COMPANY_NAME_SETTING, ""),
        copyright_text=tm_setting(DOCUMENT_COPYRIGHT_TEXT_SETTING, ""),
        confidentiality_statement=tm_setting(DOCUMENT_CONFIDENTIALITY_SETTING, ""),
        keep_generated=(tm_setting(DOCUMENT_KEEP_GENERATED_SETTING, "0") or "0") == "1",
        background_threshold=tm_setting(DOCUMENT_BACKGROUND_THRESHOLD_SETTING, "200") or "200")


@tm_bp.route("/projects/<project_id>/specification-document", methods=["GET", "POST"])
@login_required
def test_specification_document(project_id):
    project = _get_project_or_404(project_id)
    if request.method == "GET":
        if request.args.get("format"):
            abort(405)
        from .spec_routes import _suite_tree
        tree, _root_cases, _cases = _suite_tree(project.id)
        return render_template(
            "tm/spec_document_form.html", project=project, tree=tree,
            option_keys=SPEC_CONTENT_OPTIONS, defaults=default_spec_options(),
            languages=DOCUMENT_LANGUAGES, formats=OUTPUT_FORMATS)

    values = request.form
    try:
        fmt = validate_format(values.get("format") or "html")
    except ValueError:
        abort(400)
    options = normalize_spec_options(values)
    selection = {"suite_ids": selected_suite_ids(values)}
    try:
        content = build_test_specification_content(project, selection, options)
    except ValueError as exc:
        abort(400, description=str(exc))
    payload = {"project_id": project.id, "selection": selection,
               "options": options}
    return deliver_document(current_user, project, "test_specification",
                            content["title"], fmt, payload, content)


def _generated_document_or_404(project, document_id):
    document = db.session.get(TMGeneratedDocument, document_id)
    if document is None or document.project_id != project.id:
        abort(404)
    if document.plan_id:
        plan = db.session.get(TMPlan, document.plan_id)
        if plan is None or not plan_visible_to(current_user, plan):
            abort(404)
    return document


@tm_bp.route("/projects/<project_id>/generated-documents")
@login_required
def generated_documents(project_id):
    project = _get_project_or_404(project_id)
    rows = []
    for document in TMGeneratedDocument.query.filter_by(project_id=project.id).order_by(
            TMGeneratedDocument.created_at.desc()).all():
        visible = True
        if document.plan_id:
            plan = db.session.get(TMPlan, document.plan_id)
            visible = plan is not None and plan_visible_to(current_user, plan)
        if visible:
            rows.append(document)
    return render_template("tm/generated_documents.html", project=project,
                           documents=rows, formats=OUTPUT_FORMATS)


@tm_bp.route("/projects/<project_id>/generated-documents/<document_id>")
@login_required
def generated_document_detail(project_id, document_id):
    project = _get_project_or_404(project_id)
    document = _generated_document_or_404(project, document_id)
    return render_template("tm/generated_document_detail.html",
                           project=project, document=document,
                           formats=OUTPUT_FORMATS)


@tm_bp.route("/projects/<project_id>/generated-documents/<document_id>/download")
@login_required
def generated_document_download(project_id, document_id):
    project = _get_project_or_404(project_id)
    document = _generated_document_or_404(project, document_id)
    if document.status != "completed" or not document.storage_path:
        abort(404)
    try:
        data = read_generated_document(document)
    except TMStorageError as exc:
        record_storage_failure(
            "download", document.storage_destination, "document", exc)
        abort(503, description="Generated-document storage is temporarily unavailable; retry when the configured destination recovers.")
    except (OSError, ValueError):
        abort(404)
    document.downloaded_at = utcnow()
    if not document.keep_file:
        document.status = "downloaded"
        if remove_generated_file(document, report_failure=False):
            # The byte object is gone, while key/checksum metadata stays
            # available for audit and diagnostics. file_deleted is the
            # explicit tombstone used by migration and integrity checks.
            document.file_deleted = True
        else:
            document.error = ("downloaded; byte removal failed and will be "
                              "retried by storage cleanup")
    record_audit(current_user.username, "tm.document.downloaded",
                 f"{project.code}: {document.title} [{document.format}]")
    delete_error = getattr(document, "_storage_delete_error", None)
    if delete_error is not None:
        record_storage_failure(
            "generated-file-delete", document.storage_destination,
            PURPOSE_DOCUMENT, delete_error)
    return safe_document_response(
        data, document.filename or "document",
        document.content_type or "application/octet-stream")
