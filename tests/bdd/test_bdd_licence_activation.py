import base64
import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pytest_bdd import given, then, when, scenarios

from testorchestrator import licensing
from testorchestrator.extensions import db
from tests.conftest import login, make_app

scenarios("features/licence_activation.feature")

K = Ed25519PrivateKey.generate()
PUB = K.public_key().public_bytes(
    serialization.Encoding.PEM,
    serialization.PublicFormat.SubjectPublicKeyInfo)
ADMIN_LICENCE_URL = "/system/licence"
VALID_FROM = "2020-01-01T00:00:00+00:00"
VALID_UNTIL = "2099-12-31T00:00:00+00:00"


def _code(vf=VALID_FROM, vu=VALID_UNTIL, lid="BDD-VALID", customer="BDD Holder"):
    payload = {"version": 1, "key_id": "test", "licence_id": lid,
               "product": licensing.PRODUCT, "customer": customer,
               "valid_from": vf, "valid_until": vu}
    canon = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    sig = K.sign(canon)
    return ("TO1." + base64.urlsafe_b64encode(canon).decode().rstrip("=")
            + "." + base64.urlsafe_b64encode(sig).decode().rstrip("="))


@pytest.fixture(autouse=True)
def licence_signing_key():
    licensing._VERIFY_KEYS.clear()
    licensing.register_key("test", PUB)
    yield
    licensing._VERIFY_KEYS.clear()


@pytest.fixture
def licence_flow(app, client, tmp_path):
    return {"app": app, "client": client, "tmp_path": tmp_path,
            "licence_id": "BDD-VALID"}


def _submit(state, code):
    response = state["client"].post(
        ADMIN_LICENCE_URL, data={"licence_code": code},
        follow_redirects=True)
    state["response"] = response
    state["page"] = response.get_data(as_text=True)
    return response


@given("an administrator is signed in to an isolated installation")
def administrator_signed_in(licence_flow):
    response = login(licence_flow["client"], "admin")
    assert response.status_code == 200


@given("audit writes are forced to fail")
def audit_writes_forced_to_fail(monkeypatch):
    from testorchestrator import audit_foundation

    def fail_audit(*args, **kwargs):
        raise audit_foundation.AuditWriteError("forced BDD audit failure")

    monkeypatch.setattr(audit_foundation, "write_audit_record", fail_audit)


@when("the administrator activates a valid licence")
def activate_valid_licence(licence_flow):
    licence_flow["licence_id"] = "BDD-VALID"
    _submit(licence_flow, _code(lid="BDD-VALID"))


@when("the administrator activates an expired licence")
def activate_expired_licence(licence_flow):
    licence_flow["licence_id"] = "BDD-EXPIRED"
    response = _submit(licence_flow, _code(
        vf="2020-01-01T00:00:00+00:00",
        vu="2021-01-01T00:00:00+00:00", lid="BDD-EXPIRED"))
    assert response.status_code == 200


@when("the administrator activates a future licence")
def activate_future_licence(licence_flow):
    licence_flow["licence_id"] = "BDD-FUTURE"
    response = _submit(licence_flow, _code(
        vf="2999-01-01T00:00:00+00:00",
        vu="2999-12-31T00:00:00+00:00", lid="BDD-FUTURE"))
    assert response.status_code == 200


@when("the administrator submits a tampered licence code")
def submit_tampered_licence(licence_flow):
    code = _code(lid="BDD-TAMPERED")
    _, payload_part, signature = code.split(".")
    payload = json.loads(base64.urlsafe_b64decode(payload_part + "=="))
    payload["customer"] = "Tampered Holder"
    canon = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    tampered_payload = base64.urlsafe_b64encode(canon).decode().rstrip("=")
    licence_flow["tampered_code"] = f"TO1.{tampered_payload}.{signature}"
    response = _submit(licence_flow, licence_flow["tampered_code"])
    assert response.status_code == 200


@then('the licence administration page shows status "valid"')
def page_shows_valid(licence_flow):
    assert "Status: <strong>valid</strong>" in licence_flow["page"]
    assert "BDD-VALID" in licence_flow["page"]
    assert "Licence activated for BDD Holder" in licence_flow["page"]


@then('the licence administration page shows status "expired"')
def page_shows_expired(licence_flow):
    assert "Status: <strong>expired</strong>" in licence_flow["page"]
    assert "BDD-EXPIRED" in licence_flow["page"]


@then('the licence administration page shows status "not-yet-valid"')
def page_shows_not_yet_valid(licence_flow):
    assert "Status: <strong>not-yet-valid</strong>" in licence_flow["page"]
    assert "BDD-FUTURE" in licence_flow["page"]


@then("the licence and its activation audit survive application restart")
def licence_and_audit_survive_restart(licence_flow):
    with licence_flow["app"].app_context():
        db.session.remove()
    restarted = make_app(licence_flow["tmp_path"])
    with restarted.app_context():
        rows = licensing.stored()
        assert [row["licence_id"] for row in rows] == ["BDD-VALID"]
        state, best, all_rows = licensing.current_status()
        assert state == "valid"
        assert best is not None
        assert [row["licence_id"] for row in all_rows] == ["BDD-VALID"]
        from testorchestrator.models import AuditEvent
        audit_row = AuditEvent.query.filter_by(
            event="licence.activated", object_id="BDD-VALID").one()
        assert audit_row.username == "admin"
        assert audit_row.outcome == "success"


@then("the expired licence remains stored")
def expired_licence_remains_stored(licence_flow):
    with licence_flow["app"].app_context():
        assert [row["licence_id"] for row in licensing.stored()] == ["BDD-EXPIRED"]


@then("the future licence remains stored")
def future_licence_remains_stored(licence_flow):
    with licence_flow["app"].app_context():
        assert [row["licence_id"] for row in licensing.stored()] == ["BDD-FUTURE"]


@then("the activation is rejected and no licence is stored")
def activation_rejected_without_persistence(licence_flow):
    assert "Licence rejected: invalid signature." in licence_flow["page"]
    with licence_flow["app"].app_context():
        assert licensing.stored() == []


@then("the activation request fails and no licence is stored")
def activation_failure_is_atomic(licence_flow):
    assert licence_flow["response"].status_code == 500
    with licence_flow["app"].app_context():
        assert licensing.stored() == []
