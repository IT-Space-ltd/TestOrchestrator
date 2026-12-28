"""Encrypted configuration + Test Management backup and restore.

One encrypted ``.tobackup`` container per backup:

    TOBK | u32le header_len | header_json | AES-256-GCM ciphertext

- ``header_json`` is plaintext (needed before decryption): format version,
  creating app version, db revision, platform, timestamp, KDF parameters
  (scrypt salt/n/r/p/length) and the AEAD nonce. It is bound to the
  ciphertext as GCM additional-authenticated-data, so header edits fail
  the authentication tag.
- The plaintext payload is a single JSON document: ``manifest`` (section
  names, row counts, per-section/per-file SHA-256, TM file metadata and the
  exclusion list), ``sections`` (row dicts per restorable table), ``files``
  (``secret.key`` inside the encrypted payload so restored secrets stay
  decryptable) and ``tm_files`` (checksummed bytes for Drumlin objects on
  the default local product-data destination).
- Format v2 adds the complete dynamically catalogued ``tm_*`` table set in
  foreign-key-safe order. Format v1 archives predate Test Management
  coverage and remain restorable; in replace mode existing TM rows are
  carried forward rather than silently destroyed.
- No tar/zip: the whole payload is one bounded JSON document, so there is
  no archive extraction surface (no traversal/links/bombs); section names,
  file names and TM file entry shape are validated before use.
- Credentials never appear in plaintext outside the AEAD envelope. The
  passphrase is never stored or logged. Anyone holding file+passphrase
  can read the included secrets — documented in the Admin Manual.

Excluded by design (see ``EXCLUDED``): Orchestrator executions/test
results/artifacts/outbox/import sessions (evidence & history stay with the
instance), audit events, active bearer credentials (revoked, not
resurrected), resource reservations/locks, session data, exports, logs,
temp files, TLS cert *files* (host-specific), the SQLite db file itself,
and live process state.
"""

import base64
import enum
import hashlib
import json
import os
import platform
import secrets as _secrets
import time
from datetime import date, datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from .branding import PRODUCT_DISPLAY_NAME
from .extensions import db
from .install_identity import BACKUP_FILE_PREFIX
from .storage import portable_object_key

SECRET_KEY = 'secret.key'

FORMAT_VERSION = 2
MAGIC = b"TOBK"
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024  # aligned with MAX_CONTENT_LENGTH
MAX_HEADER_BYTES = 64 * 1024
MAX_PAYLOAD_BYTES = 64 * 1024 * 1024
MAX_ROWS_PER_SECTION = 100_000
# scrypt parameters — stored in the header; these defaults are the
# interactive-login strength recommended by RFC 7914-era guidance
# (n=2^15, r=8, p=1 ⇒ ~32 MiB, <1s on modest hardware).
SCRYPT_N, SCRYPT_R, SCRYPT_P, SCRYPT_LEN = 2 ** 15, 8, 1, 32
MIN_PASSPHRASE = 12
SETUP_TOKEN_TTL = 3600          # one-time fresh-install token lifetime
STAGE_TTL = 1800                # staged restore file lifetime
REAUTH_WINDOW = 300             # recent-auth window for sensitive actions
CORRUPT_TM_FILE_PAYLOAD = "corrupt TM file payload"

# Logical object-key columns carried in TM backup sections. Restore is a
# supported cross-platform migration boundary, so legacy Windows separator
# spellings are canonicalized here even though pre-fix archives remain valid.
TM_STORAGE_KEY_FIELDS = {
    "tm_attachments": ("storage_path",),
    "tm_generated_documents": ("storage_path",),
    "tm_baselines": ("storage_path",),
    "tm_storage_deletions": ("storage_path",),
    "tm_storage_migration_items": ("source_key", "target_key"),
}
CORRUPT_BACKUP_FORMAT_VERSION = "corrupt backup format version"


class BackupError(RuntimeError):
    pass


# ---------------------------------------------------------------- tables --

TM_MODEL_MODULES = (
    "models", "assign_models", "attachment_models", "exec_models",
    "ers_models", "issue_models", "extension_models", "xml_models",
    "baseline_models", "storage_models", "repo_models", "template_models",
    "watch_models", "adoption_models", "api_models", "document_models",
    "intake_models", "copy_models", "link_models",
)


def _tm_models():
    """Every Drumlin table in foreign-key-safe insert order.

    The model list deliberately comes from SQLAlchemy's metadata instead of
    being a second hand-maintained table catalogue: a future TM migration
    cannot silently fall outside backup scope merely because this module was
    not edited in the same commit. Missing mappings or an unsortable graph
    fail backup creation loudly rather than writing a partial archive.
    """
    import importlib
    # Core tables are part of the same SQLAlchemy metadata and are referenced
    # by TM ownership/token foreign keys. Importing them first also makes the
    # catalogue robust when a maintenance path probes it outside a request.
    importlib.import_module("testorchestrator.models")
    importlib.import_module("testorchestrator.execution")
    for module in TM_MODEL_MODULES:
        importlib.import_module(f"testorchestrator.tm.{module}")
    model_by_table = {}
    for mapper in db.Model.registry.mappers:
        table = getattr(mapper.class_, "__table__", None)
        if table is not None and table.name.startswith("tm_"):
            model_by_table[table.name] = mapper.class_
    try:
        tables = [table for table in db.metadata.sorted_tables
                  if table.name.startswith("tm_")]
    except Exception as exc:
        raise BackupError(f"TM backup dependency graph is not restorable: {exc}") from exc
    ordered = []
    missing_classes = []
    for table in tables:
        model = model_by_table.get(table.name)
        if model is None:
            missing_classes.append(table.name)
        else:
            ordered.append((table.name, model))
    unmapped = sorted(set(model_by_table) - {table.name for table in tables})
    if missing_classes or unmapped:
        names = sorted(missing_classes + unmapped)
        raise BackupError(
            "TM backup table catalogue is incomplete: " + ", ".join(names))
    return ordered


