import base64
import datetime
import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from testorchestrator import licensing
from testorchestrator.extensions import db

K = Ed25519PrivateKey.generate()
PUB = K.public_key().public_bytes(
    serialization.Encoding.PEM,
    serialization.PublicFormat.SubjectPublicKeyInfo)
ORIGINAL_USABLE = licensing.usable
NOW = datetime.datetime(2026, 6, 1, tzinfo=datetime.timezone.utc)
VALID_FROM = "2026-01-01T00:00:00+00:00"
VALID_UNTIL = "2027-01-01T00:00:00+00:00"


def _raw_code(payload, key=K):
    canon = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    sig = key.sign(canon)
    return ("TO1." + base64.urlsafe_b64encode(canon).decode().rstrip("=")
            + "." + base64.urlsafe_b64encode(sig).decode().rstrip("="))


def _payload(**overrides):
    payload = {
        "version": 1,
        "key_id": "test",
        "licence_id": "COV-1",
        "product": licensing.PRODUCT,
        "customer": "Coverage Holder",
        "valid_from": VALID_FROM,
        "valid_until": VALID_UNTIL,
    }
    payload.update(overrides)
    return payload


def _code(lid="COV-1", **overrides):
    return _raw_code(_payload(licence_id=lid, **overrides))


@pytest.fixture(autouse=True)
def licence_key():
    licensing._VERIFY_KEYS.clear()
    licensing.register_key("test", PUB)
    yield
    licensing._VERIFY_KEYS.clear()


def test_parse_rejects_malformed_shapes_and_non_object_payloads():
    assert licensing.parse("BAD.x.y") == licensing.MALFORMED_CODE
    assert licensing.parse("TO1.!!!!.!!!!") == licensing.MALFORMED_CODE
    non_object = base64.urlsafe_b64encode(b"[]").decode().rstrip("=")
    assert licensing.parse(f"TO1.{non_object}.AAAA") == licensing.MALFORMED_CODE



def test_parse_rejects_unknown_signing_key():
    assert licensing.parse(_code(key_id="unknown-key")) == "unknown signing key"


def test_seed_from_file_imports_valid_installer_rows_once(app, tmp_path):
    seed_path = tmp_path / "instance" / "licence.json"
    seed_path.write_text(json.dumps([{
        "licence_id": "COV-SEEDED",
        "customer": "Installer",
        "valid_from": VALID_FROM,
        "valid_until": VALID_UNTIL,
        "key_id": "test",
        "code": _code(lid="COV-SEEDED"),
    }]), encoding="utf-8")
    with app.app_context():
        assert licensing.seed_from_file(seed_path) == 1
        assert [row["licence_id"] for row in licensing.stored()] == ["COV-SEEDED"]
        assert licensing.seed_from_file(seed_path) == 0
        assert [row["licence_id"] for row in licensing.stored()] == ["COV-SEEDED"]


def test_parse_rejects_unsupported_version_and_wrong_product():
    assert licensing.parse(_code(version=2)) == "unsupported format"
    assert licensing.parse(_code(product="Other")) == "wrong product"


def test_parse_accepts_transition_product_alias():
    parsed = licensing.parse(_code(product=licensing.LICENSE_PRODUCT_ARKTOS))
    assert not isinstance(parsed, str)
    assert parsed["product"] == licensing.LICENSE_PRODUCT_ARKTOS


@pytest.mark.parametrize(
    "missing",
    ["licence_id", "customer", "valid_from", "valid_until"],
)
def test_parse_rejects_each_missing_signed_field(missing):
    payload = _payload()
    del payload[missing]
    assert licensing.parse(_raw_code(payload)) == f"missing {missing}"


def test_parse_rejects_invalid_iso_dates_and_empty_ranges():
    assert licensing.parse(_code(valid_from="not-a-date")) == "invalid date range"
    assert licensing.parse(_code(valid_until=VALID_FROM)) == "invalid date range"


def test_stored_tolerates_corrupt_json_and_wrong_shapes(app):
    from testorchestrator import settings

    with app.app_context():
        settings.set("licences", "not-json")
        db.session.commit()
        assert licensing.stored() == []

        settings.set("licences", json.dumps({"licence_id": "wrong-shape"}))
        db.session.commit()
        assert licensing.stored() == []

        valid = {
            "licence_id": "COV-STORED",
            "customer": "Coverage Holder",
            "valid_from": VALID_FROM,
            "valid_until": VALID_UNTIL,
            "key_id": "test",
            "code": _code(lid="COV-STORED"),
        }
        settings.set("licences", json.dumps([valid, "corrupt-entry", 42]))
        db.session.commit()
        assert [row["licence_id"] for row in licensing.stored()] == ["COV-STORED"]


