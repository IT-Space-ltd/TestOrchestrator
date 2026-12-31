"""pytest discovery adapter — static stdlib `ast` parse only.

What static inspection establishes: test files per configured
python_files patterns; test classes/functions; parametrize markers;
@pytest.mark.* markers. Exact `::nodeid` is emitted only for
unparametrized tests — parametrized expansion requires native
`pytest --collect-only` (arbitrary ids= make static resolution
unreliable) and is marked a non-selectable candidate.
"""
import ast
from .base import (Item, Result, glob_match, iter_files, nodeid_for,
                   read_text_bounded, rel_posix, setting)
from ..repo_paths import canonical_repo_path

KIND = "pytest"
DEFAULTS = {"python_files": ["test_*.py", "*_test.py"],
            "python_classes": ["Test*"],
            "python_functions": ["test*"],
            "testpaths": ["tests"]}


def _toml_pytest_config(text):
    import tomllib
    data = tomllib.loads(text).get("tool", {}).get(
        "pytest", {}).get("ini_options", {})
    found = {}
    for k in ("testpaths", "python_files",
              "python_classes", "python_functions",
              "addopts"):
        if k in data:
            v = data[k]
            found[k] = v if isinstance(v, list) else str(v).split()
    return found


def _cfg_pytest_config(text, filename):
    import configparser
    cp = configparser.ConfigParser()
    cp.read_string(text)
    sect = "pytest" if filename == "pytest.ini" else "tool:pytest"
    found = {}
    if cp.has_section(sect):
        for k in ("testpaths", "python_files",
                  "python_classes", "python_functions",
                  "addopts"):
            if cp.has_option(sect, k):
                found[k] = cp.get(sect, k).split()
    return found


def _read_pytest_config_file(p, warnings):
    text = read_text_bounded(p, warnings, p.name)
    if text is None:
        return {}
    if p.suffix == ".toml":
        return _toml_pytest_config(text)
    return _cfg_pytest_config(text, p.name)


def _ini_config(base, rel_cfg, warnings):
    """Read pytest config literal settings — pytest.ini / setup.cfg /
    tox.ini / pyproject.toml. Returns (dict, source) — only literal
    keys; everything else stays default with source recorded."""
    found = {}
    cand = []
    if rel_cfg:
        cand.append(base / rel_cfg)
    else:
        cand += [base / "pytest.ini", base / "pyproject.toml",
                 base / "setup.cfg", base / "tox.ini"]
    for p in cand:
        if not p.is_file():
            continue
        try:
            found = _read_pytest_config_file(p, warnings)
        except Exception as exc:
            warnings.append(f"{p.name}: config parse error ({exc})")
        if found:
            return found, rel_posix(p, base)
    return found, ""


def _is_parametrized(fn) -> bool:
    for d in fn.decorator_list:
        s = ast.unparse(d) if hasattr(ast, "unparse") else ""
        if "parametrize" in s:
            return True
    return False


def _marks(fn) -> list:
    out = []
    for d in fn.decorator_list:
        try:
            s = ast.unparse(d)
        except Exception:
            continue
        if s.startswith("pytest.mark."):
            out.append(s[len("pytest.mark."):].split("(")[0])
        elif s.startswith("mark."):
            out.append(s[5:].split("(")[0])
    return out


def _append_test_item(ch, rel, prefix, res):
    marks = _marks(ch)
    nid = nodeid_for(rel, prefix + [ch.name])
    parametrized = _is_parametrized(ch)
    if parametrized:
        res.needs_native = True
    res.items.append(Item(
        kind="test", path=rel, name=ch.name,
        parent="/".join(prefix) or "", node_id=nid,
        granularity="test", selectable=not parametrized,
        tags=",".join(marks),
        warnings=("parametrized — native collection required to resolve "
                  "case IDs") if parametrized else ""))


def _walk_node(node, rel, prefix, res, fn_match):
    for ch in getattr(node, "body", []):
        if isinstance(ch, ast.ClassDef):
            if glob_match(ch.name, fn_match["python_classes"]):
                _walk_node(ch, rel, prefix + [ch.name], res, fn_match)
        elif isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if glob_match(ch.name, fn_match["python_functions"]):
                _append_test_item(ch, rel, prefix, res)


def _match_settings(ctx, cfg, res):
    fn_match = {k: ctx.fp.settings().get(k) or cfg.get(k)
                or DEFAULTS[k]
                for k in ("python_files", "python_classes",
                          "python_functions")}
    for key, value in fn_match.items():
        if key in ctx.fp.settings():
            source = "override"
        elif key in cfg:
            source = "config"
        else:
            source = "default"
        res.effective[key] = setting(value, source)
    return fn_match


def _test_roots(ctx, cfg, res):
    roots = ctx.fp.test_roots() or cfg.get("testpaths") or \
        DEFAULTS["testpaths"]
    if ctx.fp.test_roots():
        source = "override"
    elif "testpaths" in cfg:
        source = "config"
    else:
        source = "default"
    res.effective["test_roots"] = setting(roots, source)
    return roots


def _parse_python_file(path, rel, res):
    text = read_text_bounded(path, res.warnings, rel)
    if text is None:
        return None
    try:
        return ast.parse(text, filename=rel)
    except SyntaxError as exc:
        res.warnings.append(f"{rel}: syntax error ({exc})")
        return None


def _scan_pytest_file(path, base, fn_match, res):
    rel = rel_posix(path, base)
    tree = _parse_python_file(path, rel, res)
    if tree is None:
        return True
    tests = [n for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
             and glob_match(n.name, fn_match["python_functions"])]
    if not tests:
        return True          # support file — not a test item
    res.items.append(Item(
        kind="suite", path=rel, name=path.stem,
        parent=rel_posix(path.parent, base),
        node_id=rel, granularity="file", selectable=True,
        tags=f"{len(tests)} tests"))
    _walk_node(tree, rel, [], res, fn_match)
    return len(res.items) < 10000


def _scan_pytest_root(rdir, base, inc, exc, fn_match, res):
    capped = False
    for path in iter_files(rdir, base, res.warnings):
        rel = rel_posix(path, base)
        if exc and glob_match(rel, exc):
            continue
        if path.suffix != ".py" or not glob_match(path.name, inc):
            continue
        if not _scan_pytest_file(path, base, fn_match, res):
            capped = True
            break
    return capped


def parse(ctx) -> Result:
    res = Result(method="static")
    base = ctx.base
    cfg_rel = canonical_repo_path(ctx.fp.config_file)
    cfg, cfg_src = _ini_config(base, cfg_rel, res.warnings)
    fn_match = _match_settings(ctx, cfg, res)
    if cfg_src:
        res.effective["config_file"] = setting(cfg_src, "config")
    elif cfg_rel:
        res.warnings.append(
            f"configured config file {cfg_rel!r} not found")
    roots = _test_roots(ctx, cfg, res)
    inc = ctx.fp.include() or fn_match["python_files"]
    exc = ctx.fp.exclude()
    res.effective["include"] = setting(
        inc, "override" if ctx.fp.include() else "config")
    res.effective["exclude"] = setting(
        exc, "override" if ctx.fp.exclude() else "default")

    missing = 0
    capped = False
    for root in roots:
        rdir = base / root
        if not rdir.is_dir():
            missing += 1
            res.warnings.append(f"test root {root!r} not found")
            continue
        capped = _scan_pytest_root(rdir, base, inc, exc, fn_match, res) or capped
        if capped:
            res.warnings.append("item cap reached — partial")
            break
    if missing == len(roots):
        res.warnings.append("no test roots found — nothing discovered")
    return res
