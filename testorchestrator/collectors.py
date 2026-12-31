"""Target-side native collectors (2.7.0, M6).

Each framework ships a small script that runs INSIDE the isolated
staged checkout on the worker/SSH target and emits structured JSON
to Reports/collect.json — never parsed from human console output.
The JSON schema:

    {"framework": "...", "items": [
        {"kind": "suite|test|scenario", "path": "rel/path",
         "name": "...", "node_id": "EXACT SELECTOR",
         "granularity": "file|test|scenario",
         "parent": "...", "tags": ["m1"], "warnings": "..."}
    ], "warnings": [...]}

node_id is the EXACT executable selector: pytest ::nodeid incl.
generated param IDs, behave path:LINE, robot --test name, gtest
filter Suite.Test qualified by binary path, playwright
file::title-path, jest spec path.

These scripts run ONLY as part of the approved native-collection
dispatch — repository code may execute; that boundary is what the
approval gate and worker isolation exist for.
"""

PYTEST_COLLECT = r'''
"""pytest/pytest-bdd native collector — emits the collected item
list with EXACT node IDs (param IDs resolved by pytest itself)."""
import json, os, sys
from pathlib import Path

import pytest


def _publish(payload):
    """Atomic publication: a partially written collect.json is never
    visible to the ingestion side — the final file appears only when
    the document is complete."""
    import os
    Path("Reports").mkdir(exist_ok=True)
    tmp = Path("Reports/collect.json.tmp")
    tmp.write_text(json.dumps(payload))
    os.replace(tmp, "Reports/collect.json")


class _Collect:
    def __init__(self):
        self._items = []

    def pytest_collection_finish(self, session):
        items = []
        for it in session.items:
            markers = sorted({m.name for m in it.iter_markers()})
            path = getattr(it, "path", None) or getattr(it, "fspath",
                                                       None)
            try:
                path = str(path.relative_to(
                    session.config.rootpath)).replace(os.sep, "/") \
                    if path else ""
            except Exception:
                path = str(path or "").replace(os.sep, "/")
            cls = ""
            if it.cls is not None:
                cls = it.cls.__name__
            items.append({
                "kind": "test",
                "path": path,
                "name": it.name,
                "node_id": it.nodeid,
                "granularity": "test",
                "parent": cls,
                "tags": markers,
                "lineno": getattr(it, "lineno", None) or 0,
                "warnings": ""})
        self._items = items

    def pytest_sessionfinish(self, session, exitstatus):
        # complete is true ONLY for an authoritative collection outcome
        # (0 = tests collected, 5 = legitimately no tests). Collection
        # errors/interruption publish without completion evidence —
        # ingestion must preserve inventory on those.
        _publish({
            "framework": "pytest",
            "complete": exitstatus in (0, 5),
            "items": self._items,
            "warnings": [],
        })


if __name__ == "__main__":
    roots = sys.argv[1:] or ["."]
    rc = pytest.main(
        ["--collect-only", "-q", "-p", "no:cacheprovider"] + roots,
        plugins=[_Collect()])
    sys.exit(0 if rc in (0, 5) else 1)   # 5 = no tests collected
'''

