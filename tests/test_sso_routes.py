"""SSO route integration — test client, network fully stubbed."""
import pytest
from unittest.mock import patch

from testorchestrator.extensions import db


@pytest.fixture(autouse=True)
def _ctx(app):
    with app.app_context():
        yield


@pytest.fixture()
def provider(app):
    from testorchestrator.sso import SsoProvider
    with app.app_context():
        p = SsoProvider(type="oidc", name="test-idp", enabled=True,
                        issuer="https://idp.example.com",
                        client_id="client-1", secret_ref="")
        db.session.add(p)
        db.session.commit()
        return p.id


DISCOVERY = {
    "issuer": "https://idp.example.com",
    "authorization_endpoint": "https://idp.example.com/auth",
    "token_endpoint": "https://idp.example.com/token",
    "jwks_uri": "https://idp.example.com/jwks",
}


class TestInitiate:
    def test_disabled_provider_404(self, client):
        resp = client.get("/login/sso/nonexistent")
        assert resp.status_code == 404

    def test_redirects_with_pkce_params(self, client, provider):
        with patch("testorchestrator.sso_routes.discover",
                   return_value=dict(DISCOVERY)):
            resp = client.get(f"/login/sso/{provider}")
        assert resp.status_code == 302
        loc = resp.headers["Location"]
        assert loc.startswith("https://idp.example.com/auth?")
        for needle in ("code_challenge=", "code_challenge_method=S256",
                       "state=", "nonce=", "response_type=code"):
            assert needle in loc

    def test_unknown_provider_404(self, client, provider):
        resp = client.get("/login/sso/does-not-exist")
        assert resp.status_code == 404


class TestCallback:
    def _initiate(self, client, provider):
        with patch("testorchestrator.sso_routes.discover",
                   return_value=dict(DISCOVERY)):
            client.get(f"/login/sso/{provider}")

    def test_missing_pending_400(self, client):
        resp = client.get("/login/sso/callback?code=x&state=y")
        assert resp.status_code == 400

    def test_idp_error_401(self, client, provider):
        self._initiate(client, provider)
        with patch("testorchestrator.sso_routes.discover",
                   return_value=dict(DISCOVERY)):
            resp = client.get("/login/sso/callback?error=access_denied")
        assert resp.status_code == 401

    def test_state_mismatch_rejected_no_user_created(self, client, provider):
        self._initiate(client, provider)
        from testorchestrator.models import User
        before = User.query.count()
        claims = {"iss": "https://idp.example.com", "sub": "u1",
                  "aud": "client-1", "nonce": "x"}
        with patch("testorchestrator.sso_routes.discover",
                   return_value=dict(DISCOVERY)), \
             patch("testorchestrator.sso_routes.exchange_code",
                   return_value={"id_token": "tok"}), \
             patch("testorchestrator.sso_routes.fetch_jwks",
                   return_value={"keys": []}), \
             patch("testorchestrator.sso_routes.verify_id_token",
                   return_value=claims):
            resp = client.get("/login/sso/callback?code=c&state=forged")
        assert resp.status_code == 401
        assert User.query.count() == before  # no provisioning on failure

    def test_valid_flow_provisions_and_logs_in(self, client, provider):
        self._initiate(client, provider)
        # extract the state the initiation stored: replay the redirect
        with patch("testorchestrator.sso_routes.discover",
                   return_value=dict(DISCOVERY)):
            r = client.get(f"/login/sso/{provider}")
        from urllib.parse import parse_qs, urlparse
        qs = parse_qs(urlparse(r.headers["Location"]).query)
        state = qs["state"][0]
        # nonce is server-side only; the claims must carry the SAME one —
        # pull it from the session via a test trick: valid flow needs the
        # real nonce, so patch verify_callback's inputs by using the real
        # session values through the client transaction
        with client.session_transaction() as sess:
            nonce = sess["sso_pending"]["nonce"]
        claims = {"iss": "https://idp.example.com", "sub": "u-new",
                  "aud": "client-1", "nonce": nonce,
                  "email": "new@example.com", "name": "New User"}
        with patch("testorchestrator.sso_routes.discover",
                   return_value=dict(DISCOVERY)), \
             patch("testorchestrator.sso_routes.exchange_code",
                   return_value={"id_token": "tok"}), \
             patch("testorchestrator.sso_routes.fetch_jwks",
                   return_value={"keys": []}), \
             patch("testorchestrator.sso_routes.verify_id_token",
                   return_value=claims):
            resp = client.get(f"/login/sso/callback?code=c&state={state}")
        assert resp.status_code == 302
        from testorchestrator.models import User
        assert User.query.filter_by(username="New User").first() is not None


