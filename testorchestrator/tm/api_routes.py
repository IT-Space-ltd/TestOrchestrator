"""Test Management token-authenticated REST API (main spec §7.17).

The surface is JSON-only, bearer-token authenticated and user-authoritative:
a token never widens the owning user's current TM access, project membership
or role. Object reads apply project visibility and plan-access restrictions;
writes re-check the fixed permission matrix. Execution records retain the
product's immutable-history semantics, so update means an audited EXE-08
correction and delete remains administrator-only.
"""

from __future__ import annotations

import functools
import hashlib
import hmac
import json
import threading
import time
from collections import deque
from datetime import datetime, timezone
from enum import Enum

from flask import Blueprint, current_app, g, jsonify, request, send_file
from sqlalchemy.orm import selectinload
from werkzeug.exceptions import HTTPException

from ..audit_search import audit_actor_expression, paginate_audit_query
from ..audit_foundation import (AuditReasonRequired, AuditWriteError,
                                changed_object_fields, created_object_fields,
                                snapshot_object_fields, write_audit_record)
from .. import audit_catalogue as audit_events
from ..extensions import db
from ..logs import redact
from ..models import (AuditEvent, AuditException, AuditIntegrityRun,
                      AuditReasonPolicy, AuditReview, AuditSeal,
                      ElectronicSignature, SystemAlarm, TimeDriftCheck, User,
                      ValidationConfigurationBaseline,
                      ValidationConfigurationComparison,
                      ValidationInstallationCheck, ValidationPeriodicReport,
                      ValidationRestoreReport, record_audit)
from ..modules import effective_tm_access
from ..settings import get as get_setting
from .api_models import TMAPIToken, TOKEN_PREFIX
from .api_token_routes import api_enabled, api_rate_limit_per_minute
from .exec_models import (TMExecution, TMExecutionStep, TMResultOrigin,
                          TMResultStatus, execution_order_clause,
                          executions_for, utcnow_naive, within_grace)
from .issue_models import TMIssueLink
from .keyword_svc import keywords_of_version, replace_version_keywords
from .copy_models import TMCopyRun
from .copy_engine import (CopyExecutionError, build_spec_copy_plan,
                          execute_spec_copy)
from .copy_jobs import queue_copy_job, should_run_background, write_cancellation_marker
from .plan_copy import build_plan_copy_plan, execute_plan_copy
from .requirement_copy import (build_requirement_copy_plan,
                               execute_requirement_copy)
from .models import (PROJECT_OPTIONS, TMBuild, TMBuildState,
                     TMCaseRelationType, TMCaseVersionKeyword, TMExecutionType,
                     TMImportance, TMInventoryItem, TMKeyword, TMMainStatus,
                     TMPlan, TMPlanEntry,
                     TMPlanPlatform, TMPlanStatus, TMPlatform, TMProject, TMProjectMember,
                     TMProjectStatus, TMReportFilter, TMReqCaseLink,
                     TMRequirement, TMRequirementGroup,
                     TMRequirementSpecification,
                     TMRequirementSpecificationStatus,
                     TMRequirementSpecificationType, TMRequirementStatus,
                     TMRequirementType, TMRequirementVersion, TMStep,
                     TMSuite, TMTestCase, TMTestCaseRelation,
                     TMTestCaseVersion, TMVisibility,
                     plan_visible_to, role_in_plan, utcnow)
from .permissions import (MATRIX, audit_governance_capable, can,
                          can_view_project, role_in_project)
from .signatures import (SIGNABLE_ACTION_CHOICES, SIGNATURE_OPTION_KEYS,
                         SignatureAuthenticationError,
                         always_required_signature_rows,
                         apply_signature_option_values,
                         automatic_baseline_signature_auth, build_content_hash,
                         configurable_signature_rows,
                         execution_content_hash, object_has_signature,
                         plan_content_hash, prepare_signature,
                         result_signature_action, sign_baseline_creation,
                         sign_object, signature_comment, signature_json,
                         signature_json_list, signatures_for_object)
from .relation_svc import (RelationError, create_relation,
                           delete_relations_for_case, dependency_blocker_text,
                           relation_rows_for_case, relation_type_value,
                           unpassed_dependencies)
from .version_compare import (compare_case_versions,
                              compare_requirement_versions,
                              requested_version_numbers)
from .version_adoption import (adoption_audit_detail, adoption_candidates,
                               adoption_comparison_url, apply_adoption,
                               entry_adoption_state, newest_eligible_version,
                               persist_adoption_run, select_adoption_candidates)
from .watch_models import (MAX_WATCHES_PER_USER, TMWatch, TMWatchFeedEntry,
                           WATCH_EVENT_TYPES, WATCH_OBJECT_TYPES)
from .watch_svc import (WatchError, feed_entry_json,
                        feed_query, mark_all_read, mark_entry_read,
                        unread_count, unwatch_row, visible_project_ids, watch_json,
                        watch_object, watch_retention_days)
from .repo_models import (TMCaseScriptLink, TMRepositoryConnection,
                          TMRepositoryProjectBinding)
from .ers_models import (RUN_PREVIEW, SOURCE_TYPES,
                         TMRequirementSourceBinding,
                         TMRequirementSourceConnection,
                         TMRequirementSyncRun)
from .ers_svc import (RequirementSourceError,
                      apply_connection_values as apply_source_connection_values,
                      apply_sync_run, connection_shape, create_sync_preview,
                      delete_requirement_source_state,
                      reset_binding_previews_for_source_change, schedule_next,
                      source_link_for_requirement, sync_preview_stale,
                      test_source_connection,
                      validate_binding_values,
                      validate_connection_payload as validate_source_connection_payload)
from .issue_adapter_base import TrackerConfigError, TrackerSyncError
from .repo_svc import (RepositoryError, apply_connection_values,
                       bound_connections, check_script_link,
                       create_script_link_with_version, emit_script_link_check,
                       delete_script_link_with_version,
                       replace_script_links, replace_script_links_with_version,
                       script_link_json, test_connection,
                       validate_connection_payload)
from .template_models import TEMPLATE_TARGET_FIELDS, TMTextTemplate
from .template_svc import (TEMPLATE_NOT_FOUND_MESSAGE, TemplateError,
                           can_manage_template, can_use_template,
                           create_template, resolve_placeholders,
                           template_json, update_template, validate_scope,
                           validate_target_field)
from .versioning import (allocate_next_requirement_version,
                         case_version_content_hash,
                         case_version_content_reference,
                         requirement_version_content_hash,
                         requirement_version_content_reference,
                         case_content_signature, case_version_delete_blocker,
                         case_version_locked, copy_case_version,
                         delete_case_version,
                         delete_requirement_version,
                         initial_status_for_copied_case_version,
                         requirement_content_copy_required,
                         requirement_version_delete_blocker,
                         requirement_version_locked,
                         retire_version_step_attachment_files)
from .workflow import (WorkflowError, content_copy_required,
                       perform_case_transition, plan_case_eligibility_error)

API_V1_PREFIX = "/tm/api/v1"
PROJECT_BASELINES_OPENAPI_PATH = "/projects/{project_id}/baselines"
CLOSED_ARCHIVED_READ_ONLY_MESSAGE = "closed and archived projects are read-only"
TOKEN_OWNER_PROJECT_PERMISSION_MESSAGE = (
    "the token owner does not have the required project permission")
PLAN_NOT_FOUND_MESSAGE = "plan not found"
NAME_REQUIRED_MESSAGE = "name is required"
SUITE_NOT_FOUND_MESSAGE = "suite not found"
SPEC_EDIT_PERMISSION = "spec.edit"
TITLE_REQUIRED_MESSAGE = "title is required"
INVALID_TEST_CASE_PAYLOAD_MESSAGE = "invalid test case payload"
TEST_CASE_VERSION_NOT_FOUND_MESSAGE = "test case version not found"
REQUIREMENT_SPECIFICATION_NOT_FOUND_MESSAGE = "requirement specification not found"
REQUIREMENT_GROUP_NOT_FOUND_MESSAGE = "requirement group not found"
BAD_STATUS_FILTER_MESSAGE = "bad status filter"
BAD_WATCH_OBJECT_TYPE_MESSAGE = "bad watch object type"
REQUIREMENTS_MANAGE_PERMISSION = "requirements.manage"
CONNECTIONS_BIND_PERMISSION = "connections.bind"
PLANS_EDIT_PERMISSION = "plans.edit"
PLANS_ADOPT_PERMISSION = "plans.adopt_versions"
BUILD_NOT_FOUND_MESSAGE = "build not found"
EXECUTION_NOT_FOUND_MESSAGE = "execution not found"
ERROR_RESPONSE_REF = "#/components/responses/Error"
PLAN_READ_ONLY_MESSAGE = "completed and archived plans are read-only"
JSON_MEDIA_TYPE = "application/json"
CSV_EXPORT_MIMETYPE = "text/csv; charset=utf-8"
OPERATIONAL_LOG_BASE_PATH = "/operational-log"
OPERATIONAL_LOG_EVENTS_PATH = OPERATIONAL_LOG_BASE_PATH + "/events"
OPERATIONAL_LOG_RETENTION_PATH = OPERATIONAL_LOG_BASE_PATH + "/retention"
OPERATIONAL_LOG_RETENTION_REVIEW_PATH = OPERATIONAL_LOG_RETENTION_PATH + "/review"
OPERATIONAL_LOG_RETENTION_RUN_PATH = OPERATIONAL_LOG_RETENTION_PATH + "/run"
OPERATIONAL_LOG_LEGAL_HOLD_PATH = OPERATIONAL_LOG_BASE_PATH + "/legal-hold"
OPERATIONAL_LOG_ARCHIVES_PATH = OPERATIONAL_LOG_BASE_PATH + "/archives"
EXECUTION_SCHEMA_REF = "#/components/schemas/Execution"
AUDIT_REASON_POLICIES_PATH = "/audit/reason-policies"
AUDIT_REVIEW_CAPABILITY = "audit.review"
AUDIT_EXPORT_CAPABILITY = "audit.export"
AUDIT_INTEGRITY_RUN_CAPABILITY = "audit.integrity.run"
OPERATIONAL_EXPORT_JOB_NOT_FOUND_MESSAGE = "operational-log export job not found"
AUDIT_EXPORT_JOB_NOT_FOUND_MESSAGE = "audit export job not found"
AUDIT_REVIEWS_PATH = "/audit/reviews"
AUDIT_REVIEW_SETTINGS_PATH = "/audit/review-settings"
AUDIT_EVENT_SCHEMA_REF = "#/components/schemas/AuditEvent"
VALIDATION_INSTALLATION_CHECK_SCHEMA_REF = "#/components/schemas/ValidationInstallationCheck"
ELECTRONIC_SIGNATURE_SCHEMA_REF = "#/components/schemas/ElectronicSignature"
VALIDATION_CONFIGURATION_BASELINES_PATH = "/validation/configuration-baselines"
VALIDATION_PERIODIC_REPORTS_PATH = "/validation/periodic-reports"
VALIDATION_CONFIGURATION_BASELINE_SCHEMA_REF = "#/components/schemas/ValidationConfigurationBaseline"
VALIDATION_CONFIGURATION_COMPARISON_SCHEMA_REF = "#/components/schemas/ValidationConfigurationComparison"
VALIDATION_PERIODIC_REPORT_SCHEMA_REF = "#/components/schemas/ValidationPeriodicReport"
VALIDATION_RESTORE_REPORT_SCHEMA_REF = "#/components/schemas/ValidationRestoreReport"
AUDIT_REVIEW_SCHEMA_REF = "#/components/schemas/AuditReview"
AUDIT_EXCEPTION_SCHEMA_REF = "#/components/schemas/AuditException"
AUDIT_SEAL_SCHEMA_REF = "#/components/schemas/AuditSeal"
AUDIT_INTEGRITY_RUN_SCHEMA_REF = "#/components/schemas/AuditIntegrityRun"
AUDIT_INTEGRITY_STATUS_SCHEMA_REF = "#/components/schemas/AuditIntegrityStatus"
TIME_DRIFT_CHECK_SCHEMA_REF = "#/components/schemas/TimeDriftCheck"
SYSTEM_ALARM_SCHEMA_REF = "#/components/schemas/SystemAlarm"
ALARM_SETTINGS_SCHEMA_REF = "#/components/schemas/AlarmSettings"
ALARM_SETTINGS_WRITE_SCHEMA_REF = "#/components/schemas/AlarmSettingsWrite"
ALARM_SETTINGS_PATH = "/alarms/settings"
OPERATIONAL_EVENT_SCHEMA_REF = "#/components/schemas/OperationalLogEvent"
OPERATIONAL_ARCHIVE_SCHEMA_REF = "#/components/schemas/OperationalLogArchive"
OPERATIONAL_RETENTION_SCHEMA_REF = "#/components/schemas/OperationalLogRetentionStatus"
OPERATIONAL_INTEGRITY_SCHEMA_REF = "#/components/schemas/OperationalLogIntegrity"
OPERATIONAL_SEAL_SCHEMA_REF = "#/components/schemas/OperationalLogSeal"
OPERATIONAL_INTEGRITY_RUN_SCHEMA_REF = "#/components/schemas/OperationalLogIntegrityRun"
TEMPLATES_PATH = "/templates"
SCRIPT_LINKS_OPENAPI_PATH = "/cases/{case_id}/versions/{version_number}/script-links"
ADMIN_PERMISSION_REQUIRED_MESSAGE = "administrator permission required"
API_DEPENDENCY_OVERRIDE_EVENT = "tm.api.execution.dependency_override"
SIGNED_RECORD_IMMUTABLE_MESSAGE = (
    "signed content is immutable; copy or create a new unsigned record instead")
PLAN_CONTENT_UPDATE_KEYS = {
    "name", "description", "planned_start", "planned_end", "owner",
    "auto_adopt_newer_versions", "platform_ids"}
BUILD_CONTENT_UPDATE_KEYS = {
    "name", "description", "release_date", "product_version",
    "carry_forward", "active"}

tm_api_bp = Blueprint("tm_api", __name__, url_prefix=API_V1_PREFIX)


class APIError(Exception):
    def __init__(self, status: int, kind: str, message: str, details=None):
        super().__init__(message)
        self.status = status
        self.kind = kind
        self.message = message
        self.details = details or {}


def error_response(status: int, kind: str, message: str, details=None):
    return jsonify(error={"kind": kind, "message": message,
                          "details": details or {}}), status


@tm_api_bp.errorhandler(APIError)
def _api_error(exc: APIError):
    return error_response(exc.status, exc.kind, exc.message, exc.details)


@tm_api_bp.errorhandler(AuditReasonRequired)
def _audit_reason_error(exc: AuditReasonRequired):
    db.session.rollback()
    return error_response(400, "audit_reason_required", str(exc))


@tm_api_bp.errorhandler(AuditWriteError)
def _audit_write_error(exc: AuditWriteError):
    db.session.rollback()
    return error_response(
        500, "audit_write_failed",
        str(exc) or "Action refused because the audit record could not be written.")


@tm_api_bp.errorhandler(HTTPException)
def _http_error(exc: HTTPException):
    if exc.code == 404:
        kind = "not_found"
    elif exc.code == 403:
        kind = "forbidden"
    elif exc.code == 400:
        kind = "bad_request"
    else:
        kind = "http"
    return error_response(exc.code or 500, kind,
                          exc.description or exc.name)


@tm_api_bp.errorhandler(Exception)
def _unhandled(exc: Exception):
    db.session.rollback()
    return error_response(500, "internal", "internal error")


def _aware(value):
    if value is None:
        return None
    if getattr(value, "tzinfo", None) is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def iso(value):
    value = _aware(value)
    return value.isoformat() if value is not None else None


def _token_row():
    auth = request.headers.get("Authorization", "")
    secret = auth[7:].strip() if auth.startswith("Bearer ") else ""
    if not secret.startswith(TOKEN_PREFIX):
        return None
    return TMAPIToken.query.filter_by(
        token_hash=TMAPIToken.digest(secret)).first()


_rate_windows: dict[str, deque] = {}
_rate_windows_lock = threading.Lock()
_rate_windows_next_prune = None
_RATE_WINDOWS_MAX_KEYS = 4096


def _prune_rate_windows(now: float) -> None:
    expired_keys = []
    for key, window in _rate_windows.items():
        while window and now - window[0] >= 60.0:
            window.popleft()
        if not window:
            expired_keys.append(key)
    for key in expired_keys:
        _rate_windows.pop(key, None)
    if len(_rate_windows) <= _RATE_WINDOWS_MAX_KEYS:
        return
    by_age = sorted(
        _rate_windows,
        key=lambda key: _rate_windows[key][-1] if _rate_windows[key] else 0.0)
    for key in by_age[:len(_rate_windows) - _RATE_WINDOWS_MAX_KEYS]:
        _rate_windows.pop(key, None)


def _rate_limit(row) -> None:
    limit = api_rate_limit_per_minute()
    now = time.monotonic()
    global _rate_windows_next_prune
    with _rate_windows_lock:
        if _rate_windows_next_prune is None or now >= _rate_windows_next_prune:
            _prune_rate_windows(now)
            _rate_windows_next_prune = now + 60.0
        window = _rate_windows.get(row.id)
        if window is None:
            if len(_rate_windows) >= _RATE_WINDOWS_MAX_KEYS:
                raise APIError(429, "rate_limited",
                               "API rate limiter table is saturated",
                               {"retry_after_seconds": 60,
                                "limit_per_minute": limit})
            window = deque()
            _rate_windows[row.id] = window
        while window and now - window[0] >= 60.0:
            window.popleft()
        if len(window) >= limit:
            raise APIError(429, "rate_limited",
                           "API rate limit exceeded for this token",
                           {"retry_after_seconds": max(
                               1, int(60 - (now - window[0]))),
                            "limit_per_minute": limit})
        window.append(now)


def _api_token_owner(row):
    owner = db.session.get(User, row.user_id)
    if owner is None or not owner.is_active:
        raise APIError(401, "auth", "token owner is deactivated")
    if not effective_tm_access(owner):
        raise APIError(403, "permission",
                       "token owner has no Arktos Drumlin access")
    return owner


def tm_api_required(view=None, *, write_optional: bool = False):
    """Bearer-token gate (API-02/03/06).

    Non-GET methods are writes by default and rejected for read-only
    tokens. ``write_optional`` is used by the copy endpoint because a
    dry-run is a read-only preview; that endpoint performs the final
    read-only/write decision after parsing its explicit ``dry_run`` flag.
    """
    def decorator(func):
        @functools.wraps(func)
        def wrapped(*args, **kwargs):
            if not api_enabled():
                raise APIError(403, "api_disabled",
                               "The Arktos Drumlin REST API is disabled by the administrator.")
            row = _token_row()
            if row is None or row.revoked_at is not None:
                raise APIError(401, "auth", "invalid or revoked token")
            if _aware(row.expires_at) <= datetime.now(timezone.utc):
                raise APIError(401, "auth", "token expired")
            owner = _api_token_owner(row)
            mutating = request.method in {"POST", "PUT", "PATCH", "DELETE"}
            if mutating and row.read_only and not write_optional:
                raise APIError(403, "read_only",
                               "read-only tokens cannot mutate Arktos Drumlin data")
            _rate_limit(row)
            row.last_used_at = utcnow()
            db.session.commit()
            g.tm_api_token = row
            g.tm_api_user = owner
            return func(*args, **kwargs)
        return wrapped
    return decorator(view) if view is not None else decorator


def current_api_user():
    return g.tm_api_user


def current_api_token():
    return g.tm_api_token


def json_body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError(400, "validation", "request body must be a JSON object")
    return data


def mandatory_api_reason(event_code=audit_events.AUDIT_EVENT_TM_OBJECT_DELETED):
    """Read the mandatory GX-AUD-03 reason from a JSON body or query string."""
    from ..audit_foundation import require_valid_reason
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    try:
        return require_valid_reason(
            event_code, data.get("reason") or request.args.get("reason"))
    except AuditReasonRequired as exc:
        raise APIError(400, "validation", str(exc)) from exc


def pagination_args():
    try:
        page = int(request.args.get("page") or 1)
        per_page = int(request.args.get("per_page") or 50)
    except (TypeError, ValueError):
        raise APIError(400, "validation", "page and per_page must be integers")
    if page < 1 or not 1 <= per_page <= 100:
        raise APIError(400, "validation",
                       "page must be >= 1 and per_page must be 1..100")
    return page, per_page


def paginated(query, serializer):
    page, per_page = pagination_args()
    total = query.count()
    rows = query.offset((page - 1) * per_page).limit(per_page).all()
    pages = (total + per_page - 1) // per_page if total else 0
    return jsonify(items=[serializer(row) for row in rows],
                   pagination={"page": page, "per_page": per_page,
                               "total": total, "pages": pages})


def project_or_404(project_id) -> TMProject:
    project = db.session.get(TMProject, project_id or "")
    if project is None or not can_view_project(current_api_user(), project):
        raise APIError(404, "not_found", "project not found")
    return project


def require_project_write(project, capability: str) -> None:
    if project.is_readonly:
        raise APIError(409, "read_only_project",
                       CLOSED_ARCHIVED_READ_ONLY_MESSAGE)
    if not can(current_api_user(), project, capability):
        raise APIError(403, "permission",
                       TOKEN_OWNER_PROJECT_PERMISSION_MESSAGE)


def can_in_plan(user, project, plan, capability: str) -> bool:
    """ACC-31 fixed-matrix check with the per-plan role override applied."""
    if not can(user, project, "view"):
        return False
    role = role_in_project(user, project.id)
    if role is None:
        return False
    role = role_in_plan(user, plan, role)
    return role in MATRIX.get(capability, set())


def require_plan_write(project, plan, capability: str) -> None:
    if project.is_readonly:
        raise APIError(409, "read_only_project",
                       CLOSED_ARCHIVED_READ_ONLY_MESSAGE)
    if not can_in_plan(current_api_user(), project, plan, capability):
        raise APIError(403, "permission",
                       "the token owner does not have the required plan permission")


def effective_plan_role(user, project, plan):
    role = role_in_project(user, project.id)
    return role_in_plan(user, plan, role) if role is not None else None


def assigned_entry_visible(user, project, plan, entry, build_id=None,
                           platform_id=None) -> bool:
    """ACC-32: when enabled, a Tester sees only entry/build/platform units
    assigned to that user. Other roles are unrestricted."""
    if not project.opt_tester_assigned_only or entry is None:
        return True
    if effective_plan_role(user, project, plan) != "tester":
        return True
    from .assign_models import assignment_for
    assignment = assignment_for(entry.id, build_id, platform_id)
    return assignment is not None and assignment.user_id == user.id


def plan_or_404(project, plan_id) -> TMPlan:
    plan = db.session.get(TMPlan, plan_id or "")
    if plan is None or plan.project_id != project.id or \
            not plan_visible_to(current_api_user(), plan):
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    return plan


def _enum(enum_cls, value, field):
    try:
        return enum_cls(value)
    except (ValueError, TypeError):
        allowed = sorted(row.value for row in enum_cls)
        raise APIError(400, "validation",
                       f"{field} must be one of: {', '.join(allowed)}")


def _bool(data, key, default=False):
    if key not in data:
        return default
    value = data[key]
    if not isinstance(value, bool):
        raise APIError(400, "validation", f"{key} must be a boolean")
    return value


def _text(data, key, default="", maximum=None):
    value = data.get(key, default)
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise APIError(400, "validation", f"{key} must be a string")
    value = value.strip() if key in {"name", "title", "code"} else value
    if maximum and len(value) > maximum:
        raise APIError(400, "validation",
                       f"{key} must be at most {maximum} characters")
    return value


def _int(data, key, default=0):
    value = data.get(key, default)
    if value in (None, ""):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        raise APIError(400, "validation", f"{key} must be an integer")


def _date(value, field):
    if value in (None, ""):
        return None
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date()
    except (TypeError, ValueError):
        raise APIError(400, "validation", f"{field} must be YYYY-MM-DD")


def _id_list(data, key):
    value = data.get(key) or []
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise APIError(400, "validation", f"{key} must be a list of strings")
    return list(dict.fromkeys(x for x in value if x))


# ---------- serializers ----------


def project_json(project, detail=False):
    data = {
        "id": project.id, "code": project.code, "name": project.name,
        "description": project.description, "status": project.status.value,
        "visibility": project.visibility.value, "owner": project.owner,
        "start_date": project.start_date.isoformat() if project.start_date else None,
        "end_date": project.end_date.isoformat() if project.end_date else None,
        "created_by": project.created_by,
        "created_at": iso(project.created_at),
    }
    if detail:
        data["options"] = {key: bool(getattr(project, key))
                           for key, _label in PROJECT_OPTIONS}
        data["identifier_sequences"] = {
            "test_case": project.tc_seq, "requirement": project.req_seq,
            "plan": project.plan_seq}
    return data


def suite_json(row):
    return {"id": row.id, "project_id": row.project_id,
            "parent_id": row.parent_id, "name": row.name,
            "description": row.description, "details": row.details,
            "order": row.order,
            "origin": {"project_code": row.origin_project_code,
                       "identifier": row.origin_identifier,
                       "version": row.origin_version}}


def step_json(row):
    return {"id": row.id, "order": row.order, "action": row.action,
            "expected": row.expected}


def _signatures_json(object_type, object_id, object_version=None):
    return signature_json_list(signatures_for_object(
        object_type, object_id, object_version))


def case_version_json(row, include_steps=True):
    keywords = keywords_of_version(row)
    data = {"id": row.id, "version": row.version, "title": row.title,
            "summary": row.summary, "preconditions": row.preconditions,
            "postconditions": row.postconditions,
            "execution_type": row.execution_type.value,
            "importance": row.importance.value,
            "author": row.author,
            "change_note": row.change_note, "created_at": iso(row.created_at),
            "keyword_ids": [keyword.id for keyword in keywords],
            "keywords": [{"id": keyword.id, "name": keyword.name}
                         for keyword in keywords],
            "content_locked": case_version_locked(row),
            "delete_blocker": case_version_delete_blocker(row),
            "script_links": [script_link_json(link) for link in row.script_links],
            "signatures": _signatures_json(
                "case", row.case_id, str(row.version))}
    if include_steps:
        data["steps"] = [step_json(step) for step in row.steps]
    return data


def _relation_case_identifier(case):
    return case.identifier if case else ""


def _case_relation_perspective_json(row, perspective_case_id):
    outgoing = row.case_id == perspective_case_id
    other = row.related_case if outgoing else row.case
    version = other.version_row() if other is not None else None
    return {
        "direction": "outgoing" if outgoing else "incoming",
        "label": (row.relation_type.forward_label if outgoing
                  else row.relation_type.inverse_label),
        "other_case_id": other.id if other else "",
        "other_case_identifier": other.identifier if other else "",
        "other_case_title": version.title if version else "",
        "other_case_status": other.status.value if other else "",
        "other_case_obsolete": bool(
            other and other.status.value == "obsolete"),
    }


def case_relation_json(row, perspective_case_id=None):
    """Machine-readable typed relation, optionally from one case's side."""
    data = {
        "id": row.id, "project_id": row.project_id,
        "case_id": row.case_id, "related_case_id": row.related_case_id,
        "case_identifier": _relation_case_identifier(row.case),
        "related_case_identifier": _relation_case_identifier(row.related_case),
        "relation_type": row.relation_type.value,
        "forward_label": row.relation_type.forward_label,
        "inverse_label": row.relation_type.inverse_label,
        "created_by": row.created_by, "created_at": iso(row.created_at),
    }
    if perspective_case_id:
        data.update(_case_relation_perspective_json(row, perspective_case_id))
    return data


def case_json(row, detail=False):
    current = row.version_row()
    data = {"id": row.id, "project_id": row.project_id,
            "suite_id": row.suite_id, "identifier": row.identifier,
            "execution_type": row.execution_type.value,
            "importance": row.importance.value, "status": row.status.value,
            "owner": row.owner, "estimated_minutes": row.estimated_minutes,
            "order": row.order, "current_version": row.current_version,
            "version_seq": row.version_seq,
            "current_version_content_locked": case_version_locked(current),
            "not_automatable": row.not_automatable,
            "not_automatable_reason": row.not_automatable_reason,
            "created_by": row.created_by, "created_at": iso(row.created_at),
            "title": current.title if current else ""}
    if detail:
        data["version"] = case_version_json(current) if current else None
        data["versions"] = [case_version_json(v, include_steps=False)
                            for v in row.versions]
        data["origin"] = {"project_code": row.origin_project_code,
                          "identifier": row.origin_identifier,
                          "version": row.origin_version,
                          "copied_at": iso(row.origin_copied_at),
                          "copied_by": row.origin_copied_by}
        data["signatures"] = _signatures_json(
            "case", row.id, str(row.current_version))
        data["relations"] = [
            case_relation_json(item["relation"], row.id)
            for item in relation_rows_for_case(row)]
    return data


def requirement_specification_json(row):
    return {"id": row.id, "project_id": row.project_id, "title": row.title,
            "scope": row.scope,
            "acceptance_criteria": row.acceptance_criteria,
            "type": row.type.value,
            "status": row.status.value, "order": row.order,
            "created_by": row.created_by, "created_at": iso(row.created_at)}


def requirement_group_json(row):
    return {"id": row.id, "project_id": row.project_id,
            "specification_id": row.specification_id,
            "parent_id": row.parent_id, "name": row.name, "order": row.order}


def requirement_version_json(version):
    return {"id": version.id, "version": version.version,
            "title": version.title,
            "description": version.description,
            "author": version.author,
            "change_note": version.change_note,
            "created_at": iso(version.created_at),
            "content_locked": requirement_version_locked(version),
            "delete_blocker": requirement_version_delete_blocker(version),
            "signatures": _signatures_json(
                "requirement", version.requirement_id, str(version.version))}


def requirement_external_source_json(source_link):
    if source_link is None:
        return None
    binding = source_link.binding
    connection = binding.connection if binding else None
    return {
        "binding_id": source_link.binding_id,
        "connection_id": connection.id if connection else "",
        "connection_name": connection.name if connection else "",
        "source_type": connection.source_type if connection else "",
        "external_id": source_link.external_id,
        "external_url": source_link.external_url,
        "last_sync_run_id": source_link.last_sync_run_id,
    }


def requirement_detail_json(row, version):
    return {
        "version": (requirement_version_json(version)
                    if version else None),
        "versions": [
            requirement_version_json(row_version) for row_version in
            TMRequirementVersion.query.filter_by(requirement_id=row.id)
            .order_by(TMRequirementVersion.version).all()],
        "origin": {"project_code": row.origin_project_code,
                   "identifier": row.origin_identifier,
                   "version": row.origin_version,
                   "copied_at": iso(row.origin_copied_at),
                   "copied_by": row.origin_copied_by},
        "external_source": requirement_external_source_json(
            source_link_for_requirement(row.id)),
    }


def requirement_json(row, detail=False):
    version = row.version_row()
    data = {"id": row.id, "project_id": row.project_id,
            "specification_id": row.specification_id,
            "group_id": row.group_id, "identifier": row.identifier,
            "type": row.type.value, "status": row.status.value,
            "priority": row.priority, "owner": row.owner,
            "external_ref": row.external_ref,
            "current_version": row.current_version,
            "version_seq": row.version_seq,
            "current_version_content_locked": requirement_version_locked(version),
            "order": row.order, "created_by": row.created_by,
            "title": version.title if version else ""}
    if detail:
        data.update(requirement_detail_json(row, version))
        data["signatures"] = _signatures_json(
            "requirement", row.id, str(row.current_version))
    return data


def plan_entry_json(row):
    case = db.session.get(TMTestCase, row.case_id)
    version = db.session.get(TMTestCaseVersion, row.pinned_version_id)
    project = db.session.get(TMProject, case.project_id) if case else None
    adoption = entry_adoption_state(row, project)
    newest = adoption["newest_version"]
    pinned_keywords = keywords_of_version(version) if version else []
    return {"id": row.id, "case_id": row.case_id,
            "case_identifier": case.identifier if case else "",
            "case_title": version.title if version else "",
            "pinned_version_id": row.pinned_version_id,
            "pinned_version": version.version if version else None,
            "pinned_keyword_ids": [keyword.id for keyword in pinned_keywords],
            "pinned_keywords": [{"id": keyword.id, "name": keyword.name}
                                for keyword in pinned_keywords],
            "newest_eligible_version_id": newest.id if newest else None,
            "newest_eligible_version": newest.version if newest else None,
            "newer_version_available": adoption["outdated"],
            "pinned_version_obsolete": adoption["pinned_obsolete"],
            "position": row.position, "urgency": row.urgency,
            "detached": row.detached}


def plan_json(row, detail=False):
    data = {"id": row.id, "project_id": row.project_id,
            "identifier": row.identifier, "name": row.name,
            "description": row.description, "status": row.status.value,
            "planned_start": row.planned_start, "planned_end": row.planned_end,
            "owner": row.owner,
            "auto_adopt_newer_versions": row.auto_adopt_newer_versions,
            "created_by": row.created_by,
            "created_at": iso(row.created_at),
            "platform_ids": [p.id for p in row.platforms]}
    if detail:
        entries = list(row.entries)
        project = db.session.get(TMProject, row.project_id)
        user = current_api_user()
        if project is not None and project.opt_tester_assigned_only and \
                effective_plan_role(user, project, row) == "tester":
            from .assign_models import TMAssignment
            assigned_entry_ids = {entry_id for (entry_id,) in db.session.query(
                TMAssignment.entry_id).filter_by(user_id=user.id).distinct()}
            entries = [entry for entry in entries
                       if entry.id in assigned_entry_ids]
        data["newer_version_count"] = len(adoption_candidates(
            row, project, entries=entries))
        data["entries"] = [plan_entry_json(e) for e in entries]
        data["builds"] = [build_json(b) for b in row.builds]
        data["origin"] = {"project_code": row.origin_project_code,
                          "identifier": row.origin_identifier,
                          "copied_at": iso(row.origin_copied_at),
                          "copied_by": row.origin_copied_by}
        data["signatures"] = _signatures_json("plan", row.id)
        from ..audit_review import plan_unreviewed_count
        data["unreviewed_audit_entries"] = plan_unreviewed_count(row)
    return data


def build_json(row, detail=False):
    data = {"id": row.id, "plan_id": row.plan_id, "name": row.name,
            "description": row.description, "release_date": row.release_date,
            "state": row.state.value, "product_version": row.product_version,
            "carry_forward": row.carry_forward, "active": row.active,
            "created_by": row.created_by, "created_at": iso(row.created_at),
            "signatures": _signatures_json("build", row.id)}
    if detail:
        from ..audit_review import build_unreviewed_count
        data["unreviewed_audit_entries"] = build_unreviewed_count(row)
    return data


def execution_json(row, detail=False):
    data = {"id": row.id, "plan_id": row.plan_id, "case_id": row.case_id,
            "build_id": row.build_id, "platform_id": row.platform_id,
            "inventory_item_id": row.inventory_item_id,
            "case_version_id": row.case_version_id,
            "status": row.status.value, "origin": row.origin.value,
            "executor": row.executor, "executed_at": iso(row.executed_at),
            "recorded_at": iso(row.recorded_at), "sequence": row.sequence,
            "duration_seconds": row.duration_seconds, "notes": row.notes,
            "corrections": row.corrections,
            "automation_key": row.automation_key,
            "signatures": _signatures_json("execution", row.id)}
    if detail:
        data["steps"] = [{"id": s.id, "position": s.position,
                          "status": s.status.value if s.status else None,
                          "actual": s.actual} for s in row.step_results]
        data["automation"] = row.automation()
    return data


# ---------- installation audit trail (Delta-3 foundation) ----------


def _require_audit_admin():
    if not getattr(current_api_user(), "is_admin", False):
        raise APIError(403, "permission", ADMIN_PERMISSION_REQUIRED_MESSAGE)


def _audit_event_json(row, detail=False):
    identity = row.identity
    payload = {
        "id": row.id,
        "sequence_no": row.sequence_no,
        "occurred_at": iso(row.occurred_at),
        "actor_user_id": row.actor_user_id,
        "actor_key": row.actor_key,
        "actor_display": {
            "username": identity.username if identity is not None else row.username,
            "display_name": (identity.display_name if identity is not None
                             else row.username),
            "pseudonymised": bool(identity.pseudonymised) if identity is not None else False,
        },
        "event": row.event,
        "event_code": row.event_code,
        "object_type": row.object_type,
        "object_id": row.object_id,
        "project_id": row.project_id,
        "outcome": row.outcome,
        "source": row.source,
        "request_id": row.request_id,
        "session_id": row.session_id,
        "token_id": row.token_id,
        "reason": row.reason,
        "content_reference": row.content_reference,
        "content_hash": row.content_hash,
        "legacy_pre_chain": bool(row.is_legacy),
        "previous_hash": row.previous_hash,
        "record_hash": row.record_hash,
        "detail": row.detail_full or row.detail,
    }
    if detail:
        from ..audit_foundation import expanded_changes
        payload["changes"] = expanded_changes(row)
    return payload


def _audit_date_bound(value, end=False):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        raise APIError(400, "validation", "from/to must be ISO dates or datetimes")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    if end and len(value) == 10:
        parsed = parsed.replace(hour=23, minute=59, second=59,
                                microsecond=999999)
    return parsed


def _apply_audit_text_filter(query):
    text = (request.args.get("q") or "").strip()
    if not text:
        return query
    like = f"%{text}%"
    return query.filter(db.or_(AuditEvent.detail.like(like),
                               AuditEvent.detail_full.like(like),
                               AuditEvent.event.like(like),
                               AuditEvent.event_code.like(like),
                               AuditEvent.actor_key.like(like)))


def _apply_audit_exact_filters(query):
    exact_filters = {
        "event_code": AuditEvent.event_code,
        "project_id": AuditEvent.project_id,
        "outcome": AuditEvent.outcome,
        "source": AuditEvent.source,
        "request_id": AuditEvent.request_id,
        "object_type": AuditEvent.object_type,
        "object_id": AuditEvent.object_id,
    }
    for argument, column in exact_filters.items():
        value = (request.args.get(argument) or "").strip()
        if value:
            query = query.filter(column == value)
    return query


def _apply_audit_actor_filter(query):
    actor = (request.args.get("actor") or "").strip()
    if not actor:
        return query
    return query.filter(audit_actor_expression() == actor)


def _apply_audit_date_filters(query):
    start = _audit_date_bound((request.args.get("from") or "").strip())
    end = _audit_date_bound((request.args.get("to") or "").strip(), end=True)
    if start is not None:
        query = query.filter(AuditEvent.occurred_at >= start)
    if end is not None:
        query = query.filter(AuditEvent.occurred_at <= end)
    return query


def _apply_audit_event_filter(query):
    event = (request.args.get("event") or "").strip()
    if not event:
        return query
    return query.filter(db.or_(AuditEvent.event == event,
                               AuditEvent.event_code == event))


def _audit_sort_request():
    sort = (request.args.get("sort") or "date").strip()
    if sort not in {"actor", "event", "object", "project", "outcome",
                    "source", "request_id", "date"}:
        raise APIError(400, "validation",
                       "sort must be actor, event, object, project, outcome, source, request_id or date")
    direction = (request.args.get("direction") or "desc").strip()
    if direction not in {"asc", "desc"}:
        raise APIError(400, "validation", "direction must be asc or desc")
    return sort, direction


def _filtered_audit_query():
    query = AuditEvent.query
    query = _apply_audit_text_filter(query)
    query = _apply_audit_exact_filters(query)
    query = _apply_audit_actor_filter(query)
    query = _apply_audit_date_filters(query)
    query = _apply_audit_event_filter(query)
    return query


def _audit_read(filters_description=""):
    detail = "audit trail read through REST"
    if filters_description:
        detail += f"; filters: {filters_description}"[:180]
    record_audit(current_api_user().username, "audit.trail_read", detail,
                 actor_user=current_api_user(), object_type="audit_trail")


# ---------- validation support REST parity (GX-VAL) ----------


def _validation_actor():
    return current_api_user()


@tm_api_bp.get("/validation/system-info")
@tm_api_required
def api_validation_system_info():
    """GX-VAL-03 system identity and current configuration-baseline hash."""
    _require_audit_admin()
    from ..validation_svc import system_information
    return jsonify(system_information())


@tm_api_bp.post("/validation/installation/verify")
@tm_api_required
def api_validation_installation_verify():
    _require_audit_admin()
    from ..validation_svc import installation_check_json, verify_installation
    row = verify_installation(_validation_actor(), source="api")
    return jsonify(installation_check_json(row)), 201


@tm_api_bp.get("/validation/installation/checks")
@tm_api_required
def api_validation_installation_checks():
    _require_audit_admin()
    from ..validation_svc import installation_check_json
    query = ValidationInstallationCheck.query.order_by(
        ValidationInstallationCheck.created_at.desc(),
        ValidationInstallationCheck.id.desc())
    return paginated(query, installation_check_json)


@tm_api_bp.get("/validation/installation/checks/<check_id>")
@tm_api_required
def api_validation_installation_check_get(check_id):
    _require_audit_admin()
    from ..validation_svc import installation_check_json
    row = db.session.get(ValidationInstallationCheck, check_id or "")
    if row is None:
        raise APIError(404, "not_found", "installation verification not found")
    return jsonify(installation_check_json(row))


@tm_api_bp.post(VALIDATION_CONFIGURATION_BASELINES_PATH)
@tm_api_required
def api_validation_baseline_create():
    _require_audit_admin()
    from ..validation_svc import baseline_json, create_configuration_baseline
    data = json_body()
    row = create_configuration_baseline(
        _validation_actor(), name=str(data.get("name") or ""), source="api")
    return jsonify(baseline_json(row)), 201


@tm_api_bp.get(VALIDATION_CONFIGURATION_BASELINES_PATH)
@tm_api_required
def api_validation_baselines():
    _require_audit_admin()
    from ..validation_svc import baseline_json
    query = ValidationConfigurationBaseline.query.order_by(
        ValidationConfigurationBaseline.created_at.desc(),
        ValidationConfigurationBaseline.id.desc())
    return paginated(query, baseline_json)


@tm_api_bp.get(VALIDATION_CONFIGURATION_BASELINES_PATH + "/<baseline_id>")
@tm_api_required
def api_validation_baseline_get(baseline_id):
    _require_audit_admin()
    from ..validation_svc import baseline_content, baseline_json
    row = db.session.get(ValidationConfigurationBaseline, baseline_id or "")
    if row is None:
        raise APIError(404, "not_found", "configuration baseline not found")
    payload = baseline_json(row)
    if request.args.get("include_content") in {"1", "true", "yes"}:
        payload["content"] = baseline_content(row)
    return jsonify(payload)


@tm_api_bp.post(VALIDATION_CONFIGURATION_BASELINES_PATH + "/<baseline_id>/compare")
@tm_api_required
def api_validation_baseline_compare(baseline_id):
    _require_audit_admin()
    from ..validation_svc import compare_configuration_baseline, comparison_json
    baseline = db.session.get(ValidationConfigurationBaseline, baseline_id or "")
    if baseline is None:
        raise APIError(404, "not_found", "configuration baseline not found")
    row = compare_configuration_baseline(baseline, actor_user=_validation_actor(),
                                         source="api")
    return jsonify(comparison_json(row)), 201


@tm_api_bp.post(VALIDATION_CONFIGURATION_BASELINES_PATH + "/compare")
@tm_api_required
def api_validation_baseline_compare_inline():
    """Compare current configuration to an exported baseline JSON document."""
    _require_audit_admin()
    from ..validation_svc import compare_configuration_baseline, comparison_json
    data = json_body()
    baseline = data.get("baseline")
    if not isinstance(baseline, dict) or not isinstance(baseline.get("tables"), dict):
        raise APIError(400, "validation",
                       "baseline must be an exported configuration baseline object")
    row = compare_configuration_baseline(
        None, baseline_payload=baseline, actor_user=_validation_actor(),
        label=str(data.get("label") or "api supplied baseline"), source="api")
    return jsonify(comparison_json(row)), 201


@tm_api_bp.get("/validation/configuration-comparisons")
@tm_api_required
def api_validation_comparisons():
    _require_audit_admin()
    from ..validation_svc import comparison_json
    query = ValidationConfigurationComparison.query.order_by(
        ValidationConfigurationComparison.compared_at.desc(),
        ValidationConfigurationComparison.id.desc())
    return paginated(
        query, lambda row: comparison_json(row, include_differences=False))


@tm_api_bp.get("/validation/configuration-comparisons/<comparison_id>")
@tm_api_required
def api_validation_comparison_get(comparison_id):
    _require_audit_admin()
    from ..validation_svc import comparison_json
    row = db.session.get(ValidationConfigurationComparison, comparison_id or "")
    if row is None:
        raise APIError(404, "not_found", "configuration comparison not found")
    return jsonify(comparison_json(row))


def _validation_period(report_start, period_end):
    start = _audit_date_bound(str(report_start or ""))
    end = _audit_date_bound(str(period_end or ""), end=True)
    if start is None or end is None or end <= start:
        raise APIError(400, "validation",
                       "period_start and period_end must form a valid period")
    return start, end


@tm_api_bp.post(VALIDATION_PERIODIC_REPORTS_PATH)
@tm_api_required
def api_validation_periodic_create():
    _require_audit_admin()
    from ..validation_svc import generate_periodic_report, periodic_report_json
    data = json_body()
    start, end = _validation_period(data.get("period_start"), data.get("period_end"))
    row = generate_periodic_report(start, end, _validation_actor(), source="api")
    return jsonify(periodic_report_json(row, include_content=True)), 201


@tm_api_bp.get(VALIDATION_PERIODIC_REPORTS_PATH)
@tm_api_required
def api_validation_periodic_list():
    _require_audit_admin()
    from ..validation_svc import periodic_report_json
    query = ValidationPeriodicReport.query.order_by(
        ValidationPeriodicReport.generated_at.desc(),
        ValidationPeriodicReport.id.desc())
    return paginated(query, periodic_report_json)


@tm_api_bp.get(VALIDATION_PERIODIC_REPORTS_PATH + "/<report_id>")
@tm_api_required
def api_validation_periodic_get(report_id):
    _require_audit_admin()
    from ..validation_svc import periodic_report_json
    row = db.session.get(ValidationPeriodicReport, report_id or "")
    if row is None:
        raise APIError(404, "not_found", "periodic validation report not found")
    return jsonify(periodic_report_json(row, include_content=True))


@tm_api_bp.post(VALIDATION_PERIODIC_REPORTS_PATH + "/<report_id>/sign")
@tm_api_required
def api_validation_periodic_sign(report_id):
    _require_audit_admin()
    from .signatures import action_meaning, create_signature
    row = db.session.get(ValidationPeriodicReport, report_id or "")
    if row is None:
        raise APIError(404, "not_found", "periodic validation report not found")
    if object_has_signature("validation_periodic_report", row.id):
        raise APIError(409, "conflict", "periodic validation report is already signed")
    data = json_body()
    try:
        auth = prepare_signature(
            current_api_user(), None, "validation_periodic_review", values=data,
            object_type="validation_periodic_report", object_id=row.id)
        if auth is None:
            raise APIError(400, "validation", "signature ceremony unavailable")
        signature = create_signature(
            current_api_user(), action="validation_periodic_review",
            meaning=action_meaning("validation_periodic_review"),
            object_type="validation_periodic_report", object_id=row.id,
            object_version=row.generated_at.isoformat(),
            object_identifier=f"Periodic validation review {row.generated_at.date()}",
            content_hash=row.content_hash,
            comment=signature_comment(data), auth_method=auth.method,
            content_reference=f"validation-periodic-report:{row.id}")
        db.session.commit()
    except SignatureAuthenticationError as exc:
        db.session.rollback()
        raise APIError(401, "authentication", str(exc)) from exc
    return jsonify(signature_json(signature)), 201


@tm_api_bp.get("/validation/restore-reports")
@tm_api_required
def api_validation_restore_reports():
    _require_audit_admin()
    query = ValidationRestoreReport.query.order_by(
        ValidationRestoreReport.restored_at.desc(),
        ValidationRestoreReport.id.desc())
    from ..validation_svc import restore_report_content
    return paginated(query, restore_report_content)


@tm_api_bp.get("/validation/restore-reports/<report_id>")
@tm_api_required
def api_validation_restore_report_get(report_id):
    _require_audit_admin()
    from ..validation_svc import restore_report_content
    row = db.session.get(ValidationRestoreReport, report_id or "")
    if row is None:
        raise APIError(404, "not_found", "restore evidence report not found")
    return jsonify(restore_report_content(row))


@tm_api_bp.get("/validation/pack")
@tm_api_required
def api_validation_pack_index():
    _require_audit_admin()
    from ..validation_svc import validation_pack_index
    return jsonify(items=validation_pack_index(),
                   generated=["generated-event-catalogue.md",
                              "generated-test-traceability.md"])


@tm_api_bp.get("/audit/events")
@tm_api_required
def api_audit_events_list():
    """Read the installation audit trail with administrator-only parity."""
    _require_audit_admin()
    page, per_page = pagination_args()
    sort, direction = _audit_sort_request()
    rows, total = paginate_audit_query(
        _filtered_audit_query(), page, per_page, sort, direction)
    pages = (total + per_page - 1) // per_page if total else 0
    response = jsonify(items=[_audit_event_json(row) for row in rows],
                       pagination={"page": page, "per_page": per_page,
                                   "total": total, "pages": pages})
    filter_bits = ",".join(sorted(
        key for key in ("q", "event_code", "project_id", "outcome", "source",
                        "request_id", "object_type", "object_id", "actor",
                        "from", "to") if request.args.get(key)))
    _audit_read(filter_bits)
    return response


@tm_api_bp.get("/audit/events/<int:event_id>")
@tm_api_required
def api_audit_event_get(event_id):
    _require_audit_admin()
    row = db.session.get(AuditEvent, event_id)
    if row is None:
        raise APIError(404, "not_found", "audit event not found")
    payload = _audit_event_json(row, detail=True)
    _audit_read(f"id:{event_id}")
    return jsonify(payload)


@tm_api_bp.get("/audit/catalogue")
@tm_api_required
def api_audit_catalogue():
    """Return the fixed documented audit-event catalogue."""
    _require_audit_admin()
    from ..audit_catalogue import catalogue_rows
    rows = catalogue_rows()
    _audit_read("catalogue")
    return jsonify(items=rows, total=len(rows))


@tm_api_bp.get(AUDIT_REASON_POLICIES_PATH)
@tm_api_required
def api_audit_reason_policies():
    _require_audit_admin()
    from ..audit_catalogue import BASE_MANDATORY_REASON_CODES
    rows = AuditReasonPolicy.query.order_by(AuditReasonPolicy.event_code).all()
    _audit_read("reason-policies")
    return jsonify(
        mandatory_baseline=sorted(BASE_MANDATORY_REASON_CODES),
        administrator_added=[row.event_code for row in rows])


@tm_api_bp.post(AUDIT_REASON_POLICIES_PATH)
@tm_api_required
def api_audit_reason_policy_save():
    """Administrator-extension reason policy with one atomic audit row."""
    _require_audit_admin()
    from ..audit_catalogue import valid_catalogue_code
    from ..audit_foundation import require_valid_reason, write_audit_record
    data = json_body()
    action = str(data.get("action") or "").strip()
    code = str(data.get("event_code") or "").strip()
    if action not in {"add", "remove"} or not valid_catalogue_code(code):
        raise APIError(400, "validation",
                       "action must be add/remove and event_code must be in the audit catalogue")
    try:
        reason = require_valid_reason(
            "audit.configuration_changed", data.get("reason"))
    except AuditReasonRequired as exc:
        raise APIError(400, "validation", str(exc)) from exc
    row = db.session.get(AuditReasonPolicy, code)
    if action == "add":
        if row is None:
            row = AuditReasonPolicy(event_code=code,
                                    created_by_user_id=current_api_user().id)
            db.session.add(row)
        change = {"event_code": {"old": "", "new": code}}
        detail = f"mandatory reason added for {code}"
    else:
        if row is None:
            raise APIError(404, "not_found",
                           "that event code is not an administrator-added policy")
        db.session.delete(row)
        change = {"event_code": {"old": code, "new": ""}}
        detail = f"mandatory reason addition removed for {code}"
    write_audit_record(
        current_api_user().username, "audit.configuration", detail,
        actor_user=current_api_user(), event_code="audit.configuration_changed",
        object_type="audit_configuration", object_id="mandatory-reasons",
        reason=reason, changes=change, enforce_reason=True)
    db.session.commit()
    return api_audit_reason_policies()


@tm_api_bp.get("/audit/integrity")
@tm_api_required
def api_audit_integrity_status():
    """Audit-chain integrity, latest seal and anchoring status."""
    _require_audit_admin()
    from ..audit_integrity import integrity_status
    _audit_read("integrity-status")
    return jsonify(integrity_status())


@tm_api_bp.get("/audit/integrity/seals")
@tm_api_required
def api_audit_integrity_seals():
    """List immutable audit-chain seals in reverse creation order."""
    _require_audit_admin()
    from ..audit_integrity import seal_json
    query = AuditSeal.query.order_by(AuditSeal.id.desc())
    response = paginated(query, seal_json)
    _audit_read("integrity-seals")
    return response


@tm_api_bp.post("/audit/integrity/seals")
@tm_api_required
def api_audit_integrity_seal_create():
    """Write an on-demand audit-chain seal and external anchor."""
    _require_audit_admin()
    from ..audit_integrity import create_audit_seal, seal_json
    try:
        row = create_audit_seal(
            seal_type="on_demand", actor_user=current_api_user(),
            actor_key=current_api_user().username, commit=True)
    except Exception as exc:
        db.session.rollback()
        raise APIError(500, "seal_failed",
                       f"audit seal could not be written: {exc}") from exc
    return jsonify(seal_json(row)), 201


@tm_api_bp.get("/audit/integrity/verifications")
@tm_api_required
def api_audit_integrity_verifications():
    """List completed audit-chain verification reports."""
    _require_audit_capability(AUDIT_INTEGRITY_RUN_CAPABILITY)
    from ..audit_integrity import verification_json
    query = AuditIntegrityRun.query.order_by(
        AuditIntegrityRun.finished_at.desc(), AuditIntegrityRun.id.desc())
    response = paginated(query, verification_json)
    _audit_read("integrity-verifications")
    return response


@tm_api_bp.post("/audit/integrity/verifications")
@tm_api_required
def api_audit_integrity_verify_start():
    """Start a non-blocking on-demand audit-chain verification."""
    _require_audit_capability(AUDIT_INTEGRITY_RUN_CAPABILITY)
    from ..audit_integrity import start_integrity_verification
    run_id, started = start_integrity_verification(
        current_app._get_current_object(), trigger_source="manual",
        actor_user_id=current_api_user().id,
        actor_key=current_api_user().username)
    return jsonify({"id": run_id, "status": "running",
                    "started": bool(started)}), 202


@tm_api_bp.get("/audit/integrity/verifications/<run_id>")
@tm_api_required
def api_audit_integrity_verification_get(run_id):
    """Read one running or completed audit-chain verification report."""
    _require_audit_capability(AUDIT_INTEGRITY_RUN_CAPABILITY)
    from ..audit_integrity import running_verification, verification_json
    row = db.session.get(AuditIntegrityRun, run_id)
    if row is not None:
        _audit_read(f"integrity-verification:{run_id}")
        return jsonify(verification_json(row))
    state = running_verification(run_id)
    if state is not None:
        return jsonify({"id": run_id, **state})
    raise APIError(404, "not_found", "audit integrity verification not found")


@tm_api_bp.post("/audit/integrity/config")
@tm_api_required
def api_audit_integrity_config_save():
    """Configure the separate file path used for external seal anchoring."""
    _require_audit_admin()
    from pathlib import Path
    from .. import settings as settings_mod
    from ..audit_foundation import require_valid_reason
    data = json_body()
    path = str(data.get("external_file_path") or "").strip()
    if path and not Path(path).is_absolute():
        raise APIError(400, "validation",
                       "external_file_path must be empty or an absolute file path")
    try:
        reason = require_valid_reason(
            audit_events.AUDIT_EVENT_SETTINGS_STORAGE_CHANGED,
            data.get("reason"))
    except AuditReasonRequired as exc:
        raise APIError(400, "validation", str(exc)) from exc
    old = str(settings_mod.get("audit_seal_external_path", "") or "")
    settings_mod.set("audit_seal_external_path", path)
    write_audit_record(
        current_api_user().username, "settings.storage",
        "audit external seal anchoring configured",
        actor_user=current_api_user(),
        event_code=audit_events.AUDIT_EVENT_SETTINGS_STORAGE_CHANGED,
        object_type="audit_configuration", object_id="external-seal-anchor",
        reason=reason, enforce_reason=True,
        changes={"external_file_path": {"old": old, "new": path}})
    db.session.commit()
    from ..audit_integrity import integrity_status
    return jsonify(integrity_status())



# ---------- audit review, coverage, exceptions and record history ----------


def _require_audit_capability(capability: str):
    if not audit_governance_capable(current_api_user(), capability):
        raise APIError(403, "permission",
                       "the token owner does not have the required audit capability")


def _audit_review_json(row: AuditReview, detail=False):
    payload = {
        "id": row.id, "status": row.status,
        "scope_start": iso(row.scope_start), "scope_end": iso(row.scope_end),
        "project_id": row.project_id, "plan_id": row.plan_id,
        "build_id": row.build_id, "event_category": row.event_category,
        "critical_only": bool(row.critical_only),
        "critical_filters": json.loads(row.critical_filters or "[]"),
        "result": row.result, "comment": row.comment,
        "procedure_reference": row.procedure_reference,
        "entry_count": row.entry_count,
        "signed_entry_count": row.signed_entry_count,
        "own_entry_count": row.own_entry_count,
        "created_by": row.created_by, "created_at": iso(row.created_at),
        "completed_by": row.completed_by,
        "completed_at": iso(row.completed_at),
        "signature_id": row.signature_id,
    }
    if detail:
        payload["signature"] = (signature_json(row.signature)
                                if row.signature is not None else None)
    return payload


def _audit_exception_json(row: AuditException):
    return {
        "id": row.id, "audit_event_id": row.audit_event_id,
        "review_id": row.review_id, "comment": row.comment,
        "status": row.status, "owner_user_id": row.owner_user_id,
        "owner_username": row.owner_username,
        "flagged_by": row.flagged_by, "flagged_at": iso(row.flagged_at),
        "resolution_comment": row.resolution_comment,
        "resolved_by": row.resolved_by, "resolved_at": iso(row.resolved_at),
        "resolution_signature_id": row.resolution_signature_id,
    }


def _audit_review_or_404(review_id):
    row = db.session.get(AuditReview, review_id or "")
    if row is None:
        raise APIError(404, "not_found", "audit review not found")
    return row


def _audit_exception_or_404(exception_id):
    row = db.session.get(AuditException, exception_id or "")
    if row is None:
        raise APIError(404, "not_found", "audit exception not found")
    return row


def _review_scope_payload(data):
    from ..audit_review import parse_datetime
    return {
        "scope_start": parse_datetime(data.get("scope_start"), "scope_start"),
        "scope_end": parse_datetime(data.get("scope_end"), "scope_end", end=True),
        "project_id": str(data.get("project_id") or ""),
        "plan_id": str(data.get("plan_id") or ""),
        "build_id": str(data.get("build_id") or ""),
        "event_category": str(data.get("event_category") or ""),
        "critical_only": bool(data.get("critical_only", False)),
        "critical_filters": (data.get("critical_filters")
                                  if "critical_filters" in data else None),
        "comment": str(data.get("comment") or ""),
    }


@tm_api_bp.get(AUDIT_REVIEWS_PATH)
@tm_api_required
def api_audit_reviews_list():
    """List scoped audit reviews visible to authorised reviewers."""
    _require_audit_capability(AUDIT_REVIEW_CAPABILITY)
    query = AuditReview.query.order_by(AuditReview.created_at.desc(),
                                       AuditReview.id.desc())
    status = (request.args.get("status") or "").strip()
    if status:
        query = query.filter_by(status=status)
    return paginated(query, _audit_review_json)


@tm_api_bp.post(AUDIT_REVIEWS_PATH)
@tm_api_required
def api_audit_review_create():
    """Create a scoped audit review; completion remains a separate signed action."""
    _require_audit_capability(AUDIT_REVIEW_CAPABILITY)
    from ..audit_review import AuditReviewError, create_review
    data = json_body()
    try:
        review = create_review(current_api_user(), **_review_scope_payload(data))
    except AuditReviewError as exc:
        db.session.rollback()
        raise APIError(400, "validation", str(exc)) from exc
    db.session.commit()
    return jsonify(_audit_review_json(review, detail=True)), 201


@tm_api_bp.get("/audit/reviews/<review_id>")
@tm_api_required
def api_audit_review_get(review_id):
    """Read one audit review with its completion/signature state."""
    _require_audit_capability(AUDIT_REVIEW_CAPABILITY)
    return jsonify(_audit_review_json(_audit_review_or_404(review_id),
                                      detail=True))


@tm_api_bp.get("/audit/reviews/<review_id>/entries")
@tm_api_required
def api_audit_review_entries(review_id):
    """List audit entries in one review scope in time order."""
    _require_audit_capability(AUDIT_REVIEW_CAPABILITY)
    from ..audit_review import review_scope_query
    review = _audit_review_or_404(review_id)
    query = review_scope_query(review).order_by(
        AuditEvent.occurred_at, AuditEvent.id)
    return paginated(query, _audit_event_json)


@tm_api_bp.post("/audit/reviews/<review_id>/exceptions")
@tm_api_required
def api_audit_exception_create(review_id):
    """Flag one in-scope audit entry as an exception with a comment."""
    _require_audit_capability(AUDIT_REVIEW_CAPABILITY)
    from ..audit_review import AuditReviewError, flag_exception
    review = _audit_review_or_404(review_id)
    data = json_body()
    try:
        exception = flag_exception(
            current_api_user(), review, int(data.get("audit_event_id") or 0),
            comment=str(data.get("comment") or ""),
            owner_username=str(data.get("owner_username") or ""))
    except (TypeError, ValueError) as exc:
        db.session.rollback()
        raise APIError(400, "validation", str(exc)) from exc
    db.session.commit()
    return jsonify(_audit_exception_json(exception)), 201


@tm_api_bp.post("/audit/reviews/<review_id>/complete")
@tm_api_required
def api_audit_review_complete(review_id):
    """Complete an audit review with the mandatory Reviewed electronic signature."""
    _require_audit_capability(AUDIT_REVIEW_CAPABILITY)
    from ..audit_review import AuditReviewError, complete_review
    review = _audit_review_or_404(review_id)
    data = json_body()
    auth = _api_signature_auth(None, "audit_review_completion",
                               object_type="audit_review", object_id=review.id)
    try:
        complete_review(
            current_api_user(), review,
            result=str(data.get("result") or ""), auth=auth,
            comment=signature_comment(data))
    except AuditReviewError as exc:
        db.session.rollback()
        raise APIError(400, "validation", str(exc)) from exc
    db.session.commit()
    return jsonify(_audit_review_json(review, detail=True))


@tm_api_bp.get("/audit/exceptions")
@tm_api_required
def api_audit_exceptions_list():
    """List the audit-exception register with status filtering."""
    _require_audit_capability("audit.exceptions.resolve")
    query = AuditException.query.order_by(
        AuditException.status, AuditException.flagged_at.desc())
    status = (request.args.get("status") or "").strip()
    if status:
        query = query.filter_by(status=status)
    return paginated(query, _audit_exception_json)


@tm_api_bp.post("/audit/exceptions/<exception_id>/resolve")
@tm_api_required
def api_audit_exception_resolve(exception_id):
    """Resolve an exception with a comment and mandatory signature."""
    _require_audit_capability("audit.exceptions.resolve")
    from ..audit_review import AuditReviewError, resolve_exception
    exception = _audit_exception_or_404(exception_id)
    data = json_body()
    auth = _api_signature_auth(None, "audit_exception_resolution",
                               object_type="audit_exception",
                               object_id=exception.id)
    try:
        resolve_exception(
            current_api_user(), exception,
            resolution_comment=str(data.get("resolution_comment") or ""),
            auth=auth, signature_comment=signature_comment(data))
    except AuditReviewError as exc:
        db.session.rollback()
        raise APIError(400, "validation", str(exc)) from exc
    db.session.commit()
    return jsonify(_audit_exception_json(exception))


@tm_api_bp.get(AUDIT_REVIEW_SETTINGS_PATH)
@tm_api_required
def api_audit_review_settings_get():
    """Read audit-review procedure, alarm limit and saved critical filters."""
    _require_audit_admin()
    from ..audit_review import review_settings
    return jsonify(review_settings())


@tm_api_bp.put(AUDIT_REVIEW_SETTINGS_PATH)
@tm_api_required
def api_audit_review_settings_save():
    """Administrator-only audit-review settings update with mandatory reason."""
    _require_audit_admin()
    from ..audit_review import AuditReviewError, save_review_settings
    data = json_body()
    try:
        values = save_review_settings(
            procedure_reference=str(data.get("procedure_reference") or ""),
            alarm_age_days=data.get("alarm_age_days"),
            critical_filters=data.get("critical_filters") or [],
            actor=current_api_user(), reason=data.get("reason") or "")
    except (AuditReviewError, AuditReasonRequired) as exc:
        db.session.rollback()
        raise APIError(400, "validation", str(exc)) from exc
    db.session.commit()
    return jsonify(values)


@tm_api_bp.get("/audit/coverage")
@tm_api_required
def api_audit_coverage():
    """Read unreviewed audit coverage periods and oldest-entry age."""
    _require_audit_capability(AUDIT_REVIEW_CAPABILITY)
    from ..audit_review import coverage_summary
    return jsonify(coverage_summary())


@tm_api_bp.get("/projects/<project_id>/records/<object_type>/<object_id>/audit-history")
@tm_api_required
def api_record_audit_history(project_id, object_type, object_id):
    """Read project-member-visible audit history for a record and its children."""
    from ..audit_review import AuditReviewError, record_history_query
    project = project_or_404(project_id)
    filters = {key: request.args.get(key, "") for key in
               ("actor", "event_code", "outcome", "source", "request_id",
                "from", "to", "order")}
    try:
        target, query = record_history_query(project, object_type, object_id,
                                             filters)
    except AuditReviewError as exc:
        raise APIError(400, "validation", str(exc)) from exc
    if target is None:
        raise APIError(404, "not_found", "record not found")
    response = paginated(query, _audit_event_json)
    payload = response.get_json()
    payload["record"] = {"type": target["kind"], "id": object_id,
                         "label": target["label"],
                         "child_object_ids": target["object_ids"]}
    return jsonify(payload)


@tm_api_bp.post("/audit/exports")
@tm_api_required
def api_audit_export_create():
    """Create an audit export as CSV, JSON or PDF through the bounded export engine."""
    _require_audit_capability(AUDIT_EXPORT_CAPABILITY)
    from .. import logexport
    data = json_body() if request.data else {}
    export_format = str(data.get("format") or "csv").lower()
    filters = data.get("filters") or {}
    if not isinstance(filters, dict):
        raise APIError(400, "validation", "filters must be an object")
    # API callers use the same structured filter names as the audit page;
    # free-text q is accepted but exact indexed fields are the governed path.
    filters = {str(key): str(value) for key, value in filters.items()
               if value not in (None, "")}
    try:
        mode, job, count, cutoff, max_id = logexport.request_export(
            "audit", filters, current_api_user().username,
            tz_name=str(data.get("timezone") or "UTC"), commit=False,
            export_format=export_format)
    except ValueError as exc:
        raise APIError(400, "validation", str(exc)) from exc
    except logexport.TooManyRowsError as exc:
        db.session.rollback()
        raise APIError(409, "too_many_rows", str(exc),
                       {"count": exc.count, "cap": exc.cap}) from exc
    except logexport.BusyError as exc:
        db.session.rollback()
        raise APIError(409, "busy", "another large export is still running") from exc
    record_audit(current_api_user().username, "logs.export",
                 f"audit {export_format} export through REST: {count} rows")
    if mode == "job":
        db.session.commit()
        logexport.start_export_job(job.id)
        return jsonify({"mode": "job", "job_id": job.id,
                        "row_count": count, "format": export_format}), 202
    app = current_app._get_current_object()
    filename = logexport.export_filename("audit", "inline", cutoff,
                                         export_format)
    if export_format == "json":
        db.session.commit()
        return current_app.response_class(
            logexport.stream_json(app, "audit", filters, cutoff, max_id,
                                  username=current_api_user().username),
            mimetype="application/json; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename={filename}"})
    if export_format == "pdf":
        content, _rows, file_hash = logexport.audit_pdf_export(
            app, filters, cutoff, max_id,
            username=current_api_user().username)
        record_audit(current_api_user().username, "logs.export.completed",
                     f"audit pdf export completed: canonical sha256 {file_hash}",
                     object_type="audit_export", object_id="inline",
                     content_hash=file_hash)
        db.session.commit()
        return current_app.response_class(
            content, mimetype="application/pdf",
            headers={"Content-Disposition": f"attachment; filename={filename}"})
    db.session.commit()
    return current_app.response_class(
        logexport.stream_csv(app, "audit", filters, cutoff, max_id,
                             username=current_api_user().username),
        mimetype=CSV_EXPORT_MIMETYPE,
        headers={"Content-Disposition": f"attachment; filename={filename}"})


@tm_api_bp.get("/audit/exports/<job_id>")
@tm_api_required
def api_audit_export_job(job_id):
    """Read one audit export job owned by the caller (or any job as admin)."""
    _require_audit_capability(AUDIT_EXPORT_CAPABILITY)
    from ..logexport import get_job
    job = get_job(job_id)
    if job is None or job.kind != "audit":
        raise APIError(404, "not_found", AUDIT_EXPORT_JOB_NOT_FOUND_MESSAGE)
    if job.created_by != current_api_user().username and \
            not getattr(current_api_user(), "is_admin", False):
        raise APIError(404, "not_found", AUDIT_EXPORT_JOB_NOT_FOUND_MESSAGE)
    return jsonify({"id": job.id, "status": job.status,
                    "row_count": job.row_count, "format": job.format,
                    "error": job.error,
                    "created_at": iso(job.created_at),
                    "expires_at": iso(job.expires_at)})


@tm_api_bp.get("/audit/exports/<job_id>/download")
@tm_api_required
def api_audit_export_download(job_id):
    """Download a completed caller-owned audit export file."""
    _require_audit_capability(AUDIT_EXPORT_CAPABILITY)
    from ..logexport import get_job, job_file, purge_expired
    purge_expired()
    job = get_job(job_id)
    if job is None or job.kind != "audit" or (
            job.created_by != current_api_user().username
            and not getattr(current_api_user(), "is_admin", False)):
        raise APIError(404, "not_found", AUDIT_EXPORT_JOB_NOT_FOUND_MESSAGE)
    if job.status != "done":
        raise APIError(409, "conflict", "audit export is not complete")
    path = job_file(job)
    if path is None:
        raise APIError(404, "not_found", "audit export file expired")
    record_audit(current_api_user().username, "logs.export.download",
                 f"audit export {job.id[:8]} downloaded through REST")
    db.session.commit()
    mimetype = {"csv": "text/csv", "json": "application/json",
                "pdf": "application/pdf"}.get(job.format, "text/csv")
    return send_file(path, mimetype=mimetype, as_attachment=True,
                     download_name=job.file_name)


# ---------- operational log (Delta-3 GX-LOG) ----------


def _operational_log_read(filters_description=""):
    detail = "operational log read through REST"
    if filters_description:
        detail += f"; filters: {filters_description}"[:180]
    record_audit(current_api_user().username, "page.logs", detail,
                 actor_user=current_api_user(), object_type="operational_log")


def _filtered_operational_log_query():
    from .. import logs
    filters = {
        "severity": request.args.get("severity") or None,
        "component": request.args.get("component") or None,
        "category": request.args.get("category") or None,
        "project_id": request.args.get("project_id") or None,
        "execution_id": request.args.get("execution_id") or None,
        "worker_id": request.args.get("worker_id") or None,
        "correlation_id": (request.args.get("correlation_id") or
                           request.args.get("request_id") or None),
        "event_code": request.args.get("event_code") or None,
        "outcome": request.args.get("outcome") or None,
        "q": request.args.get("q") or None,
    }
    start = _audit_date_bound((request.args.get("from") or "").strip())
    end = _audit_date_bound((request.args.get("to") or "").strip(), end=True)
    if start is not None:
        filters["since"] = start
    if end is not None:
        filters["until"] = end
    return logs.query(filters)


def _operational_export_filters(raw) -> dict:
    """Validate REST operational-export filters using the public event-filter names."""
    if not isinstance(raw, dict):
        raise APIError(400, "validation", "filters must be an object")
    allowed = {"q", "severity", "component", "category", "project_id",
               "execution_id", "worker_id", "correlation_id", "request_id",
               "event_code", "outcome", "from", "to"}
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise APIError(400, "validation",
                       "unknown operational-log export filter(s): " + ", ".join(unknown))
    filters = {}
    for key in ("q", "severity", "component", "category", "project_id",
                "execution_id", "worker_id", "event_code", "outcome"):
        value = raw.get(key)
        if value not in (None, ""):
            filters[key] = str(value)
    correlation = raw.get("correlation_id", raw.get("request_id"))
    if correlation not in (None, ""):
        filters["correlation_id"] = str(correlation)
    start = _audit_date_bound(str(raw.get("from") or "").strip())
    end = _audit_date_bound(str(raw.get("to") or "").strip(), end=True)
    if start is not None:
        filters["since"] = start
    if end is not None:
        filters["until"] = end
    return filters


def _operational_export_job_json(job) -> dict:
    return {"id": job.id, "status": job.status,
            "row_count": job.row_count, "format": job.format,
            "error": job.error,
            "created_at": iso(job.created_at),
            "expires_at": iso(job.expires_at)}


def _operational_archive_json(row):
    return {
        "id": row.id,
        "created_at": iso(row.created_at),
        "category": row.category,
        "format_version": row.format_version,
        "first_sequence": row.first_sequence,
        "last_sequence": row.last_sequence,
        "first_row_id": row.first_row_id,
        "last_row_id": row.last_row_id,
        "row_ids_csv": row.row_ids_csv,
        "row_count": row.row_count,
        "first_occurred_at": iso(row.first_occurred_at),
        "last_occurred_at": iso(row.last_occurred_at),
        "first_chain_hash": row.first_chain_hash,
        "last_chain_hash": row.last_chain_hash,
        "data_path": row.data_path,
        "manifest_path": row.manifest_path,
        "data_sha256": row.data_sha256,
        "manifest_sha256": row.manifest_sha256,
        "status": row.status,
        "verification_error": row.verification_error,
    }


def _operational_retention_json():
    from ..op_log_retention import retention_status
    state = retention_status()
    policies = {}
    for category, row in state["policies"].items():
        policies[category] = {
            "retention_days": row["retention_days"],
            "floor_days": row["floor_days"],
            "effective_retention_days": row["effective_retention_days"],
            "reviewed": row["reviewed"],
            "updated_at": iso(row["updated_at"]),
            "updated_by_key": row["updated_by_key"],
        }
    payload = {
        "policies": policies,
        "review_pending": state["review_pending"],
        "legal_hold_enabled": state["legal_hold_enabled"],
        "archive_root": state["archive_root"],
        "archive_path_configured": state["archive_path_configured"],
        "archive_count": state["archive_count"],
        "failure_count": state["failure_count"],
        "latest_archive": (_operational_archive_json(state["latest_archive"])
                           if state["latest_archive"] is not None else None),
        "latest_failure": (_operational_archive_json(state["latest_failure"])
                           if state["latest_failure"] is not None else None),
    }
    hold = state["legal_hold"]
    payload["legal_hold"] = None if hold is None else {
        "enabled": bool(hold.enabled), "updated_at": iso(hold.updated_at),
        "updated_by_user_id": hold.updated_by_user_id,
        "updated_by_key": hold.updated_by_key,
        "reason": hold.reason,
    }
    return payload


def _emit_operational_config_event(message: str, code: str,
                                   severity: str = "info") -> None:
    try:
        from .. import logs
        logs.emit("system", message, severity=severity, category="config",
                  source="api", event_code=code)
    except Exception:
        pass


@tm_api_bp.get(OPERATIONAL_LOG_EVENTS_PATH)
@tm_api_required
def api_operational_log_events():
    """Read enriched operational-log events with administrator-only parity."""
    _require_audit_admin()
    from ..logs import serialize_row
    query = _filtered_operational_log_query()
    response = paginated(query, serialize_row)
    filter_bits = ",".join(sorted(
        key for key in ("q", "severity", "component", "category", "project_id",
                        "execution_id", "worker_id", "correlation_id",
                        "request_id", "event_code", "outcome", "from", "to")
        if request.args.get(key)))
    _operational_log_read(filter_bits)
    return response


@tm_api_bp.post("/operational-log/exports")
@tm_api_required
def api_operational_log_export_create():
    """Create an operational-log export as CSV or open JSON Lines."""
    _require_audit_capability(AUDIT_EXPORT_CAPABILITY)
    from .. import logexport
    data = json_body() if request.data else {}
    export_format = str(data.get("format") or "csv").lower()
    if export_format not in {"csv", "jsonl"}:
        raise APIError(400, "validation",
                       "operational-log export format must be csv or jsonl")
    raw_filters = data.get("filters")
    filters = _operational_export_filters(
        {} if raw_filters is None else raw_filters)
    try:
        mode, job, count, cutoff, max_id = logexport.request_export(
            "operational", filters, current_api_user().username,
            tz_name=str(data.get("timezone") or "UTC"), commit=False,
            export_format=export_format)
    except ValueError as exc:
        raise APIError(400, "validation", str(exc)) from exc
    except logexport.TooManyRowsError as exc:
        db.session.rollback()
        raise APIError(409, "too_many_rows", str(exc),
                       {"count": exc.count, "cap": exc.cap}) from exc
    except logexport.BusyError as exc:
        db.session.rollback()
        raise APIError(409, "busy", "another large export is still running") from exc
    record_audit(current_api_user().username, "logs.export",
                 f"operational {export_format} export through REST: {count} rows")
    if mode == "job":
        db.session.commit()
        logexport.start_export_job(job.id)
        return jsonify({"mode": "job", "job_id": job.id,
                        "row_count": count, "format": export_format}), 202
    app = current_app._get_current_object()
    filename = logexport.export_filename(
        "operational", "inline", cutoff, export_format)
    db.session.commit()
    if export_format == "jsonl":
        return current_app.response_class(
            logexport.stream_jsonl(app, "operational", filters, cutoff, max_id,
                                   tz_name=str(data.get("timezone") or "UTC")),
            mimetype="application/x-ndjson",
            headers={"Content-Disposition": f"attachment; filename={filename}"})
    return current_app.response_class(
        logexport.stream_csv(app, "operational", filters, cutoff, max_id,
                             tz_name=str(data.get("timezone") or "UTC")),
        mimetype=CSV_EXPORT_MIMETYPE,
        headers={"Content-Disposition": f"attachment; filename={filename}"})


@tm_api_bp.get("/operational-log/exports/<job_id>")
@tm_api_required
def api_operational_log_export_job(job_id):
    """Read one operational-log export job owned by the caller (or any job as admin)."""
    _require_audit_capability(AUDIT_EXPORT_CAPABILITY)
    from ..logexport import get_job
    job = get_job(job_id)
    if job is None or job.kind != "operational" or (
            job.created_by != current_api_user().username
            and not getattr(current_api_user(), "is_admin", False)):
        raise APIError(404, "not_found", OPERATIONAL_EXPORT_JOB_NOT_FOUND_MESSAGE)
    return jsonify(_operational_export_job_json(job))


@tm_api_bp.get("/operational-log/exports/<job_id>/download")
@tm_api_required
def api_operational_log_export_download(job_id):
    """Download a completed caller-owned operational-log export file."""
    _require_audit_capability(AUDIT_EXPORT_CAPABILITY)
    from ..logexport import get_job, job_file, purge_expired
    purge_expired()
    job = get_job(job_id)
    if job is None or job.kind != "operational" or (
            job.created_by != current_api_user().username
            and not getattr(current_api_user(), "is_admin", False)):
        raise APIError(404, "not_found", OPERATIONAL_EXPORT_JOB_NOT_FOUND_MESSAGE)
    if job.status != "done":
        raise APIError(409, "conflict", "operational-log export is not complete")
    path = job_file(job)
    if path is None:
        raise APIError(404, "not_found", "operational-log export file expired")
    record_audit(current_api_user().username, "logs.export.download",
                 f"operational export {job.id[:8]} downloaded through REST")
    db.session.commit()
    mimetype = ("application/x-ndjson" if job.format == "jsonl"
                else CSV_EXPORT_MIMETYPE)
    return send_file(path, mimetype=mimetype, as_attachment=True,
                     download_name=job.file_name)


@tm_api_bp.get("/operational-log/integrity")
@tm_api_required
def api_operational_log_integrity():
    """Latest persisted operational-chain verification, seals and anchoring."""
    _require_audit_capability(AUDIT_INTEGRITY_RUN_CAPABILITY)
    from ..op_log_integrity import operational_integrity_status
    _operational_log_read("integrity-status")
    return jsonify(operational_integrity_status())


@tm_api_bp.get("/operational-log/integrity/seals")
@tm_api_required
def api_operational_log_integrity_seals():
    """List immutable operational category-chain seals."""
    _require_audit_admin()
    from ..logs import OperationalLogSeal
    from ..op_log_integrity import seal_json
    query = OperationalLogSeal.query.order_by(OperationalLogSeal.id.desc())
    response = paginated(query, seal_json)
    _operational_log_read("integrity-seals")
    return response


@tm_api_bp.post("/operational-log/integrity/seals")
@tm_api_required
def api_operational_log_integrity_seal_create():
    """Write on-demand seals for every operational category chain."""
    _require_audit_admin()
    from ..op_log_integrity import create_operational_log_seals, seal_json
    try:
        rows = create_operational_log_seals(
            seal_type="on_demand", actor_user=current_api_user(),
            actor_key=current_api_user().username, source="api", commit=True)
    except Exception as exc:
        db.session.rollback()
        raise APIError(500, "seal_failed",
                       f"operational-log seal could not be written: {exc}") from exc
    if not rows:
        raise APIError(409, "no_chain_records",
                       "no operational-log chain records exist to seal yet")
    return jsonify({"items": [seal_json(row) for row in rows]}), 201


@tm_api_bp.get("/operational-log/integrity/verifications")
@tm_api_required
def api_operational_log_integrity_verifications():
    """List completed operational-chain verification reports."""
    _require_audit_capability(AUDIT_INTEGRITY_RUN_CAPABILITY)
    from ..logs import OperationalLogIntegrityRun
    from ..op_log_integrity import verification_json
    query = OperationalLogIntegrityRun.query.order_by(
        OperationalLogIntegrityRun.finished_at.desc(),
        OperationalLogIntegrityRun.id.desc())
    response = paginated(query, verification_json)
    _operational_log_read("integrity-verifications")
    return response


@tm_api_bp.post("/operational-log/integrity/verifications")
@tm_api_required
def api_operational_log_integrity_verify_start():
    """Start a non-blocking on-demand operational-chain verification."""
    _require_audit_capability(AUDIT_INTEGRITY_RUN_CAPABILITY)
    from ..op_log_integrity import start_operational_integrity_verification
    run_id, started = start_operational_integrity_verification(
        current_app._get_current_object(), trigger_source="manual",
        actor_user_id=current_api_user().id,
        actor_key=current_api_user().username)
    return jsonify({"id": run_id, "status": "running",
                    "started": bool(started)}), 202


@tm_api_bp.get("/operational-log/integrity/verifications/<run_id>")
@tm_api_required
def api_operational_log_integrity_verification_get(run_id):
    """Read one running or completed operational-chain verification report."""
    _require_audit_capability(AUDIT_INTEGRITY_RUN_CAPABILITY)
    from ..logs import OperationalLogIntegrityRun
    from ..op_log_integrity import running_verification, verification_json
    row = db.session.get(OperationalLogIntegrityRun, run_id)
    if row is not None:
        _operational_log_read(f"integrity-verification:{run_id}")
        return jsonify(verification_json(row))
    state = running_verification(run_id)
    if state is not None:
        return jsonify({"id": run_id, **state})
    raise APIError(404, "not_found",
                   "operational-log integrity verification not found")


@tm_api_bp.route(OPERATIONAL_LOG_RETENTION_PATH, methods=["GET", "POST", "PUT"])
@tm_api_required
def api_operational_log_retention():
    """Read or save operational-log per-category retention configuration."""
    _require_audit_admin()
    if request.method == "GET":
        return jsonify(_operational_retention_json())
    from ..op_log_retention import save_retention_configuration
    data = json_body()
    raw_policies = data.get("policies", data.get("retention_days", {}))
    if not isinstance(raw_policies, dict):
        raise APIError(400, "validation", "policies must be an object")
    values = {}
    for category, value in raw_policies.items():
        if isinstance(value, dict):
            value = value.get("retention_days")
        values[category] = value
    try:
        save_retention_configuration(
            values, data.get("archive_path", ""),
            actor_key=current_api_user().username,
            actor_user=current_api_user(), reason=data.get("reason", ""),
            source="api")
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        raise APIError(400, "validation", str(exc)) from exc
    _emit_operational_config_event(
        "Operational-log retention configuration saved through REST",
        "operational.config_event")
    return jsonify(_operational_retention_json())


@tm_api_bp.post(OPERATIONAL_LOG_RETENTION_REVIEW_PATH)
@tm_api_required
def api_operational_log_retention_review():
    """Confirm upgrade-carried operational-log retention configuration."""
    _require_audit_admin()
    from ..op_log_retention import confirm_retention_review
    data = json_body()
    try:
        confirm_retention_review(
            actor_key=current_api_user().username,
            actor_user=current_api_user(), reason=data.get("reason", ""),
            source="api")
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        raise APIError(400, "validation", str(exc)) from exc
    _emit_operational_config_event(
        "Operational-log retention configuration reviewed through REST",
        "operational.config_event")
    return jsonify(_operational_retention_json())


@tm_api_bp.post(OPERATIONAL_LOG_RETENTION_RUN_PATH)
@tm_api_required
def api_operational_log_retention_run():
    """Run one bounded archive-before-removal retention pass."""
    _require_audit_admin()
    from ..op_log_retention import run_retention_once
    summary = run_retention_once(trigger="manual-api")
    return jsonify(summary)


@tm_api_bp.route(OPERATIONAL_LOG_LEGAL_HOLD_PATH, methods=["GET", "POST", "PUT"])
@tm_api_required
def api_operational_log_legal_hold():
    """Read or change the operational-log legal-hold switch."""
    _require_audit_admin()
    if request.method == "GET":
        return jsonify(_operational_retention_json()["legal_hold"] or
                       {"enabled": False})
    from ..op_log_retention import set_legal_hold
    data = json_body()
    if "enabled" not in data or not isinstance(data.get("enabled"), bool):
        raise APIError(400, "validation", "enabled must be a boolean")
    try:
        set_legal_hold(data["enabled"],
                       actor_key=current_api_user().username,
                       actor_user=current_api_user(),
                       reason=data.get("reason", ""), source="api")
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        raise APIError(400, "validation", str(exc)) from exc
    _emit_operational_config_event(
        f"Operational-log legal hold {'enabled' if data['enabled'] else 'disabled'} through REST",
        "operational.legal_hold_changed",
        severity="warning" if data["enabled"] else "info")
    return jsonify(_operational_retention_json()["legal_hold"])


@tm_api_bp.get(OPERATIONAL_LOG_ARCHIVES_PATH)
@tm_api_required
def api_operational_log_archives():
    """List verified and failed operational/audit archive batches."""
    _require_audit_admin()
    from ..logs import OperationalLogArchive
    query = OperationalLogArchive.query.order_by(
        OperationalLogArchive.created_at.desc(), OperationalLogArchive.id.desc())
    response = paginated(query, _operational_archive_json)
    _operational_log_read("archives")
    return response


@tm_api_bp.get("/operational-log/external-output")
@tm_api_required
def api_operational_log_external_output():
    """Structured-output store-and-forward state and delivery counters."""
    _require_audit_admin()
    from .. import log_output
    state = log_output.status()
    state["last_success_at"] = iso(state.get("last_success_at"))
    return jsonify(state)


@tm_api_bp.get("/time/status")
@tm_api_required
def api_time_status():
    """Server-clock monitoring state, latest comparison and threshold."""
    _require_audit_admin()
    from ..time_monitor import time_status
    return jsonify(time_status())


@tm_api_bp.get("/time/checks")
@tm_api_required
def api_time_checks():
    """List persisted clock-drift comparisons in reverse check order."""
    _require_audit_admin()
    from ..time_monitor import check_json
    query = TimeDriftCheck.query.order_by(
        TimeDriftCheck.checked_at.desc(), TimeDriftCheck.id.desc())
    return paginated(query, check_json)


@tm_api_bp.post("/time/config")
@tm_api_required
def api_time_config_save():
    """Configure the NTP time source and adjustable drift threshold."""
    _require_audit_admin()
    from ..time_monitor import (TimeSourceError, save_time_configuration,
                                time_status)
    data = json_body()
    try:
        save_time_configuration(
            actor_key=current_api_user().username,
            actor_user=current_api_user(),
            source=str(data.get("time_source") or ""),
            threshold_seconds=data.get("drift_threshold_seconds", 5.0),
            reason=str(data.get("reason") or ""))
        db.session.commit()
    except (TimeSourceError, AuditReasonRequired) as exc:
        db.session.rollback()
        raise APIError(400, "validation", str(exc)) from exc
    return jsonify(time_status())


@tm_api_bp.post("/time/checks")
@tm_api_required
def api_time_check_create():
    """Run one on-demand server-clock comparison against the saved source."""
    _require_audit_admin()
    from ..time_monitor import check_json, perform_clock_check
    try:
        row = perform_clock_check(commit=True)
    except Exception as exc:
        db.session.rollback()
        raise APIError(500, "time_check_failed",
                       f"clock check could not be completed: {exc}") from exc
    if row is None:
        raise APIError(400, "time_not_monitored",
                       "time not monitored — configure an NTP time source first")
    return jsonify(check_json(row)), 201


# ---------- installation alarm centre (Delta-3 GX-ALM) ----------


@tm_api_bp.get("/alarms")
@tm_api_required
def api_alarms_list():
    """List current and historical installation alarm state."""
    _require_audit_admin()
    from ..alarms import CONDITION_LABELS, alarm_json, alarm_query
    state = (request.args.get("state") or "").strip()
    condition = (request.args.get("condition") or "").strip()
    if state and state not in ("active", "acknowledged", "resolved"):
        raise APIError(400, "validation", "bad alarm state filter")
    if condition and condition not in CONDITION_LABELS:
        raise APIError(400, "validation", "bad alarm condition filter")
    return paginated(alarm_query(state=state, condition=condition), alarm_json)


@tm_api_bp.post("/alarms/<alarm_id>/acknowledge")
@tm_api_required
def api_alarm_acknowledge(alarm_id):
    """Acknowledge one alarm with mandatory audited comment."""
    _require_audit_admin()
    from ..alarms import AlarmError, acknowledge_alarm, alarm_json
    row = db.session.get(SystemAlarm, alarm_id)
    if row is None:
        raise APIError(404, "not_found", "alarm not found")
    data = json_body()
    try:
        acknowledge_alarm(
            row, comment=str(data.get("comment") or ""),
            actor_key=current_api_user().username,
            actor_user=current_api_user())
        db.session.commit()
    except AlarmError as exc:
        db.session.rollback()
        raise APIError(400, "validation", str(exc)) from exc
    return jsonify(alarm_json(row))


@tm_api_bp.route(ALARM_SETTINGS_PATH, methods=["GET", "POST", "PUT"])
@tm_api_required
def api_alarm_settings():
    """Read or save alarm acknowledgement and detection thresholds."""
    _require_audit_admin()
    from ..alarms import (AlarmConfigurationError, alarm_configuration,
                          save_alarm_configuration)
    if request.method == "GET":
        return jsonify(alarm_configuration())
    data = json_body()
    current = alarm_configuration()
    values = {key: data.get(key, current[key]) for key in current}
    try:
        save_alarm_configuration(
            values, actor_key=current_api_user().username,
            actor_user=current_api_user(),
            reason=str(data.get("reason") or ""))
        db.session.commit()
    except (AlarmConfigurationError, AuditReasonRequired) as exc:
        db.session.rollback()
        raise APIError(400, "validation", str(exc)) from exc
    return jsonify(alarm_configuration())


@tm_api_bp.post("/alarms/evaluate")
@tm_api_required
def api_alarm_evaluate_now():
    """Run one evidence-backed alarm detection pass on demand."""
    _require_audit_admin()
    from ..alarms import evaluate_alarms
    try:
        return jsonify(evaluate_alarms())
    except Exception as exc:
        db.session.rollback()
        raise APIError(500, "alarm_evaluation_failed",
                       f"alarm evaluation failed: {exc}") from exc


@tm_api_bp.post("/users/<int:user_id>/pseudonymise")
@tm_api_required
def api_user_pseudonymise(user_id):
    """Lawful-erasure identity pseudonymisation with administrator parity."""
    _require_audit_admin()
    from ..audit_foundation import pseudonymise_audit_identity
    user = db.session.get(User, user_id)
    if user is None:
        raise APIError(404, "not_found", "user not found")
    data = json_body()
    updated = pseudonymise_audit_identity(
        user, actor_username=current_api_user().username,
        reason=str(data.get("reason") or ""))
    db.session.commit()
    return jsonify(user_id=user.id, pseudonymised=True,
                   deactivated=not user.is_active,
                   identity_snapshots_updated=updated)


# ---------- projects ----------


def _validate_project_payload(data, existing=None):
    name = _text(data, "name", existing.name if existing else "", 255)
    if not name:
        raise APIError(400, "validation", NAME_REQUIRED_MESSAGE)
    return name


@tm_api_bp.get("/projects")
@tm_api_required
def api_projects_list():
    rows = []
    query = TMProject.query.order_by(TMProject.name)
    status = request.args.get("status")
    q = (request.args.get("q") or "").strip().lower()
    include_archived = request.args.get("archived") == "1"
    for project in query.all():
        if not can_view_project(current_api_user(), project):
            continue
        if project.status == TMProjectStatus.ARCHIVED and not include_archived:
            continue
        if status and project.status.value != status:
            continue
        if q and q not in project.name.lower() and q not in project.code.lower():
            continue
        rows.append(project)
    # The permission filter is object-aware and cannot be pushed into SQL
    # portably; paginate after filtering to keep counts truthful.
    page, per_page = pagination_args()
    total = len(rows)
    slice_rows = rows[(page - 1) * per_page:page * per_page]
    return jsonify(items=[project_json(row) for row in slice_rows],
                   pagination={"page": page, "per_page": per_page,
                               "total": total,
                               "pages": (total + per_page - 1) // per_page if total else 0})


@tm_api_bp.post("/projects")
@tm_api_required
def api_project_create():
    if not can(current_api_user(), None, "project.create"):
        raise APIError(403, "permission",
                       "the token owner may not create projects")
    data = json_body()
    name = _validate_project_payload(data)
    code = _text(data, "code", "", 16).upper()
    if not code:
        raise APIError(400, "validation", "code is required")
    import re
    from .. import settings as settings_mod
    try:
        pattern = re.compile(settings_mod.get(
            "tm_project_code_pattern", "^[A-Z0-9]{2,10}$"))
    except re.error:
        pattern = re.compile(r"^[A-Z0-9]{2,10}$")
    if not pattern.match(code):
        raise APIError(400, "validation", "code does not match the configured format")
    clash = TMProject.query.filter(
        TMProject.name == name,
        TMProject.status.in_([TMProjectStatus.ACTIVE,
                              TMProjectStatus.ON_HOLD])).first()
    if clash:
        raise APIError(409, "conflict", "an active project with this name already exists")
    if TMProject.query.filter_by(code=code).first():
        raise APIError(409, "conflict", "project code is already in use")
    status = _enum(TMProjectStatus, data.get("status", "active"), "status")
    if status not in (TMProjectStatus.ACTIVE, TMProjectStatus.ON_HOLD):
        raise APIError(400, "validation", "new projects must be active or on_hold")
    visibility = _enum(TMVisibility, data.get("visibility", "private"), "visibility")
    project = TMProject(
        code=code, name=name, description=_text(data, "description"),
        status=status, visibility=visibility,
        owner=_text(data, "owner", current_api_user().username, 64),
        created_by=current_api_user().username,
        start_date=_date(data.get("start_date"), "start_date"),
        end_date=_date(data.get("end_date"), "end_date"))
    from .models import option_defaults
    defaults = option_defaults()
    for key, _label in PROJECT_OPTIONS:
        setattr(project, key, _bool(data, key, defaults.get(key, True)))
    db.session.add(project)
    db.session.flush()
    db.session.add(TMRequirementSpecification(
        project_id=project.id, title="Requirements",
        scope="Default requirement specification.",
        type=TMRequirementSpecificationType.FUNCTIONAL,
        status=TMRequirementSpecificationStatus.VALID,
        created_by=current_api_user().username))
    db.session.add(TMProjectMember(
        project_id=project.id, user_id=current_api_user().id,
        project_role="test_manager", added_by=current_api_user().username))
    record_audit(current_api_user().username, "tm.api.project.created",
                 f"{project.code} {project.name}")
    return jsonify(project_json(project, detail=True)), 201


@tm_api_bp.get("/projects/<project_id>")
@tm_api_required
def api_project_get(project_id):
    return jsonify(project_json(project_or_404(project_id), detail=True))


def signature_settings_json(project):
    """Project-scoped configurable and always-required signature state."""
    rows = configurable_signature_rows(project)
    return {
        "project_id": project.id,
        "project_code": project.code,
        "options": {row["action"]: row["required"] for row in rows},
        "actions": rows,
        "always_required_actions": always_required_signature_rows(),
    }


def _require_signature_settings_access(project):
    if not can(current_api_user(), project, "project.edit"):
        raise APIError(403, "permission",
                       TOKEN_OWNER_PROJECT_PERMISSION_MESSAGE)


def _signature_settings_values(data):
    raw = data.get("options")
    if not isinstance(raw, dict):
        raise APIError(400, "validation", "options must be an object")
    allowed = set(SIGNABLE_ACTION_CHOICES)
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise APIError(400, "validation",
                       "unknown signature actions: " + ", ".join(unknown))
    missing = sorted(allowed - set(raw))
    if missing:
        raise APIError(400, "validation",
                       "options must include every signature action; missing: "
                       + ", ".join(missing))
    values = {}
    for action in SIGNABLE_ACTION_CHOICES:
        value = raw[action]
        if not isinstance(value, bool):
            raise APIError(400, "validation",
                           f"options.{action} must be a boolean")
        values[action] = value
    return values


@tm_api_bp.get("/projects/<project_id>/settings/signatures")
@tm_api_required
def api_project_signature_settings_get(project_id):
    """Read project electronic-signature requirements and fixed meanings."""
    project = project_or_404(project_id)
    _require_signature_settings_access(project)
    return jsonify(signature_settings_json(project))


@tm_api_bp.put("/projects/<project_id>/settings/signatures")
@tm_api_required
def api_project_signature_settings_save(project_id):
    """Replace project signature requirements with mandatory audited reason."""
    project = project_or_404(project_id)
    _require_signature_settings_access(project)
    if project.is_readonly:
        raise APIError(409, "read_only_project",
                       CLOSED_ARCHIVED_READ_ONLY_MESSAGE)
    data = json_body()
    values = _signature_settings_values(data)
    reason = mandatory_api_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    changes = apply_signature_option_values(project, values)
    _write_configuration_audit(
        current_api_user().username, "tm.api.project.signature_settings",
        f"{project.code}: {len(changes)} signature option(s) changed",
        object_type="project", object_id=project.id, project_id=project.id,
        reason=reason, changes=changes)
    return jsonify(signature_settings_json(project))


def _validate_project_update_access(project, data) -> None:
    if not project.is_readonly:
        require_project_write(project, "project.edit")
        return
    # PRJ-03 lifecycle transitions are reversible even though all other
    # project content is read-only. Keep status restoration possible.
    if set(data.keys()) != {"status"}:
        raise APIError(409, "read_only_project",
                       "closed and archived projects are read-only except status restoration")
    if not can(current_api_user(), project, "project.archive"):
        raise APIError(403, "permission",
                       TOKEN_OWNER_PROJECT_PERMISSION_MESSAGE)


def _apply_project_update(project, data) -> None:
    if "name" in data:
        project.name = _validate_project_payload(data, project)
    if "description" in data:
        project.description = _text(data, "description")
    if "owner" in data:
        project.owner = _text(data, "owner", project.owner, 64)
    if "status" in data:
        project.status = _enum(TMProjectStatus, data["status"], "status")
    if "visibility" in data:
        project.visibility = _enum(TMVisibility, data["visibility"], "visibility")
    for field in ("start_date", "end_date"):
        if field in data:
            setattr(project, field, _date(data.get(field), field))
    for key, _label in PROJECT_OPTIONS:
        if key in data:
            setattr(project, key, _bool(data, key))


@tm_api_bp.patch("/projects/<project_id>")
@tm_api_required
def api_project_update(project_id):
    project = project_or_404(project_id)
    data = json_body()
    _validate_project_update_access(project, data)
    if any(key in data for key in SIGNATURE_OPTION_KEYS):
        raise APIError(
            400, "validation",
            "signature options are managed through "
            f"/projects/{project.id}/settings/signatures")
    from ..audit_foundation import require_valid_reason, write_audit_record
    old_status = project.status
    status_change = "status" in data and \
        _enum(TMProjectStatus, data["status"], "status") != old_status
    reason = ""
    if status_change:
        try:
            reason = require_valid_reason(
                audit_events.AUDIT_EVENT_TM_OBJECT_STATUS_CHANGED, data.get("reason"))
        except AuditReasonRequired as exc:
            raise APIError(400, "validation", str(exc)) from exc
    _apply_project_update(project, data)
    if status_change:
        write_audit_record(
            current_api_user().username, "tm.api.project.status",
            f"{project.code}: {old_status.value} -> {project.status.value}",
            actor_user=current_api_user(), object_type="project",
            object_id=project.id, project_id=project.id, reason=reason,
            changes={"status": {"old": old_status.value,
                                "new": project.status.value}},
            enforce_reason=True)
    else:
        write_audit_record(current_api_user().username,
                           "tm.api.project.updated",
                           f"{project.code} {project.name}",
                           actor_user=current_api_user(),
                           object_type="project", object_id=project.id,
                           project_id=project.id)
    db.session.commit()
    return jsonify(project_json(project, detail=True))


@tm_api_bp.delete("/projects/<project_id>")
@tm_api_required
def api_project_delete(project_id):
    project = project_or_404(project_id)
    if not can(current_api_user(), project, "project.delete"):
        raise APIError(403, "permission", "only administrators can delete projects")
    if project.status != TMProjectStatus.ARCHIVED:
        raise APIError(409, "conflict", "only archived projects can be deleted")
    confirm = request.args.get("confirm_code") or ""
    body = {}
    if request.data:
        body = json_body()
    if not confirm:
        confirm = body.get("confirm_code", "")
    if (confirm or "").strip().upper() != project.code:
        raise APIError(400, "validation", "confirm_code must exactly match the project code")
    if ElectronicSignature.query.filter_by(project_id=project.id).first() is not None:
        raise APIError(409, "signed_record_immutable",
                       "projects containing electronic-signature evidence cannot be hard-deleted; keep the project archived")
    from ..audit_foundation import require_valid_reason, write_audit_record
    try:
        reason = require_valid_reason(
            audit_events.AUDIT_EVENT_TM_OBJECT_DELETED,
            body.get("reason") or request.args.get("reason"))
    except AuditReasonRequired as exc:
        raise APIError(400, "validation", str(exc)) from exc
    from .attachment_models import TMAttachment
    from .baseline_models import BASELINE_STORAGE_OBJECT, TMBaseline
    from .document_models import TMGeneratedDocument
    from .storage_jobs import (queue_storage_deletion,
                               retire_attachment_files, retire_document_file)
    retire_attachment_files(TMAttachment.query.filter_by(
        project_id=project.id, file_state="stored").all(),
        reason="project deleted through REST API")
    for document in TMGeneratedDocument.query.filter_by(project_id=project.id).all():
        retire_document_file(document)
    for baseline in TMBaseline.query.filter_by(
            project_id=project.id, storage_mode=BASELINE_STORAGE_OBJECT).all():
        if baseline.storage_path:
            queue_storage_deletion(baseline, "baseline")
    delete_requirement_source_state(project_id=project.id)
    code, name = project.code, project.name
    db.session.delete(project)
    write_audit_record(
        current_api_user().username, "tm.api.project.deleted",
        f"{code} {name}", actor_user=current_api_user(),
        object_type="project", object_id=project_id, project_id=project_id,
        reason=reason,
        changes={"project": {"old": {"code": code, "name": name}, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    return jsonify(deleted=True, id=project_id, code=code)


# ---------- specification: suites and test cases ----------


def suite_or_404(project, suite_id):
    row = db.session.get(TMSuite, suite_id or "")
    if row is None or row.project_id != project.id:
        raise APIError(404, "not_found", SUITE_NOT_FOUND_MESSAGE)
    return row


@tm_api_bp.get("/projects/<project_id>/suites")
@tm_api_required
def api_suites_list(project_id):
    project = project_or_404(project_id)
    query = TMSuite.query.filter_by(project_id=project.id).order_by(
        TMSuite.order, TMSuite.name)
    parent = request.args.get("parent_id")
    if parent:
        query = query.filter(TMSuite.parent_id == parent)
    q = (request.args.get("q") or "").strip().lower()
    if q:
        query = query.filter(TMSuite.name.ilike(f"%{q}%"))
    return paginated(query, suite_json)


@tm_api_bp.post("/projects/<project_id>/suites")
@tm_api_required
def api_suite_create(project_id):
    project = project_or_404(project_id)
    require_project_write(project, SPEC_EDIT_PERMISSION)
    data = json_body()
    name = _text(data, "name", "", 255)
    if not name:
        raise APIError(400, "validation", NAME_REQUIRED_MESSAGE)
    parent_id = data.get("parent_id") or None
    if parent_id:
        suite_or_404(project, parent_id)
    row = TMSuite(project_id=project.id, parent_id=parent_id, name=name,
                  description=_text(data, "description"),
                  details=_text(data, "details"),
                  order=_int(data, "order"))
    db.session.add(row)
    db.session.flush()
    record_audit(current_api_user().username, "tm.api.suite.created",
                 f"{project.code}: {name}",
                 object_type="test_suite", object_id=row.id,
                 project_id=project.id,
                 changes=created_object_fields(
                     row, ("parent_id", "name", "description", "details",
                           "order")))
    return jsonify(suite_json(row)), 201


@tm_api_bp.get("/suites/<suite_id>")
@tm_api_required
def api_suite_get(suite_id):
    row = db.session.get(TMSuite, suite_id or "")
    if row is None:
        raise APIError(404, "not_found", SUITE_NOT_FOUND_MESSAGE)
    project_or_404(row.project_id)
    return jsonify(suite_json(row))


def _apply_suite_name(row, data) -> None:
    if "name" not in data:
        return
    name = _text(data, "name", "", 255)
    if not name:
        raise APIError(400, "validation", NAME_REQUIRED_MESSAGE)
    row.name = name


def _apply_suite_order(row, data) -> None:
    if "order" not in data:
        return
    try:
        row.order = int(data["order"])
    except (TypeError, ValueError):
        raise APIError(400, "validation", "order must be an integer")


def _suite_parent_cycle(row, parent_id) -> bool:
    cursor = parent_id
    while cursor:
        if cursor == row.id:
            return True
        parent = db.session.get(TMSuite, cursor)
        cursor = parent.parent_id if parent else None
    return False


def _apply_suite_parent(row, project, data) -> None:
    if "parent_id" not in data:
        return
    parent_id = data.get("parent_id") or None
    if _suite_parent_cycle(row, parent_id):
        raise APIError(409, "conflict",
                       "a suite cannot be moved into itself or its descendant")
    if parent_id:
        suite_or_404(project, parent_id)
    row.parent_id = parent_id


@tm_api_bp.patch("/suites/<suite_id>")
@tm_api_required
def api_suite_update(suite_id):
    row = db.session.get(TMSuite, suite_id or "")
    if row is None:
        raise APIError(404, "not_found", SUITE_NOT_FOUND_MESSAGE)
    project = project_or_404(row.project_id)
    require_project_write(project, SPEC_EDIT_PERMISSION)
    data = json_body()
    suite_fields = ("name", "description", "details", "order", "parent_id")
    before = snapshot_object_fields(row, suite_fields)
    _apply_suite_name(row, data)
    for key in ("description", "details"):
        if key in data:
            setattr(row, key, _text(data, key))
    _apply_suite_order(row, data)
    _apply_suite_parent(row, project, data)
    record_audit(current_api_user().username, "tm.api.suite.updated",
                 f"{project.code}: {row.name}",
                 object_type="test_suite", object_id=row.id,
                 project_id=project.id,
                 changes=changed_object_fields(row, before, suite_fields))
    return jsonify(suite_json(row))


@tm_api_bp.delete("/suites/<suite_id>")
@tm_api_required
def api_suite_delete(suite_id):
    row = db.session.get(TMSuite, suite_id or "")
    if row is None:
        raise APIError(404, "not_found", SUITE_NOT_FOUND_MESSAGE)
    project = project_or_404(row.project_id)
    require_project_write(project, SPEC_EDIT_PERMISSION)
    children = TMSuite.query.filter_by(parent_id=row.id).count()
    cases = TMTestCase.query.filter_by(suite_id=row.id).count()
    if children or cases:
        raise APIError(409, "conflict",
                       "suite is not empty; move or delete its contents first")
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    from ..audit_foundation import require_valid_reason, write_audit_record
    try:
        reason = require_valid_reason(
            audit_events.AUDIT_EVENT_TM_OBJECT_DELETED,
            data.get("reason") or request.args.get("reason"))
    except AuditReasonRequired as exc:
        raise APIError(400, "validation", str(exc)) from exc
    name = row.name
    db.session.delete(row)
    write_audit_record(
        current_api_user().username, "tm.api.suite.deleted",
        f"{project.code}: {name}",
        actor_user=current_api_user(), object_type="test_suite",
        object_id=suite_id, project_id=project.id, reason=reason,
        changes={"test_suite": {"old": name, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    return jsonify(deleted=True, id=suite_id)


def _validate_case_payload(data, partial=False, existing_reason=""):
    errors = {}
    if not partial or "title" in data:
        title = _text(data, "title", "", 255)
        if not title:
            errors["title"] = TITLE_REQUIRED_MESSAGE
    if "estimated_minutes" in data and data.get("estimated_minutes") is not None:
        try:
            if int(data["estimated_minutes"]) < 0:
                raise ValueError
        except (TypeError, ValueError):
            errors["estimated_minutes"] = "must be a non-negative integer"
    if data.get("not_automatable") and not (
            data.get("not_automatable_reason") or existing_reason or "").strip():
        errors["not_automatable_reason"] = "required when not_automatable is true"
    if errors:
        raise APIError(400, "validation", INVALID_TEST_CASE_PAYLOAD_MESSAGE, errors)


def _keyword_id_list_payload(raw):
    if not isinstance(raw, list):
        raise APIError(400, "validation", "keyword_ids must be a list")
    ids = []
    for value in raw:
        if not isinstance(value, str) or not value.strip():
            raise APIError(400, "validation",
                           "keyword_ids must contain keyword id strings")
        ids.append(value.strip())
    return ids


def _keyword_ids_from_ids(project, raw):
    ids = _keyword_id_list_payload(raw)
    valid = {row.id for row in
             TMKeyword.query.filter(TMKeyword.project_id == project.id,
                                    TMKeyword.id.in_(ids or [""])).all()}
    missing = [str(kid) for kid in dict.fromkeys(ids) if kid not in valid]
    if missing:
        raise APIError(400, "validation", INVALID_TEST_CASE_PAYLOAD_MESSAGE,
                       {"keyword_ids": [
                           f"unknown keyword ids: {', '.join(missing)}"]})
    return list(dict.fromkeys(ids))


def _keyword_names_payload(raw):
    if not isinstance(raw, list):
        raise APIError(400, "validation", "keywords must be a list")
    names = []
    for value in raw:
        if isinstance(value, dict):
            value = value.get("name")
        if not isinstance(value, str) or not value.strip():
            raise APIError(400, "validation",
                           "keywords must contain keyword names")
        names.append(value.strip())
    return names


def _keyword_ids_from_names(project, raw):
    names = _keyword_names_payload(raw)
    rows = TMKeyword.query.filter(TMKeyword.project_id == project.id,
                                  TMKeyword.name.in_(names or [""])).all()
    by_name = {row.name: row.id for row in rows}
    missing = [name for name in dict.fromkeys(names) if name not in by_name]
    if missing:
        raise APIError(400, "validation", INVALID_TEST_CASE_PAYLOAD_MESSAGE,
                       {"keywords": [
                           f"unknown keywords: {', '.join(missing)}"]})
    return list(dict.fromkeys(by_name[name] for name in names))


def _keyword_ids_payload(project, data):
    """Parse optional version-scoped keyword payload.

    ``keyword_ids`` carries id strings while ``keywords`` carries names. The
    API validates that every reference names an existing keyword in the case
    project; unlike CSV import it does not silently create project keywords.
    """
    if "keyword_ids" in data and "keywords" in data:
        raise APIError(400, "validation",
                       "use either keyword_ids or keywords, not both")
    if "keyword_ids" in data:
        return _keyword_ids_from_ids(project, data.get("keyword_ids"))
    if "keywords" in data:
        return _keyword_ids_from_names(project, data.get("keywords"))
    return None


def _api_keyword_change(project, version, data):
    keyword_ids = _keyword_ids_payload(project, data)
    if keyword_ids is None:
        return None
    return replace_version_keywords(project, version, keyword_ids)


def _api_keyword_audit_detail(case, version, added, removed, remaining) -> str:
    added_text = ",".join(keyword.name for keyword in added) or "-"
    removed_text = ",".join(keyword.name for keyword in removed) or "-"
    return (f"{case.identifier} v{version.version}: "
            f"+{added_text} -{removed_text} "
            f"({len(remaining)} keywords)")


def _steps_payload(data, _current_version=None):
    if "steps" not in data:
        return None
    raw = data.get("steps")
    if not isinstance(raw, list):
        raise APIError(400, "validation", "steps must be a list")
    steps = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise APIError(400, "validation", "each step must be an object")
        action = str(item.get("action") or "")[:4000]
        expected = str(item.get("expected") or "")[:4000]
        if action or expected:
            try:
                order = int(item.get("order", index))
            except (TypeError, ValueError):
                raise APIError(400, "validation", "step order must be an integer")
            steps.append({"action": action, "expected": expected,
                          "order": order})
    return steps


def _write_case_steps(version, steps):
    for step in sorted(steps, key=lambda row: row.get("order", 0)):
        db.session.add(TMStep(version_id=version.id, order=step.get("order", 0),
                              action=step["action"], expected=step["expected"]))


def _apply_case_content_metadata(case, data, version=None):
    if "execution_type" in data:
        value = _enum(TMExecutionType, data["execution_type"], "execution_type")
        case.execution_type = value
        if version is not None:
            version.execution_type = value
    if "importance" in data:
        value = _enum(TMImportance, data["importance"], "importance")
        case.importance = value
        if version is not None:
            version.importance = value


def _apply_case_metadata(case, data, version=None):
    _apply_case_content_metadata(case, data, version)
    if "status" in data:
        case.status = _enum(TMMainStatus, data["status"], "status")
    for key in ("owner",):
        if key in data:
            setattr(case, key, _text(data, key, getattr(case, key), 64))
    if "estimated_minutes" in data:
        value = data.get("estimated_minutes")
        case.estimated_minutes = int(value) if value is not None else None
    if "not_automatable" in data:
        case.not_automatable = _bool(data, "not_automatable")
    if "not_automatable_reason" in data or "not_automatable" in data:
        reason = _text(data, "not_automatable_reason",
                       case.not_automatable_reason, 255)
        case.not_automatable_reason = reason if case.not_automatable else ""
    if "order" in data:
        case.order = _int(data, "order")


def case_or_404(case_id, project=None):
    row = db.session.get(TMTestCase, case_id or "")
    if row is None or (project is not None and row.project_id != project.id):
        raise APIError(404, "not_found", "test case not found")
    return row


def _compare_numbers_or_error(current_version):
    try:
        return requested_version_numbers(request.args, current_version)
    except ValueError as exc:
        raise APIError(400, "validation", str(exc)) from exc


def _case_compare_versions(case):
    left_no, right_no = _compare_numbers_or_error(case.current_version)
    versions = TMTestCaseVersion.query.filter(
        TMTestCaseVersion.case_id == case.id,
        TMTestCaseVersion.version.in_((left_no, right_no))).options(
        selectinload(TMTestCaseVersion.steps)).all()
    by_number = {row.version: row for row in versions}
    left = by_number.get(left_no)
    right = by_number.get(right_no)
    if left is None or right is None:
        raise APIError(404, "not_found", TEST_CASE_VERSION_NOT_FOUND_MESSAGE)
    return left, right


@tm_api_bp.get("/projects/<project_id>/cases")
@tm_api_required
def api_cases_list(project_id):
    project = project_or_404(project_id)
    query = TMTestCase.query.filter_by(project_id=project.id).order_by(
        TMTestCase.identifier)
    for param, column in (("status", TMTestCase.status),
                          ("execution_type", TMTestCase.execution_type),
                          ("importance", TMTestCase.importance)):
        if request.args.get(param):
            try:
                enum_cls = {"status": TMMainStatus,
                            "execution_type": TMExecutionType,
                            "importance": TMImportance}[param]
                query = query.filter(column == enum_cls(request.args[param]))
            except ValueError:
                raise APIError(400, "validation", f"bad {param} filter")
    if request.args.get("suite_id"):
        query = query.filter(TMTestCase.suite_id == request.args["suite_id"])
    if request.args.get("identifier"):
        query = query.filter(TMTestCase.identifier == request.args["identifier"])
    if request.args.get("relation_type"):
        relation_type = _enum(TMCaseRelationType,
                              request.args["relation_type"], "relation_type")
        related_ids = {row.case_id for row in TMTestCaseRelation.query.filter_by(
            project_id=project.id, relation_type=relation_type).all()}
        related_ids.update(row.related_case_id for row in
                           TMTestCaseRelation.query.filter_by(
                               project_id=project.id,
                               relation_type=relation_type).all())
        query = query.filter(TMTestCase.id.in_(related_ids or [""]))
    q = (request.args.get("q") or "").strip()
    if q:
        query = query.join(TMTestCaseVersion,
                           (TMTestCaseVersion.case_id == TMTestCase.id) &
                           (TMTestCaseVersion.version == TMTestCase.current_version)).filter(
            TMTestCaseVersion.title.ilike(f"%{q}%") |
            TMTestCase.identifier.ilike(f"%{q}%"))
    return paginated(query, lambda row: case_json(row))


@tm_api_bp.post("/projects/<project_id>/cases")
@tm_api_required
def api_case_create(project_id):
    project = project_or_404(project_id)
    require_project_write(project, SPEC_EDIT_PERMISSION)
    data = json_body()
    _validate_case_payload(data)
    suite_id = data.get("suite_id") or None
    if suite_id:
        suite_or_404(project, suite_id)
    case = TMTestCase(project_id=project.id, suite_id=suite_id,
                      created_by=current_api_user().username)
    case.identifier = project.next_identifier("TC")
    _apply_case_metadata(case, {**{"execution_type": "manual",
                                   "importance": "medium",
                                   "status": "draft"}, **data})
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(
        case_id=case.id, version=1, author=current_api_user().username,
        title=_text(data, "title", "", 255),
        summary=_text(data, "summary"),
        preconditions=_text(data, "preconditions"),
        postconditions=_text(data, "postconditions"),
        execution_type=case.execution_type,
        importance=case.importance,
        change_note=_text(data, "change_note", "Initial version", 512) or "Initial version")
    db.session.add(version)
    db.session.flush()
    _api_keyword_change(project, version, data)
    if "script_links" in data:
        try:
            replace_script_links(project, case, version,
                                 data.get("script_links"),
                                 current_api_user().username)
        except RepositoryError as exc:
            raise APIError(400, "validation", exc.message, exc.details)
    steps = _steps_payload(data) or []
    _write_case_steps(version, steps)
    record_audit(
        current_api_user().username, "tm.api.case.created", case.identifier,
        object_type="test_case", object_id=case.id, project_id=project.id,
        content_reference=case_version_content_reference(version),
        content_hash=case_version_content_hash(version))
    from .extension_svc import notify_after_save
    notify_after_save("case", project.id, case.id,
                      actor_username=current_api_user().username,
                      summary=f"created {case.identifier}")
    return jsonify(case_json(case, detail=True)), 201


@tm_api_bp.get("/cases/<case_id>")
@tm_api_required
def api_case_get(case_id):
    row = case_or_404(case_id)
    project_or_404(row.project_id)
    return jsonify(case_json(row, detail=True))


@tm_api_bp.get("/cases/<case_id>/relations")
@tm_api_required
def api_case_relations_list(case_id):
    """List both directions of a test case's typed relations."""
    case = case_or_404(case_id)
    project_or_404(case.project_id)
    return jsonify(items=[
        case_relation_json(item["relation"], case.id)
        for item in relation_rows_for_case(case)])


@tm_api_bp.post("/cases/<case_id>/relations")
@tm_api_required
def api_case_relation_create(case_id):
    """Create a same-project typed test-case relation."""
    case = case_or_404(case_id)
    project = project_or_404(case.project_id)
    require_project_write(project, "relations.manage")
    data = json_body()
    other_id = _text(data, "related_case_id", "", 64)
    other = case_or_404(other_id, project) if other_id else None
    if other is None and data.get("related_case_identifier"):
        other = TMTestCase.query.filter_by(
            project_id=project.id,
            identifier=_text(data, "related_case_identifier", "", 64)).first()
    if other is None:
        raise APIError(404, "not_found", "related test case not found")
    try:
        relation_type = relation_type_value(data.get("relation_type"))
    except RelationError as exc:
        raise APIError(400, "validation", exc.message)
    try:
        row = create_relation(project, case, other, relation_type,
                              current_api_user().username)
        record_audit(current_api_user().username,
                     "tm.api.case_relation.created",
                     f"{case.identifier} {relation_type.value} {other.identifier}")
    except RelationError as exc:
        db.session.rollback()
        raise APIError(409, "relation_invalid", exc.message,
                       {"chain": exc.chain})
    return jsonify(case_relation_json(row, case.id)), 201


@tm_api_bp.delete("/cases/<case_id>/relations/<relation_id>")
@tm_api_required
def api_case_relation_delete(case_id, relation_id):
    """Remove one typed test-case relation from either endpoint."""
    case = case_or_404(case_id)
    project = project_or_404(case.project_id)
    require_project_write(project, "relations.manage")
    row = db.session.get(TMTestCaseRelation, relation_id or "")
    if row is None or row.project_id != project.id or \
            case.id not in {row.case_id, row.related_case_id}:
        raise APIError(404, "not_found", "test case relation not found")
    detail = (f"{row.case.identifier if row.case else row.case_id[:8]} "
              f"{row.relation_type.value} "
              f"{row.related_case.identifier if row.related_case else row.related_case_id[:8]}")
    db.session.delete(row)
    record_audit(current_api_user().username,
                 "tm.api.case_relation.deleted", detail)
    return jsonify(deleted=True, id=relation_id)


@tm_api_bp.post("/cases/<case_id>/transition")
@tm_api_required
def api_case_transition(case_id):
    """Perform one WFL workflow transition with an optional comment."""
    case = case_or_404(case_id)
    project = project_or_404(case.project_id)
    data = json_body()
    action = str(data.get("action") or "")
    if not action:
        raise APIError(400, "validation", "action is required")
    try:
        outcome = perform_case_transition(
            current_api_user(), project, case, action,
            str(data.get("comment") or ""), reason=data.get("reason"))
    except SignatureAuthenticationError as exc:
        db.session.rollback()
        raise APIError(401, "authentication", str(exc))
    except WorkflowError as exc:
        if exc.status_code == 400:
            kind = "validation"
        elif exc.status_code == 409:
            kind = "read_only_project"
        else:
            kind = "permission"
        raise APIError(exc.status_code, kind, exc.message)
    except AuditReasonRequired as exc:
        db.session.rollback()
        raise APIError(400, "validation", str(exc))
    return jsonify(
        case=case_json(case, detail=True),
        transition={"action": outcome.action,
                    "from": outcome.old_status.value,
                    "to": outcome.new_status.value,
                    "created_version_number": outcome.created_version_number,
                    "comment": outcome.comment})


def _apply_case_suite(project, case, data) -> None:
    if "suite_id" not in data:
        return
    suite_id = data.get("suite_id") or None
    if suite_id:
        suite_or_404(project, suite_id)
    case.suite_id = suite_id


def _api_steps_signature(steps) -> list[tuple[str, str]]:
    return [(row["action"], row["expected"])
            for row in sorted(steps, key=lambda item: item.get("order", 0))]


def _api_case_content_changed(current, data, steps) -> bool:
    signature = case_content_signature(current)
    for key in ("title", "summary", "preconditions", "postconditions"):
        if key in data and _text(data, key, getattr(current, key),
                                 255 if key == "title" else None) != signature[key]:
            return True
    if "execution_type" in data and _enum(
            TMExecutionType, data["execution_type"],
            "execution_type").value != signature["execution_type"]:
        return True
    if "importance" in data and _enum(
            TMImportance, data["importance"],
            "importance").value != signature["importance"]:
        return True
    return steps is not None and \
        _api_steps_signature(steps) != signature["steps"]


def _case_copy_policy_applies(case, current) -> bool:
    return content_copy_required(
        case, current, bool(get_setting("tm_always_version", False)),
        project=db.session.get(TMProject, case.project_id))


def _case_change_note(current, data, needs_new_version: bool) -> str:
    note = _text(data, "change_note", "", 512)
    locked = case_version_locked(current)
    if needs_new_version and not note:
        reason = "a version with execution results" if locked else \
            "a version covered by the project's versioning workflow"
        raise APIError(400, "validation",
                       f"change_note is required when editing {reason}")
    return note


def _create_api_case_version(case, current, data, note, steps):
    version = copy_case_version(case, current, current_api_user().username,
                                note or "API edit", steps=steps)
    version.title = _text(data, "title", current.title, 255)
    version.summary = _text(data, "summary", current.summary)
    version.preconditions = _text(data, "preconditions", current.preconditions)
    version.postconditions = _text(data, "postconditions", current.postconditions)
    return version


def _update_api_case_version(current, data, steps):
    for key in ("title", "summary", "preconditions", "postconditions"):
        if key in data:
            setattr(current, key, _text(
                data, key, "", 255 if key == "title" else None))
    if steps is not None:
        for row in current.steps[:]:
            db.session.delete(row)
        db.session.flush()
        _write_case_steps(current, steps)
    return current


def _validate_api_case_update_payload(case, data) -> None:
    _validate_case_payload(data, partial=True,
                           existing_reason=case.not_automatable_reason)
    if "status" not in data:
        return
    desired_status = _enum(TMMainStatus, data["status"], "status")
    if desired_status != case.status:
        raise APIError(409, "conflict",
                       "workflow status changes use POST /cases/{case_id}/transition")


def _current_api_case_version(case):
    current = case.version_row()
    if current is None:
        raise APIError(409, "conflict", "test case has no current version")
    return current


def _write_api_case_update_version(case, current, data, steps,
                                   content_changed, needs_new_version, note):
    if needs_new_version:
        return _create_api_case_version(case, current, data, note, steps)
    if content_changed:
        return _update_api_case_version(current, data, steps)
    return current


def _script_link_values(rows) -> list[str]:
    return sorted(
        f"{row.path}@{row.ref_type}:{row.ref_value}" for row in rows)


def _replace_api_case_script_links(project, case, version, data):
    if "script_links" not in data:
        return None, version, False
    before = _script_link_values(list(version.script_links))
    try:
        rows, target, copied = replace_script_links_with_version(
            project, case, version, data.get("script_links"),
            current_api_user().username,
            str(data.get("change_note") or ""))
    except RepositoryError as exc:
        raise APIError(400, "validation", exc.message, exc.details)
    change = {"before": before, "after": _script_link_values(rows)}
    return change, target, copied


def _audit_api_case_update(case, version, source_number, needs_new_version,
                           keyword_change, script_link_change) -> None:
    """Write every audit record for one case edit in its one transaction."""
    username = current_api_user().username
    event = "tm.api.case.version_created" if needs_new_version else "tm.api.case.updated"
    detail = (f"{case.identifier} v{source_number} -> v{version.version}"
              if needs_new_version else f"{case.identifier} v{version.version}")
    write_audit_record(
        username, event, detail, object_type="test_case", object_id=case.id,
        project_id=case.project_id,
        content_reference=case_version_content_reference(version),
        content_hash=case_version_content_hash(version))
    if keyword_change is not None:
        added, removed, remaining = keyword_change
        before = sorted(keyword.name for keyword in list(removed) + list(remaining))
        after = sorted(keyword.name for keyword in list(added) + list(remaining))
        write_audit_record(
            username, "tm.api.case.keywords_updated",
            _api_keyword_audit_detail(case, version, added, removed, remaining),
            object_type="test_case", object_id=case.id,
            project_id=case.project_id,
            changes={"keywords": {"old": before, "new": after}})
    if script_link_change is not None:
        write_audit_record(
            username, "tm.api.case.script_links_updated",
            f"{case.identifier} v{version.version}: "
            f"{len(script_link_change['after'])} links",
            object_type="test_case", object_id=case.id,
            project_id=case.project_id,
            changes={"script_links": {
                "old": script_link_change["before"],
                "new": script_link_change["after"]}})
    db.session.commit()


@tm_api_bp.patch("/cases/<case_id>")
@tm_api_required
def api_case_update(case_id):
    case = case_or_404(case_id)
    project = project_or_404(case.project_id)
    require_project_write(project, SPEC_EDIT_PERMISSION)
    data = json_body()
    _validate_api_case_update_payload(case, data)
    current = _current_api_case_version(case)
    _apply_case_suite(project, case, data)
    steps = _steps_payload(data, current)
    content_changed = _api_case_content_changed(current, data, steps)
    needs_new_version = content_changed and \
        _case_copy_policy_applies(case, current)
    note = _case_change_note(current, data, needs_new_version)
    source_number = current.version
    version = _write_api_case_update_version(
        case, current, data, steps, content_changed, needs_new_version, note)
    _apply_case_metadata(case, data, version)
    keyword_change = _api_keyword_change(project, version, data)
    script_link_change, version, script_copied = \
        _replace_api_case_script_links(project, case, version, data)
    needs_new_version = needs_new_version or script_copied
    if needs_new_version:
        case.status = initial_status_for_copied_case_version(project)
    _audit_api_case_update(case, version, source_number, needs_new_version,
                           keyword_change, script_link_change)
    from .extension_svc import notify_after_save
    notify_after_save("case", project.id, case.id,
                      actor_username=current_api_user().username,
                      summary=f"saved {case.identifier} v{version.version}")
    return jsonify(case_json(case, detail=True))


@tm_api_bp.delete("/cases/<case_id>")
@tm_api_required
def api_case_delete(case_id):
    case = case_or_404(case_id)
    project = project_or_404(case.project_id)
    require_project_write(project, SPEC_EDIT_PERMISSION)
    from .baseline_svc import case_has_baseline_versions
    if case_has_baseline_versions(case):
        raise APIError(409, "conflict",
                       "cases contained in a baseline cannot be hard-deleted; set status obsolete")
    if object_has_signature("case", case.id):
        raise APIError(409, "signed_record_immutable",
                       "cases with electronic signatures cannot be hard-deleted; set status obsolete")
    planned = TMPlanEntry.query.filter_by(case_id=case.id).count()
    executed = TMExecution.query.filter_by(case_id=case.id).count()
    if planned or executed:
        raise APIError(409, "conflict",
                       "executed or planned cases cannot be hard-deleted; set status obsolete")
    from ..audit_foundation import require_valid_reason, write_audit_record
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    try:
        reason = require_valid_reason(
            audit_events.AUDIT_EVENT_TM_OBJECT_DELETED,
            data.get("reason") or request.args.get("reason"))
    except AuditReasonRequired as exc:
        raise APIError(400, "validation", str(exc)) from exc
    identifier = case.identifier
    relations_removed = delete_relations_for_case(case)
    version_ids = [version.id for version in case.versions]
    if version_ids:
        TMCaseVersionKeyword.query.filter(
            TMCaseVersionKeyword.version_id.in_(version_ids)).delete(
            synchronize_session=False)
    for version in case.versions:
        db.session.delete(version)
    db.session.delete(case)
    detail = identifier
    if relations_removed:
        detail += f"; {relations_removed} relations removed"
    write_audit_record(
        current_api_user().username, "tm.api.case.deleted", detail,
        actor_user=current_api_user(), object_type="test_case",
        object_id=case_id, project_id=project.id, reason=reason,
        changes={"test_case": {"old": identifier, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    return jsonify(deleted=True, id=case_id, identifier=identifier)


@tm_api_bp.put("/cases/<case_id>/versions/<int:version_number>/keywords")
@tm_api_required
def api_case_version_keywords_put(case_id, version_number):
    """Replace the keyword set of one case version.

    Keyword assignment is version-scoped metadata rather than content and is
    therefore allowed on content-locked versions; every replacement is
    audited with the exact version number.
    """
    case = case_or_404(case_id)
    project = project_or_404(case.project_id)
    require_project_write(project, SPEC_EDIT_PERMISSION)
    version = case.version_row(version_number)
    if version is None:
        raise APIError(404, "not_found", TEST_CASE_VERSION_NOT_FOUND_MESSAGE)
    data = json_body()
    change = _api_keyword_change(project, version, data)
    if change is None:
        raise APIError(400, "validation",
                       "keyword_ids or keywords is required")
    added, removed, remaining = change
    record_audit(current_api_user().username,
                 "tm.api.case.keywords_updated",
                 _api_keyword_audit_detail(
                     case, version, added, removed, remaining))
    return jsonify(case_version_json(version))


@tm_api_bp.get("/cases/<case_id>/versions/compare")
@tm_api_required
def api_case_version_compare(case_id):
    """Compare two test-case versions.

    Query parameters ``from`` and ``to`` select version numbers. The JSON
    response contains per-field word-diff token lists, step matching states
    (added/removed/changed/moved), and safe server-rendered highlight HTML.
    """
    row = case_or_404(case_id)
    project = project_or_404(row.project_id)
    left, right = _case_compare_versions(row)
    return jsonify(compare_case_versions(project, row, left, right))


@tm_api_bp.delete("/cases/<case_id>/versions/<int:version_number>")
@tm_api_required
def api_case_version_delete(case_id, version_number):
    """Delete the newest result-free, plan-unreferenced test case version."""
    case = case_or_404(case_id)
    project = project_or_404(case.project_id)
    require_project_write(project, SPEC_EDIT_PERMISSION)
    version = case.version_row(version_number)
    if version is None:
        raise APIError(404, "not_found", TEST_CASE_VERSION_NOT_FOUND_MESSAGE)
    blocker = case_version_delete_blocker(version)
    if blocker:
        raise APIError(409, "conflict",
                       f"version {version_number} cannot be deleted: {blocker}")
    reason = mandatory_api_reason()
    identifier = case.identifier
    retire_version_step_attachment_files(project.id, version)
    delete_case_version(version)
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_api_user().username, "tm.api.case.version_deleted",
        f"{identifier} v{version_number}", actor_user=current_api_user(),
        object_type="test_case_version", object_id=f"{case_id}:{version_number}",
        project_id=project.id, reason=reason,
        changes={"test_case_version": {"old": version_number, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    return jsonify(deleted=True, case_id=case.id, version=version_number,
                   current_version=case.current_version,
                   version_seq=case.version_seq)


# ---------- requirements ----------


def req_spec_or_404(project, spec_id):
    row = db.session.get(TMRequirementSpecification, spec_id or "")
    if row is None or row.project_id != project.id:
        raise APIError(404, "not_found", REQUIREMENT_SPECIFICATION_NOT_FOUND_MESSAGE)
    return row


def req_group_or_404(project, group_id):
    row = db.session.get(TMRequirementGroup, group_id or "")
    if row is None or row.project_id != project.id:
        raise APIError(404, "not_found", REQUIREMENT_GROUP_NOT_FOUND_MESSAGE)
    return row


def requirement_or_404(req_id, project=None):
    row = db.session.get(TMRequirement, req_id or "")
    if row is None or (project is not None and row.project_id != project.id):
        raise APIError(404, "not_found", "requirement not found")
    return row


def _requirements_enabled(project):
    if not project.opt_requirements:
        raise APIError(404, "not_found", "requirements are disabled for this project")


def _requirement_compare_versions(requirement):
    left_no, right_no = _compare_numbers_or_error(requirement.current_version)
    versions = TMRequirementVersion.query.filter(
        TMRequirementVersion.requirement_id == requirement.id,
        TMRequirementVersion.version.in_((left_no, right_no))).order_by(
        TMRequirementVersion.version).all()
    by_number = {row.version: row for row in versions}
    left = by_number.get(left_no)
    right = by_number.get(right_no)
    if left is None or right is None:
        raise APIError(404, "not_found", "requirement version not found")
    return left, right


@tm_api_bp.get("/projects/<project_id>/requirement-specifications")
@tm_api_required
def api_req_specs_list(project_id):
    project = project_or_404(project_id)
    _requirements_enabled(project)
    query = TMRequirementSpecification.query.filter_by(project_id=project.id).order_by(
        TMRequirementSpecification.order, TMRequirementSpecification.title)
    if request.args.get("status"):
        try:
            query = query.filter(TMRequirementSpecification.status ==
                                 TMRequirementSpecificationStatus(request.args["status"]))
        except ValueError:
            raise APIError(400, "validation", BAD_STATUS_FILTER_MESSAGE)
    return paginated(query, requirement_specification_json)


@tm_api_bp.post("/projects/<project_id>/requirement-specifications")
@tm_api_required
def api_req_spec_create(project_id):
    project = project_or_404(project_id)
    _requirements_enabled(project)
    require_project_write(project, REQUIREMENTS_MANAGE_PERMISSION)
    data = json_body()
    title = _text(data, "title", "", 255)
    if not title:
        raise APIError(400, "validation", TITLE_REQUIRED_MESSAGE)
    row = TMRequirementSpecification(
        project_id=project.id, title=title, scope=_text(data, "scope"),
        acceptance_criteria=_text(data, "acceptance_criteria"),
        type=_enum(TMRequirementSpecificationType,
                   data.get("type", "functional"), "type"),
        status=_enum(TMRequirementSpecificationStatus,
                     data.get("status", "draft"), "status"),
        order=_int(data, "order"),
        created_by=current_api_user().username)
    db.session.add(row)
    record_audit(current_api_user().username,
                 "tm.api.requirement_specification.created",
                 f"{project.code}: {title}")
    return jsonify(requirement_specification_json(row)), 201


@tm_api_bp.get("/requirement-specifications/<spec_id>")
@tm_api_required
def api_req_spec_get(spec_id):
    row = db.session.get(TMRequirementSpecification, spec_id or "")
    if row is None:
        raise APIError(404, "not_found", REQUIREMENT_SPECIFICATION_NOT_FOUND_MESSAGE)
    project = project_or_404(row.project_id)
    _requirements_enabled(project)
    return jsonify(requirement_specification_json(row))


@tm_api_bp.patch("/requirement-specifications/<spec_id>")
@tm_api_required
def api_req_spec_update(spec_id):
    row = db.session.get(TMRequirementSpecification, spec_id or "")
    if row is None:
        raise APIError(404, "not_found", REQUIREMENT_SPECIFICATION_NOT_FOUND_MESSAGE)
    project = project_or_404(row.project_id)
    _requirements_enabled(project)
    require_project_write(project, REQUIREMENTS_MANAGE_PERMISSION)
    data = json_body()
    if "title" in data:
        title = _text(data, "title", "", 255)
        if not title:
            raise APIError(400, "validation", TITLE_REQUIRED_MESSAGE)
        row.title = title
    if "scope" in data:
        row.scope = _text(data, "scope")
    if "acceptance_criteria" in data:
        row.acceptance_criteria = _text(data, "acceptance_criteria")
    if "type" in data:
        row.type = _enum(TMRequirementSpecificationType, data["type"], "type")
    if "status" in data:
        row.status = _enum(TMRequirementSpecificationStatus, data["status"], "status")
    if "order" in data:
        row.order = _int(data, "order")
    record_audit(current_api_user().username,
                 "tm.api.requirement_specification.updated",
                 f"{project.code}: {row.title}")
    return jsonify(requirement_specification_json(row))


@tm_api_bp.delete("/requirement-specifications/<spec_id>")
@tm_api_required
def api_req_spec_delete(spec_id):
    row = db.session.get(TMRequirementSpecification, spec_id or "")
    if row is None:
        raise APIError(404, "not_found", REQUIREMENT_SPECIFICATION_NOT_FOUND_MESSAGE)
    project = project_or_404(row.project_id)
    _requirements_enabled(project)
    require_project_write(project, REQUIREMENTS_MANAGE_PERMISSION)
    if TMRequirementGroup.query.filter_by(specification_id=row.id).count() or \
            TMRequirement.query.filter_by(specification_id=row.id).count():
        raise APIError(409, "conflict", "requirement specification is not empty")
    reason = mandatory_api_reason()
    title = row.title
    delete_requirement_source_state(specification_id=row.id)
    db.session.delete(row)
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_api_user().username,
        "tm.api.requirement_specification.deleted",
        f"{project.code}: {title}", actor_user=current_api_user(),
        object_type="requirement_specification", object_id=spec_id,
        project_id=project.id, reason=reason,
        changes={"requirement_specification": {"old": title, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    return jsonify(deleted=True, id=spec_id)


@tm_api_bp.get("/projects/<project_id>/requirement-groups")
@tm_api_required
def api_req_groups_list(project_id):
    project = project_or_404(project_id)
    _requirements_enabled(project)
    query = TMRequirementGroup.query.filter_by(project_id=project.id).order_by(
        TMRequirementGroup.order, TMRequirementGroup.name)
    if request.args.get("specification_id"):
        query = query.filter(TMRequirementGroup.specification_id ==
                             request.args["specification_id"])
    return paginated(query, requirement_group_json)


@tm_api_bp.post("/projects/<project_id>/requirement-groups")
@tm_api_required
def api_req_group_create(project_id):
    project = project_or_404(project_id)
    _requirements_enabled(project)
    require_project_write(project, REQUIREMENTS_MANAGE_PERMISSION)
    data = json_body()
    name = _text(data, "name", "", 255)
    if not name:
        raise APIError(400, "validation", NAME_REQUIRED_MESSAGE)
    spec = req_spec_or_404(project, data.get("specification_id"))
    parent_id = data.get("parent_id") or None
    if parent_id:
        parent = req_group_or_404(project, parent_id)
        if parent.specification_id != spec.id:
            raise APIError(400, "validation", "parent group belongs to another specification")
    row = TMRequirementGroup(project_id=project.id, specification_id=spec.id,
                             parent_id=parent_id, name=name,
                             order=_int(data, "order"))
    db.session.add(row)
    record_audit(current_api_user().username, "tm.api.requirement_group.created",
                 f"{project.code}: {name}")
    return jsonify(requirement_group_json(row)), 201


@tm_api_bp.get("/requirement-groups/<group_id>")
@tm_api_required
def api_req_group_get(group_id):
    row = db.session.get(TMRequirementGroup, group_id or "")
    if row is None:
        raise APIError(404, "not_found", REQUIREMENT_GROUP_NOT_FOUND_MESSAGE)
    project = project_or_404(row.project_id)
    _requirements_enabled(project)
    return jsonify(requirement_group_json(row))


def _apply_req_group_name(row, data) -> None:
    if "name" not in data:
        return
    name = _text(data, "name", "", 255)
    if not name:
        raise APIError(400, "validation", NAME_REQUIRED_MESSAGE)
    row.name = name


def _req_group_parent_cycle(row, parent_id) -> bool:
    cursor = parent_id
    while cursor:
        if cursor == row.id:
            return True
        parent = db.session.get(TMRequirementGroup, cursor)
        cursor = parent.parent_id if parent else None
    return False


def _apply_req_group_relationship(row, project, data) -> None:
    if "parent_id" not in data and "specification_id" not in data:
        return
    spec = req_spec_or_404(project, data.get("specification_id") or row.specification_id)
    parent_id = data.get("parent_id", row.parent_id) or None
    if _req_group_parent_cycle(row, parent_id):
        raise APIError(409, "conflict", "a requirement group cannot be its own descendant")
    if parent_id:
        parent = req_group_or_404(project, parent_id)
        if parent.specification_id != spec.id:
            raise APIError(400, "validation", "parent group belongs to another specification")
    row.specification_id = spec.id
    row.parent_id = parent_id


@tm_api_bp.patch("/requirement-groups/<group_id>")
@tm_api_required
def api_req_group_update(group_id):
    row = db.session.get(TMRequirementGroup, group_id or "")
    if row is None:
        raise APIError(404, "not_found", REQUIREMENT_GROUP_NOT_FOUND_MESSAGE)
    project = project_or_404(row.project_id)
    _requirements_enabled(project)
    require_project_write(project, REQUIREMENTS_MANAGE_PERMISSION)
    data = json_body()
    _apply_req_group_name(row, data)
    if "order" in data:
        row.order = _int(data, "order")
    _apply_req_group_relationship(row, project, data)
    record_audit(current_api_user().username, "tm.api.requirement_group.updated",
                 f"{project.code}: {row.name}")
    return jsonify(requirement_group_json(row))


@tm_api_bp.delete("/requirement-groups/<group_id>")
@tm_api_required
def api_req_group_delete(group_id):
    row = db.session.get(TMRequirementGroup, group_id or "")
    if row is None:
        raise APIError(404, "not_found", REQUIREMENT_GROUP_NOT_FOUND_MESSAGE)
    project = project_or_404(row.project_id)
    _requirements_enabled(project)
    require_project_write(project, REQUIREMENTS_MANAGE_PERMISSION)
    if TMRequirementGroup.query.filter_by(parent_id=row.id).count() or \
            TMRequirement.query.filter_by(group_id=row.id).count():
        raise APIError(409, "conflict", "requirement group is not empty")
    reason = mandatory_api_reason()
    name = row.name
    db.session.delete(row)
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_api_user().username, "tm.api.requirement_group.deleted",
        f"{project.code}: {name}", actor_user=current_api_user(),
        object_type="requirement_group", object_id=group_id,
        project_id=project.id, reason=reason,
        changes={"requirement_group": {"old": name, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    return jsonify(deleted=True, id=group_id)


@tm_api_bp.get("/projects/<project_id>/requirements")
@tm_api_required
def api_requirements_list(project_id):
    project = project_or_404(project_id)
    _requirements_enabled(project)
    query = TMRequirement.query.filter_by(project_id=project.id).order_by(
        TMRequirement.identifier)
    if request.args.get("specification_id"):
        query = query.filter(TMRequirement.specification_id == request.args["specification_id"])
    if request.args.get("group_id"):
        query = query.filter(TMRequirement.group_id == request.args["group_id"])
    if request.args.get("status"):
        try:
            query = query.filter(TMRequirement.status == TMRequirementStatus(request.args["status"]))
        except ValueError:
            raise APIError(400, "validation", BAD_STATUS_FILTER_MESSAGE)
    if request.args.get("identifier"):
        query = query.filter(TMRequirement.identifier == request.args["identifier"])
    q = (request.args.get("q") or "").strip()
    if q:
        query = query.join(TMRequirementVersion,
                           (TMRequirementVersion.requirement_id == TMRequirement.id) &
                           (TMRequirementVersion.version == TMRequirement.current_version)).filter(
            TMRequirementVersion.title.ilike(f"%{q}%") |
            TMRequirement.identifier.ilike(f"%{q}%"))
    return paginated(query, lambda row: requirement_json(row))


def _validate_req_location(project, data, existing=None):
    spec_id = data.get("specification_id") or (existing.specification_id if existing else None)
    if not spec_id:
        default_spec = TMRequirementSpecification.query.filter_by(
            project_id=project.id).order_by(
            TMRequirementSpecification.order,
            TMRequirementSpecification.title).first()
        spec_id = default_spec.id if default_spec is not None else None
    spec = req_spec_or_404(project, spec_id)
    group_id = data.get("group_id", existing.group_id if existing else None) or None
    if group_id:
        group = req_group_or_404(project, group_id)
        if group.specification_id != spec.id:
            raise APIError(400, "validation", "group belongs to another specification")
    return spec.id, group_id


@tm_api_bp.post("/projects/<project_id>/requirements")
@tm_api_required
def api_requirement_create(project_id):
    project = project_or_404(project_id)
    _requirements_enabled(project)
    require_project_write(project, REQUIREMENTS_MANAGE_PERMISSION)
    data = json_body()
    title = _text(data, "title", "", 255)
    if not title:
        raise APIError(400, "validation", TITLE_REQUIRED_MESSAGE)
    spec_id, group_id = _validate_req_location(project, data)
    row = TMRequirement(
        project_id=project.id, specification_id=spec_id, group_id=group_id,
        identifier=project.next_identifier("REQ"),
        type=_enum(TMRequirementType, data.get("type", "functional"), "type"),
        status=_enum(TMRequirementStatus, data.get("status", "draft"), "status"),
        priority=_text(data, "priority", "medium", 16) or "medium",
        owner=_text(data, "owner", "", 64),
        external_ref=_text(data, "external_ref", "", 512),
        order=_int(data, "order"), created_by=current_api_user().username)
    db.session.add(row)
    db.session.flush()
    version = TMRequirementVersion(
        requirement_id=row.id, version=1, title=title,
        description=_text(data, "description"),
        author=current_api_user().username,
        change_note=_text(data, "change_note", "created", 512) or "created")
    db.session.add(version)
    db.session.flush()
    record_audit(
        current_api_user().username, "tm.api.requirement.created",
        row.identifier, object_type="requirement", object_id=row.id,
        project_id=project.id,
        content_reference=requirement_version_content_reference(version),
        content_hash=requirement_version_content_hash(version))
    from .extension_svc import notify_after_save
    notify_after_save("requirement", project.id, row.id,
                      actor_username=current_api_user().username,
                      summary=f"created {row.identifier}")
    return jsonify(requirement_json(row, detail=True)), 201


@tm_api_bp.get("/requirements/<req_id>")
@tm_api_required
def api_requirement_get(req_id):
    row = requirement_or_404(req_id)
    project = project_or_404(row.project_id)
    _requirements_enabled(project)
    return jsonify(requirement_json(row, detail=True))


@tm_api_bp.get("/requirements/<req_id>/versions/compare")
@tm_api_required
def api_requirement_version_compare(req_id):
    """Compare two requirement versions.

    Query parameters ``from`` and ``to`` select version numbers. The JSON
    response uses the same word-diff token and safe-highlight representation
    as the test-case version comparison endpoint.
    """
    row = requirement_or_404(req_id)
    project = project_or_404(row.project_id)
    _requirements_enabled(project)
    left, right = _requirement_compare_versions(row)
    return jsonify(compare_requirement_versions(project, row, left, right))


def _current_requirement_version(row):
    version = row.version_row()
    if version is None:
        raise APIError(409, "conflict", "requirement has no current version")
    return version


def _requirement_update_location(project, row, data):
    if "specification_id" not in data and "group_id" not in data:
        return row.specification_id, row.group_id
    return _validate_req_location(project, data, row)


def _optional_enum(enum_cls, data, key, current):
    if key not in data:
        return current
    return _enum(enum_cls, data[key], key)


def _requirement_metadata_updates(row, data):
    updates = {}
    for key, maximum in (("priority", 16), ("owner", 64), ("external_ref", 512)):
        if key in data:
            updates[key] = _text(data, key, getattr(row, key), maximum)
    return updates


def _requirement_content_update(data, version):
    title = _text(data, "title", version.title, 255)
    if not title:
        raise APIError(400, "validation", TITLE_REQUIRED_MESSAGE)
    description = data.get("description", version.description)
    if not isinstance(description, str):
        raise APIError(400, "validation", "description must be a string")
    changed = title != version.title or description != version.description
    return title, description, changed


def _validate_source_mastered_specification(row, data, source_link):
    if "specification_id" not in data:
        return
    bound_specification_id = (
        source_link.binding.specification_id
        if source_link.binding is not None else row.specification_id)
    target_specification_id = (
        data.get("specification_id") or row.specification_id)
    if target_specification_id != bound_specification_id:
        raise APIError(
            409, "source_mastered",
            "externally synchronized requirements cannot move out of "
            "their bound requirement specification")


def _source_mastered_attempted_fields(row, data, version):
    current_values = {
        "title": version.title,
        "description": version.description,
        "type": row.type.value,
        "status": row.status.value,
        "priority": row.priority,
    }
    return [key for key, current in current_values.items()
            if key in data and data[key] != current]


def _reject_source_mastered_requirement_fields(row, data, version):
    """ERS-05 API parity: mapped fields belong to the external source."""
    source_link = source_link_for_requirement(row.id)
    if source_link is None:
        return
    _validate_source_mastered_specification(row, data, source_link)
    attempted = _source_mastered_attempted_fields(row, data, version)
    if attempted:
        raise APIError(
            409, "source_mastered",
            "Mapped fields are mastered by the external requirement source: "
            + ", ".join(attempted))


def _requirement_update_changes(project, row, data, version):
    changes = {
        "location": _requirement_update_location(project, row, data),
        "type": _optional_enum(TMRequirementType, data, "type", row.type),
        "previous_status": row.status,
        "status": _optional_enum(TMRequirementStatus, data, "status", row.status),
        "metadata": _requirement_metadata_updates(row, data),
    }
    title, description, content_changed = _requirement_content_update(data, version)
    changes.update(title=title, description=description,
                   content_changed=content_changed)
    return changes


def _requirement_change_note(data, needs_new_version):
    note = _text(data, "change_note", "", 512)
    if needs_new_version and not note:
        raise APIError(400, "validation",
                       "change_note is required once a requirement leaves Draft or is covered")
    return note


def _apply_requirement_update(row, data, changes):
    row.specification_id, row.group_id = changes["location"]
    row.type = changes["type"]
    row.status = changes["status"]
    for key, value in changes["metadata"].items():
        setattr(row, key, value)
    if "order" in data:
        row.order = _int(data, "order")


def _new_api_requirement_version(row, title, description, note):
    number = allocate_next_requirement_version(row)
    version = TMRequirementVersion(
        requirement_id=row.id, version=number, title=title,
        description=description, author=current_api_user().username,
        change_note=note)
    db.session.add(version)
    db.session.flush()
    return version


def _write_api_requirement_update(row, version, changes):
    if changes["needs_new_version"]:
        return _new_api_requirement_version(
            row, changes["title"], changes["description"], changes["note"])
    if changes["content_changed"]:
        version.title = changes["title"]
        version.description = changes["description"]
    return version


def _audit_api_requirement_update(row, source_number, version, needs_new_version):
    if needs_new_version:
        event = "tm.api.requirement.version_created"
        detail = f"{row.identifier} v{source_number} -> v{version.version}"
    else:
        event = "tm.api.requirement.updated"
        detail = f"{row.identifier} v{version.version}"
    write_audit_record(
        current_api_user().username, event, detail,
        object_type="requirement", object_id=row.id,
        project_id=row.project_id,
        content_reference=requirement_version_content_reference(version),
        content_hash=requirement_version_content_hash(version))
    db.session.commit()


def _requirement_approval_transition(changes) -> bool:
    return (changes["previous_status"] != changes["status"]
            and changes["status"] == TMRequirementStatus.VALID)


def _sign_api_requirement_approval(user, project, row, version, auth):
    if auth is None:
        return None
    return sign_object(
        user, auth, action="requirement_approval",
        object_type="requirement", object_id=row.id,
        object_version=version.version, object_identifier=row.identifier,
        content_hash=requirement_version_content_hash(version),
        project_id=project.id, comment=signature_comment(),
        content_reference=requirement_version_content_reference(version))


@tm_api_bp.patch("/requirements/<req_id>")
@tm_api_required
def api_requirement_update(req_id):
    row = requirement_or_404(req_id)
    project = project_or_404(row.project_id)
    _requirements_enabled(project)
    require_project_write(project, REQUIREMENTS_MANAGE_PERMISSION)
    data = json_body()
    version = _current_requirement_version(row)
    _reject_source_mastered_requirement_fields(row, data, version)
    changes = _requirement_update_changes(project, row, data, version)
    needs_new_version = requirement_content_copy_required(
        version, changes["previous_status"], changes["status"],
        changes["content_changed"])
    changes["needs_new_version"] = needs_new_version
    changes["note"] = _requirement_change_note(data, needs_new_version)
    approval = _requirement_approval_transition(changes)
    signature_auth = _api_signature_auth(
        project, "requirement_approval", object_type="requirement",
        object_id=row.id) if approval else None
    _apply_requirement_update(row, data, changes)
    source_number = version.version
    version = _write_api_requirement_update(row, version, changes)
    if approval:
        _sign_api_requirement_approval(
            current_api_user(), project, row, version, signature_auth)
    _audit_api_requirement_update(row, source_number, version, needs_new_version)
    from .extension_svc import notify_after_save
    notify_after_save("requirement", project.id, row.id,
                      actor_username=current_api_user().username,
                      summary=f"saved {row.identifier} v{version.version}")
    return jsonify(requirement_json(row, detail=True))


@tm_api_bp.delete("/requirements/<req_id>")
@tm_api_required
def api_requirement_delete(req_id):
    row = requirement_or_404(req_id)
    project = project_or_404(row.project_id)
    _requirements_enabled(project)
    require_project_write(project, REQUIREMENTS_MANAGE_PERMISSION)
    if TMReqCaseLink.query.filter_by(requirement_id=row.id).count():
        raise APIError(409, "conflict",
                       "covered requirements cannot be hard-deleted; set status obsolete")
    if source_link_for_requirement(row.id) is not None:
        raise APIError(409, "source_mastered",
                       "externally synchronized requirements cannot be hard-deleted; "
                       "the source workflow must close or remove them")
    from .baseline_svc import requirement_has_baseline_versions
    if requirement_has_baseline_versions(row):
        raise APIError(409, "conflict",
                       "requirements contained in a baseline cannot be hard-deleted; set status obsolete")
    if object_has_signature("requirement", row.id):
        raise APIError(409, "signed_record_immutable",
                       "requirements with electronic signatures cannot be hard-deleted; set status obsolete")
    reason = mandatory_api_reason()
    for version in TMRequirementVersion.query.filter_by(requirement_id=row.id).all():
        db.session.delete(version)
    identifier = row.identifier
    db.session.delete(row)
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_api_user().username, "tm.api.requirement.deleted", identifier,
        actor_user=current_api_user(), object_type="requirement",
        object_id=req_id, project_id=project.id, reason=reason,
        changes={"requirement": {"old": identifier, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    return jsonify(deleted=True, id=req_id, identifier=identifier)


@tm_api_bp.delete("/requirements/<req_id>/versions/<int:version_number>")
@tm_api_required
def api_requirement_version_delete(req_id, version_number):
    """Delete the newest uncovered requirement version."""
    row = requirement_or_404(req_id)
    project = project_or_404(row.project_id)
    _requirements_enabled(project)
    require_project_write(project, REQUIREMENTS_MANAGE_PERMISSION)
    version = row.version_row(version_number)
    if version is None:
        raise APIError(404, "not_found", "requirement version not found")
    if source_link_for_requirement(row.id) is not None:
        raise APIError(409, "source_mastered",
                       "versions of externally synchronized requirements cannot be deleted locally")
    blocker = requirement_version_delete_blocker(version)
    if blocker:
        raise APIError(409, "conflict",
                       f"version {version_number} cannot be deleted: {blocker}")
    reason = mandatory_api_reason()
    identifier = row.identifier
    delete_requirement_version(version)
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_api_user().username,
        "tm.api.requirement.version_deleted",
        f"{identifier} v{version_number}", actor_user=current_api_user(),
        object_type="requirement_version", object_id=f"{req_id}:{version_number}",
        project_id=project.id, reason=reason,
        changes={"requirement_version": {"old": version_number, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    return jsonify(deleted=True, requirement_id=row.id, version=version_number,
                   current_version=row.current_version,
                   version_seq=row.version_seq)


# ---------- plans, entries and builds ----------


def _platforms_for_project(project, raw_ids):
    if raw_ids is None:
        return []
    if not isinstance(raw_ids, list):
        raise APIError(400, "validation", "platform_ids must be a list")
    if raw_ids and not project.opt_platforms:
        raise APIError(400, "validation", "platforms are disabled for this project")
    rows = []
    for pid in dict.fromkeys(x for x in raw_ids if x):
        row = db.session.get(TMPlatform, pid)
        if row is None or row.project_id != project.id:
            raise APIError(400, "validation", "platform_ids must belong to the project")
        rows.append(row)
    return rows


@tm_api_bp.get("/projects/<project_id>/plans")
@tm_api_required
def api_plans_list(project_id):
    project = project_or_404(project_id)
    rows = []
    for plan in TMPlan.query.filter_by(project_id=project.id).order_by(
            TMPlan.identifier).all():
        if not plan_visible_to(current_api_user(), plan):
            continue
        if request.args.get("status") and plan.status.value != request.args["status"]:
            continue
        q = (request.args.get("q") or "").strip().lower()
        if q and q not in plan.name.lower() and q not in plan.identifier.lower():
            continue
        rows.append(plan)
    page, per_page = pagination_args()
    total = len(rows)
    return jsonify(items=[plan_json(row) for row in rows[(page - 1) * per_page:page * per_page]],
                   pagination={"page": page, "per_page": per_page,
                               "total": total,
                               "pages": (total + per_page - 1) // per_page if total else 0})


@tm_api_bp.post("/projects/<project_id>/plans")
@tm_api_required
def api_plan_create(project_id):
    project = project_or_404(project_id)
    require_project_write(project, PLANS_EDIT_PERMISSION)
    data = json_body()
    name = _text(data, "name", "", 255)
    if not name:
        raise APIError(400, "validation", NAME_REQUIRED_MESSAGE)
    for field in ("planned_start", "planned_end"):
        if data.get(field):
            _date(data[field], field)
    status = _enum(TMPlanStatus, data.get("status", "draft"), "status")
    if status not in (TMPlanStatus.DRAFT, TMPlanStatus.ACTIVE):
        raise APIError(400, "validation", "new plans must be draft or active")
    plan = TMPlan(project_id=project.id, identifier=project.next_identifier("PLAN"),
                  name=name, description=_text(data, "description"),
                  status=status,
                  planned_start=(data.get("planned_start") or "")[:10],
                  planned_end=(data.get("planned_end") or "")[:10],
                  owner=_text(data, "owner", current_api_user().username, 64),
                  auto_adopt_newer_versions=_bool(
                      data, "auto_adopt_newer_versions", False),
                  created_by=current_api_user().username)
    db.session.add(plan)
    db.session.flush()
    for platform in _platforms_for_project(project, data.get("platform_ids")):
        db.session.add(TMPlanPlatform(plan_id=plan.id, platform_id=platform.id))
    record_audit(current_api_user().username, "tm.api.plan.created", plan.identifier)
    from .extension_svc import notify_after_save
    notify_after_save("plan", project.id, plan.id,
                      actor_username=current_api_user().username,
                      summary=f"created {plan.identifier}")
    return jsonify(plan_json(plan, detail=True)), 201


@tm_api_bp.get("/plans/<plan_id>")
@tm_api_required
def api_plan_get(plan_id):
    plan = db.session.get(TMPlan, plan_id or "")
    if plan is None:
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    project_or_404(plan.project_id)
    if not plan_visible_to(current_api_user(), plan):
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    return jsonify(plan_json(plan, detail=True))


def _validate_plan_update_access(project, plan, data) -> None:
    if project.is_readonly:
        raise APIError(409, "read_only_project",
                       CLOSED_ARCHIVED_READ_ONLY_MESSAGE)
    if not plan.is_readonly:
        require_plan_write(project, plan, PLANS_EDIT_PERMISSION)
        return
    # PLAN-06 reopen transitions remain possible on a read-only plan;
    # all other fields stay locked.
    if not set(data.keys()).issubset({"status", "reason"}):
        raise APIError(409, "read_only_plan",
                       "completed and archived plans are read-only except reopening")
    if not can_in_plan(current_api_user(), project, plan, PLANS_EDIT_PERMISSION):
        raise APIError(403, "permission",
                       "the token owner does not have the required plan permission")


def _apply_plan_name(plan, data) -> None:
    if "name" not in data:
        return
    name = _text(data, "name", "", 255)
    if not name:
        raise APIError(400, "validation", NAME_REQUIRED_MESSAGE)
    plan.name = name


def _apply_plan_status(plan, data) -> None:
    if "status" not in data:
        return
    desired = _enum(TMPlanStatus, data["status"], "status")
    allowed = {
        (TMPlanStatus.DRAFT, TMPlanStatus.ACTIVE),
        (TMPlanStatus.ACTIVE, TMPlanStatus.COMPLETED),
        (TMPlanStatus.COMPLETED, TMPlanStatus.ARCHIVED),
        (TMPlanStatus.COMPLETED, TMPlanStatus.ACTIVE),
        (TMPlanStatus.ARCHIVED, TMPlanStatus.ACTIVE),
    }
    if desired != plan.status and (plan.status, desired) not in allowed:
        raise APIError(409, "conflict",
                       f"cannot change a {plan.status.value} plan directly to {desired.value}")
    plan.status = desired


def _automatic_plan_baseline_or_raise(user, plan, trigger):
    """Automatic baseline write with API-mapped graceful failures."""
    from .baseline_svc import BaselineError, automatic_plan_baseline
    from .storage_svc import TMStorageError
    try:
        return automatic_plan_baseline(user, plan, trigger)
    except BaselineError as exc:
        db.session.rollback()
        kind = "conflict" if exc.status == 409 else "validation"
        raise APIError(exc.status, kind, str(exc)) from exc
    except TMStorageError as exc:
        db.session.rollback()
        raise APIError(502, "storage", str(exc)) from exc


def _apply_plan_schedule(plan, data) -> None:
    for field in ("planned_start", "planned_end"):
        if field in data:
            if data[field]:
                _date(data[field], field)
            setattr(plan, field, (data[field] or "")[:10])


def _replace_plan_platforms(project, plan, data) -> None:
    if "platform_ids" not in data:
        return
    for row in TMPlanPlatform.query.filter_by(plan_id=plan.id).all():
        db.session.delete(row)
    db.session.flush()
    for platform in _platforms_for_project(project, data.get("platform_ids")):
        db.session.add(TMPlanPlatform(plan_id=plan.id, platform_id=platform.id))


def require_unsigned_plan_content(plan, data=None) -> None:
    if not object_has_signature("plan", plan.id):
        return
    if data is None or PLAN_CONTENT_UPDATE_KEYS.intersection(data):
        raise APIError(409, "signed_record_immutable",
                       SIGNED_RECORD_IMMUTABLE_MESSAGE)


def require_unsigned_build_content(row, data=None) -> None:
    if not object_has_signature("build", row.id):
        return
    if data is None or BUILD_CONTENT_UPDATE_KEYS.intersection(data):
        raise APIError(409, "signed_record_immutable",
                       SIGNED_RECORD_IMMUTABLE_MESSAGE)


def _api_plan_signature_action(before_status, desired_status):
    if (before_status == TMPlanStatus.DRAFT
            and desired_status == TMPlanStatus.ACTIVE):
        return "plan_approval"
    if (before_status == TMPlanStatus.ACTIVE
            and desired_status == TMPlanStatus.COMPLETED):
        return "plan_completion"
    return None


def _sign_api_plan_state(user, project, plan, action, auth):
    if auth is None:
        return None
    return sign_object(
        user, auth, action=action, object_type="plan", object_id=plan.id,
        object_version=plan.status.value, object_identifier=plan.identifier,
        content_hash=plan_content_hash(plan), project_id=project.id,
        comment=signature_comment(),
        content_reference=f"tm.test_plan/{plan.id}/{plan.status.value}")


def _sign_api_build_closure(user, project, build, auth):
    if auth is None:
        return None
    return sign_object(
        user, auth, action="build_closure", object_type="build",
        object_id=build.id, object_version=build.state.value,
        object_identifier=build.name, content_hash=build_content_hash(build),
        project_id=project.id, comment=signature_comment(),
        content_reference=f"tm.build/{build.id}/{build.state.value}")


def _apply_plan_update_fields(project, plan, data) -> None:
    _apply_plan_name(plan, data)
    if "description" in data:
        plan.description = _text(data, "description")
    _apply_plan_status(plan, data)
    _apply_plan_schedule(plan, data)
    if "owner" in data:
        plan.owner = _text(data, "owner", "", 64)
    if "auto_adopt_newer_versions" in data:
        plan.auto_adopt_newer_versions = _bool(
            data, "auto_adopt_newer_versions")
    _replace_plan_platforms(project, plan, data)


def _completion_baseline_for_plan_update(user, plan, before_status):
    if (before_status != TMPlanStatus.COMPLETED
            and plan.status == TMPlanStatus.COMPLETED):
        return _automatic_plan_baseline_or_raise(
            user, plan, "plan_completion")
    return None


def _write_api_plan_update_audit(user, project, plan, before_status,
                                 status_reason, baseline) -> None:
    audit_changes = {}
    if plan.status != before_status:
        audit_changes["status"] = {"old": before_status.value,
                                   "new": plan.status.value}
    write_audit_record(
        user.username, "tm.api.plan.updated", plan.identifier,
        actor_user=user, object_type="test_plan",
        object_id=plan.id, project_id=project.id, reason=status_reason,
        event_code=(audit_events.AUDIT_EVENT_TM_OBJECT_STATUS_CHANGED
                    if plan.status != before_status else None),
        changes=audit_changes,
        enforce_reason=bool(status_reason or plan.status != before_status))
    if baseline is not None:
        write_audit_record(
            user.username, "tm.baseline.created",
            f"{project.code}: automatic plan baseline {baseline.name}",
            actor_user=user, object_type="baseline",
            object_id=baseline.id, project_id=project.id)


@tm_api_bp.patch("/plans/<plan_id>")
@tm_api_required
def api_plan_update(plan_id):
    plan = db.session.get(TMPlan, plan_id or "")
    if plan is None:
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    project = project_or_404(plan.project_id)
    if not plan_visible_to(current_api_user(), plan):
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    data = json_body()
    _validate_plan_update_access(project, plan, data)
    before_status = plan.status
    status_reason = ""
    desired_status = (_enum(TMPlanStatus, data["status"], "status")
                      if "status" in data else before_status)
    if "status" in data and desired_status != before_status:
        status_reason = mandatory_api_reason(
            audit_events.AUDIT_EVENT_TM_OBJECT_STATUS_CHANGED)
    require_unsigned_plan_content(plan, data)
    signature_action = _api_plan_signature_action(before_status, desired_status)
    signature_auth = (_api_signature_auth(
        project, signature_action, object_type="test_plan", object_id=plan.id)
        if signature_action else None)
    user = current_api_user()
    try:
        baseline_signature_auth = automatic_baseline_signature_auth(
            user, project, signature_auth, object_type="test_plan",
            object_id=plan.id) if signature_action == "plan_completion" else None
    except SignatureAuthenticationError as exc:
        db.session.rollback()
        raise APIError(401, "authentication", str(exc)) from exc
    _apply_plan_update_fields(project, plan, data)
    baseline = _completion_baseline_for_plan_update(user, plan, before_status)
    if baseline is not None:
        sign_baseline_creation(user, baseline_signature_auth, project, baseline,
                               comment=signature_comment())
    if signature_action:
        _sign_api_plan_state(user, project, plan,
                             signature_action, signature_auth)
    _write_api_plan_update_audit(
        user, project, plan, before_status, status_reason, baseline)
    db.session.commit()
    from .extension_svc import notify_after_save
    notify_after_save("plan", project.id, plan.id,
                      actor_username=user.username,
                      summary=f"saved {plan.identifier}")
    return jsonify(plan_json(plan, detail=True))


def _adoption_change_payload(row):
    return {"entry_id": row.entry.id, "case_id": row.case.id,
            "case_identifier": row.case.identifier,
            "from_version_id": row.pinned_version.id,
            "from_version": row.pinned_version.version,
            "to_version_id": row.newest_version.id,
            "to_version": row.newest_version.version,
            "comparison_url": adoption_comparison_url(
                row.case.id, row.pinned_version.version,
                row.newest_version.version)}


@tm_api_bp.post("/plans/<plan_id>/adopt-versions")
@tm_api_required(write_optional=True)
def api_plan_adopt_versions(plan_id):
    """Adopt newer versions in a plan after explicit preview/confirmation."""
    plan = db.session.get(TMPlan, plan_id or "")
    if plan is None:
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    project = project_or_404(plan.project_id)
    if not plan_visible_to(current_api_user(), plan):
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    require_plan_write(project, plan, PLANS_ADOPT_PERMISSION)
    if plan.is_readonly:
        raise APIError(409, "read_only_plan", PLAN_READ_ONLY_MESSAGE)
    data = json_body()
    dry_run = _bool(data, "dry_run", True)
    if not dry_run and current_api_token().read_only:
        raise APIError(403, "read_only_token",
                       "read-only tokens may only run adoption dry-runs")
    scope = _text(data, "scope", "all", 32) or "all"
    entry_ids = data.get("entry_ids") or []
    if not isinstance(entry_ids, list) or any(
            not isinstance(value, str) for value in entry_ids):
        raise APIError(400, "validation",
                       "entry_ids must be a list of strings")
    try:
        candidates = select_adoption_candidates(
            plan, project, scope=scope, entry_ids=entry_ids,
            suite_id=_text(data, "suite_id", "", 64))
    except ValueError:
        raise APIError(400, "validation",
                       "scope must be entry, selection, suite or all")
    preview = [_adoption_change_payload(row) for row in candidates]
    if dry_run:
        return jsonify(dry_run=True, count=len(preview), changes=preview,
                       mutated=False)
    require_unsigned_plan_content(plan)
    changes = apply_adoption(candidates)
    run = None
    audit_detail = ""
    if changes:
        run = persist_adoption_run(
            plan, project, changes, current_api_user().username, "api")
        audit_detail = adoption_audit_detail(plan, changes, run)
        record_audit(current_api_user().username,
                     "tm.plan.version_adoption", audit_detail)
    return jsonify(dry_run=False, count=len(changes), changes=changes,
                   adoption_run_id=run.id if run else None,
                   mutated=bool(changes))


@tm_api_bp.delete("/plans/<plan_id>")
@tm_api_required
def api_plan_delete(plan_id):
    plan = db.session.get(TMPlan, plan_id or "")
    if plan is None:
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    project = project_or_404(plan.project_id)
    require_plan_write(project, plan, PLANS_EDIT_PERMISSION)
    require_unsigned_plan_content(plan)
    if any(object_has_signature("build", build.id) for build in plan.builds):
        raise APIError(409, "signed_record_immutable",
                       "plans containing signed builds cannot be hard-deleted")
    if TMExecution.query.filter_by(plan_id=plan.id).count():
        raise APIError(409, "conflict", "plans with execution history cannot be hard-deleted")
    from .baseline_models import TMBaseline
    if TMBaseline.query.filter_by(plan_id=plan.id).count():
        raise APIError(409, "conflict",
                       "plans referenced by baselines cannot be hard-deleted; delete the baseline first")
    reason = mandatory_api_reason()
    identifier = plan.identifier
    db.session.delete(plan)
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_api_user().username, "tm.api.plan.deleted", identifier,
        actor_user=current_api_user(), object_type="test_plan",
        object_id=plan_id, project_id=project.id, reason=reason,
        changes={"test_plan": {"old": identifier, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    return jsonify(deleted=True, id=plan_id, identifier=identifier)


@tm_api_bp.post("/plans/<plan_id>/entries")
@tm_api_required
def api_plan_entry_create(plan_id):
    plan = db.session.get(TMPlan, plan_id or "")
    if plan is None:
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    project = project_or_404(plan.project_id)
    if not plan_visible_to(current_api_user(), plan):
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    require_plan_write(project, plan, PLANS_EDIT_PERMISSION)
    if plan.is_readonly:
        raise APIError(409, "read_only_plan", PLAN_READ_ONLY_MESSAGE)
    require_unsigned_plan_content(plan)
    data = json_body()
    case = case_or_404(data.get("case_id"), project)
    eligibility_error = plan_case_eligibility_error(case, project=project)
    if eligibility_error:
        raise APIError(409, "conflict", eligibility_error)
    if TMPlanEntry.query.filter_by(plan_id=plan.id, case_id=case.id).first():
        raise APIError(409, "conflict", "case is already in this plan")
    version_id = data.get("pinned_version_id") or ""
    version = (db.session.get(TMTestCaseVersion, version_id) if version_id
               else newest_eligible_version(case, project))
    if version is None or version.case_id != case.id:
        raise APIError(400, "validation", "pinned_version_id must belong to the case")
    try:
        position = int(data.get("position") or len(plan.entries))
    except (TypeError, ValueError):
        raise APIError(400, "validation", "position must be an integer")
    urgency = _text(data, "urgency", "", 16)
    if urgency and urgency not in {"low", "medium", "high"}:
        raise APIError(400, "validation", "urgency must be low, medium or high")
    row = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                      pinned_version_id=version.id, position=position,
                      urgency=urgency)
    db.session.add(row)
    record_audit(current_api_user().username, "tm.api.plan_entry.added",
                 f"{plan.identifier}: {case.identifier}")
    return jsonify(plan_entry_json(row)), 201


@tm_api_bp.delete("/plan-entries/<entry_id>")
@tm_api_required
def api_plan_entry_delete(entry_id):
    row = db.session.get(TMPlanEntry, entry_id or "")
    if row is None:
        raise APIError(404, "not_found", "plan entry not found")
    plan = db.session.get(TMPlan, row.plan_id)
    project = project_or_404(plan.project_id)
    if not plan_visible_to(current_api_user(), plan):
        raise APIError(404, "not_found", "plan entry not found")
    require_plan_write(project, plan, PLANS_EDIT_PERMISSION)
    require_unsigned_plan_content(plan)
    has_results = TMExecution.query.filter_by(plan_id=plan.id, case_id=row.case_id).count() > 0
    detach = request.args.get("detach") == "1"
    if has_results and not detach:
        raise APIError(409, "conflict",
                       "entry has executions; repeat with detach=1 to keep history as detached")
    if has_results:
        row.detached = True
    else:
        db.session.delete(row)
    record_audit(current_api_user().username, "tm.api.plan_entry.removed",
                 f"{plan.identifier}: {row.case_id[:8]}{' detached' if has_results else ''}")
    return jsonify(deleted=not has_results, detached=has_results, id=entry_id)


def build_or_404(plan, build_id):
    row = db.session.get(TMBuild, build_id or "")
    if row is None or row.plan_id != plan.id:
        raise APIError(404, "not_found", BUILD_NOT_FOUND_MESSAGE)
    return row


@tm_api_bp.get("/plans/<plan_id>/builds")
@tm_api_required
def api_builds_list(plan_id):
    plan = db.session.get(TMPlan, plan_id or "")
    if plan is None:
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    project_or_404(plan.project_id)
    if not plan_visible_to(current_api_user(), plan):
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    query = TMBuild.query.filter_by(plan_id=plan.id).order_by(TMBuild.created_at)
    if request.args.get("state"):
        try:
            query = query.filter(TMBuild.state == TMBuildState(request.args["state"]))
        except ValueError:
            raise APIError(400, "validation", "bad state filter")
    if request.args.get("active") in {"0", "1"}:
        query = query.filter(TMBuild.active == (request.args["active"] == "1"))
    return paginated(query, build_json)


@tm_api_bp.post("/plans/<plan_id>/builds")
@tm_api_required
def api_build_create(plan_id):
    plan = db.session.get(TMPlan, plan_id or "")
    if plan is None:
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    project = project_or_404(plan.project_id)
    require_plan_write(project, plan, PLANS_EDIT_PERMISSION)
    data = json_body()
    name = _text(data, "name", "", 255)
    if not name:
        raise APIError(400, "validation", NAME_REQUIRED_MESSAGE)
    if TMBuild.query.filter_by(plan_id=plan.id, name=name).first():
        raise APIError(409, "conflict", "build name already exists in this plan")
    if data.get("release_date"):
        _date(data["release_date"], "release_date")
    row = TMBuild(plan_id=plan.id, name=name,
                  description=_text(data, "description"),
                  release_date=(data.get("release_date") or "")[:10],
                  state=_enum(TMBuildState, data.get("state", "open"), "state"),
                  product_version=_text(data, "product_version", "", 128),
                  carry_forward=_bool(data, "carry_forward"),
                  active=_bool(data, "active", True),
                  created_by=current_api_user().username)
    db.session.add(row)
    record_audit(current_api_user().username, "tm.api.build.created",
                 f"{plan.identifier}: {name}")
    return jsonify(build_json(row)), 201


@tm_api_bp.get("/builds/<build_id>")
@tm_api_required
def api_build_get(build_id):
    row = db.session.get(TMBuild, build_id or "")
    if row is None:
        raise APIError(404, "not_found", BUILD_NOT_FOUND_MESSAGE)
    plan = db.session.get(TMPlan, row.plan_id)
    project_or_404(plan.project_id)
    if not plan_visible_to(current_api_user(), plan):
        raise APIError(404, "not_found", BUILD_NOT_FOUND_MESSAGE)
    return jsonify(build_json(row, detail=True))


def _apply_build_name(plan, row, data) -> None:
    if "name" not in data:
        return
    name = _text(data, "name", "", 255)
    if not name:
        raise APIError(400, "validation", NAME_REQUIRED_MESSAGE)
    clash = TMBuild.query.filter(TMBuild.plan_id == plan.id,
                                 TMBuild.name == name,
                                 TMBuild.id != row.id).first()
    if clash:
        raise APIError(409, "conflict", "build name already exists in this plan")
    row.name = name


def _apply_build_text_fields(row, data) -> None:
    for key in ("description", "product_version", "release_date"):
        if key in data:
            if key == "release_date" and data[key]:
                _date(data[key], key)
            setattr(row, key, _text(data, key, getattr(row, key),
                                    128 if key == "product_version" else None))


def _build_status_change_reason(data, before_state):
    if ("state" in data and
            _enum(TMBuildState, data["state"], "state") != before_state):
        return mandatory_api_reason(audit_events.AUDIT_EVENT_TM_OBJECT_STATUS_CHANGED)
    return ""


def _apply_build_update_fields(plan, row, data) -> None:
    _apply_build_name(plan, row, data)
    _apply_build_text_fields(row, data)
    if "state" in data:
        row.state = _enum(TMBuildState, data["state"], "state")
    for key in ("carry_forward", "active"):
        if key in data:
            setattr(row, key, _bool(data, key))


def _closed_build_baseline(plan, row, before_state):
    if before_state == TMBuildState.OPEN and row.state == TMBuildState.CLOSED:
        return _automatic_plan_baseline_or_raise(
            current_api_user(), plan, "build_close")
    return None


def _build_update_flag_changes(row, before_state, before_active):
    changes = []
    if row.state != before_state:
        changes.append(f"state {before_state.value} -> {row.state.value}")
    if row.active != before_active:
        changes.append(f"active {before_active} -> {row.active}")
    return changes


def _build_update_audit_changes(row, before_state, before_active):
    changes = {}
    if row.state != before_state:
        changes["state"] = {"old": before_state.value,
                            "new": row.state.value}
    if row.active != before_active:
        changes["active"] = {"old": before_active, "new": row.active}
    return changes


def _write_build_update_audit(project, plan, row, before_state, before_active,
                              status_reason):
    from ..audit_foundation import write_audit_record
    flag_changes = _build_update_flag_changes(row, before_state, before_active)
    detail = f"{plan.identifier}: {row.name}"
    if flag_changes:
        detail += " (" + "; ".join(flag_changes) + ")"
    write_audit_record(
        current_api_user().username, "tm.api.build.updated", detail,
        actor_user=current_api_user(), object_type="build", object_id=row.id,
        project_id=project.id, reason=status_reason,
        event_code=(audit_events.AUDIT_EVENT_TM_OBJECT_STATUS_CHANGED if row.state != before_state
                    else None),
        changes=_build_update_audit_changes(row, before_state, before_active),
        enforce_reason=bool(status_reason or row.state != before_state))


def _write_closed_build_baseline_audit(project, baseline):
    if baseline is None:
        return
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_api_user().username, "tm.baseline.created",
        f"{project.code}: automatic plan baseline {baseline.name}",
        actor_user=current_api_user(), object_type="baseline",
        object_id=baseline.id, project_id=project.id)


@tm_api_bp.patch("/builds/<build_id>")
@tm_api_required
def api_build_update(build_id):
    row = db.session.get(TMBuild, build_id or "")
    if row is None:
        raise APIError(404, "not_found", BUILD_NOT_FOUND_MESSAGE)
    plan = db.session.get(TMPlan, row.plan_id)
    project = project_or_404(plan.project_id)
    require_plan_write(project, plan, PLANS_EDIT_PERMISSION)
    data = json_body()
    before_state = row.state
    before_active = row.active
    status_reason = _build_status_change_reason(data, before_state)
    closing = before_state == TMBuildState.OPEN and "state" in data and \
        _enum(TMBuildState, data["state"], "state") == TMBuildState.CLOSED
    require_unsigned_build_content(row, data)
    if closing:
        from ..audit_review import build_close_review_blocker
        blocker = build_close_review_blocker(row)
        if blocker:
            raise APIError(409, "audit_review_required", blocker)
    signature_auth = (_api_signature_auth(
        project, "build_closure", object_type="build", object_id=row.id)
        if closing else None)
    user = current_api_user()
    try:
        baseline_signature_auth = automatic_baseline_signature_auth(
            user, project, signature_auth, object_type="build", object_id=row.id) \
            if closing else None
    except SignatureAuthenticationError as exc:
        db.session.rollback()
        raise APIError(401, "authentication", str(exc)) from exc
    _apply_build_update_fields(plan, row, data)
    baseline = _closed_build_baseline(plan, row, before_state)
    if baseline is not None:
        sign_baseline_creation(user, baseline_signature_auth, project, baseline,
                               comment=signature_comment())
    if closing:
        _sign_api_build_closure(user, project, row,
                                signature_auth)
    _write_build_update_audit(
        project, plan, row, before_state, before_active, status_reason)
    _write_closed_build_baseline_audit(project, baseline)
    db.session.commit()
    return jsonify(build_json(row))


@tm_api_bp.delete("/builds/<build_id>")
@tm_api_required
def api_build_delete(build_id):
    row = db.session.get(TMBuild, build_id or "")
    if row is None:
        raise APIError(404, "not_found", BUILD_NOT_FOUND_MESSAGE)
    plan = db.session.get(TMPlan, row.plan_id)
    project = project_or_404(plan.project_id)
    require_plan_write(project, plan, PLANS_EDIT_PERMISSION)
    require_unsigned_build_content(row)
    if TMExecution.query.filter_by(build_id=row.id).count():
        raise APIError(409, "conflict", "builds with execution history cannot be deleted")
    reason = mandatory_api_reason()
    name = row.name
    db.session.delete(row)
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_api_user().username, "tm.api.build.deleted",
        f"{plan.identifier}: {name}",
        actor_user=current_api_user(), object_type="build", object_id=build_id,
        project_id=project.id, reason=reason,
        changes={"build": {"old": name, "new": ""}}, enforce_reason=True)
    db.session.commit()
    return jsonify(deleted=True, id=build_id)


# ---------- executions / stable external result-intake contract ----------


def _parse_instant(value, field="executed_at"):
    if value in (None, ""):
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        raise APIError(400, "validation", f"{field} must be an ISO-8601 timestamp")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    # TM execution rows predate timezone-aware storage and use UTC-naive
    # values across the module; keep the representation consistent. This is
    # source-record content preserved under RES-04, not the server-side
    # ingestion timestamp exposed separately as recorded_at.
    return parsed.astimezone(timezone.utc).replace(tzinfo=None)


def execution_or_404(execution_id):
    row = db.session.get(TMExecution, execution_id or "")
    if row is None:
        raise APIError(404, "not_found", EXECUTION_NOT_FOUND_MESSAGE)
    plan = db.session.get(TMPlan, row.plan_id)
    if plan is None:
        raise APIError(404, "not_found", EXECUTION_NOT_FOUND_MESSAGE)
    project_or_404(plan.project_id)
    if not plan_visible_to(current_api_user(), plan):
        raise APIError(404, "not_found", EXECUTION_NOT_FOUND_MESSAGE)
    project = db.session.get(TMProject, plan.project_id)
    entry = TMPlanEntry.query.filter_by(plan_id=plan.id,
                                        case_id=row.case_id).first()
    if project is not None and not assigned_entry_visible(
            current_api_user(), project, plan, entry, row.build_id,
            row.platform_id):
        raise APIError(404, "not_found", EXECUTION_NOT_FOUND_MESSAGE)
    return row, plan


@tm_api_bp.get("/projects/<project_id>/executions")
@tm_api_required
def api_executions_list(project_id):
    project = project_or_404(project_id)
    query = _api_execution_query(project)
    visible = _visible_api_executions(project, query.all())
    page, per_page = pagination_args()
    total = len(visible)
    rows = visible[(page - 1) * per_page:page * per_page]
    return jsonify(items=[execution_json(row) for row in rows],
                   pagination={"page": page, "per_page": per_page,
                               "total": total,
                               "pages": (total + per_page - 1) // per_page if total else 0})


def _api_execution_query(project):
    query = TMExecution.query.join(TMPlan, TMExecution.plan_id == TMPlan.id).filter(
        TMPlan.project_id == project.id)
    visible_plan_ids = [p.id for p in TMPlan.query.filter_by(project_id=project.id).all()
                        if plan_visible_to(current_api_user(), p)]
    query = query.filter(TMExecution.plan_id.in_(visible_plan_ids or [""]))
    for param, column in (("plan_id", TMExecution.plan_id),
                          ("build_id", TMExecution.build_id),
                          ("case_id", TMExecution.case_id),
                          ("platform_id", TMExecution.platform_id)):
        if request.args.get(param):
            query = query.filter(column == request.args[param])
    if request.args.get("status"):
        try:
            query = query.filter(TMExecution.status == TMResultStatus(request.args["status"]))
        except ValueError:
            raise APIError(400, "validation", BAD_STATUS_FILTER_MESSAGE)
    if request.args.get("origin"):
        try:
            query = query.filter(TMExecution.origin == TMResultOrigin(request.args["origin"]))
        except ValueError:
            raise APIError(400, "validation", "bad origin filter")
    return query.order_by(*execution_order_clause(descending=True))


def _visible_api_executions(project, candidates):
    visible = []
    entry_cache = {}
    for row in candidates:
        plan = db.session.get(TMPlan, row.plan_id)
        key = (row.plan_id, row.case_id)
        if key not in entry_cache:
            entry_cache[key] = TMPlanEntry.query.filter_by(
                plan_id=row.plan_id, case_id=row.case_id).first()
        if plan is not None and assigned_entry_visible(
                current_api_user(), project, plan, entry_cache[key],
                row.build_id, row.platform_id):
            visible.append(row)
    return visible


@tm_api_bp.get("/executions/<execution_id>")
@tm_api_required
def api_execution_get(execution_id):
    row, _plan = execution_or_404(execution_id)
    return jsonify(execution_json(row, detail=True))


def _api_dependency_override(project, plan, case, build, platform_id, data):
    """Enforce REL-06 for API-recorded results; return an audit comment."""
    if not project.opt_enforce_dependencies:
        return ""
    blockers = unpassed_dependencies(plan, case, build.id, platform_id)
    if not blockers:
        return ""
    comment = _text(data, "dependency_override_comment", "", 512).strip()
    allowed = _bool(data, "dependency_override") and comment and \
        can_in_plan(current_api_user(), project, plan,
                    "dependencies.override")
    if not allowed:
        raise APIError(
            409, "dependency_blocked",
            "result recording is blocked because " +
            dependency_blocker_text(blockers),
            {"dependencies": [{
                "case_id": row["case"].id if row["case"] else "",
                "identifier": row["case"].identifier if row["case"] else "",
                "result": row["result"],
            } for row in blockers],
             "override": "dependency_override=true requires a mandatory "
                         "dependency_override_comment and the override "
                         "dependency block permission"})
    return comment


def _api_signature_auth(project, action, *, object_type="", object_id=""):
    try:
        return prepare_signature(current_api_user(), project, action,
                                 object_type=object_type, object_id=object_id)
    except SignatureAuthenticationError as exc:
        db.session.rollback()
        raise APIError(401, "authentication", str(exc)) from exc


def _sign_api_execution_if_needed(user, project, row, action, auth):
    if auth is None:
        return None
    db.session.flush()
    return sign_object(
        user, auth, action=action, object_type="execution",
        object_id=row.id, object_version=row.sequence,
        object_identifier=f"execution #{row.sequence}",
        content_hash=execution_content_hash(row), project_id=project.id,
        comment=signature_comment(),
        content_reference=f"tm.execution/{row.id}")


@tm_api_bp.post("/plans/<plan_id>/executions")
@tm_api_required
def api_execution_create(plan_id):
    """Stable integration contract for external and manual results.

    Required JSON: ``case_id``, ``build_id`` and ``status``. Optional:
    ``platform_id``, ``inventory_item_id``, ``origin`` (``manual`` or
    ``automated``), ``executed_at``, ``duration_seconds``, ``notes`` and a
    ``steps`` list of ``{position,status,actual}``. ``executed_at`` is
    source-record content preserved under RES-04; the authoritative ingestion
    instant is always server-assigned ``recorded_at`` and can never be
    supplied. Every call appends an immutable execution row;
    effective-result calculation remains the
    module's latest/precedence logic rather than an API-side overwrite.
    """
    plan, project = _execution_create_context(plan_id)
    data = json_body()
    case, build, entry = _execution_create_subject(project, plan, data)
    status = _enum(TMResultStatus, data.get("status"), "status")
    origin = _enum(TMResultOrigin, data.get("origin", "manual"), "origin")
    if origin == TMResultOrigin.IMPORT:
        raise APIError(400, "validation",
                       "origin must be manual or automated for result intake")
    platform_id = _execution_platform_id(project, plan, entry, build, data)
    dependency_comment = _api_dependency_override(
        project, plan, case, build, platform_id, data)
    inventory_id = _execution_inventory_id(project, data)
    duration = _execution_duration(data)
    if "recorded_at" in data:
        raise APIError(400, "validation",
                       "recorded_at is server-assigned and cannot be supplied")
    signature_auth = _api_signature_auth(
        project, "result_recording", object_type="test_plan", object_id=plan.id)
    row = TMExecution(
        plan_id=plan.id, case_id=case.id, build_id=build.id,
        platform_id=platform_id, inventory_item_id=inventory_id,
        case_version_id=entry.pinned_version_id, status=status,
        origin=origin, executor=current_api_user().username,
        executed_at=_parse_instant(data.get("executed_at")) or utcnow_naive(),
        duration_seconds=duration, notes=_text(data, "notes"))
    db.session.add(row)
    db.session.flush()
    _write_api_execution_steps(row, data.get("steps") or [])
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_api_user().username, "tm.api.execution.recorded",
        f"{plan.identifier}: {status.value} ({origin.value})",
        actor_user=current_api_user(), object_type="execution_result",
        object_id=row.id, project_id=project.id,
        changes={"status": {"old": "", "new": status.value},
                 "origin": {"old": "", "new": origin.value}})
    if dependency_comment:
        write_audit_record(
            current_api_user().username,
            API_DEPENDENCY_OVERRIDE_EVENT,
            f"{plan.identifier}: {case.identifier}; {dependency_comment}",
            actor_user=current_api_user(), object_type="test_case",
            object_id=case.id, project_id=project.id,
            reason=dependency_comment, enforce_reason=True)
    _sign_api_execution_if_needed(current_api_user(), project, row,
                                  "result_recording", signature_auth)
    db.session.commit()
    from .extension_svc import notify_after_result
    notify_after_result(row, actor_username=current_api_user().username)
    return jsonify(execution_json(row, detail=True)), 201


def _execution_create_context(plan_id):
    plan = db.session.get(TMPlan, plan_id or "")
    if plan is None:
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    project = project_or_404(plan.project_id)
    if not plan_visible_to(current_api_user(), plan):
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    if plan.is_readonly:
        raise APIError(409, "read_only_plan", PLAN_READ_ONLY_MESSAGE)
    require_plan_write(project, plan, "execute")
    return plan, project


def _execution_create_subject(project, plan, data):
    case = case_or_404(data.get("case_id"), project)
    build = build_or_404(plan, data.get("build_id"))
    if build.state != TMBuildState.OPEN:
        raise APIError(409, "closed_build", "only open builds accept new executions")
    entry = TMPlanEntry.query.filter_by(plan_id=plan.id, case_id=case.id).first()
    if entry is None or entry.detached:
        raise APIError(404, "not_found", "case is not an active entry in this plan")
    return case, build, entry


def _execution_platform_id(project, plan, entry, build, data):
    platform_id = data.get("platform_id") or None
    if platform_id and not project.opt_platforms:
        raise APIError(400, "validation", "platforms are disabled for this project")
    if platform_id and platform_id not in [p.id for p in plan.platforms]:
        raise APIError(400, "validation", "platform_id is not part of this plan")
    if not assigned_entry_visible(current_api_user(), project, plan, entry,
                                  build.id, platform_id):
        raise APIError(404, "not_found", "case is not an assigned entry in this plan")
    return platform_id


def _execution_inventory_id(project, data):
    inventory_id = data.get("inventory_item_id") or None
    if not inventory_id:
        return None
    item = db.session.get(TMInventoryItem, inventory_id)
    if not project.opt_inventory or item is None or item.project_id != project.id:
        raise APIError(400, "validation", "inventory_item_id is not available in this project")
    if not item.active:
        raise APIError(400, "validation", "inactive inventory items cannot run new executions")
    return inventory_id


def _execution_duration(data):
    duration = data.get("duration_seconds")
    if duration is None:
        return None
    try:
        duration = int(duration)
        if duration < 0:
            raise ValueError
    except (TypeError, ValueError):
        raise APIError(400, "validation", "duration_seconds must be a non-negative integer")
    return duration


def _write_api_execution_steps(row, steps) -> None:
    if not isinstance(steps, list):
        raise APIError(400, "validation", "steps must be a list")
    for index, item in enumerate(steps):
        if not isinstance(item, dict):
            raise APIError(400, "validation", "each step result must be an object")
        step_status = item.get("status")
        if step_status in (None, ""):
            continue
        try:
            parsed_status = TMResultStatus(step_status)
        except ValueError:
            raise APIError(400, "validation", "bad step status")
        try:
            position = int(item.get("position", index))
        except (TypeError, ValueError):
            raise APIError(400, "validation", "step position must be an integer")
        db.session.add(TMExecutionStep(
            execution_id=row.id, position=position, status=parsed_status,
            actual=str(item.get("actual") or "")[:2000]))


def _require_latest_api_execution(row, plan):
    rows = executions_for(plan.id, row.case_id, row.build_id, row.platform_id)
    if not rows or rows[0].id != row.id:
        raise APIError(409, "conflict", "only the latest execution record can be corrected")


def _api_execution_correction_allowed(user, project, plan, row):
    own_grace = row.executor == user.username and within_grace(row) and \
        can_in_plan(user, project, plan, "results.correct_own")
    manager = can_in_plan(user, project, plan, "results.correct_others")
    return own_grace or manager


def _apply_api_execution_correction(project, plan, row, data):
    dependency_comment = ""
    if "status" in data:
        case = db.session.get(TMTestCase, row.case_id)
        build = db.session.get(TMBuild, row.build_id)
        if case is not None and build is not None:
            dependency_comment = _api_dependency_override(
                project, plan, case, build, row.platform_id, data)
        row.status = _enum(TMResultStatus, data["status"], "status")
    if "notes" in data:
        row.notes = _text(data, "notes")
    if "duration_seconds" in data:
        value = data.get("duration_seconds")
        try:
            row.duration_seconds = int(value) if value is not None else None
        except (TypeError, ValueError):
            raise APIError(400, "validation", "duration_seconds must be an integer")
    return dependency_comment


def _audit_api_execution_correction(user, plan, row, old, dependency_comment):
    record_audit(user.username, "tm.api.execution.corrected",
                 f"{plan.identifier}/{row.case_id[:8]}: {old} -> {row.status.value}")
    if not dependency_comment:
        return
    case = db.session.get(TMTestCase, row.case_id)
    identifier = case.identifier if case else row.case_id[:8]
    record_audit(user.username, API_DEPENDENCY_OVERRIDE_EVENT,
                 f"{plan.identifier}: {identifier}; {dependency_comment}")


def _corrected_api_execution_copy(user, row, data, project, plan):
    """Build the immutable successor record for a signed execution."""
    correction = TMExecution(
        plan_id=row.plan_id, case_id=row.case_id, build_id=row.build_id,
        platform_id=row.platform_id,
        inventory_item_id=row.inventory_item_id,
        case_version_id=row.case_version_id, status=row.status,
        origin=TMResultOrigin.MANUAL, executor=user.username,
        executed_at=utcnow_naive(),
        duration_seconds=row.duration_seconds, notes=row.notes,
        corrections=row.corrections)
    db.session.add(correction)
    db.session.flush()
    for step in row.step_results:
        db.session.add(TMExecutionStep(
            execution_id=correction.id, position=step.position,
            status=step.status, actual=step.actual))
    dependency_comment = _apply_api_execution_correction(
        project, plan, correction, data)
    correction.corrections = row.corrections + 1
    return correction, dependency_comment


@tm_api_bp.patch("/executions/<execution_id>")
@tm_api_required
def api_execution_correct(execution_id):
    """Audited correction of a latest execution record.

    Unsigned rows retain the existing in-place grace-window correction path.
    A signed row is immutable evidence, so correction instead creates one
    successor record with a mandatory reason while the original row and its
    signature remain visible.
    """
    row, plan = execution_or_404(execution_id)
    project = project_or_404(plan.project_id)
    if project.is_readonly:
        raise APIError(409, "read_only_project",
                       CLOSED_ARCHIVED_READ_ONLY_MESSAGE)
    data = json_body()
    _require_latest_api_execution(row, plan)
    user = current_api_user()
    if not _api_execution_correction_allowed(user, project, plan, row):
        raise APIError(403, "permission", "the token owner cannot correct this result")
    from ..audit_foundation import require_valid_reason, write_audit_record
    try:
        reason = require_valid_reason("result.corrected", data.get("reason"))
    except AuditReasonRequired as exc:
        raise APIError(400, "validation", str(exc)) from exc
    signature_action = result_signature_action(project, correction=True)
    signature_auth = _api_signature_auth(
        project, signature_action, object_type="execution", object_id=row.id)
    signed_original = object_has_signature("execution", row.id)
    original = row
    old = row.status.value
    old_notes = row.notes
    old_duration = row.duration_seconds
    if signed_original:
        row, dependency_comment = _corrected_api_execution_copy(
            user, original, data, project, plan)
    else:
        dependency_comment = _apply_api_execution_correction(
            project, plan, row, data)
        row.corrections += 1
    changes = {"status": {"old": old, "new": row.status.value},
               "notes": {"old": old_notes, "new": row.notes},
               "duration_seconds": {"old": old_duration,
                                    "new": row.duration_seconds}}
    if signed_original:
        changes["superseded_execution"] = {"old": original.id, "new": row.id}
    write_audit_record(
        user.username, "tm.api.execution.corrected",
        f"{plan.identifier}/{row.case_id[:8]}: {old} -> {row.status.value}",
        actor_user=user, object_type="execution_result", object_id=row.id,
        project_id=project.id, reason=reason,
        changes=changes,
        enforce_reason=True)
    if dependency_comment:
        case = db.session.get(TMTestCase, row.case_id)
        identifier = case.identifier if case else row.case_id[:8]
        write_audit_record(
            user.username, API_DEPENDENCY_OVERRIDE_EVENT,
            f"{plan.identifier}: {identifier}; {dependency_comment}",
            actor_user=user, object_type="test_case", object_id=row.case_id,
            project_id=project.id)
    _sign_api_execution_if_needed(user, project, row,
                                  signature_action, signature_auth)
    db.session.commit()
    from .extension_svc import notify_after_result
    notify_after_result(row, actor_username=user.username)
    return jsonify(execution_json(row, detail=True))


@tm_api_bp.delete("/executions/<execution_id>")
@tm_api_required
def api_execution_delete(execution_id):
    row, plan = execution_or_404(execution_id)
    project = project_or_404(plan.project_id)
    if project.is_readonly:
        raise APIError(409, "read_only_project",
                       CLOSED_ARCHIVED_READ_ONLY_MESSAGE)
    if plan.is_readonly:
        raise APIError(409, "read_only_plan",
                       PLAN_READ_ONLY_MESSAGE)
    if not can_in_plan(current_api_user(), project, plan, "results.delete"):
        raise APIError(403, "permission", "only administrators can delete results")
    if object_has_signature("execution", row.id):
        raise APIError(
            409, "signed_result_immutable",
            "signed test results are immutable and cannot be deleted; record "
            "a correction instead")
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    from ..audit_foundation import require_valid_reason, write_audit_record
    try:
        reason = require_valid_reason(
            "result.deleted", data.get("reason") or request.args.get("reason"))
    except AuditReasonRequired as exc:
        raise APIError(400, "validation", str(exc)) from exc
    before = (f"{row.status.value} case {row.case_id[:8]}, "
              f"build {row.build_id[:8]}, sequence {row.sequence}")
    before_state = {"status": row.status.value, "case_id": row.case_id,
                    "build_id": row.build_id, "sequence": row.sequence,
                    "executor": row.executor, "notes": row.notes}
    TMIssueLink.query.filter_by(execution_id=row.id).delete(
        synchronize_session=False)
    for step in row.step_results[:]:
        db.session.delete(step)
    db.session.delete(row)
    write_audit_record(
        current_api_user().username, "tm.api.execution.deleted",
        f"{plan.identifier}: {before} -> deleted",
        actor_user=current_api_user(), object_type="execution_result",
        object_id=execution_id, project_id=project.id, reason=reason,
        changes={"result": {"old": before_state, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    return jsonify(deleted=True, id=execution_id)


# ---------- reports ----------


def _json_safe_scalar(value):
    """Convert scalar JSON leaves; return ``(handled, converted)``."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return True, value
    if isinstance(value, datetime):
        return True, iso(value)
    if hasattr(value, "isoformat") and value.__class__.__name__ == "date":
        return True, value.isoformat()
    if isinstance(value, Enum):
        return True, value.value
    return False, None


def _json_safe_issue_link(value):
    return {
        "id": value.id, "connection_id": value.connection_id,
        "execution_id": value.execution_id, "case_id": value.case_id,
        "external_id": value.external_id, "summary": value.summary,
        "status": value.status, "resolved": bool(value.resolved),
        "url": value.url, "sync_state": value.sync_state,
    }


def _json_safe_compact_object(value):
    """Extract stable scalar identifying attributes from an object leaf."""
    compact = {}
    for attr in ("id", "identifier", "name", "title", "username", "code",
                 "status", "state", "type", "version"):
        try:
            item = getattr(value, attr, None)
        except Exception:
            item = None
        if item is None or isinstance(item, (str, int, float, bool)):
            if item not in (None, ""):
                compact[attr] = item
        elif hasattr(item, "value"):
            compact[attr] = item.value
    return compact


def json_safe(value, depth=0):
    """Convert report data into deterministic JSON without following ORM
    relationships. Report payloads intentionally retain the same keys as the
    server-side computation, but object leaves become compact object refs."""
    if depth > 5:
        return None
    handled, converted = _json_safe_scalar(value)
    if handled:
        return converted
    if isinstance(value, dict):
        return {str(key): json_safe(item, depth + 1)
                for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(item, depth + 1) for item in value]
    if isinstance(value, TMIssueLink):
        return _json_safe_issue_link(value)
    compact = _json_safe_compact_object(value)
    if compact:
        return compact
    return str(value)


@tm_api_bp.get("/projects/<project_id>/plans/<plan_id>/reports")
@tm_api_required
def api_reports_list(project_id, plan_id):
    project = project_or_404(project_id)
    plan = db.session.get(TMPlan, plan_id or "")
    if plan is None or plan.project_id != project.id:
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    if not plan_visible_to(current_api_user(), plan):
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    from .report_routes import available_reports
    return jsonify(items=[{"kind": key, "name": label} for key, label in
                          sorted(available_reports(project).items())])


@tm_api_bp.get("/projects/<project_id>/plans/<plan_id>/reports/<kind>")
@tm_api_required
def api_report_get(project_id, plan_id, kind):
    """Compute a report server-side as machine-readable JSON.

    Filters are ordinary query parameters. The response always includes the
    CSV-equivalent ``headers``/``rows`` pair plus the structured computation
    data; generated-document exports remain in the browser/document API.
    """
    project = project_or_404(project_id)
    plan = db.session.get(TMPlan, plan_id or "")
    if plan is None or plan.project_id != project.id:
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    if not plan_visible_to(current_api_user(), plan):
        raise APIError(404, "not_found", PLAN_NOT_FOUND_MESSAGE)
    from .report_routes import (REPORTS, available_reports, compute_report,
                                extension_report_contributions, report_label)
    if kind not in REPORTS and kind not in extension_report_contributions():
        raise APIError(400, "validation", "unknown report kind")
    if kind not in available_reports(project):
        raise APIError(404, "not_found", "report is disabled for this project")
    args = {key: value for key, value in request.args.items()
            if key not in ("page", "per_page")}
    data = compute_report(project, plan, kind, args,
                          user=current_api_user())
    return jsonify(project_id=project.id, plan_id=plan.id, kind=kind,
                   title=report_label(kind),
                   headers=json_safe(data.get("headers") or []),
                   rows=json_safe(data.get("rows") or []),
                   data=json_safe(data))


# ---------- copy operation with mandatory dry-run (CPY-13) ----------


def _copy_signature_payload(user, source, target, kind, selection, options):
    return {
        "user_id": user.id, "source_project_id": source.id,
        "target_project_id": target.id, "kind": kind,
        "selection": selection, "options": options,
    }


def _copy_confirm_token(payload) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    key = str(current_app.secret_key or "testorchestrator").encode()
    return hmac.new(key, raw, hashlib.sha256).hexdigest()


def _copy_dependency_json(dep):
    return {key: json_safe(dep.get(key)) for key in
            ("type", "source_id", "source_identifier", "outcome", "note")
            if key in dep}


def _copy_item_json(item):
    out = {}
    for key in ("type", "key", "source_id", "source_identifier",
                "parent_key", "outcome", "note", "existing_target_id",
                "existing_target_identifier", "name", "title", "wrapper",
                "pinned_version_number", "description", "order",
                "relation_type", "case_source_id", "related_case_source_id",
                "target_field"):
        if key in item:
            out[key] = json_safe(item[key])
    out["dependencies"] = [_copy_dependency_json(dep)
                           for dep in item.get("dependencies") or []]
    return out


def copy_plan_json(plan, depth=0):
    """Expose the dry-run outcome tree without ORM object references."""
    out = {
        "source_project_id": plan["source_project"].id,
        "target_project_id": plan["target_project"].id,
        "options": json_safe(plan.get("options") or {}),
        "errors": list(plan.get("errors") or []),
        "counts": json_safe(plan.get("counts") or {}),
    }
    _copy_plan_scalar_fields(plan, out)
    _copy_plan_item_lists(plan, out)
    if isinstance(plan.get("plan_item"), dict):
        out["plan_item"] = _copy_item_json(plan["plan_item"])
    if depth < 2 and isinstance(plan.get("case_plan"), dict):
        out["case_plan"] = copy_plan_json(plan["case_plan"], depth + 1)
    out["valid"] = not out["errors"]
    return out


def _copy_plan_scalar_fields(plan, out) -> None:
    if "object_count" in plan:
        out["object_count"] = plan["object_count"]
    if plan.get("content_mode"):
        out["content_mode"] = plan["content_mode"]
    if plan.get("source_plan") is not None:
        out["source_plan"] = json_safe(plan["source_plan"])


def _copy_plan_item_lists(plan, out) -> None:
    item_keys = ("suite_items", "case_items", "specification_items",
                 "group_items", "requirement_items", "relation_items",
                 "coverage_items", "platform_items", "milestone_items",
                 "build_items", "entry_items", "assignment_items",
                 "obsolete_items", "template_items")
    for key in item_keys:
        if key in plan:
            out[key] = [_copy_item_json(item) if isinstance(item, dict)
                        else json_safe(item)
                        for item in (plan.get(key) or [])]


def copy_run_json(run, detail=False):
    out = {
        "id": run.id, "source_project_id": run.source_project_id,
        "target_project_id": run.target_project_id,
        "content_mode": run.content_mode, "status": run.status,
        "counts": run.counts(), "options": run.options(),
        "error": run.error, "created_by": run.created_by,
        "created_at": iso(run.created_at), "started_at": iso(run.started_at),
        "finished_at": iso(run.finished_at),
        "progress_total": run.progress_total,
        "progress_done": run.progress_done,
        "progress_message": run.progress_message,
        "cancel_requested": bool(run.cancel_requested),
    }
    if detail:
        out["items"] = [{
            "position": row.position, "object_type": row.object_type,
            "source_identifier": row.source_identifier,
            "source_object_id": row.source_object_id,
            "new_identifier": row.new_identifier,
            "new_object_id": row.new_object_id,
            "outcome": row.outcome, "note": row.note,
        } for row in run.items]
    return out


def _copy_selection(data):
    selection = data.get("selection") or {}
    if not isinstance(selection, dict):
        raise APIError(400, "validation", "selection must be an object")
    return {key: (list(dict.fromkeys(x for x in value if x))
                  if isinstance(value, list) else value)
            for key, value in selection.items()
            if key in ("suite_ids", "case_ids", "specification_ids",
                       "group_ids", "requirement_ids", "plan_id")}


def _build_api_copy_plan(source, target, kind, selection, options):
    user = current_api_user()
    if kind == "specification":
        return build_spec_copy_plan(
            user, source, target, selection.get("suite_ids") or [],
            selection.get("case_ids") or [], options)
    if kind == "requirements":
        return build_requirement_copy_plan(
            user, source, target,
            selection.get("specification_ids") or [],
            selection.get("group_ids") or [],
            selection.get("requirement_ids") or [], options)
    if kind == "plan":
        source_plan = db.session.get(TMPlan, selection.get("plan_id") or "")
        if source_plan is None or source_plan.project_id != source.id:
            raise APIError(400, "validation", "selection.plan_id must belong to the source project")
        return build_plan_copy_plan(user, source, target, source_plan, options)
    raise APIError(400, "validation",
                   "kind must be specification, requirements or plan")


def _execute_api_copy(kind, plan):
    if kind == "specification":
        return execute_spec_copy(plan)
    if kind == "requirements":
        return execute_requirement_copy(plan)
    return execute_plan_copy(plan)


# ---------- text templates (TPL-01..06) ----------


def _template_error(exc: TemplateError):
    kind = "validation"
    if exc.status_code == 404:
        kind = "not_found"
    elif exc.status_code == 403:
        kind = "permission"
    elif exc.status_code == 409:
        kind = "conflict"
    return APIError(exc.status_code, kind, exc.message)


def _api_template_detail(row):
    owner = row.scope
    if row.scope == "project" and row.project is not None:
        owner = f"project {row.project.code}"
    return (f"{owner}: {row.name} [{row.target_field}]"
            f"{' default' if row.is_default else ''}")


def _template_visible_or_404(template_id):
    row = db.session.get(TMTextTemplate, template_id or "")
    if row is None or not can_use_template(current_api_user(), row):
        raise APIError(404, "not_found", TEMPLATE_NOT_FOUND_MESSAGE)
    return row


def _template_manage_or_error(row):
    if not can_manage_template(current_api_user(), row):
        raise APIError(403, "permission",
                       "the token owner cannot manage this template")


def _template_matches_filters(row, scope, target_field, context_project):
    if scope and row.scope != scope:
        return False
    if target_field and row.target_field != target_field:
        return False
    if context_project is None or row.scope != "project":
        return True
    return row.project_id == context_project.id


@tm_api_bp.get(TEMPLATES_PATH)
@tm_api_required
def api_templates_list():
    """List global, visible project and own personal text templates."""
    scope = (request.args.get("scope") or "").strip()
    target_field = (request.args.get("target_field") or "").strip()
    project_id = (request.args.get("project_id") or "").strip()
    try:
        if scope:
            scope = validate_scope(scope)
        if target_field:
            target_field = validate_target_field(target_field)
    except TemplateError as exc:
        raise _template_error(exc)
    context_project = project_or_404(project_id) if project_id else None
    candidates = TMTextTemplate.query.order_by(
        TMTextTemplate.scope, TMTextTemplate.target_field,
        TMTextTemplate.name, TMTextTemplate.id).all()
    user = current_api_user()
    rows = [row for row in candidates
            if _template_matches_filters(
                row, scope, target_field, context_project)
            and can_use_template(user, row)]
    page, per_page = pagination_args()
    total = len(rows)
    start = (page - 1) * per_page
    return jsonify(items=[template_json(row)
                          for row in rows[start:start + per_page]],
                   pagination={"page": page, "per_page": per_page,
                               "total": total,
                               "pages": (total + per_page - 1) // per_page
                               if total else 0})


@tm_api_bp.post(TEMPLATES_PATH)
@tm_api_required
def api_template_create():
    """Create a global, project or personal text template."""
    data = json_body()
    try:
        scope = validate_scope(_text(data, "scope"))
    except TemplateError as exc:
        raise _template_error(exc)
    project = None
    if scope == "project":
        project_id = _text(data, "project_id")
        if not project_id:
            raise APIError(400, "validation",
                           "project_id is required for project templates")
        project = project_or_404(project_id)
    elif _text(data, "project_id"):
        raise APIError(400, "validation",
                       "project_id is only valid for project templates")
    try:
        row = create_template(
            current_api_user(), scope, project,
            _text(data, "name", maximum=128),
            _text(data, "target_field"),
            _text(data, "content"),
            _bool(data, "is_default", False))
        record_audit(current_api_user().username, "tm.api.template.created",
                     _api_template_detail(row))
    except TemplateError as exc:
        db.session.rollback()
        raise _template_error(exc)
    return jsonify(template_json(row)), 201


@tm_api_bp.get("/templates/<template_id>")
@tm_api_required
def api_template_detail(template_id):
    """Return one visible text template."""
    return jsonify(template_json(_template_visible_or_404(template_id)))


@tm_api_bp.patch("/templates/<template_id>")
@tm_api_required
def api_template_update(template_id):
    """Update mutable fields of one manageable text template."""
    row = _template_visible_or_404(template_id)
    _template_manage_or_error(row)
    data = json_body()
    values = {}
    if "scope" in data:
        values["scope"] = _text(data, "scope")
    if "name" in data:
        values["name"] = _text(data, "name", maximum=128)
    if "target_field" in data:
        values["target_field"] = _text(data, "target_field")
    if "content" in data:
        values["content"] = _text(data, "content")
    if "is_default" in data:
        values["is_default"] = _bool(data, "is_default")
    before = _api_template_detail(row)
    try:
        update_template(current_api_user(), row, values)
        record_audit(current_api_user().username, "tm.api.template.updated",
                     f"{before} -> {_api_template_detail(row)}")
    except TemplateError as exc:
        db.session.rollback()
        raise _template_error(exc)
    return jsonify(template_json(row))


@tm_api_bp.delete("/templates/<template_id>")
@tm_api_required
def api_template_delete(template_id):
    """Delete one manageable template without altering inserted content."""
    row = _template_visible_or_404(template_id)
    _template_manage_or_error(row)
    detail = _api_template_detail(row)
    db.session.delete(row)
    record_audit(current_api_user().username, "tm.api.template.deleted", detail)
    return jsonify(deleted=True, id=template_id)


@tm_api_bp.get("/templates/<template_id>/resolve")
@tm_api_required
def api_template_resolve(template_id):
    """Resolve one template's documented placeholders for insertion."""
    row = _template_visible_or_404(template_id)
    project_id = (request.args.get("project_id") or "").strip()
    if not project_id:
        raise APIError(400, "validation", "project_id is required")
    project = project_or_404(project_id)
    if row.scope == "project" and row.project_id != project.id:
        raise APIError(404, "not_found", TEMPLATE_NOT_FOUND_MESSAGE)
    identifier = (request.args.get("identifier") or "").strip()[:64]
    return jsonify(
        template_id=row.id, target_field=row.target_field,
        content=resolve_placeholders(
            row.content, project, current_api_user(), identifier))


# ---------- watching (MON-01..06) ----------


def _watch_error(exc: WatchError):
    kind = "validation"
    if exc.status_code == 404:
        kind = "not_found"
    elif exc.status_code == 403:
        kind = "permission"
    elif exc.status_code == 409:
        kind = "conflict"
    return APIError(exc.status_code, kind, exc.message)


def _watch_row_or_404(watch_id):
    row = db.session.get(TMWatch, watch_id or "")
    if row is None or row.user_id != current_api_user().id or not row.active:
        raise APIError(404, "not_found", "watch not found")
    if row.project_id not in visible_project_ids(current_api_user()):
        raise APIError(404, "not_found", "watch not found")
    return row


def _feed_entry_or_404(entry_id):
    row = db.session.get(TMWatchFeedEntry, entry_id or "")
    if row is None:
        raise APIError(404, "not_found", "watched change not found")
    return row


@tm_api_bp.get("/watches")
@tm_api_required
def api_watches_list():
    """List the token owner's active object watches."""
    project_ids = visible_project_ids(current_api_user())
    query = TMWatch.query.filter(
        TMWatch.user_id == current_api_user().id,
        TMWatch.active.is_(True),
        TMWatch.project_id.in_(project_ids or {""})).order_by(
        TMWatch.created_at.desc(), TMWatch.id.desc())
    object_type = (request.args.get("object_type") or "").strip()
    if object_type:
        if object_type not in WATCH_OBJECT_TYPES:
            raise APIError(400, "validation", BAD_WATCH_OBJECT_TYPE_MESSAGE)
        query = query.filter_by(object_type=object_type)
    return paginated(query, watch_json)


@tm_api_bp.post("/watches")
@tm_api_required
def api_watch_create():
    """Watch a test case, requirement or requirement specification."""
    data = json_body()
    object_type = _text(data, "object_type")
    object_id = _text(data, "object_id")
    if not object_type or not object_id:
        raise APIError(400, "validation", "object_type and object_id are required")
    try:
        row, changed = watch_object(
            current_api_user(), object_type, object_id)
        if changed:
            record_audit(current_api_user().username, "tm.api.watch.created",
                         f"{object_type}:{object_id}")
        else:
            db.session.commit()
    except WatchError as exc:
        db.session.rollback()
        raise _watch_error(exc)
    return jsonify(watch_json(row)), 201 if changed else 200


@tm_api_bp.get("/watches/<watch_id>")
@tm_api_required
def api_watch_detail(watch_id):
    """Return one active watch owned by the token owner."""
    return jsonify(watch_json(_watch_row_or_404(watch_id)))


@tm_api_bp.delete("/watches/<watch_id>")
@tm_api_required
def api_watch_delete(watch_id):
    """Stop watching one object."""
    row = _watch_row_or_404(watch_id)
    unwatch_row(current_api_user(), row)
    record_audit(current_api_user().username, "tm.api.watch.removed",
                 f"{row.object_type}:{row.object_id}")
    return jsonify(deleted=True, id=row.id, active=False)


@tm_api_bp.get("/watched-changes")
@tm_api_required
def api_watched_changes_list():
    """List visible watched-change feed entries newest first."""
    object_type = (request.args.get("object_type") or "").strip()
    event_type = (request.args.get("event_type") or "").strip()
    if object_type and object_type not in WATCH_OBJECT_TYPES:
        raise APIError(400, "validation", BAD_WATCH_OBJECT_TYPE_MESSAGE)
    if event_type and event_type not in WATCH_EVENT_TYPES:
        raise APIError(400, "validation", "bad watch event type")
    unread = (request.args.get("unread") or "").strip().lower()
    if unread in {"true", "yes"}:
        unread = "1"
    if unread not in {"", "0", "1", "false", "no"}:
        raise APIError(400, "validation", "unread must be a boolean")
    filters = {"object_type": object_type, "event_type": event_type,
               "unread": "1" if unread == "1" else "",
               "object": request.args.get("object") or "",
               "object_id": request.args.get("object_id") or ""}
    return paginated(feed_query(current_api_user(), filters), feed_entry_json)


@tm_api_bp.get("/watched-changes/unread-count")
@tm_api_required
def api_watched_changes_unread_count():
    """Return the current visible unread watched-change count."""
    return jsonify(unread_count=unread_count(current_api_user()),
                   maximum_watches=MAX_WATCHES_PER_USER)


@tm_api_bp.post("/watched-changes/<entry_id>/read")
@tm_api_required
def api_watched_change_read(entry_id):
    """Mark one visible watched-change entry as read."""
    row = _feed_entry_or_404(entry_id)
    if not mark_entry_read(current_api_user(), row):
        raise APIError(404, "not_found", "watched change not found")
    record_audit(current_api_user().username, "tm.api.watch.feed_read",
                 f"{row.object_type}:{row.object_identifier}")
    return jsonify(feed_entry_json(row))


@tm_api_bp.post("/watched-changes/read-all")
@tm_api_required
def api_watched_changes_read_all():
    """Mark all visible entries matching optional filters as read."""
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        raise APIError(400, "validation", "request body must be a JSON object")
    filters = {
        key: str(data.get(key) or "")
        for key in ("object_type", "object", "object_id", "event_type")
    }
    if filters["object_type"] and filters["object_type"] not in WATCH_OBJECT_TYPES:
        raise APIError(400, "validation", BAD_WATCH_OBJECT_TYPE_MESSAGE)
    if filters["event_type"] and filters["event_type"] not in WATCH_EVENT_TYPES:
        raise APIError(400, "validation", "bad watch event type")
    unread_value = data.get("unread", True)
    if not isinstance(unread_value, bool):
        raise APIError(400, "validation", "unread must be a boolean")
    filters["unread"] = "1" if unread_value else ""
    count = mark_all_read(current_api_user(), filters)
    record_audit(current_api_user().username, "tm.api.watch.feed_read_all",
                 f"{count} entries")
    return jsonify(marked_read=count)


@tm_api_bp.get("/watching/preferences")
@tm_api_required
def api_watch_preferences_get():
    """Return the token owner's automatic-watching preference."""
    return jsonify(auto_watch=bool(current_api_user().tm_auto_watch),
                   maximum_watches=MAX_WATCHES_PER_USER)


@tm_api_bp.put("/watching/preferences")
@tm_api_required
def api_watch_preferences_put():
    """Set opt-in automatic watching for created/owned objects."""
    data = json_body()
    enabled = _bool(data, "auto_watch", False)
    user = current_api_user()
    before = bool(user.tm_auto_watch)
    user.tm_auto_watch = enabled
    if before != enabled:
        record_audit(user.username, "tm.api.watch.preference",
                     f"auto-watch {'on' if before else 'off'} -> {'on' if enabled else 'off'}")
    else:
        db.session.commit()
    return jsonify(auto_watch=enabled,
                   maximum_watches=MAX_WATCHES_PER_USER)


@tm_api_bp.get("/watching/settings")
@tm_api_required
def api_watch_settings_get():
    """Return administrator watched-change retention settings."""
    if not getattr(current_api_user(), "is_admin", False):
        raise APIError(403, "permission", ADMIN_PERMISSION_REQUIRED_MESSAGE)
    return jsonify(retention_days=watch_retention_days())


@tm_api_bp.put("/watching/settings")
@tm_api_required
def api_watch_settings_put():
    """Set watched-change feed retention in days."""
    if not getattr(current_api_user(), "is_admin", False):
        raise APIError(403, "permission", ADMIN_PERMISSION_REQUIRED_MESSAGE)
    data = json_body()
    days = _int(data, "retention_days", 0)
    if not 1 <= days <= 3650:
        raise APIError(400, "validation",
                       "retention_days must be between 1 and 3650")
    before = watch_retention_days()
    from .models import tm_set_setting
    tm_set_setting("watch.retention_days", str(days))
    record_audit(current_api_user().username, "tm.api.settings.watching",
                 f"retention {before} -> {days} days")
    return jsonify(retention_days=days)


@tm_api_bp.post("/projects/<project_id>/copy")
@tm_api_required(write_optional=True)
def api_copy(project_id):
    """Copy project content with an explicit dry-run flag.

    ``dry_run=true`` returns the unchanged-target preview and a stateless
    ``confirm_token``. A mutating call must repeat the identical selection
    and options with that token; this preserves CPY-20/21's mandatory
    preview discipline without requiring API server-side wizard state.
    Large confirmed operations are queued for the same background worker as
    browser copies, while small ones execute atomically in-process.
    """
    source = project_or_404(project_id)
    data = json_body()
    dry_run = _bool(data, "dry_run", True)
    if not dry_run and current_api_token().read_only:
        raise APIError(403, "read_only_token", "read-only tokens may only run copy dry-runs")
    kind = str(data.get("kind") or "specification")
    selection = _copy_selection(data)
    options = data.get("options") or {}
    if not isinstance(options, dict):
        raise APIError(400, "validation", "options must be an object")
    target = _api_copy_target(source, data, options)
    _validate_api_copy_access(target, kind, options)
    options = dict(options)
    options["target_project_id"] = target.id
    user = current_api_user()
    payload = _copy_signature_payload(user, source, target, kind, selection,
                                      options)
    expected_token = _copy_confirm_token(payload)
    plan = _build_api_copy_plan(source, target, kind, selection, options)
    preview = copy_plan_json(plan)
    preview["kind"] = kind
    if dry_run:
        if not plan.get("errors"):
            preview["confirm_token"] = expected_token
        return jsonify(dry_run=True, preview=preview)
    if data.get("confirm_token") != expected_token:
        raise APIError(409, "preview_required",
                       "run the identical copy with dry_run=true first and pass its confirm_token")
    if plan.get("errors"):
        raise APIError(409, "copy_invalid", "copy dry-run contains errors",
                       {"preview": preview})
    if should_run_background(plan):
        run = queue_copy_job(kind, plan, selection, commit=False)
        record_audit(user.username, "tm.api.copy.queued",
                     f"{kind}: {source.code} -> {target.code}")
        return jsonify(dry_run=False, queued=True, copy_run=copy_run_json(run)), 202
    try:
        run = _execute_api_copy(kind, plan)
    except CopyExecutionError as exc:
        raise APIError(409, "copy_failed",
                       f"copy failed atomically; no partial objects were created: {exc}")
    record_audit(user.username, "tm.api.copy.executed",
                 f"{kind}: {source.code} -> {target.code}")
    return jsonify(dry_run=False, queued=False, copy_run=copy_run_json(run)), 201


def _api_copy_target(source, data, options):
    target_id = str(options.get("target_project_id") or
                    data.get("target_project_id") or source.id)
    target = db.session.get(TMProject, target_id)
    if target is None or not can_view_project(current_api_user(), target):
        raise APIError(404, "not_found", "target project not found")
    if target.status != TMProjectStatus.ACTIVE:
        raise APIError(409, "read_only_project",
                       "the target project must be Active")
    return target


def _validate_api_copy_access(target, kind, options) -> None:
    capability = {"specification": SPEC_EDIT_PERMISSION,
                  "requirements": REQUIREMENTS_MANAGE_PERMISSION,
                  "plan": PLANS_EDIT_PERMISSION}.get(kind)
    if capability is None:
        raise APIError(400, "validation",
                       "kind must be specification, requirements or plan")
    if not can(current_api_user(), target, capability):
        raise APIError(403, "permission",
                       "the token owner cannot create copied content in the target project")
    if kind == "requirements" and options.get("copy_covering_cases") and \
            not can(current_api_user(), target, SPEC_EDIT_PERMISSION):
        raise APIError(403, "permission",
                       "copying covering cases requires test case edit "
                       "rights in the target")


def _can_view_api_copy_run(user, run):
    if run.created_by_id == getattr(user, "id", None):
        return True
    for pid in (run.source_project_id, run.target_project_id):
        project = db.session.get(TMProject, pid)
        if project is not None and can(user, project, "copy.history"):
            return True
    return False


def _copy_run_or_404(run_id):
    run = db.session.get(TMCopyRun, run_id or "")
    if run is None or not _can_view_api_copy_run(current_api_user(), run):
        raise APIError(404, "not_found", "copy run not found")
    return run


@tm_api_bp.get("/copy-runs")
@tm_api_required
def api_copy_runs_list():
    user = current_api_user()
    rows = []
    for run in TMCopyRun.query.order_by(TMCopyRun.created_at.desc()).all():
        if _can_view_api_copy_run(user, run):
            rows.append(run)
    if request.args.get("project_id"):
        pid = request.args["project_id"]
        rows = [row for row in rows if row.source_project_id == pid or
                row.target_project_id == pid]
    if request.args.get("status"):
        rows = [row for row in rows if row.status == request.args["status"]]
    page, per_page = pagination_args()
    total = len(rows)
    return jsonify(items=[copy_run_json(row)
                          for row in rows[(page - 1) * per_page:page * per_page]],
                   pagination={"page": page, "per_page": per_page,
                               "total": total,
                               "pages": (total + per_page - 1) // per_page if total else 0})


@tm_api_bp.get("/copy-runs/<run_id>")
@tm_api_required
def api_copy_run_get(run_id):
    return jsonify(copy_run_json(_copy_run_or_404(run_id), detail=True))


@tm_api_bp.post("/copy-runs/<run_id>/cancel")
@tm_api_required
def api_copy_run_cancel(run_id):
    run = _copy_run_or_404(run_id)
    if run.status in ("completed", "failed", "cancelled"):
        raise APIError(409, "conflict", "copy operation is already finished")
    target = db.session.get(TMProject, run.target_project_id)
    user = current_api_user()
    if run.created_by_id != user.id and \
            (target is None or not can(user, target, "copy.cancel")):
        raise APIError(403, "permission", "the token owner cannot cancel this copy")
    if run.status == "queued":
        run.status = "cancelled"
        run.cancel_requested = True
        run.progress_message = "cancelled before the worker claimed it"
        run.finished_at = utcnow()
    elif run.status == "running":
        write_cancellation_marker(run.id)
        run.cancel_requested = True
        run.progress_message = "cancellation requested; rollback occurs before commit"
    else:
        raise APIError(409, "conflict", "copy operation cannot be cancelled in its current state")
    record_audit(user.username, "tm.api.copy.cancel_requested",
                 f"copy run {run.id}")
    return jsonify(copy_run_json(run, detail=True))


# ---------- code repository connections and script links (Delta2 CTR) ----------


def _require_connection_define():
    if not can(current_api_user(), None, "connections.define"):
        raise APIError(403, "permission",
                       "the token owner does not have connection administration permission")


def repository_connection_json(row, detail=False):
    from .repo_svc import effective_connection_values
    effective = effective_connection_values(row)
    data = {
        "id": row.id, "name": row.name,
        "repository_type": row.repository_type,
        "repository_url": row.repository_url,
        "default_ref": row.default_ref,
        "credential_ref": row.credential_ref,
        "firn_binding_id": row.firn_binding_id,
        "file_url_template": row.file_url_template,
        "tls_verify": row.tls_verify,
        "allow_private_network": row.allow_private_network,
        "active": row.active,
        "created_by": row.created_by, "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
    }
    if detail:
        data["effective"] = {
            "repository_url": effective["repository_url"],
            "default_ref": effective["default_ref"],
            "credential_ref": effective["credential_ref"],
            "firn_binding_name": effective["binding"].name if effective["binding"] else "",
        }
        data["project_count"] = TMRepositoryProjectBinding.query.filter_by(
            connection_id=row.id).count()
    return data


def _api_connection_values(data, existing=None):
    merged = {}
    if existing is not None:
        merged = {key: getattr(existing, key) for key in (
            "name", "repository_type", "repository_url", "default_ref",
            "credential_ref", "firn_binding_id", "file_url_template",
            "tls_verify", "allow_private_network", "active")}
    for key in ("name", "repository_type", "repository_url", "default_ref",
                "credential_ref", "firn_binding_id", "file_url_template",
                "tls_verify", "allow_private_network", "active"):
        if key in data:
            merged[key] = data[key]
    try:
        return validate_connection_payload(merged, existing=existing)
    except RepositoryError as exc:
        raise APIError(400, "validation", exc.message, exc.details)


def _configuration_changes(before: dict, after: dict) -> dict:
    return {key: {"old": before.get(key), "new": after.get(key)}
            for key in sorted(set(before) | set(after))
            if before.get(key) != after.get(key)}


def _write_configuration_audit(username, event, detail, *, object_type,
                               object_id, reason, changes, project_id=""):
    """Write a mandatory-reason configuration audit and commit atomically."""
    from ..audit_foundation import write_audit_record
    write_audit_record(
        username, event, detail, event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED,
        object_type=object_type, object_id=object_id, project_id=project_id,
        reason=reason, changes=changes, enforce_reason=True)
    db.session.commit()


def _repository_connection_snapshot(row) -> dict:
    keys = ("name", "repository_type", "repository_url", "default_ref",
            "credential_ref", "firn_binding_id", "file_url_template",
            "tls_verify", "allow_private_network", "active")
    return {key: getattr(row, key) for key in keys}


def _source_connection_snapshot(row) -> dict:
    keys = ("name", "source_type", "base_url", "credential_ref",
            "list_url_template", "field_mapping_json", "tls_verify",
            "allow_private_network", "active")
    return {key: getattr(row, key) for key in keys}


def repository_connection_or_404(connection_id):
    row = db.session.get(TMRepositoryConnection, connection_id or "")
    if row is None:
        raise APIError(404, "not_found", "repository connection not found")
    return row


@tm_api_bp.get("/repository-connections")
@tm_api_required
def api_repository_connections_list():
    """List administrator-defined code repository connections."""
    _require_connection_define()
    return jsonify(items=[repository_connection_json(row) for row in
                          TMRepositoryConnection.query.order_by(
                              TMRepositoryConnection.name).all()])


@tm_api_bp.post("/repository-connections")
@tm_api_required
def api_repository_connection_create():
    """Create a reusable code repository connection."""
    _require_connection_define()
    values = _api_connection_values(json_body())
    reason = mandatory_api_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    row = TMRepositoryConnection(created_by=current_api_user().username)
    before = _repository_connection_snapshot(row)
    apply_connection_values(row, values)
    db.session.add(row)
    db.session.flush()
    _write_configuration_audit(
        current_api_user().username, "tm.api.repository.connection_created",
        row.name, object_type="repository_connection", object_id=row.id,
        reason=reason,
        changes=_configuration_changes(before, _repository_connection_snapshot(row)))
    return jsonify(repository_connection_json(row, detail=True)), 201


@tm_api_bp.get("/repository-connections/<connection_id>")
@tm_api_required
def api_repository_connection_get(connection_id):
    """Read one code repository connection."""
    _require_connection_define()
    return jsonify(repository_connection_json(
        repository_connection_or_404(connection_id), detail=True))


@tm_api_bp.patch("/repository-connections/<connection_id>")
@tm_api_required
def api_repository_connection_update(connection_id):
    """Update or deactivate one code repository connection."""
    _require_connection_define()
    row = repository_connection_or_404(connection_id)
    values = _api_connection_values(json_body(), existing=row)
    reason = mandatory_api_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    before = _repository_connection_snapshot(row)
    apply_connection_values(row, values)
    _write_configuration_audit(
        current_api_user().username, "tm.api.repository.connection_updated",
        row.name, object_type="repository_connection", object_id=row.id,
        reason=reason,
        changes=_configuration_changes(before, _repository_connection_snapshot(row)))
    return jsonify(repository_connection_json(row, detail=True))


@tm_api_bp.post("/repository-connections/<connection_id>/test")
@tm_api_required
def api_repository_connection_test(connection_id):
    """Run the bounded repository connection test."""
    _require_connection_define()
    row = repository_connection_or_404(connection_id)
    ok, message = test_connection(row)
    record_audit(current_api_user().username,
                 "tm.api.repository.connection_test",
                 f"{row.name}: {'succeeded' if ok else 'failed'}")
    return jsonify(ok=ok, message=message)


def repository_binding_json(row):
    connection = row.connection
    return {"id": row.id, "project_id": row.project_id,
            "connection_id": row.connection_id,
            "connection_name": connection.name if connection else "",
            "repository_type": connection.repository_type if connection else "",
            "created_by": row.created_by, "created_at": iso(row.created_at)}


@tm_api_bp.get("/projects/<project_id>/repository-connections")
@tm_api_required
def api_repository_bindings_list(project_id):
    """List repository connections bound to a project."""
    project = project_or_404(project_id)
    rows = TMRepositoryProjectBinding.query.filter_by(project_id=project.id).all()
    return jsonify(items=[repository_binding_json(row) for row in rows])


@tm_api_bp.post("/projects/<project_id>/repository-connections")
@tm_api_required
def api_repository_binding_create(project_id):
    """Bind a repository connection to a project."""
    project = project_or_404(project_id)
    require_project_write(project, CONNECTIONS_BIND_PERMISSION)
    data = json_body()
    connection = repository_connection_or_404(
        _text(data, "connection_id", "", 64))
    if not connection.active:
        raise APIError(409, "conflict", "inactive repository connections cannot be bound")
    row = TMRepositoryProjectBinding.query.filter_by(
        project_id=project.id, connection_id=connection.id).first()
    if row is None:
        row = TMRepositoryProjectBinding(
            project_id=project.id, connection_id=connection.id,
            created_by=current_api_user().username)
        db.session.add(row)
        record_audit(current_api_user().username,
                     "tm.api.repository.project_bound",
                     f"{project.code}: {connection.name}")
        return jsonify(repository_binding_json(row)), 201
    return jsonify(repository_binding_json(row))


@tm_api_bp.delete("/projects/<project_id>/repository-connections/<binding_id>")
@tm_api_required
def api_repository_binding_delete(project_id, binding_id):
    """Unbind a repository connection while retaining versioned link history."""
    project = project_or_404(project_id)
    require_project_write(project, CONNECTIONS_BIND_PERMISSION)
    row = db.session.get(TMRepositoryProjectBinding, binding_id or "")
    if row is None or row.project_id != project.id:
        raise APIError(404, "not_found", "repository project binding not found")
    name = row.connection.name if row.connection else row.connection_id
    db.session.delete(row)
    record_audit(current_api_user().username,
                 "tm.api.repository.project_unbound", f"{project.code}: {name}")
    return jsonify(deleted=True, id=binding_id)


def _case_version_or_api_error(case, version_number):
    version = case.version_row(version_number)
    if version is None:
        raise APIError(404, "not_found", TEST_CASE_VERSION_NOT_FOUND_MESSAGE)
    return version


def _script_link_or_api_error(version, link_id):
    row = db.session.get(TMCaseScriptLink, link_id or "")
    if row is None or row.version_id != version.id:
        raise APIError(404, "not_found", "script link not found")
    return row


@tm_api_bp.get("/cases/<case_id>/versions/<int:version_number>/script-links")
@tm_api_required
def api_case_script_links_list(case_id, version_number):
    """List per-version repository script links."""
    case = case_or_404(case_id)
    project_or_404(case.project_id)
    version = _case_version_or_api_error(case, version_number)
    return jsonify(items=[script_link_json(row) for row in version.script_links])


@tm_api_bp.post("/cases/<case_id>/versions/<int:version_number>/script-links")
@tm_api_required
def api_case_script_link_create(case_id, version_number):
    """Add one script link to an exact case version."""
    case = case_or_404(case_id)
    project = project_or_404(case.project_id)
    require_project_write(project, SPEC_EDIT_PERMISSION)
    version = _case_version_or_api_error(case, version_number)
    data = json_body()
    try:
        row, target, copied = create_script_link_with_version(
            project, case, version, data, current_api_user().username,
            str(data.get("change_note") or ""))
        record_audit(current_api_user().username,
                     "tm.api.repository.script_link_created",
                     f"{case.identifier} v{target.version}: {row.path}@{row.ref_value}")
    except RepositoryError as exc:
        db.session.rollback()
        raise APIError(400, "validation", exc.message, exc.details)
    payload = script_link_json(row)
    payload["copied_to_version"] = target.version if copied else None
    return jsonify(payload), 201


@tm_api_bp.put("/cases/<case_id>/versions/<int:version_number>/script-links")
@tm_api_required
def api_case_script_links_replace(case_id, version_number):
    """Replace the script-link set of one exact case version."""
    case = case_or_404(case_id)
    project = project_or_404(case.project_id)
    require_project_write(project, SPEC_EDIT_PERMISSION)
    version = _case_version_or_api_error(case, version_number)
    data = json_body()
    if "script_links" not in data:
        raise APIError(400, "validation", "script_links is required")
    try:
        rows, target, copied = replace_script_links_with_version(
            project, case, version, data.get("script_links"),
            current_api_user().username, str(data.get("change_note") or ""))
        record_audit(current_api_user().username,
                     "tm.api.case.script_links_updated",
                     f"{case.identifier} v{target.version}: {len(rows)} links")
    except RepositoryError as exc:
        db.session.rollback()
        raise APIError(400, "validation", exc.message, exc.details)
    return jsonify(items=[script_link_json(row) for row in rows],
                   copied_to_version=target.version if copied else None)


@tm_api_bp.delete("/cases/<case_id>/versions/<int:version_number>/script-links/<link_id>")
@tm_api_required
def api_case_script_link_delete(case_id, version_number, link_id):
    """Delete one script link from an exact case version."""
    case = case_or_404(case_id)
    project = project_or_404(case.project_id)
    require_project_write(project, SPEC_EDIT_PERMISSION)
    version = _case_version_or_api_error(case, version_number)
    row = _script_link_or_api_error(version, link_id)
    detail = f"{case.identifier} v{version.version}: {row.path}@{row.ref_value}"
    data = request.get_json(silent=True) or {}
    try:
        target, copied = delete_script_link_with_version(
            project, case, version, row, current_api_user().username,
            str(data.get("change_note") or ""))
        record_audit(current_api_user().username,
                     "tm.api.repository.script_link_deleted", detail)
    except RepositoryError as exc:
        db.session.rollback()
        raise APIError(400, "validation", exc.message, exc.details)
    return jsonify(deleted=True, id=link_id,
                   copied_to_version=target.version if copied else None)


@tm_api_bp.post("/cases/<case_id>/versions/<int:version_number>/script-links/<link_id>/check")
@tm_api_required
def api_case_script_link_check(case_id, version_number, link_id):
    """Run the optional bounded path-existence check."""
    case = case_or_404(case_id)
    project = project_or_404(case.project_id)
    require_project_write(project, SPEC_EDIT_PERMISSION)
    version = _case_version_or_api_error(case, version_number)
    row = _script_link_or_api_error(version, link_id)
    state, _ = check_script_link(row)
    record_audit(current_api_user().username,
                 "tm.api.repository.script_link_checked",
                 f"{case.identifier} v{version.version}: {row.path} -> {state}")
    emit_script_link_check(row, state)
    return jsonify(script_link_json(row))


# ---------- external requirement sources (Delta2 ERS) ----------


def requirement_source_connection_json(row, detail=False):
    data = {
        "id": row.id, "name": row.name, "source_type": row.source_type,
        "type_label": row.type_label, "base_url": row.base_url,
        "credential_ref": row.credential_ref,
        "list_url_template": row.list_url_template,
        "field_mapping": row.field_mapping(),
        "tls_verify": row.tls_verify,
        "allow_private_network": row.allow_private_network,
        "active": row.active, "created_by": row.created_by,
        "created_at": iso(row.created_at), "updated_at": iso(row.updated_at),
    }
    if detail:
        data["binding_count"] = TMRequirementSourceBinding.query.filter_by(
            connection_id=row.id).count()
    return data


def requirement_source_binding_json(row, detail=False):
    connection = row.connection
    data = {
        "id": row.id, "project_id": row.project_id,
        "specification_id": row.specification_id,
        "connection_id": row.connection_id,
        "connection_name": connection.name if connection else "",
        "source_type": connection.source_type if connection else "",
        "query": row.source_query, "field_mapping": row.field_mapping(),
        "active": row.active, "preview_required": row.preview_required,
        "unattended": row.unattended,
        "schedule_interval_minutes": row.schedule_interval_minutes,
        "next_sync_at": iso(row.next_sync_at),
        "last_sync_at": iso(row.last_sync_at),
        "created_by": row.created_by, "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
    }
    if detail:
        data["run_count"] = TMRequirementSyncRun.query.filter_by(
            binding_id=row.id).count()
    return data


def requirement_sync_item_json(row):
    payload = row.payload()
    return {
        "id": row.id, "position": row.position,
        "external_id": row.external_id, "title": row.title,
        "outcome": row.outcome, "message": row.message,
        "requirement_id": row.requirement_id,
        "external_url": payload.get("url", ""),
        "changed_fields": payload.get("changed_fields") or [],
    }


def requirement_sync_run_json(row, detail=False):
    data = {
        "id": row.id, "binding_id": row.binding_id,
        "project_id": row.project_id, "specification_id": row.specification_id,
        "trigger": row.trigger, "status": row.status,
        "counts": row.counts(), "error": row.error,
        "created_by": row.created_by, "created_at": iso(row.created_at),
        "started_at": iso(row.started_at), "finished_at": iso(row.finished_at),
        "confirmed_by": row.confirmed_by, "confirmed_at": iso(row.confirmed_at),
        "stale": sync_preview_stale(row) if row.status == RUN_PREVIEW else False,
    }
    if detail:
        data["items"] = [requirement_sync_item_json(item) for item in row.items]
    return data


def requirement_source_connection_or_404(connection_id):
    row = db.session.get(TMRequirementSourceConnection, connection_id or "")
    if row is None:
        raise APIError(404, "not_found", "requirement source connection not found")
    return row


def _api_source_connection_values(data, existing=None):
    merged = {}
    keys = ("name", "source_type", "base_url", "credential_ref",
            "list_url_template", "field_mapping_json", "tls_verify",
            "allow_private_network", "active")
    if existing is not None:
        merged = {key: getattr(existing, key) for key in keys}
    for key in ("name", "source_type", "base_url", "credential_ref",
                "list_url_template", "field_mapping_json"):
        if key in data:
            merged[key] = _text(data, key, "", 1024 if key != "name" else 128)
    for key in ("tls_verify", "allow_private_network", "active"):
        if key in data:
            merged[key] = _bool(data, key, bool(merged.get(key, False)))
    try:
        return validate_source_connection_payload(merged, existing=existing)
    except RequirementSourceError as exc:
        raise APIError(400, "validation", exc.message, exc.details)


@tm_api_bp.get("/requirement-source-connections")
@tm_api_required
def api_requirement_source_connections_list():
    """List administrator-defined external requirement source connections."""
    _require_connection_define()
    return jsonify(items=[requirement_source_connection_json(row) for row in
                          TMRequirementSourceConnection.query.order_by(
                              TMRequirementSourceConnection.name).all()])


@tm_api_bp.post("/requirement-source-connections")
@tm_api_required
def api_requirement_source_connection_create():
    """Create a reusable external requirement source connection."""
    _require_connection_define()
    values = _api_source_connection_values(json_body())
    reason = mandatory_api_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    row = TMRequirementSourceConnection(created_by=current_api_user().username)
    before = _source_connection_snapshot(row)
    apply_source_connection_values(row, values)
    db.session.add(row)
    db.session.flush()
    _write_configuration_audit(
        current_api_user().username, "tm.api.requirement_source.connection_created",
        row.name, object_type="requirement_source_connection", object_id=row.id,
        reason=reason,
        changes=_configuration_changes(before, _source_connection_snapshot(row)))
    return jsonify(requirement_source_connection_json(row, detail=True)), 201


@tm_api_bp.get("/requirement-source-connections/<connection_id>")
@tm_api_required
def api_requirement_source_connection_get(connection_id):
    """Read one external requirement source connection."""
    _require_connection_define()
    return jsonify(requirement_source_connection_json(
        requirement_source_connection_or_404(connection_id), detail=True))


@tm_api_bp.patch("/requirement-source-connections/<connection_id>")
@tm_api_required
def api_requirement_source_connection_update(connection_id):
    """Update or deactivate one external requirement source connection."""
    _require_connection_define()
    row = requirement_source_connection_or_404(connection_id)
    values = _api_source_connection_values(json_body(), existing=row)
    reason = mandatory_api_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    before = _source_connection_snapshot(row)
    before_shape = connection_shape(row)
    apply_source_connection_values(row, values)
    preview_resets = reset_binding_previews_for_source_change(row, before_shape)
    detail = row.name
    if preview_resets:
        detail += f"; source shape changed, {preview_resets} binding(s) require preview"
    _write_configuration_audit(
        current_api_user().username, "tm.api.requirement_source.connection_updated",
        detail, object_type="requirement_source_connection", object_id=row.id,
        reason=reason,
        changes=_configuration_changes(before, _source_connection_snapshot(row)))
    return jsonify(requirement_source_connection_json(row, detail=True))


@tm_api_bp.post("/requirement-source-connections/<connection_id>/test")
@tm_api_required
def api_requirement_source_connection_test(connection_id):
    """Run the bounded requirement-source connection test."""
    _require_connection_define()
    row = requirement_source_connection_or_404(connection_id)
    try:
        result = test_source_connection(row)
    except (TrackerConfigError, TrackerSyncError) as exc:
        raise APIError(409, "source_unavailable", redact(str(exc)))
    return jsonify(result)


def _requirement_specification_or_api_error(project, specification_id):
    row = db.session.get(TMRequirementSpecification, specification_id or "")
    if row is None or row.project_id != project.id:
        raise APIError(404, "not_found", REQUIREMENT_SPECIFICATION_NOT_FOUND_MESSAGE)
    return row


def _requirement_source_binding_or_api_error(project, binding_id):
    row = db.session.get(TMRequirementSourceBinding, binding_id or "")
    if row is None or row.project_id != project.id:
        raise APIError(404, "not_found", "requirement source binding not found")
    return row


def _api_source_binding_values(data, existing=None):
    merged = {}
    if existing is not None:
        merged = {
            "connection_id": existing.connection_id, "query": existing.source_query,
            "field_mapping_json": existing.field_mapping_json,
            "active": existing.active,
            "unattended": existing.unattended,
            "schedule_interval_minutes": existing.schedule_interval_minutes,
        }
    for key in ("connection_id", "query", "field_mapping_json"):
        if key in data:
            merged[key] = _text(data, key, "", 1024)
    if "active" in data:
        merged["active"] = _bool(data, "active", bool(merged.get("active", True)))
    if "unattended" in data:
        merged["unattended"] = _bool(
            data, "unattended", bool(merged.get("unattended", False)))
    if "schedule_interval_minutes" in data:
        merged["schedule_interval_minutes"] = _int(
            data, "schedule_interval_minutes", 0)
    try:
        return validate_binding_values(merged, existing=existing)
    except RequirementSourceError as exc:
        raise APIError(400, "validation", exc.message, exc.details)


@tm_api_bp.get("/projects/<project_id>/requirement-specifications/<specification_id>/requirement-sources")
@tm_api_required
def api_requirement_source_bindings_list(project_id, specification_id):
    """List requirement source bindings for one requirement specification."""
    project = project_or_404(project_id)
    _requirements_enabled(project)
    spec = _requirement_specification_or_api_error(project, specification_id)
    rows = TMRequirementSourceBinding.query.filter_by(
        specification_id=spec.id).all()
    return jsonify(items=[requirement_source_binding_json(row) for row in rows])


@tm_api_bp.post("/projects/<project_id>/requirement-specifications/<specification_id>/requirement-sources")
@tm_api_required
def api_requirement_source_binding_create(project_id, specification_id):
    """Bind a requirement source to a specification."""
    project = project_or_404(project_id)
    _requirements_enabled(project)
    require_project_write(project, CONNECTIONS_BIND_PERMISSION)
    spec = _requirement_specification_or_api_error(project, specification_id)
    values = _api_source_binding_values(json_body())
    row = TMRequirementSourceBinding(
        project_id=project.id, specification_id=spec.id,
        connection_id=values["connection"].id, source_query=values["query"],
        field_mapping_json=values["field_mapping_json"],
        active=values["active"],
        schedule_interval_minutes=values["schedule_interval_minutes"],
        created_by=current_api_user().username)
    schedule_next(row)
    db.session.add(row)
    record_audit(current_api_user().username,
                 "tm.api.requirement_source.binding_created",
                 f"{project.code}/{spec.title}: {values['connection'].name}")
    return jsonify(requirement_source_binding_json(row, detail=True)), 201


@tm_api_bp.patch("/projects/<project_id>/requirement-source-bindings/<binding_id>")
@tm_api_required
def api_requirement_source_binding_update(project_id, binding_id):
    """Update a requirement source query, mapping, state or schedule."""
    project = project_or_404(project_id)
    _requirements_enabled(project)
    require_project_write(project, CONNECTIONS_BIND_PERMISSION)
    row = _requirement_source_binding_or_api_error(project, binding_id)
    values = _api_source_binding_values(json_body(), existing=row)
    source_changed = (row.connection_id != values["connection"].id or
                      row.source_query != values["query"] or
                      row.field_mapping_json != values["field_mapping_json"])
    row.connection_id = values["connection"].id
    row.source_query = values["query"]
    row.field_mapping_json = values["field_mapping_json"]
    row.active = values["active"]
    if not row.preview_required:
        row.unattended = bool(values.get("unattended"))
    row.schedule_interval_minutes = values["schedule_interval_minutes"]
    if source_changed:
        row.preview_required = True
        row.unattended = False
        row.source_revision = int(row.source_revision or 0) + 1
    schedule_next(row)
    record_audit(current_api_user().username,
                 "tm.api.requirement_source.binding_updated",
                 f"{project.code}: {row.id}")
    return jsonify(requirement_source_binding_json(row, detail=True))


@tm_api_bp.post("/projects/<project_id>/requirement-source-bindings/<binding_id>/sync")
@tm_api_required
def api_requirement_source_binding_sync(project_id, binding_id):
    """Start an on-demand one-way requirement synchronization."""
    project = project_or_404(project_id)
    _requirements_enabled(project)
    require_project_write(project, CONNECTIONS_BIND_PERMISSION)
    binding = _requirement_source_binding_or_api_error(project, binding_id)
    try:
        run = create_sync_preview(binding, trigger="api",
                                  actor=current_api_user().username,
                                  commit=False)
        record_audit(current_api_user().username,
                     "tm.api.requirement_source.sync_started",
                     f"{binding.id}: {run.id}")
        if run.status == RUN_PREVIEW and binding.unattended and not binding.preview_required:
            apply_sync_run(
                run, actor=current_api_user().username,
                reason="Unattended synchronization authorized by binding confirmation")
    except RequirementSourceError as exc:
        raise APIError(409, "conflict", exc.message, exc.details)
    status = 200 if run.status != RUN_PREVIEW else 202
    return jsonify(requirement_sync_run_json(run, detail=True)), status


@tm_api_bp.get("/projects/<project_id>/requirement-source-runs")
@tm_api_required
def api_requirement_source_runs_list(project_id):
    """List requirement synchronization run logs in one project."""
    project = project_or_404(project_id)
    _requirements_enabled(project)
    query = TMRequirementSyncRun.query.filter_by(project_id=project.id).order_by(
        TMRequirementSyncRun.created_at.desc())
    return paginated(query, requirement_sync_run_json)


def _requirement_sync_run_or_api_error(project, run_id):
    row = db.session.get(TMRequirementSyncRun, run_id or "")
    if row is None or row.project_id != project.id:
        raise APIError(404, "not_found", "requirement synchronization run not found")
    return row


@tm_api_bp.get("/projects/<project_id>/requirement-source-runs/<run_id>")
@tm_api_required
def api_requirement_source_run_get(project_id, run_id):
    """Read one requirement synchronization preview/log with per-item outcomes."""
    project = project_or_404(project_id)
    _requirements_enabled(project)
    return jsonify(requirement_sync_run_json(
        _requirement_sync_run_or_api_error(project, run_id), detail=True))


@tm_api_bp.post("/projects/<project_id>/requirement-source-runs/<run_id>/confirm")
@tm_api_required
def api_requirement_source_run_confirm(project_id, run_id):
    """Confirm and atomically apply a requirement synchronization preview."""
    project = project_or_404(project_id)
    _requirements_enabled(project)
    require_project_write(project, CONNECTIONS_BIND_PERMISSION)
    run = _requirement_sync_run_or_api_error(project, run_id)
    data = request.get_json(silent=True) or {}
    reason = mandatory_api_reason(audit_events.AUDIT_EVENT_TM_OBJECT_STATUS_CHANGED)
    try:
        apply_sync_run(run, actor=current_api_user().username,
                       choose_unattended=_bool(data, "unattended", False),
                       reason=reason)
    except RequirementSourceError as exc:
        raise APIError(409, "conflict", exc.message, exc.details)
    return jsonify(requirement_sync_run_json(run, detail=True))



# ---------- extensions (Delta2 PLG) ----------


def _require_extension_admin():
    if not can(current_api_user(), None, "extensions.manage"):
        raise APIError(403, "permission", ADMIN_PERMISSION_REQUIRED_MESSAGE)


def _extension_or_api_error(key):
    from .extension_models import TMExtension
    row = db.session.get(TMExtension, key or "")
    if row is None:
        raise APIError(404, "not_found", "extension not found")
    return row


def extension_json(row, detail=False):
    data = row.as_dict()
    if detail:
        from .extension_svc import extension_configuration
        data["settings_schema"] = row.settings_schema()
        data["configuration"] = extension_configuration(row)
    return data


def _sync_extensions_for_api():
    from .extension_svc import sync_discovered_extensions
    sync_discovered_extensions(force=True)


@tm_api_bp.get("/extensions")
@tm_api_required
def api_extensions_list():
    """List server-installed extension packages and health state."""
    _require_extension_admin()
    from .extension_models import TMExtension
    _sync_extensions_for_api()
    return jsonify(items=[extension_json(row) for row in
                          TMExtension.query.order_by(
                              TMExtension.display_name,
                              TMExtension.key).all()])


@tm_api_bp.get("/extensions/<key>")
@tm_api_required
def api_extension_get(key):
    """Read one extension entry including non-secret configuration references."""
    _require_extension_admin()
    _sync_extensions_for_api()
    return jsonify(extension_json(_extension_or_api_error(key), detail=True))


@tm_api_bp.post("/extensions/<key>/state")
@tm_api_required
def api_extension_state(key):
    """Enable or disable an extension without restart."""
    _require_extension_admin()
    from .extension_models import STATE_DISABLED, STATE_ENABLED, STATE_INCOMPATIBLE
    from .extension_svc import active_extensions, reset_extension_runtime
    _sync_extensions_for_api()
    row = _extension_or_api_error(key)
    data = json_body()
    enabled = _bool(data, "enabled", None)
    if enabled is None:
        raise APIError(400, "validation", "enabled is required")
    if enabled and row.state == STATE_INCOMPATIBLE:
        raise APIError(409, "incompatible", row.incompatibility_reason)
    reason = mandatory_api_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    before = {"enabled": row.enabled, "state": row.state,
              "failure_count": row.failure_count, "last_error": row.last_error}
    row.enabled = bool(enabled)
    row.state = STATE_ENABLED if enabled else STATE_DISABLED
    if enabled:
        row.failure_count = 0
        row.last_error = ""
    after = {"enabled": row.enabled, "state": row.state,
             "failure_count": row.failure_count, "last_error": row.last_error}
    _write_configuration_audit(
        current_api_user().username,
        "tm.api.extension.enabled" if enabled else "tm.api.extension.disabled",
        row.key, object_type="extension", object_id=row.key, reason=reason,
        changes=_configuration_changes(before, after))
    reset_extension_runtime()
    if enabled:
        active_extensions()
        db.session.refresh(row)
    return jsonify(extension_json(row, detail=True))


@tm_api_bp.put("/extensions/<key>/configuration")
@tm_api_required
def api_extension_configuration_update(key):
    """Replace declared extension configuration values.

    Secret-typed settings contain credential *reference names* only. The API
    never accepts or returns credential plaintext; values themselves remain
    in the platform secrets store.
    """
    _require_extension_admin()
    from .extension_svc import (ExtensionContractError,
                                save_extension_configuration,
                                validate_setting_value)
    _sync_extensions_for_api()
    row = _extension_or_api_error(key)
    data = json_body()
    values = data.get("values")
    if not isinstance(values, dict):
        raise APIError(400, "validation", "values must be an object")
    declared = {item["key"] for item in row.settings_schema()}
    unknown = sorted(str(key) for key in values if key not in declared)
    if unknown:
        raise APIError(400, "validation",
                       "unknown extension settings: " + ", ".join(unknown))
    try:
        clean = {item["key"]: validate_setting_value(
            row, item["key"], values[item["key"]])
            for item in row.settings_schema() if item["key"] in values}
    except ExtensionContractError as exc:
        raise APIError(400, "validation", str(exc))
    reason = mandatory_api_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    from .extension_svc import extension_configuration
    before = extension_configuration(row)
    save_extension_configuration(row, clean, commit=False)
    _write_configuration_audit(
        current_api_user().username, "tm.api.extension.configured", row.key,
        object_type="extension", object_id=row.key, reason=reason,
        changes=_configuration_changes(before, clean))
    return jsonify(extension_json(row, detail=True))


@tm_api_bp.get("/extension-management/failure-threshold")
@tm_api_required
def api_extension_failure_threshold_get():
    _require_extension_admin()
    from .extension_svc import failure_threshold
    return jsonify(failure_threshold=failure_threshold())


@tm_api_bp.put("/extension-management/failure-threshold")
@tm_api_required
def api_extension_failure_threshold_update():
    _require_extension_admin()
    from .extension_svc import (MAX_FAILURE_THRESHOLD,
                                set_failure_threshold)
    value = _int(json_body(), "failure_threshold", 0)
    if not 1 <= value <= MAX_FAILURE_THRESHOLD:
        raise APIError(400, "validation",
                       f"failure_threshold must be 1..{MAX_FAILURE_THRESHOLD}")
    reason = mandatory_api_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    from .extension_svc import failure_threshold
    before = failure_threshold()
    set_failure_threshold(value)
    _write_configuration_audit(
        current_api_user().username, "tm.api.extension.failure_threshold",
        str(value), object_type="settings",
        object_id="tm.extension.failure_threshold", reason=reason,
        changes={"failure_threshold": {"old": before, "new": value}})
    return jsonify(failure_threshold=value)


# ---------- generated OpenAPI description (API-04) ----------


def _openapi_path(rule):
    path = rule.rule
    if path.startswith(API_V1_PREFIX):
        path = path[len(API_V1_PREFIX):] or "/"
    for arg in sorted(rule.arguments):
        path = path.replace(f"<{arg}>", "{" + arg + "}")
        path = path.replace(f"<int:{arg}>", "{" + arg + "}")
    return path


def openapi_document():
    """Generate the OpenAPI skeleton from the registered Flask routes so it
    cannot silently drift from the implemented surface. Shared error, auth,
    pagination and result-intake semantics are documented explicitly."""
    paths = _collect_openapi_paths()
    return {
        "openapi": "3.0.3",
        "info": {
            "title": "Arktos Drumlin REST API",
            "version": "1.0.0",
            "description": (
                "Token-authenticated JSON API for Arktos Drumlin. Tokens are "
                "user-created, expire, may be read-only and never widen the "
                "owner's project role. Mutations honour the same permission "
                "matrix, immutable versioning, module switches and execution "
                "history rules as the browser UI. Executed test-case versions "
                "and exactly linked requirement versions are content-locked; "
                "content edits create audited copy versions, and eligible "
                "newest versions have DELETE version endpoints. List endpoints "
                "use page/per_page "
                "pagination and endpoint-specific equality/text filters. Text-template "
                "endpoints expose scoped reusable rich-text content, default ownership "
                "and placeholder resolution without ever rewriting inserted text. Watching "
                "endpoints expose personal in-app object watches, feed read state, "
                "the automatic-watching preference and administrator retention. Errors "
                "use {error:{kind,message,details}}. The stable external result "
                "intake contract is POST /plans/{plan_id}/executions with case_id, "
                "build_id, status and optional platform, inventory item, origin, "
                "source timestamp, duration, notes and step results. The ingestion "
                "timestamp is always server-assigned. Execution responses include "
                "the immutable ingestion time (recorded_at) and strictly "
                "increasing sequence; repository endpoints manage administrator "
                "connections, project bindings, per-version script links and bounded "
                "existence checks with the same fixed permissions. Requirement-source endpoints manage administrator connections, "
                "specification bindings, preview-confirm synchronization runs and per-item logs while blocking local edits "
                "of externally mastered fields. Baseline endpoints create, read, compare and administrator-delete immutable "
                "checksummed plan/specification snapshots with the fixed baseline permissions. Result ordering is recorded "
                "time then sequence, while executed_at remains source-record content "
                "rather than the server ingestion instant. XML exchange endpoints expose the published schema, base64-encoded "
                "canonical exports, two-phase atomic imports and project-scoped "
                "foreign-XML mapping profiles. Extension endpoints expose administrator discovery, health, "
                "enablement, failure-threshold and reference-only configuration management."
            ),
        },
        "servers": [{"url": API_V1_PREFIX}],
        "paths": paths,
        "components": {
            "securitySchemes": {
                "bearerAuth": {"type": "http", "scheme": "bearer",
                               "bearerFormat": "tmapi token"}
            },
            "schemas": {
                "Error": {
                    "type": "object",
                    "required": ["error"],
                    "properties": {
                        "error": {
                            "type": "object",
                            "required": ["kind", "message", "details"],
                            "properties": {
                                "kind": {"type": "string"},
                                "message": {"type": "string"},
                                "details": {"type": "object"},
                            },
                        },
                    },
                },
                "ValidationInstallationCheck": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "status": {"type": "string", "enum": ["pass", "fail", "error"]},
                        "started_at": {"type": "string", "format": "date-time"},
                        "finished_at": {"type": "string", "format": "date-time"},
                        "manifest_path": {"type": "string"},
                        "manifest_sha256": {"type": "string"},
                        "checked_count": {"type": "integer"},
                        "mismatch_count": {"type": "integer"},
                        "missing_count": {"type": "integer"},
                        "error": {"type": "string"},
                        "details": {"type": "object"},
                        "actor_key": {"type": "string"},
                        "source": {"type": "string"},
                    },
                },
                "ValidationConfigurationBaseline": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"}, "name": {"type": "string"},
                        "created_at": {"type": "string", "format": "date-time"},
                        "created_by_key": {"type": "string"},
                        "product_version": {"type": "string"},
                        "build": {"type": "string"},
                        "content_hash": {"type": "string"},
                        "content": {"type": "object"},
                    },
                },
                "ValidationConfigurationComparison": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"}, "baseline_id": {"type": "string", "nullable": True},
                        "baseline_name": {"type": "string"},
                        "baseline_hash": {"type": "string"},
                        "current_hash": {"type": "string"},
                        "compared_at": {"type": "string", "format": "date-time"},
                        "actor_key": {"type": "string"},
                        "difference_count": {"type": "integer"},
                        "differences": {"type": "array", "items": {"type": "object"}},
                        "report_hash": {"type": "string"},
                    },
                },
                "ValidationPeriodicReport": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "period_start": {"type": "string", "format": "date-time"},
                        "period_end": {"type": "string", "format": "date-time"},
                        "generated_at": {"type": "string", "format": "date-time"},
                        "generated_by_key": {"type": "string"},
                        "content_hash": {"type": "string"},
                        "content": {"type": "object"},
                    },
                },
                "ValidationRestoreReport": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"}, "mode": {"type": "string"},
                        "actor": {"type": "string"},
                        "restored_at": {"type": "string", "format": "date-time"},
                        "backup_created_at": {"type": "string"},
                        "backup_app_version": {"type": "string"},
                        "backup_db_revision": {"type": "string"},
                        "sections": {"type": "object"},
                        "skipped": {"type": "array", "items": {"type": "string"}},
                        "attention": {"type": "array", "items": {"type": "string"}},
                        "verification": {"type": "object"},
                        "status": {"type": "string"},
                        "content_hash": {"type": "string"},
                    },
                },
                "AuditEvent": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "sequence_no": {"type": "integer", "nullable": True},
                        "occurred_at": {"type": "string", "format": "date-time"},
                        "actor_user_id": {"type": "integer", "nullable": True},
                        "actor_key": {"type": "string"},
                        "actor_display": {"type": "object"},
                        "event": {"type": "string"},
                        "event_code": {"type": "string"},
                        "object_type": {"type": "string"},
                        "object_id": {"type": "string"},
                        "project_id": {"type": "string"},
                        "outcome": {"type": "string", "enum": ["success", "denied", "failed"]},
                        "source": {"type": "string", "enum": ["ui", "api", "import", "worker", "scheduler", "system"]},
                        "request_id": {"type": "string"},
                        "session_id": {"type": "string"},
                        "token_id": {"type": "string"},
                        "reason": {"type": "string"},
                        "content_reference": {"type": "string"},
                        "content_hash": {"type": "string"},
                        "legacy_pre_chain": {"type": "boolean"},
                        "previous_hash": {"type": "string"},
                        "record_hash": {"type": "string"},
                        "detail": {"type": "string"},
                        "changes": {"type": "array", "items": {"type": "object"}},
                    },
                },
                "AuditReview": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "status": {"type": "string", "enum": ["open", "completed"]},
                        "scope_start": {"type": "string", "format": "date-time"},
                        "scope_end": {"type": "string", "format": "date-time"},
                        "project_id": {"type": "string"},
                        "plan_id": {"type": "string"},
                        "build_id": {"type": "string"},
                        "event_category": {"type": "string"},
                        "critical_only": {"type": "boolean"},
                        "critical_filters": {"type": "array", "items": {"type": "string"}},
                        "result": {"type": "string"},
                        "comment": {"type": "string"},
                        "procedure_reference": {"type": "string"},
                        "entry_count": {"type": "integer"},
                        "signed_entry_count": {"type": "integer"},
                        "own_entry_count": {"type": "integer"},
                        "created_by": {"type": "string"},
                        "created_at": {"type": "string", "format": "date-time"},
                        "completed_by": {"type": "string"},
                        "completed_at": {"type": "string", "format": "date-time", "nullable": True},
                        "signature_id": {"type": "string"},
                        "signature": {"type": "object", "nullable": True},
                    },
                },
                "AuditException": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "audit_event_id": {"type": "integer"},
                        "review_id": {"type": "string"},
                        "comment": {"type": "string"},
                        "status": {"type": "string", "enum": ["open", "resolved"]},
                        "owner_user_id": {"type": "integer", "nullable": True},
                        "owner_username": {"type": "string"},
                        "flagged_by": {"type": "string"},
                        "flagged_at": {"type": "string", "format": "date-time"},
                        "resolution_comment": {"type": "string"},
                        "resolved_by": {"type": "string"},
                        "resolved_at": {"type": "string", "format": "date-time", "nullable": True},
                        "resolution_signature_id": {"type": "string"},
                    },
                },
                "AuditCatalogueEntry": {
                    "type": "object",
                    "properties": {
                        "code": {"type": "string"},
                        "log_type": {"type": "string", "enum": ["audit", "operational"]},
                        "category": {"type": "string"},
                        "description": {"type": "string"},
                        "severity_guidance": {"type": "string"},
                        "mandatory_reason": {"type": "boolean"},
                        "base_mandatory": {"type": "boolean"},
                        "custom_mandatory": {"type": "boolean"},
                        "effective_mandatory": {"type": "boolean"},
                    },
                },
                "AuditSeal": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "seal_type": {"type": "string", "enum": ["daily", "on_demand", "migration"]},
                        "last_sequence": {"type": "integer"},
                        "last_hash": {"type": "string"},
                        "record_count": {"type": "integer"},
                        "sealed_at": {"type": "string", "format": "date-time"},
                        "external_status": {"type": "string", "enum": ["written", "not_configured", "failed"]},
                        "external_reference": {"type": "string"},
                        "external_error": {"type": "string"},
                        "seal_hash": {"type": "string"},
                        "created_by_user_id": {"type": "integer", "nullable": True},
                        "created_by_key": {"type": "string"},
                    },
                },
                "AuditIntegrityRun": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "trigger_source": {"type": "string", "enum": ["manual", "scheduled", "restore", "upgrade"]},
                        "started_at": {"type": "string", "format": "date-time"},
                        "finished_at": {"type": "string", "format": "date-time"},
                        "status": {"type": "string", "enum": ["verified", "failed", "error", "running"]},
                        "first_failing_sequence": {"type": "integer", "nullable": True},
                        "failure_nature": {"type": "string"},
                        "failure_message": {"type": "string"},
                        "checked_count": {"type": "integer"},
                        "last_sequence": {"type": "integer", "nullable": True},
                        "last_hash": {"type": "string"},
                        "seal_count": {"type": "integer"},
                        "external_status": {"type": "string"},
                    },
                },
                "AuditIntegrityStatus": {
                    "type": "object",
                    "properties": {
                        "chain_started": {"type": "boolean"},
                        "latest_verification": {"$ref": AUDIT_INTEGRITY_RUN_SCHEMA_REF},
                        "latest_seal": {"$ref": AUDIT_SEAL_SCHEMA_REF},
                        "external_anchoring": {"type": "object"},
                    },
                },
                "AuditIntegrityConfig": {
                    "type": "object",
                    "required": ["reason"],
                    "properties": {
                        "external_file_path": {"type": "string"},
                        "reason": {"type": "string", "minLength": 10, "maxLength": 500},
                    },
                },
                "TimeDriftCheck": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "checked_at": {"type": "string", "format": "date-time"},
                        "source": {"type": "string"},
                        "status": {"type": "string", "enum": ["ok", "over_threshold", "error"]},
                        "server_time_utc": {"type": "string", "format": "date-time", "nullable": True},
                        "source_time_utc": {"type": "string", "format": "date-time", "nullable": True},
                        "drift_seconds": {"type": "number", "nullable": True},
                        "round_trip_seconds": {"type": "number", "nullable": True},
                        "threshold_seconds": {"type": "number"},
                        "error": {"type": "string"},
                    },
                },
                "TimeDriftStatus": {
                    "type": "object",
                    "properties": {
                        "configured": {"type": "boolean"},
                        "state": {"type": "string"},
                        "display_state": {"type": "string"},
                        "source": {"type": "string"},
                        "source_error": {"type": "string"},
                        "threshold_seconds": {"type": "number"},
                        "monitor_interval_seconds": {"type": "integer"},
                        "latest_check": {"$ref": TIME_DRIFT_CHECK_SCHEMA_REF},
                    },
                },
                "TimeDriftConfig": {
                    "type": "object",
                    "required": ["reason"],
                    "properties": {
                        "time_source": {"type": "string", "maxLength": 255},
                        "drift_threshold_seconds": {"type": "number", "minimum": 0.1, "maximum": 86400, "default": 5.0},
                        "reason": {"type": "string", "minLength": 10, "maxLength": 500},
                    },
                },
                "SystemAlarm": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "condition": {"type": "string"},
                        "condition_label": {"type": "string"},
                        "source_key": {"type": "string"},
                        "state": {"type": "string", "enum": ["active", "acknowledged", "resolved"]},
                        "message": {"type": "string"},
                        "details": {"type": "string"},
                        "first_raised_at": {"type": "string", "format": "date-time"},
                        "last_raised_at": {"type": "string", "format": "date-time"},
                        "last_detected_at": {"type": "string", "format": "date-time"},
                        "occurrence_count": {"type": "integer"},
                        "acknowledged_by_user_id": {"type": "integer", "nullable": True},
                        "acknowledged_by_key": {"type": "string"},
                        "acknowledged_at": {"type": "string", "format": "date-time", "nullable": True},
                        "acknowledgement_comment": {"type": "string"},
                        "acknowledgement_expires_at": {"type": "string", "format": "date-time", "nullable": True},
                        "resolved_at": {"type": "string", "format": "date-time", "nullable": True},
                    },
                },
                "AlarmSettings": {
                    "type": "object",
                    "properties": {
                        "acknowledgement_period_hours": {"type": "number", "minimum": 0, "exclusiveMinimum": True, "maximum": 720, "default": 24.0},
                        "external_seal_unreachable_hours": {"type": "number", "minimum": 0, "exclusiveMinimum": True, "maximum": 720, "default": 24.0},
                        "log_storage_threshold_percent": {"type": "number", "minimum": 50, "maximum": 100, "exclusiveMaximum": True, "default": 90.0},
                        "unreviewed_audit_age_days": {"type": "number", "minimum": 0, "exclusiveMinimum": True, "maximum": 3650, "default": 35.0},
                    },
                },
                "AlarmSettingsWrite": {
                    "type": "object",
                    "required": ["reason"],
                    "properties": {
                        "acknowledgement_period_hours": {"type": "number", "minimum": 0, "exclusiveMinimum": True, "maximum": 720, "default": 24.0},
                        "external_seal_unreachable_hours": {"type": "number", "minimum": 0, "exclusiveMinimum": True, "maximum": 720, "default": 24.0},
                        "log_storage_threshold_percent": {"type": "number", "minimum": 50, "maximum": 100, "exclusiveMaximum": True, "default": 90.0},
                        "unreviewed_audit_age_days": {"type": "number", "minimum": 0, "exclusiveMinimum": True, "maximum": 3650, "default": 35.0},
                        "reason": {"type": "string", "minLength": 10, "maxLength": 500},
                    },
                },
                "OperationalLogEvent": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "event_id": {"type": "string"},
                        "sequence_no": {"type": "integer", "nullable": True},
                        "occurred_at": {"type": "string", "format": "date-time"},
                        "severity": {"type": "string", "enum": ["debug", "info", "warning", "error", "critical"]},
                        "component": {"type": "string"},
                        "category": {"type": "string"},
                        "project_id": {"type": "string"},
                        "execution_id": {"type": "string"},
                        "worker_id": {"type": "string"},
                        "correlation_id": {"type": "string"},
                        "request_id": {"type": "string"},
                        "source": {"type": "string"},
                        "instance_id": {"type": "string"},
                        "product_version": {"type": "string"},
                        "event_code": {"type": "string"},
                        "outcome": {"type": "string", "enum": ["success", "denied", "failed"]},
                        "actor_user_id": {"type": "integer", "nullable": True},
                        "message": {"type": "string", "maxLength": 4000},
                        "message_truncated": {"type": "boolean"},
                        "message_full_hash": {"type": "string"},
                        "details": {"type": "string"},
                        "previous_hash": {"type": "string"},
                        "record_hash": {"type": "string"},
                    },
                },
                "OperationalLogArchive": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "created_at": {"type": "string", "format": "date-time"},
                        "category": {"type": "string"},
                        "format_version": {"type": "string"},
                        "first_sequence": {"type": "integer", "nullable": True},
                        "last_sequence": {"type": "integer", "nullable": True},
                        "first_row_id": {"type": "integer", "nullable": True},
                        "last_row_id": {"type": "integer", "nullable": True},
                        "row_ids_csv": {"type": "string"},
                        "row_count": {"type": "integer"},
                        "first_chain_hash": {"type": "string"},
                        "last_chain_hash": {"type": "string"},
                        "data_path": {"type": "string"},
                        "manifest_path": {"type": "string"},
                        "data_sha256": {"type": "string"},
                        "manifest_sha256": {"type": "string"},
                        "status": {"type": "string", "enum": ["verified", "failed"]},
                        "verification_error": {"type": "string"},
                    },
                },
                "OperationalLogRetentionStatus": {
                    "type": "object",
                    "properties": {
                        "policies": {"type": "object"},
                        "review_pending": {"type": "boolean"},
                        "legal_hold_enabled": {"type": "boolean"},
                        "legal_hold": {"type": "object", "nullable": True},
                        "archive_root": {"type": "string"},
                        "archive_path_configured": {"type": "boolean"},
                        "archive_count": {"type": "integer"},
                        "failure_count": {"type": "integer"},
                        "latest_archive": {"$ref": OPERATIONAL_ARCHIVE_SCHEMA_REF},
                        "latest_failure": {"$ref": OPERATIONAL_ARCHIVE_SCHEMA_REF},
                    },
                },
                "OperationalLogRetentionConfig": {
                    "type": "object",
                    "required": ["reason"],
                    "properties": {
                        "policies": {"type": "object"},
                        "archive_path": {"type": "string", "maxLength": 900},
                        "reason": {"type": "string", "minLength": 10, "maxLength": 500},
                    },
                },
                "OperationalLogLegalHoldConfig": {
                    "type": "object",
                    "required": ["enabled", "reason"],
                    "properties": {
                        "enabled": {"type": "boolean"},
                        "reason": {"type": "string", "minLength": 10, "maxLength": 500},
                    },
                },
                "OperationalLogSeal": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "category": {"type": "string"},
                        "seal_type": {"type": "string", "enum": ["daily", "on_demand"]},
                        "first_sequence": {"type": "integer"},
                        "last_sequence": {"type": "integer"},
                        "last_hash": {"type": "string"},
                        "record_count": {"type": "integer"},
                        "sealed_at": {"type": "string", "format": "date-time"},
                        "external_status": {"type": "string", "enum": ["written", "not_configured", "failed"]},
                        "external_reference": {"type": "string"},
                        "external_error": {"type": "string"},
                        "seal_hash": {"type": "string"},
                        "created_by_user_id": {"type": "integer", "nullable": True},
                        "created_by_key": {"type": "string"},
                    },
                },
                "OperationalLogIntegrityRun": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "trigger_source": {"type": "string", "enum": ["manual", "scheduled", "restore", "upgrade"]},
                        "started_at": {"type": "string", "format": "date-time"},
                        "finished_at": {"type": "string", "format": "date-time"},
                        "status": {"type": "string", "enum": ["verified", "failed", "error", "running"]},
                        "first_failing_sequence": {"type": "integer", "nullable": True},
                        "failure_nature": {"type": "string"},
                        "failure_message": {"type": "string"},
                        "checked_count": {"type": "integer"},
                        "last_sequence": {"type": "integer", "nullable": True},
                        "last_hash": {"type": "string"},
                        "seal_count": {"type": "integer"},
                        "external_status": {"type": "string"},
                        "created_by_user_id": {"type": "integer", "nullable": True},
                        "created_by_key": {"type": "string"},
                    },
                },
                "OperationalLogIntegrity": {
                    "type": "object",
                    "properties": {
                        "status": {"type": "string", "enum": ["verified", "failed", "error", "unverified"]},
                        "first_failing_sequence": {"type": "integer", "nullable": True},
                        "failure_nature": {"type": "string"},
                        "failure_message": {"type": "string"},
                        "checked_count": {"type": "integer"},
                        "last_sequence": {"type": "integer", "nullable": True},
                        "last_hash": {"type": "string"},
                        "seal_count": {"type": "integer"},
                        "latest_verification": {"$ref": OPERATIONAL_INTEGRITY_RUN_SCHEMA_REF},
                        "latest_seals": {"type": "array", "items": {"$ref": OPERATIONAL_SEAL_SCHEMA_REF}},
                        "external_anchoring": {"type": "object"},
                    },
                },
                "CaseRelationInput": {
                    "type": "object",
                    "required": ["relation_type"],
                    "properties": {
                        "relation_type": {"type": "string", "enum": [
                            "related_to", "depends_on", "blocks",
                            "duplicate_of"]},
                        "related_case_id": {"type": "string"},
                        "related_case_identifier": {"type": "string"},
                    },
                },
                "ScriptLinkInput": {
                    "type": "object",
                    "required": ["connection_id", "path", "ref_type"],
                    "properties": {
                        "connection_id": {"type": "string"},
                        "path": {"type": "string", "maxLength": 512},
                        "ref_type": {"type": "string", "enum": [
                            "branch", "tag", "commit"]},
                        "ref_value": {"type": "string"},
                        "automation_link_id": {"type": "string"},
                        "change_note": {"type": "string", "maxLength": 512},
                    },
                },
                "ElectronicSignature": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "signer_user_id": {"type": "integer"},
                        "signer_username": {"type": "string"},
                        "signer_printed_name": {"type": "string"},
                        "signed_at": {"type": "string", "format": "date-time"},
                        "meaning": {"type": "string", "enum": [
                            "Authored", "Reviewed", "Approved", "Verified"]},
                        "action": {"type": "string"},
                        "comment": {"type": "string"},
                        "object_type": {"type": "string"},
                        "object_id": {"type": "string"},
                        "object_version": {"type": "string"},
                        "object_identifier": {"type": "string"},
                        "project_id": {"type": "string"},
                        "content_reference": {"type": "string"},
                        "content_hash": {"type": "string",
                                         "description": "SHA-256 hash of the canonical signed content"},
                        "auth_method": {"type": "string", "enum": [
                            "local", "ldap", "oidc", "saml"]},
                    },
                },
                "SignatureInput": {
                    "type": "object",
                    "properties": {
                        "signature_password": {
                            "type": "string", "writeOnly": True,
                            "description": "Current local or directory password; required when the project enables a signature requirement for password-authenticated accounts"},
                        "signature_comment": {"type": "string", "maxLength": 2000},
                    },
                },
                "Baseline": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "project_id": {"type": "string"},
                        "plan_id": {"type": "string", "nullable": True},
                        "kind": {"type": "string", "enum": [
                            "plan", "specification"]},
                        "name": {"type": "string"},
                        "description": {"type": "string"},
                        "creator": {"type": "string"},
                        "created_at": {"type": "string", "format": "date-time"},
                        "automatic": {"type": "boolean"},
                        "checksum_sha256": {"type": "string"},
                        "size_bytes": {"type": "integer", "minimum": 0},
                        "signatures": {"type": "array", "items": {
                            "$ref": ELECTRONIC_SIGNATURE_SCHEMA_REF}},
                    },
                },
                "BaselineCreate": {
                    "type": "object",
                    "required": ["kind", "name"],
                    "properties": {
                        "kind": {"type": "string", "enum": [
                            "plan", "specification"]},
                        "plan_id": {"type": "string"},
                        "name": {"type": "string", "maxLength": 255},
                        "description": {"type": "string"},
                        "signature_password": {
                            "type": "string", "writeOnly": True,
                            "description": "Current password when baseline creation requires a signature"},
                        "signature_comment": {"type": "string", "maxLength": 2000},
                    },
                },
                "TextTemplate": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "name": {"type": "string"},
                        "target_field": {"type": "string", "enum": sorted(
                            TEMPLATE_TARGET_FIELDS)},
                        "content": {"type": "string"},
                        "scope": {"type": "string", "enum": [
                            "global", "project", "personal"]},
                        "project_id": {"type": "string", "nullable": True},
                        "user_id": {"type": "integer", "nullable": True},
                        "is_default": {"type": "boolean"},
                    },
                },
                "Execution": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "case_id": {"type": "string"},
                        "build_id": {"type": "string"},
                        "platform_id": {"type": "string", "nullable": True},
                        "status": {"type": "string", "enum": [
                            "passed", "failed", "blocked", "skipped"]},
                        "origin": {"type": "string", "enum": [
                            "manual", "automated", "import"]},
                        "executed_at": {"type": "string", "format": "date-time"},
                        "recorded_at": {"type": "string", "format": "date-time"},
                        "sequence": {"type": "integer", "minimum": 1},
                        "corrections": {"type": "integer", "minimum": 0},
                        "signatures": {"type": "array", "items": {
                            "$ref": ELECTRONIC_SIGNATURE_SCHEMA_REF}},
                    },
                },
                "ExecutionIntake": {
                    "type": "object",
                    "required": ["case_id", "build_id", "status"],
                    "properties": {
                        "case_id": {"type": "string"},
                        "build_id": {"type": "string"},
                        "status": {"type": "string", "enum": [
                            "passed", "failed", "blocked", "skipped"]},
                        "platform_id": {"type": "string"},
                        "inventory_item_id": {"type": "string"},
                        "origin": {"type": "string", "enum": [
                            "manual", "automated"]},
                        "executed_at": {"type": "string", "format": "date-time"},
                        "duration_seconds": {"type": "integer", "minimum": 0},
                        "notes": {"type": "string"},
                        "dependency_override": {"type": "boolean", "default": False},
                        "dependency_override_comment": {"type": "string"},
                        "steps": {"type": "array", "items": {"type": "object"}},
                        "signature_password": {
                            "type": "string", "writeOnly": True,
                            "description": "Current password when result recording requires a signature"},
                        "signature_comment": {"type": "string", "maxLength": 2000},
                    },
                },
            },
            "responses": {
                "Error": {
                    "description": "Consistent API error object",
                    "content": {JSON_MEDIA_TYPE: {
                        "schema": {"$ref": "#/components/schemas/Error"}}},
                },
            },
        },
    }


def _collect_openapi_paths():
    paths = {}
    for rule in sorted(current_app.url_map.iter_rules(),
                       key=lambda row: row.rule):
        if not rule.endpoint.startswith("tm_api.") or \
                rule.endpoint.endswith("api_openapi"):
            continue
        path = _openapi_path(rule)
        entry = paths.setdefault(path, {})
        path_params = [{
            "name": arg, "in": "path", "required": True,
            "schema": {"type": "integer" if arg == "version_number" else "string"},
        } for arg in sorted(rule.arguments)]
        for method in sorted(rule.methods or []):
            if method in ("HEAD", "OPTIONS"):
                continue
            entry[method.lower()] = _openapi_operation(
                rule, method, path, path_params)
    return paths


def _openapi_summary(endpoint):
    view = current_app.view_functions.get(endpoint)
    doc = (getattr(view, "__doc__", "") or "").strip().splitlines()
    if doc:
        return doc[0]
    return endpoint.rsplit(".", 1)[-1].replace("_", " ")


def _base_openapi_operation(rule):
    return {
        "summary": _openapi_summary(rule.endpoint),
        "operationId": rule.endpoint.split(".", 1)[1],
        "security": [{"bearerAuth": []}],
        "responses": {
            "200": {"description": "Successful JSON response"},
            "400": {"$ref": ERROR_RESPONSE_REF},
            "401": {"$ref": ERROR_RESPONSE_REF},
            "403": {"$ref": ERROR_RESPONSE_REF},
            "404": {"$ref": ERROR_RESPONSE_REF},
            "409": {"$ref": ERROR_RESPONSE_REF},
            "429": {"$ref": ERROR_RESPONSE_REF},
        },
    }


def _openapi_write_schemas():
    string_array = {"type": "array", "items": {"type": "string"}}
    watch_object_type = {"type": "string", "enum": list(WATCH_OBJECT_TYPES)}
    return {
        ("POST", VALIDATION_CONFIGURATION_BASELINES_PATH): {
            "type": "object",
            "properties": {"name": {"type": "string", "maxLength": 128}},
        },
        ("POST", VALIDATION_CONFIGURATION_BASELINES_PATH + "/compare"): {
            "type": "object", "required": ["baseline"],
            "properties": {
                "label": {"type": "string", "maxLength": 128},
                "baseline": {"type": "object",
                             "description": "Exported canonical configuration baseline"},
            }},
        ("POST", VALIDATION_PERIODIC_REPORTS_PATH): {
            "type": "object", "required": ["period_start", "period_end"],
            "properties": {
                "period_start": {"type": "string", "format": "date-time"},
                "period_end": {"type": "string", "format": "date-time"},
            }},
        ("POST", VALIDATION_PERIODIC_REPORTS_PATH + "/{report_id}/sign"): {
            "type": "object",
            "properties": {
                "signature_password": {"type": "string", "writeOnly": True},
                "signature_comment": {"type": "string", "maxLength": 2000},
            }},
        ("POST", PROJECT_BASELINES_OPENAPI_PATH):
            {"$ref": "#/components/schemas/BaselineCreate"},
        ("POST", "/plans/{plan_id}/executions"):
            {"$ref": "#/components/schemas/ExecutionIntake"},
        ("POST", "/cases/{case_id}/transition"): {
            "type": "object", "required": ["action"],
            "properties": {
                "action": {"type": "string"},
                "comment": {"type": "string"},
                "reason": {"type": "string"},
                "signature_password": {"type": "string", "writeOnly": True},
                "signature_comment": {"type": "string", "maxLength": 2000},
            }},
        ("PATCH", "/requirements/{req_id}"): {
            "type": "object",
            "properties": {
                "signature_password": {"type": "string", "writeOnly": True},
                "signature_comment": {"type": "string", "maxLength": 2000},
            }},
        ("PATCH", "/plans/{plan_id}"): {
            "type": "object",
            "properties": {
                "signature_password": {"type": "string", "writeOnly": True},
                "signature_comment": {"type": "string", "maxLength": 2000},
            }},
        ("PATCH", "/builds/{build_id}"): {
            "type": "object",
            "properties": {
                "signature_password": {"type": "string", "writeOnly": True},
                "signature_comment": {"type": "string", "maxLength": 2000},
            }},
        ("PATCH", "/executions/{execution_id}"): {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": [
                    "passed", "failed", "blocked", "skipped"]},
                "notes": {"type": "string"},
                "duration_seconds": {"type": "integer", "minimum": 0},
                "reason": {"type": "string", "minLength": 10},
                "signature_password": {"type": "string", "writeOnly": True},
                "signature_comment": {"type": "string", "maxLength": 2000},
            }},
        ("POST", "/cases/{case_id}/relations"):
            {"$ref": "#/components/schemas/CaseRelationInput"},
        ("POST", AUDIT_REVIEWS_PATH): {
            "type": "object", "required": ["scope_start", "scope_end"],
            "properties": {
                "scope_start": {"type": "string", "format": "date-time"},
                "scope_end": {"type": "string", "format": "date-time"},
                "project_id": {"type": "string"},
                "plan_id": {"type": "string"},
                "build_id": {"type": "string"},
                "event_category": {"type": "string"},
                "critical_only": {"type": "boolean", "default": False},
                "critical_filters": {"type": "array", "items": {"type": "string"}},
                "comment": {"type": "string", "maxLength": 4000},
            }},
        ("POST", "/audit/reviews/{review_id}/exceptions"): {
            "type": "object", "required": ["audit_event_id", "comment"],
            "properties": {
                "audit_event_id": {"type": "integer"},
                "comment": {"type": "string", "minLength": 1, "maxLength": 4000},
                "owner_username": {"type": "string", "maxLength": 64},
            }},
        ("POST", "/audit/reviews/{review_id}/complete"): {
            "type": "object", "required": ["result"],
            "properties": {
                "result": {"type": "string", "enum": [
                    "reviewed_no_exceptions", "reviewed_exceptions_noted",
                    "follow_up_required"]},
                "signature_password": {"type": "string", "writeOnly": True},
                "signature_comment": {"type": "string", "maxLength": 2000},
            }},
        ("POST", "/audit/exceptions/{exception_id}/resolve"): {
            "type": "object", "required": ["resolution_comment"],
            "properties": {
                "resolution_comment": {"type": "string", "minLength": 1, "maxLength": 4000},
                "signature_password": {"type": "string", "writeOnly": True},
                "signature_comment": {"type": "string", "maxLength": 2000},
            }},
        ("PUT", AUDIT_REVIEW_SETTINGS_PATH): {
            "type": "object", "required": ["reason"],
            "properties": {
                "procedure_reference": {"type": "string", "maxLength": 255},
                "alarm_age_days": {"type": "number", "minimum": 1, "maximum": 3650},
                "critical_filters": {"type": "array", "items": {"type": "string"}},
                "reason": {"type": "string", "minLength": 10, "maxLength": 500},
            }},
        ("PUT", "/projects/{project_id}/settings/signatures"): {
            "type": "object", "required": ["options", "reason"],
            "properties": {
                "options": {
                    "type": "object",
                    "required": list(SIGNABLE_ACTION_CHOICES),
                    "properties": {action: {"type": "boolean"}
                                   for action in SIGNABLE_ACTION_CHOICES},
                    "additionalProperties": False,
                },
                "reason": {"type": "string", "minLength": 10},
            }},
        ("POST", "/audit/exports"): {
            "type": "object",
            "properties": {
                "format": {"type": "string", "enum": ["csv", "json", "pdf"], "default": "csv"},
                "filters": {"type": "object"},
                "timezone": {"type": "string", "default": "UTC"},
            }},
        ("POST", "/operational-log/exports"): {
            "type": "object",
            "properties": {
                "format": {"type": "string", "enum": ["csv", "jsonl"], "default": "csv"},
                "filters": {"type": "object"},
                "timezone": {"type": "string", "default": "UTC"},
            }},
        ("POST", "/audit/integrity/config"):
            {"$ref": "#/components/schemas/AuditIntegrityConfig"},
        ("POST", OPERATIONAL_LOG_RETENTION_PATH):
            {"$ref": "#/components/schemas/OperationalLogRetentionConfig"},
        ("PUT", OPERATIONAL_LOG_RETENTION_PATH):
            {"$ref": "#/components/schemas/OperationalLogRetentionConfig"},
        ("POST", OPERATIONAL_LOG_RETENTION_REVIEW_PATH):
            {"type": "object", "required": ["reason"], "properties": {
                "reason": {"type": "string", "minLength": 10, "maxLength": 500}}},
        ("POST", OPERATIONAL_LOG_LEGAL_HOLD_PATH):
            {"$ref": "#/components/schemas/OperationalLogLegalHoldConfig"},
        ("PUT", OPERATIONAL_LOG_LEGAL_HOLD_PATH):
            {"$ref": "#/components/schemas/OperationalLogLegalHoldConfig"},
        ("POST", "/time/config"):
            {"$ref": "#/components/schemas/TimeDriftConfig"},
        ("POST", ALARM_SETTINGS_PATH):
            {"$ref": ALARM_SETTINGS_WRITE_SCHEMA_REF},
        ("PUT", ALARM_SETTINGS_PATH):
            {"$ref": ALARM_SETTINGS_WRITE_SCHEMA_REF},
        ("POST", "/alarms/{alarm_id}/acknowledge"): {
            "type": "object", "required": ["comment"],
            "properties": {
                "comment": {"type": "string", "minLength": 1, "maxLength": 1000}}},
        ("POST", "/plans/{plan_id}/adopt-versions"): {
            "type": "object", "properties": {
                "dry_run": {"type": "boolean", "default": True},
                "scope": {"type": "string",
                          "enum": ["entry", "selection", "suite", "all"]},
                "entry_ids": string_array,
                "suite_id": {"type": "string"},
            }},
        ("PUT", "/cases/{case_id}/versions/{version_number}/keywords"): {
            "type": "object", "properties": {
                "keyword_ids": string_array,
                "keywords": string_array,
            }},
        ("POST", "/extensions/{key}/state"): {
            "type": "object", "required": ["enabled", "reason"],
            "properties": {
                "enabled": {"type": "boolean"},
                "reason": {"type": "string", "minLength": 10, "maxLength": 500}}},
        ("PUT", "/extensions/{key}/configuration"): {
            "type": "object", "required": ["values", "reason"],
            "properties": {
                "values": {
                    "type": "object",
                    "description": "Declared extension setting values; secret_ref entries "
                    "are credential-reference names, never secret plaintext"},
                "reason": {"type": "string", "minLength": 10, "maxLength": 500}}},
        ("PUT", "/extension-management/failure-threshold"): {
            "type": "object", "required": ["failure_threshold", "reason"],
            "properties": {
                "failure_threshold": {"type": "integer", "minimum": 1, "maximum": 20},
                "reason": {"type": "string", "minLength": 10, "maxLength": 500}}},
        ("POST", "/requirement-source-connections"): {
            "type": "object", "required": ["name", "source_type", "base_url", "reason"],
            "properties": {
                "name": {"type": "string", "maxLength": 128},
                "source_type": {"type": "string", "enum": list(SOURCE_TYPES),
                              "description": "Core values are enumerated; enabled extension adapters "
                              "may add runtime values accepted by validation."},
                "base_url": {"type": "string", "format": "uri"},
                "credential_ref": {"type": "string"},
                "list_url_template": {"type": "string"},
                "field_mapping_json": {"type": "string"},
                "tls_verify": {"type": "boolean", "default": True},
                "allow_private_network": {"type": "boolean", "default": False},
                "active": {"type": "boolean", "default": True},
            }},
        ("PATCH", "/requirement-source-connections/{connection_id}"): {
            "type": "object"},
        ("POST", "/projects/{project_id}/requirement-specifications/{specification_id}/requirement-sources"): {
            "type": "object", "required": ["connection_id", "query"],
            "properties": {
                "connection_id": {"type": "string"},
                "query": {"type": "string", "maxLength": 1024},
                "field_mapping_json": {"type": "string"},
                "active": {"type": "boolean", "default": True},
                "schedule_interval_minutes": {"type": "integer", "minimum": 0, "maximum": 10080},
            }},
        ("PATCH", "/projects/{project_id}/requirement-source-bindings/{binding_id}"): {
            "type": "object",
            "properties": {
                "connection_id": {"type": "string"},
                "query": {"type": "string", "maxLength": 1024},
                "field_mapping_json": {"type": "string"},
                "active": {"type": "boolean"},
                "unattended": {"type": "boolean"},
                "schedule_interval_minutes": {"type": "integer", "minimum": 0, "maximum": 10080},
            }},
        ("POST", "/projects/{project_id}/requirement-source-runs/{run_id}/confirm"): {
            "type": "object", "required": ["reason"],
            "properties": {
                "unattended": {"type": "boolean", "default": False},
                "reason": {"type": "string", "minLength": 10, "maxLength": 500},
            }},
        ("POST", "/repository-connections"): {
            "type": "object", "required": ["name", "repository_type", "reason"],
            "properties": {
                "name": {"type": "string", "maxLength": 128},
                "repository_type": {"type": "string", "enum": [
                    "github", "gitlab", "bitbucket", "generic_git"]},
                "repository_url": {"type": "string", "format": "uri"},
                "default_ref": {"type": "string"},
                "credential_ref": {"type": "string"},
                "firn_binding_id": {"type": "string"},
                "file_url_template": {"type": "string"},
                "tls_verify": {"type": "boolean", "default": True},
                "allow_private_network": {"type": "boolean", "default": False},
                "active": {"type": "boolean", "default": True},
            }},
        ("PATCH", "/repository-connections/{connection_id}"): {
            "type": "object"},
        ("POST", "/projects/{project_id}/repository-connections"): {
            "type": "object", "required": ["connection_id"],
            "properties": {"connection_id": {"type": "string"}}},
        ("POST", SCRIPT_LINKS_OPENAPI_PATH): {
            "$ref": "#/components/schemas/ScriptLinkInput"},
        ("PUT", SCRIPT_LINKS_OPENAPI_PATH): {
            "type": "object", "required": ["script_links"],
            "properties": {"script_links": {
                "type": "array",
                "items": {"$ref": "#/components/schemas/ScriptLinkInput"}},
                "change_note": {"type": "string", "maxLength": 512}}},
        ("POST", TEMPLATES_PATH): {
            "type": "object",
            "required": ["name", "target_field", "content", "scope"],
            "properties": {
                "name": {"type": "string", "maxLength": 128},
                "target_field": {"type": "string", "enum": sorted(
                    TEMPLATE_TARGET_FIELDS)},
                "content": {"type": "string"},
                "scope": {"type": "string", "enum": [
                    "global", "project", "personal"]},
                "project_id": {"type": "string"},
                "is_default": {"type": "boolean", "default": False},
            }},
        ("PATCH", "/templates/{template_id}"): {
            "type": "object",
            "properties": {
                "name": {"type": "string", "maxLength": 128},
                "target_field": {"type": "string", "enum": sorted(
                    TEMPLATE_TARGET_FIELDS)},
                "content": {"type": "string"},
                "is_default": {"type": "boolean"},
            }},
        ("POST", "/projects/{project_id}/xml-mapping-profiles"): {
            "type": "object",
            "required": ["name", "target_type", "item_element", "mapping_json"],
            "properties": {
                "name": {"type": "string", "maxLength": 128},
                "target_type": {"type": "string", "enum": [
                    "cases", "requirements", "results"]},
                "item_element": {"type": "string", "maxLength": 512},
                "mapping_json": {"type": "object"},
                "description": {"type": "string"},
            }},
        ("PATCH", "/xml-mapping-profiles/{profile_id}"): {
            "type": "object",
            "properties": {
                "name": {"type": "string", "maxLength": 128},
                "target_type": {"type": "string", "enum": [
                    "cases", "requirements", "results"]},
                "item_element": {"type": "string", "maxLength": 512},
                "mapping_json": {"type": "object"},
                "description": {"type": "string"},
            }},
        ("POST", AUDIT_REASON_POLICIES_PATH): {
            "type": "object", "required": ["action", "event_code", "reason"],
            "properties": {
                "action": {"type": "string", "enum": ["add", "remove"]},
                "event_code": {"type": "string"},
                "reason": {"type": "string", "minLength": 10, "maxLength": 500}}},
        ("POST", "/users/{user_id}/pseudonymise"): {
            "type": "object", "required": ["reason"],
            "properties": {
                "reason": {"type": "string", "minLength": 10, "maxLength": 500}}},
        ("POST", "/projects/{project_id}/xml-imports"): {
            "type": "object", "required": ["content_base64"],
            "properties": {
                "filename": {"type": "string", "maxLength": 255},
                "content_base64": {"type": "string",
                                   "description": "XML document or zip archive bytes encoded as base64"},
                "policy": {"type": "string", "enum": [
                    "skip", "create-new-version", "rename"]},
                "unmatched_policy": {"type": "string", "enum": ["skip", "report"]},
                "mapping_profile_id": {"type": "string", "nullable": True},
            }},
        ("POST", "/xml-imports/{session_id}/confirm"): {
            "type": "object",
            "description": "Optional signing ceremony for result-bearing imports; staged previews that create execution rows require fresh result-recording authentication at confirmation when the project enables that signature option.",
            "properties": {
                "signature_password": {"type": "string", "writeOnly": True},
                "signature_comment": {"type": "string", "maxLength": 2000},
            }},
        ("POST", "/watches"): {
            "type": "object", "required": ["object_type", "object_id"],
            "properties": {
                "object_type": watch_object_type,
                "object_id": {"type": "string"}}},
        ("POST", "/watched-changes/read-all"): {
            "type": "object", "properties": {
                "object_type": watch_object_type,
                "object": {"type": "string"},
                "object_id": {"type": "string"},
                "event_type": {"type": "string", "enum": list(WATCH_EVENT_TYPES)},
                "unread": {"type": "boolean", "default": True}}},
        ("PUT", "/watching/preferences"): {
            "type": "object", "required": ["auto_watch"], "properties": {
                "auto_watch": {"type": "boolean"}}},
        ("PUT", "/watching/settings"): {
            "type": "object", "required": ["retention_days"], "properties": {
                "retention_days": {"type": "integer", "minimum": 1, "maximum": 3650}}},
    }


def _apply_openapi_write_shape(operation, method, path):
    if method not in ("POST", "PATCH", "PUT"):
        return
    if (method, path) == ("POST", "/watched-changes/{entry_id}/read"):
        return  # this mark has no request body
    schema = _openapi_write_schemas().get((method, path), {"type": "object"})
    operation["requestBody"] = {
        "required": path not in {
            "/watched-changes/read-all", "/xml-imports/{session_id}/confirm"},
        "content": {JSON_MEDIA_TYPE: {"schema": schema}},
    }
    operation["responses"]["201"] = {"description": "Created"}
    operation["responses"]["202"] = {"description": "Accepted for background processing"}


def _execution_schema_response(description):
    return {
        "description": description,
        "content": {JSON_MEDIA_TYPE: {
            "schema": {"$ref": EXECUTION_SCHEMA_REF}}},
    }


def _execution_page_response():
    return {
        "description": "Recorded-time ordered execution page",
        "content": {JSON_MEDIA_TYPE: {"schema": {
            "type": "object",
            "properties": {
                "items": {"type": "array", "items": {
                    "$ref": EXECUTION_SCHEMA_REF}},
                "pagination": {"type": "object"},
            }}}},
    }


def _apply_baseline_openapi_success_schemas(operation, method, path):
    baseline_ref = {"$ref": "#/components/schemas/Baseline"}
    if method == "POST" and path == PROJECT_BASELINES_OPENAPI_PATH:
        operation["responses"]["201"] = {
            "description": "Created immutable baseline",
            "content": {JSON_MEDIA_TYPE: {"schema": baseline_ref}},
        }
    if method == "GET" and path == "/baselines/{baseline_id}":
        operation["responses"]["200"] = {
            "description": "Baseline metadata",
            "content": {JSON_MEDIA_TYPE: {"schema": baseline_ref}},
        }
    if method == "GET" and path == PROJECT_BASELINES_OPENAPI_PATH:
        operation["responses"]["200"] = {
            "description": "Paginated baseline metadata",
            "content": {JSON_MEDIA_TYPE: {"schema": {
                "type": "object",
                "properties": {
                    "items": {"type": "array", "items": baseline_ref},
                    "pagination": {"type": "object"},
                }}}},
        }


def _apply_execution_openapi_success_schemas(operation, method, path):
    if method == "POST" and path == "/plans/{plan_id}/executions":
        operation["responses"]["201"] = _execution_schema_response(
            "Created execution")
    if method == "GET" and path == "/executions/{execution_id}":
        operation["responses"]["200"] = _execution_schema_response(
            "Execution detail")
    if method == "GET" and path == "/projects/{project_id}/executions":
        operation["responses"]["200"] = _execution_page_response()


def _audit_schema_ref(schema):
    return {"$ref": schema}


def _audit_openapi_response(description, schema):
    return {
        "description": description,
        "content": {JSON_MEDIA_TYPE: {"schema": schema}},
    }


def _audit_openapi_page_response(description, item_ref):
    return _audit_openapi_response(description, {
        "type": "object",
        "properties": {
            "items": {"type": "array", "items": item_ref},
            "pagination": {"type": "object"},
        }})


def _audit_events_openapi_page_schema(audit_ref):
    return _audit_openapi_page_response(
        "Paginated audit events in reverse sequence order", audit_ref)


def _audit_events_openapi_response():
    return _audit_events_openapi_page_schema(
        _audit_schema_ref(AUDIT_EVENT_SCHEMA_REF))


def _audit_event_detail_openapi_response():
    return _audit_openapi_response(
        "Audit event detail with expanded old/new values",
        _audit_schema_ref(AUDIT_EVENT_SCHEMA_REF))


def _audit_catalogue_openapi_schema():
    return _audit_openapi_response("Fixed audit and operational event catalogue", {
        "type": "object",
        "properties": {
            "items": {"type": "array", "items": {
                "$ref": "#/components/schemas/AuditCatalogueEntry"}},
            "total": {"type": "integer"},
        }})


def _audit_reason_policies_openapi_schema():
    return _audit_openapi_response(
        "Fixed and administrator-added mandatory-reason policies", {
            "type": "object",
            "properties": {
                "mandatory_baseline": {"type": "array", "items": {"type": "string"}},
                "administrator_added": {"type": "array", "items": {"type": "string"}},
            }})


def _audit_integrity_status_openapi_response():
    return _audit_openapi_response(
        "Audit-chain integrity status",
        _audit_schema_ref(AUDIT_INTEGRITY_STATUS_SCHEMA_REF))


def _audit_seals_page_openapi_response():
    return _audit_openapi_page_response(
        "Paginated immutable audit seals",
        _audit_schema_ref(AUDIT_SEAL_SCHEMA_REF))


def _audit_seal_created_openapi_response():
    return _audit_openapi_response(
        "On-demand audit seal written",
        _audit_schema_ref(AUDIT_SEAL_SCHEMA_REF))


def _audit_verifications_page_openapi_response():
    return _audit_openapi_page_response(
        "Paginated completed audit verification reports",
        _audit_schema_ref(AUDIT_INTEGRITY_RUN_SCHEMA_REF))


def _audit_verification_started_openapi_response():
    return _audit_openapi_response(
        "Background audit verification started or already running", {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "status": {"type": "string", "enum": ["running"]},
                "started": {"type": "boolean"},
            }})


def _audit_verification_detail_openapi_response():
    return _audit_openapi_response(
        "Running or completed audit verification report",
        _audit_schema_ref(AUDIT_INTEGRITY_RUN_SCHEMA_REF))


def _audit_integrity_config_openapi_response():
    return _audit_openapi_response(
        "Audit external anchoring configuration saved",
        _audit_schema_ref(AUDIT_INTEGRITY_STATUS_SCHEMA_REF))


def _time_status_openapi_response():
    return _audit_openapi_response(
        "Server-clock drift monitoring status",
        {"$ref": "#/components/schemas/TimeDriftStatus"})


def _time_checks_page_openapi_response():
    return _audit_openapi_page_response(
        "Paginated server-clock drift checks",
        {"$ref": TIME_DRIFT_CHECK_SCHEMA_REF})


def _time_check_created_openapi_response():
    return _audit_openapi_response(
        "On-demand server-clock drift check recorded",
        {"$ref": TIME_DRIFT_CHECK_SCHEMA_REF})


def _alarms_page_openapi_response():
    return _audit_openapi_page_response(
        "Paginated installation alarm state",
        {"$ref": SYSTEM_ALARM_SCHEMA_REF})


def _alarm_openapi_response(description="Installation alarm state"):
    return _audit_openapi_response(
        description, {"$ref": SYSTEM_ALARM_SCHEMA_REF})


def _alarm_settings_openapi_response():
    return _audit_openapi_response(
        "Alarm acknowledgement and detection settings",
        {"$ref": ALARM_SETTINGS_SCHEMA_REF})


def _alarm_evaluation_openapi_response():
    return _audit_openapi_response(
        "Evidence-backed alarm evaluation summary", {
            "type": "object",
            "properties": {
                "active": {"type": "integer"},
                "open": {"type": "integer"},
            },
            "additionalProperties": {"type": "integer"},
        })


def _audit_pseudonymise_openapi_response():
    return _audit_openapi_response(
        "Audit identity snapshots pseudonymised and user deactivated", {
            "type": "object",
            "properties": {
                "user_id": {"type": "integer"},
                "pseudonymised": {"type": "boolean"},
                "deactivated": {"type": "boolean"},
                "identity_snapshots_updated": {"type": "integer"},
            }})


def _operational_events_openapi_response():
    return _audit_openapi_page_response(
        "Paginated enriched operational-log events",
        {"$ref": OPERATIONAL_EVENT_SCHEMA_REF})


def _operational_retention_openapi_response():
    return _audit_openapi_response(
        "Operational-log retention, legal-hold and archive status",
        {"$ref": OPERATIONAL_RETENTION_SCHEMA_REF})


def _operational_integrity_openapi_response():
    return _audit_openapi_response(
        "Operational-log integrity status, latest seals and anchoring",
        {"$ref": OPERATIONAL_INTEGRITY_SCHEMA_REF})


def _operational_seals_page_openapi_response():
    return _audit_openapi_page_response(
        "Paginated immutable operational-log seals",
        {"$ref": OPERATIONAL_SEAL_SCHEMA_REF})


def _operational_seals_created_openapi_response():
    return _audit_openapi_response(
        "On-demand operational-log category seals written", {
            "type": "object",
            "properties": {
                "items": {"type": "array",
                          "items": {"$ref": OPERATIONAL_SEAL_SCHEMA_REF}},
            }})


def _operational_verifications_page_openapi_response():
    return _audit_openapi_page_response(
        "Paginated completed operational-log verification reports",
        {"$ref": OPERATIONAL_INTEGRITY_RUN_SCHEMA_REF})


def _operational_verification_started_openapi_response():
    return _audit_openapi_response(
        "Background operational-log verification started or already running", {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "status": {"type": "string", "enum": ["running"]},
                "started": {"type": "boolean"},
            }})


def _operational_verification_detail_openapi_response():
    return _audit_openapi_response(
        "Running or completed operational-log verification report",
        {"$ref": OPERATIONAL_INTEGRITY_RUN_SCHEMA_REF})


def _operational_archives_openapi_response():
    return _audit_openapi_page_response(
        "Paginated operational-log archive batches",
        {"$ref": OPERATIONAL_ARCHIVE_SCHEMA_REF})


def _operational_output_openapi_response():
    return _audit_openapi_response(
        "Structured-output store-and-forward delivery status", {
            "type": "object",
            "properties": {
                "buffered": {"type": "integer"},
                "forwarded": {"type": "integer"},
                "written": {"type": "integer"},
                "dropped": {"type": "integer"},
                "last_success_at": {"type": "string", "format": "date-time", "nullable": True},
                "last_error": {"type": "string"},
                "persistent_last_error": {"type": "string"},
            }})


def _operational_legal_hold_openapi_response():
    return _audit_openapi_response("Operational-log legal-hold state", {
        "type": "object",
        "properties": {
            "enabled": {"type": "boolean"},
            "updated_at": {"type": "string", "format": "date-time"},
            "updated_by_key": {"type": "string"},
            "reason": {"type": "string"},
        }})


def _operational_retention_run_openapi_response():
    return _audit_openapi_response("Bounded retention-pass summary", {
        "type": "object",
        "properties": {
            "trigger": {"type": "string"},
            "legal_hold": {"type": "boolean"},
            "archived_rows": {"type": "integer"},
            "removed_rows": {"type": "integer"},
            "batches": {"type": "integer"},
            "errors": {"type": "array", "items": {"type": "string"}},
        }})


def _operational_openapi_response_builders():
    return {
        ("GET", OPERATIONAL_LOG_EVENTS_PATH):
            ("200", _operational_events_openapi_response),
        ("GET", "/operational-log/exports/{job_id}"):
            ("200", _operational_export_job_openapi_response),
        ("GET", "/operational-log/integrity"):
            ("200", _operational_integrity_openapi_response),
        ("GET", "/operational-log/integrity/seals"):
            ("200", _operational_seals_page_openapi_response),
        ("POST", "/operational-log/integrity/seals"):
            ("201", _operational_seals_created_openapi_response),
        ("GET", "/operational-log/integrity/verifications"):
            ("200", _operational_verifications_page_openapi_response),
        ("POST", "/operational-log/integrity/verifications"):
            ("202", _operational_verification_started_openapi_response),
        ("GET", "/operational-log/integrity/verifications/{run_id}"):
            ("200", _operational_verification_detail_openapi_response),
        ("GET", OPERATIONAL_LOG_RETENTION_PATH):
            ("200", _operational_retention_openapi_response),
        ("POST", OPERATIONAL_LOG_RETENTION_PATH):
            ("200", _operational_retention_openapi_response),
        ("PUT", OPERATIONAL_LOG_RETENTION_PATH):
            ("200", _operational_retention_openapi_response),
        ("POST", OPERATIONAL_LOG_RETENTION_REVIEW_PATH):
            ("200", _operational_retention_openapi_response),
        ("POST", OPERATIONAL_LOG_RETENTION_RUN_PATH):
            ("200", _operational_retention_run_openapi_response),
        ("GET", OPERATIONAL_LOG_LEGAL_HOLD_PATH):
            ("200", _operational_legal_hold_openapi_response),
        ("POST", OPERATIONAL_LOG_LEGAL_HOLD_PATH):
            ("200", _operational_legal_hold_openapi_response),
        ("PUT", OPERATIONAL_LOG_LEGAL_HOLD_PATH):
            ("200", _operational_legal_hold_openapi_response),
        ("GET", OPERATIONAL_LOG_ARCHIVES_PATH):
            ("200", _operational_archives_openapi_response),
        ("GET", "/operational-log/external-output"):
            ("200", _operational_output_openapi_response),
    }


def _audit_review_openapi_response():
    return _audit_openapi_response(
        "Audit review with completion and signature state",
        {"$ref": AUDIT_REVIEW_SCHEMA_REF})


def _audit_reviews_page_openapi_response():
    return _audit_openapi_page_response(
        "Paginated audit reviews", {"$ref": AUDIT_REVIEW_SCHEMA_REF})


def _audit_exception_openapi_response():
    return _audit_openapi_response(
        "Audit exception with resolution and signature state",
        {"$ref": AUDIT_EXCEPTION_SCHEMA_REF})


def _audit_exceptions_page_openapi_response():
    return _audit_openapi_page_response(
        "Paginated audit exceptions", {"$ref": AUDIT_EXCEPTION_SCHEMA_REF})


def _audit_review_settings_openapi_response():
    return _audit_openapi_response("Audit-review settings", {
        "type": "object",
        "properties": {
            "procedure_reference": {"type": "string"},
            "alarm_age_days": {"type": "number"},
            "critical_filters": {"type": "array", "items": {"type": "string"}},
        }})


def _audit_coverage_openapi_response():
    return _audit_openapi_response("Audit review coverage summary", {
        "type": "object",
        "properties": {
            "oldest_unreviewed_at": {"type": "string", "format": "date-time"},
            "oldest_unreviewed_age_days": {"type": "number"},
            "alarm_age_days": {"type": "number"},
            "alarm_exceeded": {"type": "boolean"},
            "unreviewed_total": {"type": "integer"},
            "periods": {"type": "array", "items": {"type": "object"}},
        }})


def _audit_record_history_openapi_response():
    return _audit_openapi_response(
        "Paginated object-and-child audit history with target metadata", {
            "type": "object",
            "properties": {
                "items": {"type": "array", "items": {"$ref": AUDIT_EVENT_SCHEMA_REF}},
                "pagination": {"type": "object"},
                "record": {"type": "object"},
            }})


def _audit_export_job_openapi_response():
    return _audit_openapi_response("Audit export job state", {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "status": {"type": "string", "enum": ["queued", "running", "done", "failed"]},
            "row_count": {"type": "integer"},
            "format": {"type": "string", "enum": ["csv", "json", "pdf"]},
            "error": {"type": "string"},
            "created_at": {"type": "string", "format": "date-time"},
            "expires_at": {"type": "string", "format": "date-time"},
        }})


def _operational_export_job_openapi_response():
    return _audit_openapi_response("Operational-log export job state", {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "status": {"type": "string", "enum": ["queued", "running", "done", "failed"]},
            "row_count": {"type": "integer"},
            "format": {"type": "string", "enum": ["csv", "jsonl"]},
            "error": {"type": "string"},
            "created_at": {"type": "string", "format": "date-time"},
            "expires_at": {"type": "string", "format": "date-time"},
        }})


def _validation_system_info_openapi_response():
    return _audit_openapi_response("Validation system information", {
        "type": "object",
        "properties": {
            "product_version": {"type": "string"},
            "build": {"type": "string"},
            "database": {"type": "object"},
            "runtime": {"type": "object"},
            "modules": {"type": "array", "items": {"type": "object"}},
            "configuration_baseline_hash": {"type": "string"},
        }})


def _validation_openapi_response(description, ref):
    return _audit_openapi_response(description, {"$ref": ref})


def _validation_openapi_page_response(description, ref):
    return _audit_openapi_page_response(description, {"$ref": ref})


def _validation_response_builders():
    check = VALIDATION_INSTALLATION_CHECK_SCHEMA_REF
    baseline = VALIDATION_CONFIGURATION_BASELINE_SCHEMA_REF
    comparison = VALIDATION_CONFIGURATION_COMPARISON_SCHEMA_REF
    periodic = VALIDATION_PERIODIC_REPORT_SCHEMA_REF
    restore = VALIDATION_RESTORE_REPORT_SCHEMA_REF
    return {
        ("GET", "/validation/system-info"):
            ("200", _validation_system_info_openapi_response),
        ("POST", "/validation/installation/verify"):
            ("201", lambda: _validation_openapi_response(
                "Installation verification result", check)),
        ("GET", "/validation/installation/checks"):
            ("200", lambda: _validation_openapi_page_response(
                "Paginated installation verification results", check)),
        ("GET", "/validation/installation/checks/{check_id}"):
            ("200", lambda: _validation_openapi_response(
                "Installation verification detail", check)),
        ("POST", VALIDATION_CONFIGURATION_BASELINES_PATH):
            ("201", lambda: _validation_openapi_response(
                "Exported configuration baseline metadata", baseline)),
        ("GET", VALIDATION_CONFIGURATION_BASELINES_PATH):
            ("200", lambda: _validation_openapi_page_response(
                "Paginated configuration baselines", baseline)),
        ("GET", VALIDATION_CONFIGURATION_BASELINES_PATH + "/{baseline_id}"):
            ("200", lambda: _validation_openapi_response(
                "Configuration baseline metadata and optionally canonical content", baseline)),
        ("POST", VALIDATION_CONFIGURATION_BASELINES_PATH + "/{baseline_id}/compare"):
            ("201", lambda: _validation_openapi_response(
                "Configuration comparison with every difference", comparison)),
        ("POST", VALIDATION_CONFIGURATION_BASELINES_PATH + "/compare"):
            ("201", lambda: _validation_openapi_response(
                "Configuration comparison for an inline exported baseline", comparison)),
        ("GET", "/validation/configuration-comparisons"):
            ("200", lambda: _validation_openapi_page_response(
                "Paginated configuration comparisons", comparison)),
        ("GET", "/validation/configuration-comparisons/{comparison_id}"):
            ("200", lambda: _validation_openapi_response(
                "Configuration comparison detail", comparison)),
        ("POST", VALIDATION_PERIODIC_REPORTS_PATH):
            ("201", lambda: _validation_openapi_response(
                "Generated periodic validation review report", periodic)),
        ("GET", VALIDATION_PERIODIC_REPORTS_PATH):
            ("200", lambda: _validation_openapi_page_response(
                "Paginated periodic validation review reports", periodic)),
        ("GET", VALIDATION_PERIODIC_REPORTS_PATH + "/{report_id}"):
            ("200", lambda: _validation_openapi_response(
                "Periodic validation review report detail", periodic)),
        ("POST", VALIDATION_PERIODIC_REPORTS_PATH + "/{report_id}/sign"):
            ("201", lambda: _validation_openapi_response(
                "Periodic validation review signature",
                ELECTRONIC_SIGNATURE_SCHEMA_REF)),
        ("GET", "/validation/restore-reports"):
            ("200", lambda: _validation_openapi_page_response(
                "Paginated restore evidence reports", restore)),
        ("GET", "/validation/restore-reports/{report_id}"):
            ("200", lambda: _validation_openapi_response(
                "Restore evidence report detail", restore)),
        ("GET", "/validation/pack"):
            ("200", lambda: _audit_openapi_response(
                "Validation-pack document index", {"type": "object"})),
    }


def _audit_openapi_response_builders():
    return {
        ("GET", "/audit/events"):
            ("200", _audit_events_openapi_response),
        ("GET", "/audit/events/{event_id}"):
            ("200", _audit_event_detail_openapi_response),
        ("GET", AUDIT_REVIEWS_PATH):
            ("200", _audit_reviews_page_openapi_response),
        ("POST", AUDIT_REVIEWS_PATH):
            ("201", _audit_review_openapi_response),
        ("GET", "/audit/reviews/{review_id}"):
            ("200", _audit_review_openapi_response),
        ("POST", "/audit/reviews/{review_id}/complete"):
            ("200", _audit_review_openapi_response),
        ("GET", "/audit/reviews/{review_id}/entries"):
            ("200", _audit_events_openapi_response),
        ("POST", "/audit/reviews/{review_id}/exceptions"):
            ("201", _audit_exception_openapi_response),
        ("GET", "/audit/exceptions"):
            ("200", _audit_exceptions_page_openapi_response),
        ("POST", "/audit/exceptions/{exception_id}/resolve"):
            ("200", _audit_exception_openapi_response),
        ("GET", AUDIT_REVIEW_SETTINGS_PATH):
            ("200", _audit_review_settings_openapi_response),
        ("PUT", AUDIT_REVIEW_SETTINGS_PATH):
            ("200", _audit_review_settings_openapi_response),
        ("GET", "/audit/coverage"):
            ("200", _audit_coverage_openapi_response),
        ("GET", "/projects/{project_id}/records/{object_type}/{object_id}/audit-history"):
            ("200", _audit_record_history_openapi_response),
        ("GET", "/audit/exports/{job_id}"):
            ("200", _audit_export_job_openapi_response),
        ("GET", "/audit/catalogue"):
            ("200", _audit_catalogue_openapi_schema),
        ("GET", AUDIT_REASON_POLICIES_PATH):
            ("200", _audit_reason_policies_openapi_schema),
        ("POST", AUDIT_REASON_POLICIES_PATH):
            ("200", _audit_reason_policies_openapi_schema),
        ("GET", "/audit/integrity"):
            ("200", _audit_integrity_status_openapi_response),
        ("GET", "/audit/integrity/seals"):
            ("200", _audit_seals_page_openapi_response),
        ("POST", "/audit/integrity/seals"):
            ("201", _audit_seal_created_openapi_response),
        ("GET", "/audit/integrity/verifications"):
            ("200", _audit_verifications_page_openapi_response),
        ("POST", "/audit/integrity/verifications"):
            ("202", _audit_verification_started_openapi_response),
        ("GET", "/audit/integrity/verifications/{run_id}"):
            ("200", _audit_verification_detail_openapi_response),
        ("POST", "/audit/integrity/config"):
            ("200", _audit_integrity_config_openapi_response),
        ("GET", "/time/status"):
            ("200", _time_status_openapi_response),
        ("GET", "/time/checks"):
            ("200", _time_checks_page_openapi_response),
        ("POST", "/time/config"):
            ("200", _time_status_openapi_response),
        ("POST", "/time/checks"):
            ("201", _time_check_created_openapi_response),
        ("GET", "/alarms"):
            ("200", _alarms_page_openapi_response),
        ("POST", "/alarms/{alarm_id}/acknowledge"):
            ("200", _alarm_openapi_response),
        ("GET", ALARM_SETTINGS_PATH):
            ("200", _alarm_settings_openapi_response),
        ("POST", ALARM_SETTINGS_PATH):
            ("200", _alarm_settings_openapi_response),
        ("PUT", ALARM_SETTINGS_PATH):
            ("200", _alarm_settings_openapi_response),
        ("POST", "/alarms/evaluate"):
            ("200", _alarm_evaluation_openapi_response),
        ("POST", "/users/{user_id}/pseudonymise"):
            ("200", _audit_pseudonymise_openapi_response),
    }


def _apply_audit_openapi_success_schemas(operation, method, path):
    selected = _audit_openapi_response_builders().get((method, path))
    if selected is None:
        selected = _validation_response_builders().get((method, path))
    if selected is None:
        selected = _operational_openapi_response_builders().get((method, path))
    if selected is None:
        return
    status, build_response = selected
    operation["responses"][status] = build_response()


def _apply_openapi_success_schemas(operation, method, path):
    _apply_baseline_openapi_success_schemas(operation, method, path)
    _apply_execution_openapi_success_schemas(operation, method, path)
    _apply_audit_openapi_success_schemas(operation, method, path)


def _is_version_compare_operation(method, path):
    return method == "GET" and path.endswith("/versions/compare")


def _version_compare_parameters():
    return [
        {"name": "from", "in": "query", "required": False,
         "description": "Left/base version number",
         "schema": {"type": "integer", "minimum": 1}},
        {"name": "to", "in": "query", "required": False,
         "description": "Right/target version number",
         "schema": {"type": "integer", "minimum": 1}},
    ]


def _pagination_parameters():
    return [
        {"name": "page", "in": "query",
         "schema": {"type": "integer", "default": 1}},
        {"name": "per_page", "in": "query",
         "schema": {"type": "integer", "default": 50, "maximum": 100}},
    ]


def _openapi_paginated_path(path):
    return any(part in path for part in
               ("projects", "suites", "cases", "requirements", "plans",
                "builds", "executions", "copy-runs", "watches",
                "watched-changes"))


def _extend_query_parameters(operation, parameters):
    operation.setdefault("parameters", []).extend(parameters)


def _apply_baseline_openapi_parameters(operation, method, path):
    if method == "GET" and path == "/projects/{project_id}/baseline-comparisons":
        _extend_query_parameters(operation, [
            {"name": "kind", "in": "query", "required": False,
             "schema": {"type": "string", "enum": ["plan", "specification"],
                        "default": "specification"}},
            {"name": "left", "in": "query", "required": True,
             "description": "Baseline id or current",
             "schema": {"type": "string"}},
            {"name": "right", "in": "query", "required": True,
             "description": "Baseline id or current",
             "schema": {"type": "string"}},
            {"name": "plan_id", "in": "query", "required": False,
             "description": "Visible plan for a plan comparison involving current state",
             "schema": {"type": "string"}},
        ])
    if method == "DELETE" and path == "/baselines/{baseline_id}":
        _extend_query_parameters(operation, [{
            "name": "reason", "in": "query", "required": True,
            "description": "Mandatory audited deletion reason",
            "schema": {"type": "string", "minLength": 1}}])


def _apply_xml_export_openapi_parameters(operation, method, path):
    if method == "GET" and path == "/projects/{project_id}/xml-export":
        _extend_query_parameters(operation, [
            {"name": "kind", "in": "query", "required": False,
             "schema": {"type": "string", "enum": [
                 "project", "specification", "requirements", "plans", "results"]}},
            {"name": "attachments", "in": "query", "required": False,
             "schema": {"type": "string", "enum": ["embedded", "archive", "none"]}},
        ])


def _apply_case_openapi_parameters(operation, method, path):
    if method == "GET" and path == "/projects/{project_id}/cases":
        _extend_query_parameters(operation, [{
            "name": "relation_type", "in": "query", "required": False,
            "description": "Include cases at either endpoint of this relation type",
            "schema": {"type": "string", "enum": [
                "related_to", "depends_on", "blocks", "duplicate_of"]},
        }])


def _apply_template_openapi_parameters(operation, method, path):
    if method == "GET" and path == TEMPLATES_PATH:
        _extend_query_parameters(operation, [
            {"name": "scope", "in": "query", "required": False,
             "schema": {"type": "string", "enum": [
                 "global", "project", "personal"]}},
            {"name": "target_field", "in": "query", "required": False,
             "schema": {"type": "string", "enum": sorted(
                 TEMPLATE_TARGET_FIELDS)}},
            {"name": "project_id", "in": "query", "required": False,
             "schema": {"type": "string"}},
        ])
    if method == "GET" and path == "/templates/{template_id}/resolve":
        _extend_query_parameters(operation, [
            {"name": "project_id", "in": "query", "required": True,
             "schema": {"type": "string"}},
            {"name": "identifier", "in": "query", "required": False,
             "schema": {"type": "string"}},
        ])


def _apply_watch_openapi_parameters(operation, method, path):
    if method == "GET" and path == "/watches":
        _extend_query_parameters(operation, [{
            "name": "object_type", "in": "query", "required": False,
            "schema": {"type": "string", "enum": list(WATCH_OBJECT_TYPES)}}])
    if method == "GET" and path == "/watched-changes":
        _extend_query_parameters(operation, [
            {"name": "object_type", "in": "query", "required": False,
             "schema": {"type": "string", "enum": list(WATCH_OBJECT_TYPES)}},
            {"name": "object", "in": "query", "required": False,
             "schema": {"type": "string"}},
            {"name": "object_id", "in": "query", "required": False,
             "schema": {"type": "string"}},
            {"name": "event_type", "in": "query", "required": False,
             "schema": {"type": "string", "enum": list(WATCH_EVENT_TYPES)}},
            {"name": "unread", "in": "query", "required": False,
             "schema": {"type": "boolean"}},
        ])


def _apply_audit_events_openapi_parameters(operation, method, path):
    if method != "GET" or path != "/audit/events":
        return
    query_schema = {"type": "string"}
    _extend_query_parameters(operation, [
        {"name": key, "in": "query", "required": False, "schema": dict(query_schema)}
        for key in ("q", "event_code", "project_id", "outcome", "source",
                    "request_id", "object_type", "object_id", "actor")
    ] + [
        {"name": "from", "in": "query", "required": False,
         "schema": {"type": "string", "format": "date"}},
        {"name": "to", "in": "query", "required": False,
         "schema": {"type": "string", "format": "date"}},
    ])
    _extend_query_parameters(operation, _pagination_parameters())


def _apply_operational_log_openapi_parameters(operation, method, path):
    if method != "GET" or path != OPERATIONAL_LOG_EVENTS_PATH:
        return
    query_schema = {"type": "string"}
    _extend_query_parameters(operation, [
        {"name": key, "in": "query", "required": False, "schema": dict(query_schema)}
        for key in ("q", "severity", "component", "category", "project_id",
                    "execution_id", "worker_id", "correlation_id", "request_id",
                    "event_code", "outcome")
    ] + [
        {"name": "from", "in": "query", "required": False,
         "schema": {"type": "string", "format": "date"}},
        {"name": "to", "in": "query", "required": False,
         "schema": {"type": "string", "format": "date"}},
    ])


def _apply_generic_pagination_openapi_parameter(operation, method, path):
    paginated = (_openapi_paginated_path(path) or path == TEMPLATES_PATH or
                 path in {OPERATIONAL_LOG_EVENTS_PATH, OPERATIONAL_LOG_ARCHIVES_PATH})
    non_paginated = {
        "/cases/{case_id}/relations",
        "/projects/{project_id}/baseline-comparisons",
        "/projects/{project_id}/repository-connections",
        "/projects/{project_id}/xml-export",
        SCRIPT_LINKS_OPENAPI_PATH,
    }
    if method == "GET" and paginated and path not in non_paginated:
        _extend_query_parameters(operation, _pagination_parameters())


def _apply_openapi_parameter_shape(operation, method, path, path_params):
    if path_params:
        operation["parameters"] = list(path_params)
    version_compare = _is_version_compare_operation(method, path)
    if version_compare:
        _extend_query_parameters(operation, _version_compare_parameters())
        return
    _apply_baseline_openapi_parameters(operation, method, path)
    _apply_xml_export_openapi_parameters(operation, method, path)
    _apply_case_openapi_parameters(operation, method, path)
    _apply_template_openapi_parameters(operation, method, path)
    _apply_watch_openapi_parameters(operation, method, path)
    _apply_audit_events_openapi_parameters(operation, method, path)
    _apply_operational_log_openapi_parameters(operation, method, path)
    _apply_generic_pagination_openapi_parameter(operation, method, path)


def _openapi_operation(rule, method, path, path_params):
    operation = _base_openapi_operation(rule)
    _apply_openapi_write_shape(operation, method, path)
    _apply_openapi_success_schemas(operation, method, path)
    _apply_openapi_parameter_shape(operation, method, path, path_params)
    return operation



@tm_api_bp.get("/openapi.json")
@tm_api_required
def api_openapi():
    response = jsonify(openapi_document())
    if request.args.get("download") in ("1", "true", "yes"):
        response.headers["Content-Disposition"] = \
            'attachment; filename="tm-openapi.json"'
    return response