ROBOT_COLLECT = r'''
"""Robot native collector — uses the framework's own suite model
(TestSuite.from_file_system) so native GWT cases, templates, tags
and localization are parsed by Robot itself."""
import json, os, sys
from pathlib import Path


def _rel_source(path):
    """Robot exposes absolute source paths; inventory is rooted at the
    framework project working directory and uses portable separators."""
    if not path:
        return ""
    try:
        rel = os.path.relpath(str(path), os.getcwd())
    except (OSError, ValueError):
        rel = str(path)
    return rel.replace(os.sep, "/")


def _walk(suite, parent=""):
    for t in suite.tests:
        tags = sorted(str(t) for t in t.tags)
        warn = ""
        if getattr(t, "template", None):
            warn = ("templated — a [Template] case runs as ONE test "
                    "with the template keyword; data rows are not "
                    "separate executable tests")
        yield {
            "kind": "test", "path": _rel_source(t.source),
            "name": t.name,
            "node_id": t.name,      # --test 'name' in this suite
            "granularity": "test", "parent": suite.name,
            "tags": tags, "warnings": warn}
    for sub in suite.suites:
        yield from _walk(sub, suite.name)


def _publish(payload):
    """Atomic publication: a partially written collect.json is never
    visible to the ingestion side — the final file appears only when
    the document is complete."""
    import os
    Path("Reports").mkdir(exist_ok=True)
    tmp = Path("Reports/collect.json.tmp")
    tmp.write_text(json.dumps(payload))
    os.replace(tmp, "Reports/collect.json")


def main():
    from robot.api import TestSuite
    roots = sys.argv[1:] or ["."]
    items = []
    warnings = []
    for root in roots:
        try:
            suite = TestSuite.from_file_system(root)
            items += list(_walk(suite))
            items.append({
                "kind": "suite", "path": root,
                "name": suite.name, "node_id": root,
                "granularity": "file", "parent": parent if (parent := "")
                else "", "tags": [], "warnings": ""})
        except Exception as exc:
            warnings.append(f"{root}: {exc}")
    # authoritative completion requires every root parsed — a root
    # that failed to parse means missing inventory, and treating the
    # result as complete could wrongly retire those rows.
    _publish({"framework": "robot", "complete": not warnings,
              "items": items, "warnings": warnings})


if __name__ == "__main__":
    main()
'''

BEHAVE_COLLECT = r'''
"""Behave native collector — behave --dry-run -f json resolves
localized keywords, Rules, outlines and examples expansion with
the runner's own parser."""
import json, subprocess, sys
from pathlib import Path


def _publish(payload):
    """Atomic publication: a partially written collect.json is never
    visible to the ingestion side — the final file appears only when
    the document is complete."""
    import os
    Path("Reports").mkdir(exist_ok=True)
    tmp = Path("Reports/collect.json.tmp")
    tmp.write_text(json.dumps(payload))
    os.replace(tmp, "Reports/collect.json")


def main():
    targets = sys.argv[1:] or ["features"]
    out = subprocess.run(
        [sys.executable, "-m", "behave", "--dry-run", "-f", "json",
         "--no-summary"] + targets,
        capture_output=True, text=True, timeout=600)
    items = []
    warnings = []
    try:
        # behave may print a runner banner ("USING RUNNER: ...")
        # before the JSON document on stdout. Parse from the first
        # JSON delimiter; the document itself is a feature array on
        # current behave versions (older versions used an object).
        text = out.stdout or ""
        start = min([pos for pos in (text.find("["), text.find("{"))
                     if pos >= 0], default=-1)
        if start < 0:
            raise ValueError("no JSON document in behave output")
        doc = json.loads(text[start:] or "{}")
        features = doc if isinstance(doc, list) else (
            doc.get("elements", []) or doc.get("features", []) or [])
        for feat in features:
            loc = feat.get("location", "")
            fpath = loc.split(":")[0]
            items.append({
                "kind": "suite", "path": fpath,
                "name": feat.get("name", ""),
                "node_id": fpath, "granularity": "file",
                "parent": "", "tags": feat.get("tags", []),
                "warnings": ""})
            for el in feat.get("elements", []):
                if el.get("type") not in ("scenario", "scenario_outline") \
                        and el.get("keyword", "") not in (
                        "Scenario", "Scenario Outline"):
                    continue
                line = (el.get("location") or "").split(":")
                nid = f"{line[0]}:{line[1]}" if len(line) > 1 \
                    else fpath
                items.append({
                    "kind": "scenario", "path": fpath,
                    "name": el.get("name", ""),
                    "node_id": nid, "granularity": "scenario",
                    "parent": feat.get("name", ""),
                    "tags": el.get("tags", []),
                    "warnings": ""})
    except Exception as exc:
        warnings.append(f"behave json parse: {exc}")
    if out.returncode not in (0, 1):
        warnings.append(f"behave rc={out.returncode}: "
                        f"{out.stderr[-300:]}")
    # authoritative completion: behave's own parser ran to completion
    # (rc 0/1 per dry-run semantics) and its JSON output parsed.
    complete = out.returncode in (0, 1) and not any(
        w.startswith("behave json parse") for w in warnings)
    _publish({"framework": "behave", "complete": complete,
              "items": items, "warnings": warnings})


if __name__ == "__main__":
    main()
'''

