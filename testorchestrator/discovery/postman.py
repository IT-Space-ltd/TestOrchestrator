"""Postman adapter — collection/environment/dataset discovery.

Static inspection is authoritative for collection STRUCTURE:
Postman collections are JSON documents, so parsing them executes
nothing (pre-request/test scripts are flagged, never run, and no
API requests are sent — §1: scripts are repository code and only
run on the approved isolated target).

Selection honesty (§2): a collection is file-level executable by
either engine. Newman selects folders by name via ``--folder`` —
a folder item is selectable only when its name is unique inside
its collection (duplicates get a warning and stay candidates).
Requests are never independently executable (no engine selector);
assertions inside scripts are execution outcomes, not tests.
postman-cli reports vary by collection format — capability is
probed, not promised.

Settings keys (fp.settings_json): engine ("newman"|"postman-cli",
default newman), environment_file, globals_file, data_file,
iterations, delay_ms, timeout_ms, insecure (TLS verification is
ON unless insecure=true is explicitly configured), capture_bodies
(redaction control — raw request/response bodies stay out of
artifacts unless opted in).
"""
import json
from .base import (Item, Result, glob_match, iter_files,
                   read_text_bounded, rel_posix, setting)

YAML_NAME_KEY = 'name:'

KIND = "postman"
ENGINES = ("newman", "postman-cli")
_SCHEMA_MARKERS = ("collection", "schema.getpostman.com",
                   "schema.postman.com")


def _collection_doc(text, rel, warnings):
    """Validate Postman collection JSON by content — filename and
    location carry no meaning (§1)."""
    try:
        doc = json.loads(text)
    except ValueError:
        return None                     # not JSON — not a collection
    info = doc.get("info")
    if not isinstance(info, dict) or "item" not in doc:
        return None
    schema = str(info.get("schema") or "")
    if not any(m in schema for m in _SCHEMA_MARKERS):
        warnings.append(
            f"{rel}: JSON with info/item but no recognized Postman "
            "collection schema — skipped")
        return None
    return doc


def _var_names(container, out):
    """Variable NAMES only — values can hold secrets (§1/§4)."""
    for v in container.get("variable") or []:
        if isinstance(v, dict) and v.get("key"):
            out.add(str(v["key"])[:64])
    auth = container.get("auth")
    if isinstance(auth, dict):
        for param in auth.get(auth.get("type", ""), []) or []:
            if isinstance(param, dict) and param.get("key"):
                out.add(str(param["key"])[:64])


_V3_MARKER = "definition.yaml"
_V3_RESERVED = {"resources", "environments", "scripts",
                "globals", "docs"}


def _v3_request_name(text):
    """A v3/opencollection YAML REQUEST file — not every YAML: the
    document must carry a request-ish identity."""
    head = text[:3000]
    if "definition.yaml" in head or \
            not any(k in head for k in
                    ("request:", "type: request", "method:",
                     YAML_NAME_KEY)):
        return None
    for line in head.splitlines():
        ls = line.strip()
        if ls.startswith(YAML_NAME_KEY):
            return ls.split(":", 1)[1].strip().strip("'\"") or None
    return ""


def _v3_collection_name(rd, base, res):
    cname = rd.name
    txt = read_text_bounded(rd / _V3_MARKER, res.warnings,
                            rel_posix(rd / _V3_MARKER, base)) or ""
    for line in txt.splitlines()[:80]:
        if line.strip().startswith(YAML_NAME_KEY):
            return line.split(":", 1)[1].strip().strip("'\"") \
                or cname
    return cname


def _v3_collection_item(rd, base, cname, v3_cli):
    return Item(
        kind="collection", path=rel_posix(rd, base), name=cname,
        parent="", node_id=rel_posix(rd, base) if v3_cli else "",
        granularity="file", selectable=v3_cli,
        tags="format:v3",
        warnings="" if v3_cli else
        "collection v3 (YAML) — Newman is unmaintained and cannot "
        "execute it; select the postman-cli engine")


def _v3_folder_item(p, base, parts, cname, col_path, v3_cli):
    folder_dir = rel_posix(p.parent, base)
    return Item(
        kind="folder" if len(parts) > 1 else "asset",
        path=rel_posix(p, base), name=p.parent.name,
        parent=cname,
        node_id=(folder_dir if (len(parts) > 1
                                and v3_cli) else ""),
        granularity="folder" if len(parts) > 1 else "file",
        selectable=len(parts) > 1 and v3_cli,
        tags=f"in:{col_path}",
        warnings="" if v3_cli else
        "v3 folder — postman-cli only")


def _v3_request_item(p, rd, rel, name, col_path, v3_cli):
    return Item(
        kind="test", path=rel, name=name or p.stem,
        parent=str(p.parent.relative_to(rd)),
        node_id=rel if v3_cli else "",
        granularity="request",
        selectable=v3_cli,
        tags=f"in:{col_path};format:v3",
        warnings="" if v3_cli else
        "v3 request — postman-cli required (newman cannot "
        "execute collection v3)")


