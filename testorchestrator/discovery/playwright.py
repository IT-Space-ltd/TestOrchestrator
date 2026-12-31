"""Playwright Test (JS/TS) adapter — literal config extraction +
spec-file listing. `testDir`, `testMatch`/`testIgnore`, `projects:
[{name}]` read literally; computed/imported config → 'unresolved
statically' warning, no silent defaults. File-level selection is
exact (`npx playwright test <file> --project=X`); per-test
selection via --grep is NOT exact (substring matching) so
test-level items are candidates only."""
import re
from .base import (Item, Result, glob_match, iter_files,
                   read_text_bounded, rel_posix, setting)
from ..repo_paths import canonical_repo_path
from .cypress import _literal

KIND = "playwright"
CFG_NAMES = ["playwright.config.ts", "playwright.config.js",
             "playwright.config.mts", "playwright.config.mjs"]
DEFAULT_MATCH = ["**/*.@(spec|test).?(c|m)[jt]s?(x)"]


def _projects(text):
    """Literal project names — `name: 'x'` inside projects:[...]."""
    m = re.search(r"projects\s*:\s*\[(.*?)\]", text, re.S)
    if not m:
        return []
    return re.findall(r"name\s*:\s*[\"']([^\"']+)[\"']", m.group(1))


def _setting_source(override_value, config_value):
    if override_value:
        return "override"
    if config_value:
        return "config"
    return "default"


def _read_config(base, cfg_rel, warnings):
    candidates = [base / cfg_rel] if cfg_rel else \
        [base / c for c in CFG_NAMES]
    for path in candidates:
        if path.is_file():
            return (read_text_bounded(path, warnings, path.name),
                    rel_posix(path, base))
    return None, ""


def _apply_config(cfg_text, cfg_src, match, ignore, res):
    test_dir = ""
    projects = []
    match_src = "override" if match else "default"
    if cfg_text is None:
        return test_dir, match, match_src, ignore, projects
    res.effective["config_file"] = setting(cfg_src, "config")
    literal_dir = _literal(cfg_text, "testDir")
    if literal_dir:
        test_dir = literal_dir[0]
    literal_match = _literal(cfg_text, "testMatch")
    if literal_match and not match:
        match, match_src = literal_match, "config"
    literal_ignore = _literal(cfg_text, "testIgnore")
    if literal_ignore and not ignore:
        ignore = literal_ignore
    projects = _projects(cfg_text)
    dynamic = [k for k in ("testDir", "testMatch")
               if re.search(k + r"\s*:\s*[A-Za-z_$]", cfg_text)]
    if dynamic:
        res.warnings.append(
            f"{cfg_src}: {', '.join(dynamic)} dynamic — unresolved "
            "statically; explicit overrides/roots used")
    return test_dir, match, match_src, ignore, projects


def _scan_spec_root(rd, base, match, ignore, projects, res):
    matched = False
    for path in iter_files(rd, base, res.warnings):
        rel = rel_posix(path, base)
        if path.suffix.lstrip(".") not in (
                "js", "ts", "jsx", "tsx", "mts", "cts", "mjs", "cjs"):
            continue
        if not glob_match(rel, match):
            continue
        if ignore and glob_match(rel, ignore):
            continue
        matched = True
        res.items.append(Item(
            kind="suite", path=rel, name=path.stem,
            parent=rel_posix(path.parent, base),
            node_id=rel, granularity="file", selectable=True,
            members=projects,
            tags=("projects:" + ",".join(projects)
                  if projects else "")))
    return matched


def _scan_specs(base, roots, match, ignore, projects, res):
    matched = False
    for root in roots:
        rd = base if root in (".", "") else base / root
        if not rd.is_dir():
            res.warnings.append(f"testDir {root!r} not found")
            continue
        matched = _scan_spec_root(
            rd, base, match, ignore, projects, res) or matched
    return matched


def parse(ctx) -> Result:
    res = Result(method="static")
    base = ctx.base
    cfg_rel = canonical_repo_path(ctx.fp.config_file)
    cfg_text, cfg_src = _read_config(base, cfg_rel, res.warnings)
    test_dir, match, match_src, ignore, projects = _apply_config(
        cfg_text, cfg_src, ctx.fp.include(), ctx.fp.exclude(), res)
    if cfg_text is None and cfg_rel:
        res.warnings.append(f"configured config {cfg_rel!r} not found")
    roots = ctx.fp.test_roots() or ([test_dir] if test_dir else ["."])
    res.effective["testDir"] = setting(
        roots, _setting_source(ctx.fp.test_roots(), test_dir))
    if not match:
        match = DEFAULT_MATCH
        match_src = "default"
    res.effective["testMatch"] = setting(match, match_src)
    res.effective["testIgnore"] = setting(
        ignore, "config" if ignore else "default")
    res.effective["projects"] = setting(
        projects or ctx.fp.settings().get("projects", []),
        "config" if projects else "default")
    if not _scan_specs(base, roots, match, ignore, projects, res):
        res.warnings.append(
            "no spec files matched testMatch — check testDir/patterns")
    return res
