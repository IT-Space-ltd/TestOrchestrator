"""Downgrade guard — refuse to install older binaries over newer data.

The installer's in-place upgrade design relies on alembic migrations
only ever moving forward. Installing an older payload over a newer
database silently strands the schema in a state the older code was
never written against (recorded as a rehearsal finding, 2026-11-30:
the 2.7.0 installer proceeded over a 2.8.0rc1 database without any
warning). This module is the guard: it compares the existing database's
alembic stamp against the installing payload's migration chain.

Semantics: the chain is every revision reachable walking down from all
of the payload's heads. A stamp inside the chain is same-version or
older data — the install proceeds (db-upgrade migrates forward). A
stamp outside the chain is newer-than-payload, foreign, or corrupt —
the install is refused unless the operator explicitly overrides, in
which case the warning is loud and recorded. A database that exists
but carries no alembic_version at all is unverifiable and refused by
default for the same reason.
"""
import os
import sqlite3
from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class Verdict(Enum):
    FRESH = "fresh"            # no database — nothing to protect
    CURRENT = "current"        # stamp == payload head
    UPGRADE = "upgrade"        # stamp is an ancestor of payload head
    DOWNGRADE = "downgrade"    # stamp outside the chain / unverifiable


@dataclass
class Assessment:
    verdict: Verdict
    stamp: str
    head: str
    chain: frozenset
    detail: str = ""


def _parse_down_revisions(re, down_line):
    if not down_line:
        return []
    d = down_line.split("=", 1)[1].strip()
    if d.startswith(("(", "[")):
        return re.findall(r"['\"](\w+)['\"]", d)
    if d in ("None", ""):
        return []
    m = re.search(r"['\"](\w+)['\"]", d)
    return [m.group(1)] if m else []


def _migration_revisions(re, migrations_dir):
    revs = {}
    for f in Path(migrations_dir).glob("versions/*.py"):
        try:
            body = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rev = re.search(r"^revision\s*=\s*['\"](\w+)['\"]", body, re.M)
        if not rev:
            continue
        down_line = next(
            (ln.strip() for ln in body.splitlines()
             if ln.strip().startswith("down_revision")), "")
        revs[rev.group(1)] = _parse_down_revisions(re, down_line)
    return revs


def _payload_chain(migrations_dir) -> tuple:
    """(head, set-of-all-revisions) from the payload migration scripts.

    Parsed directly from the script files rather than alembic's
    ScriptDirectory so the guard has no dependency on the target
    database driver stack being importable in the installer context.
    """
    import re
    revs = _migration_revisions(re, migrations_dir)
    if not revs:
        raise RuntimeError(
            f"no migration revisions found under {migrations_dir}")
    all_downs = {d for ds in revs.values() for d in ds}
    heads = sorted(r for r in revs if r not in all_downs)
    return heads, revs


def _read_stamp(db_path) -> str:
    """alembic_version stamp from a SQLite database file, or '' if the
    table/row does not exist. Raises nothing — unreadable files yield
    the unverifiable-empty stamp so the safe default applies."""
    try:
        db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            row = db.execute(
                "SELECT version_num FROM alembic_version LIMIT 1"
            ).fetchone()
            return row[0] if row else ""
        except sqlite3.Error:
            return ""
        finally:
            db.close()
    except sqlite3.Error:
        return ""


def assess(db_path, migrations_dir) -> Assessment:
    heads, revs = _payload_chain(migrations_dir)
    chain = frozenset(revs)
    head = heads[0] if len(heads) == 1 else ",".join(heads)
    if not os.path.exists(db_path):
        return Assessment(Verdict.FRESH, "", head, chain)
    stamp = _read_stamp(db_path)
    if not stamp:
        return Assessment(Verdict.DOWNGRADE, "", head, chain,
                          "database exists but carries no readable "
                          "alembic_version stamp — unverifiable")
    if stamp not in chain:
        return Assessment(Verdict.DOWNGRADE, stamp, head, chain,
                          f"database stamp {stamp!r} is not in the "
                          f"installing payload's migration chain — the "
                          f"data is newer than these binaries or foreign")
    if stamp in heads:
        return Assessment(Verdict.CURRENT, stamp, head, chain)
    return Assessment(Verdict.UPGRADE, stamp, head, chain)


class DowngradeRefused(RuntimeError):
    pass


def check_install_allowed(db_path, migrations_dir,
                          allow_downgrade: bool = False) -> Assessment:
    """The installer contract: raises DowngradeRefused unless the
    install may proceed. The override is loud — the caller prints the
    assessment detail regardless."""
    v = assess(db_path, migrations_dir)
    if v.verdict is Verdict.DOWNGRADE and not allow_downgrade:
        raise DowngradeRefused(
            "downgrade/unverifiable-state install refused: "
            + (v.detail or f"stamp {v.stamp!r} vs payload head {v.head!r}")
            + ". If you are certain the data is expendable or backed up, "
            "re-run with the explicit allow-downgrade override.")
    return v


