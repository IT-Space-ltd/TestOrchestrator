"""Small database-dialect compatibility helpers.

These helpers keep the application honest while SQLite remains the default and
PostgreSQL support is being prepared.  They do not add a PostgreSQL driver or
claim live PostgreSQL verification; they make the dialect-specific SQL and
boundary values explicit so the same product code has a portable shape.
"""

from datetime import timezone

from sqlalchemy import cast, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import make_url

from .extensions import db

POSTGRES_LOCK_SQLSTATES = {"40001", "40P01", "55P03"}


def dialect_name() -> str:
    """Current SQLAlchemy dialect name, defaulting to sqlite outside a live app."""
    try:
        return db.engine.dialect.name
    except Exception:
        return "sqlite"


def json_text(column, *path, coalesce_empty=True):
    """Extract text from a JSON-document text column for SQLite/PostgreSQL.

    The schema intentionally stores snapshot JSON as text for migration
    portability. SQLite can use ``json_extract`` directly. PostgreSQL first
    casts the validated JSON document to JSONB and then uses ``->``/``->>``.
    Empty strings are treated as empty objects before the cast because legacy
    rows must not make an entire report query fail.
    """
    if not path:
        raise ValueError("json path required")
    if dialect_name() == "postgresql":
        expr = cast(func.coalesce(func.nullif(column, ""), "{}"), JSONB)
        for part in path[:-1]:
            expr = expr.op("->")(str(part))
        expr = expr.op("->>")(str(path[-1]))
    else:
        expr = func.json_extract(column, "$." + ".".join(str(p) for p in path))
    return func.coalesce(expr, "") if coalesce_empty else expr


def datetime_bound(value):
    """Return a UTC datetime suitable as a SQL bind for the current dialect.

    SQLAlchemy's SQLite DATETIME type stores values without tzinfo even when
    the column is declared ``timezone=True``; PostgreSQL ``timestamptz`` should
    receive an aware instant. Naive values are treated as UTC, matching the
    product's storage convention.
    """
    if value is None:
        return None
    aware = (value.astimezone(timezone.utc) if value.tzinfo is not None
             else value.replace(tzinfo=timezone.utc))
    if dialect_name() == "sqlite":
        return aware.replace(tzinfo=None)
    return aware


def is_lock_contention_error(exc) -> bool:
    """Whether an OperationalError represents transient lock contention.

    SQLite reports locked/busy text. PostgreSQL reports SQLSTATEs for
    serialization failure, deadlock, and lock-not-available. Other database
    errors must remain visible and must not be swallowed as a busy retry.
    """
    orig = getattr(exc, "orig", exc)
    sqlstate = (getattr(orig, "sqlstate", None) or
                getattr(orig, "pgcode", None) or
                getattr(exc, "sqlstate", None))
    if sqlstate in POSTGRES_LOCK_SQLSTATES:
        return True
    text = str(exc).lower()
    return any(marker in text for marker in (
        "database is locked", "database table is locked",
        "database is busy", "deadlock detected",
        "could not obtain lock", "serialization failure"))


def sqlite_database_path(uri: str):
    """Filesystem path for a SQLite SQLAlchemy URI, or None for other DBs.

    ``sqlalchemy.engine.make_url`` handles the three/four-slash forms and
    percent decoding; string replacement does not. ``:memory:`` has no backup
    file and returns None.
    """
    try:
        url = make_url(str(uri or ""))
    except Exception:
        return None
    if not url.drivername.startswith("sqlite"):
        return None
    database = url.database or ""
    if not database or database == ":memory:":
        return None
    from pathlib import Path
    return Path(database)


def _force_pg_session_tz_utc(dbapi_connection, _connection_record):
    """Pin PostgreSQL sessions to UTC at connect time.

    psycopg returns ``timestamptz`` values in the *session* time zone, and
    SQL-side ``extract``/``date_trunc`` bucketing uses it too. The product's
    storage invariant is naive-UTC wallclock semantics (SQLite behaviour), so
    a non-UTC session zone shifts both read representations and aggregation
    results. Pinning the session to UTC keeps PostgreSQL aligned with that
    invariant. Non-PostgreSQL drivers are untouched.
    """
    module = type(dbapi_connection).__module__
    if not module.startswith(("psycopg", "pg8000")):
        return
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("SET TIME ZONE 'UTC'")
    finally:
        cursor.close()
    # psycopg runs an implicit transaction and SQLAlchemy rolls back after
    # connect, which undoes the SET. Committing makes the pin durable.
    try:
        dbapi_connection.commit()
    except Exception:
        pass


def install_postgres_session_handling():
    """Register the UTC session pin on all SQLAlchemy engines (idempotent)."""
    from sqlalchemy import event
    from sqlalchemy.engine import Engine
    if not event.contains(Engine, "connect", _force_pg_session_tz_utc):
        event.listen(Engine, "connect", _force_pg_session_tz_utc)


install_postgres_session_handling()
