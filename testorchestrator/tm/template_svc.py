"""Shared text-template rules for browser, REST and copy execution."""

from __future__ import annotations

from datetime import date

from ..extensions import db
from ..modules import effective_tm_access
from .models import TMProject, utcnow
from .permissions import can, can_view_project
from .rich_text import sanitize_markdown_source
from .template_models import (TEMPLATE_SCOPES, TEMPLATE_TARGET_FIELDS,
                              TMTextTemplate)

PLACEHOLDER_HELP = ("{project_code}, {today}, {current_user} and "
                    "{identifier}")
TEMPLATE_NOT_FOUND_MESSAGE = "text template not found"
TEMPLATE_COPY_DEFAULT_CONFLICT_NOTE = (
    "project template copied without default; "
    "the target project already has a default")


class TemplateError(Exception):
    """User-correctable template failure with an HTTP-style status."""

    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def validate_target_field(value: str) -> str:
    field = (value or "").strip()
    if field not in TEMPLATE_TARGET_FIELDS:
        raise TemplateError(
            400, "target field must be one of: "
            + ", ".join(sorted(TEMPLATE_TARGET_FIELDS)))
    return field


def validate_scope(value: str) -> str:
    scope = (value or "").strip()
    if scope not in TEMPLATE_SCOPES:
        raise TemplateError(400, "scope must be global, project or personal")
    return scope


def scope_owner_key(scope: str, project=None, user=None) -> str:
    if scope == "global":
        return "global"
    if scope == "project":
        return f"project:{project.id}"
    return f"user:{user.id}"


def _require_manage_scope(user, scope: str, project=None) -> None:
    if scope == "global":
        if not getattr(user, "is_admin", False):
            raise TemplateError(403, "administrator permission required")
        return
    if scope == "project":
        if project is None:
            raise TemplateError(400, "project scope requires a project")
        if project.is_readonly:
            raise TemplateError(409, "closed and archived projects are read-only")
        if not can(user, project, "templates.project"):
            raise TemplateError(
                403, "the user does not have the required project template permission")
        return
    if not effective_tm_access(user):
        raise TemplateError(403, "Arktos Drumlin access is required")


def can_manage_template(user, row: TMTextTemplate) -> bool:
    """Fixed-matrix write check for one existing template."""
    if row is None:
        return False
    if row.scope == "global":
        return bool(getattr(user, "is_admin", False))
    if row.scope == "personal":
        return row.user_id == getattr(user, "id", None) and \
            effective_tm_access(user)
    project = row.project or db.session.get(TMProject, row.project_id or "")
    return project is not None and not project.is_readonly and \
        can(user, project, "templates.project")


def can_use_template(user, row: TMTextTemplate, project=None) -> bool:
    """Read/insert visibility: global and own personal templates plus
    project templates of projects the user may currently see."""
    if row is None or not effective_tm_access(user):
        return False
    if row.scope == "global":
        return True
    if row.scope == "personal":
        return row.user_id == getattr(user, "id", None)
    template_project = row.project or db.session.get(
        TMProject, row.project_id or "")
    if template_project is None or not can_view_project(user, template_project):
        return False
    return project is None or template_project.id == project.id


def template_or_error(template_id) -> TMTextTemplate:
    row = db.session.get(TMTextTemplate, template_id or "")
    if row is None:
        raise TemplateError(404, TEMPLATE_NOT_FOUND_MESSAGE)
    return row


def _validate_name_target(name, target_field):
    name = (name or "").strip()
    if not name:
        raise TemplateError(400, "name is required")
    if len(name) > 128:
        raise TemplateError(400, "name must be at most 128 characters")
    return name, validate_target_field(target_field)


def _duplicate(scope_key, target_field, name, exclude_id=None):
    query = TMTextTemplate.query.filter_by(
        scope_owner_key=scope_key, target_field=target_field, name=name)
    if exclude_id:
        query = query.filter(TMTextTemplate.id != exclude_id)
    return query.first() is not None


def _unset_other_defaults(row: TMTextTemplate) -> None:
    TMTextTemplate.query.filter(
        TMTextTemplate.scope_owner_key == row.scope_owner_key,
        TMTextTemplate.target_field == row.target_field,
        TMTextTemplate.id != row.id,
        TMTextTemplate.is_default.is_(True),
    ).update({"is_default": False}, synchronize_session=False)


def create_template(user, scope, project, name, target_field, content,
                    is_default=False) -> TMTextTemplate:
    """Create one template after fixed-matrix and uniqueness validation.

    The row is flushed but not committed; browser/API callers own the
    transaction and audit entry.
    """
    scope = validate_scope(scope)
    _require_manage_scope(user, scope, project)
    name, target_field = _validate_name_target(name, target_field)
    owner_key = scope_owner_key(scope, project, user)
    if _duplicate(owner_key, target_field, name):
        raise TemplateError(
            409, "a template with this name already exists for this target field and scope")
    row = TMTextTemplate(
        name=name, target_field=target_field,
        content=sanitize_markdown_source(content or ""), scope=scope,
        project_id=project.id if scope == "project" else None,
        user_id=user.id if scope == "personal" else None,
        scope_owner_key=owner_key, is_default=False,
        created_by=user.username, updated_by=user.username)
    db.session.add(row)
    db.session.flush()
    if is_default:
        _unset_other_defaults(row)
        row.is_default = True
    return row


