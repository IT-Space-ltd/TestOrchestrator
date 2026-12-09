"""Bruno adapter — collection discovery for `bru` CLI execution.

Bruno collections are directory trees rooted at a marker file —
``bruno.json`` or ``opencollection.yml`` — containing ``.bru`` or
YAML request files, folders (with optional ``folder.bru``/
``bruno.yml`` metadata), environments, and scripts.

Static inspection is bounded and never executes: ``.bru`` files
are parsed for meta/name/type/tags/script-block PRESENCE (scripts
are repository code — flagged, not run, and no requests are sent).

Selection semantics (v4 docs):
- ``bru run [paths...]`` accepts multiple files/folders IN ORDER
  from the collection root — path-based identities, not names.
- Recursive folder execution is EXPLICIT (``-r``); it is never
  implied by selecting a folder.
- Duplicate request names across folders are unambiguous because
  the selector is the path.
- Assertions/tests inside a request are outcomes, not executable
  items.

Settings keys (fp.settings_json): collection_roots[] (roots
containing bruno.json/opencollection.yml; default: scan),
environment (--env name), environment_file (--env-file),
global_environment (--global-env), workspace_path, data_file,
iterations, delay_ms, include_tags, exclude_tags, tests_only,
bail, insecure, developer_mode (requires explicit approval —
developer mode widens script capabilities; safe sandbox is the
default), module_cache (never enabled by default).
"""
import re
from .base import (Item, Result, glob_match, iter_files,
                   read_text_bounded, rel_posix, setting)

KIND = "bruno"
_ROOT_MARKERS = ("bruno.json", "opencollection.yml")
_REQ_EXT = (".bru",)
_YAML_REQ_KEYS = ("type:", "request:", "name:")   # opencollection
_TAGS_RE = re.compile(r'^\s*tags?\s*:\s*\[?([^\]\n]*)', re.M)
_SCRIPT_RE = re.compile(
    r'^\s*(script(?::[\w-]+)?|tests|assert|vars(?::[\w-]+)?)\s*{',
    re.M)


def _meta_value(text, key):
    prefix = key + ":"
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(prefix):
            return stripped[len(prefix):].strip()
    return ""


def _configured_collection_roots(base, configured, warnings):
    found = []
    for rel in configured:
        rd = base / rel
        if not rd.is_dir():
            warnings.append(f"collection root {rel!r} not found")
            continue
        if not any((rd / m).is_file() for m in _ROOT_MARKERS):
            warnings.append(
                f"{rel}: no bruno.json / opencollection.yml — "
                "not a Bruno collection root")
            continue
        found.append((rel, rd))
    return found


def _is_collection_candidate(rd, base):
    if not rd.is_dir():
        return False
    parts = rd.relative_to(base).parts
    if any(s in ("node_modules", ".git", "__pycache__") for s in parts):
        return False
    return any((rd / m).is_file() for m in _ROOT_MARKERS)


def _collection_roots(base, configured, warnings):
    """Every directory carrying a Bruno root marker is a collection
    — arbitrarily nested, multiple per repo."""
    if configured:
        return _configured_collection_roots(base, configured, warnings)
    # scan: walk, prune node_modules/.git
    return [(rel_posix(rd, base), rd)
            for rd in sorted(base.rglob("*"))
            if _is_collection_candidate(rd, base)]


def _bru_request_meta(text):
    """Name/type/tags/script-presence from a .bru file — the meta
    block is what bru displays; blocks like script:* / tests /
    assert mean repository code runs at execution."""
    name = _meta_value(text, "name")
    rtype = _meta_value(text, "type")
    tags = _TAGS_RE.search(text)
    script = bool(_SCRIPT_RE.search(text))
    return (name,
            rtype,
            [t.strip() for t in tags.group(1).split(",")
             if t.strip()] if tags else [],
            script)


def _yaml_request(text):
    """An opencollection YAML request — NOT every YAML file: must
    name a request type/name shape."""
    head = text[:2000]
    if not any(k in head for k in _YAML_REQ_KEYS):
        return None
    name = _meta_value(text, "name")
    rtype = _meta_value(text, "type")
    return (name,
            rtype)


def _effective_settings(ctx, res):
    settings = ctx.fp.settings()
    for key in ("environment", "environment_file",
                "global_environment", "workspace_path", "data_file"):
        value = settings.get(key) or ""
        res.effective[key] = setting(value, "override" if value else "default")
    for key in ("include_tags", "exclude_tags", "tests_only",
                "bail", "iterations", "delay_ms", "developer_mode"):
        value = settings.get(key) or ""
        res.effective[key] = setting(
            value or "—", "override" if value else "default")


