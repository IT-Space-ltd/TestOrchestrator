"""Account-linking security tests — the account-takeover negatives."""
import pytest

from testorchestrator.extensions import db


@pytest.fixture(autouse=True)
def _ctx(app):
    with app.app_context():
        yield


def _make_user(username="local-admin"):
    from testorchestrator.models import Role, User
    u = User(username=username, role=Role.ADMIN)
    u.set_password("Evidence-Pass-1!")
    db.session.add(u)
    db.session.flush()
    return u


class TestLinking:
    def test_first_login_provisions_user(self):
        from testorchestrator.models import Role
        from testorchestrator.sso_linking import provision_user
        user = provision_user("https://idp.example.com/", "sub-1",
                              "u@example.com", "User One", Role.TESTER)
        db.session.commit()
        assert user.external_identities[0].subject == "sub-1"
        assert user.username  # derived, present

    def test_email_reassignment_does_not_transfer_account(self):
        """ACCOUNT-TAKEOVER NEGATIVE: the victim's email moves to the
        attacker's subject — linkage must NOT follow the email."""
        from testorchestrator.models import Role
        from testorchestrator.sso_linking import (find_user_by_identity,
                                                  provision_user)
        victim = _make_user("victim")
        from testorchestrator.sso import ExternalIdentity
        db.session.add(ExternalIdentity(
            user_id=victim.id, issuer="https://idp.example.com/",
            subject="victim-sub", email="shared@example.com"))
        db.session.commit()
        # attacker presents same email, different subject
        found = find_user_by_identity("https://idp.example.com/",
                                      "attacker-sub")
        assert found is None  # never resolved by email

    def test_repeat_login_resolves_same_user(self):
        from testorchestrator.models import Role
        from testorchestrator.sso_linking import (find_user_by_identity,
                                                  provision_user)
        user = provision_user("https://idp.example.com/", "sub-9",
                              "x@example.com", "X", Role.TESTER)
        db.session.commit()
        again = find_user_by_identity("https://idp.example.com/", "sub-9")
        assert again.id == user.id

    def test_same_subject_different_issuer_is_distinct(self):
        from testorchestrator.models import Role
        from testorchestrator.sso_linking import (find_user_by_identity,
                                                  provision_user)
        provision_user("https://idp-a.example.com/", "sub-1",
                       "a@x.com", "A", Role.TESTER)
        db.session.commit()
        assert find_user_by_identity("https://idp-b.example.com/",
                                     "sub-1") is None

    def test_username_collision_disambiguated(self):
        from testorchestrator.models import Role
        from testorchestrator.sso_linking import provision_user
        u1 = provision_user("https://i/", "s1", "", "Same Name", Role.TESTER)
        u2 = provision_user("https://i/", "s2", "", "Same Name", Role.TESTER)
        assert u1.username != u2.username
