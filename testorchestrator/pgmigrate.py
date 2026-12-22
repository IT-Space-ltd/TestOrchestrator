"""SQLite → PostgreSQL migration workflow.

The administrator UI and ``toctl migrate-to-pg`` share this module. The
workflow is deliberately staged:

1. configure/test a PostgreSQL target;
2. initialize an empty target through the Alembic migration chain;
3. copy SQLite data in dependency order inside one PostgreSQL transaction
   while SQLite is write-blocked and the application is in maintenance mode;
4. verify row counts before any activation;
5. activate explicitly by writing the restart-bound database URI file.

The SQLite source is never modified or deleted. A populated/incompatible
PostgreSQL target is never overwritten or destructively cleaned by this
module.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from flask import current_app
from sqlalchemy import Boolean, DateTime, Integer, LargeBinary, MetaData, create_engine, inspect, text
from sqlalchemy.engine import URL, make_url

from . import settings as settings_mod
from .dbcompat import sqlite_database_path
from .extensions import db

SELECT_COUNT_SQL = 'SELECT COUNT(*) FROM '

SECRET_REF = "postgresql-target"
STATE_FILE = "postgresql-migration-state.json"
ACTIVATION_FILE = "postgresql-activation-pending.json"
DATABASE_URI_FILE = "database.uri"
MIGRATION_LOCK = threading.Lock()
MIGRATION_THREAD: threading.Thread | None = None

SSLMODES = ("disable", "allow", "prefer", "require", "verify-ca", "verify-full")


class MigrationError(RuntimeError):
    pass


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def migrations_dir() -> str:
    import sys
    base = Path(getattr(sys, "_MEIPASS",
                        Path(__file__).resolve().parent.parent))
    return str(base / "migrations")


def migration_head() -> str:
    from alembic.config import Config as AlembicConfig
    from alembic.script import ScriptDirectory
    cfg = AlembicConfig(str(Path(migrations_dir()) / "alembic.ini"))
    cfg.set_main_option("script_location", migrations_dir())
    heads = ScriptDirectory.from_config(cfg).get_heads()
    if len(heads) != 1:
        raise MigrationError(
            "migration chain does not have exactly one head: " + ",".join(heads))
    return heads[0]


def state_path(app) -> Path:
    return Path(app.instance_path) / STATE_FILE


def database_uri_path(app) -> Path:
    return Path(
        os.environ.get("TO_DATABASE_URI_FILE",
                       str(Path(app.instance_path) / DATABASE_URI_FILE)))


def activation_path(app) -> Path:
    return Path(app.instance_path) / ACTIVATION_FILE


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, sort_keys=True)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def read_state(app) -> dict:
    try:
        return json.loads(state_path(app).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"phase": "not-configured", "progress": {}, "verification": {}}


def write_state(app, **updates) -> dict:
    state = read_state(app)
    state.update(updates)
    state["updated_at"] = _utcnow()
    _write_json(state_path(app), state)
    return state


def _target_settings() -> dict:
    keys = ("pg_target_host", "pg_target_port", "pg_target_database",
            "pg_target_username", "pg_target_sslmode", "pg_target_sslrootcert")
    return {key: settings_mod.get(key) for key in keys}


def configured_target() -> dict:
    return _target_settings()


def _validated_target_fields(form):
    host = (form.get("host") or "").strip()
    database = (form.get("database") or "").strip()
    username = (form.get("username") or "").strip()
    sslmode = (form.get("sslmode") or "require").strip()
    sslrootcert = (form.get("sslrootcert") or "").strip()
    try:
        port = int(form.get("port") or 5432)
    except (TypeError, ValueError):
        raise MigrationError("PostgreSQL port must be an integer")
    if not host or not database or not username:
        raise MigrationError("host, database and username are required")
    if port < 1 or port > 65535:
        raise MigrationError("PostgreSQL port must be between 1 and 65535")
    if sslmode not in SSLMODES:
        raise MigrationError("unsupported sslmode")
    return host, database, username, sslmode, sslrootcert, port


def _store_target_password(app, password, *, commit: bool = True):
    if password:
        from .secrets_store import store_secret
        store_secret(app, SECRET_REF, "database", password,
                     {"purpose": "PostgreSQL migration target"}, internal=True,
                     commit=commit)
        return
    # Saving connection metadata must not silently erase the credential.
    from .execution import SecretRef
    if SecretRef.query.filter_by(name=SECRET_REF).first() is None:
        raise MigrationError(
            "password is required the first time the target is saved")


def save_target_config(app, form, *, commit: bool = True) -> None:
    # Reconfiguring the target while a migration operation is unresolved
    # would rewrite the recovery state (operation id, progress, target
    # fingerprint) that interruption recovery, retry and abandon depend on
    # — the exact deadlock this guard prevents. Refuse with the supported
    # resolution paths instead of silently discarding recovery information.
    from .backup import maintenance_active
    if maintenance_active(app):
        raise MigrationError(
            "a migration or maintenance operation is still active; changing "
            "the target now would discard its recovery state. Resolve the "
            "operation first: activate and restart if migration completed, "
            "or abandon it explicitly to return to SQLite.")
    host, database, username, sslmode, sslrootcert, port = \
        _validated_target_fields(form)
    _store_target_password(app, form.get("password") or "", commit=commit)
    settings_mod.update({
        "pg_target_host": host,
        "pg_target_port": port,
        "pg_target_database": database,
        "pg_target_username": username,
        "pg_target_sslmode": sslmode,
        "pg_target_sslrootcert": sslrootcert,
    }, commit=commit)
    fp = target_fingerprint(app)
    write_state(app, phase="configured", target=redacted_target(app),
                target_fingerprint=fp, error="")


def target_url(app) -> URL:
    cfg = _target_settings()
    from .secrets_store import read_secret
    try:
        password = read_secret(app, SECRET_REF)
    except Exception as exc:
        raise MigrationError(str(exc)) from exc
    query = {}
    if cfg["pg_target_sslmode"]:
        query["sslmode"] = str(cfg["pg_target_sslmode"])
    if cfg["pg_target_sslrootcert"]:
        query["sslrootcert"] = str(cfg["pg_target_sslrootcert"])
    return URL.create(
        "postgresql+psycopg",
        username=str(cfg["pg_target_username"] or ""),
        password=password,
        host=str(cfg["pg_target_host"] or ""),
        port=int(cfg["pg_target_port"] or 5432),
        database=str(cfg["pg_target_database"] or ""),
        query=query,
    )


def target_uri(app) -> str:
    return target_url(app).render_as_string(hide_password=False)


def target_fingerprint(app) -> str:
    try:
        return hashlib.sha256(target_uri(app).encode()).hexdigest()
    except MigrationError:
        return ""


def redacted_target(app) -> str:
    try:
        return target_url(app).render_as_string(hide_password=True)
    except MigrationError:
        return ""


def _sanitize_error(exc: BaseException, secret: str = "") -> str:
    msg = str(exc)
    if secret:
        msg = msg.replace(secret, "***")
    return msg[:1200]


def _engine(uri: str):
    return create_engine(uri, pool_pre_ping=True, pool_recycle=1800)


def test_connection(app) -> dict:
    uri = target_uri(app)
    secret = target_url(app).password or ""
    try:
        engine = _engine(uri)
        try:
            with engine.connect() as conn:
                version = conn.execute(text("SELECT version()")).scalar_one()
                user = conn.execute(text("SELECT current_user")).scalar_one()
                database = conn.execute(text("SELECT current_database()")).scalar_one()
        finally:
            engine.dispose()
        result = {"ok": True, "version": version, "user": user,
                  "database": database}
        write_state(app, phase="tested", target=redacted_target(app),
                    target_fingerprint=target_fingerprint(app),
                    connection_test=result, error="")
        return result
    except Exception as exc:
        msg = _sanitize_error(exc, secret)
        write_state(app, phase="configured", target=redacted_target(app),
                    target_fingerprint=target_fingerprint(app),
                    connection_test={"ok": False}, error=msg)
        raise MigrationError(f"PostgreSQL connection failed: {msg}") from exc


def _target_shape(uri: str) -> dict:
    engine = _engine(uri)
    try:
        insp = inspect(engine)
        tables = sorted(insp.get_table_names())
        shape = {"tables": tables, "alembic_version": "",
                 "populated_tables": [], "empty": not tables}
        if "alembic_version" in tables:
            with engine.connect() as conn:
                rows = conn.execute(
                    text("SELECT version_num FROM alembic_version")).all()
                shape["alembic_version"] = rows[0][0] if len(rows) == 1 else "multiple"
                for table in tables:
                    if table == "alembic_version":
                        continue
                    count = conn.execute(text(
                        f'SELECT COUNT(*) FROM "{table.replace(chr(34), chr(34)*2)}"'
                    )).scalar_one()
                    if count:
                        shape["populated_tables"].append(table)
        elif tables:
            shape["unmanaged_tables"] = tables
        return shape
    finally:
        engine.dispose()


def initialize_schema(app) -> dict:
    """Initialize an empty target through Alembic — never create_all."""
    uri = target_uri(app)
    secret = target_url(app).password or ""
    try:
        shape = _target_shape(uri)
    except Exception as exc:
        msg = _sanitize_error(exc, secret)
        write_state(app, phase="tested", error=msg)
        raise MigrationError(f"cannot inspect PostgreSQL target: {msg}") from exc

    head = migration_head()
    if shape["alembic_version"] == head:
        if shape["populated_tables"]:
            raise MigrationError(
                "PostgreSQL target already contains application rows; refusing "
                "to overwrite or clean it. Provision a new empty database or "
                "inspect the existing target manually.")
        write_state(app, phase="initialized", target=redacted_target(app),
                    target_fingerprint=target_fingerprint(app),
                    alembic_head=head, error="")
        return {"already_initialized": True, "alembic_head": head}
    if shape["alembic_version"]:
        raise MigrationError(
            "PostgreSQL target has an incompatible or partial Alembic revision "
            f"({shape['alembic_version']!r}, expected {head!r}); refusing to "
            "overwrite it. Provision a new empty database.")
    if shape.get("unmanaged_tables"):
        raise MigrationError(
            "PostgreSQL target is not empty and is not managed by this "
            "application's Alembic chain; refusing to overwrite it.")
    if not shape["empty"]:
        raise MigrationError(
            "PostgreSQL target is not empty; refusing to overwrite it.")

    # Run the real application migration chain against a temporary application
    # configured for the target. This intentionally uses the same migrations as
    # every installation; create_all is never a substitute.
    from .config import Config
    from . import create_app

    class TargetConfig(Config):
        SQLALCHEMY_DATABASE_URI = uri
        SECRET_KEY = current_app.config.get("SECRET_KEY") or "migration-target"

    try:
        target_app = create_app(TargetConfig)
        with target_app.app_context():
            from flask_migrate import upgrade
            upgrade(directory=migrations_dir())
        verify = _target_shape(uri)
        if verify["alembic_version"] != head:
            raise MigrationError(
                "Alembic completed but the target revision is not the expected head")
        write_state(app, phase="initialized", target=redacted_target(app),
                    target_fingerprint=target_fingerprint(app),
                    alembic_head=head, error="")
        return {"already_initialized": False, "alembic_head": head}
    except MigrationError:
        raise
    except Exception as exc:
        msg = _sanitize_error(exc, secret)
        write_state(app, phase="tested", error=msg)
        raise MigrationError(f"PostgreSQL schema initialization failed: {msg}") from exc




def _write_operation_marker(dconn, dst_tables, operation_id: str) -> None:
    """Write the recovery binding marker in the settings-table JSON form."""
    if operation_id and "settings" in dst_tables:
        dconn.execute(text(
            'INSERT INTO settings ("key", "value") VALUES (:k, :v)'),
            {"k": "pg_migration_operation",
             "v": json.dumps(operation_id)})

def _source_rows(conn, table, chunk_size=500):
    result = conn.execute(table.select())
    while True:
        rows = result.fetchmany(chunk_size)
        if not rows:
            return
        yield [dict(row._mapping) for row in rows]


def _parse_datetime_value(value, column_name=None):
    if not isinstance(value, str):
        return value
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    if column_name is not None:
        raise MigrationError(
            f"cannot convert datetime value {value!r} in "
            f"column {column_name}")
    return value


def _adapt_value(value, target_column):
    if value is None:
        return None
    if isinstance(target_column.type, Boolean) and not isinstance(value, bool):
        return bool(value)
    if not isinstance(target_column.type, DateTime):
        return value
    value = _parse_datetime_value(value, target_column.name)
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _canonical_value(value, column_type) -> str:
    """Type-aware canonical serialization for cross-database content
    comparison. SQLite and PostgreSQL return different Python types for
    the same logical value (bool/int, datetime str/object, bytes); both
    sides are normalized through the TARGET column type so identical
    content hashes prove identical data, not identical driver behavior."""
    if value is None:
        return "\x00null"
    if isinstance(column_type, Boolean):
        if isinstance(value, str):
            value = value.strip().lower() in ("1", "true", "t", "yes")
        return "bool:" + ("1" if value else "0")
    if isinstance(column_type, DateTime):
        value = _parse_datetime_value(value)
        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return "ts:" + value.astimezone(timezone.utc).isoformat()
        return "ts-raw:" + str(value)
    if isinstance(value, bytes):
        return "bin:" + value.hex()
    if isinstance(value, str) and isinstance(column_type, LargeBinary):
        return "bin:" + value.encode().hex()
    return "val:" + str(value)


def _table_content_hash(conn, table, _dialect: str) -> str:
    """Order-independent-of-insert-order, deterministic content hash of one
    table: rows sorted by primary key, values canonically serialized by
    target column type. Any single-cell difference changes the hash."""
    import hashlib as _hl
    pk_cols = sorted(table.primary_key.columns, key=lambda c: c.name)
    # Columns are hashed in NAME order, not reflected order: alembic-built
    # PostgreSQL tables append later migration columns at the end while
    # create_all-built SQLite tables follow model order — identical content
    # must not hash differently because of DDL construction order.
    cols = sorted(table.columns, key=lambda c: c.name)
    order = ""
    if pk_cols:
        order = " ORDER BY " + ", ".join(
            '"' + c.name.replace('"', '""') + '"' for c in pk_cols)
    col_names = ", ".join('"' + c.name.replace('"', '""') + '"' for c in cols)
    qname = '"' + table.name.replace('"', '""') + '"'
    # The migration operation marker is target-only metadata, not source
    # content — it is verified separately (exact-match) during recovery and
    # must not break content equality of the settings table.
    where = ""
    if table.name == "settings":
        where = ' WHERE "key" != \'pg_migration_operation\''
    rows = conn.execute(text(f"SELECT {col_names} FROM {qname}{where}{order}"))
    h = _hl.sha256()
    for row in rows:
        mapping = row._mapping if hasattr(row, "_mapping") else row
        parts = []
        for c in cols:
            try:
                v = mapping[c.name]
            except (KeyError, TypeError):
                v = row[cols.index(c)]
            parts.append(_canonical_value(v, c.type))
        h.update("\x1f".join(parts).encode("utf-8", "surrogatepass"))
        h.update(b"\x1e")
    return h.hexdigest()


def content_integrity_check(_app, uri: str, tables: list | None = None) -> dict:
    """Compare per-table content hashes between the frozen SQLite source
    and the PostgreSQL target. This is the content-level integrity proof
    row counts cannot provide: identical counts say nothing about cell
    values. Returns {"checked": N, "mismatches": [...], "error": ""}."""
    src_engine = db.engine
    dst_engine = _engine(uri)
    src_meta = MetaData()
    dst_meta = MetaData()
    try:
        src_meta.reflect(bind=src_engine)
        dst_meta.reflect(bind=dst_engine)
    except Exception:
        dst_engine.dispose()
        raise
    names = tables or [t.name for t in dst_meta.sorted_tables
                       if t.name != "alembic_version"]
    mismatches = []
    checked = 0
    error = ""
    try:
        with src_engine.connect() as sconn, dst_engine.connect() as dconn:
            for name in names:
                if name not in src_meta.tables or name not in dst_meta.tables:
                    continue
                dst_table = dst_meta.tables[name]
                src_hash = _table_content_hash(sconn, src_meta.tables[name], "sqlite")
                dst_hash = _table_content_hash(dconn, dst_table, "postgresql")
                checked += 1
                if src_hash != dst_hash:
                    mismatches.append(name)
    except Exception as exc:
        error = _sanitize_error(exc)
    finally:
        dst_engine.dispose()
    return {"checked": checked, "mismatches": sorted(mismatches), "error": error}


def _quote_sqlite_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _count_source_rows(sconn, dst_tables):
    row_counts = {}
    total_rows = 0
    for dst_table in dst_tables:
        count = sconn.execute(
            text(SELECT_COUNT_SQL + _quote_sqlite_ident(dst_table.name))
        ).scalar_one()
        row_counts[dst_table.name] = {"source": count, "target": 0}
        total_rows += count
    return row_counts, total_rows


def _convert_batch(batch, dst_table):
    converted = []
    for row in batch:
        converted.append({
            col.name: _adapt_value(row.get(col.name), col)
            for col in dst_table.columns
            if col.name in row
        })
    return converted


def _copy_table(sconn, dconn, src_table, dst_table, index, total_tables,
                rows_copied, total_rows, progress_cb):
    progress_cb(table=dst_table.name, table_index=index,
                total_tables=total_tables, rows_copied=rows_copied,
                total_rows=total_rows)
    copied_here = 0
    for batch in _source_rows(sconn, src_table):
        converted = _convert_batch(batch, dst_table)
        if not converted:
            continue
        dconn.execute(dst_table.insert(), converted)
        copied_here += len(converted)
        rows_copied += len(converted)
        progress_cb(table=dst_table.name, table_index=index,
                    total_tables=total_tables,
                    rows_copied=rows_copied,
                    total_rows=total_rows)
    return copied_here, rows_copied


def _reset_integer_sequences(dconn, dst_tables):
    # Explicit integer sequences do not advance when ids are copied
    # verbatim; reset them before commit so post-cutover inserts work.
    for table in dst_tables:
        for col in table.columns:
            if not col.primary_key or not isinstance(col.type, Integer):
                continue
            seq = dconn.execute(
                text("SELECT pg_get_serial_sequence(:table_name, :col_name)"),
                {"table_name": table.name, "col_name": col.name}).scalar_one()
            if not seq:
                continue
            max_id = dconn.execute(
                text(f'SELECT MAX("{col.name}") FROM "{table.name}"')
            ).scalar_one()
            if max_id is not None:
                dconn.execute(
                    text("SELECT setval(:seq, :value, true)"),
                    {"seq": seq, "value": max_id})


def _verify_row_counts(row_counts):
    mismatches = {
        name: counts for name, counts in row_counts.items()
        if counts["source"] != counts["target"]
    }
    if mismatches:
        raise MigrationError(
            "row-count mismatch before commit: " + ", ".join(mismatches))


def _copy_all_tables(app, sconn, dconn, src_meta, dst_meta, dst_tables,
                     row_counts, total_rows, progress_cb):
    rows_copied = 0
    with dconn.begin():
        for index, dst_table in enumerate(dst_tables, start=1):
            copied, rows_copied = _copy_table(
                sconn, dconn, src_meta.tables[dst_table.name], dst_table,
                index, len(dst_tables), rows_copied, total_rows, progress_cb)
            row_counts[dst_table.name]["target"] = copied
        _reset_integer_sequences(dconn, dst_tables)
        # Operation binding marker: written inside the same transaction,
        # so its presence proves THIS copy operation committed.
        operation_id = read_state(app).get("operation_id", "")
        _write_operation_marker(dconn, dst_meta.tables, operation_id)
        _verify_row_counts(row_counts)
    return rows_copied


def _copy_data(app, uri: str, progress_cb) -> dict:
    """Copy all application tables, returning verification details.

    SQLite is locked with BEGIN IMMEDIATE for the whole copy. PostgreSQL receives
    all rows in one transaction, so failure or interruption rolls the target back
    instead of leaving a partially populated migration transaction.
    """
    source_uri = current_app.config["SQLALCHEMY_DATABASE_URI"]
    sqlite_path = sqlite_database_path(source_uri)
    if sqlite_path is None:
        raise MigrationError("migration source must be the active SQLite database")

    src_engine = db.engine
    dst_engine = _engine(uri)
    src_meta = MetaData()
    dst_meta = MetaData()
    try:
        src_meta.reflect(bind=src_engine)
        dst_meta.reflect(bind=dst_engine)
        dst_tables = [t for t in dst_meta.sorted_tables if t.name != "alembic_version"]
        missing = [t.name for t in dst_tables if t.name not in src_meta.tables]
        if missing:
            raise MigrationError("source is missing table(s): " + ", ".join(missing))

        # Acquire a SQLite write lock before the first data read. WAL readers can
        # still read, while writers are blocked for the duration.
        lock_conn = sqlite3.connect(str(sqlite_path), timeout=30)
        try:
            lock_conn.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            lock_conn.close()
            raise MigrationError(
                "cannot quiesce SQLite writes — another write transaction is active; "
                "retry after it finishes") from exc
    except Exception:
        dst_engine.dispose()
        raise

    try:
        with src_engine.connect() as sconn, dst_engine.connect() as dconn:
            # Count the complete frozen source before copying so progress has a
            # stable denominator. The SQLite write lock is already held.
            row_counts, total_rows = _count_source_rows(sconn, dst_tables)
            rows_copied = _copy_all_tables(
                app, sconn, dconn, src_meta, dst_meta, dst_tables,
                row_counts, total_rows, progress_cb)
        # Content-level integrity: row counts alone cannot detect wrong
        # cell content. Compare per-table content hashes while the SQLite
        # write lock still freezes the source.
        integrity = content_integrity_check(app, uri)
        verification = {
            "tables": row_counts,
            "table_count": len(dst_tables),
            "row_count": rows_copied,
            "mismatches": [],
            "foreign_keys": "enforced during dependent-order insert transaction",
            "content_integrity": integrity,
        }
        if integrity["mismatches"] or integrity["error"]:
            raise MigrationError(
                "content integrity verification failed: mismatched tables "
                + ", ".join(integrity["mismatches"])
                + ("; " + integrity["error"] if integrity["error"] else ""))
        lock_conn.commit()
        return verification
    except Exception:
        try:
            lock_conn.rollback()
        except sqlite3.Error:
            pass
        raise
    finally:
        lock_conn.close()
        dst_engine.dispose()


def _progress_writer(app):
    def write(**progress):
        write_state(app, progress=progress)
    return write


def _migration_worker(app, uri: str) -> None:
    from .backup import _enter_maintenance, _exit_maintenance
    secret = ""
    try:
        secret = make_url(uri).password or ""
    except Exception:
        pass
    try:
        with app.app_context():
            verification = _copy_data(app, uri, _progress_writer(app))
            write_state(app, phase="migrated", verification=verification,
                        progress={"rows_copied": verification["row_count"],
                                  "total_rows": verification["row_count"]},
                        error="")
            # Maintenance intentionally remains active: the SQLite source must
            # stay frozen until explicit activation or explicit abandonment.
    except Exception as exc:
        msg = _sanitize_error(exc, secret)
        with app.app_context():
            # The PostgreSQL transaction is rolled back by the context manager.
            # If an unexpected partial target is detected, keep maintenance on
            # and force review rather than silently retrying into it.
            partial = False
            try:
                shape = _target_shape(uri)
                partial = bool(shape.get("populated_tables"))
            except Exception:
                partial = False
            write_state(app, phase="failed", error=msg,
                        progress={}, target_partially_populated=partial)
            if not partial:
                _exit_maintenance(app)


def start_migration(app) -> None:
    global MIGRATION_THREAD
    if not str(current_app.config["SQLALCHEMY_DATABASE_URI"]).startswith("sqlite"):
        raise MigrationError("SQLite-to-PostgreSQL migration is only available while SQLite is active")
    state = read_state(app)
    if state.get("phase") != "initialized":
        raise MigrationError("initialize the PostgreSQL tables before migrating data")
    if state.get("target_fingerprint") != target_fingerprint(app):
        raise MigrationError("the saved target changed after initialization; re-test and re-initialize")
    with MIGRATION_LOCK:
        if MIGRATION_THREAD is not None and MIGRATION_THREAD.is_alive():
            raise MigrationError("a migration is already running")
        from .backup import maintenance_active, _enter_maintenance
        if maintenance_active(app):
            raise MigrationError("maintenance mode is already active; resolve the existing operation first")
        _enter_maintenance(app, operation="postgresql-migration")
        import uuid as _uuid
        write_state(app, phase="migrating", error="",
                    operation_id=_uuid.uuid4().hex,
                    progress={
                        "table": "starting", "table_index": 0,
                        "total_tables": 0, "rows_copied": 0, "total_rows": 0})
        thread = threading.Thread(
            target=_migration_worker, args=(app, target_uri(app)),
            name="postgresql-migration", daemon=True)
        MIGRATION_THREAD = thread
        thread.start()


def _table_counts(uri: str) -> dict:
    """Current row counts for application tables in a target database."""
    engine = _engine(uri)
    try:
        insp = inspect(engine)
        counts = {}
        with engine.connect() as conn:
            for table in insp.get_table_names():
                if table == "alembic_version":
                    continue
                quoted = '"' + table.replace('"', '""') + '"'
                # The migration operation marker is target-only metadata
                # written by the copy itself — never source content — so it
                # must not participate in row-count comparison either.
                if table == "settings":
                    counts[table] = conn.execute(text(
                        SELECT_COUNT_SQL + quoted +
                        " WHERE \"key\" != 'pg_migration_operation'")).scalar_one()
                else:
                    counts[table] = conn.execute(
                        text(SELECT_COUNT_SQL + quoted)).scalar_one()
        return counts
    finally:
        engine.dispose()


def _source_counts() -> dict:
    counts = {}
    for table in db.metadata.sorted_tables:
        counts[table.name] = db.session.query(table).count()
    return counts


def _operation_marker(app):
    engine = None
    try:
        engine = _engine(target_uri(app))
        with engine.connect() as conn:
            raw_marker = conn.execute(text(
                'SELECT "value" FROM settings WHERE "key" = :k'),
                {"k": "pg_migration_operation"}).scalar() or ""
            try:
                marker = json.loads(raw_marker)
                if not isinstance(marker, str):
                    marker = ""
            except (ValueError, TypeError):
                # Pre-repair builds wrote the raw token without JSON
                # encoding; accept that exact legacy form so recovery of
                # already-migrated targets still works.
                marker = raw_marker
        return marker
    except Exception:
        return ""
    finally:
        if engine is not None:
            engine.dispose()


def _write_marker_mismatch_recovery(app, comparison):
    write_state(
        app, phase="failed",
        error="migration interrupted; the target row counts match the source "
              "but the target carries no proof of belonging to this migration "
              "operation (missing or mismatched operation marker). Identical "
              "counts cannot establish same-content or same-operation — the "
              "target is preserved untouched and maintenance remains active "
              "until explicit review/abandonment.",
        verification={"tables": comparison, "mismatches": [],
                      "operation_marker": "absent-or-mismatched"},
        progress={}, target_partially_populated=True)


def _recover_count_matching_target(app, comparison, tables, target_total):
    # Marker match proves same-operation commit, NOT correct content — rows
    # may have been altered after the commit. Re-verify content against the
    # still-frozen source before activation becomes available.
    integrity = content_integrity_check(app, target_uri(app))
    if integrity["mismatches"] or integrity["error"]:
        write_state(
            app, phase="failed",
            error="migration recovery: operation marker matches but content "
                  "integrity verification failed"
                  + ((": " + integrity["error"]) if integrity["error"] else "")
                  + " — activation is refused; the target is preserved "
                    "untouched and maintenance remains active",
            verification={"tables": comparison, "mismatches": [],
                          "content_integrity": integrity,
                          "operation_marker": "matched-but-integrity-failed"},
            progress={}, target_partially_populated=True)
        return
    write_state(
        app, phase="migrated",
        verification={"tables": comparison, "table_count": len(tables),
                      "row_count": target_total, "mismatches": [],
                      "foreign_keys": "enforced during dependent-order insert transaction",
                      "content_integrity": integrity,
                      "recovered_after_interruption": True,
                      "operation_marker": "matched"},
        progress={}, error="")


def _recover_empty_interrupted_target(app):
    from .backup import _exit_maintenance
    write_state(
        app, phase="failed",
        error="migration interrupted before any target rows committed; the "
              "transaction rolled back and the operation can be retried",
        progress={}, target_partially_populated=False)
    _exit_maintenance(app)


def _write_count_mismatch_recovery(app, comparison):
    mismatches = {name: counts for name, counts in comparison.items()
                  if counts["source"] != counts["target"]}
    write_state(
        app, phase="failed",
        error="migration interrupted with a populated but count-mismatched "
              "target; the application did not clean it. Review manually or "
              "provision a new empty target, then abandon this operation to "
              "resume SQLite.",
        verification={"tables": comparison,
                      "mismatches": sorted(mismatches)},
        progress={}, target_partially_populated=True)


def recover_interrupted_migration(app) -> dict:
    """Classify a crashed/interrupted migration without destructive cleanup.

    PostgreSQL rolls back the uncommitted copy transaction when the process or
    connection dies. Therefore an empty-but-schema-ready target is safe to retry
    and maintenance can end. A fully count-matching target can only mean the
    transaction committed just before the crash; because maintenance kept SQLite
    frozen, that target is still valid and becomes activation-ready. Any partial
    or uninspectable target is left untouched with maintenance preserved until
    the administrator explicitly abandons it or provisions another target.
    """
    state = read_state(app)
    if state.get("phase") != "migrating":
        return state
    try:
        target_counts = _table_counts(target_uri(app))
    except Exception as exc:
        write_state(
            app, error="migration interrupted and the target could not be "
                       f"inspected ({_sanitize_error(exc)}); maintenance remains "
                       "active until explicit review/abandonment")
        return read_state(app)
    try:
        source_counts = _source_counts()
    except Exception:
        source_counts = {}
    tables = sorted(set(target_counts) | set(source_counts))
    comparison = {
        name: {"source": source_counts.get(name, 0),
               "target": target_counts.get(name, 0)}
        for name in tables
    }
    target_total = sum(target_counts.values())
    matches = bool(tables) and all(
        comparison[name]["source"] == comparison[name]["target"] for name in tables)
    # Count matches alone NEVER suffice: an unrelated database can coincide in
    # row counts, and identical counts say nothing about row content. The copy
    # writes a unique operation marker into the target inside the same
    # transaction, so only a target carrying THIS operation's marker can be
    # this migration's committed product.
    marker = _operation_marker(app)
    operation_id = read_state(app).get("operation_id", "")
    marker_ok = bool(operation_id) and marker == operation_id
    if matches and not marker_ok:
        _write_marker_mismatch_recovery(app, comparison)
        return read_state(app)
    if matches and marker_ok:
        _recover_count_matching_target(app, comparison, tables, target_total)
    elif target_total == 0:
        _recover_empty_interrupted_target(app)
    else:
        _write_count_mismatch_recovery(app, comparison)
    return read_state(app)


def migration_status(app) -> dict:
    state = read_state(app)
    with MIGRATION_LOCK:
        running = MIGRATION_THREAD is not None and MIGRATION_THREAD.is_alive()
    if state.get("phase") == "migrating" and not running:
        state = recover_interrupted_migration(app)
        running = False
    state["running"] = running
    return state


def activate(app) -> None:
    state = read_state(app)
    if state.get("phase") != "migrated":
        raise MigrationError("migration and verification must complete before activation")
    verification = state.get("verification") or {}
    if verification.get("mismatches"):
        raise MigrationError("verification mismatches prevent activation")
    integrity = verification.get("content_integrity") or {}
    if integrity.get("mismatches") or (
            not integrity and verification.get("operation_marker")):
        raise MigrationError(
            "content integrity verification absent or failed — activation refused")
    uri = target_uri(app)
    fingerprint = target_fingerprint(app)
    path = database_uri_path(app)
    _write_json(activation_path(app), {
        "target_fingerprint": fingerprint,
        "created_at": _utcnow(),
        "target": redacted_target(app),
    })
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(uri.strip() + "\n")
    os.chmod(path, 0o600)
    write_state(app, phase="activation-pending-restart", error="")
    from .models import record_audit
    record_audit("system", "database.postgresql_activation_staged",
                 redacted_target(app))
    db.session.commit()


def abandon(app) -> None:
    """Resume SQLite without touching the PostgreSQL target.

    If activation was staged but not yet restarted, remove the generated URI and
    pending marker so SQLite remains active. The target database itself is left
    exactly as-is; a later migration requires a new empty target or manual review.
    """
    state = read_state(app)
    if state.get("phase") not in {"migrated", "failed", "activation-pending-restart"}:
        raise MigrationError("no migration maintenance operation is waiting to be abandoned")
    if state.get("phase") == "activation-pending-restart":
        database_uri_path(app).unlink(missing_ok=True)
        activation_path(app).unlink(missing_ok=True)
    from .backup import _exit_maintenance
    _exit_maintenance(app)
    write_state(app, phase="abandoned", error="",
                note="SQLite remains active; PostgreSQL target was preserved unchanged")


def complete_activation_if_needed(app) -> None:
    """Clear maintenance after the restarted process is actually on PostgreSQL."""
    pending = activation_path(app)
    if not pending.exists():
        return
    try:
        payload = json.loads(pending.read_text(encoding="utf-8"))
    except ValueError:
        return
    uri = app.config["SQLALCHEMY_DATABASE_URI"]
    if not uri.startswith("postgresql"):
        return
    if hashlib.sha256(uri.encode()).hexdigest() != payload.get("target_fingerprint"):
        return
    pending.unlink(missing_ok=True)
    from .backup import _exit_maintenance
    _exit_maintenance(app)
    write_state(app, phase="active", activated_at=_utcnow(), error="")
