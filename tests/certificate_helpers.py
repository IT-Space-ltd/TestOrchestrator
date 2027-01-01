"""Small real-certificate builders shared by certificate behavior tests."""

import ipaddress
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


def new_key(size=2048):
    return rsa.generate_private_key(public_exponent=65537, key_size=size)


def private_key_pem(key):
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    )


def encrypted_private_key_pem(key, password=b"correct horse battery staple"):
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.BestAvailableEncryption(password),
    )


def certificate_pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM)


def self_signed_ca(common_name="Test Root CA", key=None, days=365):
    key = key or new_key(3072)
    now = datetime.now(timezone.utc)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    return key, cert


def intermediate_ca(root_key, root_cert, common_name="Test Intermediate CA"):
    key = new_key(3072)
    now = datetime.now(timezone.utc)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(root_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=180))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .sign(root_key, hashes.SHA256())
    )
    return key, cert


def issue_leaf(
        issuer_key,
        issuer_cert,
        common_name="test leaf",
        key=None,
        dns_names=(),
        ip_addresses=(),
        not_before=None,
        not_after=None,
        include_san=True):
    key = key or new_key()
    now = datetime.now(timezone.utc)
    not_before = not_before or now - timedelta(days=1)
    not_after = not_after or now + timedelta(days=90)
    builder = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, common_name)]))
        .issuer_name(issuer_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(not_before)
        .not_valid_after(not_after)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
    )
    if include_san:
        names = [x509.DNSName(name) for name in dns_names]
        names.extend(
            x509.IPAddress(ipaddress.ip_address(address))
            for address in ip_addresses
        )
        builder = builder.add_extension(
            x509.SubjectAlternativeName(names), critical=False)
    return key, builder.sign(issuer_key, hashes.SHA256())


def simple_chain(host="tests.example.com"):
    ca_key, ca_cert = self_signed_ca()
    leaf_key, leaf = issue_leaf(ca_key, ca_cert, dns_names=[host])
    return {
        "ca_key": ca_key,
        "ca_cert": ca_cert,
        "leaf_key": leaf_key,
        "leaf": leaf,
        "cert_pem": certificate_pem(leaf) + certificate_pem(ca_cert),
        "key_pem": private_key_pem(leaf_key),
        "host": host,
    }