def _scan_environment_dir(rd, base, colname, res):
    env_dir = rd / "environments"
    if not env_dir.is_dir():
        return
    for env_file in sorted(env_dir.iterdir()):
        if env_file.suffix.lower() in (".bru", ".yml", ".yaml", ".json"):
            res.items.append(Item(
                kind="asset",
                path=rel_posix(env_file, base), name=env_file.stem,
                parent=colname, node_id="",
                granularity="file", selectable=False,
                tags="environment",
                warnings="environment file — variable values are never surfaced"))


def _bru_file_item(path, rel, in_col, rd, colname, res):
    text = read_text_bounded(path, res.warnings, rel)
    if text is None:
        return
    name, request_type, tags, has_script = _bru_request_meta(text)
    if request_type not in ("http", "graphql", "request"):
        # folder.bru / meta blocks / non-request .bru
        res.items.append(Item(
            kind="asset", path=rel,
            name=name or path.name,
            parent=colname, node_id="",
            granularity="file", selectable=False,
            tags=f"bru-meta:{request_type or '?'}",
            warnings="support/metadata file"))
        return
    res.items.append(Item(
        kind="test", path=rel, name=name or path.stem,
        parent=str(path.parent.relative_to(rd)),
        node_id=in_col, granularity="request",
        selectable=True,
        tags=("in:" + colname +
              (";tags:" + ",".join(tags) if tags else "") +
              (";script" if has_script else "")),
        warnings=("contains script/tests blocks — executes only on "
                  "the isolated target" if has_script else "")))


def _yaml_file_item(path, rel, in_col, rd, colname, res):
    if path.name.startswith("opencollection"):
        return
    text = read_text_bounded(path, res.warnings, rel)
    if text is None:
        return
    yaml_request = _yaml_request(text)
    if yaml_request:
        res.items.append(Item(
            kind="test", path=rel, name=yaml_request[0] or path.stem,
            parent=str(path.parent.relative_to(rd)),
            node_id=in_col, granularity="request",
            selectable=True, tags=f"in:{colname};yaml"))


def _is_dataset_file(path):
    return path.suffix.lower() in (".csv", ".json") and (
        "iteration" in path.name.lower() or
        path.name.lower().endswith(("-data.csv", "-data.json")))


def _scan_collection_file(path, base, rd, colname, exc, res):
    rel = rel_posix(path, base)
    if exc and glob_match(rel, exc):
        return
    in_collection = rel_posix(path, rd)
    if path.name in _ROOT_MARKERS:
        return
    if path.suffix == ".bru":
        _bru_file_item(path, rel, in_collection, rd, colname, res)
    elif path.suffix.lower() in (".yml", ".yaml"):
        _yaml_file_item(path, rel, in_collection, rd, colname, res)
    elif _is_dataset_file(path):
        res.items.append(Item(
            kind="asset", path=rel, name=path.name,
            parent=colname, node_id="",
            granularity="file", selectable=False,
            tags="dataset"))


def _scan_collection_files(rd, base, colname, exc, res):
    for path in iter_files(rd, base, res.warnings):
        _scan_collection_file(path, base, rd, colname, exc, res)


def _scan_collection_folders(rd, base, colname, exc, res):
    # folders: directories carrying request files — recursion is explicit
    # so folders are selectable units with folder node ids.
    for directory in sorted(rd.rglob("*")):
        if not directory.is_dir() or directory.name in (
                "environments", "node_modules"):
            continue
        dir_rel = rel_posix(directory, rd)
        if exc and glob_match(rel_posix(directory, base), exc):
            continue
        has_requests = any(
            child.is_file() and child.suffix == ".bru"
            for child in directory.iterdir())
        if has_requests:
            res.items.append(Item(
                kind="folder", path=rel_posix(directory, base),
                name=directory.name, parent=colname, node_id=dir_rel,
                granularity="folder", selectable=True,
                tags=f"in:{colname}",
                warnings="folder execution requires the explicit recursion option"))


def _scan_bruno_collection(root_rel, rd, base, exc, res):
    marker = next(m for m in _ROOT_MARKERS if (rd / m).is_file())
    colname = root_rel or "."
    res.items.append(Item(
        kind="collection", path=root_rel or ".", name=colname,
        parent="", node_id=root_rel or ".",
        granularity="collection", selectable=True,
        tags=f"marker:{marker}"))
    _scan_environment_dir(rd, base, colname, res)
    _scan_collection_files(rd, base, colname, exc, res)
    _scan_collection_folders(rd, base, colname, exc, res)


def parse(ctx) -> Result:
    res = Result(method="static")
    base = ctx.base
    _effective_settings(ctx, res)
    configured = ctx.fp.test_roots()
    res.effective["collection_roots"] = setting(
        configured or ["<scan>"], "override" if configured else "default")
    exc = ctx.fp.exclude()
    roots = _collection_roots(base, configured, res.warnings)
    if not roots:
        res.warnings.append(
            "no Bruno collection roots (bruno.json / "
            "opencollection.yml) found under the checkout")
        return res
    for root_rel, rd in roots:
        _scan_bruno_collection(root_rel, rd, base, exc, res)
    return res
