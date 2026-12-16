"""Licence/display product-name separation regression tests."""

import base64
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from testorchestrator import licensing
from testorchestrator.branding import (
    PRODUCT_DISPLAY_NAME, TM_DISPLAY_NAME, TO_DISPLAY_NAME)

KEY = Ed25519PrivateKey.generate()
PUBLIC_KEY = KEY.public_key().public_bytes(
    serialization.Encoding.PEM,
    serialization.PublicFormat.SubjectPublicKeyInfo,
)


def _code(product: object, licence_id: str = "LIC-1") -> str:
    payload = {
        "version": 1,
        "key_id": "test",
        "licence_id": licence_id,
        "product": product,
        "customer": "Example customer",
        "valid_from": "2026-01-01T00:00:00+00:00",
        "valid_until": "2027-01-01T00:00:00+00:00",
    }
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":")).encode()
    signature = KEY.sign(canonical)
    return (
        "TO1."
        + base64.urlsafe_b64encode(canonical).decode().rstrip("=")
        + "."
        + base64.urlsafe_b64encode(signature).decode().rstrip("=")
    )


@pytest.fixture(autouse=True)
def verification_key():
    previous = dict(licensing._VERIFY_KEYS)
    previous_prod_loaded = licensing._PROD_LOADED
    licensing._VERIFY_KEYS.clear()
    licensing.register_key("test", PUBLIC_KEY)
    yield
    licensing._VERIFY_KEYS.clear()
    licensing._VERIFY_KEYS.update(previous)
    licensing._PROD_LOADED = previous_prod_loaded


def test_existing_signed_product_payload_still_validates():
    assert licensing.PRODUCT == "TestOrchestrator"
    parsed = licensing.parse(_code(licensing.PRODUCT, licence_id="OLD"))
    assert not isinstance(parsed, str)
    assert parsed["product"] == "TestOrchestrator"


def test_display_name_is_separate_and_future_product_payload_validates():
    assert PRODUCT_DISPLAY_NAME == "Arktos Cryosphere"
    assert PRODUCT_DISPLAY_NAME != licensing.PRODUCT
    from testorchestrator import modules
    from testorchestrator.main.routes import APP_NAME
    assert APP_NAME == PRODUCT_DISPLAY_NAME
    assert modules.MODULES[modules.MODULE_TM]["name"] == TM_DISPLAY_NAME
    assert modules.MODULES[modules.MODULE_TO]["name"] == TO_DISPLAY_NAME
    assert licensing.LICENSE_PRODUCT_ARKTOS == PRODUCT_DISPLAY_NAME
    parsed = licensing.parse(
        _code(licensing.LICENSE_PRODUCT_ARKTOS, licence_id="NEW"))
    assert not isinstance(parsed, str)
    assert parsed["product"] == PRODUCT_DISPLAY_NAME


def test_wrong_product_payload_still_rejected_and_format_is_stable():
    assert licensing.FORMAT == "TO1"
    assert _code(licensing.PRODUCT).startswith("TO1.")
    assert (
        licensing.parse(_code("Other", licence_id="BAD"))
        == "wrong product")
    assert licensing.parse(_code([], licence_id="BADTYPE")) == "wrong product"


def test_suite_display_name_is_centralized_for_templates(app):
    assert (
        app.jinja_env.globals["product_display_name"]
        == PRODUCT_DISPLAY_NAME)
    project_root = Path(__file__).resolve().parents[1]
    roots = (
        project_root / "testorchestrator" / "templates",
        project_root / "testorchestrator" / "tm" / "templates",
    )
    offenders = []
    for root in roots:
        offenders.extend(
            str(path.relative_to(project_root))
            for path in sorted(root.rglob("*.html"))
            if PRODUCT_DISPLAY_NAME in path.read_text(encoding="utf-8")
        )
    assert offenders == []


def test_generated_display_surfaces_use_display_constant(app):
    from types import SimpleNamespace

    from testorchestrator.backup import BackupError, parse_header
    from testorchestrator.ci_routes import _snippet_for

    with pytest.raises(BackupError) as excinfo:
        parse_header(b"not-a-backup")
    assert str(excinfo.value) == (
        f"not an {PRODUCT_DISPLAY_NAME} backup file")

    with app.test_request_context("/"):
        snippet = _snippet_for(
            "github-actions", SimpleNamespace(id="project-1"))
    assert f"Push results to {PRODUCT_DISPLAY_NAME}" in snippet


def test_licensing_module_remains_standalone_importable():
    import importlib.util

    module_path = (
        Path(__file__).resolve().parents[1]
        / "testorchestrator" / "licensing.py")
    spec = importlib.util.spec_from_file_location(
        "to_licensing_standalone_check", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.PRODUCT == "TestOrchestrator"
    assert module.ACCEPTED_LICENSE_PRODUCTS == frozenset(
        {"TestOrchestrator", "Arktos Cryosphere"})