GTEST_COLLECT = r'''
"""gTest native collector — runs each binary --gtest_list_tests and
emits exe-qualified exact selectors: node_id = '<exe>||Suite.Test'.
Disabled and parametrized instances are surfaced verbatim."""
import glob, json, subprocess, sys
from pathlib import Path


def _publish(payload):
    """Atomic publication: a partially written collect.json is never
    visible to the ingestion side — the final file appears only when
    the document is complete."""
    import os
    Path("Reports").mkdir(exist_ok=True)
    tmp = Path("Reports/collect.json.tmp")
    tmp.write_text(json.dumps(payload))
    os.replace(tmp, "Reports/collect.json")


def main():
    pats = sys.argv[1:]
    items, warnings, exes = [], [], []
    # Executables settings may carry glob patterns (build/*) — expand
    # them against the staged checkout. Directories are never gtest
    # binaries; unmatched patterns surface as warnings.
    for pat in pats:
        matched = False
        for m in sorted(glob.glob(pat)):
            matched = True
            if Path(m).is_dir():
                continue
            if m not in exes:
                exes.append(m)
        if not matched:
            warnings.append(f"{pat}: no executable matched")
    if not pats:
        warnings.append("no executables configured — set "
                        "build_dir/executables on the project")
    for exe in exes:
        try:
            out = subprocess.run([exe, "--gtest_list_tests"],
                                 capture_output=True, text=True,
                                 timeout=120)
        except OSError as exc:
            warnings.append(f"{exe}: {exc}")
            continue
        if out.returncode != 0:
            warnings.append(f"{exe}: list_tests rc={out.returncode}")
            continue
        items.append({"kind": "suite", "path": exe, "name": exe,
                      "node_id": exe + "||", "granularity": "file",
                      "parent": "", "tags": ["executable"],
                      "warnings": ""})
        suite = ""
        for line in out.stdout.splitlines():
            if line and not line.startswith(" ") and \
                    line.rstrip().endswith("."):
                suite = line.strip()
            elif suite and line.strip():
                # Listing annotates values: 'AddsUp/0  # GetParam() =
                # 1'. The canonical name — what --gtest_filter and the
                # junit classname.test identity use — stops before the
                # '#' comment. Test names are C++ identifiers + /N and
                # can never contain whitespace or '#'.
                name = line.strip().split("#")[0].strip()
                disabled = name.startswith("DISABLED_")
                items.append({
                    "kind": "test", "path": exe,
                    "name": f"{suite}{name}",
                    "node_id": f"{exe}||{suite}{name}",
                    "granularity": "test", "parent": suite,
                    "tags": ["disabled"] if disabled else [],
                    "warnings": ""})
    _publish({"framework": "gtest", "complete": not warnings,
              "items": items, "warnings": warnings})


if __name__ == "__main__":
    main()
'''

