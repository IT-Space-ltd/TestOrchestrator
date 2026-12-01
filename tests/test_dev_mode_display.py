"""Running-commit / dev-mode display (owner item): in a source checkout
the UI must show the ACTUAL running commit and a dev-mode flag; the
static packaged stamp alone cannot be trusted in dev."""
from testorchestrator.extensions import db as _db
from testorchestrator.models import Role, User


def test_about_shows_running_commit_in_source_tree(tmp_path):
    from tests.conftest import make_app
    app = make_app(tmp_path)  # tests run from the repo checkout — .git exists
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
    r = c.get("/about")
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "development mode" in body
    assert "Running commit" in body
    # the commit shown is the repo's real head
    import subprocess
    head = subprocess.run(["git", "rev-parse", "--short=8", "HEAD"],
                          capture_output=True, text=True).stdout.strip()
    assert head in body


def test_no_dev_badge_without_git_tree(tmp_path):
    """Packaged installs ship no .git — no dev badge, unchanged behavior."""
    from testorchestrator import create_app
    from unittest.mock import patch
    from pathlib import Path
    real_exists = Path.exists

    def fake_exists(self):
        if self.name == ".git":
            return False
        return real_exists(self)

    with patch.object(Path, "exists", fake_exists):
        from tests.conftest import make_app
        app = make_app(tmp_path)
    meta = app.config["RELEASE_METADATA"]
    assert not meta.get("dev_mode"), \
        "production payload shape must stay byte-identical"