def update_template(user, row: TMTextTemplate, values: dict) -> TMTextTemplate:
    """Update mutable template fields. Scope and ownership are immutable;
    already-inserted text is independent by design (TPL-06)."""
    if not can_manage_template(user, row):
        raise TemplateError(403, "the user cannot manage this template")
    if "scope" in values and values["scope"] != row.scope:
        raise TemplateError(400, "template scope cannot be changed")
    name = values.get("name", row.name)
    target = values.get("target_field", row.target_field)
    name, target = _validate_name_target(name, target)
    if _duplicate(row.scope_owner_key, target, name, exclude_id=row.id):
        raise TemplateError(
            409, "a template with this name already exists for this target field and scope")
    row.name = name
    row.target_field = target
    if "content" in values:
        row.content = values.get("content") or ""
    wanted_default = bool(values.get("is_default", row.is_default))
    if wanted_default:
        _unset_other_defaults(row)
    row.is_default = wanted_default
    row.updated_by = user.username
    row.updated_at = utcnow()
    return row


def visible_templates_for_project(user, project, target_field=None):
    """All templates insertable in one project context.

    Personal-over-project-over-global ordering is intentional: the most
    specific choices appear first while all remain manually insertable.
    """
    target_field = validate_target_field(target_field) if target_field else None
    rows = []
    queries = [
        TMTextTemplate.query.filter_by(
            scope="personal", user_id=user.id),
        TMTextTemplate.query.filter_by(
            scope="project", project_id=project.id),
        TMTextTemplate.query.filter_by(scope="global"),
    ]
    for query in queries:
        if target_field:
            query = query.filter_by(target_field=target_field)
        rows.extend(query.all())
    scope_order = {"personal": 0, "project": 1, "global": 2}
    rows.sort(key=lambda row: (
        not row.is_default, scope_order.get(row.scope, 9),
        row.name.lower(), row.id))
    return rows


def applicable_default(user, project, target_field):
    """Resolve the single effective default for a field (TPL-02)."""
    target_field = validate_target_field(target_field)
    personal = TMTextTemplate.query.filter_by(
        scope="personal", user_id=user.id, target_field=target_field,
        is_default=True).first()
    if personal is not None:
        return personal
    project_row = TMTextTemplate.query.filter_by(
        scope="project", project_id=project.id, target_field=target_field,
        is_default=True).first()
    if project_row is not None:
        return project_row
    return TMTextTemplate.query.filter_by(
        scope="global", target_field=target_field, is_default=True).first()


def resolve_placeholders(text: str, project, user, identifier: str = "") -> str:
    """Resolve TPL-04's documented brace placeholders on insertion.

    Unknown placeholders are deliberately left byte-for-byte unchanged.
    ``identifier`` resolves only when the edited object already has one.
    """
    replacements = {
        "{project_code}": project.code if project is not None else "",
        "{today}": date.today().isoformat(),
        "{current_user}": getattr(user, "username", ""),
    }
    if identifier:
        replacements["{identifier}"] = identifier
    resolved = text or ""
    for token, value in replacements.items():
        if value:
            resolved = resolved.replace(token, value)
    return sanitize_markdown_source(resolved)


def default_content(user, project, target_field, identifier: str = "") -> str:
    row = applicable_default(user, project, target_field)
    if row is None:
        return ""
    return resolve_placeholders(row.content, project, user, identifier)


def default_contents(user, project, target_fields, identifier: str = "") -> dict:
    """Resolve several field defaults in one call for server-rendered forms."""
    return {field: default_content(user, project, field, identifier)
            for field in target_fields}


def copy_project_template(row: TMTextTemplate, target_project, username: str):
    """Create or reuse one project-scope template in a copy target.

    Reuse is keyed by the template-management uniqueness rule (target field
    plus name inside the target project's scope). Existing rows are never
    overwritten; the copy report records the reuse decision explicitly.
    """
    existing = TMTextTemplate.query.filter_by(
        scope="project", project_id=target_project.id,
        target_field=row.target_field, name=row.name).first()
    if existing is not None:
        return existing, "reused", "template already exists in target project"
    clone = TMTextTemplate(
        name=row.name, target_field=row.target_field, content=row.content,
        scope="project", project_id=target_project.id, user_id=None,
        scope_owner_key=f"project:{target_project.id}", is_default=False,
        created_by=username, updated_by=username)
    db.session.add(clone)
    db.session.flush()
    note = "project template copied"
    if row.is_default:
        existing_default = TMTextTemplate.query.filter_by(
            scope="project", project_id=target_project.id,
            target_field=row.target_field, is_default=True).first()
        if existing_default is None:
            _unset_other_defaults(clone)
            clone.is_default = True
        else:
            note = TEMPLATE_COPY_DEFAULT_CONFLICT_NOTE
    return clone, "copied", note


def template_json(row: TMTextTemplate) -> dict:
    def iso(value):
        return value.isoformat() if value is not None else None
    return {
        "id": row.id,
        "name": row.name,
        "target_field": row.target_field,
        "target_label": row.target_label,
        "content": row.content,
        "scope": row.scope,
        "project_id": row.project_id,
        "user_id": row.user_id,
        "is_default": row.is_default,
        "created_by": row.created_by,
        "updated_by": row.updated_by,
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
    }
