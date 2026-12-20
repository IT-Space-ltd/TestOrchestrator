"""Server-installed extension runtime and documented service interface.

Delta2 PLG deliberately uses in-process Python extensions installed by the
server administrator. The runtime therefore does not pretend to be a
security sandbox; instead it provides a narrow documented service object,
isolates every extension call so a failure cannot break a core page, and
keeps enablement/configuration in the existing audited admin/settings and
secrets infrastructure.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import importlib.metadata
import importlib.resources
import json
import mimetypes
import posixpath
import re
import threading
from types import SimpleNamespace

from flask import current_app, has_request_context, request
from flask_login import current_user
from jinja2 import PackageLoader
from jinja2.sandbox import SandboxedEnvironment
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version
from sqlalchemy.exc import SQLAlchemyError

from ..extensions import db
from ..logs import emit, redact
from ..models import User, record_audit
from ..secrets_store import read_secret
from .. import settings as settings_store
from .extension_models import (STATE_AUTO_DISABLED, STATE_DISABLED,
                               STATE_ENABLED, STATE_ERROR,
                               STATE_INCOMPATIBLE, STATE_UNINSTALLED,
                               TMExtension)
from .models import (TMBuild, TMPlan, TMProject, TMRequirement,
                     TMRequirementVersion, TMTestCase, TMTestCaseVersion,
                     tm_setting, tm_set_setting)
from .permissions import can_in_plan, can_view_project

ENTRY_POINT_GROUP = "arktos_cryosphere.extensions"
EXTENSION_API_VERSION = 1
LOG_COMPONENT = "tm.extensions"
DEFAULT_FAILURE_THRESHOLD = 3
MAX_FAILURE_THRESHOLD = 20

CAP_REPORT = "report"
CAP_TRACKER = "issue_tracker"
CAP_REQUIREMENT_SOURCE = "requirement_source"
CAP_IMPORT = "import_format"
CAP_EXPORT = "export_format"
CAP_PANEL = "panel"
CAP_OBSERVER = "observer"
CAPABILITIES = frozenset({
    CAP_REPORT, CAP_TRACKER, CAP_REQUIREMENT_SOURCE, CAP_IMPORT,
    CAP_EXPORT, CAP_PANEL, CAP_OBSERVER,
})

PANEL_SLOTS = frozenset({"case", "requirement", "plan", "execution"})
OBSERVER_EVENTS = frozenset({"after_save", "after_result"})
SETTING_TYPES = frozenset({"string", "text", "boolean", "integer", "secret_ref"})

_KEY_RE = re.compile(r"[a-z][a-z0-9_]{1,24}\Z")
_LOCAL_ID_RE = re.compile(r"[a-z][a-z0-9_]{1,24}\Z")
_SETTING_KEY_RE = re.compile(r"[a-z][a-z0-9_]{1,32}\Z")
_UNSAFE_PANEL_RE = re.compile(
    r"<\s*(script|style|form|input|button|select|textarea)\b|"
    r"\son[a-z0-9_-]+\s*=|javascript\s*:",
    re.IGNORECASE)


class ExtensionError(RuntimeError):
    """Base extension-runtime error safe to display to administrators."""


class ExtensionContractError(ExtensionError):
    """An extension violated the documented registration/result contract."""


@dataclass
class DiscoveredExtension:
    key: str
    entry_point: object | None
    distribution_name: str = ""
    display_name: str = ""
    version: str = ""
    author: str = ""
    compatible_versions: str = ""
    capabilities: list[str] = field(default_factory=list)
    settings_schema: list[dict] = field(default_factory=list)
    manifest: dict = field(default_factory=dict)
    signature_state: str = "unsigned"
    incompatibility_reason: str = ""


@dataclass
class ExtensionRuntime:
    key: str
    module: object
    package_name: str
    version: str
    manifest: dict
    template_folder: str = "templates"
    static_folder: str = "static"
    report_kinds: dict = field(default_factory=dict)
    panels: list = field(default_factory=list)
    tracker_adapters: dict = field(default_factory=dict)
    requirement_sources: dict = field(default_factory=dict)
    import_formats: dict = field(default_factory=dict)
    export_formats: dict = field(default_factory=dict)
    observers: dict = field(default_factory=dict)


_registry_lock = threading.RLock()
_runtime_extensions: dict[str, ExtensionRuntime] = {}
_discovery_cache: tuple[float, list[DiscoveredExtension]] | None = None


def _now_monotonic():
    import time
    return time.monotonic()


def _entry_points():
    try:
        points = importlib.metadata.entry_points()
        if hasattr(points, "select"):
            return list(points.select(group=ENTRY_POINT_GROUP))
        return list(points.get(ENTRY_POINT_GROUP, ()))
    except Exception:
        return []


def _metadata_value(metadata, *names) -> str:
    for name in names:
        value = metadata.get(name) if metadata is not None else None
        if value:
            return str(value).strip()
    return ""


def _distribution_info(entry_point) -> tuple[str, str, str, str]:
    dist = getattr(entry_point, "dist", None)
    metadata = getattr(dist, "metadata", None)
    name = _metadata_value(metadata, "Name")
    version = getattr(dist, "version", "") or ""
    author = _metadata_value(metadata, "Author", "Author-email", "Maintainer",
                             "Maintainer-email")
    signature = _metadata_value(metadata, "Arktos-Signature",
                                "Arktos-Extension-Signature")
    # Python packaging has no interoperable signature verification contract
    # accepted by this product. A signature-looking metadata value is still
    # disclosed as unverified rather than silently treated as trustworthy.
    signature_state = "unverified signature" if signature else "unsigned"
    return name, str(version), author, signature_state


def _product_version() -> str:
    try:
        return str(current_app.config.get("RELEASE_METADATA", {}).get(
            "version") or "0")
    except RuntimeError:
        return "0"


def compatibility_reason(requirement: str, product_version: str | None = None) -> str:
    """Return the refusal reason for a compatible-versions expression."""
    requirement = str(requirement or "").strip()
    if not requirement:
        return "The extension does not declare compatible product versions."
    try:
        specifiers = SpecifierSet(requirement)
    except InvalidSpecifier:
        return f"Compatible product versions '{requirement}' are not a valid version specifier."
    version_text = str(product_version or _product_version() or "0")
    try:
        version = Version(version_text)
    except InvalidVersion:
        return f"The running product version '{version_text}' cannot be evaluated."
    if version not in specifiers:
        return (f"Requires product version {requirement}; running "
                f"version is {version_text}.")
    return ""


def _manifest_dict(module) -> dict:
    manifest = getattr(module, "EXTENSION", None)
    if callable(manifest):
        manifest = manifest()
    if manifest is None and hasattr(module, "extension_manifest"):
        manifest = module.extension_manifest()
    return dict(manifest or {})


def _validate_key(key: str) -> bool:
    return bool(_KEY_RE.fullmatch(str(key or "")))


def _validate_local_id(value: str) -> bool:
    return bool(_LOCAL_ID_RE.fullmatch(str(value or "")))


def _setting_schema_row(row, seen) -> tuple[dict, str]:
    if not isinstance(row, dict):
        return {}, "every extension setting must be an object"
    key = str(row.get("key") or "")
    if not _SETTING_KEY_RE.fullmatch(key):
        return {}, f"extension setting key '{key}' is invalid"
    if key in seen:
        return {}, f"extension setting key '{key}' is duplicated"
    kind = str(row.get("type") or "string")
    if kind not in SETTING_TYPES:
        return {}, f"extension setting '{key}' has unsupported type '{kind}'"
    clean = {
        "key": key,
        "type": kind,
        "label": str(row.get("label") or key.replace("_", " "))[:128],
        "description": str(row.get("description") or "")[:512],
        "default": row.get("default", "" if kind != "boolean" else False),
        "required": bool(row.get("required", False)),
    }
    return clean, ""


def _settings_schema(raw) -> tuple[list[dict], str]:
    if raw in (None, ""):
        return [], ""
    if not isinstance(raw, list):
        return [], "extension settings must be a list"
    out = []
    seen = set()
    for row in raw:
        clean, error = _setting_schema_row(row, seen)
        if error:
            return [], error
        seen.add(clean["key"])
        out.append(clean)
    return out, ""


def _manifest_key_error(key, manifest) -> str:
    if not _validate_key(key):
        return (f"extension entry-point name '{key}' is invalid; use "
                "lowercase letters, digits and underscores")
    if manifest.get("key", key) != key:
        return "extension manifest key must match its entry-point name"
    return ""


def _manifest_api_version_error(manifest) -> str:
    try:
        api_version = int(manifest.get("api_version", 0))
    except (TypeError, ValueError):
        api_version = 0
    if api_version == EXTENSION_API_VERSION:
        return ""
    return (f"extension API version {api_version or 'missing'} is unsupported; "
            f"this product supports version {EXTENSION_API_VERSION}")


def _manifest_capabilities(raw) -> tuple[list[str], str]:
    if not isinstance(raw, list) or not raw:
        return [], "extension must declare at least one capability"
    capabilities = [str(item) for item in raw]
    unknown = [item for item in capabilities if item not in CAPABILITIES]
    if unknown:
        return [], "unknown extension capabilities: " + ", ".join(sorted(unknown))
    return capabilities, ""


def _compatible_versions_text(value) -> str:
    if isinstance(value, (list, tuple)):
        value = ",".join(str(item) for item in value)
    return str(value or "")[:255]


def _validate_manifest(entry_point, module) -> tuple[dict, str]:
    try:
        manifest = _manifest_dict(module)
    except Exception as exc:
        return {}, f"extension manifest failed: {exc.__class__.__name__}: {exc}"
    key = entry_point.name
    error = (_manifest_key_error(key, manifest) or
             _manifest_api_version_error(manifest))
    if error:
        return {}, error
    capabilities, error = _manifest_capabilities(
        manifest.get("capabilities") or [])
    if error:
        return {}, error
    schema, error = _settings_schema(manifest.get("settings"))
    if error:
        return {}, error
    manifest.update({
        "key": key,
        "name": str(manifest.get("name") or key)[:160],
        "capabilities": capabilities,
        "settings": schema,
        "compatible_versions": _compatible_versions_text(
            manifest.get("compatible_versions", "")),
        "template_folder": str(manifest.get("template_folder") or "templates"),
        "static_folder": str(manifest.get("static_folder") or "static"),
    })
    return manifest, compatibility_reason(manifest["compatible_versions"])


def discover_entries() -> list[DiscoveredExtension]:
    """Discover server-installed packages through Python entry points."""
    rows = []
    for point in _entry_points():
        dist_name, version, author, signature_state = _distribution_info(point)
        row = DiscoveredExtension(
            key=point.name, entry_point=point, distribution_name=dist_name,
            version=version, author=author, signature_state=signature_state)
        try:
            module = point.load()
        except Exception as exc:
            row.display_name = point.name
            row.incompatibility_reason = (
                f"Extension package could not be loaded: "
                f"{exc.__class__.__name__}: {exc}")[:512]
            rows.append(row)
            continue
        manifest, reason = _validate_manifest(point, module)
        row.manifest = manifest
        row.display_name = str(manifest.get("name") or point.name)
        row.compatible_versions = str(manifest.get("compatible_versions") or "")
        row.capabilities = list(manifest.get("capabilities") or [])
        row.settings_schema = list(manifest.get("settings") or [])
        row.incompatibility_reason = reason[:512]
        rows.append(row)
    rows.sort(key=lambda item: item.key)
    return rows


def discover_entries_cached(max_age_seconds=1.0) -> list[DiscoveredExtension]:
    """Short cache only — enable/disable never requires a process restart."""
    global _discovery_cache
    now = _now_monotonic()
    if _discovery_cache and now - _discovery_cache[0] < max_age_seconds:
        return _discovery_cache[1]
    rows = discover_entries()
    _discovery_cache = (now, rows)
    return rows


def _table_available() -> bool:
    try:
        from sqlalchemy import inspect as sqlalchemy_inspect
        return sqlalchemy_inspect(db.engine).has_table("tm_extensions")
    except Exception:
        return False


def _state_after_discovery(row, item) -> str:
    if item.incompatibility_reason:
        return STATE_INCOMPATIBLE
    if row.state != STATE_AUTO_DISABLED:
        return STATE_ENABLED if row.enabled else STATE_DISABLED
    return row.state


def _upsert_discovered_extension(existing, item):
    row = existing.get(item.key)
    if row is None:
        row = TMExtension(key=item.key, enabled=True, state=STATE_ENABLED)
        db.session.add(row)
        existing[item.key] = row
    row.distribution_name = item.distribution_name[:160]
    row.display_name = item.display_name[:160]
    row.version = item.version[:64]
    row.author = item.author[:255]
    row.compatible_versions = item.compatible_versions[:255]
    row.capabilities_json = json.dumps(item.capabilities, sort_keys=True)
    row.settings_schema_json = json.dumps(item.settings_schema, sort_keys=True)
    row.signature_state = item.signature_state[:64]
    row.installed = True
    row.incompatibility_reason = item.incompatibility_reason[:512]
    from .models import utcnow
    row.last_seen_at = utcnow()
    row.state = _state_after_discovery(row, item)


def _mark_uninstalled_extensions(existing, seen) -> None:
    for key, row in existing.items():
        if key not in seen and row.installed:
            row.installed = False
            row.state = STATE_UNINSTALLED


def _commit_or_flush_discovery(force) -> None:
    if force or not has_request_context() or request.method == "GET":
        db.session.commit()
    else:
        db.session.flush()


def sync_discovered_extensions(force=False) -> list[DiscoveredExtension]:
    """Persist discovery metadata and administrator-independent health state."""
    global _discovery_cache
    rows = discover_entries() if force else discover_entries_cached()
    if force:
        _discovery_cache = (_now_monotonic(), rows)
    if not _table_available():
        return rows
    seen = {row.key for row in rows}
    try:
        existing = {row.key: row for row in TMExtension.query.all()}
        for item in rows:
            _upsert_discovered_extension(existing, item)
        _mark_uninstalled_extensions(existing, seen)
        # Discovery is often triggered while validating a POST. Never commit
        # a caller's half-applied form transaction there: flush discovery rows
        # into the surrounding transaction and let the route's own commit
        # boundary persist them. Idempotent GET/CLI discovery may commit its
        # metadata immediately; explicit force (Settings/API) does likewise.
        _commit_or_flush_discovery(force)
    except SQLAlchemyError:
        db.session.rollback()
    return rows


def reset_extension_runtime() -> None:
    """Drop in-memory registrations. The next use reloads enabled packages."""
    with _registry_lock:
        _runtime_extensions.clear()


def _namespaced(key: str, local: str, maximum: int) -> str:
    value = f"ext_{key}_{local}"
    if len(value) > maximum:
        raise ExtensionContractError(
            f"extension identifier '{value}' is too long (maximum {maximum} characters)")
    return value


class RegistrationContext:
    """Capability-checked registration object passed to ``register()``."""

    def __init__(self, runtime: ExtensionRuntime):
        self.runtime = runtime

    def _require_capability(self, capability):
        if capability not in self.runtime.manifest.get("capabilities", []):
            raise ExtensionContractError(
                f"capability '{capability}' is not declared in the extension manifest")

    @staticmethod
    def _local_id(value, label="identifier"):
        value = str(value or "")
        if not _validate_local_id(value):
            raise ExtensionContractError(
                f"{label} '{value}' is invalid; use lowercase letters, digits and underscores")
        return value

    def add_report_kind(self, kind, label, handler):
        self._require_capability(CAP_REPORT)
        local = self._local_id(kind, "report kind")
        if not callable(handler):
            raise ExtensionContractError("report kind handler must be callable")
        full = _namespaced(self.runtime.key, local, 64)
        self.runtime.report_kinds[full] = {
            "key": full, "local": local, "label": str(label or local)[:160],
            "handler": handler, "extension": self.runtime.key,
        }

    def add_panel(self, slot, title, renderer):
        self._require_capability(CAP_PANEL)
        slot = str(slot or "")
        if slot not in PANEL_SLOTS:
            raise ExtensionContractError(
                f"panel slot '{slot}' is not one of {', '.join(sorted(PANEL_SLOTS))}")
        if not callable(renderer):
            raise ExtensionContractError("panel renderer must be callable")
        self.runtime.panels.append({
            "slot": slot, "title": str(title or "Extension panel")[:160],
            "renderer": renderer, "extension": self.runtime.key,
        })

    def add_tracker_adapter(self, tracker_type, label, adapter_class):
        self._require_capability(CAP_TRACKER)
        local = self._local_id(tracker_type, "tracker type")
        from .issue_adapter_base import BaseIssueTrackerAdapter
        if not isinstance(adapter_class, type) or \
                not issubclass(adapter_class, BaseIssueTrackerAdapter):
            raise ExtensionContractError(
                "tracker adapters must subclass BaseIssueTrackerAdapter")
        full = _namespaced(self.runtime.key, local, 32)
        self.runtime.tracker_adapters[full] = {
            "type": full, "local": local, "label": str(label or local)[:160],
            "adapter_class": adapter_class, "extension": self.runtime.key,
        }

    def add_requirement_source_adapter(self, source_type, label, adapter):
        self._require_capability(CAP_REQUIREMENT_SOURCE)
        local = self._local_id(source_type, "requirement source type")
        if not all(hasattr(adapter, name) for name in ("fetch_items", "test_connection")):
            raise ExtensionContractError(
                "requirement source adapters must provide fetch_items() and test_connection()")
        full = _namespaced(self.runtime.key, local, 32)
        self.runtime.requirement_sources[full] = {
            "type": full, "local": local, "label": str(label or local)[:160],
            "adapter": adapter, "extension": self.runtime.key,
        }

    def add_import_format(self, format_name, label, parser, file_extensions=()):
        self._require_capability(CAP_IMPORT)
        local = self._local_id(format_name, "import format")
        if not callable(parser):
            raise ExtensionContractError("import format parser must be callable")
        full = _namespaced(self.runtime.key, local, 32)
        self.runtime.import_formats[full] = {
            "format": full, "local": local, "label": str(label or local)[:160],
            "parser": parser, "extensions": tuple(str(item) for item in file_extensions),
            "extension": self.runtime.key,
        }

    def add_export_format(self, format_name, label, exporter, file_extension=".txt",
                          content_type="text/plain; charset=utf-8"):
        self._require_capability(CAP_EXPORT)
        local = self._local_id(format_name, "export format")
        if not callable(exporter):
            raise ExtensionContractError("export format exporter must be callable")
        full = _namespaced(self.runtime.key, local, 32)
        self.runtime.export_formats[full] = {
            "format": full, "local": local, "label": str(label or local)[:160],
            "exporter": exporter, "file_extension": str(file_extension)[:16],
            "content_type": str(content_type)[:128], "extension": self.runtime.key,
        }

    def add_observer(self, event, callback):
        self._require_capability(CAP_OBSERVER)
        event = str(event or "")
        if event not in OBSERVER_EVENTS:
            raise ExtensionContractError(
                f"observer event '{event}' is not supported")
        if not callable(callback):
            raise ExtensionContractError("event observer must be callable")
        self.runtime.observers.setdefault(event, []).append({
            "event": event, "callback": callback, "extension": self.runtime.key,
        })


def _failure_threshold() -> int:
    try:
        value = int(tm_setting("extension.failure_threshold",
                               str(DEFAULT_FAILURE_THRESHOLD)))
    except (TypeError, ValueError):
        value = DEFAULT_FAILURE_THRESHOLD
    return max(1, min(MAX_FAILURE_THRESHOLD, value))


def failure_threshold() -> int:
    """Configured consecutive-failure threshold for automatic disable."""
    return _failure_threshold()


def set_failure_threshold(value: int) -> int:
    value = max(1, min(MAX_FAILURE_THRESHOLD, int(value)))
    tm_set_setting("extension.failure_threshold", str(value))
    return value


def _record_extension_failure(key: str, operation: str, exc: Exception) -> None:
    """Record one fault and auto-disable at the configured threshold."""
    message = redact(f"{exc.__class__.__name__}: {exc}")[:1000]
    try:
        row = db.session.get(TMExtension, key)
        if row is None:
            return
        row.failure_count = int(row.failure_count or 0) + 1
        row.last_error = f"{operation}: {message}"[:1024]
        threshold = _failure_threshold()
        auto_disabled = False
        if row.failure_count >= threshold and row.enabled:
            row.enabled = False
            row.state = STATE_AUTO_DISABLED
            auto_disabled = True
        elif row.state != STATE_INCOMPATIBLE:
            row.state = STATE_ERROR
        if auto_disabled:
            record_audit("system", "tm.extension.auto_disabled",
                         f"{key}: failure threshold {threshold} reached")
        else:
            db.session.commit()
        emit(LOG_COMPONENT,
             f"extension {key} failed during {operation}: {message}",
             severity="error", category="system")
        if auto_disabled:
            reset_extension_runtime()
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass


def _record_extension_success(key: str) -> None:
    try:
        row = db.session.get(TMExtension, key)
        if row is None or not row.failure_count and not row.last_error:
            return
        row.failure_count = 0
        row.last_error = ""
        if row.state == STATE_ERROR:
            row.state = STATE_ENABLED if row.enabled else STATE_DISABLED
        db.session.commit()
    except Exception:
        db.session.rollback()


def invoke_extension(key: str, operation: str, callback, *args,
                     propagate_exceptions=(), **kwargs):
    """Invoke extension code behind the PLG-05 isolation boundary.

    Returns ``(True, result)`` or ``(False, None)``. Exception text is
    redacted/truncated for operational storage and never propagated into the
    core page/request. Adapter contracts may nominate documented operational
    exception types (for example a remote-system outage) through
    ``propagate_exceptions``; those remain adapter results rather than being
    misclassified as extension code faults.
    """
    try:
        result = callback(*args, **kwargs)
    except propagate_exceptions:
        raise
    except Exception as exc:
        _record_extension_failure(key, operation, exc)
        return False, None
    _record_extension_success(key)
    return True, result


def _load_one(row: TMExtension, entry_point) -> ExtensionRuntime | None:
    try:
        module = entry_point.load()
        manifest, reason = _validate_manifest(entry_point, module)
        if reason:
            raise ExtensionContractError(reason)
        runtime = ExtensionRuntime(
            key=row.key, module=module,
            package_name=(getattr(module, "__package__", "") or
                          getattr(module, "__name__", "")),
            version=row.version, manifest=manifest,
            template_folder=manifest.get("template_folder") or "templates",
            static_folder=manifest.get("static_folder") or "static")
        register = getattr(module, "register", None)
        if not callable(register):
            raise ExtensionContractError("extension package has no callable register(context)")
        register(RegistrationContext(runtime))
    except Exception as exc:
        _record_extension_failure(row.key, "startup registration", exc)
        return None
    return runtime


def load_enabled_extensions(force=False) -> dict[str, ExtensionRuntime]:
    """Load enabled compatible packages and return live registrations."""
    sync_discovered_extensions(force=force)
    if not _table_available():
        return {}
    try:
        rows = TMExtension.query.filter_by(installed=True, enabled=True).all()
    except SQLAlchemyError:
        db.session.rollback()
        return {}
    entries = {row.key: row.entry_point for row in discover_entries_cached()}
    with _registry_lock:
        for row in rows:
            if row.state in (STATE_INCOMPATIBLE, STATE_AUTO_DISABLED,
                             STATE_UNINSTALLED):
                continue
            existing = _runtime_extensions.get(row.key)
            if existing is not None and existing.version == row.version:
                continue
            # A package upgrade must never keep the old code active when the
            # replacement fails registration/compatibility validation.
            _runtime_extensions.pop(row.key, None)
            point = entries.get(row.key)
            if point is None:
                continue
            runtime = _load_one(row, point)
            if runtime is not None:
                _runtime_extensions[row.key] = runtime
        active_keys = {row.key for row in rows}
        return {key: runtime for key, runtime in _runtime_extensions.items()
                if key in active_keys}


def active_extensions() -> dict[str, ExtensionRuntime]:
    return load_enabled_extensions()


def extension_contributions(kind: str) -> dict:
    """Enabled contribution mapping for one registry kind."""
    out = {}
    for runtime in active_extensions().values():
        out.update(getattr(runtime, kind, {}) or {})
    return out


def extension_panels(slot: str) -> list[dict]:
    rows = []
    for runtime in active_extensions().values():
        rows.extend(row for row in runtime.panels if row["slot"] == slot)
    return rows


def extension_observers(event: str) -> list[dict]:
    rows = []
    for runtime in active_extensions().values():
        rows.extend(runtime.observers.get(event, []))
    return rows


def _actor_user(actor_username=None):
    if actor_username:
        return User.query.filter_by(username=actor_username).first()
    if has_request_context():
        try:
            if current_user.is_authenticated:
                return current_user
        except Exception:
            pass
    return None


def _enum_value(value):
    return getattr(value, "value", value)


def case_public_dict(case, version=None) -> dict:
    if case is None:
        return {}
    version = version or case.version_row()
    return {
        "id": case.id, "identifier": case.identifier,
        "project_id": case.project_id, "suite_id": case.suite_id,
        "title": version.title if version else "",
        "summary": version.summary if version else "",
        "status": _enum_value(case.status),
        "current_version": case.current_version,
        "execution_type": _enum_value(case.execution_type),
        "importance": _enum_value(case.importance),
        "owner": case.owner or "",
        "estimated_minutes": case.estimated_minutes,
    }


def requirement_public_dict(requirement, version=None) -> dict:
    if requirement is None:
        return {}
    version = version or requirement.version_row()
    return {
        "id": requirement.id, "identifier": requirement.identifier,
        "project_id": requirement.project_id,
        "specification_id": requirement.specification_id,
        "group_id": requirement.group_id,
        "title": version.title if version else "",
        "description": version.description if version else "",
        "status": _enum_value(requirement.status),
        "type": _enum_value(requirement.type),
        "priority": requirement.priority,
        "owner": requirement.owner or "",
        "external_ref": requirement.external_ref or "",
        "current_version": requirement.current_version,
    }


def plan_public_dict(plan) -> dict:
    if plan is None:
        return {}
    return {
        "id": plan.id, "identifier": plan.identifier,
        "project_id": plan.project_id, "name": plan.name,
        "description": plan.description or "", "status": _enum_value(plan.status),
        "owner": plan.owner or "", "planned_start": plan.planned_start,
        "planned_end": plan.planned_end,
    }


def execution_public_dict(execution) -> dict:
    if execution is None:
        return {}
    return {
        "id": execution.id,
        "project_id": (db.session.get(TMPlan, execution.plan_id).project_id
                       if db.session.get(TMPlan, execution.plan_id) else ""),
        "plan_id": execution.plan_id, "case_id": execution.case_id,
        "build_id": execution.build_id, "platform_id": execution.platform_id,
        "status": _enum_value(execution.status),
        "origin": _enum_value(execution.origin),
        "executor": execution.executor,
        "executed_at": execution.executed_at.isoformat() if execution.executed_at else "",
        "duration_seconds": execution.duration_seconds,
        "notes": execution.notes or "", "sequence": execution.sequence,
    }


def project_public_dict(project) -> dict:
    if project is None:
        return {}
    return {"id": project.id, "code": project.code, "name": project.name,
            "description": project.description or "",
            "visibility": _enum_value(project.visibility),
            "status": _enum_value(project.status)}


def _settings_storage_key(extension_key: str, setting_key: str) -> str:
    digest = hashlib.sha256(extension_key.encode("utf-8")).hexdigest()[:20]
    return f"tmext.{digest}.{setting_key}"[:64]


def validate_setting_key(row: TMExtension, setting_key: str) -> dict:
    for item in row.settings_schema():
        if item["key"] == setting_key:
            return item
    raise ExtensionContractError(f"unknown extension setting '{setting_key}'")


def validate_setting_value(row: TMExtension, setting_key: str, value):
    item = validate_setting_key(row, setting_key)
    kind = item["type"]
    if kind == "boolean":
        if isinstance(value, bool):
            return value
        return str(value).lower() in {"1", "true", "yes", "on"}
    if kind == "integer":
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise ExtensionContractError(
                f"setting '{setting_key}' must be an integer") from exc
    value = str(value or "")
    maximum = 1024 if kind == "secret_ref" else 4096
    if len(value) > maximum:
        raise ExtensionContractError(f"setting '{setting_key}' is too long")
    if kind == "secret_ref" and value:
        from ..execution import SecretRef
        if SecretRef.query.filter_by(name=value).first() is None:
            raise ExtensionContractError(
                f"setting '{setting_key}' must reference an existing credential")
    if item.get("required") and value == "":
        raise ExtensionContractError(f"setting '{setting_key}' is required")
    return value


def extension_configuration(row: TMExtension) -> dict:
    """Configured non-secret values/references with schema defaults."""
    values = {}
    for item in row.settings_schema():
        stored = settings_store.get(
            _settings_storage_key(row.key, item["key"]), item.get("default"))
        values[item["key"]] = stored
    return values


def save_extension_configuration(row: TMExtension, values: dict, *,
                                 commit: bool = True) -> None:
    for item in row.settings_schema():
        key = item["key"]
        if key not in values:
            continue
        value = validate_setting_value(row, key, values[key])
        settings_store.set(_settings_storage_key(row.key, key), value)
    if commit:
        db.session.commit()


class ExtensionService:
    """Documented, read-oriented service interface passed to extensions.

    Every project method reapplies project visibility using the calling
    actor. Extensions receive plain dictionaries rather than ORM objects;
    configuration values come from the product settings store and secrets
    only through named credential references.
    """

    def __init__(self, extension_key: str, actor_username=None):
        self.extension_key = extension_key
        self.actor_username = actor_username

    @property
    def actor(self) -> dict | None:
        """Calling user as a plain read-only identity dictionary."""
        user = _actor_user(self.actor_username)
        if user is None:
            return None
        return {"id": user.id, "username": user.username,
                "role": getattr(user.role, "value", user.role)}

    def _actor_object(self):
        return _actor_user(self.actor_username)

    def _project_or_none(self, project_id):
        project = db.session.get(TMProject, project_id or "")
        user = self._actor_object()
        if project is None or user is None or not can_view_project(user, project):
            return None
        return project

    def project(self, project_id) -> dict | None:
        return project_public_dict(self._project_or_none(project_id)) or None

    def get_case(self, project_id, case_id) -> dict | None:
        project = self._project_or_none(project_id)
        if project is None:
            return None
        case = db.session.get(TMTestCase, case_id or "")
        if case is None or case.project_id != project.id:
            return None
        return case_public_dict(case)

    def list_cases(self, project_id) -> list[dict]:
        project = self._project_or_none(project_id)
        if project is None:
            return []
        rows = TMTestCase.query.filter_by(project_id=project.id).order_by(
            TMTestCase.identifier).all()
        return [case_public_dict(row) for row in rows]

    def get_requirement(self, project_id, requirement_id) -> dict | None:
        project = self._project_or_none(project_id)
        if project is None:
            return None
        row = db.session.get(TMRequirement, requirement_id or "")
        if row is None or row.project_id != project.id:
            return None
        return requirement_public_dict(row)

    def list_requirements(self, project_id) -> list[dict]:
        project = self._project_or_none(project_id)
        if project is None:
            return []
        rows = TMRequirement.query.filter_by(project_id=project.id).order_by(
            TMRequirement.identifier).all()
        return [requirement_public_dict(row) for row in rows]

    def _plan_or_none(self, project, plan):
        """Apply both ACC-30 plan visibility and the fixed view matrix."""
        from .models import plan_visible_to
        user = self._actor_object()
        if (project is None or plan is None or user is None
                or plan.project_id != project.id
                or not plan_visible_to(user, plan)
                or not can_in_plan(user, project, plan, "view")):
            return None
        return plan

    def get_plan(self, project_id, plan_id) -> dict | None:
        project = self._project_or_none(project_id)
        row = self._plan_or_none(project, db.session.get(TMPlan, plan_id or ""))
        return plan_public_dict(row) or None

    def list_plans(self, project_id) -> list[dict]:
        project = self._project_or_none(project_id)
        if project is None:
            return []
        rows = TMPlan.query.filter_by(project_id=project.id).order_by(
            TMPlan.identifier).all()
        return [plan_public_dict(row) for row in rows
                if self._plan_or_none(project, row) is not None]

    def list_executions(self, project_id, plan_id=None) -> list[dict]:
        project = self._project_or_none(project_id)
        if project is None:
            return []
        from .exec_models import TMExecution
        plans = TMPlan.query.filter_by(project_id=project.id).all()
        visible_plan_ids = [row.id for row in plans
                            if self._plan_or_none(project, row) is not None]
        if not visible_plan_ids:
            return []
        query = TMExecution.query.join(
            TMPlan, TMExecution.plan_id == TMPlan.id).filter(
            TMExecution.plan_id.in_(visible_plan_ids))
        if plan_id:
            query = query.filter(TMExecution.plan_id == plan_id)
        rows = query.order_by(TMExecution.executed_at.desc(),
                              TMExecution.sequence.desc()).limit(1000).all()
        return [execution_public_dict(row) for row in rows]

    def get_setting(self, key, default=None):
        if not _SETTING_KEY_RE.fullmatch(str(key or "")):
            return default
        return settings_store.get(
            _settings_storage_key(self.extension_key, key), default)

    def secret_reference(self, setting_key) -> str:
        return str(self.get_setting(setting_key, "") or "")

    def read_secret(self, setting_key) -> str:
        """Resolve a configured credential reference for trusted adapter code."""
        reference = self.secret_reference(setting_key)
        if not reference:
            raise ExtensionContractError(
                f"extension setting '{setting_key}' does not name a credential")
        return read_secret(current_app._get_current_object(), reference)

    def read_credential(self, reference: str) -> str:
        """Resolve a named credential-store reference for adapter network calls.

        This method never accepts or stores a secret value. In-process
        extensions are administrator-trusted code; the store boundary ensures
        plaintext still appears nowhere in extension settings, TM rows, audit
        or operational logs.
        """
        reference = str(reference or "")[:128]
        if not reference:
            raise ExtensionContractError("credential reference is empty")
        return read_secret(current_app._get_current_object(), reference)


def service_for(extension_key: str, actor_username=None) -> ExtensionService:
    return ExtensionService(extension_key, actor_username=actor_username)


def compute_extension_report(contribution, project, plan, args, user) -> tuple[bool, dict]:
    """Run one extension report contract.

    The handler returns ``headers`` and ``rows`` plus optional ``summary``.
    Core code owns permission checks and export delivery; extensions receive
    only the service object and plain filter arguments.
    """
    service = service_for(contribution["extension"],
                          actor_username=getattr(user, "username", None))

    def _run():
        result = contribution["handler"](
            service, project_id=project.id, plan_id=plan.id,
            args={str(key): str(value) for key, value in dict(args).items()})
        if not isinstance(result, dict):
            raise ExtensionContractError("extension report must return a dictionary")
        headers = result.get("headers")
        rows = result.get("rows")
        if not isinstance(headers, list) or not isinstance(rows, list):
            raise ExtensionContractError("extension report requires list headers and rows")
        return {
            "headers": [str(item) for item in headers],
            "rows": [list(row) for row in rows],
            "summary": str(result.get("summary") or ""),
            "extension_report": True,
        }

    return invoke_extension(contribution["extension"],
                            f"report {contribution['key']}", _run)


def _safe_asset_path(value: str) -> str:
    value = str(value or "").replace("\\", "/")
    normalized = posixpath.normpath(value)
    if not value or normalized.startswith("../") or normalized == ".." \
            or normalized.startswith("/") or "\x00" in normalized:
        raise ExtensionContractError("extension asset paths must stay inside the package")
    return normalized


def _panel_environment(runtime: ExtensionRuntime):
    return SandboxedEnvironment(
        loader=PackageLoader(runtime.package_name, runtime.template_folder),
        autoescape=True, trim_blocks=True, lstrip_blocks=True)


def _validate_panel_payload(payload) -> dict:
    if not isinstance(payload, dict):
        raise ExtensionContractError("panel renderer must return a dictionary")
    template = str(payload.get("template") or "")
    if not template or template.startswith("/") or ".." in template.split("/"):
        raise ExtensionContractError("panel requires a safe server-side template name")
    context = payload.get("context") or {}
    if not isinstance(context, dict):
        raise ExtensionContractError("panel template context must be a dictionary")
    return {
        "template": template,
        "context": context,
        "title": str(payload.get("title") or "")[:160],
        "styles": [_safe_asset_path(item) for item in payload.get("styles") or []],
        "scripts": [_safe_asset_path(item) for item in payload.get("scripts") or []],
    }


def render_extension_panels(slot: str, project, object_context: dict,
                            user=None) -> list[dict]:
    """Render enabled read-only panels for one core page.

    Rendering happens in a separate autoescaping Jinja sandbox rooted in the
    extension package. Returned markup is scanned for inline executable or
    embedded style constructs; scripts/styles must be declared as package
    assets and are included by the core template through same-origin URLs.
    """
    rendered = []
    if project is None:
        return rendered
    actor_name = getattr(user, "username", None)
    for panel in extension_panels(slot):
        key = panel["extension"]
        runtime = active_extensions().get(key)
        if runtime is None:
            continue
        service = service_for(key, actor_username=actor_name)

        def _run_panel(panel=panel, runtime=runtime, service=service, key=key):
            payload = _validate_panel_payload(panel["renderer"](
                service, dict(object_context)))
            env = _panel_environment(runtime)
            template = env.get_template(payload["template"])
            html = template.render(**payload["context"])
            if _UNSAFE_PANEL_RE.search(html):
                raise ExtensionContractError(
                    "panel HTML contains executable, inline-style, form-control or javascript URL content; "
                    "use declared package assets instead")
            return {
                "extension": key,
                "title": payload["title"] or panel["title"],
                "html": html,
                "styles": payload["styles"],
                "scripts": payload["scripts"],
            }

        ok, value = invoke_extension(key, f"panel {slot}", _run_panel)
        if ok and value:
            rendered.append(value)
    return rendered


def extension_asset(runtime_key: str, filename: str):
    """Read one enabled extension static asset as ``(bytes, mimetype)``."""
    runtime = active_extensions().get(runtime_key)
    if runtime is None:
        return None
    try:
        relative = _safe_asset_path(filename)
        root = importlib.resources.files(runtime.package_name) / runtime.static_folder
        target = root.joinpath(*relative.split("/"))
        if not target.is_file():
            return None
        data = target.read_bytes()
        if len(data) > 2 * 1024 * 1024:
            return None
    except (OSError, ExtensionContractError, ValueError):
        return None
    mimetype = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    if not (mimetype.startswith("text/") or mimetype.startswith("image/")
            or mimetype in {"application/javascript", "text/javascript",
                            "application/json", "font/woff", "font/woff2"}):
        mimetype = "application/octet-stream"
    return data, mimetype


def notify_after_save(object_type: str, project_id: str, object_id: str,
                      actor_username=None, summary: str = "") -> None:
    """Notify read-only after-save observers; failures are isolated."""
    event = {
        "object_type": str(object_type), "project_id": str(project_id),
        "object_id": str(object_id), "summary": str(summary or "")[:512],
    }
    for observer in extension_observers("after_save"):
        key = observer["extension"]
        service = service_for(key, actor_username=actor_username)
        invoke_extension(key, "observer after_save",
                         observer["callback"], service, dict(event))


def notify_after_result(execution, actor_username=None) -> None:
    """Notify read-only after-result observers with an immutable result DTO."""
    if execution is None:
        return
    payload = execution_public_dict(execution)
    case = db.session.get(TMTestCase, execution.case_id)
    build = db.session.get(TMBuild, execution.build_id)
    payload.update({
        "case_identifier": case.identifier if case else "",
        "build_name": build.name if build else "",
    })
    for observer in extension_observers("after_result"):
        key = observer["extension"]
        service = service_for(key, actor_username=actor_username)
        invoke_extension(key, "observer after_result",
                         observer["callback"], service, dict(payload))
