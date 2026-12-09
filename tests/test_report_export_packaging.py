"""Approved report-export dependency packaging evidence (2.8.0)."""
import hashlib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_pdf_export_requirements_wheels_and_hashes():
    requirements = (REPO / "requirements.txt").read_text()
    for pin in ("fpdf2==2.9.0", "Pillow==13.0.0", "fonttools==4.69.1",
                "python-docx==1.2.0", "lxml==6.2.1",
                "openpyxl==3.1.5", "et-xmlfile==2.0.0"):
        assert pin in requirements
    wheels = REPO / "3rdparty" / "python-wheels"
    expected = {
        "fpdf2-2.9.0-py3-none-any.whl":
            "e57f9eb183a61bbfc1a16ccb3eb68654f9ef3de0d9a78e37015a0df2eb29ab89",
        "fonttools-4.69.1-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl":
            "b5d90b9fac1989a85661c3e4b2a9d482f98b62b7fdc817178f117a26e7329118",
        "pillow-13.0.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl":
            "42d63be3af4f9b951b199b0a9d23365d37ab14687e6d77b74940432c8515c4ca",
        "python_docx-1.2.0-py3-none-any.whl":
            "3fd478f3250fbbbfd3b94fe1e985955737c145627498896a8a6bf81f4baf66c7",
        "lxml-6.2.1-cp312-cp312-manylinux_2_26_x86_64.manylinux_2_28_x86_64.whl":
            "0871dd64bfd2e230a8ed6d05edcd94add024f8449f973a19dfec53708917ffc8",
        "openpyxl-3.1.5-py2.py3-none-any.whl":
            "5282c12b107bffeef825f4617dc029afaf41d0ea60823bbb665ef3079dc79de2",
        "et_xmlfile-2.0.0-py3-none-any.whl":
            "7a91720bc756843502c3b7504c77b8fe44217c85c537d85037f0f536151b2caa",
    }
    for name, digest in expected.items():
        path = wheels / name
        assert path.is_file(), name
        assert _sha256(path) == digest


def test_pdf_export_lgpl_font_licenses_and_corresponding_source():
    licenses = REPO / "3rdparty" / "licenses"
    lgpl = (licenses / "fpdf2-2.9.0-LICENSE.txt").read_text()
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in lgpl
    assert "Version 3, 29 June 2007" in lgpl
    for name in ("fpdf2-2.9.0-sRGB2014.icc.LICENSE.txt",
                 "pillow-13.0.0-LICENSE.txt",
                 "fonttools-4.69.1-LICENSE.txt",
                 "fonttools-4.69.1-LICENSE.external.txt",
                 "python-docx-1.2.0-LICENSE.txt",
                 "lxml-6.2.1-LICENSE.txt",
                 "lxml-6.2.1-LICENSES.txt",
                 "openpyxl-3.1.5-LICENSE.txt",
                 "et-xmlfile-2.0.0-LICENSE.txt",
                 "et-xmlfile-2.0.0-LICENSE.python.txt",
                 "dejavu-fonts-2.37-LICENSE.txt"):
        assert (licenses / name).is_file(), name
    source = REPO / "3rdparty" / "corresponding-sources" / "fpdf2-2.9.0.tar.gz"
    assert source.is_file()
    assert _sha256(source) == "af2e7e06a5a2f9e32e24b146b56f58166142dfff45f55370ab03bfac9c8e3e21"
    notices = (licenses / "THIRD-PARTY-NOTICES.txt").read_text()
    assert "fpdf2 2.9.0" in notices
    assert "LGPL-3.0-only" in notices
    assert "python-docx 1.2.0" in notices
    assert "lxml 6.2.1" in notices
    assert "openpyxl 3.1.5" in notices
    assert "et-xmlfile 2.0.0" in notices
    assert "DejaVu Sans" in notices


def test_pdf_font_assets_exact_upstream_hashes():
    fonts = REPO / "testorchestrator" / "export_assets" / "fonts"
    assert _sha256(fonts / "DejaVuSans.ttf") == \
        "7da195a74c55bef988d0d48f9508bd5d849425c1770dba5d7bfc6ce9ed848954"
    assert _sha256(fonts / "DejaVuSans-Bold.ttf") == \
        "e6476c1b80502924294eed40894c5b18e06c181444ca953e5334262df9c27724"
    assert (fonts / "DejaVu-LICENSE.txt").is_file()


