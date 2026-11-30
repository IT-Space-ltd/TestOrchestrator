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


def _payload_chain(migrations_dir) -> tuple:
    """(head, set-of-all-revisions) from the payload migration scripts.

    Parsed directly from the script files rather than alembic's
    ScriptDirectory so the guard has no dependency on the target
    database driver stack being importable in the installer context.
    """
    import re
    revs = {}
    for f in Path(migrations_dir).glob("versions/*.py"):
        try:
            body = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rev = re.search(r"^revision\s*=\s*['\"](\w+)['\"]", body, re.M)
        down = re.search(r"^down_revision\s*=\s*(.+)$", body, re.M)
        if not rev:
            continue
        downs = []
        if down:
            d = down.group(1).strip()
            if d.startswith(("(", "[")):
                downs = re.findall(r"['\"](\w+)['\"]", d)
            elif d not in ("None", ""):
                m = re.search(r"['\"](\w+)['\"]", d)
                if m:
                    downs = [m.group(1)]
        revs[rev.group(1)] = downs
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