# --- active-backend awareness (2026-12-04 acceptance finding) -------------
# The original guard inspected only the legacy SQLite artifact. On a
# PostgreSQL-backed install that file is stale or absent — absent meant
# verdict FRESH and the install proceeded with the ACTIVE database never
# checked. The decision the guard protects (payload replacement followed
# by forward-only migration) is unsafe in exactly that case: alembic
# would fail loudly only AFTER the payload was already replaced.

_PG_PROBE = (
    "import sys\n"
    "from urllib.parse import urlparse\n"
    "url = urlparse(sys.argv[1].replace('postgresql+psycopg://',"
    " 'postgresql://', 1))\n"
    "import psycopg\n"
    "conn = psycopg.connect(host=url.hostname, port=url.port or 5432,"
    " dbname=(url.path or '/').lstrip('/'), user=url.username,"
    " password=url.password or '',"
    " connect_timeout=10)\n"
    "cur = conn.cursor()\n"
    "cur.execute('SELECT version_num FROM alembic_version')\n"
    "row = cur.fetchone()\n"
    "print(row[0] if row else '')\n"
)


def _read_database_uri(data_dir):
    uri_file = os.path.join(str(data_dir), "database.uri")
    if not os.path.exists(uri_file):
        return "", ""
    try:
        return open(uri_file).read().strip(), ""
    except OSError as exc:
        return "", f"database.uri unreadable: {exc}"


def _probe_postgres_stamp(uri, venv_python):
    import subprocess
    if not venv_python or not os.path.exists(str(venv_python)):
        return ("postgresql", "",
                "active database is PostgreSQL but no existing payload "
                "venv python is available to query it — the active "
                "database revision is unverifiable")
    try:
        r = subprocess.run([str(venv_python), "-c", _PG_PROBE, uri],
                           capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        return ("postgresql", "",
                "active PostgreSQL database did not answer within "
                "timeout — revision unverifiable")
    if r.returncode != 0:
        # stderr may paraphrase connection detail; strip anything after
        # the first line and never echo the URI.
        err = (r.stderr or "").strip().splitlines()
        reason = err[-1][:120] if err else "probe failed"
        return ("postgresql", "",
                f"active PostgreSQL database unreachable or probe failed: "
                f"{reason}")
    return "postgresql", r.stdout.strip(), ""


def read_active_stamp(data_dir, venv_python):
    """Read the alembic stamp from the database the install ACTUALLY uses.

    Precedence: a database.uri naming PostgreSQL wins over the legacy
    SQLite artifact. Returns (backend, stamp, error). Never raises;
    failure to verify is data, and the caller must treat it as
    unverifiable — never as license to fall back to the stale artifact.
    Credentials are never included in the error text.
    """
    uri, error = _read_database_uri(data_dir)
    if error:
        return "unknown", "", error
    if uri.startswith("postgresql"):
        return _probe_postgres_stamp(uri, venv_python)
    if uri and not uri.startswith("sqlite"):
        return ("unknown", "",
                "database.uri names an unrecognized backend — refusing "
                "to guess")
    # SQLite (or no database.uri at all): the legacy artifact path.
    db_path = os.path.join(str(data_dir), "testorchestrator.db")
    if not os.path.exists(db_path):
        return ("sqlite", None, "")   # None = no database present
    return ("sqlite", _read_stamp(db_path), "")


def check_install_allowed_active(data_dir, migrations_dir, venv_python,
                                 allow_downgrade: bool = False) -> Assessment:
    """Active-backend-aware installer contract. Same verdict semantics as
    check_install_allowed, but the stamp comes from the database actually
    in use. An unreachable/unverifiable ACTIVE database is refused (no
    silent fallback); an explicit override remains loud."""
    backend, stamp, err = read_active_stamp(data_dir, venv_python)
    heads, revs = _payload_chain(migrations_dir)
    chain = frozenset(revs)
    head = heads[0] if len(heads) == 1 else ",".join(heads)
    if err:
        v = Assessment(Verdict.DOWNGRADE, "", head, chain,
                       f"{err} (backend: {backend})")
    elif stamp is None:
        v = Assessment(Verdict.FRESH, "", head, chain,
                       f"backend: {backend}")
    elif not stamp:
        v = Assessment(Verdict.DOWNGRADE, "", head, chain,
                       f"active {backend} database exists but carries no "
                       "readable alembic_version stamp — unverifiable")
    elif stamp not in chain:
        v = Assessment(Verdict.DOWNGRADE, stamp, head, chain,
                       f"active {backend} database stamp is not in the "
                       "installing payload's migration chain — the data "
                       "is newer than these binaries or foreign")
    elif stamp in heads:
        v = Assessment(Verdict.CURRENT, stamp, head, chain,
                       f"backend: {backend}")
    else:
        v = Assessment(Verdict.UPGRADE, stamp, head, chain,
                       f"backend: {backend}")
    if v.verdict is Verdict.DOWNGRADE and not allow_downgrade:
        raise DowngradeRefused(
            "downgrade/unverifiable-state install refused: "
            + (v.detail or "")
            + ". If you are certain the data is expendable or backed up, "
            "re-run with the explicit allow-downgrade override.")
    return v
