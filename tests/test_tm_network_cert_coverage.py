"""Behavior-first network, certificate, provenance and naming coverage."""

import io
import json
import re
import socket
import stat
import subprocess
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography import x509

import testorchestrator
from testorchestrator import deploy_info, updater
from testorchestrator.audit_foundation import expanded_changes
from testorchestrator import release as release_mod
from testorchestrator import settings as settings_mod
from testorchestrator.branding import naming_facts
from testorchestrator.certs import (CertificateError, _load_pem_certificates,
                                    _load_pem_private_key, _public_numbers,
                                    generate_local, import_pem, metadata_for,
                                    san_covers_host)
from testorchestrator.models import AuditEvent
from testorchestrator.netconf import NetApplyError
from testorchestrator.network import (detect_address_candidates,
                                      effective_allowed_hosts,
                                      port_needs_privilege)
from testorchestrator.system import routes as system_routes
from tests.certificate_helpers import (certificate_pem, encrypted_private_key_pem,
                                       intermediate_ca, issue_leaf, new_key,
                                       private_key_pem, self_signed_ca,
                                       simple_chain)
from tests.conftest import login

ADMIN = "admin"
TESTER = "tester"
REASON = "deliberate network configuration change"
REASON_TEXT = "A reason of at least 10 characters"
NETWORK_URL = "/system/network"
PORTS_URL = "/system/network/ports"
GENERATE_URL = "/system/network/certificate/generate"
IMPORT_URL = "/system/network/certificate/import"
APPLY_URL = "/system/network/apply"
ROLLBACK_URL = "/system/network/rollback"
CERT_HOST = "tests.example.com"
CERT_CHAIN_NAME = "chain.pem"
KEY_NAME = "private.key"
NOT_ENOUGH_PEM = b"not a pem document"
EXTERNAL_HOST = "2001:db8::10"
VALID_HTTPS_PORT = 8443
VALID_HTTP_PORT = 80
VALID_INTERNAL_PORT = 18080


def _post_ports(client, reason=REASON, **overrides):
    data = {
        "https_port": str(VALID_HTTPS_PORT),
        "http_port": str(VALID_HTTP_PORT),
        "internal_app_port": str(VALID_INTERNAL_PORT),
        "http_mode": "redirect",
        "reason": reason,
    }
    data.update({key: str(value) for key, value in overrides.items()})
    return client.post(PORTS_URL, data=data, follow_redirects=True)


def _settings(app, *keys):
    with app.app_context():
        return {key: settings_mod.get(key) for key in keys}


def _set_settings(app, values):
    with app.app_context():
        settings_mod.update(values)
        settings_mod.db.session.commit()


def _audit_rows(app):
    with app.app_context():
        rows = AuditEvent.query.order_by(AuditEvent.id).all()
        return [
            {
                "event": row.event,
                "reason": row.reason,
                "detail": row.detail,
                "detail_full": row.detail_full,
                "changes": row.changes_json,
                "expanded_changes": expanded_changes(row),
            }
            for row in rows
        ]


def _audit_events(app):
    return [row["event"] for row in _audit_rows(app)]


def _body(response):
    return response.get_data(as_text=True)


@pytest.fixture
def apply_spy(monkeypatch):
    real_apply = system_routes.apply_config
    calls = []

    def spy(app_obj, settings, **kwargs):
        calls.append({"settings": dict(settings), "kwargs": dict(kwargs)})
        return real_apply(app_obj, settings, **kwargs)

    monkeypatch.setattr(system_routes, "detect_address_candidates", lambda: [])
    monkeypatch.setattr(system_routes, "apply_config", spy)
    return calls


@pytest.fixture(autouse=True)
def isolated_certificate_directory(app, tmp_path):
    app.config["CERT_DIR"] = tmp_path / "isolated-certs"


# ---------------------------------------------------------------------------
# Network helpers
# ---------------------------------------------------------------------------

def test_port_needs_privilege_boundary():
    assert port_needs_privilege(1)
    assert port_needs_privilege(1023)
    assert not port_needs_privilege(1024)
    assert not port_needs_privilege(65535)


def test_effective_allowed_hosts_normalizes_configured_hosts():
    settings = {
        "local_host": "lan.example.com",
        "external_enabled": True,
        "external_host": "[2001:db8::20]",
        "allowed_hosts": ["[2001:db8::30]", "", "alias.example.com"],
    }
    assert effective_allowed_hosts(settings) == [
        "127.0.0.1", "2001:db8::20", "2001:db8::30", "::1",
        "alias.example.com", "lan.example.com", "localhost",
    ]


def test_effective_allowed_hosts_omits_disabled_external_host():
    settings = {
        "local_host": "lan.example.com",
        "external_enabled": False,
        "external_host": "public.example.com",
        "allowed_hosts": [],
    }
    hosts = effective_allowed_hosts(settings)
    assert "public.example.com" not in hosts
    assert "lan.example.com" in hosts


class _RouteSocket:
    def __init__(self, family, _type):
        self.family = family

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def connect(self, _address):
        if self.family == socket.AF_INET6:
            raise OSError("IPv6 default route unavailable")

    def getsockname(self):
        return ("192.0.2.10", 0)