def _config_models():
    """Restorable tables in FK-safe insert order (parents before children).
    Imported lazily so this module stays importable pre-app."""
    from . import execution as ex
    from .models import User
    from .settings import Setting
    core = [
        ("settings", Setting),
        ("users", User),
        ("projects", ex.Project),
        ("runners", ex.Runner),
        ("runtime_connections", ex.RuntimeConnection),
        ("git_bindings", ex.GitBinding),
        ("suites", ex.Suite),
        ("suite_entries", ex.SuiteEntry),
        ("plans", ex.Plan),
        ("plan_entries", ex.PlanEntry),
        ("releases", ex.Release),
        ("release_items", ex.ReleaseItem),
        ("schedules", ex.Schedule),
        ("secret_refs", ex.SecretRef),
    ]
    # TM tables depend on users but no core table depends on TM, so the
    # concatenation remains a valid global parent-before-child ordering.
    return core + _tm_models()


ALLOWED_FILES = (SECRET_KEY,)

EXCLUDED = [
    ("orchestrator executions/test_results/artifacts",
     "immutable evidence & run history — stays with the instance"),
    ("outbox_events/orchestrator import_sessions/resource_reservations",
     "live process state — meaningless on another host"),
    ("api_tokens/submit_tokens",
     "active bearer credentials are revoked or removed, never resurrected; "
     "TM token rows restore only as revoked history"),
    ("audit_events/audit_seals/audit_integrity_runs",
     "audit history and integrity evidence are never rewritten by a restore"),
    ("validation evidence tables",
     "validation evidence is immutable instance history and is never "
     "rewritten by a restore"),
    ("TLS certificate files, exports, logs, session data, locks",
     "host-specific or temporary — regenerated on the new host"),
]


def _cell(value):
    if isinstance(value, datetime):
        return {"__dt__": value.isoformat()}
    if isinstance(value, date):
        return {"__date__": value.isoformat()}
    if isinstance(value, enum.Enum):
        return {"__enum__": value.value}
    if isinstance(value, (bytes, bytearray)):
        return {"__b64__": base64.b64encode(bytes(value)).decode()}
    return value


def _restore_cell(value, col_type):
    if not isinstance(value, dict):
        return value
    if "__dt__" in value:
        return datetime.fromisoformat(value["__dt__"])
    if "__date__" in value:
        return date.fromisoformat(value["__date__"])
    if "__enum__" in value:
        return col_type.enum_class(value["__enum__"])
    if "__b64__" in value:
        return base64.b64decode(value["__b64__"])
    return value


def _hashable_json_value(value):
    try:
        hash(value)
        return value
    except TypeError:
        return json.dumps(value, sort_keys=True, default=str)


def _self_reference_columns(table) -> list[tuple[str, str]]:
    references = []
    for column in table.columns:
        for foreign_key in column.foreign_keys:
            if foreign_key.column.table is table:
                references.append(
                    (column.name, foreign_key.column.name))
    return references


def _primary_row_key(row, primary_columns):
    return tuple(_hashable_json_value(row.get(column.name))
                 for column in primary_columns)


def _visit_row_for_insert(row, references, target_rows, state, ordered,
                          primary_columns, table_name):
    key = _primary_row_key(row, primary_columns)
    if state.get(key) == "done":
        return
    if state.get(key) == "visiting":
        raise BackupError(f"self-referential cycle in section {table_name}")
    state[key] = "visiting"
    for column_name, target_name in references:
        parent_value = row.get(column_name)
        if parent_value is None:
            continue
        parent = target_rows[target_name].get(
            _hashable_json_value(parent_value))
        if parent is not None and _primary_row_key(parent, primary_columns) != key:
            _visit_row_for_insert(
                parent, references, target_rows, state, ordered,
                primary_columns, table_name)
    state[key] = "done"
    ordered.append(row)


def _sort_rows_for_insert(model, rows):
    """Topologically order rows inside self-referential tables.

    Suites and requirement groups are trees using non-guessable string ids.
    Database row iteration order is not a restoration contract, and copied or
    imported payloads may not physically store parents first. Child rows are
    therefore emitted after their same-table parent whenever such an edge is
    present; a genuine cycle cannot satisfy foreign keys and fails loudly.
    """
    table = model.__table__
    references = _self_reference_columns(table)
    if not references or len(rows) < 2:
        return rows
    primary_columns = list(table.primary_key.columns)
    target_rows = {}
    for _column_name, target_name in references:
        target_rows[target_name] = {
            _hashable_json_value(row.get(target_name)): row
            for row in rows
        }
    ordered, state = [], {}
    for row in rows:
        _visit_row_for_insert(
            row, references, target_rows, state, ordered,
            primary_columns, table.name)
    return ordered


def _row_dict(row):
    return {c.name: _cell(getattr(row, c.name)) for c in row.__table__.columns}


def _db_revision() -> str:
    # The revision probe runs inside a SAVEPOINT: when alembic_version
    # is absent (create_all harnesses, pre-migration installs) the error
    # rolls back only the savepoint. Without it PostgreSQL aborts the
    # whole outer transaction and every subsequent statement in the
    # backup request fails with InFailedSqlTransaction — sqlite never
    # exposed this because it has no abort-on-error transaction state.
    from sqlalchemy import text
    try:
        with db.session.begin_nested():
            row = db.session.execute(
                text("SELECT version_num FROM alembic_version")).first()
        return row[0] if row else "unknown"
    except Exception:
        return "unknown"


def _app_version(app) -> str:
    return str(app.config.get("RELEASE_METADATA", {}).get("version") or "dev")


def _fernet_key_path(app) -> Path:
    from .secrets_store import _key_path
    return _key_path(app)


# ---------------------------------------------------------- TM file payload --

