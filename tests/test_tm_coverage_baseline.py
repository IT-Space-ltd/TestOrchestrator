"""Focused coverage-baseline infrastructure contracts."""

import csv
import json
import shutil
import sys
from types import SimpleNamespace

import pytest

from tools import coverage_baseline as baseline


def write_rows(path, fieldnames, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def read_rows(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def summary(combined, statements, branches, covered_lines=1, num_statements=1):
    return {
        "covered_lines": covered_lines,
        "num_statements": num_statements,
        "percent_covered": combined,
        "percent_covered_display": str(round(combined)),
        "missing_lines": num_statements - covered_lines,
        "excluded_lines": 0,
        "percent_statements_covered": statements,
        "percent_statements_covered_display": str(round(statements)),
        "num_branches": 2,
        "num_partial_branches": 0,
        "covered_branches": round(branches / 50),
        "missing_branches": 2 - round(branches / 50),
        "percent_branches_covered": branches,
        "percent_branches_covered_display": str(round(branches)),
    }


def coverage_function(combined, statements, branches, start_line, missing):
    return {
        "executed_lines": [],
        "summary": summary(combined, statements, branches),
        "missing_lines": missing,
        "excluded_lines": [],
        "start_line": start_line,
        "executed_branches": [],
        "missing_branches": [],
    }


def test_compress_ranges_collapses_consecutive_missing_lines():
    assert baseline.compress_ranges([9, 3, 4, 5, 7, 9]) == "3-5,7,9"
    assert baseline.compress_ranges([]) == ""


def test_distill_writes_exact_module_and_function_inventory_shape(tmp_path):
    coverage_json = tmp_path / "coverage.json"
    coverage_json.write_text(json.dumps({
        "meta": {"branch_coverage": True},
        "files": {
            "pkg/example.py": {
                "summary": summary(76.19, 80.0, 50.0, covered_lines=8, num_statements=10),
                "missing_lines": [11, 12, 13, 18],
                "functions": {
                    "": coverage_function(100.0, 100.0, 100.0, 1, []),
                    "covered": coverage_function(100.0, 100.0, 100.0, 3, []),
                    "gap": coverage_function(50.0, 60.0, 0.0, 9, [11, 12, 13]),
                },
            },
        },
        "totals": {},
    }), encoding="utf-8")
    modules_out = tmp_path / "modules.csv"
    functions_out = tmp_path / "functions.csv"

    result = baseline.distill_inventory(
        coverage_json, modules_out, functions_out, tmp_path, first_party_scope=False
    )

    assert result == {"modules": 1, "functions": 2, "totals": {}}
    assert read_rows(modules_out) == [{
        "module": "pkg/example.py",
        "coverage_percent": "76.19",
        "statement_percent": "80.00",
        "branch_percent": "50.00",
        "covered_lines": "8",
        "statements": "10",
        "missing_lines": "11-13,18",
        "functions": "2",
        "functions_below_85": "1",
        "zero_coverage_functions": "0",
    }]
    functions = read_rows(functions_out)
    assert [row["function"] for row in functions] == ["covered", "gap"]
    assert functions[1]["missing_lines"] == "11-13"
    assert functions[1]["coverage_percent"] == "50.00"


ITEM_FIELDS = [
    "priority_rank",
    "extension_area",
    "module",
    "module_coverage_percent",
    "module_statement_percent",
    "module_branch_percent",
    "functions_in_item",
    "target_functions",
    "untested_behaviors",
    "test_type",
    "motivating_evidence",
]


def item_row(area, targets, evidence, module="tools/example.py"):
    return {
        "priority_rank": "10",
        "extension_area": area,
        "module": module,
        "module_coverage_percent": "10.00",
        "module_statement_percent": "10.00",
        "module_branch_percent": "0.00",
        "functions_in_item": str(len(targets)),
        "target_functions": "; ".join(targets),
        "untested_behaviors": "real behavior",
        "test_type": "unit",
        "motivating_evidence": evidence,
    }


def write_reconciliation_inputs(tmp_path):
    items = tmp_path / "items.csv"
    write_rows(items, ITEM_FIELDS, [
        item_row("sample close", ["covered"], baseline.SAMPLE_ONLY_EVIDENCE),
        item_row("sample partial", ["covered", "gap"], baseline.SAMPLE_ONLY_EVIDENCE),
        item_row("defect row", ["covered", "also_covered"], "D-WIN-014 defect behavior"),
        item_row("sample missing", ["absent"], baseline.SAMPLE_ONLY_EVIDENCE),
    ])
    full_functions = tmp_path / "full-functions.csv"
    write_rows(full_functions, baseline.FUNCTION_FIELDS, [
        {
            "module": "tools/example.py",
            "function": name,
            "start_line": str(index + 10),
            "coverage_percent": coverage,
            "statement_percent": coverage,
            "branch_percent": coverage,
            "covered_lines": "1",
            "statements": "1",
            "missing_lines": "",
        }
        for index, (name, coverage) in enumerate([
            ("covered", "100.00"),
            ("also_covered", "85.00"),
            ("gap", "40.00"),
        ])
    ])
    full_modules = tmp_path / "full-modules.csv"
    write_rows(full_modules, baseline.MODULE_FIELDS, [{
        "module": "tools/example.py",
        "coverage_percent": "70.00",
        "statement_percent": "75.00",
        "branch_percent": "50.00",
        "covered_lines": "7",
        "statements": "10",
        "missing_lines": "1-3",
        "functions": "3",
        "functions_below_85": "1",
        "zero_coverage_functions": "0",
    }])
    sample_functions = tmp_path / "sample-functions.csv"
    write_rows(sample_functions, baseline.FUNCTION_FIELDS, [{
        "module": "tools/example.py",
        "function": "gap",
        "start_line": "12",
        "coverage_percent": "20.00",
        "statement_percent": "20.00",
        "branch_percent": "0.00",
        "covered_lines": "0",
        "statements": "1",
        "missing_lines": "12",
    }])
    return items, full_functions, full_modules, sample_functions


def test_reconcile_closes_only_pure_sample_rows_and_retains_defect_rows(tmp_path):
    items, full_functions, full_modules, sample_functions = write_reconciliation_inputs(tmp_path)
    refreshed = tmp_path / "refreshed.csv"
    reconciliation = tmp_path / "reconciliation.csv"
    report = tmp_path / "report.json"

    result = baseline.reconcile_inventories(
        items,
        full_functions,
        full_modules,
        refreshed,
        reconciliation,
        report,
        sample_functions,
    )

    refreshed_rows = read_rows(refreshed)
    by_area = {row["extension_area"]: row for row in refreshed_rows}
    assert "sample close" not in by_area
    assert by_area["sample partial"]["target_functions"] == "gap"
    assert by_area["sample partial"]["module_coverage_percent"] == "70.00"
    assert "confirm against full-suite baseline" not in by_area["sample partial"]["motivating_evidence"]
    assert "confirmed as a gap" in by_area["sample partial"]["motivating_evidence"]
    assert by_area["defect row"]["target_functions"] == "covered; also_covered"
    assert "defect/behavior evidence retains" in by_area["defect row"]["motivating_evidence"]
    assert by_area["sample missing"]["target_functions"] == "absent"

    recon_rows = read_rows(reconciliation)
    defect_rows = [row for row in recon_rows if row["extension_area"] == "defect row"]
    assert len(defect_rows) == 2
    assert {row["row_status"] for row in defect_rows} == {"behavior-row-retained"}
    partial_covered = next(
        row for row in recon_rows
        if row["extension_area"] == "sample partial" and row["target_function"] == "covered"
    )
    assert partial_covered["actionable"] == "no"
    missing = next(row for row in recon_rows if row["target_function"] == "absent")
    assert missing["target_status"] == "missing-in-full-inventory"
    assert missing["row_status"] == "inventory-mismatch"
    assert missing["actionable"] == "yes"

    assert result["totals"]["input_item_rows"] == 4
    assert result["totals"]["refreshed_item_rows"] == 3
    assert result["totals"]["closed_sample_only_rows"] == 1
    assert result["totals"]["confirmed_gap_targets"] == 1
    assert result["totals"]["missing_targets"] == 1


def test_validate_coverage_config_requires_branch_parallel_and_all_sources(tmp_path):
    config = tmp_path / ".coveragerc"
    config.write_text("[run]\nbranch = True\nparallel = True\nsource =\n    testorchestrator\n", encoding="utf-8")

    with pytest.raises(baseline.CoverageBaselineError, match="missing measurement sources"):
        baseline.validate_coverage_config(tmp_path)

    config.write_text(
        "[run]\nbranch = True\nparallel = True\nsource =\n"
        + "".join(f"    {source}\n" for source in baseline.REQUIRED_SOURCES)
        + "omit =\n"
        + "".join(f"    {token}\n" for token in baseline.REQUIRED_OMIT_TOKENS),
        encoding="utf-8",
    )
    assert baseline.validate_coverage_config(tmp_path) == config


def make_subprocess_workspace(root):
    (root / "pkg").mkdir()
    (root / "tests").mkdir()
    (root / ".coveragerc").write_text(
        "[run]\nbranch=True\nparallel=True\nsource=\n    .\n    pkg\n"
        "omit=\n    tests/*\n    */tests/*\n",
        encoding="utf-8",
    )
    (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "pkg" / "probe.py").write_text(
        "def branch(flag):\n"
        "    if flag:\n"
        "        return 1\n"
        "    return 0\n",
        encoding="utf-8",
    )
    (root / "tests" / "test_probe.py").write_text(
        "import os\n"
        "import subprocess\n"
        "import sys\n"
        "from pkg.probe import branch\n\n"
        "def test_parent_and_subprocess_branches():\n"
        "    assert branch(True) == 1\n"
        "    subprocess.run([sys.executable, '-c', "
        "'from pkg.probe import branch; assert branch(False) == 0'], "
        "cwd=os.getcwd(), env=dict(os.environ), check=True)\n",
        encoding="utf-8",
    )


def test_measure_default_scope_excludes_external_installed_acceptance_tree(tmp_path):
    workspace = tmp_path / "workspace-with-external-acceptance"
    workspace.mkdir()
    make_subprocess_workspace(workspace)
    (workspace / "tests" / "conftest.py").write_text(
        "ROOT_HELPER = 'ordinary harness'\n",
        encoding="utf-8",
    )
    (workspace / "tests" / "test_harness_contract.py").write_text(
        "from conftest import ROOT_HELPER\n\n"
        "def test_ordinary_harness_remains_importable():\n"
        "    assert ROOT_HELPER == 'ordinary harness'\n",
        encoding="utf-8",
    )
    external = workspace / "tests" / "e2e-ui"
    external.mkdir()
    (external / "conftest.py").write_text(
        "# installed-package acceptance harness; intentionally no ROOT_HELPER\n",
        encoding="utf-8",
    )
    (external / "test_external.py").write_text(
        "def test_external_acceptance_is_not_part_of_coverage_measurement():\n"
        "    assert False, 'must not execute in the source coverage baseline'\n",
        encoding="utf-8",
    )

    manifest = baseline.measure(
        workspace,
        tmp_path / "default-measurement",
        python_executable=sys.executable,
        pytest_args=None,
        replace=True,
    )

    assert manifest["pytest_args"] == list(baseline.DEFAULT_PYTEST_ARGS)
    assert f"--ignore={baseline.EXTERNAL_ACCEPTANCE_TREE}" in manifest["pytest_args"]
    assert manifest["returncodes"]["pytest"] == 0
    assert manifest["pytest_junit"]["tests"] == 2
    assert manifest["pytest_junit"]["failures"] == 0
    measurement_log = (
        tmp_path / "default-measurement" / "measurement.log"
    ).read_text(encoding="utf-8")
    assert "test_external_acceptance_is_not_part" not in measurement_log


def test_measure_combines_parent_and_subprocess_branch_coverage(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    make_subprocess_workspace(workspace)
    output = tmp_path / "measurement"

    manifest = baseline.measure(
        workspace,
        output,
        python_executable=sys.executable,
        pytest_args=["tests", "-q"],
        replace=True,
    )

    assert manifest["returncodes"] == {
        "pytest": 0,
        "combine": 0,
        "json": 0,
        "report": 0,
    }
    assert manifest["subprocess_startup_hook"]["installed"] is True
    assert manifest["pytest_junit"] == {
        "tests": 1,
        "failures": 0,
        "errors": 0,
        "skipped": 0,
    }
    assert manifest["parallel_data_files_before_combine"] >= 2
    assert "child Python processes" in manifest["subprocess_evidence"]
    payload = json.loads((output / "coverage.json").read_text(encoding="utf-8"))
    probe = payload["files"]["pkg/probe.py"]["functions"]["branch"]
    assert probe["summary"]["percent_covered"] == 100.0
    report = (output / "coverage-report.txt").read_text(encoding="utf-8")
    assert "pkg/probe.py" in report
    assert "100%" in report


def test_measure_failure_includes_pytest_evidence_in_error(tmp_path):
    workspace = tmp_path / "failing-workspace"
    workspace.mkdir()
    make_subprocess_workspace(workspace)
    (workspace / "tests" / "test_probe.py").write_text(
        "def test_failure():\n    assert False, 'deliberate measurement failure'\n",
        encoding="utf-8",
    )

    with pytest.raises(baseline.CoverageBaselineError) as excinfo:
        baseline.measure(
            workspace,
            tmp_path / "failed-measurement",
            python_executable=sys.executable,
            pytest_args=["tests", "-q"],
            replace=True,
        )

    message = str(excinfo.value)
    assert "pytest exited 1" in message
    assert "deliberate measurement failure" in message
    assert "partial evidence" in message

    manifest = baseline.measure(
        workspace,
        tmp_path / "allowed-failure-measurement",
        python_executable=sys.executable,
        pytest_args=["tests", "-q"],
        replace=True,
        allow_test_failures=True,
    )
    assert manifest["returncodes"]["pytest"] == 1
    assert manifest["returncodes"]["combine"] == 0
    assert manifest["returncodes"]["json"] == 0
    assert manifest["test_failures_allowed"] is True
    assert manifest["pytest_junit"]["failures"] == 1


def test_baseline_composes_measurement_distillation_and_reconciliation(
        monkeypatch, tmp_path):
    workspace = tmp_path / "repo"
    workspace.mkdir()
    (workspace / ".coveragerc").write_text(
        "[run]\nbranch = True\nparallel = True\nsource =\n"
        + "".join(f"    {source}\n" for source in baseline.REQUIRED_SOURCES)
        + "omit =\n"
        + "".join(f"    {token}\n" for token in baseline.REQUIRED_OMIT_TOKENS),
        encoding="utf-8",
    )
    docs = workspace / "docs"
    docs.mkdir()
    write_reconciliation_inputs(docs)
    out = workspace / ".devin" / "verification" / "coverage-baseline-full-test"
    out.mkdir(parents=True)
    coverage_json = out / "coverage.json"

    (workspace / "tools").mkdir()
    (workspace / "tools" / "example.py").write_text(
        "def gap():\n    return 0\n",
        encoding="utf-8",
    )

    def fake_measure(*_args, **_kwargs):
        coverage_json.write_text(json.dumps({
            "files": {
                "tools/example.py": {
                    "summary": summary(70.0, 75.0, 50.0, covered_lines=7, num_statements=10),
                    "missing_lines": [1, 2, 3],
                    "functions": {
                        "covered": coverage_function(100.0, 100.0, 100.0, 10, []),
                        "also_covered": coverage_function(85.0, 85.0, 85.0, 11, []),
                        "gap": coverage_function(40.0, 40.0, 0.0, 12, [12]),
                    },
                },
            },
            "totals": {"percent_covered": 70.0},
        }), encoding="utf-8")
        return {
            "outputs": {"coverage_json": str(coverage_json)},
            "returncodes": {"pytest": 0},
            "test_failures_allowed": False,
            "parallel_data_files_before_combine": 2,
            "subprocess_startup_hook": {"installed": True, "path": "test-hook"},
        }

    monkeypatch.setattr(baseline, "measure", fake_measure)
    args = SimpleNamespace(
        workspace=str(workspace),
        output_dir=str(out),
        python=sys.executable,
        label="full-test",
        overwrite=False,
        items="docs/items.csv",
        sample_functions="docs/sample-functions.csv",
        pytest_args=["tests/", "-q"],
    )

    manifest = baseline.baseline(args)

    assert manifest["distill"]["modules"] == 1
    assert manifest["reconciliation"]["input_item_rows"] == 4
    assert (docs / "test-coverage-inventory-full-test-modules.csv").is_file()
    assert (docs / "test-coverage-inventory-full-test-functions.csv").is_file()
    assert (docs / "test-coverage-extension-items-full-test.csv").is_file()
    assert (docs / "test-coverage-reconciliation-full-test.csv").is_file()
    report = json.loads((docs / "test-coverage-baseline-full-test.json").read_text(encoding="utf-8"))
    assert report["totals"]["missing_targets"] == 1
    assert report["measurement"]["test_failures_allowed"] is False
    assert "documentation_outputs" in manifest


def test_prepare_output_dir_refuses_unexpected_files(tmp_path):
    output = tmp_path / "out"
    output.mkdir()
    (output / "notes.txt").write_text("do not delete", encoding="utf-8")

    with pytest.raises(baseline.CoverageBaselineError, match="non-generated files"):
        baseline.prepare_output_dir(output, replace=True)

    assert (output / "notes.txt").read_text(encoding="utf-8") == "do not delete"


def write_first_party_workspace_file(workspace, relative):
    path = workspace / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("def probe():\n    return 0\n", encoding="utf-8")


def test_distill_first_party_scope_filters_copies_and_recomputes_totals(tmp_path):
    workspace = tmp_path / "repo"
    workspace.mkdir()
    for relative in (
        "tools/example.py",
        "Manuals-Doc/capture/capture.py",
        "run_worker.py",
    ):
        write_first_party_workspace_file(workspace, relative)
    coverage_json = tmp_path / "coverage.json"
    coverage_json.write_text(json.dumps({
        "meta": {"branch_coverage": True},
        "files": {
            "tools/example.py": {
                "summary": summary(50.0, 50.0, 50.0, covered_lines=5, num_statements=10),
                "missing_lines": [6, 7, 8, 9, 10],
                "functions": {
                    "probe": coverage_function(50.0, 50.0, 50.0, 1, [2]),
                },
            },
            "Manuals-Doc/capture/capture.py": {
                "summary": summary(0.0, 0.0, 0.0, covered_lines=0, num_statements=4),
                "missing_lines": [1, 2, 3, 4],
                "functions": {},
            },
            "run_worker.py": {
                "summary": summary(0.0, 0.0, 100.0, covered_lines=0, num_statements=1),
                "missing_lines": [1],
                "functions": {},
            },
            "/tmp/pytest-of-szefi/pytest-x/payload/testorchestrator/example.py": {
                "summary": summary(100.0, 100.0, 100.0, covered_lines=99, num_statements=99),
                "missing_lines": [],
                "functions": {},
            },
            "tests/test_example.py": {
                "summary": summary(100.0, 100.0, 100.0, covered_lines=20, num_statements=20),
                "missing_lines": [],
                "functions": {},
            },
        },
        "totals": {"percent_covered": 99.0, "num_statements": 999},
    }), encoding="utf-8")
    modules_out = tmp_path / "modules.csv"
    functions_out = tmp_path / "functions.csv"

    result = baseline.distill_inventory(
        coverage_json,
        modules_out,
        functions_out,
        workspace,
        first_party_scope=True,
    )

    rows = read_rows(modules_out)
    assert [row["module"] for row in rows] == [
        "Manuals-Doc/capture/capture.py",
        "run_worker.py",
        "tools/example.py",
    ]
    assert result["modules"] == 3
    assert result["functions"] == 1
    validation = result["first_party_validation"]
    assert validation["expected_first_party_files"] == 3
    assert validation["inventory_files"] == 3
    assert validation["dropped_outside_workspace_files"] == 1
    assert validation["dropped_out_of_scope_files"] == 1
    totals = result["totals"]
    assert totals["num_statements"] == 15
    assert totals["covered_lines"] == 5
    assert totals["num_statements"] != 999


def test_distill_first_party_scope_fails_closed_on_missing_source_rows(tmp_path):
    workspace = tmp_path / "repo"
    workspace.mkdir()
    write_first_party_workspace_file(workspace, "tools/example.py")
    write_first_party_workspace_file(workspace, "Manuals-Doc/capture/capture.py")
    coverage_json = tmp_path / "coverage.json"
    coverage_json.write_text(json.dumps({
        "files": {
            "tools/example.py": {
                "summary": summary(0.0, 0.0, 0.0, covered_lines=0, num_statements=1),
                "missing_lines": [1],
                "functions": {},
            },
        },
        "totals": {},
    }), encoding="utf-8")

    with pytest.raises(
        baseline.CoverageBaselineError,
        match="missing first-party module rows: Manuals-Doc/capture/capture.py",
    ):
        baseline.distill_inventory(
            coverage_json,
            tmp_path / "modules.csv",
            tmp_path / "functions.csv",
            workspace,
            first_party_scope=True,
        )


def test_measure_anchors_sources_and_excludes_copied_payload(tmp_path):
    workspace = tmp_path / "anchored-workspace"
    workspace.mkdir()
    make_subprocess_workspace(workspace)
    copied_payload = tmp_path / "copied-payload"
    shutil.copytree(workspace / "pkg", copied_payload / "pkg")
    (workspace / "tests" / "test_probe.py").write_text(
        "import os\n"
        "import subprocess\n"
        "import sys\n"
        "from pkg.probe import branch\n\n"
        "def test_parent_branch_and_uncounted_copy_subprocess():\n"
        "    assert branch(True) == 1\n"
        "    subprocess.run([sys.executable, '-c', "
        "'from pkg.probe import branch; assert branch(False) == 0'], "
        f"cwd={str(copied_payload)!r}, env=dict(os.environ), check=True)\n",
        encoding="utf-8",
    )

    manifest = baseline.measure(
        workspace,
        tmp_path / "anchored-measurement",
        python_executable=sys.executable,
        pytest_args=["tests", "-q"],
        replace=True,
    )

    assert manifest["returncodes"]["pytest"] == 0
    config_path = tmp_path / "anchored-measurement" / baseline.MEASUREMENT_CONFIG_NAME
    config_text = config_path.read_text(encoding="utf-8")
    assert str((workspace / "pkg").resolve()) in config_text
    payload = json.loads(
        (tmp_path / "anchored-measurement" / "coverage.json").read_text(encoding="utf-8")
    )
    assert payload["files"]
    assert all("copied-payload" not in name for name in payload["files"])
    assert all(not name.startswith("tests/") for name in payload["files"])
    probe = payload["files"]["pkg/probe.py"]["functions"]["branch"]
    assert 0.0 < probe["summary"]["percent_covered"] < 100.0


def test_distill_first_party_scope_rejects_duplicate_canonical_rows(tmp_path):
    workspace = tmp_path / "repo"
    workspace.mkdir()
    write_first_party_workspace_file(workspace, "tools/example.py")
    file_summary = summary(0.0, 0.0, 0.0, covered_lines=0, num_statements=1)
    coverage_json = tmp_path / "coverage.json"
    coverage_json.write_text(json.dumps({
        "files": {
            "tools/example.py": {
                "summary": file_summary,
                "missing_lines": [1],
                "functions": {},
            },
            str((workspace / "tools" / "example.py").resolve()): {
                "summary": file_summary,
                "missing_lines": [1],
                "functions": {},
            },
        },
        "totals": {},
    }), encoding="utf-8")

    with pytest.raises(
        baseline.CoverageBaselineError,
        match="duplicate canonical module rows: tools/example.py",
    ):
        baseline.distill_inventory(
            coverage_json,
            tmp_path / "modules.csv",
            tmp_path / "functions.csv",
            workspace,
            first_party_scope=True,
        )
