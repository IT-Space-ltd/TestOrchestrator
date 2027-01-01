#!/usr/bin/env python3
"""Repeatable full-suite branch-coverage baseline and inventory reconciliation.

The module deliberately uses only the Python standard library.  Measurement is
performed by the pinned coverage.py development dependency in a child command;
this module validates the contract, combines subprocess data, distills the
machine-readable inventories and reconciles the sample-derived extension queue.
"""

from __future__ import annotations

import argparse
import configparser
import csv
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

TARGET_PERCENT = 85.0
EXPECTED_COVERAGE_VERSION = "7.18.0"
SAMPLE_ONLY_EVIDENCE = (
    "stratified sample candidate gap; confirm against full-suite baseline"
)
DEFECT_EVIDENCE_RE = re.compile(r"\bD-(?:WIN|LNX)-\d+\b")
REQUIRED_SOURCES = (
    ".",
    "testorchestrator",
    "scripts",
    "packaging/windows/bb-worker-payload-src",
    "build-scripts",
    "Manuals-Doc",
    "Manuals-Doc/capture",
    "migrations/versions",
    "tools",
    "tools/ingest-client",
)
FIRST_PARTY_SOURCE_DIRS = tuple(
    source for source in REQUIRED_SOURCES if source != "."
)
ROOT_ENTRYPOINTS = ("run_worker.py", "toctl.py", "wsgi.py")
REQUIRED_OMIT_TOKENS = (
    "__pycache__",
    "tests/",
    ".venv/",
    "3rdparty/",
    "packaging/windows/app-payload/",
    "packaging/windows/bb-worker-payload/",
    "/payload/",
    "build/",
    "dist/",
    "instance/",
    ".devin/",
)
MEASUREMENT_CONFIG_NAME = "coverage-measurement.rc"
MODULE_FIELDS = (
    "module",
    "coverage_percent",
    "statement_percent",
    "branch_percent",
    "covered_lines",
    "statements",
    "missing_lines",
    "functions",
    "functions_below_85",
    "zero_coverage_functions",
)
FUNCTION_FIELDS = (
    "module",
    "function",
    "start_line",
    "coverage_percent",
    "statement_percent",
    "branch_percent",
    "covered_lines",
    "statements",
    "missing_lines",
)
RECONCILIATION_FIELDS = (
    "priority_rank",
    "extension_area",
    "module",
    "target_function",
    "start_line",
    "sample_coverage_percent",
    "full_coverage_percent",
    "full_statement_percent",
    "full_branch_percent",
    "target_status",
    "row_status",
    "actionable",
    "motivating_evidence",
)
GENERATED_MEASUREMENT_NAMES = {
    ".coverage",
    MEASUREMENT_CONFIG_NAME,
    "coverage.json",
    "coverage-report.txt",
    "measurement-manifest.json",
    "measurement.log",
    "pytest-junit.xml",
}

# tests/e2e-ui is a separate Playwright acceptance suite for an already-
# installed package. It runs in its own isolated environment against an external
# service, so it neither exercises this checkout in-process nor produces useful
# coverage.py data for the source tree. It is also inherently incompatible
# with recursive collection of the ordinary pytest harness: both harnesses use
# pytest's conventional top-level conftest.py module name.
EXTERNAL_ACCEPTANCE_TREE = "tests/e2e-ui"
DEFAULT_PYTEST_ARGS = ("tests/", "-q", f"--ignore={EXTERNAL_ACCEPTANCE_TREE}")


class CoverageBaselineError(RuntimeError):
    """Operational coverage-baseline failure."""


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def percent(value):
    return f"{float(value):.2f}"


def compress_ranges(lines):
    values = sorted({int(line) for line in lines})
    if not values:
        return ""
    ranges = []
    start = previous = values[0]
    for line in values[1:]:
        if line == previous + 1:
            previous = line
            continue
        ranges.append(format_range(start, previous))
        start = previous = line
    ranges.append(format_range(start, previous))
    return ",".join(ranges)


def format_range(start, end):
    return str(start) if start == end else f"{start}-{end}"


def read_json(path):
    try:
        with Path(path).open(encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise CoverageBaselineError(f"cannot read JSON file {path}: {exc}") from exc


def write_csv(path, fieldnames, rows):
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read_csv_rows(path):
    try:
        with Path(path).open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))
    except OSError as exc:
        raise CoverageBaselineError(f"cannot read CSV file {path}: {exc}") from exc


def normalize_module_name(module, workspace=None):
    path = Path(module)
    if workspace is not None and path.is_absolute():
        try:
            return path.resolve().relative_to(Path(workspace).resolve()).as_posix()
        except ValueError:
            return path.as_posix()
    return path.as_posix()