def _tm_file_rows():
    """Live local-object rows whose bytes belong in the encrypted payload."""
    from .tm.attachment_models import TMAttachment
    from .tm.baseline_models import BASELINE_STORAGE_OBJECT, TMBaseline
    from .tm.document_models import TMGeneratedDocument
    rows = []
    attachments = TMAttachment.query.filter_by(file_state="stored").all()
    rows.extend((row, "attachment") for row in attachments)
    documents = TMGeneratedDocument.query.filter(
        TMGeneratedDocument.storage_path.isnot(None),
        TMGeneratedDocument.storage_path != "",
        TMGeneratedDocument.file_deleted.is_(False)).all()
    rows.extend((row, "document") for row in documents)
    baselines = TMBaseline.query.filter_by(
        storage_mode=BASELINE_STORAGE_OBJECT).filter(
        TMBaseline.storage_path != "").all()
    rows.extend((row, "baseline") for row in baselines)
    return rows


def _tm_file_key(purpose: str, object_id: str) -> str:
    safe_purpose = "".join(ch for ch in purpose if ch.isalnum())[:16]
    safe_object = "".join(ch for ch in object_id if ch.isalnum())[:64]
    if not safe_purpose or not safe_object:
        raise BackupError("invalid TM file payload identity")
    return f"tm/{safe_purpose}/{safe_object}"


def _read_tm_file_entry(row, purpose: str, ref: str):
    """Read and verify one local object, returning payload/manifest entries."""
    from .tm.storage_svc import open_object
    if not ref:
        raise BackupError(
            f"TM {purpose} {row.id} has no local storage reference")
    try:
        with open_object(row, purpose) as stream:
            raw = stream.read(MAX_PAYLOAD_BYTES + 1)
    except Exception as exc:
        raise BackupError(
            f"TM {purpose} {row.id} bytes are unreadable — backup refused "
            f"rather than writing incomplete data: {exc}") from exc
    actual_size = len(raw)
    actual_sha = hashlib.sha256(raw).hexdigest()
    expected_sha = getattr(row, "checksum_sha256", "") or ""
    expected_size = getattr(row, "size_bytes", None)
    if expected_sha and actual_sha != expected_sha:
        raise BackupError(
            f"TM {purpose} {row.id} checksum mismatch — backup refused")
    if expected_size is not None and int(expected_size) != actual_size:
        raise BackupError(
            f"TM {purpose} {row.id} size mismatch — backup refused")
    key = _tm_file_key(purpose, row.id)
    meta = {
        "purpose": purpose, "object_id": row.id,
        "storage_path": ref, "sha256": actual_sha,
        "size_bytes": actual_size,
    }
    entry = dict(meta)
    entry["data"] = base64.b64encode(raw).decode()
    return key, entry, meta


def collect_tm_files() -> tuple[dict, dict, dict]:
    """Read checksummed default-local TM object bytes for the backup.

    Only the product-data-directory pseudo-destination is embedded. External
    and separately mounted/object-store destinations remain the administrator's
    infrastructure backup responsibility (STO-10); their metadata and exact
    destination identity are still in the row sections and storage manifest.
    Missing or corrupt bytes fail the backup loudly — silently writing metadata
    without its content would recreate the data-loss class this format is meant
    to eliminate.
    """
    from .tm.storage_svc import LOCAL_DESTINATION
    entries, manifest = {}, {}
    external = []
    for row, purpose in _tm_file_rows():
        destination = (getattr(row, "storage_destination", "")
                       or LOCAL_DESTINATION)
        ref = getattr(row, "storage_path", "") or ""
        if destination != LOCAL_DESTINATION:
            external.append({"purpose": purpose, "object_id": row.id,
                             "destination": destination})
            continue
        key, entry, meta = _read_tm_file_entry(row, purpose, ref)
        entries[key] = entry
        manifest[key] = meta
    summary = {
        "embedded_count": len(entries),
        "embedded_bytes": sum(item["size_bytes"] for item in entries.values()),
        "not_embedded_count": len(external),
        "not_embedded": external[:100],
        "warning": ("Bytes for Arktos Drumlin files outside the default local "
                    "product data directory are not embedded; external object "
                    "storage and mounted destinations require filesystem or "
                    "object-store backup." if external else ""),
    }
    return entries, manifest, summary


# ------------------------------------------------------------- manifest ---

def section_counts() -> dict:
    """Live counts per section — powers the pre-download preview."""
    return {name: model.query.count() for name, model in _config_models()}


def tm_storage_manifest() -> dict:
    """Non-secret TM storage-destination configuration recorded in backups
    (STO-10). Credential values never appear — only the existing reference
    name — and external object storage carries an explicit operator warning."""
    tm_storage = {"configured": False}
    try:
        from .execution import ArtifactStore
        from .tm.storage_svc import LOCAL_DESTINATION, configured_destination
        from .tm.storage_svc import DATABASE_DESTINATION
        ids = {
            "attachments": configured_destination("attachment"),
            "documents": configured_destination("document"),
            "baselines": configured_destination("baseline"),
        }
        destinations = []
        external = False
        for destination_id in sorted(set(ids.values())):
            if destination_id == LOCAL_DESTINATION:
                destinations.append({"id": destination_id, "kind": "local",
                                      "location": "product data directory"})
                continue
            if destination_id == DATABASE_DESTINATION:
                # Database-resident baseline payloads are already inside the
                # row sections; there is no separate object destination to
                # describe or protect here.
                continue
            store = db.session.get(ArtifactStore, destination_id)
            if store is None:
                destinations.append({"id": destination_id, "kind": "missing",
                                      "location": "missing"})
                continue
            # Format v2 embeds bytes only for the default product-data local
            # pseudo-destination. Every separately configured destination —
            # mounted filesystem or object storage — requires infrastructure
            # protection outside this row-level archive.
            external = True
            cfg = dict(store.config())
            cfg.pop("credential", None)
            cfg.pop("secret", None)
            destinations.append({
                "id": store.id, "name": store.name, "kind": store.kind,
                "config": cfg,
                "credential_ref": store.credential_ref,
                "retired": bool(store.retired),
            })
        tm_storage = {
            "configured": True,
            "destinations": destinations,
            "selected": ids,
            "warning": ("Arktos Drumlin files outside the default local "
                        "product data directory are not embedded in this "
                        "archive; external object storage and mounted "
                        "destinations require filesystem backup, object "
                        "versioning or replication managed by the "
                        "administrator."
                        if external else ""),
        }
    except Exception as exc:
        tm_storage = {"configured": False,
                      "warning": f"TM storage configuration unreadable: {exc}"}
    return tm_storage