def test_detected_address_candidates_filters_unusable_duplicates(monkeypatch):
    monkeypatch.setattr(socket, "socket", _RouteSocket)
    monkeypatch.setattr(socket, "gethostname", lambda: "host.invalid")

    def fake_getaddrinfo(_host, _port):
        rows = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("not-an-ip", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.1.1", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.10", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.10", 0)),
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:db8::20", 0, 0, 0)),
        ]
        return rows

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    candidates = detect_address_candidates()
    by_address = {candidate.address: candidate for candidate in candidates}
    assert sorted(by_address) == ["192.0.2.10", "2001:db8::20"]
    assert by_address["192.0.2.10"].source == "default route"
    assert by_address["192.0.2.10"].kind == "ipv4"
    assert by_address["2001:db8::20"].source == "hostname resolution"
    assert by_address["2001:db8::20"].kind == "ipv6"


def test_detected_address_candidates_survive_resolution_failures(monkeypatch):
    def broken_socket(_family, _type):
        raise OSError("socket unavailable")

    monkeypatch.setattr(socket, "socket", broken_socket)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_a: (_ for _ in ()).throw(OSError("no dns")))
    assert detect_address_candidates() == []


# ---------------------------------------------------------------------------
# Certificate primitives and import validation
# ---------------------------------------------------------------------------

def test_certificate_metadata_reports_dns_ip_expiry_and_fingerprint():
    chain = simple_chain()
    meta = metadata_for(chain["leaf"])
    assert CERT_HOST in meta.sans
    assert meta.subject == "commonName=test leaf"
    assert meta.issuer == "commonName=Test Root CA"
    assert not meta.expired
    assert meta.days_until_expiry >= 0
    assert len(meta.fingerprint_sha256.split(":")) == 32

    ca_key, ca_cert = self_signed_ca()
    _key, ip_leaf = issue_leaf(
        ca_key, ca_cert, dns_names=[CERT_HOST], ip_addresses=["192.0.2.44"])
    ip_meta = metadata_for(ip_leaf)
    assert "192.0.2.44" in ip_meta.sans

    _key, no_san_leaf = issue_leaf(
        ca_key, ca_cert, dns_names=[CERT_HOST], include_san=False)
    assert metadata_for(no_san_leaf).sans == []

    now = datetime.now(timezone.utc)
    _key, expired_leaf = issue_leaf(
        ca_key, ca_cert, dns_names=[CERT_HOST],
        not_before=now - timedelta(days=30),
        not_after=now - timedelta(days=1))
    expired_meta = metadata_for(expired_leaf)
    assert expired_meta.expired
    assert expired_meta.days_until_expiry < 0


def test_san_covers_host_matches_ip_literals_with_ipv6_brackets():
    ca_key, ca_cert = self_signed_ca()
    _key, cert = issue_leaf(
        ca_key, ca_cert,
        ip_addresses=["192.0.2.9", "2001:db8::9"])
    assert san_covers_host(cert, "192.0.2.9")
    assert san_covers_host(cert, "[2001:db8::9]")
    assert not san_covers_host(cert, "192.0.2.10")


def test_san_covers_host_dns_exact_case_trailing_dot_and_wildcard():
    ca_key, ca_cert = self_signed_ca()
    _key, cert = issue_leaf(
        ca_key, ca_cert,
        dns_names=["Example.com", "*.example.org"])
    assert san_covers_host(cert, "EXAMPLE.COM.")
    assert san_covers_host(cert, "service.example.org")
    assert not san_covers_host(cert, "deep.service.example.org")
    assert not san_covers_host(cert, "example.org")

    _key, no_san = issue_leaf(ca_key, ca_cert, include_san=False)
    assert not san_covers_host(no_san, "example.com")


def test_load_pem_certificates_accepts_multiple_and_rejects_bad_input(monkeypatch):
    chain = simple_chain()
    certs = _load_pem_certificates(chain["cert_pem"], CERT_CHAIN_NAME)
    assert len(certs) == 2

    with pytest.raises(CertificateError, match="could not parse"):
        _load_pem_certificates(NOT_ENOUGH_PEM, CERT_CHAIN_NAME)

    monkeypatch.setattr(x509, "load_pem_x509_certificates", lambda _data: [])
    with pytest.raises(CertificateError, match="no PEM certificates found"):
        _load_pem_certificates(b"", CERT_CHAIN_NAME)


def test_load_pem_private_key_accepts_unencrypted_and_rejects_invalid_input():
    key = new_key()
    loaded = _load_pem_private_key(private_key_pem(key))
    assert loaded.public_key().public_numbers() == key.public_key().public_numbers()

    with pytest.raises(CertificateError, match="could not parse PEM private key"):
        _load_pem_private_key(NOT_ENOUGH_PEM)

    encrypted_key = encrypted_private_key_pem(key)
    with pytest.raises(CertificateError, match="encrypted private keys are not supported"):
        _load_pem_private_key(encrypted_key)


def test_public_numbers_compare_real_key_and_certificate_objects():
    chain = simple_chain()
    assert _public_numbers(chain["leaf_key"]) == _public_numbers(chain["leaf"])
    assert _public_numbers(chain["leaf_key"]) != _public_numbers(chain["ca_cert"])