def first_party_source_files(workspace):
    """Return the canonical editable first-party Python inventory.

    The scopes are the directories declared by the coverage plan plus the three
    root entrypoints.  Generated payload trees, tests, caches, build output and
    vendored dependencies are outside those directories by construction.
    """
    root = Path(workspace).resolve()
    files = set()
    for source in FIRST_PARTY_SOURCE_DIRS:
        source_root = root / source
        if not source_root.is_dir():
            continue
        for path in source_root.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            files.add(path.relative_to(root).as_posix())
    for entrypoint in ROOT_ENTRYPOINTS:
        if (root / entrypoint).is_file():
            files.add(entrypoint)
    return sorted(files)


def numeric_summary_value(summary, name):
    value = summary.get(name, 0) or 0
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise CoverageBaselineError(
            f"coverage summary field {name} is not an integer: {value!r}"
        ) from exc


def percentage(covered, total):
    if not total:
        return 100.0
    return covered * 100.0 / total


def recomputed_totals(files):
    totals = {
        "covered_lines": 0,
        "num_statements": 0,
        "missing_lines": 0,
        "excluded_lines": 0,
        "num_branches": 0,
        "num_partial_branches": 0,
        "covered_branches": 0,
        "missing_branches": 0,
    }
    integer_keys = tuple(totals)
    for file_data in files.values():
        summary = file_data.get("summary", {})
        for key in integer_keys:
            totals[key] += numeric_summary_value(summary, key)
    statements = totals["num_statements"]
    branches = totals["num_branches"]
    totals["percent_statements_covered"] = percentage(
        totals["covered_lines"], statements
    )
    totals["percent_statements_covered_display"] = str(
        round(totals["percent_statements_covered"])
    )
    totals["percent_branches_covered"] = percentage(
        totals["covered_branches"], branches
    )
    totals["percent_branches_covered_display"] = str(
        round(totals["percent_branches_covered"])
    )
    totals["percent_covered"] = percentage(
        totals["covered_lines"] + totals["covered_branches"],
        statements + branches,
    )
    totals["percent_covered_display"] = str(round(totals["percent_covered"]))
    return totals


def canonical_first_party_payload(payload, workspace):
    """Filter coverage JSON to the declared editable source inventory.

    Coverage.py resolves relative package sources in each subprocess's current
    directory.  Measurement therefore anchors sources as absolute paths, and
    this second gate remains deliberately fail-closed for stale or hand-made
    evidence: files outside the workspace (notably ephemeral installer payload
    copies) and files outside the declared first-party scopes never enter the
    machine inventory, duplicated canonical rows are ambiguous, and every
    declared source file must be present — zero-coverage rows included.
    """
    files = payload.get("files")
    if not isinstance(files, dict):
        raise CoverageBaselineError("coverage JSON has no object-valued 'files' member")
    expected = set(first_party_source_files(workspace))
    if not expected:
        raise CoverageBaselineError(
            f"no first-party Python source files found under workspace {workspace}"
        )
    canonical = {}
    duplicates = []
    dropped_outside = []
    dropped_out_of_scope = []
    for raw_module, file_data in sorted(files.items()):
        module = normalize_module_name(raw_module, workspace)
        if Path(module).is_absolute():
            dropped_outside.append(module)
            continue
        if module not in expected:
            dropped_out_of_scope.append(module)
            continue
        if module in canonical:
            duplicates.append(module)
            continue
        canonical[module] = file_data
    missing = sorted(expected - set(canonical))
    problems = []
    if duplicates:
        problems.append(
            "duplicate canonical module rows: " + ", ".join(sorted(duplicates)[:20])
        )
    if missing:
        problems.append(
            "missing first-party module rows: " + ", ".join(missing[:30])
            + (f" (and {len(missing) - 30} more)" if len(missing) > 30 else "")
        )
    if problems:
        raise CoverageBaselineError(
            "coverage inventory does not satisfy the first-party completeness contract: "
            + "; ".join(problems)
        )
    filtered = dict(payload)
    filtered["files"] = canonical
    filtered["totals"] = recomputed_totals(canonical)
    validation = {
        "expected_first_party_files": len(expected),
        "inventory_files": len(canonical),
        "dropped_outside_workspace_files": len(dropped_outside),
        "dropped_out_of_scope_files": len(dropped_out_of_scope),
        "dropped_outside_workspace_examples": dropped_outside[:10],
        "dropped_out_of_scope_examples": dropped_out_of_scope[:10],
    }
    return filtered, validation


