"""Database administrator workflow surface.

The owner-required PostgreSQL workflow is staged and restart-bound: configure/
test, Alembic initialization, separate migration, verification and explicit
activation. These tests pin the visible contract and the credential boundary;
live PostgreSQL behavior is covered separately.
"""
import json

from testorchestrator.extensions import db as _db
from testorchestrator.models import Role, User
from testorchestrator import pgmigrate
import pytest


@pytest.fixture(autouse=True)
def isolate_pg_migration_state(monkeypatch, tmp_path):
    monkeypatch.setattr(pgmigrate, "state_path",
                        lambda app: tmp_path / "pg-state.json")


def _admin_client(tmp_path):
    from tests.conftest import make_app
    app = make_app(tmp_path)
    with app.app_context():
        _db.create_all()
        u = User(username="admin", display_name="a", role=Role.ADMIN,
                 must_change_password=False)
        u.set_password("x" * 12)
        _db.session.add(u)
        _db.session.commit()
    c = app.test_client()
    c.post("/login", data={"username": "admin", "password": "x" * 12},
           follow_redirects=True)
    return c


def test_database_page_shows_staged_postgresql_workflow(tmp_path):
    c = _admin_client(tmp_path)
    r = c.get("/system/database")
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "sqlite" in body
    assert "PostgreSQL connection and schema preparation" in body
    assert "Migrate SQLite data to PostgreSQL" in body
    assert "Initialize PostgreSQL tables through Alembic" in body
    assert "Verification and explicit activation" not in body  # hidden before migration
    assert "restart-bound" in body
    assert "never silently overwrites" in body


def test_database_page_has_no_uncontrolled_backend_switcher(tmp_path):
    """Connection fields are allowed, but there is no free-form active-URI edit
    or instant live-switch control; activation is staged only after migration."""
    c = _admin_client(tmp_path)
    body = c.get("/system/database").get_data(as_text=True)
    assert 'name="database_uri"' not in body
    assert 'name="activate_now"' not in body
    assert "/system/database/postgresql/save" in body
    assert "/system/database/postgresql/test" in body
    assert "/system/database/postgresql/initialize" in body


def test_save_target_config_protects_password(tmp_path):
    c = _admin_client(tmp_path)
    r = c.post("/system/database/postgresql/save", data={
        "host": "pg.example", "port": "5432", "database": "to_target",
        "username": "to_user", "password": "super-secret-password",
        "sslmode": "require", "sslrootcert": "",
        "reason": "configure migration target",
    }, follow_redirects=True)
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "super-secret-password" not in body
    assert "postgresql+psycopg://to_user:***@pg.example:5432/to_target" in body

    # The metadata is in settings; the plaintext password is neither there nor
    # in the SecretRef ciphertext/metadata. The exact ciphertext bytes are not
    # predictable, but they must not equal or contain the plaintext as text.
    from testorchestrator import settings as settings_mod
    from testorchestrator.execution import SecretRef
    app = c.application
    with app.app_context():
        assert settings_mod.get("pg_target_host") == "pg.example"
        assert settings_mod.get("pg_target_database") == "to_target"
        row = SecretRef.query.filter_by(name="postgresql-target").one()
        assert b"super-secret-password" not in row.encrypted
        assert "super-secret-password" not in (row.meta_json or "")


def test_first_save_requires_password(tmp_path):
    c = _admin_client(tmp_path)
    r = c.post("/system/database/postgresql/save", data={
        "host": "pg.example", "port": "5432", "database": "to_target",
        "username": "to_user", "password": "", "sslmode": "require",
        "sslrootcert": "",
    }, follow_redirects=True)
    assert "password is required" in r.get_data(as_text=True)


def test_database_in_nav(tmp_path):
    c = _admin_client(tmp_path)
    body = c.get("/").get_data(as_text=True)
    assert "/system/database" in body