def test_import_pem_valid_chain_writes_public_chain_and_protected_key(tmp_path):
    chain = simple_chain()
    cert_dir = tmp_path / "certs"
    meta = import_pem(chain["cert_pem"], chain["key_pem"], chain["host"],
                      cert_dir=cert_dir)
    assert meta["mode"] == "imported"
    assert CERT_HOST in meta["sans"]
    assert (cert_dir / "fullchain.pem").read_bytes() == chain["cert_pem"]
    assert (cert_dir / "private-key.pem").read_bytes() == chain["key_pem"]
    assert stat.S_IMODE((cert_dir / "private-key.pem").stat().st_mode) == 0o600
    assert stat.S_IMODE(cert_dir.stat().st_mode) == 0o700


def test_import_pem_can_validate_without_writing_certificate_files():
    chain = simple_chain()
    meta = import_pem(chain["cert_pem"], chain["key_pem"], chain["host"])
    assert meta["mode"] == "imported"
    assert CERT_HOST in meta["sans"]


def test_import_pem_accepts_valid_separate_intermediate(tmp_path):
    root_key, root = self_signed_ca()
    middle_key, middle = intermediate_ca(root_key, root)
    leaf_key, leaf = issue_leaf(middle_key, middle, dns_names=[CERT_HOST])
    intermediates = certificate_pem(middle) + certificate_pem(root)
    meta = import_pem(certificate_pem(leaf), private_key_pem(leaf_key), CERT_HOST,
                      intermediates_pem=intermediates, cert_dir=tmp_path / "certs")
    assert meta["mode"] == "imported"


def test_import_pem_rejects_malformed_intermediates_before_writing(tmp_path):
    chain = simple_chain()
    with pytest.raises(CertificateError, match="could not parse intermediate file"):
        import_pem(chain["cert_pem"], chain["key_pem"], chain["host"],
                   intermediates_pem=NOT_ENOUGH_PEM,
                   cert_dir=tmp_path / "certs")
    assert not (tmp_path / "certs").exists()


def test_import_pem_rejects_bad_key_encrypted_key_and_mismatch(tmp_path):
    chain = simple_chain()
    cases = [
        (NOT_ENOUGH_PEM, "could not parse PEM private key"),
        (encrypted_private_key_pem(chain["leaf_key"]),
         "encrypted private keys are not supported"),
        (private_key_pem(new_key()), "private key does not match"),
    ]
    for index, (key_pem, message) in enumerate(cases):
        with pytest.raises(CertificateError, match=re.escape(message)):
            import_pem(chain["cert_pem"], key_pem, chain["host"],
                       cert_dir=tmp_path / f"certs-{index}")


def test_import_pem_rejects_out_of_validity_window_certificates(tmp_path):
    now = datetime.now(timezone.utc)
    windows = [
        (now + timedelta(days=1), now + timedelta(days=30), "not yet valid"),
        (now - timedelta(days=30), now - timedelta(days=1), "expired"),
    ]
    for index, (not_before, not_after, message) in enumerate(windows):
        ca_key, ca_cert = self_signed_ca()
        leaf_key, leaf = issue_leaf(
            ca_key, ca_cert, dns_names=[CERT_HOST],
            not_before=not_before, not_after=not_after)
        cert_pem = certificate_pem(leaf) + certificate_pem(ca_cert)
        key_pem = private_key_pem(leaf_key)
        with pytest.raises(CertificateError, match=re.escape(message)):
            import_pem(cert_pem, key_pem, CERT_HOST,
                       cert_dir=tmp_path / f"certs-{index}")


def test_import_pem_rejects_san_mismatch_and_preserves_existing_files(tmp_path):
    chain = simple_chain()
    cert_dir = tmp_path / "certs"
    cert_dir.mkdir()
    chain_path = cert_dir / "fullchain.pem"
    key_path = cert_dir / "private-key.pem"
    chain_path.write_bytes(b"existing public chain")
    key_path.write_bytes(b"existing private key")
    with pytest.raises(CertificateError, match="SANs do not cover"):
        import_pem(chain["cert_pem"], chain["key_pem"], "other.example.com",
                   cert_dir=cert_dir)
    assert chain_path.read_bytes() == b"existing public chain"
    assert key_path.read_bytes() == b"existing private key"


def test_import_pem_rejects_incomplete_chain_variants(tmp_path):
    chain = simple_chain()
    leaf_only = certificate_pem(chain["leaf"])
    with pytest.raises(CertificateError, match="topmost certificate is not self-issued"):
        import_pem(leaf_only, chain["key_pem"], chain["host"],
                   cert_dir=tmp_path / "leaf-only")

    root_key, root = self_signed_ca()
    middle_key, middle = intermediate_ca(root_key, root)
    leaf_key, leaf = issue_leaf(middle_key, middle, dns_names=[CERT_HOST])
    missing_middle = certificate_pem(leaf) + certificate_pem(root)
    leaf_key_pem = private_key_pem(leaf_key)
    with pytest.raises(CertificateError, match="issuer .* not supplied"):
        import_pem(missing_middle, leaf_key_pem, CERT_HOST,
                   cert_dir=tmp_path / "missing-middle")


