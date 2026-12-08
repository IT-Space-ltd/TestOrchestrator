"""S-G1 closure: preview tokens expire (10 min) and are bound to the
issuing admin session — a captured token is useless later or elsewhere."""
import time

import pytest

from testorchestrator.sso_mapping import (MappingError, issue_preview_token,
                                          verify_preview_token)

MAP = {"rules": [{"claim": "groups", "pattern": "admins", "role": "admin"}],
       "default_role": "viewer", "unmatched": "deny"}
CLAIMS = {"sub": "u1", "groups": ["admins"]}


def test_valid_token_accepted_within_window():
    tok = issue_preview_token(MAP, CLAIMS, session_id="sess-1")
    verify_preview_token(tok, MAP, CLAIMS, session_id="sess-1")


def test_expired_token_rejected():
    tok = issue_preview_token(MAP, CLAIMS, session_id="sess-1",
                              now=time.time() - 700)
    with pytest.raises(MappingError, match="expired"):
        verify_preview_token(tok, MAP, CLAIMS, session_id="sess-1")


def test_token_from_other_session_rejected():
    tok = issue_preview_token(MAP, CLAIMS, session_id="sess-1")
    with pytest.raises(MappingError, match="session"):
        verify_preview_token(tok, MAP, CLAIMS, session_id="sess-2")


def test_token_missing_session_binding_rejected():
    tok = issue_preview_token(MAP, CLAIMS, session_id="sess-1")
    with pytest.raises(MappingError):
        verify_preview_token(tok, MAP, CLAIMS, session_id="")


def test_tampered_expiry_rejected():
    tok = issue_preview_token(MAP, CLAIMS, session_id="sess-1")
    parts = tok.split(".", 1)
    forged = f"{int(time.time()) + 99999}.{parts[1]}"
    with pytest.raises(MappingError):
        verify_preview_token(forged, MAP, CLAIMS, session_id="sess-1")
