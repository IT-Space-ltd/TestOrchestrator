"""Browser XML exchange, import sessions and mapping profiles (XCH)."""

from __future__ import annotations

import re

from flask import Response, abort, flash, redirect, render_template, request, \
    url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .permissions import can
from .routes import _get_project_or_404
from .signatures import SignatureAuthenticationError
from .xml_export import ATTACHMENT_MODES, export_exchange_xml
from .xml_format import (FORMAT_KINDS, MAX_ARCHIVE_BYTES, XMLExchangeError,
                         schema_bytes)
from .xml_mapping import PROFILE_FIELDS, profile_json, validate_mapping_profile_payload
from .xml_models import (PROFILE_TARGET_TYPES, TMXMLImportSession,
                         TMXMLMappingProfile)
from .xml_sessions import (confirm_import_session, create_import_session,
                           mark_import_session_failed, session_json)

XML_EXCHANGE_ENDPOINT = "tm.xml_exchange"
XML_PROFILES_ENDPOINT = "tm.xml_mapping_profiles"
XML_IMPORT_DETAIL_ENDPOINT = "tm.xml_import_detail"


def _xml_project(project_id, *, write=False):
    project = _get_project_or_404(project_id)
    if not can(current_user, project, "import_export"):
        abort(403)
    if write and project.is_readonly:
        abort(403)
    return project


def _safe_download_name(project, kind, extension):
    code = re.sub(r"[^A-Za-z0-9_.-]+", "-", project.code or "project")
    return f"{code}-{kind}.{extension}"


