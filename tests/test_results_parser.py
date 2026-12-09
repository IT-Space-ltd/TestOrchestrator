"""Canonical JUnit parsing + evidence manifest tests (§8–§9)."""


import pytest

from pathlib import PureWindowsPath

from testorchestrator.results import (JunitParseError, _relative_posix,
                                      aggregate_outcome,
                                      build_evidence_manifest,
                                      parse_junit, safe_relpath)


def _write(tmp_path, text):
    p = tmp_path / "report.xml"
    p.write_text(text)
    return p


def test_parse_basic(tmp_path):
    run = parse_junit(_write(tmp_path, """<?xml version="1.0"?>
<testsuite tests="2" failures="1">
  <testcase classname="C1" name="ok" time="1.0"/>
  <testcase classname="C1" name="bad" time="0.5">
    <failure>assert x</failure>
  </testcase>
</testsuite>"""))
    assert len(run.cases) == 2
    assert run.cases[1].status == "failed"
    assert run.cases[1].message == "assert x"
    assert not run.discrepant


def test_skipped_and_error(tmp_path):
    run = parse_junit(_write(tmp_path, """<testsuite tests="2">
  <testcase name="s"><skipped message="n/a"/></testcase>
  <testcase name="e"><error message="boom"/></testcase>
</testsuite>"""))
    assert [c.status for c in run.cases] == ["skipped", "error"]


def test_discrepant_producer_totals(tmp_path):
    """Producer claims 5 tests, file contains 2 — surfaced, not hidden."""
    run = parse_junit(_write(tmp_path, """<testsuite tests="5">
  <testcase name="a"/><testcase name="b"/>
</testsuite>"""))
    assert run.discrepant is True


def test_duplicate_names_counted_as_attempts(tmp_path):
    run = parse_junit(_write(tmp_path, """<testsuite tests="2">
  <testcase name="row"/><testcase name="row"/>
</testsuite>"""))
    assert len(run.cases) == 2  # data rows, not deduplicated


def test_malformed_and_non_junit(tmp_path):
    malformed = _write(tmp_path, "<notxml")
    with pytest.raises(JunitParseError):
        parse_junit(malformed)
    non_junit = _write(tmp_path, "<html><body/></html>")
    with pytest.raises(JunitParseError):
        parse_junit(non_junit)


def test_outcome_semantics():
    class C:
        def __init__(self, s): self.status = s
    assert aggregate_outcome([C("passed")], True) == "passed"
    assert aggregate_outcome([C("skipped"), C("skipped")], True) == "incomplete"
    assert aggregate_outcome([C("passed")], False) == "incomplete"
    assert aggregate_outcome([], True) == "incomplete"  # never zero-test pass
    assert aggregate_outcome([C("passed"), C("failed")], True) == "failed"


def test_safe_relpath_blocks_traversal(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    inside = root / "ok.txt"; inside.write_text("x")
    assert safe_relpath(root, inside) == "ok.txt"
    outside = tmp_path / "evil.txt"; outside.write_text("x")
    with pytest.raises(ValueError):
        safe_relpath(root, outside)


def test_relative_posix_windows_path_boundary():
    """Regression: Windows evidence collection must not compare paths
    against a hard-coded POSIX '/' suffix — that skipped every artifact
    on the Windows controller (live W2 bb:19). rel_path remains the
    portable POSIX form while containment follows platform semantics."""
    root = PureWindowsPath(r"C:\Data\Reports")
    inside = PureWindowsPath(r"C:\Data\Reports\sub\junit.xml")
    assert _relative_posix(root, inside) == "sub/junit.xml"
    sibling_prefix = PureWindowsPath(
        r"C:\Data\Reports-extra\junit.xml")
    with pytest.raises(ValueError):
        _relative_posix(root, sibling_prefix)


def test_manifest_checksums_and_kinds(tmp_path):
    root = tmp_path / "reports"
    root.mkdir()
    (root / "out.xml").write_text("<testsuite/>")
    (root / "shot.png").write_bytes(b"\x89PNG")
    (root / "page.html").write_text("<html/>")
    manifest = build_evidence_manifest(root, junit_files={root / "out.xml"})
    by_name = {m["rel_path"]: m for m in manifest}
    assert by_name["out.xml"]["kind"] == "junit"
    assert by_name["shot.png"]["kind"] == "screenshot"
    assert by_name["page.html"]["active_content"] is True
    assert all(len(m["sha256"]) == 64 for m in manifest)


def test_parse_jest_contract(tmp_path):
    """jest's --json outputFile is the declared results contract —
    a failing run must yield failed canonical cases, not zero rows."""
    from testorchestrator.results import JestParseError, parse_jest

    p = tmp_path / "jest.json"
    p.write_text("""{
      "numTotalTests": 2, "numFailedTests": 1, "numPassedTests": 1,
      "numPendingTests": 0, "numTodoTests": 0,
      "testResults": [{
        "name": "/proj/smoke.test.js",
        "assertionResults": [
          {"ancestorTitles": ["smoke"], "title": "passes",
           "status": "passed", "duration": 12},
          {"ancestorTitles": ["smoke"], "title": "fails",
           "status": "failed", "duration": 3,
           "failureMessages": ["expect(1).toBe(2)"]}
        ]
      }]
    }""")
    run = parse_jest(p)
    assert len(run.cases) == 2
    assert run.cases[0].classname == "smoke.test.js"
    assert run.cases[0].name == "smoke passes"
    assert run.cases[1].status == "failed"
    assert "toBe(2)" in run.cases[1].message
    assert run.cases[1].duration_s == pytest.approx(0.003)
    assert not run.discrepant


def test_parse_jest_pending_and_discrepant(tmp_path):
    from testorchestrator.results import JestParseError, parse_jest

    p = tmp_path / "jest.json"
    p.write_text("""{"numTotalTests": 3, "testResults": [{
        "name": "/proj/a.test.js",
        "assertionResults": [
          {"title": "one", "status": "passed"},
          {"title": "two", "status": "pending"}
        ]}]}""")
    run = parse_jest(p)
    assert [c.status for c in run.cases] == ["passed", "skipped"]
    assert run.discrepant  # producer claims 3, only 2 parsed

    bad = tmp_path / "jest.json"
    bad.write_text("not json")
    with pytest.raises(JestParseError):
        parse_jest(bad)
    other = tmp_path / "jest.json"
    other.write_text("{}")
    with pytest.raises(JestParseError):
        parse_jest(other)
