"""Test Management attachments (main spec §7.12).

Files are stored through the shared Test Orchestrator storage backends
(delta D19): the default is the product-data-directory local destination,
while administrators may select any validated existing local, mounted or
S3-compatible destination. Metadata rows are polymorphic because
attachments outlive their owning objects for execution history; object
deletion therefore cannot cascade away evidence. Every row records the
destination holding its bytes so changing the destination affects new
files only.
"""

import hashlib
import json
import os
import secrets
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import current_app

from ..extensions import db
from ..storage import portable_object_key
from .models import new_id, tm_setting, utcnow
from .storage_svc import (LOCAL_DESTINATION, PURPOSE_ATTACHMENT,
                          TMStorageError, TMStorageObjectMissing,
                          configured_destination, delete_object,
                          non_guessable_key, object_exists, open_object,
                          put_file)

OCTET_STREAM_MIME = "application/octet-stream"

OBJECT_TYPES = (
    "suite", "case", "step", "requirement", "requirement_specification",
    "plan", "build", "execution", "execution_step",
)
EVIDENCE_OBJECT_TYPES = ("execution", "execution_step")

DEFAULT_MAX_BYTES = 10 * 1024 * 1024
DEFAULT_ALLOWED_TYPES = (
    "image/png,image/jpeg,image/gif,image/webp,application/pdf,"
    "text/plain,text/csv,text/markdown,application/json,application/xml,"
    "text/xml,application/zip,application/gzip,application/x-tar,"
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document,"
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,"
    "application/vnd.openxmlformats-officedocument.presentationml.presentation,"
    "application/vnd.oasis.opendocument.text,"
    "application/vnd.oasis.opendocument.spreadsheet,"
    "application/vnd.oasis.opendocument.presentation,"
    "application/msword,application/vnd.ms-excel,"
    "application/vnd.ms-powerpoint"
)

# Executables and active browser content are hard-blocked even when an
# administrator loosens the configurable allow-list (SEC-04/ATT-02).
BLOCKED_EXTENSIONS = {
    ".ade", ".adp", ".apk", ".app", ".appx", ".bat", ".bin", ".cmd",
    ".com", ".cpl", ".dll", ".dmg", ".exe", ".gadget", ".hta", ".inf",
    ".ins", ".iso", ".jar", ".js", ".jse", ".lib", ".lnk", ".mde",
    ".msc", ".msi", ".msp", ".mst", ".osx", ".pif", ".ps1", ".scr",
    ".sh", ".svg", ".vb", ".vbe", ".vbs", ".vxd", ".wsc", ".wsf",
    ".wsh", ".html", ".htm", ".xhtml",
}
SAFE_IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}


class AttachmentValidationError(ValueError):
    """Raised for user-correctable upload validation failures."""


