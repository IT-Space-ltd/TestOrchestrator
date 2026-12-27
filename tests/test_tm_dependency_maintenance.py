"""Runtime dependency-pin maintenance evidence for the packaged application."""
import json
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name, parse_wheel_filename

REPO = Path(__file__).resolve().parent.parent
RUNTIME = REPO / "requirements.txt"
WHEELHOUSE = REPO / "3rdparty" / "python-wheels"


def _load_build_windows():
    import importlib.util as ilu

    spec = ilu.spec_from_file_location(
        "build_windows", REPO / "build-scripts" / "build_windows.py")
    module = ilu.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _runtime_pins() -> dict[str, str]:
    pins = {}
    for raw in RUNTIME.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        req = Requirement(line.split("#", 1)[0].strip())
        assert len(req.specifier) == 1
        op, version = next(iter(req.specifier)).operator, next(iter(req.specifier)).version
        assert op == "==", f"floating runtime requirement: {line}"
        pins[canonicalize_name(req.name)] = version
    return pins


def test_security_and_compatible_update_pins_are_exact():
    pins = _runtime_pins()
    expected = {
        "urllib3": "2.8.1",
        "idna": "3.22",
        "boto3": "1.45.1",
        "botocore": "1.45.1",
        "s3transfer": "0.19.4",
        "python-dateutil": "4.0.0",
    }
    for name, version in expected.items():
        assert pins.get(name) == version


def test_runtime_transitive_closure_pins_are_explicit():
    pins = _runtime_pins()
    assert pins["psycopg-binary"] == "3.3.10"
    assert pins["jaraco-functools"] == "4.6.0"
    assert pins["more-itertools"] == "11.2.1"
    # python-dateutil 4.x dropped the final runtime consumer of six; the
    # application itself does not import it, so it must not remain bundled.
    assert "six" not in pins


def test_vendored_wheelhouse_exactly_matches_runtime_closure():
    pins = _runtime_pins()
    wheels = {}
    for wheel in WHEELHOUSE.glob("*.whl"):
        name, version, _build, _tags = parse_wheel_filename(wheel.name)
        key = canonicalize_name(name)
        assert key not in wheels, f"duplicate {key} wheel in {WHEELHOUSE}"
        wheels[key] = str(version)
    assert wheels == pins


def test_every_vendored_runtime_wheel_has_license_evidence():
    license_names = [p.name.lower() for p in (REPO / "3rdparty" / "licenses").iterdir() if p.is_file()]
    missing = []
    for wheel in sorted(WHEELHOUSE.glob("*.whl")):
        name, _version, _build, _tags = parse_wheel_filename(wheel.name)
        canonical = canonicalize_name(name)
        stems = {canonical, canonical.replace("-", "_")}
        found = False
        for stem in stems:
            versioned_prefixes = (f"{stem}-", f"{stem}_")
            unversioned = tuple(f"{stem}{suffix}" for suffix in (
                "-license", "-license.txt", "-license.md", "-copying",
                "-license.apache", "-license.bsd",
            ))
            for artifact in license_names:
                if "license" not in artifact and "copying" not in artifact:
                    continue
                if artifact.startswith(versioned_prefixes) or artifact in unversioned:
                    found = True
                    break
            if found:
                break
        if not found:
            missing.append(wheel.name)
    assert missing == []


def test_release_build_python_wheel_pins_are_updated():
    assets = json.loads((REPO / "build-scripts" / "assets.json").read_text(encoding="utf-8"))
    assert assets["buildbot_worker"]["version"] == "4.3.0"
    assert assets["pip_wheel"]["version"] == "26.3.1"


def test_windows_payload_gate_matches_dotted_distribution_metadata(
        tmp_path, monkeypatch):
    """jaraco.functools unpacks as the jaraco namespace package plus
    jaraco_functools-*.dist-info; the completeness gate must recognise that
    wheel metadata shape instead of looking for a literal dotted filename."""
    module = _load_build_windows()

    (tmp_path / "requirements.txt").write_text(
        "jaraco.functools==4.6.0  # cheroot transitive\n",
        encoding="utf-8")
    monkeypatch.setattr(module, "PAYLOAD", tmp_path)
    sitepack = {"jaraco", "jaraco_functools-4.6.0.dist-info"}
    assert module._missing_python_packages(
        sitepack, module._requirement_names()) == []


def test_windows_payload_gate_matches_installed_distribution_shapes(tmp_path):
    """Dotted, dashed and single-module requirements are checked against the
    canonical artifact names produced by real wheel unpacking; the namespace
    directory itself also proves that its dotted distribution is present."""
    module = _load_build_windows()
    site = tmp_path / "site-packages"
    (site / "jaraco" / "functools").mkdir(parents=True)
    (site / "argon2").mkdir()
    (site / "argon2_cffi-25.1.0.dist-info").mkdir()
    (site / "typing_extensions.py").write_text("# module\n", encoding="utf-8")

    names = module._site_package_names(site)
    requirements = ["jaraco.functools", "argon2-cffi", "typing_extensions"]
    assert module._missing_python_packages(names, requirements) == []
    assert module._missing_python_packages(
        names, requirements + ["missing-package"]) == ["missing-package"]
    assert module._missing_python_packages(
        {"flask_cors-1.0.dist-info"}, ["Flask"]) == ["Flask"]
