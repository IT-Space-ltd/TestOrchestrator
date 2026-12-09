"""pytest-bdd adapter — links feature scenarios to executable
pytest test functions via `@scenario(...)` / `scenarios(...)`
AST calls. Two relationships kept distinct (review §3):
  binding   scenario → pytest test function (what can execute)
  matching  scenario step → step-definition (informational only)
A scenario is selectable only when an exact bound test exists —
parametrized/custom-id bindings are candidates needing native
collection."""
import ast
from .base import (Item, Result, glob_match, iter_files, nodeid_for,
                   read_text_bounded, rel_posix, setting)
from . import gherkin

FEATURE_FILE_SUFFIX = '.feature'

KIND = "pytest-bdd"


def _lit(node):
    """Literal str arg → value, else None (non-literal = dynamic)."""
    try:
        return ast.literal_eval(node)
    except Exception:
        return None


def _resolve(feat_arg: str, test_rel: str) -> str:
    """Decorator paths are relative to the TEST FILE's directory —
    normalize to repo-relative."""
    import posixpath
    base_dir = posixpath.dirname(test_rel)
    return posixpath.normpath(posixpath.join(base_dir, feat_arg))


def _call_name(call):
    return ast.unparse(call.func) if hasattr(ast, "unparse") else ""


def _scenario_binding(call, fn_name, rel, bound):
    args = [_lit(a) for a in call.args]
    feature = next((a for a in args
                    if isinstance(a, str) and
                    a.endswith(FEATURE_FILE_SUFFIX)), None)
    scenario = next((a for a in args
                     if isinstance(a, str) and
                     not a.endswith(FEATURE_FILE_SUFFIX)), None)
    if feature and scenario:
        bound[(_resolve(feature, rel), scenario)] = \
            nodeid_for(rel, [fn_name])
        return False
    return True


def _wildcard_binding(call, fn_name, rel, wildcard):
    feature = _lit(call.args[0]) if call.args else None
    if not isinstance(feature, str):
        return True
    # may name a dir (all features under it) or a single .feature —
    # resolved in parse()
    wildcard.setdefault(_resolve(feature, rel), []).append(
        nodeid_for(rel, [fn_name]))
    return False


def _handle_binding_call(call, fn_name, rel, bound, wildcard):
    if not isinstance(call, ast.Call):
        return 0
    name = _call_name(call)
    if name.endswith("scenario") and not name.endswith("scenarios"):
        return int(_scenario_binding(call, fn_name, rel, bound))
    if name.endswith("scenarios"):
        return int(_wildcard_binding(call, fn_name, rel, wildcard))
    return 0


def _binding_calls_in_node(node):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        for decorator in node.decorator_list:
            yield decorator, node.name
    elif isinstance(node, (ast.Expr, ast.Assign)):
        value = node.value
        if isinstance(value, ast.Call):
            yield value, ""


def _collect_file_bindings(rel, base, res, bound, wildcard):
    path = base / rel
    text = read_text_bounded(path, res.warnings, rel)
    if text is None:
        return 0
    try:
        tree = ast.parse(text, filename=rel)
    except SyntaxError as exc:
        res.warnings.append(f"{rel}: syntax error ({exc})")
        return 0
    dynamic_calls = 0
    for node in ast.walk(tree):
        for call, fn_name in _binding_calls_in_node(node):
            dynamic_calls += _handle_binding_call(
                call, fn_name, rel, bound, wildcard)
    return dynamic_calls


def _collect_bindings(py_files, base, res):
    """Return {(feature_rel, scenario_name): nodeid} plus counts of
    wildcard `scenarios(...)` binds (those mark the feature file's
    scenarios bound by name — still exact)."""
    bound = {}
    wildcard = {}
    dynamic_calls = 0
    for rel in py_files:
        dynamic_calls += _collect_file_bindings(
            rel, base, res, bound, wildcard)
    return bound, wildcard, dynamic_calls


