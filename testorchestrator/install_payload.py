"""Installed-payload layout contract shared by package builders and installers.

This module is intentionally dependency-free: ``scripts/install.py`` loads it
by path before the application environment exists, while the frozen ``toctl``
installer imports it normally. Every root listed here is part of the supported
installed payload. ``scripts/build_bundle.py`` uses the same contract to refuse
a release archive whose checksum manifest contains files no installer would
copy.

The frozen onedir is the one special case: the archive carries it as ``app/``
and the frozen installer copies that directory in addition to these shared
roots. Everything else — including validation-pack documentation, manuals,
automated GX evidence tests and downloadable packaging assets — is release
evidence or runtime payload and must survive installation.
"""

PAYLOAD_DIRECTORIES = (
    "testorchestrator",
    "release",
    "3rdparty",
    "migrations",
    "deploy",
    "scripts",
    "tools",
    "packaging",
    "docs",
    "Manuals-Doc",
    "assets",
    "tests",
    "examples",
)

PAYLOAD_FILES = (
    "wsgi.py",
    "requirements.txt",
    "README.md",
    "CHANGELOG.md",
    "install.sh",
)

PAYLOAD_ITEMS = PAYLOAD_DIRECTORIES + PAYLOAD_FILES

GX_TEST_FILES = (
    "tests/conftest.py",
    "tests/bb_local_stub.py",
    "tests/gx_traceability.json",
    "tests/test_tm_audit_foundation.py",
    "tests/test_tm_audit_integrity.py",
    "tests/test_tm_audit_plain_english.py",
    "tests/test_tm_audit_review.py",
    "tests/test_tm_time_handling.py",
    "tests/test_tm_signatures.py",
    "tests/test_tm_operational_log_gx.py",
    "tests/test_tm_operational_log_acceptance.py",
    "tests/test_tm_alarms.py",
    "tests/test_tm_validation_support.py",
    "tests/test_tm_delta3_acceptance.py",
)

REQUIRED_PAYLOAD_FILES = (
    "testorchestrator/__init__.py",
    "wsgi.py",
    "3rdparty/reporting_labs/__init__.py",
    "3rdparty/reporting_labs/LICENSE",
    "docs/validation-pack/README.md",
    *GX_TEST_FILES,
    "release/release.json",
    "release/installation-manifest.json",
)
