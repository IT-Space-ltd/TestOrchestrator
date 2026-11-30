"""SSO slice-1 schema foundation — external identity linkage."""
import pytest
from sqlalchemy.exc import IntegrityError

from testorchestrator.extensions import db


@pytest.fixture(autouse=True)
def _ctx(app):
    with app.app_context():
        yield


def _user(username="sso-user"):
    from testorchestrator.models import User
    from testorchestrator.models import Role
    u = User(username=username, role=Role.TESTER)
    u.set_password("x")
    db.session.add(u)
    db.session.flush()
    return u


class TestExternalIdentity:
    def test_link_roundtrip(self):
        from testorchestrator.sso import ExternalIdentity
        u = _user()
        ei = ExternalIdentity(user_id=u.id, issuer="https://login.example.com/",
                              subject="sub-123", email="u@example.com")
        db.session.add(ei)
        db.session.commit()
        assert u.external_identities[0].subject == "sub-123"

    def test_issuer_subject_unique(self):
        from testorchestrator.sso import ExternalIdentity
        u1, u2 = _user("sso-user"), _user("sso-user-2")
        db.session.add(ExternalIdentity(user_id=u1.id, issuer="iss", subject="s"))
        db.session.commit()
        db.session.add(ExternalIdentity(user_id=u2.id, issuer="iss", subject="s"))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

    def test_same_subject_different_issuer_allowed(self):
        from testorchestrator.sso import ExternalIdentity
        u = _user()
        db.session.add(ExternalIdentity(user_id=u.id, issuer="iss-a", subject="s"))
        db.session.add(ExternalIdentity(user_id=u.id, issuer="iss-b", subject="s"))
        db.session.commit()
        assert len(u.external_identities) == 2

    def test_cascade_delete_with_user(self):
        from testorchestrator.sso import ExternalIdentity
        u = _user()
        db.session.add(ExternalIdentity(user_id=u.id, issuer="iss", subject="s"))
        db.session.commit()
        db.session.delete(u)
        db.session.commit()
        assert ExternalIdentity.query.count() == 0