class TMAttachment(db.Model):
    """ATT-03 metadata for one stored file.

    ``object_type``/``object_id`` intentionally have no database-level
    foreign key: the target types differ and attachment metadata must be
    able to survive deletion of a specification object that is still
    visible through immutable execution history.
    """

    __tablename__ = "tm_attachments"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey("tm_projects.id"),
                           nullable=False, index=True)
    object_type = db.Column(db.String(32), nullable=False, index=True)
    object_id = db.Column(db.String(32), nullable=False, index=True)
    filename = db.Column(db.String(255), nullable=False)
    content_type = db.Column(db.String(128), nullable=False)
    size_bytes = db.Column(db.Integer, nullable=False)
    checksum_sha256 = db.Column(db.String(64), nullable=False)
    storage_path = db.Column(db.String(512), nullable=False, unique=True)
    # Destination identity is part of the immutable file location. ``local``
    # is the product-data-directory default; any other value is an existing
    # ArtifactStore id. Historical rows remain readable after reconfiguration.
    storage_destination = db.Column(
        db.String(64), nullable=False, default=LOCAL_DESTINATION,
        server_default=LOCAL_DESTINATION, index=True)
    description = db.Column(db.Text, nullable=False, default="")
    uploaded_by = db.Column(db.String(64), nullable=False)
    uploaded_by_id = db.Column(db.Integer, nullable=True, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    file_state = db.Column(db.String(16), nullable=False, default="stored")
    pruned_at = db.Column(db.DateTime(timezone=True), nullable=True)
    prune_reason = db.Column(db.String(128), nullable=False, default="")

    __table_args__ = (
        db.Index("ix_tm_attachments_object", "object_type", "object_id"),
    )

    @property
    def is_image(self) -> bool:
        return self.content_type in SAFE_IMAGE_TYPES

    @property
    def human_size(self) -> str:
        size = float(self.size_bytes or 0)
        for unit in ("B", "KiB", "MiB", "GiB"):
            if size < 1024 or unit == "GiB":
                if unit == "B":
                    return f"{int(size)} {unit}"
                return f"{size:.1f} {unit}"
            size /= 1024
        return f"{self.size_bytes} B"

    @property
    def evidence_removed_message(self) -> str:
        return self.prune_reason or "evidence removed by retention policy"


def attachment_root() -> Path:
    """Local baseline root, always inside the instance directory."""
    return Path(current_app.instance_path).resolve() / "tm_attachments"


def attachment_file_path(attachment) -> Path:
    if (getattr(attachment, "storage_destination", LOCAL_DESTINATION)
            or LOCAL_DESTINATION) != LOCAL_DESTINATION:
        raise AttachmentValidationError(
            "attachment bytes are not on the local default destination")
    root = attachment_root().resolve()
    path = (root / portable_object_key(attachment.storage_path)).resolve()
    if path != root and root not in path.parents:
        raise AttachmentValidationError("stored attachment path escapes root")
    return path


def max_attachment_bytes() -> int:
    try:
        value = int(tm_setting("attachment.max_bytes",
                               str(DEFAULT_MAX_BYTES)))
    except (TypeError, ValueError):
        return DEFAULT_MAX_BYTES
    return max(value, 1)


def allowed_type_patterns() -> list[str]:
    raw = tm_setting("attachment.allowed_types", DEFAULT_ALLOWED_TYPES)
    return [part.strip().lower() for part in raw.split(",")
            if part.strip()]


def evidence_retention_days() -> int:
    try:
        return max(0, int(tm_setting("attachment.evidence_retention_days",
                                     "0") or 0))
    except (TypeError, ValueError):
        return 0


def type_is_allowed(content_type: str) -> bool:
    content_type = (content_type or "").lower()
    for pattern in allowed_type_patterns():
        if pattern in ("*", "*/*"):
            return True
        if pattern.endswith("/*") and content_type.startswith(pattern[:-1]):
            return True
        if pattern == content_type:
            return True
    return False


def _blocked_name(filename: str) -> bool:
    return Path(filename or "").suffix.lower() in BLOCKED_EXTENSIONS


def _blocked_magic(head: bytes) -> bool:
    macho = (b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf",
             b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe")
    return head.startswith((b"MZ", b"\x7fELF", b"#!")) or \
        any(head.startswith(magic) for magic in macho)


def _zip_type(path: Path) -> str:
    """Distinguish common office containers by inspecting the zip central
    directory — content inspection, not extension trust."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            if "word/document.xml" in names:
                return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            if "xl/workbook.xml" in names:
                return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            if "ppt/presentation.xml" in names:
                return "application/vnd.openxmlformats-officedocument.presentationml.presentation"
            if "mimetype" in names:
                try:
                    packed = archive.read("mimetype")[:160].decode(
                        "ascii", "ignore").strip()
                except (KeyError, RuntimeError):
                    packed = ""
                if packed in (
                        "application/vnd.oasis.opendocument.text",
                        "application/vnd.oasis.opendocument.spreadsheet",
                        "application/vnd.oasis.opendocument.presentation"):
                    return packed
            return "application/zip"
    except (OSError, zipfile.BadZipFile, EOFError):
        return OCTET_STREAM_MIME


def _sniff_binary_content_type(path: Path, data: bytes, head: bytes, ext: str):
    """Content type for verified binary/container magic, or None for text."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        return _zip_type(path)
    if head.startswith(b"\x1f\x8b"):
        return "application/gzip"
    if len(data) > 257 and data[257:262] == b"ustar":
        return "application/x-tar"
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        # Verified OLE compound document; use the declared document
        # extension only to select the legacy Office subtype.
        return {
            ".doc": "application/msword",
            ".xls": "application/vnd.ms-excel",
            ".ppt": "application/vnd.ms-powerpoint",
        }.get(ext, OCTET_STREAM_MIME)
    return None


def _sniff_text_content_type(data: bytes, ext: str) -> str:
    """Decode text once and refine the type from content plus extension."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return OCTET_STREAM_MIME
    if "\x00" in text:
        return OCTET_STREAM_MIME
    stripped = text.lstrip()
    lower_start = stripped[:200].lower()
    if "<svg" in lower_start or "<html" in lower_start:
        raise AttachmentValidationError(
            "Active browser content is not allowed.")
    if ext == ".json" or stripped.startswith(("{", "[")):
        try:
            json.loads(text or "null")
            return "application/json"
        except (ValueError, TypeError):
            pass
    if ext in (".xml", ".xsl") or stripped.startswith("<?xml"):
        return "application/xml"
    if ext == ".csv":
        return "text/csv"
    if ext in (".md", ".markdown"):
        return "text/markdown"
    return "text/plain"


def sniff_content_type(path: Path, filename: str) -> str:
    """ATT-04 server-side type detection from magic bytes/content.

    Extensions may refine an already verified container or text type, but
    executable/active-content names and byte signatures are refused before
    any allow-list decision.
    """
    data = path.read_bytes()
    head = data[:8192]
    ext = Path(filename or "").suffix.lower()
    if _blocked_name(filename) or _blocked_magic(head):
        raise AttachmentValidationError(
            "Executable or active browser content is not allowed.")
    binary_type = _sniff_binary_content_type(path, data, head, ext)
    if binary_type is not None:
        return binary_type
    return _sniff_text_content_type(data, ext)


def store_upload(stream, filename: str, project_id: str, attachment_id: str):
    """Validate, sniff, checksum and atomically store one upload.

    Returns ``(content_type, size, sha256, storage_reference, destination)``.
    The caller owns creating the metadata row; on validation or write failure
    no final file is left behind.
    """
    root = attachment_root()
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f".upload-{secrets.token_hex(8)}"
    limit = max_attachment_bytes()
    size = 0
    digest = hashlib.sha256()
    try:
        with open(tmp, "wb") as out:
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise AttachmentValidationError(
                        f"File exceeds the configured maximum size of "
                        f"{limit // (1024 * 1024)} MiB.")
                digest.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        content_type = sniff_content_type(tmp, filename)
        if not type_is_allowed(content_type):
            raise AttachmentValidationError(
                f"File type {content_type} is not allowed by the "
                "attachment settings.")
        relative = non_guessable_key(project_id, attachment_id)
        destination = configured_destination(PURPOSE_ATTACHMENT)
        try:
            stored_ref = put_file(tmp, relative, destination,
                                  PURPOSE_ATTACHMENT)
        except TMStorageError:
            raise
        except Exception as exc:
            raise TMStorageError(
                f"attachment storage write failed: {exc}") from exc
        return (content_type, size, digest.hexdigest(), stored_ref,
                destination)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def stored_file_exists(attachment) -> bool:
    """Existence probe through the row's recorded destination. Backend
    errors are propagated — callers must not treat an unreachable store as
    a missing file and prune/delete metadata by mistake."""
    return object_exists(attachment, PURPOSE_ATTACHMENT)


def open_stored_file(attachment):
    return open_object(attachment, PURPOSE_ATTACHMENT)


def delete_stored_file(attachment) -> bool:
    try:
        return delete_object(attachment, PURPOSE_ATTACHMENT)
    except TMStorageError:
        return False


def _utc(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _evidence_clock(attachment):
    """Retention clock: the execution timestamp where resolvable, else the
    upload time. This mirrors evidence belonging to a run rather than to
    the moment a tester later uploaded the file."""
    from .exec_models import TMExecution, TMExecutionStep
    execution = None
    if attachment.object_type == "execution":
        execution = db.session.get(TMExecution, attachment.object_id)
    elif attachment.object_type == "execution_step":
        step = db.session.get(TMExecutionStep, attachment.object_id)
        if step is not None:
            execution = db.session.get(TMExecution, step.execution_id)
    return _utc(getattr(execution, "executed_at", None)) or \
        _utc(attachment.created_at)


def expired_evidence(now=None) -> list[TMAttachment]:
    days = evidence_retention_days()
    if days <= 0:
        return []
    now = now or datetime.now(timezone.utc)
    now = _utc(now)
    cutoff = now - timedelta(days=days)
    rows = TMAttachment.query.filter(
        TMAttachment.object_type.in_(EVIDENCE_OBJECT_TYPES),
        TMAttachment.file_state == "stored").all()
    return [row for row in rows if (_evidence_clock(row) or now) < cutoff]


def prune_expired_evidence(now=None, *, commit: bool = True) -> dict:
    """ATT-06 operator-invoked evidence retention pass.

    Bytes are removed, but metadata remains and renders as "evidence
    removed by retention policy" — the execution record itself is never
    rewritten.
    """
    now = _utc(now or datetime.now(timezone.utc))
    out = {"eligible": 0, "pruned": 0, "errors": 0}
    rows = expired_evidence(now)
    out["eligible"] = len(rows)
    for row in rows:
        try:
            missing = not stored_file_exists(row)
        except TMStorageObjectMissing:
            missing = True
        except TMStorageError as exc:
            out["errors"] += 1
            try:
                from ..logs import emit as emit_operational
                emit_operational(
                    "tm.storage",
                    f"evidence retention could not reach attachment storage: {exc}",
                    severity="error", category="storage",
                    project_id=row.project_id)
            except Exception:
                pass
            continue
        if delete_stored_file(row) or missing:
            row.file_state = "pruned"
            row.pruned_at = now
            row.prune_reason = "evidence removed by retention policy"
            out["pruned"] += 1
        else:
            out["errors"] += 1
    if commit:
        db.session.commit()
    return out
