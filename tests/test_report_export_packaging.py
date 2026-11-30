"""Approved report-export dependency packaging evidence (2.8.0)."""
import hashlib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_pdf_export_requirements_wheels_and_hashes():
    requirements = (REPO / "requirements.txt").read_text()
    for pin in ("fpdf2==2.9.0", "Pillow==13.0.0", "fonttools==4.68.0",
                "python-docx==1.2.0", "lxml==6.1.3",
                "openpyxl==3.1.5", "et-xmlfile==2.0.0"):
        assert pin in requirements
    wheels = REPO / "3rdparty" / "python-wheels"
    expected = {
        "fpdf2-2.9.0-py3-none-any.whl":
            "e57f9eb183a61bbfc1a16ccb3eb68654f9ef3de0d9a78e37015a0df2eb29ab89",
        "fonttools-4.68.0-py3-none-any.whl":
            "d76f8fdcb6936f5e1045a0c9dd721a4bf11112e60d1e243bfa1d39f06a8b3104",
        "pillow-13.0.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl":
            "42d63be3af4f9b951b199b0a9d23365d37ab14687e6d77b74940432c8515c4ca",
        "python_docx-1.2.0-py3-none-any.whl":
            "3fd478f3250fbbbfd3b94fe1e985955737c145627498896a8a6bf81f4baf66c7",
        "lxml-6.1.3-cp312-cp312-manylinux_2_26_x86_64.manylinux_2_28_x86_64.whl":
            "909f4e927bb051f7740d6367285fc60cdcfdaf0258c2dba4ff5ba7eadadc250c",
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
                 "fonttools-4.68.0-LICENSE.txt",
                 "fonttools-4.68.0-LICENSE.external.txt",
                 "python-docx-1.2.0-LICENSE.txt",
                 "lxml-6.1.3-LICENSE.txt",
                 "lxml-6.1.3-LICENSES.txt",
                 "openpyxl-3.1.5-LICENSE.txt",
                 "et-xmlfile-2.0.0-LICENSE.txt",
                 "et-xmlfile-2.0.0-LICENSE.python.txt",
                 "dejavu-fonts-2.37-LICENSE.txt"):
        assert (licenses / name).is_file(), name
    source = REPO / "3rdparty" / "corresponding-sources" / "fpdf2-2.9.0.tar.gz"
    assert source.is_file()
    assert _sha256(source) == "af2e7e06a5a2f9e32e24b146b56f58166142dfff45f55370ab03bfac9c8e3e21"
    notices = (licenses / "THIRD-PARTY-NOTICES.txt").read_text()
    assert "fpdf2 2.9.0" in notices and "LGPL-3.0-only" in notices
    assert "python-docx 1.2.0" in notices and "lxml 6.1.3" in notices
    assert "openpyxl 3.1.5" in notices and "et-xmlfile 2.0.0" in notices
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
                "fonttools-4.68.0.dist-info/METADATA",
                "pillow-13.0.0.dist-info/METADATA",
                "python_docx-1.2.0.dist-info/METADATA",
                "lxml-6.1.3.dist-info/METADATA",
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
    assert "lxml==6.1.3" in requirements
    assert "openpyxl==3.1.5" in requirements
    assert "et-xmlfile==2.0.0" in requirements


def test_linux_and_windows_builds_include_export_compliance_assets():
    import sys
    sys.path.insert(0, str(REPO / "scripts"))
    import build_bundle
    assert ("3rdparty/corresponding-sources", "docs") in build_bundle.INCLUDE
    assert "3rdparty/corresponding-sources/fpdf2-2.9.0.tar.gz" in \
        build_bundle.REQUIRED
    windows = (REPO / "build-scripts" / "build_windows.py").read_text()
    assert '"3rdparty/corresponding-sources"' in windows
    assert "3rdparty/corresponding-sources/fpdf2-2.9.0.tar.gz" in windows
    spec = (REPO / "packaging" / "pyinstaller" / "app.spec").read_text()
    assert '"fpdf"' in spec and '"PIL"' in spec and '"fontTools"' in spec
    assert "testorchestrator/export_assets" in spec
    assert '"docx"' in spec and '"lxml"' in spec
    assert '"openpyxl"' in spec and '"et_xmlfile"' in spec