def _payload(app) -> dict:
    """Consistent snapshot: all config rows read inside ONE transaction,
    so a concurrent edit cannot produce a half-saved file."""
    sections, manifest_sections = {}, {}
    # The surrounding request already holds a transaction; pinning the
    # connection keeps every SELECT on the same snapshot.
    for name, model in _config_models():
        rows = _sort_rows_for_insert(
            model, [_row_dict(r) for r in model.query.all()])
        if len(rows) > MAX_ROWS_PER_SECTION:
            raise BackupError(f"section {name} exceeds row bound")
        blob = json.dumps(rows, sort_keys=True).encode()
        sections[name] = rows
        manifest_sections[name] = {
            "count": len(rows), "sha256": hashlib.sha256(blob).hexdigest()}
    files, manifest_files = {}, {}
    key_path = _fernet_key_path(app)
    if key_path.exists():
        raw = key_path.read_bytes()
        files[SECRET_KEY] = base64.b64encode(raw).decode()
        manifest_files[SECRET_KEY] = hashlib.sha256(raw).hexdigest()
    tm_storage = tm_storage_manifest()
    tm_files, manifest_tm_files, tm_file_summary = collect_tm_files()
    return {
        "manifest": {
            "format_version": FORMAT_VERSION,
            "app_version": _app_version(app),
            "db_revision": _db_revision(),
            "platform": f"{platform.system()}/{platform.machine()}",
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "sections": manifest_sections,
            "files": manifest_files,
            "tm_storage": tm_storage,
            "tm_files": manifest_tm_files,
            "tm_file_summary": tm_file_summary,
            "excluded": [{"items": i, "reason": r} for i, r in EXCLUDED],
        },
        "sections": sections,
        "files": files,
        "tm_files": tm_files,
    }


# ---------------------------------------------------------------- crypto --

def _derive(passphrase: str, kdf: dict) -> bytes:
    if kdf.get("name") != "scrypt":
        raise BackupError("unsupported KDF")
    return Scrypt(salt=base64.b64decode(kdf["salt"]), length=kdf["length"],
                  n=kdf["n"], r=kdf["r"], p=kdf["p"]).derive(
                      passphrase.encode())


def create_backup(app, passphrase: str) -> bytes:
    if len(passphrase) < MIN_PASSPHRASE:
        raise BackupError(f"passphrase must be ≥{MIN_PASSPHRASE} characters")
    payload_data = _payload(app)
    manifest = payload_data["manifest"]
    _validate_tm_section_completeness(payload_data, manifest)
    _validate_tm_file_completeness(payload_data, manifest)
    payload = json.dumps(payload_data, separators=(",", ":")).encode()
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise BackupError("payload exceeds size bound")
    salt, nonce = os.urandom(16), os.urandom(12)
    header = {
        "format_version": FORMAT_VERSION,
        "app_version": _app_version(app),
        "db_revision": _db_revision(),
        "platform": f"{platform.system()}/{platform.machine()}",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "kdf": {"name": "scrypt", "salt": base64.b64encode(salt).decode(),
                "n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P,
                "length": SCRYPT_LEN},
        "cipher": "AES-256-GCM",
        "nonce": base64.b64encode(nonce).decode(),
    }
    hbytes = json.dumps(header, separators=(",", ":")).encode()
    key = _derive(passphrase, header["kdf"])
    ct = AESGCM(key).encrypt(nonce, payload, hbytes)
    return MAGIC + len(hbytes).to_bytes(4, "little") + hbytes + ct


def parse_header(data: bytes) -> dict:
    if len(data) > MAX_ARCHIVE_BYTES:
        raise BackupError("file exceeds maximum size")
    if len(data) < 8 or data[:4] != MAGIC:
        raise BackupError(f"not an {PRODUCT_DISPLAY_NAME} backup file")
    hlen = int.from_bytes(data[4:8], "little")
    if hlen < 1 or hlen > MAX_HEADER_BYTES or 8 + hlen >= len(data):
        raise BackupError("corrupt header length")
    try:
        header = json.loads(data[8:8 + hlen])
    except ValueError:
        raise BackupError("corrupt header")
    if header.get("format_version", 0) > FORMAT_VERSION:
        raise BackupError(
            f"unsupported format version {header['format_version']} — this "
            f"application reads up to v{FORMAT_VERSION}; upgrade first")
    if header.get("cipher") != "AES-256-GCM":
        raise BackupError("unsupported cipher")
    header["_offset"] = 8 + hlen
    return header


def _validate_section_checksums(payload: dict, manifest: dict) -> None:
    sections = payload.get("sections", {})
    for name, meta in manifest.get("sections", {}).items():
        rows = sections.get(name)
        if rows is None:
            raise BackupError(f"manifest section {name} missing from payload")
        digest = hashlib.sha256(
            json.dumps(rows, sort_keys=True).encode()).hexdigest()
        if digest != meta["sha256"]:
            raise BackupError(f"checksum mismatch in section {name}")


def _validate_payload_file_names(payload: dict) -> None:
    for fname in payload.get("files", {}):
        if fname not in ALLOWED_FILES:
            raise BackupError(f"unexpected file entry {fname!r} in archive")


def _tm_file_entry_bytes(key: str, entry: dict) -> bytes:
    try:
        return base64.b64decode(entry.get("data", ""), validate=True)
    except (ValueError, TypeError):
        raise BackupError(f"corrupt TM file entry {key!r}") from None


def _tm_file_entry_matches_manifest(entry: dict, meta: dict) -> bool:
    fields = ("purpose", "object_id", "storage_path", "size_bytes", "sha256")
    return all(entry.get(field) == meta.get(field) for field in fields)


