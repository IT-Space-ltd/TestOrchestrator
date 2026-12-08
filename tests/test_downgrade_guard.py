"""Downgrade guard — the installer must refuse to put older binaries
over newer data. Failing-test-first per repo convention.

Semantics: the payload's migration chain is the set of revisions
reachable walking down from every head. An existing database stamp
inside that set is an upgrade or same-version install (allowed);
anything else — newer-than-payload, foreign, corrupt — is a downgrade
or unverifiable state and must be refused unless explicitly overridden.
"""
import sqlite3

import pytest

from testorchestrator.downgrade_guard import (
    Verdict, assess, check_install_allowed)


MIGRATIONS = "migrations"


def _mkdb(path, stamp=None):
    db = sqlite3.connect(str(path))
    if stamp is not None:
        db.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        db.execute("INSERT INTO alembic_version (version_num) VALUES (?)", (stamp,))
        db.commit()
    db.close()


def test_fresh_install_no_database(tmp_path):
    v = assess(tmp_path / "testorchestrator.db", MIGRATIONS)
    assert v.verdict is Verdict.FRESH


def test_same_version_stamp_is_head(tmp_path):
    v0 = assess(tmp_path / "nonexistent.db", MIGRATIONS)
    p = tmp_path / "testorchestrator.db"
    _mkdb(p, v0.head)
    v = assess(p, MIGRATIONS)
    assert v.verdict is Verdict.CURRENT


def test_upgrade_path_stamp_in_chain(tmp_path):
    v0 = assess(tmp_path / "nonexistent.db", MIGRATIONS)
    assert len(v0.chain) > 10  # the real chain is deep
    # pick an ancestor deep in the chain — anything but the head
    ancestor = sorted(v0.chain - {v0.head})[0]
    p = tmp_path / "testorchestrator.db"
    _mkdb(p, ancestor)
    v = assess(p, MIGRATIONS)
    assert v.verdict is Verdict.UPGRADE


def test_downgrade_refused_unknown_newer_stamp(tmp_path):
    p = tmp_path / "testorchestrator.db"
    _mkdb(p, "zzz999notinchain")
    v = assess(p, MIGRATIONS)
    assert v.verdict is Verdict.DOWNGRADE
    with pytest.raises(Exception) as ei:
        check_install_allowed(p, MIGRATIONS)
    assert "downgrade" in str(ei.value).lower()


def test_database_without_version_table_refused(tmp_path):
    p = tmp_path / "testorchestrator.db"
    _mkdb(p, None)  # db exists, no alembic_version
    v = assess(p, MIGRATIONS)
    assert v.verdict is Verdict.DOWNGRADE  # unverifiable — safe default


def test_override_allows_with_warning(tmp_path):
    p = tmp_path / "testorchestrator.db"
    _mkdb(p, "zzz999notinchain")
    # must not raise when explicitly overridden
    check_install_allowed(p, MIGRATIONS, allow_downgrade=True)