def _scan_bdd_roots(base, feat_roots, test_roots, exc, res):
    features, py_files = [], []
    for root in feat_roots + test_roots:
        rd = base / root
        if not rd.is_dir():
            res.warnings.append(f"root {root!r} not found")
            continue
        for path in iter_files(rd, base, res.warnings):
            rel = rel_posix(path, base)
            if exc and glob_match(rel, exc):
                continue
            if path.suffix == FEATURE_FILE_SUFFIX and root in feat_roots:
                features.append((rel, path))
            elif path.suffix == ".py":
                py_files.append(rel)
    return features, py_files


def _wildcard_hit(rel, wildcard):
    return rel in wildcard or any(
        rel.startswith(w.rstrip("/") + "/")
        for w in wildcard if not w.endswith(FEATURE_FILE_SUFFIX))


def _scenario_items(feat, rel, parent_name, bound, wildcard, res):
    items = []
    exact_node_ids = []
    for scenario in feat["scenarios"]:
        node_id = bound.get((rel, scenario["name"]))
        warning = ""
        if node_id is None and _wildcard_hit(rel, wildcard):
            # scenarios() generates test_<slug> node IDs — the exact
            # selector is not statically derivable
            warning = ("bound via scenarios() — generated node IDs "
                       "require native collection to select")
            res.needs_native = True
        elif node_id is None:
            warning = ("no @scenario/scenarios binding found — "
                       "native collection required")
            res.needs_native = True
        if node_id:
            exact_node_ids.append(node_id)
        items.append(Item(
            kind="scenario", path=rel, name=scenario["name"],
            parent=parent_name,
            node_id=node_id or "",
            granularity="scenario", selectable=bool(node_id),
            tags=",".join(scenario["tags"]), warnings=warning))
    return items, exact_node_ids


def _suite_selectability(feat, exact_node_ids):
    if exact_node_ids:
        return True, ""
    if feat["scenarios"]:
        return False, (
            "no exact @scenario binding for any scenario — "
            "feature-level selection cannot resolve node IDs; "
            "bind scenarios with @scenario(feature, name) or "
            "use native collection")
    return False, "feature has no scenarios"


def _process_feature(rel, path, base, bound, wildcard, res):
    text = read_text_bounded(path, res.warnings, rel)
    if text is None:
        return
    feat = gherkin.parse_feature(text, rel)
    res.warnings += feat["warnings"]
    parent_name = feat["title"] or path.stem
    scenario_items, exact_node_ids = _scenario_items(
        feat, rel, parent_name, bound, wildcard, res)
    selectable, suite_warning = _suite_selectability(feat, exact_node_ids)
    res.items.append(Item(
        kind="suite", path=rel, name=parent_name,
        parent=str(path.parent.relative_to(base)),
        node_id=rel, granularity="file",
        selectable=selectable,
        tags=",".join(feat["tags"]), warnings=suite_warning))
    res.items.extend(scenario_items)


def parse(ctx) -> Result:
    res = Result(method="static")
    base = ctx.base
    feat_roots = ctx.fp.feature_roots() or ["features"]
    test_roots = ctx.fp.test_roots() or ["tests"]
    res.effective["feature_roots"] = setting(
        feat_roots, "override" if ctx.fp.feature_roots() else "default")
    res.effective["test_roots"] = setting(
        test_roots, "override" if ctx.fp.test_roots() else "default")
    exc = ctx.fp.exclude()

    features, py_files = _scan_bdd_roots(
        base, feat_roots, test_roots, exc, res)
    bound, wildcard, dynamic = _collect_bindings(py_files, base, res)
    if dynamic:
        res.warnings.append(
            f"{dynamic} non-literal @scenario/scenarios call(s) — "
            "dynamic bindings unresolved statically")
        res.needs_native = True
    for rel, path in features:
        _process_feature(rel, path, base, bound, wildcard, res)
    if not features:
        res.warnings.append("no .feature files under feature roots")
    return res