def test_optional_kaleido_wheels_hashes_licenses_and_installer_script(tmp_path):
    wheels = REPO / "3rdparty" / "optional-wheels" / "kaleido"
    expected = {
        "kaleido-1.5.2-py3-none-any.whl": "758ae0712881f3ecfa7bac10fdd4eff9597f6561d34b4802d6225191cca1bb17",
        "choreographer-1.4.0-py3-none-any.whl": "8acba7ce8e912e1193628eea5bbfd76ac3d63328e3195b2527c04675f16780f7",
        "logistro-2.0.1-py3-none-any.whl": "06ffa127b9fb4ac8b1972ae6b2a9d7fde57598bf5939cd708f43ec5bba2d31eb",
        "platformdirs-4.14.5-py3-none-any.whl": "8e778c6fa421516f4d3369449f8df3b0e1b72c0e0005fe88e3ec772d0a14e750",
        "simplejson-4.3.0-py3-none-any.whl": "48d5d79d723300b49f18bbd88d786c0410cc58b869c121024a132e2e49f9cf35",
        "packaging-26.3-py3-none-any.whl": "d7193f7c8e4e93f444fde0262bf90af30e16fa0ad0ad44cb553c87339b23cd1c",
    }
    for name, digest in expected.items():
        assert (wheels / name).is_file(), name
        assert _sha256(wheels / name) == digest
    licenses = REPO / "3rdparty" / "licenses"
    for name in ("kaleido-1.5.2-LICENSE.txt",
                 "choreographer-1.4.0-LICENSE.txt",
                 "logistro-2.0.1-LICENSE.txt",
                 "platformdirs-4.14.5-LICENSE.txt",
                 "simplejson-4.3.0-LICENSE.txt",
                 "packaging-26.3-LICENSE.txt"):
        assert (licenses / name).is_file(), name
    target = tmp_path / "site-packages"
    target.mkdir()
    import subprocess
    import sys
    script = REPO / "scripts" / "install_optional_kaleido.py"
    subprocess.run([sys.executable, str(script), "--site-packages", str(target)],
                   check=True, capture_output=True, text=True)
    subprocess.run([sys.executable, str(script), "--site-packages", str(target),
                    "--check"], check=True, capture_output=True, text=True)
    assert (target / "kaleido" / "__init__.py").is_file()
    requirements = (REPO / "requirements.txt").read_text()
    assert "kaleido==" not in requirements  # optional runtime, not a hard install dependency


def test_linux_and_windows_builds_ship_optional_kaleido_wheels_without_installing():
    import sys
    sys.path.insert(0, str(REPO / "scripts"))
    import build_bundle
    assert ("3rdparty/optional-wheels", "optional-python-deps") in build_bundle.INCLUDE
    assert "scripts/install_optional_kaleido.py" in build_bundle.REQUIRED
    assert "3rdparty/optional-wheels/kaleido/kaleido-1.5.2-py3-none-any.whl" in build_bundle.REQUIRED
    windows = (REPO / "build-scripts" / "build_windows.py").read_text()
    assert '"3rdparty/optional-wheels"' in windows
    assert "scripts/install_optional_kaleido.py" in windows
    payload = REPO / "packaging" / "windows" / "app-payload"
    if payload.exists():
        assert (payload / "3rdparty" / "optional-wheels" / "kaleido" /
                "kaleido-1.5.2-py3-none-any.whl").is_file()
        assert (payload / "scripts" / "install_optional_kaleido.py").is_file()
        assert not (payload / "site-packages" / "kaleido").exists()
