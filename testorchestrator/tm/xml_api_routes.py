"""Token-authenticated REST surface for Delta2 XCH XML exchange."""

from __future__ import annotations

import base64
import binascii
import hashlib
import re

from flask import jsonify, request
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models import record_audit
from .api_routes import (APIError, current_api_user, json_body, paginated,
                         project_or_404, require_project_write, tm_api_bp,
                         tm_api_required)
from .permissions import can
from .signatures import SignatureAuthenticationError
from .xml_export import export_exchange_xml
from .xml_format import (MAX_ARCHIVE_BYTES, XMLExchangeError,
                         XML_FORMAT_VERSION, schema_bytes)
from .xml_import import normalize_policy, normalize_unmatched_policy
from .xml_mapping import profile_json, validate_mapping_profile_payload
from .xml_models import TMXMLImportSession, TMXMLMappingProfile
from .xml_sessions import (confirm_import_session, create_import_session,
                           error_details, mark_import_session_failed,
                           session_json)

XML_PERMISSION = "import_export"
PROFILE_NOT_FOUND_MESSAGE = "XML mapping profile not found"
IMPORT_SESSION_NOT_FOUND_MESSAGE = "XML import session not found"
XML_PROFILE_ROUTE = "/xml-mapping-profiles/<profile_id>"
XML_PERMISSION_MESSAGE = (
    "the token owner does not have the XML import/export permission")


def _xml_api_project(project_id, *, write=False):
    project = project_or_404(project_id)
    if write:
        require_project_write(project, XML_PERMISSION)
    elif not can(current_api_user(), project, XML_PERMISSION):
        raise APIError(403, "permission",
                       XML_PERMISSION_MESSAGE)
    return project


def _xml_error(exc, status=400):
    return APIError(status, "validation", exc.located_message(),
                    error_details(exc))


def _safe_download_name(project, kind, extension):
    code = re.sub(r"[^A-Za-z0-9_.-]+", "-", project.code or "project")
    return f"{code}-{kind}.{extension}"


@tm_api_bp.get("/xml-exchange/schema")
@tm_api_required
def api_xml_exchange_schema():
    """Published versioned XML exchange schema as a JSON string."""
    return jsonify({"version": XML_FORMAT_VERSION,
                    "filename": "tm-xml-exchange-v1.xsd",
                    "media_type": "application/xml",
                    "schema": schema_bytes().decode("utf-8")})


@tm_api_bp.get("/projects/<project_id>/xml-export")
@tm_api_required
def api_xml_export(project_id):
    """Export project content as base64-encoded canonical XML or zip."""
    project = _xml_api_project(project_id)
    kind = request.args.get("kind") or "project"
    attachment_mode = request.args.get("attachments") or "embedded"
    try:
        payload, media_type, extension = export_exchange_xml(
            project, kind=kind, attachment_mode=attachment_mode)
    except XMLExchangeError as exc:
        raise _xml_error(exc) from exc
    filename = _safe_download_name(project, kind, extension)
    return jsonify({
        "kind": kind, "schema_version": XML_FORMAT_VERSION,
        "attachment_mode": attachment_mode,
        "filename": filename, "media_type": media_type,
        "encoding": "base64", "size_bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "content_base64": base64.b64encode(payload).decode("ascii"),
    })


def _profile_or_404(profile_id):
    row = db.session.get(TMXMLMappingProfile, profile_id or "")
    if row is None:
        raise APIError(404, "not_found", PROFILE_NOT_FOUND_MESSAGE)
    project = project_or_404(row.project_id)
    if not can(current_api_user(), project, XML_PERMISSION):
        raise APIError(403, "permission",
                       XML_PERMISSION_MESSAGE)
    return row, project


def _mapping_input(data, row=None):
    merged = {
        "name": data.get("name", row.name if row else ""),
        "target_type": data.get("target_type", row.target_type if row else ""),
        "item_element": data.get("item_element", row.item_element if row else ""),
        "description": data.get("description", row.description if row else ""),
    }
    if "mapping_json" in data:
        merged["mapping_json"] = data.get("mapping_json")
    elif "mapping" in data:
        merged["mapping_json"] = data.get("mapping")
    elif row is not None:
        merged["mapping_json"] = row.mapping_json
    else:
        merged["mapping_json"] = {}
    return merged


@tm_api_bp.get("/projects/<project_id>/xml-mapping-profiles")
@tm_api_required
def api_xml_mapping_profiles_list(project_id):
    """List project-scoped foreign-XML mapping profiles."""
    project = _xml_api_project(project_id)
    query = TMXMLMappingProfile.query.filter_by(project_id=project.id).order_by(
        TMXMLMappingProfile.name, TMXMLMappingProfile.id)
    return paginated(query, profile_json)


@tm_api_bp.post("/projects/<project_id>/xml-mapping-profiles")
@tm_api_required
def api_xml_mapping_profile_create(project_id):
    """Create a project-scoped foreign-XML mapping profile."""
    project = _xml_api_project(project_id, write=True)
    data = json_body()
    try:
        values = validate_mapping_profile_payload(_mapping_input(data))
        row = TMXMLMappingProfile(project_id=project.id,
                                  created_by=current_api_user().username,
                                  **values)
        db.session.add(row)
        record_audit(current_api_user().username, "tm.api.xml_mapping.created",
                     f"{project.code}: {row.name}")
    except XMLExchangeError as exc:
        db.session.rollback()
        raise _xml_error(exc) from exc
    except IntegrityError as exc:
        db.session.rollback()
        raise APIError(409, "conflict",
                       "a mapping profile with this name already exists") from exc
    return jsonify(profile_json(row)), 201