def test_generate_local_uses_current_product_names_and_never_legacy_names(tmp_path):
    meta = generate_local(["localhost", "127.0.0.1"], tmp_path / "certs")
    assert meta["subject"] == "commonName=Arktos Cryosphere"
    pem_bytes = (tmp_path / "certs" / "fullchain.pem").read_bytes()
    ca_bytes = (tmp_path / "certs" / "local-ca.pem").read_bytes()
    leaf, embedded_ca = x509.load_pem_x509_certificates(pem_bytes)
    exported_ca = x509.load_pem_x509_certificate(ca_bytes)
    leaf_cn = leaf.subject.get_attributes_for_oid(x509.oid.NameOID.COMMON_NAME)[0].value
    ca_cn = embedded_ca.subject.get_attributes_for_oid(x509.oid.NameOID.COMMON_NAME)[0].value
    exported_cn = exported_ca.subject.get_attributes_for_oid(x509.oid.NameOID.COMMON_NAME)[0].value
    assert leaf_cn == "Arktos Cryosphere"
    assert ca_cn == "Arktos Cryosphere Local CA"
    assert exported_cn == "Arktos Cryosphere Local CA"
    assert "TestOrchestrator" not in leaf_cn
    assert "TestOrchestrator" not in ca_cn


# ---------------------------------------------------------------------------
# Network and certificate administration routes
# ---------------------------------------------------------------------------

def test_save_address_disabled_external_persists_and_audits(
        client, app, apply_spy):
    login(client, ADMIN)
    response = client.post(
        "/system/network/address",
        data={"reason": REASON},
        follow_redirects=True)
    assert response.status_code == 200
    values = _settings(app, "external_enabled", "external_host")
    assert values["external_enabled"] is False
    assert values["external_host"] == ""
    audits = {row["event"]: row for row in _audit_rows(app)}
    assert audits["network.address"]["reason"] == REASON
    assert audits["network.applied"]["reason"] == REASON
    assert len(apply_spy) == 1


def test_save_address_requires_reason_before_mutation(client, app):
    login(client, ADMIN)
    before = _settings(app, "external_enabled", "external_host")
    response = client.post(
        "/system/network/address",
        data={
            "external_enabled": "y",
            "external_host": "lan.example.com",
            "reason": "",
        },
        follow_redirects=True)
    assert REASON_TEXT in _body(response)
    assert _settings(app, "external_enabled", "external_host") == before
    assert "network.address" not in _audit_events(app)


def test_save_ports_requires_admin(client):
    login(client, TESTER)
    response = _post_ports(client)
    assert response.status_code == 403


def test_save_ports_rejects_invalid_and_conflicting_ports(client, app):
    login(client, ADMIN)
    before = _settings(app, "https_port", "http_port", "internal_app_port")
    response = _post_ports(client, https_port="0")
    assert response.status_code == 200
    assert "Invalid port settings" in _body(response)
    assert _settings(app, *before) == before
    assert "network.ports" not in _audit_events(app)

    response = _post_ports(client, http_port=str(VALID_HTTPS_PORT))
    assert "conflicts" in _body(response)
    assert _settings(app, *before) == before
    assert "network.ports" not in _audit_events(app)


def test_save_ports_requires_reason_before_mutation(client, app):
    login(client, ADMIN)
    before = _settings(app, "https_port", "http_port", "internal_app_port")
    response = _post_ports(client, reason="")
    assert REASON_TEXT in _body(response)
    assert _settings(app, *before) == before
    assert "network.ports" not in _audit_events(app)


def test_save_ports_persists_audits_applies_and_snapshots_pre_change_config(
        client, app, apply_spy):
    login(client, ADMIN)
    before = _settings(app, "https_port", "http_port", "internal_app_port")
    response = _post_ports(client)
    assert response.status_code == 200
    assert "Configuration applied" in _body(response)
    after = _settings(app, "https_port", "http_port", "internal_app_port",
                      "http_mode", "previous_good_config",
                      "applied_network_config", "network_config_version")
    assert after["https_port"] == VALID_HTTPS_PORT
    assert after["http_port"] == VALID_HTTP_PORT
    assert after["internal_app_port"] == VALID_INTERNAL_PORT
    assert after["http_mode"] == "redirect"
    assert after["network_config_version"] == 1
    assert after["previous_good_config"]["https_port"] == before["https_port"]
    assert after["previous_good_config"]["http_port"] == before["http_port"]
    assert after["applied_network_config"]["https_port"] == VALID_HTTPS_PORT
    assert len(apply_spy) == 1

    audits = {row["event"]: row for row in _audit_rows(app)}
    assert audits["network.ports"]["reason"] == REASON
    assert audits["network.applied"]["reason"] == REASON
    changes = {entry["field"]: entry
               for entry in audits["network.ports"]["expanded_changes"]}
    assert changes["https_port"]["old"] == before["https_port"]
    assert changes["https_port"]["new"] == VALID_HTTPS_PORT


def test_save_ports_apply_failure_is_audited_without_crashing(client, app, monkeypatch):
    login(client, ADMIN)

    def fail_apply(_app, _settings, **_kwargs):
        raise NetApplyError("simulated apply failure", stderr="backend stderr")

    monkeypatch.setattr(system_routes, "detect_address_candidates", lambda: [])
    monkeypatch.setattr(system_routes, "apply_config", fail_apply)
    response = _post_ports(client)
    assert response.status_code == 200
    assert "Configuration NOT applied" in _body(response)
    events = _audit_events(app)
    assert "network.ports" in events
    assert "network.apply_failed" in events
    assert "network.applied" not in events


