"""SSO group/role mapping — evaluation + mandatory preview enforcement.

The mapping is a draft-then-confirm flow: an admin writes mapping rules,
evaluates them against sample claims in a PREVIEW, and only then may
save. Server-side enforcement: the save path requires the preview token
bound to the exact mapping payload — skipping the preview is impossible.
"""
import pytest

from testorchestrator.sso_mapping import (
    MappingError, evaluate_mapping, issue_preview_token,
    verify_preview_token)


MAPPING = {
    "groups_claim": "groups",
    "default_role": "tester",
    "unmatched": "default",          # default | deny
    "role_rules": [
        {"match": "admins", "role": "admin"},
        {"match": "qa-*", "role": "test_manager"},
    ],
}

CLAIMS = {"sub": "u1", "groups": ["engineering", "qa-eu"]}
ADMIN_CLAIMS = {"sub": "u2", "groups": ["admins"]}
NONE_CLAIMS = {"sub": "u3", "groups": ["unrelated"]}
NOGROUPS = {"sub": "u4"}


def test_wildcard_rule_matches():
    r = evaluate_mapping(MAPPING, CLAIMS)
    assert r.role == "test_manager"
    assert r.matched_rule == "qa-*"


def test_exact_rule_wins_first_ordered():
    r = evaluate_mapping(MAPPING, ADMIN_CLAIMS)
    assert r.role == "admin"


def test_unmatched_falls_to_default_role():
    r = evaluate_mapping(MAPPING, NONE_CLAIMS)
    assert r.role == "tester"
    assert r.matched_rule is None


def test_unmatched_deny_mode():
    m = dict(MAPPING, unmatched="deny")
    r = evaluate_mapping(m, NONE_CLAIMS)
    assert r.denied is True


def test_missing_groups_claim_is_unmatched_not_error():
    r = evaluate_mapping(MAPPING, NOGROUPS)
    assert r.role == "tester"
    assert "absent" in (r.note or "") or r.matched_rule is None


def test_invalid_role_in_rule_rejected():
    bad = {"groups_claim": "groups", "default_role": "NOPE",
           "role_rules": []}
    with pytest.raises(MappingError):
        evaluate_mapping(bad, CLAIMS)


def test_preview_token_roundtrip_and_binding():
    tok = issue_preview_token(MAPPING, CLAIMS, session_id="s1")
    # same mapping + claims verifies
    verify_preview_token(tok, MAPPING, CLAIMS, session_id="s1")
    # a DIFFERENT mapping must not verify — the preview is bound to
    # exactly what was shown to the admin
    with pytest.raises(MappingError):
        verify_preview_token(tok, dict(MAPPING, default_role="admin"),
                             CLAIMS, session_id="s1")


def test_token_tampering_rejected():
    tok = issue_preview_token(MAPPING, CLAIMS, session_id="s1")
    with pytest.raises(MappingError):
        verify_preview_token(tok + "x", MAPPING, CLAIMS, session_id="s1")