def test_windows_payload_contains_pdf_export_dependencies():
    payload = REPO / "packaging" / "windows" / "app-payload"
    assert (payload / "3rdparty" / "licenses").is_dir(), (
        "windows payload missing or stale: packaging/windows/app-payload is a "
        "gitignored build artifact — assemble/refresh it before running this test")
    if not payload.exists():
        pytest.skip("generated Windows payload is not present in this checkout")
    site = payload / "site-packages"
    for rel in ("fpdf/__init__.py", "fontTools/__init__.py",
                "PIL/Image.py", "docx/__init__.py", "lxml/etree.cp312-win_amd64.pyd",
                "fpdf2-2.9.0.dist-info/METADATA",
                "fonttools-4.69.1.dist-info/METADATA",
                "pillow-13.0.0.dist-info/METADATA",
                "python_docx-1.2.0.dist-info/METADATA",
                "lxml-6.2.1.dist-info/METADATA",
                "openpyxl/__init__.py", "et_xmlfile/__init__.py",
                "openpyxl-3.1.5.dist-info/METADATA",
                "et_xmlfile-2.0.0.dist-info/METADATA"):
        assert (site / rel).is_file(), rel
    assert list((site / "PIL").glob("*.cp312-win_amd64.pyd")), \
        "Windows Pillow native extensions missing"
    fonts = payload / "testorchestrator" / "export_assets" / "fonts"
    assert (fonts / "DejaVuSans.ttf").is_file()
    assert (fonts / "DejaVuSans-Bold.ttf").is_file()
    lic = payload / "3rdparty" / "licenses"
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in \
        (lic / "fpdf2-2.9.0-LICENSE.txt").read_text()
    assert (payload / "3rdparty" / "corresponding-sources" /
            "fpdf2-2.9.0.tar.gz").is_file()
    requirements = (payload / "requirements.txt").read_text()
    assert "fpdf2==2.9.0" in requirements
    assert "python-docx==1.2.0" in requirements
    assert "lxml==6.2.1" in requirements
    assert "openpyxl==3.1.5" in requirements
    assert "et-xmlfile==2.0.0" in requirements


def test_linux_and_windows_builds_include_export_compliance_assets(monkeypatch):
    import sys
    monkeypatch.syspath_prepend(str(REPO / "scripts"))
    import build_bundle
    assert ("3rdparty/corresponding-sources", "docs") in build_bundle.INCLUDE
    assert "3rdparty/corresponding-sources/fpdf2-2.9.0.tar.gz" in \
        build_bundle.REQUIRED
    windows = (REPO / "build-scripts" / "build_windows.py").read_text()
    assert '"3rdparty/corresponding-sources"' in windows
    assert "3rdparty/corresponding-sources/fpdf2-2.9.0.tar.gz" in windows
    spec = (REPO / "packaging" / "pyinstaller" / "app.spec").read_text()
    assert '"fpdf"' in spec
    assert '"PIL"' in spec
    assert '"fontTools"' in spec
    assert "testorchestrator/export_assets" in spec
    assert '"docx"' in spec
    assert '"lxml"' in spec
    assert '"openpyxl"' in spec
    assert '"et_xmlfile"' in spec


def test_frozen_controller_excludes_server_browser_automation_driver():
    spec = (REPO / "packaging" / "pyinstaller" / "app.spec").read_text()
    assert '"playwright"' in spec
    assert "excludes=" in spec


def test_kaleido_is_not_shipped_or_required_for_report_exports():
    assert not (REPO / "3rdparty" / "optional-wheels" / "kaleido").exists()
    assert not (REPO / "scripts" / "install_optional_kaleido.py").exists()
    requirements = (REPO / "requirements.txt").read_text()
    assert "kaleido==" not in requirements


def test_linux_and_windows_builds_do_not_ship_optional_kaleido(monkeypatch):
    import sys
    monkeypatch.syspath_prepend(str(REPO / "scripts"))
    import build_bundle
    assert ("3rdparty/optional-wheels", "optional-python-deps") not in build_bundle.INCLUDE
    assert "scripts/install_optional_kaleido.py" not in build_bundle.REQUIRED
    assert not any("optional-wheels" in item or "kaleido" in item
                   for item in build_bundle.REQUIRED)
    windows = (REPO / "build-scripts" / "build_windows.py").read_text()
    assert "install_optional_kaleido" not in windows
    assert "optional-wheels" not in windows
    payload = REPO / "packaging" / "windows" / "app-payload"
    if payload.exists():
        assert not (payload / "site-packages" / "kaleido").exists()
