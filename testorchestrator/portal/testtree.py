"""Test-tab tree view: collection → suite → test cases, read-only.

Pure builder over the discovered inventory — no schema, no writes.
Granularity labels are per-framework (Cypress is file-level only);
stale badges are a render-time set-diff against the current inventory
(warn-only, never dropped); last results come from ONE rollup query
executed by the caller.
"""
import json

from ..repo_paths import canonical_repo_path

# granularity label per framework — Cypress is file-level only.
GRANULARITY = {
    "katalon": "case",
    "cypress": "file",
    "playwright": "test",
    "pytest": "test",
    "pytest-bdd": "scenario",
    "behave": "scenario",
    "robot": "test",
    "gtest": "test",
    "jest": "test",
    "postman": "request",
    "bruno": "request",
}


def granularity_label(framework: str) -> str:
    return GRANULARITY.get((framework or "").lower(), "file")


def product_collection_nodes(collections):
    """U2a: product collections (C1 objects) as first-class tree nodes,
    badged distinctly from repo .tsc items. Members are labels only —
    app-side suites are not repo DiscoveredItems, so there is nothing
    to expand into the inventory tree; the node links to the collection
    detail for membership/order management."""
    out = []
    for c in sorted(collections, key=lambda x: (x.name or "").lower()):
        members = []
        for e in sorted(c.entries, key=lambda x: x.order):
            label = None
            if e.suite is not None:
                label = e.suite.name
            members.append({"label": label or "(unresolved)",
                            "kind": "suite" if e.suite_id else "repo"})
        out.append({"id": c.id, "name": c.name, "product": True,
                    "runmode": c.run_mode, "members": members,
                    "member_count": len(members)})
    return out


def _tree_members(item):
    try:
        return [canonical_repo_path(ref)
                for ref in json.loads(item.members_json or "[]")]
    except (TypeError, ValueError):
        return []


def _framework_case_children(suite, items):
    out = []
    for item in items:
        if item.id == suite.id or item.kind in ("suite", "collection"):
            continue
        if item.binding_id != suite.binding_id:
            continue
        suite_path = canonical_repo_path(suite.path)
        if item.node_id and (
                canonical_repo_path(item.path) == suite_path or
                canonical_repo_path(item.parent) == suite_path):
            out.append(item)
    return out


def _case_children(suite, items, by_path):
    """Resolve member refs, or fall back to framework node-id items
    sharing the suite file path."""
    out, stale = [], 0
    member_paths = set(_tree_members(suite))
    for ref in sorted(member_paths):
        node = by_path.get((suite.binding_id, ref))
        if node is not None:
            out.append(node)
        else:
            stale += 1
    if not member_paths:
        out = _framework_case_children(suite, items)
    return out, stale


def _suite_tree_node(suite, items, by_path, last_results):
    cases, stale_cases = _case_children(suite, items, by_path)
    framework = suite.framework or "katalon"
    return {
        "id": suite.id, "name": suite.name or suite.path,
        "path": suite.path, "framework": framework,
        "granularity": granularity_label(framework),
        "cases": [{"id": c.id, "name": c.name or c.path,
                   "path": c.path,
                   "last": last_results.get(c.id)} for c in cases],
        "case_count": len(cases),
        "stale_count": stale_cases,
        "selectable": bool(suite.selectable),
        "last": last_results.get(suite.id),
        "repo": True,
    }


def _collection_member_suites(coll, by_path):
    member_suites = []
    stale_members = 0
    for ref in _tree_members(coll):
        node = by_path.get((coll.binding_id, ref))
        if node is not None and node.kind == "suite":
            member_suites.append(node)
        else:
            stale_members += 1
    return member_suites, stale_members


def _collection_tree_node(coll, items, by_path, last_results):
    member_suites, stale_members = _collection_member_suites(coll, by_path)
    suite_ids = {node.id for node in member_suites}
    runmode = next((t[8:] for t in (coll.tags or "").split(";")
                    if t.startswith("runmode:")), "")
    suite_nodes = [_suite_tree_node(s, items, by_path, last_results)
                   for s in member_suites]
    suite_stale = sum(s["stale_count"] for s in suite_nodes)
    return {
        "id": coll.id, "name": coll.name or coll.path,
        "path": coll.path, "framework": coll.framework or "katalon",
        "runmode": runmode or "sequential",
        "suites": suite_nodes,
        "suite_count": len(suite_nodes),
        "case_count": sum(s["case_count"] for s in suite_nodes),
        "stale_count": stale_members + suite_stale,
        "last": last_results.get(coll.id),
        "repo": True,
    }, suite_ids, stale_members + suite_stale


def build_tree(items, last_results):
    """items: DiscoveredItem rows for the project (current inventory).
    last_results: {source_item_id: {"outcome": str, "finished_at": str}}
    Returns {"collections": [...], "suites": [...], "stale": int}.
    Every node carries escaped-by-template fields only — no HTML here.
    """
    by_path = {}
    suites, collections = [], []
    for item in items:
        by_path[(item.binding_id, canonical_repo_path(item.path))] = item
        if item.kind == "suite":
            suites.append(item)
        elif item.kind == "collection":
            collections.append(item)

    suite_ids_in_colls = set()
    collection_nodes = []
    total_stale = 0
    for collection in sorted(collections, key=lambda c: c.path):
        node, suite_ids, stale = _collection_tree_node(
            collection, items, by_path, last_results)
        collection_nodes.append(node)
        suite_ids_in_colls.update(suite_ids)
        total_stale += stale
    loose = [_suite_tree_node(s, items, by_path, last_results)
             for s in sorted(suites, key=lambda x: x.path)
             if s.id not in suite_ids_in_colls]
    total_stale += sum(s["stale_count"] for s in loose)
    return {"collections": collection_nodes, "suites": loose,
            "stale": total_stale}


def rollup_last_results(db, execution_model, project_id):
    """ONE rollup query — latest finished execution per source item.
    Returns {source_item_id: {"outcome", "finished_at", "state"}}."""
    rows = (db.session.query(
        execution_model.source_item_id, execution_model.outcome,
        execution_model.state, execution_model.finished_at)
        .filter(execution_model.project_id == project_id,
                execution_model.source_item_id.isnot(None),
                execution_model.finished_at.isnot(None))
        .order_by(execution_model.finished_at.desc()).all())
    out = {}
    for item_id, outcome, state, fin in rows:
        if item_id in out:          # rows are newest-first
            continue
        out[item_id] = {
            "outcome": getattr(outcome, "value", str(outcome or "")),
            "state": getattr(state, "value", str(state or "")),
            "finished_at": fin.isoformat() if fin else "",
        }
    return out