def test_generate_certificate_requires_admin_and_valid_selection(client, app):
    login(client, TESTER)
    response = client.post(GENERATE_URL, data={"reason": REASON},
                           follow_redirects=True)
    assert response.status_code == 403

    login(client, ADMIN)
    response = client.post(GENERATE_URL, data={"reason": REASON},
                           follow_redirects=True)
    assert "Select at least one hostname/IP" in _body(response)
    assert "cert.generated" not in _audit_events(app)


def test_generate_certificate_requires_reason_before_writing_material(client, app):
    login(client, ADMIN)
    response = client.post(
        GENERATE_URL,
        data={"san_hosts": ["localhost"], "reason": ""},
        follow_redirects=True)
    assert REASON_TEXT in _body(response)
    assert not (Path(app.config["CERT_DIR"]) / "private-key.pem").exists()
    assert "cert.generated" not in _audit_events(app)


def test_generate_certificate_error_is_flashed_without_settings_or_audit(
        client, app, monkeypatch):
    login(client, ADMIN)

    def fail_generate(_hosts, _cert_dir):
        raise CertificateError("simulated generation failure")

    monkeypatch.setattr(system_routes, "generate_local", fail_generate)
    monkeypatch.setattr(system_routes, "detect_address_candidates", lambda: [])
    response = client.post(
        GENERATE_URL,
        data={"san_hosts": ["localhost"], "reason": REASON},
        follow_redirects=True)
    assert "simulated generation failure" in _body(response)
    assert _settings(app, "certificate_mode")["certificate_mode"] == ""
    assert "cert.generated" not in _audit_events(app)


def test_generate_certificate_success_writes_material_audits_and_applies(
        client, app, apply_spy):
    login(client, ADMIN)
    response = client.post(
        GENERATE_URL,
        data={"san_hosts": ["localhost", "127.0.0.1"], "reason": REASON},
        follow_redirects=True)
    assert response.status_code == 200
    assert "Local CA generated" in _body(response)
    cert_dir = Path(app.config["CERT_DIR"])
    assert (cert_dir / "fullchain.pem").is_file()
    assert (cert_dir / "private-key.pem").is_file()
    assert (cert_dir / "local-ca.pem").is_file()
    assert stat.S_IMODE((cert_dir / "private-key.pem").stat().st_mode) == 0o600
    values = _settings(app, "certificate_mode", "certificate_reference",
                       "certificate_public_metadata")
    assert values["certificate_mode"] == "local"
    assert values["certificate_reference"] == "certs/fullchain.pem"
    assert values["certificate_public_metadata"]["mode"] == "local"
    audits = {row["event"]: row for row in _audit_rows(app)}
    assert audits["cert.generated"]["reason"] == REASON
    assert audits["network.applied"]["reason"] == REASON
    assert "PRIVATE KEY" not in audits["cert.generated"]["detail_full"]
    assert len(apply_spy) == 1


def _import_payload(chain, key_pem=None, intermediates=b""):
    return {
        "certificate": (io.BytesIO(chain["cert_pem"]), CERT_CHAIN_NAME),
        "private_key": (io.BytesIO(key_pem or chain["key_pem"]), KEY_NAME),
        "intermediates": (io.BytesIO(intermediates), "intermediates.pem"),
        "reason": REASON,
    }


def test_import_certificate_requires_admin_and_valid_files(client, app):
    chain = simple_chain(host="localhost")
    login(client, TESTER)
    response = client.post(IMPORT_URL, data=_import_payload(chain),
                           content_type="multipart/form-data",
                           follow_redirects=True)
    assert response.status_code == 403

    login(client, ADMIN)
    response = client.post(IMPORT_URL, data={"reason": REASON},
                           content_type="multipart/form-data",
                           follow_redirects=True)
    assert "Certificate and matching private key files are required" in _body(response)
    assert "cert.imported" not in _audit_events(app)


def test_import_certificate_requires_reason_before_mutation(client, app):
    chain = simple_chain(host="localhost")
    login(client, ADMIN)
    data = _import_payload(chain)
    data["reason"] = ""
    response = client.post(IMPORT_URL, data=data,
                           content_type="multipart/form-data",
                           follow_redirects=True)
    assert REASON_TEXT in _body(response)
    assert not (Path(app.config["CERT_DIR"]) / "fullchain.pem").exists()
    assert _settings(app, "certificate_mode")["certificate_mode"] == ""
    assert "cert.imported" not in _audit_events(app)


def test_import_certificate_rejects_mismatched_key_with_audit_and_no_write(client, app):
    chain = simple_chain(host="localhost")
    login(client, ADMIN)
    data = _import_payload(chain, key_pem=private_key_pem(new_key()))
    response = client.post(IMPORT_URL, data=data,
                           content_type="multipart/form-data",
                           follow_redirects=True)
    assert "Certificate rejected" in _body(response)
    assert "private key does not match" in _body(response)
    assert not (Path(app.config["CERT_DIR"]) / "fullchain.pem").exists()
    events = _audit_events(app)
    assert "cert.import_rejected" in events
    assert "cert.imported" not in events