@tm_api_bp.get(XML_PROFILE_ROUTE)
@tm_api_required
def api_xml_mapping_profile_get(profile_id):
    """Read one foreign-XML mapping profile."""
    row, _project = _profile_or_404(profile_id)
    return jsonify(profile_json(row))


@tm_api_bp.patch(XML_PROFILE_ROUTE)
@tm_api_required
def api_xml_mapping_profile_update(profile_id):
    """Update one foreign-XML mapping profile."""
    row, project = _profile_or_404(profile_id)
    require_project_write(project, XML_PERMISSION)
    data = json_body()
    before = row.name
    try:
        values = validate_mapping_profile_payload(_mapping_input(data, row))
        for key, value in values.items():
            setattr(row, key, value)
        record_audit(current_api_user().username, "tm.api.xml_mapping.updated",
                     f"{project.code}: {before} -> {row.name}")
    except XMLExchangeError as exc:
        db.session.rollback()
        raise _xml_error(exc) from exc
    except IntegrityError as exc:
        db.session.rollback()
        raise APIError(409, "conflict",
                       "a mapping profile with this name already exists") from exc
    return jsonify(profile_json(row))


@tm_api_bp.delete(XML_PROFILE_ROUTE)
@tm_api_required
def api_xml_mapping_profile_delete(profile_id):
    """Delete one profile while retaining historical import sessions."""
    row, project = _profile_or_404(profile_id)
    require_project_write(project, XML_PERMISSION)
    name = row.name
    TMXMLImportSession.query.filter_by(mapping_profile_id=row.id).update(
        {"mapping_profile_id": None}, synchronize_session=False)
    db.session.delete(row)
    record_audit(current_api_user().username, "tm.api.xml_mapping.deleted",
                 f"{project.code}: {name}")
    return jsonify({"deleted": True})


def _upload_payload_from_json(data):
    encoded = data.get("content_base64")
    if not isinstance(encoded, str) or not encoded.strip():
        raise APIError(400, "validation", "content_base64 is required")
    if len(encoded) > ((MAX_ARCHIVE_BYTES + 3) // 3) * 4 + 8:
        raise APIError(400, "validation",
                       "XML exchange upload exceeds the archive size limit")
    try:
        payload = base64.b64decode(encoded.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError) as exc:
        raise APIError(400, "validation",
                       "content_base64 is not valid base64") from exc
    if len(payload) > MAX_ARCHIVE_BYTES:
        raise APIError(400, "validation",
                       "XML exchange upload exceeds the archive size limit")
    return payload


def _api_profile_for_import(project, data):
    profile_id = str(data.get("mapping_profile_id") or "")
    if not profile_id:
        return None
    row = db.session.get(TMXMLMappingProfile, profile_id)
    if row is None or row.project_id != project.id:
        raise APIError(400, "validation",
                       "mapping_profile_id must name a profile in this project")
    return row


@tm_api_bp.post("/projects/<project_id>/xml-imports")
@tm_api_required
def api_xml_import_create(project_id):
    """Stage an XML import and return its explicit preview session."""
    project = _xml_api_project(project_id, write=True)
    data = json_body()
    payload = _upload_payload_from_json(data)
    filename = str(data.get("filename") or "exchange.xml")[:255]
    try:
        policy = normalize_policy(data.get("policy"))
        unmatched_policy = normalize_unmatched_policy(data.get("unmatched_policy"))
        row, _preview = create_import_session(
            project, payload, filename, current_api_user(), policy,
            unmatched_policy,
            mapping_profile=_api_profile_for_import(project, data))
        record_audit(current_api_user().username, "tm.api.xml_import.previewed",
                     f"{project.code}: {row.filename} ({row.format_kind})")
    except XMLExchangeError as exc:
        db.session.rollback()
        raise _xml_error(exc) from exc
    return jsonify(session_json(row, detail=True)), 201


def _import_session_or_404(session_id):
    row = db.session.get(TMXMLImportSession, session_id or "")
    if row is None:
        raise APIError(404, "not_found", IMPORT_SESSION_NOT_FOUND_MESSAGE)
    project = project_or_404(row.project_id)
    if not can(current_api_user(), project, XML_PERMISSION):
        raise APIError(403, "permission",
                       XML_PERMISSION_MESSAGE)
    return row, project


@tm_api_bp.get("/xml-imports/<session_id>")
@tm_api_required
def api_xml_import_get(session_id):
    """Read a staged or terminal XML import session and per-object rows."""
    row, _project = _import_session_or_404(session_id)
    return jsonify(session_json(row, detail=True))


@tm_api_bp.post("/xml-imports/<session_id>/confirm")
@tm_api_required
def api_xml_import_confirm(session_id):
    """Confirm and atomically apply a staged XML import session."""
    row, project = _import_session_or_404(session_id)
    require_project_write(project, XML_PERMISSION)
    try:
        report = confirm_import_session(row, current_api_user())
    except SignatureAuthenticationError as exc:
        db.session.rollback()
        raise APIError(401, "authentication", str(exc)) from exc
    except XMLExchangeError as exc:
        db.session.rollback()
        mark_import_session_failed(row.id, exc.located_message())
        db.session.commit()
        raise _xml_error(exc, status=409) from exc
    except Exception as exc:
        db.session.rollback()
        mark_import_session_failed(row.id, "unexpected import failure")
        db.session.commit()
        raise APIError(500, "internal", "XML import failed atomically") from exc
    counts = report.get("counts") or {}
    detail = ", ".join(f"{key}: {value}" for key, value in sorted(counts.items()))
    record_audit(current_api_user().username, "tm.api.xml_import.applied",
                 f"{project.code}: {row.filename}; {detail}")
    from .xml_sessions import notify_imported_results
    notify_imported_results(row, actor_username=current_api_user().username)
    return jsonify(session_json(row, detail=True))
