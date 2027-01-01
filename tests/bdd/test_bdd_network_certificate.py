"""Administrator-visible network and certificate configuration journeys."""

import io
import stat
from pathlib import Path

import pytest
from pytest_bdd import given, scenarios, then, when

from testorchestrator import settings as settings_mod
from testorchestrator.certs import generate_local
from testorchestrator.models import AuditEvent
from testorchestrator.system import routes as system_routes
from tests.certificate_helpers import (new_key, private_key_pem,
                                       simple_chain)
from tests.conftest import login

scenarios("features/network_certificate.feature")

REASON = "audited network configuration journey"
RESPONSE = "response"


@pytest.fixture
def network_flow():
    return {RESPONSE: None}


@pytest.fixture(autouse=True)
def isolated_certificate_directory(app, tmp_path):
    app.config["CERT_DIR"] = tmp_path / "bdd-certs"


def _setting(app, key):
    with app.app_context():
        return settings_mod.get(key)


def _audit(app, event):
    with app.app_context():
        row = AuditEvent.query.filter_by(event=event).order_by(
            AuditEvent.id.desc()).first()
        if row is None:
            return None
        return {"reason": row.reason, "detail_full": row.detail_full}


def _port_data(reason):
    return {
        "https_port": "8443",
        "http_port": "8080",
        "internal_app_port": "18080",
        "http_mode": "redirect",
        "reason": reason,
    }


@given("network address detection is isolated")
def network_address_detection_isolated(monkeypatch):
    monkeypatch.setattr(system_routes, "detect_address_candidates", lambda: [])


@when("an administrator saves replacement port settings with a valid reason")
def administrator_saves_replacement_ports(client, network_flow):
    login(client, "admin")
    network_flow[RESPONSE] = client.post(
        "/system/network/ports", data=_port_data(REASON),
        follow_redirects=True)


@then("the replacement port settings are stored and applied")
def replacement_port_settings_stored(app, network_flow):
    assert network_flow[RESPONSE].status_code == 200
    assert _setting(app, "https_port") == 8443
    assert _setting(app, "network_config_version") == 1


@then("the network settings and apply audits carry the submitted reason")
def network_settings_apply_audits_carry_reason(app):
    assert _audit(app, "network.ports")["reason"] == REASON
    assert _audit(app, "network.applied")["reason"] == REASON


@then("the previous good snapshot preserves the original HTTPS port")
def previous_good_snapshot_preserves_original_port(app):
    snapshot = _setting(app, "previous_good_config")
    assert snapshot["https_port"] == 443


@when("the administrator rolls back the network configuration with a valid reason")
def administrator_rolls_back_network_configuration(client, network_flow):
    network_flow[RESPONSE] = client.post(
        "/system/network/rollback", data={"reason": REASON},
        follow_redirects=True)


@then("the original HTTPS port is restored")
def original_https_port_restored(app, network_flow):
    assert network_flow[RESPONSE].status_code == 200
    assert _setting(app, "https_port") == 443


@then("the rollback audit carries the submitted reason")
def rollback_audit_carries_reason(app):
    assert _audit(app, "network.rollback")["reason"] == REASON


@when("an administrator saves replacement port settings without a reason")
def administrator_saves_ports_without_reason(client, network_flow):
    login(client, "admin")
    network_flow[RESPONSE] = client.post(
        "/system/network/ports", data=_port_data(""), follow_redirects=True)


@then("the missing-reason error is shown")
def missing_reason_error_is_shown(network_flow):
    html = network_flow[RESPONSE].get_data(as_text=True)
    assert "A reason of at least 10 characters is mandatory" in html


@then("the original HTTPS port remains unchanged")
def original_https_port_unchanged(app):
    assert _setting(app, "https_port") == 443


@then("no port-settings audit is written")
def no_port_settings_audit(app):
    assert _audit(app, "network.ports") is None


@when("an administrator generates a local certificate for localhost with a valid reason")
def administrator_generates_local_certificate(client, network_flow):
    login(client, "admin")
    network_flow[RESPONSE] = client.post(
        "/system/network/certificate/generate",
        data={"san_hosts": ["localhost", "127.0.0.1"], "reason": REASON},
        follow_redirects=True)


@then("local certificate material is written with a protected private key")
def local_certificate_material_written(app, network_flow):
    assert network_flow[RESPONSE].status_code == 200
    cert_dir = Path(app.config["CERT_DIR"])
    assert (cert_dir / "fullchain.pem").is_file()
    key_path = cert_dir / "private-key.pem"
    assert key_path.is_file()
    assert stat.S_IMODE(key_path.stat().st_mode) == 0o600