def test_add_rejects_invalid_codes_and_accepts_duplicates_without_duplicating(app):
    with app.app_context():
        ok, message = licensing.add("garbage", actor="coverage")
        assert not ok
        assert message == "Licence rejected: malformed code."
        assert licensing.stored() == []

        ok, message = licensing.add(_code(lid="COV-DUP"), actor="coverage")
        assert ok
        assert "Licence activated for Coverage Holder" in message
        ok, message = licensing.add(_code(lid="COV-DUP"), actor="coverage")
        assert ok
        assert message == "That licence is already activated."
        assert [row["licence_id"] for row in licensing.stored()] == ["COV-DUP"]



def test_add_tolerates_corrupt_dictionary_rows_missing_identifiers(app):
    from testorchestrator import settings

    with app.app_context():
        settings.set("licences", json.dumps([{"customer": "corrupt-entry"}]))
        db.session.commit()
        ok, _ = licensing.add(_code(lid="COV-AFTER-CORRUPT"), actor="coverage")
        assert ok
        assert [row.get("licence_id") for row in licensing.stored()] == [
            None, "COV-AFTER-CORRUPT"]


def test_seed_from_file_ignores_existing_missing_and_malformed_inputs(app, tmp_path):
    from testorchestrator import settings

    with app.app_context():
        missing = tmp_path / "instance" / "absent-licence.json"
        assert licensing.seed_from_file(missing) == 0

        malformed = tmp_path / "instance" / "licence.json"
        malformed.write_text("not-json", encoding="utf-8")
        assert licensing.seed_from_file(malformed) == 0

        settings.set("licences", json.dumps([{
            "licence_id": "EXISTING",
            "customer": "Existing",
            "valid_from": VALID_FROM,
            "valid_until": VALID_UNTIL,
            "key_id": "test",
            "code": _code(lid="EXISTING"),
        }]))
        db.session.commit()
        valid_seed = tmp_path / "instance" / "valid-licence.json"
        valid_seed.write_text(json.dumps([]), encoding="utf-8")
        assert licensing.seed_from_file(valid_seed) == 0
        assert [row["licence_id"] for row in licensing.stored()] == ["EXISTING"]


def test_seed_from_file_rolls_back_when_commit_fails(app, tmp_path, monkeypatch):
    from testorchestrator import settings

    seed_path = tmp_path / "instance" / "licence.json"
    seed_path.write_text(json.dumps([{
        "licence_id": "SEED-FAIL",
        "customer": "Installer",
        "valid_from": VALID_FROM,
        "valid_until": VALID_UNTIL,
        "key_id": "test",
        "code": _code(lid="SEED-FAIL"),
    }]), encoding="utf-8")

    def fail_commit():
        raise RuntimeError("forced seed commit failure")

    with app.app_context():
        monkeypatch.setattr(db.session, "commit", fail_commit)
        with pytest.raises(RuntimeError, match="forced seed commit failure"):
            licensing.seed_from_file(seed_path)
        assert licensing.stored() == []
        assert settings.get("licences", "[]") == "[]"


def test_current_status_skips_invalid_and_tampered_rows_but_accepts_valid_rows(
        app, monkeypatch):
    from testorchestrator import settings

    monkeypatch.delenv("TO_INSTANCE_DIR", raising=False)
    valid_code = _code(lid="COV-VALID")
    tampered = {
        "licence_id": "COV-TAMPERED",
        "customer": "Coverage Holder",
        "valid_from": VALID_FROM,
        "valid_until": "2999-01-01T00:00:00+00:00",
        "key_id": "test",
        "code": _code(lid="COV-TAMPERED"),
    }
    invalid = {
        "licence_id": "COV-INVALID",
        "customer": "Coverage Holder",
        "valid_from": VALID_FROM,
        "valid_until": VALID_UNTIL,
        "key_id": "test",
        "code": "garbage",
    }
    valid = {
        "licence_id": "COV-VALID",
        "customer": "Coverage Holder",
        "valid_from": VALID_FROM,
        "valid_until": VALID_UNTIL,
        "key_id": "test",
        "code": valid_code,
    }
    with app.app_context():
        settings.set("licences", json.dumps([invalid, tampered, valid]))
        db.session.commit()
        state, best, rows = licensing.current_status(NOW)
        assert state == "valid"
        assert best is not None
        assert best["licence_id"] == "COV-VALID"
        assert [row["licence_id"] for row in rows] == ["COV-VALID"]


def test_usable_uses_the_real_status_calculation(app):
    with app.app_context():
        ok, _ = licensing.add(_code(lid="COV-USABLE"), actor="coverage")
        assert ok
        assert ORIGINAL_USABLE(NOW) is True
        after = datetime.datetime(2028, 1, 1, tzinfo=datetime.timezone.utc)
        assert ORIGINAL_USABLE(after) is False


def test_licence_resume_compatibility_route_is_a_harmless_noop(client, login_as):
    login_as("admin")
    response = client.post("/system/licence/resume", follow_redirects=True)
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "Licence status is informational" in page
    assert "dispatch is not held" in page