def function_row(module, name, data):
    summary = data.get("summary", {})
    return {
        "module": module,
        "function": name,
        "start_line": data.get("start_line", ""),
        "coverage_percent": percent(summary.get("percent_covered", 0.0)),
        "statement_percent": percent(summary.get("percent_statements_covered", 0.0)),
        "branch_percent": percent(summary.get("percent_branches_covered", 0.0)),
        "covered_lines": summary.get("covered_lines", 0),
        "statements": summary.get("num_statements", 0),
        "missing_lines": compress_ranges(data.get("missing_lines", [])),
    }


def inventory_rows(payload, workspace=None):
    modules = []
    functions = []
    files = payload.get("files")
    if not isinstance(files, dict):
        raise CoverageBaselineError("coverage JSON has no object-valued 'files' member")
    for raw_module, file_data in sorted(files.items()):
        module = normalize_module_name(raw_module, workspace)
        summary = file_data.get("summary", {})
        function_rows = [
            function_row(module, name, function_data)
            for name, function_data in sorted((file_data.get("functions") or {}).items())
            if name
        ]
        functions.extend(function_rows)
        below_target = sum(
            1 for row in function_rows if float(row["coverage_percent"]) < TARGET_PERCENT
        )
        zero_coverage = sum(
            1 for row in function_rows if float(row["coverage_percent"]) == 0.0
        )
        modules.append({
            "module": module,
            "coverage_percent": percent(summary.get("percent_covered", 0.0)),
            "statement_percent": percent(summary.get("percent_statements_covered", 0.0)),
            "branch_percent": percent(summary.get("percent_branches_covered", 0.0)),
            "covered_lines": summary.get("covered_lines", 0),
            "statements": summary.get("num_statements", 0),
            "missing_lines": compress_ranges(file_data.get("missing_lines", [])),
            "functions": len(function_rows),
            "functions_below_85": below_target,
            "zero_coverage_functions": zero_coverage,
        })
    return modules, functions


def distill_inventory(
    coverage_json,
    modules_output,
    functions_output,
    workspace=None,
    first_party_scope=True,
):
    payload = read_json(coverage_json)
    validation = None
    if first_party_scope:
        if workspace is None:
            raise CoverageBaselineError(
                "first-party inventory validation requires a workspace"
            )
        payload, validation = canonical_first_party_payload(payload, workspace)
    modules, functions = inventory_rows(payload, workspace)
    write_csv(modules_output, MODULE_FIELDS, modules)
    write_csv(functions_output, FUNCTION_FIELDS, functions)
    result = {
        "modules": len(modules),
        "functions": len(functions),
        "totals": payload.get("totals", {}),
    }
    if validation is not None:
        result["first_party_validation"] = validation
    return result


def function_lookup(rows):
    return {(row["module"], row["function"]): row for row in rows}


def module_lookup(rows):
    return {row["module"]: row for row in rows}


def split_targets(value):
    return [part.strip() for part in (value or "").split(";") if part.strip()]


def defect_evidence(evidence):
    return bool(DEFECT_EVIDENCE_RE.search(evidence or ""))


def target_assessment(item, target, full_functions, sample_functions):
    key = (item["module"], target)
    full = full_functions.get(key)
    sample = sample_functions.get(key, {})
    if full is None:
        status = "missing-in-full-inventory"
        actionable = True
    elif float(full["coverage_percent"]) >= TARGET_PERCENT:
        status = "covered-full-suite"
        actionable = False
    else:
        status = "confirmed-gap"
        actionable = True
    return {
        "target": target,
        "full": full,
        "status": status,
        "actionable": actionable,
        "row": {
            "priority_rank": item.get("priority_rank", ""),
            "extension_area": item.get("extension_area", ""),
            "module": item.get("module", ""),
            "target_function": target,
            "start_line": (full or {}).get("start_line", ""),
            "sample_coverage_percent": sample.get("coverage_percent", ""),
            "full_coverage_percent": (full or {}).get("coverage_percent", ""),
            "full_statement_percent": (full or {}).get("statement_percent", ""),
            "full_branch_percent": (full or {}).get("branch_percent", ""),
            "target_status": status,
            "row_status": "",
            "actionable": "",
            "motivating_evidence": item.get("motivating_evidence", ""),
        },
    }


def row_status(assessments, sample_only):
    if not assessments:
        return "empty-target-row", True
    unresolved = any(assessment["actionable"] for assessment in assessments)
    missing = any(
        assessment["status"] == "missing-in-full-inventory" for assessment in assessments
    )
    if not unresolved and sample_only:
        return "already-covered-full-suite", False
    if not unresolved:
        return "behavior-row-retained", True
    if missing:
        return "inventory-mismatch", True
    return "confirmed-gap", True


