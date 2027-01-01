"""Licence activation persistence and audit transaction ownership regression."""
import base64
import datetime
import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from testorchestrator import licensing
from testorchestrator.extensions import db
from tests.conftest import login, make_app, seed_users

K = Ed25519PrivateKey.generate()
PUB = K.public_key().public_bytes(
    serialization.Encoding.PEM,
    serialization.PublicFormat.SubjectPublicKeyInfo)

ADMIN_LICENCE_URL = "/system/licence"
LICENCE_CODE_FIELD = "licence_code"
LICENCE_ID_FIELD = "licence_id"
ACTIVATED_EVENT = "licence.activated"
NOW = datetime.datetime.now(datetime.timezone.utc)


def _iso_days(days):
    return (NOW + datetime.timedelta(days=days)).isoformat(timespec="seconds")


VALID_FROM = _iso_days(-30)
VALID_UNTIL = _iso_days(335)
EXPIRED_FROM = _iso_days(-395)
EXPIRED_UNTIL = _iso_days(-30)
FUTURE_FROM = _iso_days(30)
FUTURE_UNTIL = _iso_days(395)
AUDIT_LICENCE_ID = "T146-AUDIT"
PUBLIC_LICENCE_ID = "T146-PUBLIC"
SEEDED_LICENCE_ID = "T146-SEEDED"


def _code(vf=VALID_FROM,
          vu=VALID_UNTIL, customer="T146 Test Holder",
          lid="T146-VALID"):
    payload = {"version": 1, "key_id": "test", LICENCE_ID_FIELD: lid,
               "product": licensing.PRODUCT, "customer": customer,
               "valid_from": vf, "valid_until": vu}
    canon = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    sig = K.sign(canon)
    return ("TO1." + base64.urlsafe_b64encode(canon).decode().rstrip("=")
            + "." + base64.urlsafe_b64encode(sig).decode().rstrip("="))


@pytest.fixture(autouse=True)
def licence_key():
    licensing._VERIFY_KEYS.clear()
    licensing.register_key("test", PUB)
    yield
    licensing._VERIFY_KEYS.clear()


@pytest.mark.parametrize(("vf", "vu", "lid", "expected_state"), [
    (VALID_FROM, VALID_UNTIL,
     "T146-VALID", "valid"),
    (EXPIRED_FROM, EXPIRED_UNTIL,
     "T146-EXPIRED", "expired"),
    (FUTURE_FROM, FUTURE_UNTIL,
     "T146-FUTURE", "not-yet-valid"),
])
def test_admin_activation_persists_across_restart(tmp_path, vf, vu, lid,
                                                  expected_state):
    """The exact admin activation path commits the licence and survives restart."""
    app = make_app(tmp_path)
    seed_users(app)
    client = app.test_client()
    login(client, "admin")

    response = client.post(ADMIN_LICENCE_URL,
                           data={LICENCE_CODE_FIELD: _code(vf=vf, vu=vu, lid=lid)},
                           follow_redirects=False)
    assert response.status_code == 302
    page = client.get(ADMIN_LICENCE_URL).get_data(as_text=True)
    assert "Licence activated for T146 Test Holder" in page
    assert lid in page

    with app.app_context():
        rows = licensing.stored()
        assert [row[LICENCE_ID_FIELD] for row in rows] == [lid]
        assert licensing.current_status()[0] == expected_state
        db.session.remove()

    restarted = make_app(tmp_path)
    with restarted.app_context():
        rows = licensing.stored()
        assert [row[LICENCE_ID_FIELD] for row in rows] == [lid]
        state, best, all_rows = licensing.current_status()
        assert state == expected_state
        assert best is not None
        assert [row[LICENCE_ID_FIELD] for row in all_rows] == [lid]


def test_admin_activation_writes_audit_in_same_committed_transaction(tmp_path):
    app = make_app(tmp_path)
    seed_users(app)
    client = app.test_client()
    login(client, "admin")

    response = client.post(ADMIN_LICENCE_URL,
                           data={LICENCE_CODE_FIELD: _code(lid=AUDIT_LICENCE_ID)})
    assert response.status_code == 302

    with app.app_context():
        from testorchestrator.models import AuditEvent
        row = AuditEvent.query.filter_by(event=ACTIVATED_EVENT).one()
        assert row.username == "admin"
        assert row.event_code == "system.operation"
        assert row.object_type == "licence"
        assert row.object_id == AUDIT_LICENCE_ID
        assert row.outcome == "success"
        assert licensing.stored()[0][LICENCE_ID_FIELD] == AUDIT_LICENCE_ID


def test_admin_activation_is_refused_atomically_when_audit_write_fails(
        tmp_path, monkeypatch):
    """A success flash must never represent an uncommitted licence change."""
    from testorchestrator import audit_foundation

    def fail_audit(*args, **kwargs):
        raise audit_foundation.AuditWriteError("forced audit failure")

    monkeypatch.setattr(audit_foundation, "write_audit_record", fail_audit)
    app = make_app(tmp_path)
    seed_users(app)
    client = app.test_client()
    login(client, "admin")

    response = client.post(ADMIN_LICENCE_URL,
                           data={LICENCE_CODE_FIELD: _code(lid="T146-NO-COMMIT")})
    assert response.status_code == 500
    with app.app_context():
        assert licensing.stored() == []


def test_public_activation_persists_without_relying_on_second_audit_write(tmp_path):
    """The unauthenticated setup activation path remains functional."""
    app = make_app(tmp_path)
    with app.app_context():
        db.create_all()
    client = app.test_client()

    response = client.post("/licence-activate",
                           data={LICENCE_CODE_FIELD: _code(lid=PUBLIC_LICENCE_ID)},
                           headers={"Referer": "http://localhost/licence"})
    assert response.status_code == 302
    with app.app_context():
        assert [row[LICENCE_ID_FIELD] for row in licensing.stored()] == [
            PUBLIC_LICENCE_ID]
        from testorchestrator.models import AuditEvent
        audit_row = AuditEvent.query.filter_by(
            event=ACTIVATED_EVENT, object_id=PUBLIC_LICENCE_ID).one()
        assert audit_row.username == "licence-activate"


def test_installer_seeded_licence_import_is_committed(tmp_path, monkeypatch):
    """The other licensing settings writer owns its transaction too."""
    app = make_app(tmp_path)
    with app.app_context():
        db.create_all()
        licence_path = tmp_path / "instance" / "licence.json"
        licence_path.write_text(json.dumps([{
            LICENCE_ID_FIELD: SEEDED_LICENCE_ID, "customer": "Installer",
            "valid_from": VALID_FROM,
            "valid_until": VALID_UNTIL,
            "key_id": "test", "code": _code(lid=SEEDED_LICENCE_ID)}]))
        monkeypatch.setenv("TO_INSTANCE_DIR", str(tmp_path / "instance"))

        assert licensing.seed_from_file(licence_path) == 1
        db.session.remove()
        assert [row[LICENCE_ID_FIELD] for row in licensing.stored()] == [
            SEEDED_LICENCE_ID]