def _validate_tm_file_entries(payload: dict, manifest: dict) -> None:
    tm_entries = payload.get("tm_files", {})
    tm_manifest = manifest.get("tm_files", {})
    if not isinstance(tm_entries, dict) or not isinstance(tm_manifest, dict):
        raise BackupError(CORRUPT_TM_FILE_PAYLOAD)
    if set(tm_entries) != set(tm_manifest):
        raise BackupError("TM file manifest does not match the payload")
    for key, entry in tm_entries.items():
        meta = tm_manifest[key]
        if (not isinstance(key, str) or not isinstance(entry, dict)
                or not isinstance(meta, dict)):
            raise BackupError(CORRUPT_TM_FILE_PAYLOAD)
        if not key.startswith("tm/") or key.count("/") != 2:
            raise BackupError(f"unexpected TM file entry {key!r} in archive")
        raw = _tm_file_entry_bytes(key, entry)
        if not _tm_file_entry_matches_manifest(entry, meta):
            raise BackupError(f"TM file manifest mismatch in {key!r}")
        digest = hashlib.sha256(raw).hexdigest()
        if len(raw) != meta.get("size_bytes") or digest != meta.get("sha256"):
            raise BackupError(f"checksum mismatch in TM file entry {key!r}")


def _validate_tm_section_completeness(payload: dict, manifest: dict) -> None:
    try:
        format_version = int(manifest.get("format_version", 1))
    except (TypeError, ValueError):
        raise BackupError(CORRUPT_BACKUP_FORMAT_VERSION) from None
    if format_version < 2:
        return
    tm_names = {name for name, _model in _tm_models()}
    present = {name for name in tm_names
               if payload.get("sections", {}).get(name) is not None}
    if present != tm_names:
        _raise_incomplete_tm_sections(
            sorted(tm_names - present) or sorted(tm_names))


def _payload_section_rows(payload: dict, name: str) -> list:
    rows = payload.get("sections", {}).get(name) or []
    if not isinstance(rows, list):
        raise BackupError(f"corrupt section {name} in backup payload")
    return rows


def _row_uses_default_local_storage(row: dict) -> bool:
    return (row.get("storage_destination") or "local") == "local"


def _attachment_needs_file(row: dict) -> bool:
    return row.get("file_state") == "stored"


def _document_needs_file(row: dict) -> bool:
    return bool(row.get("storage_path")) and not row.get("file_deleted")


def _baseline_needs_file(row: dict) -> bool:
    return (row.get("storage_mode") == "object"
            and bool(row.get("storage_path")))


def _expected_tm_file_keys(payload: dict) -> set:
    """Local live object identities implied by the v2 row sections."""
    expected = set()
    predicates = (
        ("tm_attachments", "attachment", _attachment_needs_file),
        ("tm_generated_documents", "document", _document_needs_file),
        ("tm_baselines", "baseline", _baseline_needs_file),
    )
    for section, purpose, predicate in predicates:
        for row in _payload_section_rows(payload, section):
            if predicate(row) and _row_uses_default_local_storage(row):
                expected.add(_tm_file_key(purpose, row.get("id") or ""))
    return expected


def _validate_tm_file_completeness(payload: dict, manifest: dict) -> None:
    try:
        format_version = int(manifest.get("format_version", 1))
    except (TypeError, ValueError):
        raise BackupError(CORRUPT_BACKUP_FORMAT_VERSION) from None
    if format_version < 2:
        return
    actual = set(payload.get("tm_files") or {})
    expected = _expected_tm_file_keys(payload)
    if actual != expected:
        missing = sorted(expected - actual)
        unexpected = sorted(actual - expected)
        detail = []
        if missing:
            detail.append("missing " + ", ".join(missing[:5]))
        if unexpected:
            detail.append("unexpected " + ", ".join(unexpected[:5]))
        raise BackupError(
            "incomplete Test Management file payload — "
            + "; ".join(detail))


def _validate_tm_file_key_uniqueness(payload: dict) -> None:
    """Reject representation-only key collisions before restoring rows.

    Windows backups may spell the same logical object key with backslashes.
    Canonicalizing those spellings must never make two distinct metadata rows
    overwrite one another's bytes.
    """
    predicates = (
        ("tm_attachments", "attachment", _attachment_needs_file),
        ("tm_generated_documents", "document", _document_needs_file),
        ("tm_baselines", "baseline", _baseline_needs_file),
    )
    seen = {}
    for section, purpose, predicate in predicates:
        for row in _payload_section_rows(payload, section):
            if not (predicate(row) and _row_uses_default_local_storage(row)):
                continue
            canonical = portable_object_key(row.get("storage_path") or "")
            location = (purpose, canonical)
            if location in seen:
                raise BackupError(
                    "TM file entries collide at one portable storage "
                    f"location: {seen[location]!r} and {row.get('id')!r}")
            seen[location] = row.get("id") or ""


def decrypt_backup(data: bytes, passphrase: str) -> dict:
    """Authenticate + decrypt + verify per-section checksums."""
    header = parse_header(data)
    off = header.pop("_offset")
    hbytes = data[8:off]
    try:
        key = _derive(passphrase, header["kdf"])
        raw = AESGCM(key).decrypt(
            base64.b64decode(header["nonce"]), data[off:], hbytes)
    except (InvalidTag, ValueError):
        raise BackupError(
            "decryption failed — wrong passphrase or the file was modified")
    if len(raw) > MAX_PAYLOAD_BYTES:
        raise BackupError("payload exceeds size bound")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise BackupError("corrupt payload")
    manifest = payload.get("manifest", {})
    _validate_section_checksums(payload, manifest)
    _validate_payload_file_names(payload)
    _validate_tm_file_entries(payload, manifest)
    _validate_tm_section_completeness(payload, manifest)
    _validate_tm_file_completeness(payload, manifest)
    return payload


def backup_filename(app) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return (f"{BACKUP_FILE_PREFIX}-{_app_version(app)}-"
            f"{stamp}.tobackup")


