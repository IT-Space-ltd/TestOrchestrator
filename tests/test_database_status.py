"""Database status page — owner-visible discoverability fix. Read-only,
honest: shows the active backend, redacts secrets, explains migration
and restart requirements, and must NOT offer a runtime backend switch."""
from testorchestrator.extensions import db as _db
from testorchestrator.models import Role, User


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


def test_database_page_shows_active_backend(tmp_path):
    c = _admin_client(tmp_path)
    r = c.get("/system/database")
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "sqlite" in body  # default backend visible
    assert "postgresql+psycopg://" in body  # documented setup path
    assert "restart" in body.lower()
    assert "migration" in body.lower()


def test_database_page_has_no_backend_switcher(tmp_path):
    """The page must not contain any control that changes the backend —
    a silent switch bypasses migration checks by design refusal."""
    c = _admin_client(tmp_path)
    body = c.get("/system/database").get_data(as_text=True)
    assert 'name="database_uri"' not in body
    # no form posts to any database-mutating endpoint at all
    import re
    posts = re.findall(r'<form[^>]*database[^>]*method=.post', body, re.I)
    assert not posts, 'no backend-mutating form may exist on the page'
    assert 'TO_DATABASE_URI' in body  # documented env-based path instead


def test_database_in_nav(tmp_path):
    c = _admin_client(tmp_path)
    body = c.get("/").get_data(as_text=True)
    assert "/system/database" in body