def _scan_v3_file(p, rd, base, col_path, cname, v3_cli, res):
    rel = rel_posix(p, base)
    parts = p.relative_to(rd).parts
    if any(part in _V3_RESERVED for part in parts[:-1]):
        return
    if p.name == _V3_MARKER:
        res.items.append(_v3_folder_item(
            p, base, parts, cname, col_path, v3_cli))
        return
    if p.suffix.lower() not in (".yaml", ".yml"):
        return
    text = read_text_bounded(p, res.warnings, rel)
    if text is None:
        return
    name = _v3_request_name(text)
    if name is not None:
        res.items.append(_v3_request_item(
            p, rd, rel, name, col_path, v3_cli))


def _v3_scan(rd, base, rel_root, engine, res):
    """v3 native-git collection: definition.yaml marks the root;
    request YAML files are individually path-selectable for
    postman-cli (the documented v3 selector); folders hold their own
    definition.yaml. Newman CANNOT run v3 — compatibility gate."""
    col_path = rel_root
    cname = _v3_collection_name(rd, base, res)
    v3_cli = engine == "postman-cli"
    res.items.append(_v3_collection_item(
        rd, base, cname, v3_cli))
    for p in iter_files(rd, base, res.warnings):
        _scan_v3_file(p, rd, base, col_path, cname, v3_cli, res)


def _script_events(item, has_scripts):
    for ev in item.get("event") or []:
        if (isinstance(ev, dict)
                and ev.get("listen") in ("prerequest", "test")
                and (ev.get("script") or {}).get("exec")):
            has_scripts.append(ev.get("listen"))


def _walk_items(items, prefix, out_items, req_names, var_names,
                has_scripts):
    """Recurse folder → request tree. Requests contribute names to
    the duplicate-name index; scripts are flagged, not read."""
    for it in items or []:
        if not isinstance(it, dict):
            continue
        name = str(it.get("name") or "(unnamed)")
        if "item" in it:                     # folder
            fpath = f"{prefix}/{name}" if prefix else name
            out_items.append(("folder", name, fpath))
            _walk_items(it.get("item"), fpath, out_items, req_names,
                        var_names, has_scripts)
            continue
        if it.get("request") is not None:    # request
            fpath = f"{prefix}/{name}" if prefix else name
            out_items.append(("request", name, fpath))
            req_names.append(name)
        _script_events(it, has_scripts)
        _var_names(it, var_names)


def _folder_warning(selectable, dup, engine):
    if selectable:
        return ""
    if dup:
        return ("duplicate folder name — --folder is name-based; "
                "select at collection level")
    return f"folder selection not verified for engine {engine!r}"


def _engine_setting(ctx, res):
    settings = ctx.fp.settings()
    engine = settings.get("engine") or "newman"
    if engine not in ENGINES:
        res.warnings.append(
            f"unknown engine {engine!r} — expected one of "
            f"{', '.join(ENGINES)}; falling back to newman")
        engine = "newman"
    res.effective["engine"] = setting(
        engine, "override" if settings.get("engine") else "default")
    return settings, engine


def _scan_v3_roots(rd, base, root, engine, seen_v3, res):
    found = 0
    # depth-first ordering: shallow roots scan before nested
    # definition.yaml dirs so folders never become roots
    for marker in sorted(rd.rglob(_V3_MARKER), key=lambda p: len(p.parts)):
        directory = marker.parent
        if directory in seen_v3 or any(
                ancestor in seen_v3 for ancestor in directory.parents):
            continue
        seen_v3.add(directory)
        found += 1
        _v3_scan(directory, base, rel_posix(directory, base), engine, res)
    if (rd / _V3_MARKER).is_file() and rd not in seen_v3:
        seen_v3.add(rd)
        found += 1
        _v3_scan(rd, base, root if root not in (".", "") else ".",
                 engine, res)
    return found


def _folder_counts(out_items):
    counts = {}
    for kind, _name, path in out_items:
        if kind == "folder":
            leaf = path.split("/")[-1]
            counts[leaf] = counts.get(leaf, 0) + 1
    return counts


def _postman_folder_item(rel, path, cname, counts, engine):
    leaf = path.split("/")[-1]
    duplicate = counts.get(leaf, 0) > 1
    selectable = engine == "newman" and not duplicate
    return Item(
        kind="folder", path=rel, name=path,
        parent=cname,
        node_id=path if selectable else "",
        granularity="folder",
        selectable=selectable,
        tags=f"in:{rel}",
        warnings=_folder_warning(selectable, duplicate, engine))


def _postman_request_item(rel, name, path):
    return Item(
        kind="test", path=rel, name=name,
        parent=path.rsplit("/", 1)[0],
        node_id="", granularity="request",
        selectable=False,
        tags=f"in:{rel}",
        warnings="request — executed via its collection/folder; "
                 "assertions are report outcomes, not tests")