# ------------------------------------------------------- maintenance flag --

def _maintenance_flag(app) -> Path:
    return Path(app.instance_path) / "MAINTENANCE"


def maintenance_active(app) -> bool:
    return _maintenance_flag(app).exists()


def _enter_maintenance(app, operation="settings-restore"):
    _maintenance_flag(app).write_text(json.dumps(
        {"since": datetime.now(timezone.utc).isoformat(),
         "operation": operation}))


def _exit_maintenance(app):
    _maintenance_flag(app).unlink(missing_ok=True)


# ------------------------------------------------------------ setup token --

def _setup_token_path(app) -> Path:
    return Path(app.instance_path) / ".restore-setup-token"


def unconfigured() -> bool:
    """True while first-run setup has not completed — the bootstrap admin
    row already exists by then, so user count is NOT the signal."""
    from . import settings as settings_mod
    return not settings_mod.setup_completed()


def ensure_setup_token(app) -> None:
    """One-time, local, time-limited authorize-restore credential for a
    fresh install (setup not yet completed). Written mode-0600 — only the
    local OS account running the installer can read it. Consumed on use
    and removed once setup completes."""
    try:
        if not unconfigured():
            _setup_token_path(app).unlink(missing_ok=True)
            return
    except Exception:
        return                       # db not migrated yet — first boot
    path = _setup_token_path(app)
    if path.exists():
        try:
            _, exp = path.read_text().strip().split("|", 1)
            if float(exp) > time.time():
                return               # still valid
        except ValueError:
            pass
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(f"{_secrets.token_urlsafe(32)}|{time.time() + SETUP_TOKEN_TTL}")


def check_setup_token(app, token: str) -> bool:
    path = _setup_token_path(app)
    if not token or not path.exists():
        return False
    try:
        stored, exp = path.read_text().strip().split("|", 1)
        return (float(exp) > time.time()
                and _secrets.compare_digest(stored, token))
    except ValueError:
        return False


def consume_setup_token(app) -> None:
    _setup_token_path(app).unlink(missing_ok=True)


# ---------------------------------------------------------------- staging --

def _staging_dir(app) -> Path:
    d = Path(app.instance_path) / "restore-staging"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def stage_backup(app, data: bytes) -> str:
    """Park the ENCRYPTED upload in a protected short-lived location —
    the plaintext payload never touches disk."""
    stage_id = _secrets.token_hex(16)
    path = _staging_dir(app) / f"{stage_id}.tobackup"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    return stage_id


def staged_path(app, stage_id: str) -> Path:
    if not stage_id or not all(c in "0123456789abcdef" for c in stage_id):
        raise BackupError("invalid staged id")
    path = _staging_dir(app) / f"{stage_id}.tobackup"
    if not path.exists():
        raise BackupError("staged backup expired — upload it again")
    if time.time() - path.stat().st_mtime > STAGE_TTL:
        path.unlink(missing_ok=True)
        raise BackupError("staged backup expired — upload it again")
    return path


def cleanup_staging(app) -> None:
    """Remove stale staged files — called at boot and on apply."""
    d = Path(app.instance_path) / "restore-staging"
    if not d.exists():
        return
    for p in d.glob("*.tobackup"):
        if time.time() - p.stat().st_mtime > STAGE_TTL:
            p.unlink(missing_ok=True)


# ----------------------------------------------------------------- apply --

def _rearm_schedule(row: dict, now: datetime) -> str:
    """Explicit in-flight/schedule handling: an enabled schedule whose
    fire time passed while the system was down is re-armed into the
    future — it never catch-up storms immediately after restore."""
    nxt = row.get("next_run_at")
    if not row.get("enabled") or not isinstance(nxt, dict):
        return ""
    when = datetime.fromisoformat(nxt["__dt__"])
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    if when > now:
        return ""
    if row.get("kind") == "interval" and row.get("interval_minutes"):
        from datetime import timedelta
        row["next_run_at"] = _cell(
            now + timedelta(minutes=row["interval_minutes"]))
        return "re-armed to next interval"
    row["enabled"] = False
    return "disabled — its single fire time passed during the outage"


def _validate_restore_mode(mode):
    if mode not in ("fresh", "replace"):
        raise BackupError("unknown restore mode")
    from .dbcompat import dialect_name
    if dialect_name() != "sqlite":
        raise BackupError(
            "restore is supported on the SQLite backend only — on "
            "PostgreSQL use database-native tooling (pg_dump/pg_restore) "
            "for backup and restore. Backup creation remains available; "
            "restore on foreign-key-enforcing backends is refused rather "
            "than risking a partially-applied transaction.")


def _require_active_admin(users):
    if not any((u.get("role") == "admin" or
                (isinstance(u.get("role"), dict) and
                 u["role"].get("__enum__") == "admin"))
               and u.get("is_active", True) for u in users):
        raise BackupError(
            "backup contains no active Administrator — refusing; a "
            "restore must leave at least one working admin. Break-glass: "
            "reinstall to bootstrap a fresh admin instead.")


def _restore_row_cells(raw_row, cols):
    return {key: _restore_cell(value, cols[key].type)
            for key, value in raw_row.items() if key in cols}


def _prepare_restored_row(name, raw_row, cols, now, report):
    clean = _restore_row_cells(raw_row, cols)
    for field in TM_STORAGE_KEY_FIELDS.get(name, ()):
        value = clean.get(field)
        if value:
            clean[field] = portable_object_key(value)
    if name == "schedules":
        note = _rearm_schedule(raw_row, now)
        if note:
            report["attention"].append(
                f"schedule {raw_row.get('name', '?')}: {note}")
            # re-arm already mutated raw_row — re-serialize
            clean = _restore_row_cells(raw_row, cols)
    if name == "users" and "timezone" in clean:
        # Older backups lack the key → model default UTC applies silently.
        # A present-but-invalid identifier warns and falls back safely.
        from .usertz import valid_zone
        if not valid_zone(clean.get("timezone") or ""):
            report["attention"].append(
                f"user {raw_row.get('username', '?')}: invalid time zone "
                f"{clean.get('timezone')!r} — reset to UTC")
            clean["timezone"] = "UTC"
    return clean


