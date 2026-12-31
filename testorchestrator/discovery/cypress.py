"""Cypress adapter — file-level spec discovery only (reliable
granularity; per-test `--spec`+`-g` filtering is NOT exact, so no
test-level selection is exposed). Config is literal-extracted —
JS config is never executed: `specPattern`, `excludeSpecPattern`,
`testingType`/`e2e`/`component` read via bounded regex; imported
or computed config → 'unresolved statically' warning and explicit
defaults (with source='default', never silent substitution)."""
import re
from .base import (Item, Result, glob_match, iter_files,
                   read_text_bounded, rel_posix, setting)
from ..repo_paths import canonical_repo_path

KIND = "cypress"
DEFAULT_SPEC = ["cypress/e2e/**/*.cy.{js,jsx,ts,tsx}",
                "**/*.cy.{js,jsx,ts,tsx}"]
CFG_NAMES = ["cypress.config.js", "cypress.config.ts",
             "cypress.config.mjs", "cypress.config.cjs",
             "cypress.json"]


def _literal(text, key):
    """Extract a literal string/array value for `key` from config
    text — returns None for anything non-literal (variables,
    imports, expressions)."""
    m = re.search(key + r"\s*:\s*(\[[^\]]*\]|\"[^\"]*\"|'[^']*')",
                  text)
    if not m:
        return None
    v = m.group(1).strip()
    if v.startswith("["):
        inner = [x.strip().strip("\"'")
                 for x in v[1:-1].split(",") if x.strip()]
        return inner
    return [v.strip("\"'")]


def _read_config(base, cfg_rel, warnings):
    candidates = [base / cfg_rel] if cfg_rel else \
        [base / c for c in CFG_NAMES]
    for path in candidates:
        if path.is_file():
            return (read_text_bounded(path, warnings, path.name),
                    rel_posix(path, base))
    return None, ""


def _apply_config(cfg_text, cfg_src, spec, excl, res):
    if cfg_text is None:
        return spec, "override" if spec else "default", excl, \
            "override" if excl else "default", ""
    res.effective["config_file"] = setting(cfg_src, "config")
    spec_src = "override" if spec else "default"
    excl_src = "override" if excl else "default"
    lit = _literal(cfg_text, "specPattern")
    if lit and not spec:
        spec, spec_src = lit, "config"
    excluded = _literal(cfg_text, "excludeSpecPattern")
    if excluded and not excl:
        excl, excl_src = excluded, "config"
    match = re.search(r"(e2e|component)\s*:", cfg_text)
    testing_type = match.group(1) if match else ""
    if re.search(r"specPattern\s*:\s*[A-Za-z_$]", cfg_text) and not spec:
        res.warnings.append(
            f"{cfg_src}: specPattern is dynamic (imported or "
            "computed) — unresolved statically; no default "
            "substituted")
    return spec, spec_src, excl, excl_src, testing_type


def _scan_spec_root(rd, base, inc_fns, excl, testing_type, res):
    matched = False
    for path in iter_files(rd, base, res.warnings):
        rel = rel_posix(path, base)
        if not glob_match(rel, inc_fns):
            continue
        if excl and glob_match(rel, excl):
            continue
        matched = True
        res.items.append(Item(
            kind="suite", path=rel, name=path.stem,
            parent=rel_posix(path.parent, base),
            node_id=rel, granularity="file", selectable=True,
            tags=testing_type or "e2e"))
    return matched


def _scan_specs(ctx, base, spec, excl, testing_type, res):
    inc_fns = [p for p in spec if "*" in p or p.endswith(
        (".js", ".ts", ".jsx", ".tsx"))]
    matched = False
    for root in ctx.fp.test_roots() or ["."]:
        rd = base if root in (".", "") else base / root
        if not rd.is_dir():
            res.warnings.append(f"test root {root!r} not found")
            continue
        matched = _scan_spec_root(rd, base, inc_fns, excl, testing_type, res) or matched
    return matched


def parse(ctx) -> Result:
    res = Result(method="static")
    base = ctx.base
    cfg_rel = canonical_repo_path(ctx.fp.config_file)
    cfg_text, cfg_src = _read_config(base, cfg_rel, res.warnings)
    spec, spec_src, excl, excl_src, testing_type = _apply_config(
        cfg_text, cfg_src, ctx.fp.include(), ctx.fp.exclude(), res)
    if cfg_text is None and cfg_rel:
        res.warnings.append(
            f"configured config {cfg_rel!r} not found — using "
            "explicit include/test_roots only")
    if not spec:
        spec = ctx.fp.test_roots() or DEFAULT_SPEC
        spec_src = "override" if ctx.fp.test_roots() else "default"
    res.effective["specPattern"] = setting(spec, spec_src)
    res.effective["excludeSpecPattern"] = setting(excl, excl_src)
    res.effective["testingType"] = setting(
        testing_type or "e2e", "config" if testing_type else "default")
    if not _scan_specs(ctx, base, spec, excl, testing_type, res):
        res.warnings.append(
            "no spec files matched specPattern — check config or "
            "include patterns")
    return res
