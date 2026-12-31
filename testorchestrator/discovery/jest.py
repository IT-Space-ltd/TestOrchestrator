"""Jest adapter — literal configuration only (jest.config.* and
the package.json "jest" object; JS config is never executed).
File-level spec discovery is exact (`npx jest <path>`); describe/
it/test names are listed as CANDIDATES — jest `-t` filtering is a
regex over the full name path, so individual-test selection is
exposed only when native collection proves an unambiguous identity.
Multi-project repos preserve `projects[].name` on file items.
"""
import json
import re
from .base import (Item, Result, glob_match, iter_files,
                   read_text_bounded, rel_posix, setting)
from ..repo_paths import canonical_repo_path
from .cypress import _literal

KIND = "jest"
CFG_NAMES = ["jest.config.js", "jest.config.ts", "jest.config.mjs",
             "jest.config.cjs", "package.json"]
DEFAULT_MATCH = ["**/__tests__/**/*.[jt]s?(x)",
                 "**/*.@(spec|test).[jt]s?(x)"]
_TEST_RE = re.compile(
    r"^\s*(?:describe|it|test|it\.each|test\.each|"
    r"describe\.skip|it\.skip|test\.skip|xit|xtest|"
    r"it\.todo|test\.todo)\s*(?:\.\w+)?\s*\(\s*"
    r"[\"'`]([^\"'`]+)[\"'`]", re.M)


def _package_jest_config(text, warnings):
    try:
        cfg = json.loads(text).get("jest") or {}
    except Exception as exc:
        warnings.append(f"package.json: {exc}")
        return {}
    return {k: v for k, v in cfg.items()
            if isinstance(v, (str, list, bool))}


def _literal_jest_config(text):
    out = {}
    for k in ("roots", "testMatch", "testPathIgnorePatterns",
              "testEnvironment", "coverageDirectory"):
        lit = _literal(text, k)
        if lit is not None:
            out[k] = lit[0] if len(lit) == 1 and k in (
                "testEnvironment", "coverageDirectory") else lit
    return out


def _jest_project_names(text):
    proj = re.search(r"projects\s*:\s*\[(.*?)\]", text, re.S)
    if not proj:
        return []
    return re.findall(
        r"(?:displayName|name)\s*:\s*[\"\']([^\"\']+)[\"\']",
        proj.group(1))


def _warn_dynamic_jest_keys(text, rel, out, warnings):
    # dynamic keys → warn (non-literal right-hand side)
    for k in ("roots", "testMatch", "projects"):
        if re.search(k + r"\s*:\s*[A-Za-z_$]", text) and \
                k not in out:
            warnings.append(
                f"{rel}: {k} is dynamic — unresolved statically")


def _js_jest_config(text, rel, warnings):
    out = _literal_jest_config(text)
    names = _jest_project_names(text)
    if names:
        out["projects"] = names
    _warn_dynamic_jest_keys(text, rel, out, warnings)
    return out


def _read_config(base, cfg_rel, warnings):
    """Return (dict, src) — only literal values."""
    cands = [base / cfg_rel] if cfg_rel else \
        [base / c for c in CFG_NAMES]
    for p in cands:
        if not p.is_file():
            continue
        text = read_text_bounded(p, warnings, p.name)
        if text is None:
            continue
        rel = rel_posix(p, base)
        if p.name == "package.json":
            cfg = _package_jest_config(text, warnings)
            if cfg:
                return cfg, rel
            continue
        out = _js_jest_config(text, rel, warnings)
        if out:
            return out, rel
    return {}, ""


def _setting_source(override_value, config_value):
    if override_value:
        return "override"
    if config_value:
        return "config"
    return "default"


def _jest_projects(ctx, cfg, res):
    projects = cfg.get("projects") or \
        ctx.fp.settings().get("projects", [])
    if cfg.get("projects"):
        source = "config"
    elif projects:
        source = "override"
    else:
        source = "default"
    res.effective["projects"] = setting(projects, source)
    return projects


def _jest_test_items(path, rel, text):
    for match in _TEST_RE.finditer(text):
        yield Item(
            kind="test", path=rel, name=match.group(1),
            parent=path.stem, node_id="",
            granularity="test", selectable=False,
            warnings="candidate — jest -t is a name regex; exact "
                     "selection requires native collection")


def _scan_jest_file(path, base, projects, res):
    rel = rel_posix(path, base)
    res.items.append(Item(
        kind="suite", path=rel, name=path.stem,
        parent=rel_posix(path.parent, base),
        node_id=rel, granularity="file", selectable=True,
        members=projects,
        tags=("projects:" + ",".join(projects) if projects else "")))
    text = read_text_bounded(path, res.warnings, rel)
    if text:
        res.items.extend(_jest_test_items(path, rel, text))
        if _TEST_RE.search(text):
            res.needs_native = True


def _scan_jest_root(rd, base, match, ignore, projects, res):
    matched = False
    for path in iter_files(rd, base, res.warnings):
        if path.suffix.lstrip(".") not in ("js", "jsx", "ts", "tsx",
                                           "mjs", "cjs"):
            continue
        rel = rel_posix(path, base)
        if not glob_match(rel, match):
            continue
        if ignore and glob_match(rel, ignore):
            continue
        matched = True
        _scan_jest_file(path, base, projects, res)
    return matched


def parse(ctx) -> Result:
    res = Result(method="static")
    base = ctx.base
    cfg_rel = canonical_repo_path(ctx.fp.config_file)
    cfg, cfg_src = _read_config(base, cfg_rel, res.warnings)
    if cfg_src:
        res.effective["config_file"] = setting(cfg_src, "config")
    elif cfg_rel:
        res.warnings.append(
            f"configured config {cfg_rel!r} not found")

    roots = ctx.fp.test_roots() or cfg.get("roots") or ["."]
    res.effective["roots"] = setting(
        roots, _setting_source(ctx.fp.test_roots(), cfg.get("roots")))
    match = ctx.fp.include() or cfg.get("testMatch") or DEFAULT_MATCH
    res.effective["testMatch"] = setting(
        match, _setting_source(ctx.fp.include(), cfg.get("testMatch")))
    ignore = ctx.fp.exclude() or cfg.get("testPathIgnorePatterns", [])
    res.effective["ignore"] = setting(
        ignore, _setting_source(ctx.fp.exclude(),
                                cfg.get("testPathIgnorePatterns")))
    projects = _jest_projects(ctx, cfg, res)
    res.effective["testEnvironment"] = setting(
        cfg.get("testEnvironment") or "node",
        "config" if cfg.get("testEnvironment") else "default")

    matched = False
    for root in roots:
        rd = base if root in (".", "") else base / root
        if not rd.is_dir():
            res.warnings.append(f"test root {root!r} not found")
            continue
        matched = _scan_jest_root(rd, base, match, ignore, projects, res) or matched
    if not matched:
        res.warnings.append(
            "no test files matched — check roots/testMatch")
    return res