PLAYWRIGHT_COLLECT = r'''// Playwright native collector (node) — `playwright test --list
// --reporter=json` resolves project variants, title hierarchy and
// parameterized instances with the framework's own collector.
const { execFileSync } = require("child_process");
const fs = require("fs");

// Atomic publication: collect.json appears only as a complete document —
// a partial write is never visible to ingestion.
function publish(payload) {
  fs.mkdirSync("Reports", { recursive: true });
  fs.writeFileSync("Reports/collect.json.tmp", JSON.stringify(payload));
  fs.renameSync("Reports/collect.json.tmp", "Reports/collect.json");
}
// win32: npx resolves to npx.cmd, and Node >=20.12 refuses to exec
// batch files directly (EINVAL without shell:true). Collect skips the
// deps step by design, so resolve the staged node_modules CLI
// deterministically — POSIX-installed .bin shims are useless on
// Windows, and PATH may hold an unrelated 'playwright' (e.g. the
// Python playwright.exe has no 'test' command).
const NPX = process.platform === "win32" ? "npx.cmd" : "npx";
const SHELL = process.platform === "win32";
let cli = null;
for (const p of ["node_modules/@playwright/test/cli.js",
                 "node_modules/playwright/cli.js"])
  if (fs.existsSync(p)) { cli = p; break; }
try {
  const out = cli
    ? execFileSync(process.execPath,
        [cli, "test", "--list", "--reporter=json"],
        { encoding: "utf-8", timeout: 600000 })
    : execFileSync(
        NPX, ["--no-install", "playwright", "test", "--list",
              "--reporter=json"],
        { encoding: "utf-8", timeout: 600000, shell: SHELL });
  const doc = JSON.parse(out || "{}");
  const items = [];
  const seen = {};
  // duplicates: (file, project, full title) — --grep is a regex over
  // the title path, so an identical title in the same file+project
  // cannot be selected uniquely; those stay candidates.
  const walk = (suite, parent) => {
    // --list schema moved file from suite.location.file (older) to
    // suite.file / spec.file (1.4x+). Accept all three.
    const loc = (suite.location || {}).file || suite.file || "";
    for (const spec of suite.specs || []) {
      const specloc = loc || spec.file || "";
      for (const t of spec.tests || []) {
        const proj = t.projectName || "";
        const title = [parent, suite.title || "",
                       spec.title || ""].filter(Boolean).join(" > ");
        const key = `${specloc}::${proj}::${title}`;
        const dup = seen[key]; seen[key] = true;
        items.push({
          kind: "test", path: specloc, name: spec.title || "",
          node_id: dup ? "" : ("t:" + title + ";;" + proj),
          granularity: "test", parent: suite.title || "",
          tags: proj ? [proj] : [],
          warnings: dup ? "duplicate title in file+project — "
            + "select the file instead" : ""});
      }
    }
    for (const sub of suite.suites || [])
      walk(sub, [parent, suite.title || ""]
           .filter(Boolean).join(" > "));
  };
  for (const s of doc.suites || []) walk(s, "");
  publish({ framework: "playwright", complete: true,
    items, warnings: [] });
} catch (e) {
  publish({ framework: "playwright", complete: false, items: [],
    warnings: [`playwright --list failed: ${e.message}`] });
}
'''