def _restore_section(name, model, rows, now, report):
    cols = {c.name: c for c in model.__table__.columns}
    if len(rows) > MAX_ROWS_PER_SECTION:
        raise BackupError(f"section {name} exceeds row bound")
    inserted = 0
    normalized_keys = 0
    key_fields = TM_STORAGE_KEY_FIELDS.get(name, ())
    for raw_row in _sort_rows_for_insert(model, rows):
        clean = _prepare_restored_row(name, raw_row, cols, now, report)
        normalized_keys += sum(
            1 for field in key_fields
            if raw_row.get(field) and clean.get(field) != raw_row.get(field))
        db.session.add(model(**clean))
        inserted += 1
    if normalized_keys:
        report["attention"].append(
            f"{name}: normalized {normalized_keys} legacy Windows storage "
            "key(s) to portable forward-slash form")
    report["restored"][name] = inserted


def _raise_incomplete_tm_sections(missing):
    raise BackupError(
        "incomplete Test Management backup payload — missing sections: "
        + ", ".join(missing))


def _prepare_tm_sections_for_restore(sections, mode: str, report,
                                    format_version: int):
    """Return sections with all-or-nothing TM semantics applied.

    v1 archives predate Drumlin backup coverage. On a fresh install their
    absent TM sections are simply empty. In replace mode, however, treating
    absence as empty would either wipe or orphan live TM rows while replacing
    users. The only safe compatible interpretation is to carry the target
    instance's current TM rows forward through the core-settings replacement.
    New v2 archives must contain the complete dynamic TM section set; a
    partial TM payload is refused before any table is touched.
    """
    tm_names = {name for name, _model in _tm_models()}
    present = {name for name in tm_names if sections.get(name) is not None}
    if format_version >= 2 and present != tm_names:
        _raise_incomplete_tm_sections(
            sorted(tm_names - present) or sorted(tm_names))
    if present and present != tm_names:
        _raise_incomplete_tm_sections(sorted(tm_names - present))
    if present or mode != "replace":
        return sections
    carried = dict(sections)
    carried_rows = 0
    for name, model in _tm_models():
        rows = [_row_dict(row) for row in model.query.all()]
        if len(rows) > MAX_ROWS_PER_SECTION:
            raise BackupError(f"current TM section {name} exceeds row bound")
        carried[name] = rows
        carried_rows += len(rows)
    if carried_rows:
        report["attention"].append(
            "backup predates Test Management coverage; existing Test "
            "Management rows on this instance were carried forward unchanged")
    return carried


def _delete_present_sections(sections):
    """Delete child rows before parents across the combined core+TM graph."""
    for name, model in reversed(_config_models()):
        if sections.get(name) is not None:
            model.query.delete()


def _restore_sections(sections, now, report):
    _delete_present_sections(sections)
    for name, model in _config_models():
        rows = sections.get(name)
        if rows is None:
            report["skipped"].append(f"{name}: absent in backup")
            continue
        _restore_section(name, model, rows, now, report)


def _validated_tm_file_entries(payload):
    entries = payload.get("tm_files") or {}
    if not isinstance(entries, dict):
        raise BackupError(CORRUPT_TM_FILE_PAYLOAD)
    return entries


def _safe_local_tm_file_path(purpose: str, ref: str) -> Path:
    from .tm.storage_svc import local_root
    root = local_root(purpose).resolve()
    path = (root / portable_object_key(ref)).resolve()
    if path != root and root not in path.parents:
        raise BackupError(f"TM {purpose} storage path escapes the local root")
    return path