def test_import_certificate_success_stores_metadata_audits_and_applies(
        client, app, apply_spy):
    chain = simple_chain(host="localhost")
    login(client, ADMIN)
    response = client.post(IMPORT_URL, data=_import_payload(chain),
                           content_type="multipart/form-data",
                           follow_redirects=True)
    assert response.status_code == 200
    assert "Certificate stored" in _body(response)
    cert_dir = Path(app.config["CERT_DIR"])
    assert (cert_dir / "fullchain.pem").read_bytes() == chain["cert_pem"]
    assert (cert_dir / "private-key.pem").read_bytes() == chain["key_pem"]
    values = _settings(app, "certificate_mode", "certificate_public_metadata")
    assert values["certificate_mode"] == "imported"
    assert values["certificate_public_metadata"]["mode"] == "imported"
    audits = {row["event"]: row for row in _audit_rows(app)}
    assert audits["cert.imported"]["reason"] == REASON
    assert audits["network.applied"]["reason"] == REASON
    assert len(apply_spy) == 1


@pytest.mark.parametrize(
    ("url", "message"),
    [
        (APPLY_URL, "Invalid network apply request."),
        (ROLLBACK_URL, "Invalid network rollback request."),
    ],
)
def test_apply_and_rollback_invalid_forms_stop_before_mutation(
        client, app, monkeypatch, url, message):
    login(client, ADMIN)
    monkeypatch.setattr(system_routes.ApplyForm, "validate_on_submit",
                        lambda _form: False)
    before = _settings(app, "network_config_version")["network_config_version"]
    response = client.post(url, data={"reason": REASON}, follow_redirects=True)
    assert message in _body(response)
    assert _settings(app, "network_config_version")["network_config_version"] == before
    assert "network.applied" not in _audit_events(app)
    assert "network.rollback" not in _audit_events(app)


def test_apply_requires_admin_reason_and_valid_form(client, app, apply_spy):
    login(client, TESTER)
    response = client.post(APPLY_URL, data={"reason": REASON},
                           follow_redirects=True)
    assert response.status_code == 403

    login(client, ADMIN)
    before = _settings(app, "network_config_version")["network_config_version"]
    response = client.post(APPLY_URL, data={"reason": ""},
                           follow_redirects=True)
    assert response.status_code == 200
    assert REASON_TEXT in _body(response)
    assert _settings(app, "network_config_version")["network_config_version"] == before
    assert "network.applied" not in _audit_events(app)
    assert len(apply_spy) == 0

    response = client.post(APPLY_URL, data={"reason": REASON},
                           follow_redirects=True)
    assert "Configuration applied" in _body(response)
    assert _settings(app, "network_config_version")["network_config_version"] == before + 1
    audits = {row["event"]: row for row in _audit_rows(app)}
    assert audits["network.applied"]["reason"] == REASON
    assert len(apply_spy) == 1


def _seed_previous_good(app):
    snapshot = {
        "https_port": 9443,
        "http_port": 9080,
        "http_mode": "redirect",
        "local_host": "localhost",
        "external_enabled": False,
        "external_host": "",
        "certificate_mode": "local",
    }
    _set_settings(app, {
        "previous_good_config": snapshot,
        "https_port": 18443,
        "http_mode": "off",
        "certificate_mode": "imported",
    })
    return snapshot


def test_rollback_requires_admin_and_reason_before_mutation(client, app):
    login(client, TESTER)
    response = client.post(ROLLBACK_URL, data={"reason": REASON},
                           follow_redirects=True)
    assert response.status_code == 403

    snapshot = _seed_previous_good(app)
    login(client, ADMIN)
    response = client.post(ROLLBACK_URL, data={"reason": ""},
                           follow_redirects=True)
    assert REASON_TEXT in _body(response)
    values = _settings(app, "https_port", "http_mode", "certificate_mode")
    assert values["https_port"] == 18443
    assert values["http_mode"] == "off"
    assert values["certificate_mode"] == "imported"
    assert "network.rollback" not in _audit_events(app)
    assert snapshot["https_port"] == 9443


def test_rollback_restores_snapshot_and_audits_reason(client, app):
    _seed_previous_good(app)
    login(client, ADMIN)
    response = client.post(ROLLBACK_URL, data={"reason": REASON},
                           follow_redirects=True)
    assert response.status_code == 200
    assert "Rolled back" in _body(response)
    values = _settings(app, "https_port", "http_mode", "certificate_mode")
    assert values["https_port"] == 9443
    assert values["http_mode"] == "redirect"
    assert values["certificate_mode"] == "local"
    audits = {row["event"]: row for row in _audit_rows(app)}
    assert audits["network.rollback"]["reason"] == REASON


def test_rollback_without_snapshot_reports_recoverable_error(client, app):
    login(client, ADMIN)
    response = client.post(ROLLBACK_URL, data={"reason": REASON},
                           follow_redirects=True)
    assert "no previous good configuration" in _body(response)
    assert "network.rollback" not in _audit_events(app)


def test_download_ca_reports_missing_local_ca_file(client, app):
    _set_settings(app, {"certificate_mode": "local"})
    login(client, ADMIN)
    response = client.get("/system/network/ca.pem", follow_redirects=True)
    assert "Local CA file missing" in _body(response)