def refreshed_item(item, assessments, status, actionable, sample_only, full_modules):
    if not actionable:
        return None
    refreshed = dict(item)
    module = full_modules.get(item.get("module", ""))
    if module:
        refreshed["module_coverage_percent"] = module["coverage_percent"]
        refreshed["module_statement_percent"] = module["statement_percent"]
        refreshed["module_branch_percent"] = module["branch_percent"]
    if sample_only:
        targets = [
            assessment["target"] for assessment in assessments if assessment["actionable"]
        ]
    else:
        targets = [assessment["target"] for assessment in assessments]
    refreshed["target_functions"] = "; ".join(targets)
    refreshed["functions_in_item"] = str(len(targets))
    refreshed["motivating_evidence"] = reconcile_evidence(
        item.get("motivating_evidence", ""), status
    )
    return refreshed


def reconcile_evidence(evidence, status):
    if status == "behavior-row-retained":
        return evidence + "; full-suite numeric target met but defect/behavior evidence retains the row"
    if status == "inventory-mismatch":
        return evidence + "; full-suite reconciliation found an inventory mismatch"
    base = evidence.replace("; confirm against full-suite baseline", "")
    return base + "; confirmed as a gap against the full-suite baseline"


def reconcile_inventories(
    items_path,
    full_functions_path,
    full_modules_path,
    refreshed_items_output,
    reconciliation_output,
    report_output,
    sample_functions_path=None,
):
    items = read_csv_rows(items_path)
    full_functions = function_lookup(read_csv_rows(full_functions_path))
    full_modules = module_lookup(read_csv_rows(full_modules_path))
    sample_functions = {}
    if sample_functions_path:
        sample_functions = function_lookup(read_csv_rows(sample_functions_path))

    reconciliation_rows = []
    refreshed_rows = []
    status_counts = Counter()
    target_status_counts = Counter()
    for item in items:
        targets = split_targets(item.get("target_functions", ""))
        assessments = [
            target_assessment(item, target, full_functions, sample_functions)
            for target in targets
        ]
        evidence = item.get("motivating_evidence", "")
        sample_only = (
            evidence.strip() == SAMPLE_ONLY_EVIDENCE
            and not defect_evidence(evidence)
            and not item.get("extension_area", "").startswith("P0-")
        )
        status, actionable = row_status(assessments, sample_only)
        status_counts[status] += 1
        for assessment in assessments:
            target_status_counts[assessment["status"]] += 1
            row = assessment["row"]
            row["row_status"] = status
            target_actionable = assessment["actionable"] or status == "behavior-row-retained"
            row["actionable"] = "yes" if target_actionable else "no"
            reconciliation_rows.append(row)
        refreshed = refreshed_item(
            item, assessments, status, actionable, sample_only, full_modules
        )
        if refreshed is not None:
            refreshed_rows.append(refreshed)

    fieldnames = list(items[0].keys()) if items else []
    write_csv(reconciliation_output, RECONCILIATION_FIELDS, reconciliation_rows)
    if fieldnames:
        write_csv(refreshed_items_output, fieldnames, refreshed_rows)
    else:
        raise CoverageBaselineError(f"extension item CSV has no rows: {items_path}")

    report = {
        "schema_version": 1,
        "generated_at": utc_now(),
        "target_percent": TARGET_PERCENT,
        "status_definitions": {
            "covered-full-suite": "target reached at least the combined line/branch target in the full-suite inventory",
            "confirmed-gap": "target remains below the combined line/branch target in the full-suite inventory",
            "missing-in-full-inventory": "target name was not present in the full-suite inventory and requires investigation",
            "already-covered-full-suite": "pure sample-candidate row closed because every target reached the numeric target",
            "behavior-row-retained": "row reached the numeric target but remains actionable because its evidence requires behavioral assertions",
            "inventory-mismatch": "row contains at least one missing target",
            "empty-target-row": "row has no parseable target functions and requires queue repair",
        },
        "inputs": {
            "items": str(items_path),
            "full_functions": str(full_functions_path),
            "full_modules": str(full_modules_path),
            "sample_functions": str(sample_functions_path) if sample_functions_path else None,
        },
        "outputs": {
            "refreshed_items": str(refreshed_items_output),
            "reconciliation": str(reconciliation_output),
        },
        "totals": {
            "input_item_rows": len(items),
            "refreshed_item_rows": len(refreshed_rows),
            "closed_sample_only_rows": status_counts["already-covered-full-suite"],
            "retained_behavior_rows": status_counts["behavior-row-retained"],
            "target_entries": len(reconciliation_rows),
            "confirmed_gap_targets": target_status_counts["confirmed-gap"],
            "covered_targets": target_status_counts["covered-full-suite"],
            "missing_targets": target_status_counts["missing-in-full-inventory"],
        },
        "row_status_counts": dict(sorted(status_counts.items())),
        "target_status_counts": dict(sorted(target_status_counts.items())),
    }
    report_path = Path(report_output)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def validate_coverage_config(workspace):
    path = Path(workspace) / ".coveragerc"
    parser = configparser.ConfigParser()
    if not parser.read(path, encoding="utf-8"):
        raise CoverageBaselineError(f"missing coverage configuration: {path}")
    problems = []
    if not parser.getboolean("run", "branch", fallback=False):
        problems.append("[run] branch is not true")
    if not parser.getboolean("run", "parallel", fallback=False):
        problems.append("[run] parallel is not true")
    configured = {
        line.strip().rstrip("/")
        for line in parser.get("run", "source", fallback="").splitlines()
        if line.strip()
    }
    missing = [source for source in REQUIRED_SOURCES if source not in configured]
    if missing:
        problems.append("missing measurement sources: " + ", ".join(missing))
    omit = parser.get("run", "omit", fallback="")
    missing_omits = [
        token for token in REQUIRED_OMIT_TOKENS if token not in omit
    ]
    if missing_omits:
        problems.append(
            "missing explicit exclusion omit patterns containing: "
            + ", ".join(missing_omits)
        )
    if problems:
        raise CoverageBaselineError(
            f"coverage configuration {path} does not satisfy the baseline contract: "
            + "; ".join(problems)
        )
    return path


