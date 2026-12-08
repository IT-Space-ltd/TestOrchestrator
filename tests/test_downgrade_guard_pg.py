"""Downgrade guard active-backend awareness — regression for the 2026-12-04
acceptance finding: on a PostgreSQL-backed install the guard inspected only
the legacy SQLite artifact; when that artifact was absent the verdict was
FRESH and the install proceeded with the ACTIVE database never checked.
"""
import os
import stat
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from testorchestrator import downgrade_guard as dg  # noqa: E402


def _migrations(tmp_path):
    """Minimal two-revision migration chain."""
    mig = tmp_path / "migrations" / "versions"
    mig.mkdir(parents=True)
    (mig / "0001_base.py").write_text(
        "revision = '0001'\ndown_revision = None\n")
    (mig / "0002_next.py").write_text(
        "revision = '0002'\ndown_revision = '0001'\n")
    return tmp_path / "migrations"


def _fake_python(tmp_path, stdout="", rc=0):
    """A fake 'venv python' emitting controlled probe output."""
    fake = tmp_path / "fake-python"
    fake.write_text(f"#!/bin/sh\nprintf '%s' '{stdout}'\nexit {rc}\n")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP)
    return fake


def _pg_data_dir(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "database.uri").write_text(
        "postgresql+psycopg://u:p@10.0.0.1:5432/accdb")
    return data


def test_pg_stamp_in_chain_allows_upgrade(tmp_path):
    mig = _migrations(tmp_path)
    data = _pg_data_dir(tmp_path)
    fake = _fake_python(tmp_path, stdout="0001\n")
    v = dg.check_install_allowed_active(data, mig, venv_python=fake)
    assert v.verdict is dg.Verdict.UPGRADE
    assert "postgresql" in (v.detail or "")


def test_pg_newer_stamp_refused(tmp_path):
    mig = _migrations(tmp_path)
    data = _pg_data_dir(tmp_path)
    fake = _fake_python(tmp_path, stdout="9999-newer\n")
    with pytest.raises(dg.DowngradeRefused):
        dg.check_install_allowed_active(data, mig, venv_python=fake)


def test_pg_unreachable_refused_no_sqlite_fallback(tmp_path):
    """The core regression: a stale/absent SQLite artifact must never make
    an unverifiable PostgreSQL backend read as safe."""
    mig = _migrations(tmp_path)
    data = _pg_data_dir(tmp_path)
    # probe exits nonzero — database unreachable; no sqlite file exists at
    # all, which the pre-fix guard read as FRESH (safe).
    fake = _fake_python(tmp_path, stdout="", rc=1)
    with pytest.raises(dg.DowngradeRefused) as excinfo:
        dg.check_install_allowed_active(data, mig, venv_python=fake)
    assert "postgresql" in str(excinfo.value).lower()


def test_pg_missing_probe_python_refused(tmp_path):
    mig = _migrations(tmp_path)
    data = _pg_data_dir(tmp_path)
    with pytest.raises(dg.DowngradeRefused):
        dg.check_install_allowed_active(
            data, mig, venv_python=tmp_path / "nonexistent-python")


def test_sqlite_still_assessed_without_pg(tmp_path):
    mig = _migrations(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    # no database.uri, no db file → FRESH
    v = dg.check_install_allowed_active(data, mig, venv_python=None)
    assert v.verdict is dg.Verdict.FRESH


def test_probe_error_never_contains_credentials(tmp_path):
    mig = _migrations(tmp_path)
    data = _pg_data_dir(tmp_path)
    fake = _fake_python(tmp_path, stdout="", rc=1)
    try:
        dg.check_install_allowed_active(data, mig, venv_python=fake)
        assert False, "must refuse"
    except dg.DowngradeRefused as e:
        assert "u:p@" not in str(e)
        assert "accdb" not in str(e) or "postgresql" in str(e).lower()
