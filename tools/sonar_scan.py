#!/usr/bin/env python3
"""Batch SonarLint language-server analysis and quality-gate evaluation.

The scanner intentionally uses only the Python standard library so it can run
in the release verification environment before application dependencies are
imported.  It is normally executed by .devin/verify-task.sh, not inside an
implementation agent.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
import zipfile
from collections import Counter, deque
from pathlib import Path

SONARLINT_EXTENSION_ROOT = Path.home() / ".devin" / "extensions"
SONARLINT_EXTENSION_PATTERN = "sonarsource.sonarlint-vscode-*"
DEFAULT_OUTPUT = ".devin/verification/sonar-results.json"
DEFAULT_BASELINE = "tools/sonar-baseline.json"
MAJOR_THRESHOLD = 2
SCAN_ROOTS = ("testorchestrator", "tests")
IMPACT_LABELS = {
    0: "info",
    1: "minor/low",
    2: "major/medium",
    3: "critical/high",
    4: "blocker",
}


class ScanError(RuntimeError):
    """Operational scanner failure."""


def posix_relpath(path, workspace):
    return Path(path).resolve().relative_to(workspace.resolve()).as_posix()


def file_uri(path):
    return Path(path).resolve().as_uri()


def extension_version_key(path):
    match = re.search(r"sonarlint-vscode-(\d+(?:\.\d+)*)(?:-|$)", Path(path).name)
    if not match:
        return ()
    return tuple(int(part) for part in match.group(1).split("."))


def resolve_extension(explicit=None):
    if explicit:
        extension = Path(explicit).expanduser()
        if not extension.is_dir():
            raise ScanError(f"SonarLint extension directory does not exist: {extension}")
        return extension
    root = Path(SONARLINT_EXTENSION_ROOT).expanduser()
    candidates = [
        path for path in root.glob(SONARLINT_EXTENSION_PATTERN)
        if path.is_dir() and (path / "server" / "sonarlint-ls.jar").is_file()
    ]
    if not candidates:
        raise ScanError(f"no SonarLint VSCode language server installation found under {root}")
    return max(candidates, key=lambda path: (extension_version_key(path), path.name))


def find_java(extension):
    jre_root = Path(extension) / "jre"
    if not jre_root.is_dir():
        raise ScanError(f"SonarLint extension has no jre directory: {extension}")
    candidates = sorted(jre_root.glob("*/bin/java"))
    if not candidates:
        raise ScanError(f"SonarLint extension has no bundled java binary: {extension}")
    return candidates[0]


def ondemand_python_version(server):
    try:
        with zipfile.ZipFile(server) as archive:
            properties = archive.read("ondemand/plugins.properties").decode("utf-8")
    except (OSError, KeyError, UnicodeDecodeError, zipfile.BadZipFile):
        return None
    for line in properties.splitlines():
        key, separator, value = line.partition("=")
        if separator and key.strip() == "python.plugin.version":
            return value.strip() or None
    return None


def cached_ondemand_python_analyzer(server):
    version = ondemand_python_version(server)
    if not version:
        return None
    path = (
        Path.home() / ".sonarlint" / "storage" / "ondemand-plugins" / "python" /
        version / f"sonar-python-plugin-{version}.jar"
    )
    return path if path.is_file() else None


def analyzer_arguments(extension):
    legacy = Path(extension) / "analyzers" / "sonarpython.jar"
    if legacy.is_file():
        return ["-analyzers", str(legacy)]
    cached = cached_ondemand_python_analyzer(server_path(extension))
    if cached is not None:
        return ["-analyzers", str(cached)]
    return []


def server_path(extension):
    path = Path(extension) / "server" / "sonarlint-ls.jar"
    if not path.is_file():
        raise ScanError(f"missing SonarLint language server: {path}")
    return path


def iter_python_files(workspace):
    files = []
    for root_name in SCAN_ROOTS:
        root = workspace / root_name
        if not root.is_dir():
            continue
        for path in root.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            files.append(path)
    return sorted(files, key=lambda item: posix_relpath(item, workspace))


def workspace_settings():
    return {
        "disableTelemetry": True,
        "focusOnNewCode": False,
        "automaticAnalysis": True,
        "ideLabsEnabled": False,
        "analysisExcludesStandalone": "",
        "rules": {},
        "output": {"showVerboseLogs": False},
        "connectedMode": {"connections": {"sonarqube": [], "sonarcloud": []}},
    }


class LspClient:
    """Small JSON-RPC/LSP client for one SonarLint server process."""

    def __init__(self, workspace, extension):
        self.workspace = workspace
        java = find_java(extension)
        server = server_path(extension)
        command = [
            str(java), "-Xmx768m", "-jar", str(server), "-stdio",
        ] + analyzer_arguments(extension)
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.next_id = 0
        self.responses = {}
        self.response_lock = threading.Lock()
        self.send_lock = threading.Lock()
        self.diagnostics = {}
        self.diagnostic_versions = {}
        self.analysis_active_tokens = set()
        self.analysis_begin_count = 0
        self.diagnostics_ready = threading.Condition()
        self.stderr_lines = deque(maxlen=80)
        self.reader_error = None
        self._start_threads()

    def _start_threads(self):
        self.reader = threading.Thread(target=self._read_loop, daemon=True)
        self.reader.start()
        self.stderr_reader = threading.Thread(target=self._stderr_loop, daemon=True)
        self.stderr_reader.start()

    def _stderr_loop(self):
        if self.process.stderr is None:
            return
        for raw in iter(self.process.stderr.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip()
            if line:
                self.stderr_lines.append(line[-1000:])

    def _read_message(self):
        stream = self.process.stdout
        if stream is None:
            return None
        headers = {}
        while True:
            line = stream.readline()
            if not line:
                return None
            line = line.strip()
            if not line:
                break
            name, separator, value = line.decode("ascii", "replace").partition(":")
            if separator:
                headers[name.strip().lower()] = value.strip()
        try:
            length = int(headers["content-length"])
        except (KeyError, ValueError) as exc:
            raise ScanError("invalid LSP content-length header") from exc
        return json.loads(stream.read(length))

    def _read_loop(self):
        try:
            while True:
                message = self._read_message()
                if message is None:
                    return
                self._handle_message(message)
        except Exception as exc:  # the reader must not die silently
            self.reader_error = exc
        finally:
            with self.diagnostics_ready:
                self.diagnostics_ready.notify_all()

    def _handle_message(self, message):
        if "id" in message and ("result" in message or "error" in message):
            with self.response_lock:
                self.responses[message["id"]] = message
            return
        if "method" in message and "id" in message:
            self._answer_server_request(message)
            return
        if message.get("method") == "$/progress":
            progress = analysis_progress_event(message)
            if progress is not None:
                kind, token = progress
                with self.diagnostics_ready:
                    if kind == "begin":
                        self.analysis_active_tokens.add(token)
                        self.analysis_begin_count += 1
                    elif token in self.analysis_active_tokens:
                        self.analysis_active_tokens.remove(token)
                    self.diagnostics_ready.notify_all()
            return
        if message.get("method") == "textDocument/publishDiagnostics":
            params = message.get("params", {})
            uri = params.get("uri")
            if uri:
                with self.diagnostics_ready:
                    self.diagnostics[uri] = params.get("diagnostics", [])
                    self.diagnostic_versions[uri] = self.diagnostic_versions.get(uri, 0) + 1
                    self.diagnostics_ready.notify_all()

    def _answer_server_request(self, message):
        method = message.get("method", "")
        params = message.get("params", {})
        result = self._server_request_result(method, params)
        self._send({"jsonrpc": "2.0", "id": message["id"], "result": result})

    def _server_request_result(self, method, params):
        if method == "workspace/configuration":
            return [self._configuration_item(item) for item in params.get("items", [])]
        if method == "sonarlint/listFilesInFolder":
            return {"foundFiles": []}
        if method == "sonarlint/filterOutExcludedFiles":
            return {"fileUris": params.get("fileUris", [])}
        if method in {"sonarlint/isOpenInEditor", "sonarlint/isIgnoredByScm"}:
            return method == "sonarlint/isOpenInEditor"
        if method == "sonarlint/shouldAnalyseFile":
            return {"shouldBeAnalysed": True}
        if method == "sonarlint/canShowMissingRequirementsNotification":
            return "doNotShowAgain"
        if method in {"sonarlint/hasJoinedIdeLabs", "sonarlint/askSslCertificateConfirmation"}:
            return False
        if method == "sonarlint/getTokenForServer":
            return None
        if method == "sonarlint/getJavaConfig":
            return {}
        return None

    @staticmethod
    def _configuration_item(item):
        if item.get("section") in {"", "sonarlint"}:
            return workspace_settings()
        return None

    def _send(self, message):
        payload = json.dumps(message, separators=(",", ":")).encode()
        if self.process.stdin is None or self.process.poll() is not None:
            raise ScanError(self._death_details("SonarLint language server is not running"))
        with self.send_lock:
            self.process.stdin.write(b"Content-Length: %d\r\n\r\n" % len(payload) + payload)
            self.process.stdin.flush()

    def request(self, method, params, timeout=120):
        self.next_id += 1
        request_id = self.next_id
        self._send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self._raise_if_broken()
            with self.response_lock:
                if request_id in self.responses:
                    return self.responses.pop(request_id)
            time.sleep(0.03)
        raise ScanError(f"timed out waiting for LSP request {method}")

    def notify(self, method, params):
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def initialize(self):
        workspace_uri = self.workspace.resolve().as_uri()
        result = self.request("initialize", {
            "processId": os.getpid(),
            "rootUri": workspace_uri,
            "workspaceFolders": [{"uri": workspace_uri, "name": self.workspace.name}],
            "capabilities": {
                "workspace": {"configuration": True, "workspaceFolders": True},
                "window": {"workDoneProgress": True},
                "textDocument": {"publishDiagnostics": {"relatedInformation": True}},
            },
            "initializationOptions": {
                "showVerboseLogs": False,
                "workspaceName": self.workspace.name,
                "firstSecretDetected": True,
                "productKey": "vscode",
                "productName": "SonarLint VSCode",
                "productVersion": "6.5.0",
                "clientNodePath": "",
                "focusOnNewCode": False,
                "automaticAnalysis": True,
                "eslintBridgeServerPath": "",
                "enableNotebooks": False,
                "rules": {},
                "connections": {"sonarqube": [], "sonarcloud": []},
            },
        }, timeout=180)
        if "error" in result:
            raise ScanError(f"SonarLint initialize failed: {result['error']}")
        self.notify("initialized", {})
        # Backend/workspace-folder initialization continues asynchronously after
        # the LSP initialize response. The reference Renku driver used the same
        # short grace period; without it the first didOpen can race module
        # registration and produce no analysis at all.
        time.sleep(3)

    def wait_for_diagnostics(self, uri, timeout, settle):
        deadline = time.monotonic() + timeout
        last_version = 0
        last_change = None
        while time.monotonic() < deadline:
            self._raise_if_broken()
            with self.diagnostics_ready:
                version = self.diagnostic_versions.get(uri, 0)
                # SonarLint 6.5 streams intermediate issues while a large file
                # is still being analyzed. Intermediate publications alone are
                # not a completed scan. Analysis completion is observable over
                # plain LSP through the end of the server's "Analyzing ..."
                # work-done-progress token; only then let the corresponding
                # publishDiagnostics notification settle.
                if version != last_version:
                    last_version = version
                    last_change = time.monotonic()
                analysis_complete = self.analysis_begin_count > 0 and not self.analysis_active_tokens
                if version and analysis_complete and last_change is not None:
                    if time.monotonic() - last_change >= settle:
                        return list(self.diagnostics.get(uri, []))
                    remaining = min(0.2, deadline - time.monotonic())
                else:
                    remaining = min(0.5, deadline - time.monotonic())
                self.diagnostics_ready.wait(max(0.01, remaining))
        raise ScanError(f"timed out waiting for final diagnostics for {uri}")

    def forget(self, uri):
        with self.diagnostics_ready:
            self.diagnostics.pop(uri, None)
            self.diagnostic_versions.pop(uri, None)
            self.analysis_begin_count = 0

    def _raise_if_broken(self):
        if self.reader_error is not None:
            raise ScanError(f"LSP reader failed: {self.reader_error}")
        if self.process.poll() is not None:
            raise ScanError(self._death_details("SonarLint language server exited"))

    def _death_details(self, prefix):
        stderr = "\n".join(self.stderr_lines)
        suffix = f"\nserver stderr tail:\n{stderr}" if stderr else ""
        return f"{prefix} (exit {self.process.poll()}){suffix}"

    def close(self):
        try:
            if self.process.poll() is None:
                try:
                    self.request("shutdown", None, timeout=10)
                except ScanError:
                    pass
                try:
                    self.notify("exit", {})
                except ScanError:
                    pass
                try:
                    self.process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=5)
        finally:
            for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
                try:
                    if stream:
                        stream.close()
                except OSError:
                    pass


def analysis_progress_event(message):
    """Return (kind, token) for SonarLint analysis work-done progress events."""
    if message.get("method") != "$/progress":
        return None
    params = message.get("params") or {}
    value = params.get("value") or {}
    token = params.get("token")
    kind = value.get("kind")
    title = str(value.get("title", ""))
    if not token or kind not in {"begin", "end"}:
        return None
    if kind == "begin" and not title.startswith("Analyzing "):
        return None
    return kind, str(token)


def open_file_for_analysis(client, path):
    uri = file_uri(path)
    client.forget(uri)
    text = path.read_text(encoding="utf-8", errors="replace")
    client.notify("textDocument/didOpen", {"textDocument": {
        "uri": uri,
        "languageId": "python",
        "version": 1,
        "text": text,
    }})
    return uri


def close_file(client, uri):
    try:
        client.notify("textDocument/didClose", {"textDocument": {"uri": uri}})
    except ScanError:
        pass


def scan_files(workspace, files, extension, timeout_per_file=90, settle=1.0, progress=False):
    client = LspClient(workspace, extension)
    results = {}
    errors = []
    try:
        client.initialize()
        for index, path in enumerate(files, 1):
            relative = posix_relpath(path, workspace)
            if progress:
                print(f"sonar scan {index}/{len(files)}: {relative}", flush=True)
            uri = open_file_for_analysis(client, path)
            try:
                results[relative] = client.wait_for_diagnostics(uri, timeout_per_file, settle)
            except ScanError as exc:
                errors.append({"path": relative, "error": str(exc)})
                results[relative] = []
            finally:
                close_file(client, uri)
    finally:
        client.close()
    return results, errors


def impact_rank(diagnostic):
    data = diagnostic.get("data") or {}
    value = data.get("impactSeverity")
    if isinstance(value, int) and 0 <= value <= 4:
        return value
    return MAJOR_THRESHOLD


def diagnostic_line(diagnostic):
    try:
        return int(diagnostic.get("range", {}).get("start", {}).get("line", -1)) + 1
    except (TypeError, ValueError):
        return 0


def normalized_message(diagnostic):
    return " ".join(str(diagnostic.get("message", "")).split())


def flatten_findings(results):
    rows = []
    for path in sorted((results.get("files") or {})):
        for diagnostic in results["files"].get(path) or []:
            rank = impact_rank(diagnostic)
            rows.append({
                "path": path,
                "line": diagnostic_line(diagnostic),
                "rule": str(diagnostic.get("code", "<unknown>")),
                "message": normalized_message(diagnostic),
                "impact_rank": rank,
                "impact": IMPACT_LABELS.get(rank, "unknown"),
            })
    return rows


def baseline_keys(entry):
    message = " ".join(str(entry.get("message", "")).split())
    base = (
        str(entry.get("path", "")),
        str(entry.get("rule", "")),
        message,
    )
    if "line" in entry:
        return {(base[0], base[1], int(entry["line"]), base[2])}
    return {("file",) + base}


def load_baseline(path):
    if not path.is_file():
        raise ScanError(f"missing Sonar baseline file: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    entries = data.get("entries", [])
    if not isinstance(entries, list):
        raise ScanError(f"invalid Sonar baseline entries in {path}")
    keys = {}
    for entry in entries:
        missing = [field for field in ("path", "rule", "message", "justification") if not entry.get(field)]
        if missing:
            raise ScanError(f"baseline entry missing {', '.join(missing)} in {path}")
        for key in baseline_keys(entry):
            keys[key] = entry
    return keys


def finding_baseline_keys(finding):
    file_key = ("file", finding["path"], finding["rule"], finding["message"])
    line_key = (finding["path"], finding["rule"], finding["line"], finding["message"])
    return (line_key, file_key)


def is_baselined(finding, baseline_index):
    return any(key in baseline_index for key in finding_baseline_keys(finding))


def git_changed_python_files(workspace):
    commands = [
        ["git", "diff", "--name-only", "HEAD", "--"],
        ["git", "ls-files", "--others", "--exclude-standard"],
    ]
    changed = set()
    for command in commands:
        completed = subprocess.run(
            command,
            cwd=workspace,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if completed.returncode != 0:
            raise ScanError("unable to determine changed files with git; use --all-files")
        for line in completed.stdout.splitlines():
            if line.endswith(".py") and (workspace / line).is_file():
                changed.add(Path(line).as_posix())
    return changed


def evaluate_gate(results, baseline_index, changed_files):
    findings = flatten_findings(results)
    counts = Counter(row["impact"] for row in findings)
    violations = []
    baselined_minor = 0
    unbaselined_minor = 0
    for row in findings:
        row["baselined"] = is_baselined(row, baseline_index)
        if row["impact_rank"] < MAJOR_THRESHOLD:
            if row["baselined"]:
                baselined_minor += 1
            else:
                unbaselined_minor += 1
        elif row["path"] in changed_files:
            violations.append(row)
    return {
        "findings": findings,
        "counts": counts,
        "violations": violations,
        "baselined_minor": baselined_minor,
        "unbaselined_minor": unbaselined_minor,
    }


def write_results(path, workspace, files, diagnostics, errors, extension):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "tool": "sonarlint-ls",
        "extension": str(extension),
        "analyzer": "sonarpython",
        "workspace": workspace.name,
        "scan_roots": list(SCAN_ROOTS),
        "file_count": len(files),
        "files": diagnostics,
        "errors": errors,
    }
    path.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def read_results(path):
    if not path.is_file():
        raise ScanError(f"missing Sonar results artifact: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data.get("files"), dict):
        raise ScanError(f"invalid Sonar results artifact: {path}")
    return data


def print_scan_summary(diagnostics, errors):
    total = sum(len(items) for items in diagnostics.values())
    print(f"sonar scan: {len(diagnostics)} files, {total} diagnostics, {len(errors)} file errors")


def print_gate_report(report, changed_files, all_files):
    counts = report["counts"]
    count_text = ", ".join(f"{name}={counts.get(name, 0)}" for name in IMPACT_LABELS.values())
    scope = "all scanned files" if all_files else f"{len(changed_files)} changed Python files"
    print(f"sonar gate: {len(report['findings'])} diagnostics ({count_text or 'none'}); gate scope: {scope}")
    print(
        "sonar gate minors: "
        f"{report['baselined_minor']} baselined, {report['unbaselined_minor']} not baselined"
    )
    rule_counts = Counter(row["rule"] for row in report["findings"])
    if rule_counts:
        rules = ", ".join(
            f"{rule}={count}" for rule, count in rule_counts.most_common(20))
        print(f"sonar gate top rules: {rules}")
    for row in report["violations"][:80]:
        print(f"SONAR-MAJOR {row['path']}:{row['line']}: {row['rule']} [{row['impact']}] {row['message']}")
    if len(report["violations"]) > 80:
        print(f"SONAR-MAJOR ... {len(report['violations']) - 80} further violations omitted")


def resolve_scan_files(workspace, explicit_files):
    if explicit_files:
        files = []
        for item in explicit_files:
            path = (workspace / item).resolve()
            if not path.is_file():
                raise ScanError(f"scan file does not exist: {item}")
            files.append(path)
        return files
    return iter_python_files(workspace)


def command_scan(args):
    workspace = Path(args.workspace).resolve()
    files = resolve_scan_files(workspace, args.file)
    extension = resolve_extension(args.extension)
    diagnostics, errors = scan_files(
        workspace,
        files,
        extension,
        timeout_per_file=args.timeout_per_file,
        settle=args.settle,
        progress=args.progress,
    )
    write_results(
        Path(args.output),
        workspace,
        files,
        diagnostics,
        errors,
        extension,
    )
    print_scan_summary(diagnostics, errors)
    print(f"sonar scan artifact: {args.output}")
    return 2 if errors else 0


def load_gate_inputs(args):
    workspace = Path(args.workspace).resolve()
    results = read_results(Path(args.results))
    baseline_index = load_baseline(Path(args.baseline))
    if args.all_files:
        changed_files = set(results["files"])
    else:
        changed_files = git_changed_python_files(workspace)
    return results, baseline_index, changed_files


def command_gate(args):
    results, baseline_index, changed_files = load_gate_inputs(args)
    if results.get("errors"):
        for error in results["errors"][:20]:
            print(f"SONAR-SCAN-ERROR {error.get('path')}: {error.get('error')}")
        return 2
    report = evaluate_gate(results, baseline_index, changed_files)
    print_gate_report(report, changed_files, args.all_files)
    return 1 if report["violations"] else 0


def command_check(args):
    scan_rc = command_scan(args)
    if scan_rc:
        return scan_rc
    args.results = args.output
    return command_gate(args)


def add_scan_arguments(parser):
    parser.add_argument("--workspace", default=".")
    parser.add_argument("--extension", default=None)
    parser.add_argument("--output", default=DEFAULT_OUTPUT)
    parser.add_argument("--timeout-per-file", type=float, default=90.0)
    parser.add_argument("--settle", type=float, default=1.0)
    parser.add_argument("--progress", action="store_true")
    parser.add_argument("--file", action="append", default=[])


def add_gate_arguments(parser):
    parser.add_argument("--workspace", default=".")
    parser.add_argument("--results", default=DEFAULT_OUTPUT)
    parser.add_argument("--baseline", default=DEFAULT_BASELINE)
    parser.add_argument("--all-files", action="store_true")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    scan = subparsers.add_parser("scan", help="run the JVM scan and write a JSON artifact")
    add_scan_arguments(scan)
    scan.set_defaults(func=command_scan)
    gate = subparsers.add_parser("gate", help="evaluate an existing JSON artifact")
    add_gate_arguments(gate)
    gate.set_defaults(func=command_gate)
    check = subparsers.add_parser("check", help="scan, then evaluate the standing gate")
    add_scan_arguments(check)
    check.add_argument("--results", default=DEFAULT_OUTPUT)
    check.add_argument("--baseline", default=DEFAULT_BASELINE)
    check.add_argument("--all-files", action="store_true")
    check.set_defaults(func=command_check)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ScanError, OSError, json.JSONDecodeError, subprocess.SubprocessError) as exc:
        print(f"sonar scan/gate error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