def test_download_ca_exports_only_public_ca_material(client, app, tmp_path):
    cert_dir = Path(app.config["CERT_DIR"])
    generate_local(["localhost"], cert_dir)
    _set_settings(app, {"certificate_mode": "local"})
    login(client, ADMIN)
    response = client.get("/system/network/ca.pem")
    assert response.status_code == 200
    assert b"BEGIN CERTIFICATE" in response.data
    assert b"PRIVATE KEY" not in response.data

    _set_settings(app, {"certificate_mode": "imported"})
    response = client.get("/system/network/ca.pem", follow_redirects=True)
    assert "No locally generated CA exists" in _body(response)


# ---------------------------------------------------------------------------
# Provenance, release metadata and upgrade preservation
# ---------------------------------------------------------------------------

def test_deploy_git_success_failure_and_timeout(monkeypatch, tmp_path):
    def successful_run(cmd, **_kwargs):
        return SimpleNamespace(stdout="abc123\n", returncode=0)

    monkeypatch.setattr(deploy_info.subprocess, "run", successful_run)
    assert deploy_info._git(tmp_path, "rev-parse", "HEAD") == "abc123"

    def failed_run(_cmd, **_kwargs):
        return SimpleNamespace(stdout="ignored", returncode=1)

    monkeypatch.setattr(deploy_info.subprocess, "run", failed_run)
    assert deploy_info._git(tmp_path, "rev-parse", "HEAD") == ""

    def timeout_run(_cmd, **_kwargs):
        raise subprocess.TimeoutExpired("git", 5)

    monkeypatch.setattr(deploy_info.subprocess, "run", timeout_run)
    assert deploy_info._git(tmp_path, "rev-parse", "HEAD") == ""


def test_deploy_marker_git_dirty_and_release_metadata_helpers(monkeypatch, tmp_path):
    missing = tmp_path / "missing"
    assert deploy_info._read_marker(missing) == ""
    marker = tmp_path / "VERSION"
    marker.write_text("2.9.0\n")
    assert deploy_info._read_marker(marker) == "2.9.0"

    outputs = {"status": "", "head": "abc"}
    monkeypatch.setattr(
        deploy_info, "_git",
        lambda _root, *args: outputs["status"] if args[0] == "status" else outputs["head"])
    assert deploy_info._git_dirty(tmp_path, "") == ""
    assert deploy_info._git_dirty(tmp_path, "abc") == "no"
    outputs["status"] = " M file.py"
    assert deploy_info._git_dirty(tmp_path, "abc") == "yes"

    module_dir = tmp_path / "payload" / "testorchestrator"
    release_dir = tmp_path / "payload" / "release"
    release_dir.mkdir(parents=True)
    assert deploy_info._release_metadata(module_dir) == {}
    release_file = release_dir / "release.json"
    release_file.write_text("{not-json")
    assert deploy_info._release_metadata(module_dir) == {}
    release_file.write_text(json.dumps({"version": "2.9.0", "build": "b1"}))
    assert deploy_info._release_metadata(module_dir)["version"] == "2.9.0"


def test_deployed_revision_uses_release_metadata_for_packaged_payload(
        monkeypatch, tmp_path):
    package = tmp_path / "payload" / "testorchestrator"
    release_dir = tmp_path / "payload" / "release"
    package.mkdir(parents=True)
    release_dir.mkdir()
    (release_dir / "release.json").write_text(json.dumps({
        "version": "2.9.0-rc1",
        "build": "build-42",
        "source_rev": "abcdef1234567890",
        "built_at": "2026-01-02T03:04:05Z",
    }))
    monkeypatch.setattr(testorchestrator, "__file__", str(package / "__init__.py"))
    monkeypatch.setattr(deploy_info, "_cache", None)
    monkeypatch.setattr(deploy_info, "_git", lambda *_a: "")
    revision = deploy_info.deployed_revision()
    assert revision["module_path"] == str(package.resolve())
    assert revision["version_file"] == "2.9.0-rc1"
    assert "build-42" in revision["build_stamp"]
    assert "abcdef1234567890" in revision["build_stamp"]
    assert "2026-01-02T03:04:05Z" in revision["build_stamp"]
    assert deploy_info.deployed_revision() == revision


def test_deployed_revision_prefers_version_and_build_markers(
        monkeypatch, tmp_path):
    package = tmp_path / "source" / "testorchestrator"
    package.mkdir(parents=True)
    (package / "VERSION").write_text("2.9.0-source\n")
    (package.parent / "BUILD").write_text("source-build-7\n")
    monkeypatch.setattr(testorchestrator, "__file__", str(package / "__init__.py"))
    monkeypatch.setattr(deploy_info, "_cache", None)
    monkeypatch.setattr(deploy_info, "_git", lambda *_a: "")
    monkeypatch.setattr(
        deploy_info, "_release_metadata",
        lambda _module_dir: {"version": "ignored", "build": "ignored"})
    revision = deploy_info.deployed_revision()
    assert revision["version_file"] == "2.9.0-source"
    assert revision["build_stamp"] == "source-build-7"


