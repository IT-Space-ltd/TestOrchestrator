"""OIDC flow unit tests — fully offline; network is injected."""
import pytest

from testorchestrator.oidc_flow import (OidcError, build_authorization_url,
                                        generate_nonce, generate_pkce,
                                        generate_state, verify_callback)


class TestPkce:
    def test_verifier_challenge_pair_valid(self):
        import base64, hashlib
        verifier, challenge = generate_pkce()
        digest = hashlib.sha256(verifier.encode()).digest()
        expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        assert challenge == expected
        assert 43 <= len(verifier) <= 128

    def test_unique_per_call(self):
        first_pkce, second_pkce = generate_pkce(), generate_pkce()
        first_state, second_state = generate_state(), generate_state()
        first_nonce, second_nonce = generate_nonce(), generate_nonce()
        assert first_pkce != second_pkce
        assert first_state != second_state
        assert first_nonce != second_nonce


class TestAuthorizationUrl:
    def test_contains_mandatory_params(self):
        url = build_authorization_url(
            "https://idp.example.com/authorize", "client-1",
            "https://sp.example.com/callback", "st", "no", "ch")
        for needle in ("response_type=code", "client_id=client-1",
                       "state=st", "nonce=no", "code_challenge=ch",
                       "code_challenge_method=S256"):
            assert needle in url

    def test_pkce_cannot_be_omitted(self):
        with pytest.raises(OidcError, match="PKCE"):
            build_authorization_url(
                "https://idp.example.com/authorize", "c",
                "https://sp/cb", "s", "n", "")


class TestVerifyCallback:
    CLAIMS = {"iss": "https://idp.example.com/", "sub": "user-123",
              "nonce": "the-nonce", "email": "u@example.com",
              "name": "User Example"}

    def test_valid_flow_accepted(self):
        ident = verify_callback("st", "st", "the-nonce", self.CLAIMS,
                                "https://idp.example.com/")
        assert ident.subject == "user-123"
        assert ident.email == "u@example.com"

    def test_state_mismatch_rejected(self):
        with pytest.raises(OidcError, match="state"):
            verify_callback("st", "forged", "the-nonce", self.CLAIMS,
                            "https://idp.example.com/")

    def test_empty_state_rejected(self):
        with pytest.raises(OidcError, match="state"):
            verify_callback("st", "", "the-nonce", self.CLAIMS,
                            "https://idp.example.com/")

    def test_nonce_mismatch_rejected(self):
        bad = dict(self.CLAIMS, nonce="wrong")
        with pytest.raises(OidcError, match="nonce"):
            verify_callback("st", "st", "the-nonce", bad,
                            "https://idp.example.com/")

    def test_issuer_mismatch_rejected(self):
        with pytest.raises(OidcError, match="issuer"):
            verify_callback("st", "st", "the-nonce", self.CLAIMS,
                            "https://other-idp.example.com/")

    def test_missing_subject_rejected(self):
        bad = {k: v for k, v in self.CLAIMS.items() if k != "sub"}
        with pytest.raises(OidcError, match="subject"):
            verify_callback("st", "st", "the-nonce", bad,
                            "https://idp.example.com/")

    def test_display_name_fallback(self):
        claims = dict(self.CLAIMS)
        del claims["name"]
        claims["preferred_username"] = "uexample"
        ident = verify_callback("st", "st", "the-nonce", claims,
                                "https://idp.example.com/")
        assert ident.display_name == "uexample"