def installed_coverage_version(python_executable):
    try:
        env = dict(os.environ)
        for variable in ("COVERAGE_PROCESS_START", "COVERAGE_PROCESS_CONFIG", "COVERAGE_FILE"):
            env.pop(variable, None)
        result = subprocess.run(
            [str(python_executable), "-m", "coverage", "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
            check=False,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CoverageBaselineError(
            f"cannot query coverage.py with {python_executable}: {exc}"
        ) from exc
    if result.returncode != 0:
        raise CoverageBaselineError(
            f"coverage.py is not runnable with {python_executable}: {result.stderr.strip()}"
        )
    match = re.search(r"version\s+(\S+)", result.stdout)
    if not match:
        raise CoverageBaselineError(
            f"cannot parse coverage.py version from: {result.stdout.splitlines()[:1]}"
        )
    version = match.group(1)
    if version != EXPECTED_COVERAGE_VERSION:
        raise CoverageBaselineError(
            f"coverage.py {EXPECTED_COVERAGE_VERSION} is required for the pinned baseline; found {version}"
        )
    return version


def prepare_output_dir(output_dir, replace=False):
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    unexpected = []
    generated = []
    for child in output.iterdir():
        if child.name in GENERATED_MEASUREMENT_NAMES or child.name.startswith(".coverage."):
            generated.append(child)
        else:
            unexpected.append(child)
    if unexpected:
        names = ", ".join(sorted(child.name for child in unexpected))
        raise CoverageBaselineError(
            f"output directory {output} contains non-generated files; refusing to reuse it: {names}"
        )
    if generated and not replace:
        raise CoverageBaselineError(
            f"output directory {output} already contains measurement artifacts; pass --replace to rerun"
        )
    for child in generated:
        if child.is_file():
            child.unlink()
    return output


def render_measurement_config(workspace, output_dir):
    """Render the measurement rcfile with workspace-anchored source paths.

    Relative package source names are re-resolved by coverage.py in every
    subprocess's current directory.  That is how an installer-payload copy in a
    temporary directory became a duplicate measurement source.  The generated
    rcfile keeps the reviewed `.coveragerc` policy but rewrites every source
    entry to its canonical absolute workspace path before measurement starts.
    """
    workspace = Path(workspace).resolve()
    source_config = workspace / ".coveragerc"
    parser = configparser.ConfigParser()
    if not parser.read(source_config, encoding="utf-8"):
        raise CoverageBaselineError(f"missing coverage configuration: {source_config}")
    sources = [
        line.strip()
        for line in parser.get("run", "source", fallback="").splitlines()
        if line.strip()
    ]
    if not sources:
        raise CoverageBaselineError(
            f"coverage configuration {source_config} has no [run] source entries"
        )
    anchored = []
    for source in sources:
        source_path = Path(source)
        if not source_path.is_absolute():
            source_path = workspace / source_path
        anchored.append(str(source_path.resolve()))
    parser.set("run", "source", "\n" + "\n".join(anchored))
    output = Path(output_dir).resolve() / MEASUREMENT_CONFIG_NAME
    with output.open("w", encoding="utf-8") as handle:
        parser.write(handle)
    return output


def measurement_environment(output_dir, config):
    data_file = Path(output_dir).resolve() / ".coverage"
    env = dict(os.environ)
    env.update({
        "COVERAGE_PROCESS_START": str(config),
        "COVERAGE_RCFILE": str(config),
        "COVERAGE_FILE": str(data_file),
    })
    return env, data_file


def coverage_startup_hook():
    for entry in sys.path:
        hook = Path(entry) / "a1_coverage.pth"
        if hook.is_file():
            try:
                text = hook.read_text(encoding="utf-8")
            except OSError:
                text = ""
            return {
                "installed": "coverage.process_startup" in text,
                "path": str(hook),
            }
    return {"installed": False, "path": None}


def append_log(log_path, heading):
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(f"\n==> {heading}\n")


def append_log_result(log_path, returncode):
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(f"<== exit {returncode}\n")


def run_logged(command, cwd, env, log_path, heading):
    append_log(log_path, heading + "\n" + " ".join(str(part) for part in command))
    process = subprocess.Popen(
        [str(part) for part in command],
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    with log_path.open("a", encoding="utf-8") as handle:
        if process.stdout is None:
            raise CoverageBaselineError("coverage command stdout pipe was not created")
        for line in process.stdout:
            handle.write(line)
            sys.stdout.write(line)
            sys.stdout.flush()
    returncode = process.wait()
    append_log_result(log_path, returncode)
    return returncode


def tail_text(path, limit=12000):
    try:
        with Path(path).open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - (limit * 4)))
            data = handle.read()
    except OSError:
        return ""
    return data.decode("utf-8", errors="replace")[-limit:]


def junit_summary(path):
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise CoverageBaselineError(f"cannot parse pytest JUnit evidence {path}: {exc}") from exc
    if root.tag == "testsuite":
        suites = [root]
    else:
        suites = list(root.findall("testsuite"))
    if not suites:
        raise CoverageBaselineError(f"pytest JUnit evidence has no testsuite elements: {path}")

    def total(attribute):
        return sum(int(suite.get(attribute, "0")) for suite in suites)

    return {
        "tests": total("tests"),
        "failures": total("failures"),
        "errors": total("errors"),
        "skipped": total("skipped"),
    }


def parallel_data_files(output_dir):
    return sorted(
        child for child in Path(output_dir).iterdir()
        if child.is_file() and child.name.startswith(".coverage.")
    )


def measure(
    workspace,
    output_dir,
    python_executable=None,
    pytest_args=None,
    replace=False,
    allow_test_failures=False,
):
    workspace = Path(workspace).resolve()
    python_executable = python_executable or sys.executable
    coverage_version = installed_coverage_version(python_executable)
    output = prepare_output_dir(output_dir, replace=replace)
    pytest_args = list(pytest_args or DEFAULT_PYTEST_ARGS)
    measurement_config = render_measurement_config(workspace, output)
    env, data_file = measurement_environment(output, measurement_config)
    log_path = output / "measurement.log"
    started = utc_now()
    coverage_json = output / "coverage.json"
    report_txt = output / "coverage-report.txt"
    junit_xml = output / "pytest-junit.xml"

    pytest_command = [
        python_executable,
        "-m",
        "coverage",
        "run",
        f"--data-file={data_file}",
        f"--rcfile={measurement_config}",
        "-m",
        "pytest",
        f"--junitxml={junit_xml}",
        *pytest_args,
    ]
    pytest_rc = run_logged(pytest_command, workspace, env, log_path, "pytest suite")
    try:
        junit_evidence = junit_summary(junit_xml)
        junit_error = None
    except CoverageBaselineError as exc:
        junit_evidence = None
        junit_error = str(exc)
    data_files = parallel_data_files(output)

    combine_command = [
        python_executable,
        "-m",
        "coverage",
        "combine",
        f"--data-file={data_file}",
        f"--rcfile={measurement_config}",
        str(output),
    ]
    combine_rc = run_logged(combine_command, workspace, env, log_path, "combine parallel data")

    json_command = [
        python_executable,
        "-m",
        "coverage",
        "json",
        f"--data-file={data_file}",
        f"--rcfile={measurement_config}",
        "--pretty-print",
        "-o",
        str(coverage_json),
    ]
    json_rc = run_logged(json_command, workspace, env, log_path, "machine JSON report")

    report_command = [
        python_executable,
        "-m",
        "coverage",
        "report",
        f"--data-file={data_file}",
        f"--rcfile={measurement_config}",
        "-m",
    ]
    append_log(log_path, "human report\n" + " ".join(str(part) for part in report_command))
    report_result = subprocess.run(
        [str(part) for part in report_command],
        cwd=workspace,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    report_txt.write_text(report_result.stdout, encoding="utf-8")
    if report_result.stderr:
        append_log(log_path, "report stderr:\n" + report_result.stderr)
    report_rc = report_result.returncode
    append_log_result(log_path, report_rc)

    manifest = {
        "schema_version": 1,
        "started_at": started,
        "finished_at": utc_now(),
        "workspace": str(workspace),
        "python": str(python_executable),
        "coverage_version": coverage_version,
        "pytest_args": pytest_args,
        "measurement_config": str(measurement_config),
        "source_config": str(workspace / ".coveragerc"),
        "environment": {
            "COVERAGE_PROCESS_START": env["COVERAGE_PROCESS_START"],
            "COVERAGE_RCFILE": env["COVERAGE_RCFILE"],
            "COVERAGE_FILE": env["COVERAGE_FILE"],
        },
        "subprocess_startup_hook": coverage_startup_hook(),
        "parallel_data_files_before_combine": len(data_files),
        "parallel_data_file_names": [path.name for path in data_files],
        "commands": {
            "pytest": pytest_command,
            "combine": combine_command,
            "json": json_command,
            "report": report_command,
        },
        "returncodes": {
            "pytest": pytest_rc,
            "combine": combine_rc,
            "json": json_rc,
            "report": report_rc,
        },
        "test_failures_allowed": allow_test_failures,
        "pytest_junit": junit_evidence,
        "pytest_junit_error": junit_error,
        "outputs": {
            "coverage_data": str(data_file),
            "coverage_json": str(coverage_json),
            "coverage_report": str(report_txt),
            "measurement_log": str(log_path),
            "pytest_junit": str(junit_xml),
        },
    }
    manifest_path = output / "measurement-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    failures = [
        f"{name} exited {rc}"
        for name, rc in manifest["returncodes"].items()
        if rc != 0 and not (name == "pytest" and allow_test_failures and rc == 1)
    ]
    if junit_error is not None:
        failures.append(junit_error)
    if failures:
        log_tail = tail_text(log_path)
        detail = "\nmeasurement log tail:\n" + log_tail if log_tail else ""
        raise CoverageBaselineError(
            "coverage measurement failed: " + ", ".join(failures)
            + f"; partial evidence is in {output}" + detail
        )
    if len(data_files) < 2:
        manifest["subprocess_evidence"] = (
            "only one parallel data file was produced; subprocess startup is configured "
            "but this suite invocation did not prove a child-process write"
        )
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    else:
        manifest["subprocess_evidence"] = (
            "multiple parallel data files were combined, including coverage-process-start "
            "writers from child Python processes"
        )
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def ensure_outputs_writable(paths, overwrite=False):
    existing_paths = [Path(path) for path in paths if Path(path).exists()]
    if existing_paths and not overwrite:
        raise CoverageBaselineError(
            "generated documentation outputs already exist; pass --overwrite to replace them: "
            + ", ".join(str(path) for path in existing_paths)
        )
    for path in existing_paths:
        if not path.is_file():
            raise CoverageBaselineError(
                f"generated output path exists but is not a file: {path}"
            )
        path.unlink()


def baseline(args):
    workspace = Path(args.workspace).resolve()
    validate_coverage_config(workspace)
    label = args.label or "full-" + datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", label):
        raise CoverageBaselineError(f"unsafe baseline label: {label}")
    if args.output_dir:
        requested_output = Path(args.output_dir)
        output_dir = (
            requested_output if requested_output.is_absolute()
            else workspace / requested_output
        )
    else:
        output_dir = workspace / ".devin" / "verification" / f"coverage-baseline-{label}"
    docs = workspace / "docs"
    modules_output = docs / f"test-coverage-inventory-{label}-modules.csv"
    functions_output = docs / f"test-coverage-inventory-{label}-functions.csv"
    refreshed_output = docs / f"test-coverage-extension-items-{label}.csv"
    reconciliation_output = docs / f"test-coverage-reconciliation-{label}.csv"
    report_output = docs / f"test-coverage-baseline-{label}.json"
    outputs = [
        modules_output,
        functions_output,
        refreshed_output,
        reconciliation_output,
        report_output,
    ]
    ensure_outputs_writable(outputs, overwrite=args.overwrite)

    manifest = measure(
        workspace,
        output_dir,
        python_executable=args.python,
        pytest_args=args.pytest_args,
        replace=args.overwrite,
        allow_test_failures=getattr(args, "allow_test_failures", False),
    )
    distill = distill_inventory(
        manifest["outputs"]["coverage_json"],
        modules_output,
        functions_output,
        workspace,
        first_party_scope=True,
    )
    reconciliation = reconcile_inventories(
        workspace / args.items,
        functions_output,
        modules_output,
        refreshed_output,
        reconciliation_output,
        report_output,
        workspace / args.sample_functions if args.sample_functions else None,
    )
    report_payload = read_json(report_output)
    report_payload["inventory_validation"] = distill.get("first_party_validation")
    report_payload["measurement"] = {
        "pytest_returncode": manifest["returncodes"]["pytest"],
        "test_failures_allowed": manifest["test_failures_allowed"],
        "parallel_data_files_before_combine": manifest["parallel_data_files_before_combine"],
        "pytest_junit": manifest.get("pytest_junit"),
        "subprocess_startup_hook": manifest["subprocess_startup_hook"],
    }
    report_output.write_text(json.dumps(report_payload, indent=2) + "\n", encoding="utf-8")
    manifest["distill"] = distill
    manifest["reconciliation"] = reconciliation["totals"]
    manifest["documentation_outputs"] = {
        "modules": str(modules_output),
        "functions": str(functions_output),
        "refreshed_items": str(refreshed_output),
        "reconciliation": str(reconciliation_output),
        "report": str(report_output),
    }
    manifest_path = output_dir / "measurement-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def normalize_pytest_args(values):
    values = list(values or [])
    if values and values[0] == "--":
        values = values[1:]
    return values or list(DEFAULT_PYTEST_ARGS)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    measure_parser = subparsers.add_parser("measure", help="run coverage-measured pytest")
    measure_parser.add_argument("--workspace", default=".")
    measure_parser.add_argument("--output-dir", required=True)
    measure_parser.add_argument("--python", default=sys.executable)
    measure_parser.add_argument("--replace", action="store_true")
    measure_parser.add_argument("pytest_args", nargs=argparse.REMAINDER)

    distill_parser = subparsers.add_parser("distill", help="write module/function CSV inventories")
    distill_parser.add_argument("--workspace", default=".")
    distill_parser.add_argument("--coverage-json", required=True)
    distill_parser.add_argument("--modules-output", required=True)
    distill_parser.add_argument("--functions-output", required=True)

    reconcile_parser = subparsers.add_parser("reconcile", help="reconcile extension rows")
    reconcile_parser.add_argument("--items", required=True)
    reconcile_parser.add_argument("--full-functions", required=True)
    reconcile_parser.add_argument("--full-modules", required=True)
    reconcile_parser.add_argument("--sample-functions")
    reconcile_parser.add_argument("--refreshed-items-output", required=True)
    reconcile_parser.add_argument("--reconciliation-output", required=True)
    reconcile_parser.add_argument("--report-output", required=True)

    baseline_parser = subparsers.add_parser(
        "baseline", help="measure, distill and reconcile the full-suite baseline"
    )
    baseline_parser.add_argument("--workspace", default=".")
    baseline_parser.add_argument("--output-dir")
    baseline_parser.add_argument("--python", default=sys.executable)
    baseline_parser.add_argument("--label")
    baseline_parser.add_argument("--overwrite", action="store_true")
    baseline_parser.add_argument(
        "--allow-test-failures",
        action="store_true",
        help="record pytest failures as baseline evidence instead of failing measurement",
    )
    baseline_parser.add_argument(
        "--items", default="docs/test-coverage-extension-items-2026-12-31.csv"
    )
    baseline_parser.add_argument(
        "--sample-functions", default="docs/test-coverage-inventory-2026-12-31-functions.csv"
    )
    baseline_parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.command == "measure":
            measure(
                args.workspace,
                args.output_dir,
                python_executable=args.python,
                pytest_args=normalize_pytest_args(args.pytest_args),
                replace=args.replace,
            )
        elif args.command == "distill":
            result = distill_inventory(
                args.coverage_json,
                args.modules_output,
                args.functions_output,
                args.workspace,
            )
            print(
                f"distilled {result['modules']} modules and {result['functions']} functions"
            )
        elif args.command == "reconcile":
            result = reconcile_inventories(
                args.items,
                args.full_functions,
                args.full_modules,
                args.refreshed_items_output,
                args.reconciliation_output,
                args.report_output,
                args.sample_functions,
            )
            print(json.dumps(result["totals"], sort_keys=True))
        elif args.command == "baseline":
            args.pytest_args = normalize_pytest_args(args.pytest_args)
            result = baseline(args)
            print(json.dumps({
                "coverage": result["distill"]["totals"].get("percent_covered"),
                "modules": result["distill"]["modules"],
                "functions": result["distill"]["functions"],
                "reconciliation": result["reconciliation"],
            }, sort_keys=True))
    except CoverageBaselineError as exc:
        print(f"coverage-baseline: error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
