"""Regression: model-registration completeness (owner-visible defect —
the Operational Logs page 500'd on instances initialized via create_all
because logs.py was never imported by the app factory)."""
import sqlalchemy as sa

from testorchestrator.extensions import db as _db


def test_create_all_includes_operational_logs(tmp_path):
    """create_app must register every model with the shared metadata —
    independent of which test modules happen to import logs first."""
    from tests.conftest import make_app
    app = make_app(tmp_path)
    with app.app_context():
        _db.create_all()
        names = set(sa.inspect(_db.engine).get_table_names())
        assert "operational_logs" in names, \
            "create_all must produce operational_logs — the Operational " \
            "Logs page depends on it"
        assert "operational_logs" in _db.metadata.tables


def test_operational_logs_page_renders_on_fresh_instance(tmp_path):
    """End-to-end: the admin logs page must not 500 on a fresh
    create_all-initialized instance (the owner-visible failure)."""
    from tests.conftest import make_app
    app = make_app(tmp_path)
    with app.app_context():
        _db.create_all()
        import hashlib
        from testorchestrator.models import Role, User
        u = User(username="admin", display_name="a", role=Role.ADMIN,
                 must_change_password=False)
        u.set_password("x" * 12)
        _db.session.add(u)
        _db.session.commit()
    c = app.test_client()
    c.post("/login", data={"username": "admin", "password": "x" * 12},
           follow_redirects=True)
    r = c.get("/system/logs")
    assert r.status_code == 200, \
        f"operational logs page must render on a fresh instance (got {r.status_code})"