def test_ping_reports_release_and_git_fallback_metadata(monkeypatch, client):
    release_revision = {
        "module_path": "/opt/app/payload/testorchestrator",
        "git_head": "",
        "git_branch": "",
        "git_dirty": "",
        "version_file": "2.9.0-rc1",
        "build_stamp": "build-42 abcdef1234567890",
    }
    monkeypatch.setattr(deploy_info, "deployed_revision", lambda: release_revision)
    response = client.get("/api/v1/ping")
    payload = response.get_json()
    assert response.status_code == 200
    assert payload["version"] == "2.9.0-rc1"
    assert payload["build"] == "build-42"
    assert payload["module_path"] == release_revision["module_path"]

    git_revision = {
        "module_path": "/srv/checkout/testorchestrator",
        "git_head": "abcdef1234567890",
        "git_branch": "main",
        "git_dirty": "no",
        "version_file": "",
        "build_stamp": "",
    }
    monkeypatch.setattr(deploy_info, "deployed_revision", lambda: git_revision)
    payload = client.get("/api/v1/ping").get_json()
    assert payload["version"] == "abcdef123456"
    assert payload["build"] == ""
    assert payload["module_path"] == git_revision["module_path"]


def test_payload_tree_reports_absent_and_present_payloads(monkeypatch, tmp_path):
    assert deploy_info.payload_tree(tmp_path) is None
    payload = tmp_path / "payload" / "testorchestrator"
    payload.mkdir(parents=True)
    monkeypatch.setattr(deploy_info, "_git", lambda *_a: "feedbeef")
    tree = deploy_info.payload_tree(tmp_path)
    assert tree["module_path"] == str(payload.resolve())
    assert tree["git_head"] == "feedbeef"


def test_diagnose_reports_absent_path_mismatch_and_stale_payload(
        monkeypatch, tmp_path):
    running = {
        "module_path": str((tmp_path / "running" / "testorchestrator").resolve()),
        "git_head": "aaaaaaaaaaaa",
    }
    monkeypatch.setattr(deploy_info, "deployed_revision", lambda: running)
    absent = deploy_info.diagnose(tmp_path)
    assert absent["payload"] is None
    assert not absent["mismatch"]
    assert absent["warnings"] == []

    payload = tmp_path / "payload" / "testorchestrator"
    payload.mkdir(parents=True)
    monkeypatch.setattr(deploy_info, "_git", lambda *_a: "bbbbbbbbbbbb")
    mismatched = deploy_info.diagnose(tmp_path)
    assert mismatched["mismatch"]
    assert "running code is" in mismatched["warnings"][0]

    running["module_path"] = str(payload.resolve())
    stale = deploy_info.diagnose(tmp_path)
    assert stale["mismatch"]
    assert "stale deployment" in stale["warnings"][0]

    monkeypatch.setattr(deploy_info, "_git", lambda *_a: "aaaaaaaaaaaa")
    clean = deploy_info.diagnose(tmp_path)
    assert not clean["mismatch"]
    assert clean["warnings"] == []


def test_load_release_metadata_valid_missing_incomplete_and_malformed(tmp_path):
    release_dir = tmp_path / "release"
    release_dir.mkdir()
    path = release_dir / "release.json"
    with pytest.raises(release_mod.ReleaseMetadataError,
                       match="Cannot read bundled release metadata"):
        release_mod.load_release_metadata(tmp_path)

    path.write_text(json.dumps({"version": "2.9.0", "build": "b1", "extra": True}))
    data = release_mod.load_release_metadata(tmp_path)
    assert data["version"] == "2.9.0"
    assert data["extra"] is True

    path.write_text(json.dumps({"version": "2.9.0"}))
    with pytest.raises(release_mod.ReleaseMetadataError, match="missing keys"):
        release_mod.load_release_metadata(tmp_path)

    path.write_text("{malformed")
    with pytest.raises(release_mod.ReleaseMetadataError,
                       match="Cannot read bundled release metadata"):
        release_mod.load_release_metadata(tmp_path)


def test_naming_facts_expose_only_current_product_names():
    facts = naming_facts()
    assert facts["product"]["name"] == "Arktos Cryosphere"
    assert facts["product"]["meaning"]
    modules = {module["key"]: module for module in facts["modules"]}
    assert modules["tm"]["name"] == "Arktos Drumlin"
    assert modules["to"]["name"] == "Arktos Firn"
    assert modules["tm"]["purpose"]
    assert modules["to"]["meaning"]
    flattened = json.dumps(facts)
    assert "Test Orchestrator" not in flattened
    assert "TestOrchestratorWeb" not in flattened


def test_update_backup_preserves_existing_certificate_material(tmp_path):
    cert_dir = tmp_path / "certs"
    generate_local(["localhost"], cert_dir)
    backup_file = updater.backup_state(tmp_path / "backups", [cert_dir])
    public = (cert_dir / "fullchain.pem").read_bytes()
    private = (cert_dir / "private-key.pem").read_bytes()
    with tarfile.open(backup_file, "r:gz") as archive:
        names = archive.getnames()
        assert "certs/fullchain.pem" in names
        assert "certs/private-key.pem" in names
        assert archive.extractfile("certs/fullchain.pem").read() == public
        assert archive.extractfile("certs/private-key.pem").read() == private
