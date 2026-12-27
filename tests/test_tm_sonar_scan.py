"""Focused unit coverage for the versioned SonarLint batch gate."""

import json
import zipfile

import pytest

from tools import sonar_scan


def diagnostic(rule="python:S100", message="Major finding", impact=2, line=4):
    return {
        "range": {"start": {"line": line - 1, "character": 0}},
        "code": rule,
        "message": message,
        "data": {"impactSeverity": impact},
    }


def results_payload(files):
    return {"schema_version": 1, "files": files, "errors": []}


def test_impact_rank_uses_sonar_ordinal_and_fails_closed_when_missing():
    assert sonar_scan.impact_rank(diagnostic(impact=0)) == 0
    assert sonar_scan.impact_rank(diagnostic(impact=4)) == 4
    assert sonar_scan.impact_rank({"message": "no metadata"}) == sonar_scan.MAJOR_THRESHOLD


def test_gate_fails_major_only_when_file_changed():
    results = results_payload({
        "testorchestrator/tm/changed.py": [diagnostic(impact=2)],
        "testorchestrator/tm/unchanged.py": [diagnostic(impact=3)],
        "testorchestrator/tm/minor.py": [diagnostic(impact=1)],
    })
    report = sonar_scan.evaluate_gate(results, {}, {"testorchestrator/tm/changed.py"})
    assert len(report["violations"]) == 1
    assert report["violations"][0]["path"] == "testorchestrator/tm/changed.py"
    assert report["unbaselined_minor"] == 1


def test_baseline_marks_exact_minor_but_never_suppresses_major(tmp_path):
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({"entries": [{
        "path": "testorchestrator/tm/minor.py",
        "line": 4,
        "rule": "python:S100",
        "message": "Minor finding",
        "justification": "Documented false positive in generated compatibility shim.",
    }]}), encoding="utf-8")
    index = sonar_scan.load_baseline(baseline)
    minor = diagnostic(message="Minor finding", impact=1)
    results = results_payload({"testorchestrator/tm/minor.py": [minor]})
    report = sonar_scan.evaluate_gate(results, index, {"testorchestrator/tm/minor.py"})
    assert report["baselined_minor"] == 1

    major = diagnostic(message="Minor finding", impact=2)
    results = results_payload({"testorchestrator/tm/minor.py": [major]})
    report = sonar_scan.evaluate_gate(results, index, {"testorchestrator/tm/minor.py"})
    assert len(report["violations"]) == 1


def test_baseline_requires_written_justification(tmp_path):
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({"entries": [{
        "path": "testorchestrator/tm/minor.py",
        "rule": "python:S100",
        "message": "Minor finding",
    }]}), encoding="utf-8")
    with pytest.raises(sonar_scan.ScanError, match="justification"):
        sonar_scan.load_baseline(baseline)


def test_iter_python_files_scans_source_and_tests_without_pycache(tmp_path):
    for relative in (
        "testorchestrator/tm/example.py",
        "tests/test_example.py",
        "tests/__pycache__/ignored.py",
    ):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
    found = [sonar_scan.posix_relpath(path, tmp_path) for path in sonar_scan.iter_python_files(tmp_path)]
    assert found == ["testorchestrator/tm/example.py", "tests/test_example.py"]


def test_analysis_progress_event_accepts_only_analysis_begin_and_end():
    begin = {
        "method": "$/progress",
        "params": {"token": "analysis-1", "value": {"kind": "begin", "title": "Analyzing 1 file"}},
    }
    end = {
        "method": "$/progress",
        "params": {"token": "analysis-1", "value": {"kind": "end"}},
    }
    unrelated = {
        "method": "$/progress",
        "params": {"token": "sync-1", "value": {"kind": "begin", "title": "Synchronizing"}},
    }
    assert sonar_scan.analysis_progress_event(begin) == ("begin", "analysis-1")
    assert sonar_scan.analysis_progress_event(end) == ("end", "analysis-1")
    assert sonar_scan.analysis_progress_event(unrelated) is None


def test_check_parser_accepts_scan_and_gate_options():
    args = sonar_scan.build_parser().parse_args([
        "check", "--output", "out.json", "--results", "out.json",
        "--baseline", "baseline.json", "--all-files",
    ])
    assert args.output == "out.json"
    assert args.results == "out.json"
    assert args.all_files is True
    assert args.extension is None


def make_sonarlint_extension(root, version, python_plugin_version=None, legacy_analyzer=False):
    extension = root / f"sonarsource.sonarlint-vscode-{version}-linux-x64"
    server_dir = extension / "server"
    server_dir.mkdir(parents=True)
    server = server_dir / "sonarlint-ls.jar"
    if python_plugin_version:
        with zipfile.ZipFile(server, "w") as archive:
            archive.writestr(
                "ondemand/plugins.properties",
                f"python.plugin.version={python_plugin_version}\n",
            )
    else:
        server.write_bytes(b"server")
    if legacy_analyzer:
        analyzer_dir = extension / "analyzers"
        analyzer_dir.mkdir()
        (analyzer_dir / "sonarpython.jar").write_bytes(b"python analyzer")
    return extension


def test_resolve_extension_selects_newest_installed_language_server(monkeypatch, tmp_path):
    root = tmp_path / "extensions"
    root.mkdir()
    make_sonarlint_extension(root, "6.6.0")
    newest = make_sonarlint_extension(root, "6.10.0")
    incomplete = root / "sonarsource.sonarlint-vscode-9.9.9-linux-x64"
    incomplete.mkdir()
    monkeypatch.setattr(sonar_scan, "SONARLINT_EXTENSION_ROOT", root)

    assert sonar_scan.resolve_extension(None) == newest


def test_resolve_extension_fails_closed_when_no_language_server_is_installed(monkeypatch, tmp_path):
    monkeypatch.setattr(sonar_scan, "SONARLINT_EXTENSION_ROOT", tmp_path / "missing")

    with pytest.raises(sonar_scan.ScanError, match="no SonarLint VSCode language server"):
        sonar_scan.resolve_extension(None)


def test_analyzer_arguments_prefer_legacy_bundled_python_analyzer(tmp_path):
    extension = make_sonarlint_extension(tmp_path, "6.5.0", legacy_analyzer=True)

    assert sonar_scan.analyzer_arguments(extension) == [
        "-analyzers", str(extension / "analyzers" / "sonarpython.jar"),
    ]


def test_analyzer_arguments_use_version_matched_ondemand_python_cache(monkeypatch, tmp_path):
    version = "5.35.0.51447"
    extension = make_sonarlint_extension(tmp_path, "6.6.0", python_plugin_version=version)
    home = tmp_path / "home"
    analyzer = (
        home / ".sonarlint" / "storage" / "ondemand-plugins" / "python" /
        version / f"sonar-python-plugin-{version}.jar"
    )
    analyzer.parent.mkdir(parents=True)
    analyzer.write_bytes(b"python analyzer")
    monkeypatch.setenv("HOME", str(home))

    assert sonar_scan.analyzer_arguments(extension) == ["-analyzers", str(analyzer)]


def test_analyzer_arguments_allow_server_managed_ondemand_download(monkeypatch, tmp_path):
    extension = make_sonarlint_extension(
        tmp_path,
        "6.6.0",
        python_plugin_version="5.35.0.51447",
    )
    monkeypatch.setenv("HOME", str(tmp_path / "empty-home"))

    assert sonar_scan.analyzer_arguments(extension) == []