class TestCallbackSecurityFixtures:
    """Owner-required callback rejection fixtures: invalid state, nonce and
    issuer must produce NO authenticated session and NO partial provisioning.
    Network fully stubbed — these are controlled fixtures, not live-IdP proof."""

    def _setup_pending(self, client, provider):
        with patch("testorchestrator.sso_routes.discover",
                   return_value=dict(DISCOVERY)):
            r = client.get(f"/login/sso/{provider}")
        from urllib.parse import parse_qs, urlparse
        qs = parse_qs(urlparse(r.headers["Location"]).query)
        state = qs["state"][0]
        with client.session_transaction() as sess:
            nonce = sess["sso_pending"]["nonce"]
        return state, nonce

    def _attempt(self, client, state, claims):
        with patch("testorchestrator.sso_routes.discover",
                   return_value=dict(DISCOVERY)), \
             patch("testorchestrator.sso_routes.exchange_code",
                   return_value={"id_token": "tok"}), \
             patch("testorchestrator.sso_routes.fetch_jwks",
                   return_value={"keys": []}), \
             patch("testorchestrator.sso_routes.verify_id_token",
                   return_value=claims):
            return client.get(f"/login/sso/callback?code=c&state={state}",
                              follow_redirects=False)

    def _assert_rejected_cleanly(self, client, resp, users_before):
        from testorchestrator.models import User
        assert resp.status_code == 401
        assert User.query.count() == users_before, \
            "rejected callback must not partially provision a user"
        # no authenticated session: a protected route must redirect to login
        r = client.get("/projects")
        assert r.status_code in (302, 401, 403)
        assert "/login" in (r.headers.get("Location") or "") or \
            r.status_code in (401, 403)

    def test_nonce_mismatch_rejected(self, client, provider):
        state, _nonce = self._setup_pending(client, provider)
        from testorchestrator.models import User
        before = User.query.count()
        claims = {"iss": "https://idp.example.com", "sub": "u1",
                  "aud": "client-1", "nonce": "wrong-nonce"}
        resp = self._attempt(client, state, claims)
        self._assert_rejected_cleanly(client, resp, before)

    def test_issuer_mismatch_rejected(self, client, provider):
        state, nonce = self._setup_pending(client, provider)
        from testorchestrator.models import User
        before = User.query.count()
        claims = {"iss": "https://evil.example.com", "sub": "u1",
                  "aud": "client-1", "nonce": nonce}
        resp = self._attempt(client, state, claims)
        self._assert_rejected_cleanly(client, resp, before)

    def test_missing_subject_rejected(self, client, provider):
        state, nonce = self._setup_pending(client, provider)
        from testorchestrator.models import User
        before = User.query.count()
        claims = {"iss": "https://idp.example.com", "aud": "client-1",
                  "nonce": nonce}  # no sub
        resp = self._attempt(client, state, claims)
        self._assert_rejected_cleanly(client, resp, before)

    def test_state_mismatch_rejected_with_fixture(self, client, provider):
        _state, nonce = self._setup_pending(client, provider)
        from testorchestrator.models import User
        before = User.query.count()
        claims = {"iss": "https://idp.example.com", "sub": "u1",
                  "aud": "client-1", "nonce": nonce}
        resp = self._attempt(client, "forged-state", claims)
        self._assert_rejected_cleanly(client, resp, before)

    def test_repeat_login_links_same_account_no_duplicate(self, client, provider):
        """Successful identity linkage: first login provisions, second login
        with the same issuer+subject lands on the SAME account — count stays 1."""
        from testorchestrator.models import User
        from testorchestrator.sso import ExternalIdentity

        def one_round():
            state, nonce = self._setup_pending(client, provider)
            claims = {"iss": "https://idp.example.com", "sub": "stable-sub",
                      "aud": "client-1", "nonce": nonce,
                      "email": "repeat@example.com", "name": "Repeat User"}
            return self._attempt(client, state, claims)

        r1 = one_round()
        assert r1.status_code == 302
        count_after_first = User.query.count()
        client.get("/logout", follow_redirects=True)
        r2 = one_round()
        assert r2.status_code == 302
        assert User.query.count() == count_after_first, \
            "repeat login must never duplicate-provision"
        assert ExternalIdentity.query.filter_by(
            issuer="https://idp.example.com", subject="stable-sub").count() == 1