@then("certificate settings record local mode")
def certificate_settings_record_local_mode(app):
    assert _setting(app, "certificate_mode") == "local"
    assert _setting(app, "certificate_public_metadata")["mode"] == "local"


@then("the certificate-generation audit carries the submitted reason")
def certificate_generation_audit_carries_reason(app):
    audit = _audit(app, "cert.generated")
    assert audit["reason"] == REASON
    assert "PRIVATE KEY" not in audit["detail_full"]


@then("the public CA download excludes private key material")
def public_ca_download_excludes_private_key(client):
    response = client.get("/system/network/ca.pem")
    assert response.status_code == 200
    assert b"BEGIN CERTIFICATE" in response.data
    assert b"PRIVATE KEY" not in response.data


@given("a valid localhost certificate chain exists")
def valid_localhost_certificate_chain_exists(network_flow):
    network_flow["chain"] = simple_chain(host="localhost")


@when("the administrator imports the certificate chain with a valid reason")
def administrator_imports_certificate_chain(client, network_flow):
    chain = network_flow["chain"]
    login(client, "admin")
    network_flow[RESPONSE] = client.post(
        "/system/network/certificate/import",
        data={
            "certificate": (io.BytesIO(chain["cert_pem"]), "chain.pem"),
            "private_key": (io.BytesIO(chain["key_pem"]), "private.key"),
            "reason": REASON,
        },
        content_type="multipart/form-data",
        follow_redirects=True)


@then("certificate settings record imported mode")
def certificate_settings_record_imported_mode(app, network_flow):
    assert network_flow[RESPONSE].status_code == 200
    assert _setting(app, "certificate_mode") == "imported"
    assert _setting(app, "certificate_public_metadata")["mode"] == "imported"


@then("the certificate files match the submitted chain and key")
def certificate_files_match_submitted_material(app, network_flow):
    chain = network_flow["chain"]
    cert_dir = Path(app.config["CERT_DIR"])
    assert (cert_dir / "fullchain.pem").read_bytes() == chain["cert_pem"]
    assert (cert_dir / "private-key.pem").read_bytes() == chain["key_pem"]


@then("the certificate-import audit carries the submitted reason")
def certificate_import_audit_carries_reason(app):
    assert _audit(app, "cert.imported")["reason"] == REASON


@given("existing local certificate material is installed")
def existing_local_certificate_material_is_installed(app, network_flow):
    cert_dir = Path(app.config["CERT_DIR"])
    generate_local(["localhost"], cert_dir)
    network_flow["existing_chain"] = (cert_dir / "fullchain.pem").read_bytes()
    network_flow["existing_key"] = (cert_dir / "private-key.pem").read_bytes()


@when("the administrator imports the chain with a mismatched key and a valid reason")
def administrator_imports_chain_with_mismatched_key(client, network_flow):
    chain = network_flow["chain"]
    login(client, "admin")
    network_flow[RESPONSE] = client.post(
        "/system/network/certificate/import",
        data={
            "certificate": (io.BytesIO(chain["cert_pem"]), "chain.pem"),
            "private_key": (
                io.BytesIO(private_key_pem(new_key())), "private.key"),
            "reason": REASON,
        },
        content_type="multipart/form-data",
        follow_redirects=True)


@then("the certificate rejection is shown")
def certificate_rejection_is_shown(network_flow):
    html = network_flow[RESPONSE].get_data(as_text=True)
    assert "Certificate rejected" in html
    assert "private key does not match" in html


@then("the existing certificate material is unchanged")
def existing_certificate_material_is_unchanged(app, network_flow):
    cert_dir = Path(app.config["CERT_DIR"])
    assert ((cert_dir / "fullchain.pem").read_bytes()
            == network_flow["existing_chain"])
    assert ((cert_dir / "private-key.pem").read_bytes()
            == network_flow["existing_key"])


@then("the certificate rejection audit is written")
def certificate_rejection_audit_is_written(app):
    assert _audit(app, "cert.import_rejected") is not None
    assert _audit(app, "cert.imported") is None


@when("a tester submits replacement port settings")
def submit_replacement_ports_as_tester(client, network_flow):
    login(client, "tester")
    network_flow[RESPONSE] = client.post(
        "/system/network/ports", data=_port_data(REASON),
        follow_redirects=True)


@then("the network settings change is forbidden")
def network_settings_change_is_forbidden(network_flow):
    assert network_flow[RESPONSE].status_code == 403