@tm_bp.route("/projects/<project_id>/xml-exchange")
@login_required
def xml_exchange(project_id):
    """XCH browser landing page: export, staged import and saved profiles."""
    project = _xml_project(project_id)
    profiles = TMXMLMappingProfile.query.filter_by(project_id=project.id).order_by(
        TMXMLMappingProfile.name).all()
    sessions = TMXMLImportSession.query.filter_by(project_id=project.id).order_by(
        TMXMLImportSession.created_at.desc()).limit(12).all()
    return render_template(
        "tm/xml_exchange.html", project=project, profiles=profiles,
        sessions=sessions, kinds=FORMAT_KINDS, attachment_modes=ATTACHMENT_MODES,
        max_upload_mib=MAX_ARCHIVE_BYTES // (1024 * 1024))


@tm_bp.route("/projects/<project_id>/xml-export")
@login_required
def xml_export(project_id):
    """Download one schema-validated XML document or attachment archive."""
    project = _xml_project(project_id)
    kind = request.args.get("kind") or "project"
    attachment_mode = request.args.get("attachments") or "embedded"
    try:
        payload, media_type, extension = export_exchange_xml(
            project, kind=kind, attachment_mode=attachment_mode)
    except XMLExchangeError as exc:
        flash(exc.located_message(), "error")
        return redirect(url_for(XML_EXCHANGE_ENDPOINT, project_id=project.id))
    filename = _safe_download_name(project, kind, extension)
    return Response(payload, mimetype=media_type, headers={
        "Content-Disposition": f'attachment; filename="{filename}"'})


@tm_bp.route("/projects/<project_id>/xml-schema")
@login_required
def xml_schema_download(project_id):
    """Download the published versioned XML exchange schema (XCH-02)."""
    _xml_project(project_id)
    return Response(schema_bytes(), mimetype="application/xml", headers={
        "Content-Disposition": 'attachment; filename="tm-xml-exchange-v1.xsd"'})


def _mapping_profile_from_form(project):
    profile_id = request.form.get("mapping_profile_id") or ""
    if not profile_id:
        return None
    row = db.session.get(TMXMLMappingProfile, profile_id)
    if row is None or row.project_id != project.id:
        raise XMLExchangeError("choose a mapping profile from this project")
    return row


@tm_bp.route("/projects/<project_id>/xml-import", methods=["POST"])
@login_required
def xml_import(project_id):
    """Stage a hardened XML upload and render the explicit confirm preview."""
    project = _xml_project(project_id, write=True)
    upload = request.files.get("xmlfile")
    if upload is None or not upload.filename:
        flash("Choose an XML or zip exchange file.", "error")
        return redirect(url_for(XML_EXCHANGE_ENDPOINT, project_id=project.id))
    payload = upload.read(MAX_ARCHIVE_BYTES + 1)
    if len(payload) > MAX_ARCHIVE_BYTES:
        flash("The XML exchange upload exceeds the archive size limit.", "error")
        return redirect(url_for(XML_EXCHANGE_ENDPOINT, project_id=project.id))
    try:
        profile = _mapping_profile_from_form(project)
        row, preview = create_import_session(
            project, payload, upload.filename, current_user,
            request.form.get("policy"), request.form.get("unmatched_policy"),
            mapping_profile=profile)
        record_audit(current_user.username, "tm.xml_import.previewed",
                     f"{project.code}: {row.filename} ({row.format_kind})")
    except XMLExchangeError as exc:
        db.session.rollback()
        flash(exc.located_message(), "error")
        return redirect(url_for(XML_EXCHANGE_ENDPOINT, project_id=project.id))
    return render_template("tm/xml_import_preview.html", project=project,
                           import_session=row, preview=preview)


def _import_session_or_404(project, session_id):
    row = db.session.get(TMXMLImportSession, session_id or "")
    if row is None or row.project_id != project.id:
        abort(404)
    return row


@tm_bp.route("/projects/<project_id>/xml-imports/<session_id>/confirm",
             methods=["POST"])
@login_required
def xml_import_confirm(project_id, session_id):
    """Apply one preview atomically; a failed run imports nothing."""
    project = _xml_project(project_id, write=True)
    row = _import_session_or_404(project, session_id)
    try:
        report = confirm_import_session(row, current_user)
    except SignatureAuthenticationError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for(XML_IMPORT_DETAIL_ENDPOINT, project_id=project.id,
                                session_id=row.id))
    except XMLExchangeError as exc:
        db.session.rollback()
        mark_import_session_failed(row.id, exc.located_message())
        db.session.commit()
        flash("XML import failed — nothing was imported (atomic): "
              + exc.located_message(), "error")
        return redirect(url_for(XML_IMPORT_DETAIL_ENDPOINT, project_id=project.id,
                                session_id=row.id))
    except Exception:
        db.session.rollback()
        mark_import_session_failed(row.id, "unexpected import failure")
        db.session.commit()
        flash("XML import failed — nothing was imported (atomic).", "error")
        return redirect(url_for(XML_IMPORT_DETAIL_ENDPOINT, project_id=project.id,
                                session_id=row.id))
    counts = report.get("counts") or {}
    detail = ", ".join(f"{key}: {value}" for key, value in sorted(counts.items()))
    record_audit(current_user.username, "tm.xml_import.applied",
                 f"{project.code}: {row.filename}; {detail}")
    from .xml_sessions import notify_imported_results
    notify_imported_results(row, actor_username=current_user.username)
    flash("XML import complete — " + (detail or "no object changes") + ".",
          "info")
    return redirect(url_for(XML_IMPORT_DETAIL_ENDPOINT, project_id=project.id,
                            session_id=row.id))


@tm_bp.route("/projects/<project_id>/xml-imports/<session_id>")
@login_required
def xml_import_detail(project_id, session_id):
    """Show the durable per-object preview or terminal import report."""
    project = _xml_project(project_id)
    row = _import_session_or_404(project, session_id)
    return render_template("tm/xml_import_report.html", project=project,
                           import_session=row,
                           session_data=session_json(row, detail=True))


@tm_bp.route("/projects/<project_id>/xml-mapping-profiles",
             methods=["GET", "POST"])
