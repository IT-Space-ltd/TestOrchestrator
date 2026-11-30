"""OIDC client integration — offline with injected network."""
import pytest

from testorchestrator.oidc_client import (OidcClientError, discover,
                                          exchange_code, verify_id_token)

DISCOVERY = {
    "issuer": "https://idp.example.com",
    "authorization_endpoint": "https://idp.example.com/auth",
    "token_endpoint": "https://idp.example.com/token",
    "jwks_uri": "https://idp.example.com/jwks",
}


class TestDiscover:
    def test_valid_document(self):
        doc = discover("https://idp.example.com",
                       _fetch=lambda url, t: dict(DISCOVERY))
        assert doc["token_endpoint"] == DISCOVERY["token_endpoint"]

    def test_missing_endpoint_rejected(self):
        bad = {k: v for k, v in DISCOVERY.items() if k != "jwks_uri"}
        with pytest.raises(OidcClientError, match="jwks_uri"):
            discover("https://idp.example.com", _fetch=lambda u, t: bad)

    def test_issuer_mismatch_rejected(self):
        bad = dict(DISCOVERY, issuer="https://evil.example.com")
        with pytest.raises(OidcClientError, match="issuer"):
            discover("https://idp.example.com", _fetch=lambda u, t: bad)


class TestExchange:
    def test_pkce_verifier_included(self):
        seen = {}
        def post(url, data, t):
            seen.update(data)
            return {"id_token": "x", "access_token": "y"}
        exchange_code("https://idp.example.com/token", "code1", "cid",
                      "sec", "https://sp/cb", "verifier-1", _post=post)
        assert seen["code_verifier"] == "verifier-1"
        assert seen["grant_type"] == "authorization_code"

    def test_missing_verifier_rejected(self):
        with pytest.raises(OidcClientError, match="PKCE"):
            exchange_code("https://idp.example.com/token", "c", "cid",
                          "sec", "https://sp/cb", "", _post=lambda *a: {})


class TestVerifyIdToken:
    def _make_token(self, key, claims):
        from joserfc import jwt as jose_jwt
        return jose_jwt.encode({"alg": "RS256"}, claims, key)

    def _keypair(self):
        from joserfc.jwk import RSAKey
        key = RSAKey.generate_key(2048, {"kid": "k1"})
        return key

    def test_valid_token_accepted(self):
        key = self._keypair()
        claims = {"iss": "https://idp.example.com", "sub": "u1",
                  "aud": "client-1", "exp": 2000000000}
        token = self._make_token(key, claims)
        jwks = {"keys": [key.public_dict] if hasattr(key, 'public_dict') else []}
        # joserfc KeySet import shape: use as_dict
        from joserfc.jwk import KeySet
        ks = KeySet([key])
        jwks = ks.as_dict(private=False)
        out = verify_id_token(token, jwks, "https://idp.example.com",
                              "client-1")
        assert out["sub"] == "u1"

    def test_wrong_audience_rejected(self):
        key = self._keypair()
        claims = {"iss": "https://idp.example.com", "sub": "u1",
                  "aud": "someone-else", "exp": 2000000000}
        token = self._make_token(key, claims)
        from joserfc.jwk import KeySet
        jwks = KeySet([key]).as_dict(private=False)
        with pytest.raises(OidcClientError, match="audience"):
            verify_id_token(token, jwks, "https://idp.example.com",
                            "client-1")

    def test_tampered_signature_rejected(self):
        key = self._keypair()
        other = self._keypair()
        claims = {"iss": "https://idp.example.com", "sub": "u1",
                  "aud": "client-1", "exp": 2000000000}
        token = self._make_token(other, claims)  # signed by wrong key
        from joserfc.jwk import KeySet
        jwks = KeySet([key]).as_dict(private=False)
        with pytest.raises(OidcClientError, match="signature"):
            verify_id_token(token, jwks, "https://idp.example.com",
                            "client-1")