def _write_tm_local_file(purpose: str, ref: str, raw: bytes) -> None:
    path = _safe_local_tm_file_path(purpose, ref)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / (".restore-" + _secrets.token_hex(8))
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        digest = hashlib.sha256()
        with open(path, "rb") as verify:
            for chunk in iter(lambda: verify.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != hashlib.sha256(raw).hexdigest():
            raise BackupError(
                f"restored TM {purpose} file verification failed")
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _tm_file_row_for_entry(key: str, entry: dict, models: dict):
    purpose = entry.get("purpose")
    model = models.get(purpose)
    object_id = entry.get("object_id")
    if model is None or not object_id:
        raise BackupError(f"corrupt TM file entry {key!r}")
    row = db.session.get(model, object_id)
    if row is None:
        raise BackupError(
            f"TM file entry {key!r} has no restored metadata row")
    return purpose, row


def _tm_file_entry_matches_row(key: str, entry: dict, row) -> None:
    from .tm.storage_svc import LOCAL_DESTINATION
    destination = (getattr(row, "storage_destination", "")
                   or LOCAL_DESTINATION)
    if destination != LOCAL_DESTINATION:
        raise BackupError(f"TM file entry {key!r} is not a local object")
    storage_matches = (
        portable_object_key(getattr(row, "storage_path", "") or "")
        == portable_object_key(entry.get("storage_path")))
    checksum_matches = ((getattr(row, "checksum_sha256", "") or "")
                        == entry.get("sha256"))
    if not storage_matches or not checksum_matches:
        raise BackupError(
            f"TM file entry {key!r} does not match its metadata row")


def _tm_file_bytes_for_row(key: str, entry: dict, row) -> bytes:
    raw = _tm_file_entry_bytes(key, entry)
    row_size = getattr(row, "size_bytes", None)
    if len(raw) != entry.get("size_bytes"):
        raise BackupError(f"corrupt TM file size in {key!r}")
    if hashlib.sha256(raw).hexdigest() != entry.get("sha256"):
        raise BackupError(f"checksum mismatch in TM file entry {key!r}")
    if row_size is not None and int(row_size) != len(raw):
        raise BackupError(
            f"TM file entry {key!r} size does not match its metadata row")
    return raw


def _restore_tm_files(payload, report):
    """Write embedded default-local TM object bytes after row validation.

    File writes are the final mutation before the database commit: any error
    rolls back row restoration. Keys are immutable content-identical object
    locations, so replacing an existing local file with the same archived bytes
    is idempotent. Files on external/mounted destinations are deliberately not
    synthesized here; their rows are restored and the operator warning remains.
    """
    from .tm.attachment_models import TMAttachment
    from .tm.baseline_models import TMBaseline
    from .tm.document_models import TMGeneratedDocument
    models = {"attachment": TMAttachment, "document": TMGeneratedDocument,
              "baseline": TMBaseline}
    # Validate and decode every entry before touching the filesystem. A
    # metadata/checksum failure therefore cannot leave a half-restored file
    # set behind the database rollback; only an actual I/O failure can still
    # occur during the subsequent write phase.
    pending = []
    canonical_locations = {}
    for key, entry in _validated_tm_file_entries(payload).items():
        purpose, row = _tm_file_row_for_entry(key, entry, models)
        _tm_file_entry_matches_row(key, entry, row)
        raw = _tm_file_bytes_for_row(key, entry, row)
        canonical_path = portable_object_key(row.storage_path)
        location = (purpose, canonical_path)
        if location in canonical_locations:
            raise BackupError(
                "TM file entries collide at one portable storage location: "
                f"{canonical_locations[location]!r} and {key!r}")
        canonical_locations[location] = key
        pending.append((purpose, canonical_path, raw))
    restored = {"count": 0, "bytes": 0}
    for purpose, storage_path, raw in pending:
        _write_tm_local_file(purpose, storage_path, raw)
        restored["count"] += 1
        restored["bytes"] += len(raw)
    if restored["count"]:
        report["restored"]["tm_local_files"] = restored["count"]
        report["attention"].append(
            f"restored {restored['count']} local Test Management file object(s) "
            f"({restored['bytes']} bytes)")


def _revoke_restored_environment(now):
    from . import execution as ex
    from .models import User
    for user in User.query.all():
        user.session_version += 1          # every restored session dies
    ex.ApiToken.query.update({ex.ApiToken.revoked_at: now})
    ex.SubmitToken.query.delete()
    ex.ResourceReservation.query.delete()
    from .tm.api_models import TMAPIToken
    # TM bearer tokens follow the same rule as Orchestrator tokens: rows are
    # restored for audit continuity, but every credential is revoked.
    TMAPIToken.query.filter(TMAPIToken.revoked_at.is_(None)).update(
        {TMAPIToken.revoked_at: now}, synchronize_session=False)
    for runner in ex.Runner.query.all():
        runner.health = "unknown"          # environment may differ →
        runner.check_status = "pending"    # needs verification, not
        runner.check_error = ""            # "healthy"
        runner.check_at = None


def _write_restored_secret_key(app, payload):
    key_b64 = payload.get("files", {}).get(SECRET_KEY)
    if not key_b64:
        return
    key_path = _fernet_key_path(app)
    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(base64.b64decode(key_b64))


def apply_restore(app, payload: dict, mode: str,
                  actor: str) -> dict:
    """Row-level restore in ONE transaction — evidence/history tables are
    never touched; a failure rolls everything back atomically."""
    _validate_restore_mode(mode)
    from .models import record_audit
    now = datetime.now(timezone.utc)
    report = {"restored": {}, "skipped": [], "attention": []}
    sections = dict(payload["sections"])
    valid_names = {n for n, _ in _config_models()}
    unknown = [n for n in sections if n not in valid_names]
    if unknown:
        report["skipped"].append(
            f"unrecognized sections ignored: {', '.join(unknown)}")
    _require_active_admin(sections.get("users", []))
    try:
        format_version = int(payload.get("manifest", {}).get("format_version", 1))
    except (TypeError, ValueError):
        raise BackupError(CORRUPT_BACKUP_FORMAT_VERSION) from None
    sections = _prepare_tm_sections_for_restore(
        sections, mode, report, format_version)
    if format_version >= 2:
        _validate_tm_file_completeness(payload, payload.get("manifest", {}))
        _validate_tm_file_key_uniqueness(payload)

    _enter_maintenance(app)
    try:
        _restore_sections(sections, now, report)
        _restore_tm_files(payload, report)
        _revoke_restored_environment(now)
        restore_event = record_audit(
            actor, "backup.restore_applied",
            f"mode={mode} sections={len(report['restored'])}", commit=False)
        # GX-VAL-07: persist the operator-facing restore evidence in the same
        # transaction as the restore and its audit event. Post-restore chain
        # verification is asynchronous and is attached when the scheduler runs.
        from .validation_svc import create_restore_report
        create_restore_report(payload, report, mode, actor, restore_event)
        db.session.commit()
    except Exception:
        db.session.rollback()
        _exit_maintenance(app)
        record_audit(actor, "backup.restore_failed", "rolled back")
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
        raise

    # secret.key last — only after the DB commit succeeded.
    _write_restored_secret_key(app, payload)
    try:
        from .audit_integrity import mark_restore_for_integrity_verification
        mark_restore_for_integrity_verification()
    except Exception:
        db.session.rollback()
    _exit_maintenance(app)
    return report


def safety_backup_dir(app) -> Path:
    """Pre-restore safety backups — same protection as normal backups
    (encrypted container, 0700 dir). Kept server-side for break-glass
    recovery; never plaintext."""
    d = Path(app.instance_path) / "backups"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def last_backup_info(app) -> dict:
    marker = Path(app.instance_path) / "last-backup.json"
    if marker.exists():
        try:
            return json.loads(marker.read_text())
        except ValueError:
            pass
    return {}


def record_backup_marker(app, actor: str, header: dict) -> None:
    fd = os.open(Path(app.instance_path) / "last-backup.json",
                 os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"created_utc": header["created_utc"],
                   "format_version": header["format_version"],
                   "app_version": header["app_version"],
                   "by": actor}, f)