JEST_COLLECT = r'''// Jest native collector (node).
// Current-jest `--collectTests --json` emits per-test structured
// results WITHOUT running test bodies — nested describe names,
// expanded test.each/describe.each cases, skipped/todo markers.
// It still evaluates each file's top-level code → isolated target
// only. Older jest lacks --collectTests → fallback --listTests
// gives file-level identity; a warning marks tests as unresolved
// candidates (never fake selectors). Collection output is
// discovery metadata — `wouldRun` rows are NOT passing results;
// execution ingestion is a separate path.
const { execFileSync } = require("child_process");
const fs = require("fs");
// win32: npx resolves to npx.cmd, and Node >=20.12 refuses to exec
// batch files directly (EINVAL without shell:true). Prefer the staged
// node_modules jest CLI over npx resolution (same rationale as the
// playwright collector — POSIX .bin shims don't run on Windows and
// PATH may resolve an unrelated binary).
const NPX = process.platform === "win32" ? "npx.cmd" : "npx";
const SHELL = process.platform === "win32";
let jestCli = null;
for (const p of ["node_modules/jest-cli/bin/jest.js",
                 "node_modules/jest/bin/jest.js"])
  if (fs.existsSync(p)) { jestCli = p; break; }
const jestArgv = (jestCli
  ? [process.execPath, jestCli]
  : [NPX, "--no-install", "jest"]);
// jest reports absolute paths — inventory is framework-root-relative
// (the collector runs with cwd = the framework project root), with
// forward slashes on every platform.
const pathmod = require("path");
const toRel = (p) => {
  if (!p) return "";
  const r = pathmod.isAbsolute(p) ? pathmod.relative(process.cwd(), p) : p;
  return r.split(pathmod.sep).join("/");
};
const warnings = [];
let items = [];
function emit() {
  // complete only when enumeration is authoritative: the fallback
  // (--collectTests unsupported) degrades to file-level inventory —
  // test-level rows would be missing, so retirement must not follow;
  // a failed collection likewise. Both surface as warnings.
  fs.mkdirSync("Reports", { recursive: true });
  fs.writeFileSync("Reports/collect.json.tmp",
    JSON.stringify({ framework: "jest",
      complete: warnings.length === 0, items, warnings }));
  fs.renameSync("Reports/collect.json.tmp", "Reports/collect.json");
}
let out = "";
try {
  out = execFileSync(
    jestArgv[0],
    jestArgv.slice(1).concat(["--collectTests", "--json"]),
    { encoding: "utf-8", timeout: 600000, shell: SHELL });
} catch (e) {
  // --collectTests unsupported/failed → file-level fallback
  try {
    const lout = execFileSync(
      jestArgv[0],
      jestArgv.slice(1).concat(["--listTests", "--json"]),
      { encoding: "utf-8", timeout: 600000, shell: SHELL });
    items = (JSON.parse(lout || "[]")).map(p0 => {
      const rel = toRel(p0);
      return {
        kind: "suite", path: rel, name: rel.split("/").pop(),
        node_id: rel, granularity: "file", parent: "",
        tags: [], warnings: "" };
    });
    warnings.push("--collectTests unavailable (" + e.message +
      ") — file-level inventory only; per-test selection " +
      "requires a jest version that supports --collectTests");
  } catch (e2) {
    warnings.push(`jest collection failed: ${e2.message}`);
  }
  emit(); process.exit(0);
}
const doc = JSON.parse(out || "{}");
const seen = {};                       // duplicate fullName index
for (const tr of (doc.testResults || [])) {
  const rel = toRel(tr.name || tr.testFilePath || "");
  items.push({ kind: "suite", path: rel,
    name: rel.split("/").pop(), node_id: rel,
    granularity: "file", parent: "", tags: [], warnings: "" });
  for (const a of (tr.assertionResults || [])) {
    const full = a.fullName || a.title || "";
    const status = a.status || "";
    const dup = seen[rel + "::" + full];
    seen[rel + "::" + full] = true;
    // selectable only when the full name is unique in its file —
    // -t matches the complete name path, so identical names in the
    // same file are NOT disambiguable by pattern.
    items.push({
      kind: "test", path: rel, name: full,
      parent: (a.ancestorTitles || []).join(" "),
      node_id: dup ? "" : ("t:" + full),
      granularity: "test", parent2: rel,
      selectable: !dup && status !== "skipped" &&
                  status !== "todo" && status !== "pending",
      tags: status !== "passed" ? status : "",
      warnings: dup ? "duplicate full name in file — select the "
        + "file instead (testNamePattern cannot disambiguate)"
        : "" });
  }
}
emit();
'''

CYPRESS_COLLECT = r'''// Cypress collector (node) — no native list command exists;
// file-level inventory comes from static specPattern resolution.
const fs = require("fs");
fs.mkdirSync("Reports", { recursive: true });
fs.writeFileSync("Reports/collect.json", JSON.stringify({
  framework: "cypress", items: [], noop: true,
  warnings: ["cypress has no native list command — file-level " +
             "inventory comes from static specPattern resolution " +
             "(literal config)"] }));
'''

NODE_SCRIPTS = {"playwright", "jest", "cypress"}

# framework → (script content, interpreter argv builder)
COLLECT_SCRIPTS = {
    "pytest": PYTEST_COLLECT, "pytest-bdd": PYTEST_COLLECT,
    "playwright-pytest": PYTEST_COLLECT,
    "robot": ROBOT_COLLECT, "behave": BEHAVE_COLLECT,
    "gtest": GTEST_COLLECT, "jest": JEST_COLLECT,
    "playwright": PLAYWRIGHT_COLLECT,
    "cypress": CYPRESS_COLLECT,
}