@login_required
def xml_mapping_profiles(project_id):
    """List and create project-scoped foreign-XML mapping profiles (XCH-07)."""
    project = _xml_project(project_id, write=request.method == "POST")
    if request.method == "POST":
        try:
            values = validate_mapping_profile_payload(request.form)
            row = TMXMLMappingProfile(project_id=project.id,
                                      created_by=current_user.username,
                                      **values)
            db.session.add(row)
            record_audit(current_user.username, "tm.xml_mapping.created",
                         f"{project.code}: {row.name}")
        except XMLExchangeError as exc:
            db.session.rollback()
            flash(exc.located_message(), "error")
            return redirect(url_for(XML_PROFILES_ENDPOINT, project_id=project.id))
        except IntegrityError:
            db.session.rollback()
            flash("A mapping profile with this name already exists.", "error")
            return redirect(url_for(XML_PROFILES_ENDPOINT, project_id=project.id))
        flash("Mapping profile saved.", "info")
        return redirect(url_for(XML_PROFILES_ENDPOINT, project_id=project.id))
    profiles = TMXMLMappingProfile.query.filter_by(project_id=project.id).order_by(
        TMXMLMappingProfile.name).all()
    return render_template("tm/xml_mapping_profiles.html", project=project,
                           profiles=profiles, profile=None,
                           target_types=PROFILE_TARGET_TYPES,
                           profile_fields=PROFILE_FIELDS)


def _profile_or_404(project, profile_id):
    row = db.session.get(TMXMLMappingProfile, profile_id or "")
    if row is None or row.project_id != project.id:
        abort(404)
    return row


@tm_bp.route("/projects/<project_id>/xml-mapping-profiles/<profile_id>/edit",
             methods=["GET", "POST"])
@login_required
def xml_mapping_profile_edit(project_id, profile_id):
    """Edit one saved foreign-XML element mapping."""
    project = _xml_project(project_id, write=request.method == "POST")
    row = _profile_or_404(project, profile_id)
    if request.method == "POST":
        before = row.name
        try:
            values = validate_mapping_profile_payload(request.form)
            for key, value in values.items():
                setattr(row, key, value)
            record_audit(current_user.username, "tm.xml_mapping.updated",
                         f"{project.code}: {before} -> {row.name}")
        except XMLExchangeError as exc:
            db.session.rollback()
            flash(exc.located_message(), "error")
            return redirect(url_for("tm.xml_mapping_profile_edit",
                                    project_id=project.id, profile_id=row.id))
        except IntegrityError:
            db.session.rollback()
            flash("A mapping profile with this name already exists.", "error")
            return redirect(url_for("tm.xml_mapping_profile_edit",
                                    project_id=project.id, profile_id=row.id))
        flash("Mapping profile updated.", "info")
        return redirect(url_for(XML_PROFILES_ENDPOINT, project_id=project.id))
    profiles = TMXMLMappingProfile.query.filter_by(project_id=project.id).order_by(
        TMXMLMappingProfile.name).all()
    return render_template("tm/xml_mapping_profiles.html", project=project,
                           profiles=profiles, profile=row,
                           profile_data=profile_json(row),
                           target_types=PROFILE_TARGET_TYPES,
                           profile_fields=PROFILE_FIELDS)


@tm_bp.route("/projects/<project_id>/xml-mapping-profiles/<profile_id>/delete",
             methods=["POST"])
@login_required
def xml_mapping_profile_delete(project_id, profile_id):
    """Delete a profile; historical import sessions are kept without it."""
    project = _xml_project(project_id, write=True)
    row = _profile_or_404(project, profile_id)
    name = row.name
    TMXMLImportSession.query.filter_by(mapping_profile_id=row.id).update(
        {"mapping_profile_id": None}, synchronize_session=False)
    db.session.delete(row)
    record_audit(current_user.username, "tm.xml_mapping.deleted",
                 f"{project.code}: {name}")
    flash("Mapping profile deleted.", "info")
    return redirect(url_for(XML_PROFILES_ENDPOINT, project_id=project.id))
