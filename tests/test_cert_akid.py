"""Regression: install-minted leaf certificates must include an Authority
Key Identifier — strict modern TLS clients (Python 3.14/OpenSSL 3.x,
e.g. the ingestion client on a current CI worker) refuse chains whose
leaf cannot key-validate its issuer (defect caught in live Jenkins
acceptance). Real generation, not source inspection."""
from cryptography import x509


def test_generated_leaf_carries_matching_akid(tmp_path):
    from testorchestrator.certs import generate_local
    generate_local(["localhost"], tmp_path)
    chain = (tmp_path / "fullchain.pem").read_bytes()
    certs = []
    for block in chain.split(b"-----END CERTIFICATE-----"):
        if b"-----BEGIN CERTIFICATE-----" in block:
            certs.append(x509.load_pem_x509_certificate(
                block + b"-----END CERTIFICATE-----\n"))
    leaf, ca = certs[0], certs[1]
    akid = leaf.extensions.get_extension_for_class(
        x509.AuthorityKeyIdentifier).value
    skid = ca.extensions.get_extension_for_class(
        x509.SubjectKeyIdentifier).value
    assert akid.key_identifier == skid.digest, \
        "leaf AKID must match CA SKID — strict clients build chains by it"