def _collection_items(doc, rel, cname, engine, res):
    out, req_names, var_names, scripts = [], [], set(), []
    _var_names(doc, var_names)
    _walk_items(doc.get("item"), "", out, req_names, var_names, scripts)
    counts = _folder_counts(out)
    for kind, name, path in out:
        if kind == "folder":
            res.items.append(_postman_folder_item(
                rel, path, cname, counts, engine))
        else:
            res.items.append(_postman_request_item(rel, name, path))
    if scripts:
        res.warnings.append(
            f"{rel}: contains {sorted(set(scripts))} scripts "
            "— repository code, runs only on the isolated "
            "target; requests may execute indirectly through "
            "collection workflow logic")
    return var_names


def _process_v2_collection(path, base, rel, engine, res):
    text = read_text_bounded(path, res.warnings, rel)
    if text is None:
        return False
    doc = _collection_doc(text, rel, res.warnings)
    if doc is None:
        return False
    cname = str((doc.get("info") or {}).get("name") or path.stem)
    collection_item = Item(
        kind="collection", path=rel, name=cname,
        parent=str(path.parent.relative_to(base)),
        node_id=rel, granularity="file", selectable=True,
        tags=f"format:v2.1;engine:{engine}")
    res.items.append(collection_item)
    var_names = _collection_items(doc, rel, cname, engine, res)
    # variable names attach to the collection item (never the values)
    if var_names:
        collection_item.tags = (collection_item.tags + ";vars:" +
                                ",".join(sorted(var_names)[:16]))
    return True


def _scan_v2_files(rd, base, patterns, exc, engine, res):
    found = 0
    for path in iter_files(rd, base, res.warnings):
        if path.suffix.lower() != ".json":
            continue
        rel = rel_posix(path, base)
        if exc and glob_match(rel, exc):
            continue
        if not glob_match(rel, patterns):
            continue
        found += int(_process_v2_collection(path, base, rel, engine, res))
    return found


def _json_variable_asset(path, rel, label, res):
    text = read_text_bounded(path, res.warnings, rel)
    if not text:
        return False
    try:
        doc = json.loads(text)
    except ValueError:
        res.warnings.append(f"{label} file {rel!r} is not valid JSON")
        return False
    names = [str(value.get("key")) for value in doc.get("values") or []
             if isinstance(value, dict) and value.get("key")]
    res.items.append(Item(
        kind="asset", path=rel, name=path.name,
        node_id="", granularity="file",
        selectable=False,
        tags=f"{label};vars:{','.join(names[:16])}",
        warnings=f"{label} file — {len(names)} variables (names only, "
                 "values never surfaced)"))
    return True


def _asset_item(base, rel, label, res):
    path = base / rel
    exists = path.is_file()
    if exists and label != "dataset" and _json_variable_asset(
            path, rel, label, res):
        return
    res.items.append(Item(
        kind="asset", path=rel, name=rel.rsplit("/", 1)[-1],
        node_id="", granularity="file", selectable=False,
        tags=label,
        warnings=(f"{label} file" if exists else
                  f"{label} file {rel!r} NOT FOUND — runs "
                  "referencing it will fail")))


def _scan_assets(base, settings, res):
    # Environment / globals / dataset assets — discovered, displayed,
    # never selectable.
    for key, label in (("environment_file", "environment"),
                       ("globals_file", "globals"),
                       ("data_file", "dataset")):
        rel = settings.get(key) or ""
        if rel:
            _asset_item(base, rel, label, res)


def parse(ctx) -> Result:
    res = Result(method="static")
    base = ctx.base
    settings, engine = _engine_setting(ctx, res)
    roots = ctx.fp.test_roots() or ["."]
    patterns = ctx.fp.include() or ["**/*.json"]
    exc = ctx.fp.exclude()
    res.effective["collection_roots"] = setting(
        roots, "override" if ctx.fp.test_roots() else "default")
    res.effective["collection_patterns"] = setting(
        patterns, "override" if ctx.fp.include() else "default")
    for key in ("environment_file", "globals_file", "data_file"):
        value = settings.get(key) or ""
        res.effective[key] = setting(value, "override" if value else "default")

    # Collection discovery: every JSON file under roots is a v2.1
    # candidate; every directory with definition.yaml is a v3 root.
    seen_collections = 0
    seen_v3 = set()
    for root in roots:
        rd = base if root in (".", "") else base / root
        if not rd.is_dir():
            res.warnings.append(f"collection root {root!r} not found")
            continue
        seen_collections += _scan_v3_roots(
            rd, base, root, engine, seen_v3, res)
        seen_collections += _scan_v2_files(
            rd, base, patterns, exc, engine, res)
    _scan_assets(base, settings, res)
    if not seen_collections:
        res.warnings.append(
            "no valid Postman collections under the configured "
            "roots/patterns")
    return res
