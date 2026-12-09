"""Collections service layer (2.8.0 slice C1) — validation and CRUD.

Owner-decided rules enforced here:
- exactly one target per entry (schema CHECK is the backstop; service
  validates first for clean errors)
- no nesting: a collection may not contain another collection (entries
  reference suites or repo items only — collections are not valid
  entry targets by construction)
- mixed-framework suites rejected upstream (A2) — collection members
  are suites/repo items as-is; slice 1 is Katalon-only by validation
- snapshot-at-dispatch reproducibility: content_hash recomputed on
  every mutation so a dispatch snapshot is meaningful
"""
from __future__ import annotations

import hashlib
import json

from .execution import (Collection, CollectionEntry, DiscoveredItem, Suite,
                        db, new_id)


class CollectionError(ValueError):
    """Clean validation failure — safe to show in the UI."""


def _content_hash(entries) -> str:
    payload = json.dumps(
        [(e.order, e.suite_id, e.repo_item_id, e.enabled) for e in entries],
        sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def create_collection(project_id: str, name: str, description: str = "",
                      run_mode: str = "sequential",
                      created_by: str = "") -> Collection:
    if run_mode not in ("sequential", "parallel"):
        raise CollectionError(f"invalid run_mode {run_mode!r}")
    if run_mode == "parallel":
        raise CollectionError(
            "parallel mode is not available in this release slice")
    if not name.strip():
        raise CollectionError("name is required")
    c = Collection(id=new_id(), project_id=project_id, name=name.strip(),
                   description=description, run_mode=run_mode,
                   created_by=created_by)
    db.session.add(c)
    db.session.flush()
    c.content_hash = _content_hash([])
    return c


def _validate_target(project_id: str, suite_id: str | None,
                     repo_item_id: str | None) -> None:
    if bool(suite_id) == bool(repo_item_id):
        raise CollectionError(
            "exactly one of suite_id / repo_item_id is required")
    if suite_id:
        suite = db.session.get(Suite, suite_id)
        if suite is None:
            raise CollectionError("suite not found")
        if suite.project_id != project_id:
            raise CollectionError("suite belongs to a different project")
    if repo_item_id:
        item = db.session.get(DiscoveredItem, repo_item_id)
        if item is None:
            raise CollectionError("repository item not found")
        if item.project_id != project_id:
            raise CollectionError("item belongs to a different project")
        # slice 1: Katalon members only
        if getattr(item, "kind", None) not in ("suite", "collection"):
            raise CollectionError(
                "slice 1 accepts Katalon suites/collections only")


def add_entry(collection: Collection, suite_id: str | None = None,
              repo_item_id: str | None = None,
              order: int | None = None) -> CollectionEntry:
    _validate_target(collection.project_id, suite_id, repo_item_id)
    if order is None:
        order = max([e.order for e in collection.entries], default=-1) + 1
    e = CollectionEntry(id=new_id(), collection_id=collection.id,
                        order=order, suite_id=suite_id,
                        repo_item_id=repo_item_id)
    db.session.add(e)
    db.session.flush()
    db.session.refresh(collection)
    collection.content_hash = _content_hash(collection.entries)
    return e


def remove_entry(collection: Collection, entry_id: str) -> None:
    entry = db.session.get(CollectionEntry, entry_id)
    if entry is None or entry.collection_id != collection.id:
        raise CollectionError("entry not found")
    db.session.delete(entry)
    db.session.flush()
    db.session.refresh(collection)
    collection.content_hash = _content_hash(collection.entries)


def _validate_collection_member(suite, item):
    if suite is None and item is None:
        raise CollectionError(
            "a member target no longer exists — repair the "
            "collection before running it")
    if item is None:
        return
    if not item.selectable:
        detail = (item.warnings or "").strip()
        raise CollectionError(
            f"member {item.path!r} is unavailable — it was "
            "removed from the source repository or is a "
            "discovery candidate; repair the collection before "
            "running it" + (f" ({detail})" if detail else ""))
    if not (item.kind in ("suite", "collection") or
            item.framework_project_id):
        raise CollectionError(
            f"member {item.path!r} is not dispatchable")


def _collection_dispatch_plan(collection):
    from .execution import DiscoveredItem, Suite
    entries = sorted(collection.entries, key=lambda e: e.order)
    if not entries:
        raise CollectionError("collection has no members")
    plan = []
    for entry in entries:
        suite = db.session.get(Suite, entry.suite_id) \
            if entry.suite_id else None
        item = db.session.get(DiscoveredItem, entry.repo_item_id) \
            if entry.repo_item_id else None
        _validate_collection_member(suite, item)
        plan.append((entry, suite, item))
    return plan


def _create_collection_parent(collection, username, base, plan):
    from . import dispatch as _dispatch
    # Parent: targetless aggregator. collection_run marker exempts the
    # exactly-one-target validation inside create_execution; project_id
    # rides the run_config for the aggregator's scoping.
    parent_rc = dict(base)
    parent_rc["collection_run"] = True
    parent_rc["project_id"] = collection.project_id
    parent = _dispatch.create_execution(
        username, role="parent", run_config=parent_rc,
        extra_snapshot={
            "collection_sequential": True,
            "collection_id": collection.id,
            "collection_name": collection.name,
            "member_count": len(plan),
        },
        trigger_origin="manual", commit=False)
    parent.collection_id = collection.id
    return parent


def _member_binding(item):
    if item is not None and item.binding_id:
        from .execution import GitBinding
        return db.session.get(GitBinding, item.binding_id)
    return None


def _create_collection_child(collection, parent, username, base, idx,
                             entry, suite, item):
    from . import dispatch as _dispatch
    rc = dict(base)
    if item is not None:
        rc["suite_path"] = item.path
        rc["collection"] = item.kind == "collection"
    binding = _member_binding(item)
    child_snap = {
        "parent_id": parent.id,
        "collection_id": collection.id,
        "member_order": entry.order,
        "unit": {"index": idx, "key": f"member {idx + 1}"},
    }
    if idx > 0:
        # Held until every lower-index sibling is terminal — see
        # aggregate_parent_runs release logic.
        child_snap["seq_hold"] = True
    ex = _dispatch.create_execution(
        username, suite=suite, binding=binding,
        source_sha=(binding.last_synced_sha if binding else ""),
        run_config=rc, source_item=item,
        role="unit", parent_id=parent.id, unit_index=idx,
        unit_key=f"member {idx + 1}",
        extra_snapshot=child_snap,
        trigger_origin="manual", commit=False)
    ex.collection_id = collection.id
    return ex


def dispatch_collection(collection, username: str, run_config_base: dict):
    """Run a product collection as ONE logical run through the existing
    pipeline — U1 agreed design: fan-out via unit-run machinery,
    ordering via the parent collector tick. NO parallel dispatcher.

    Shape: one durable parent execution (aggregator — owns no process,
    no single target) plus one unit child per member, all created in a
    SINGLE transaction (create_unit_run atomicity pattern: a crash
    mid-creation leaves no parent row at all, so a partially formed
    member set can never aggregate as if complete). Children dispatch
    independently through the normal capacity pipeline; the parent
    aggregates outcomes and propagates cancellation via the existing
    aggregate_parent_runs machinery.

    Sequential semantics (the agreed ordering): only the first member's
    child is dispatchable at creation; every later child carries a
    seq_hold snapshot marker that suppresses its dispatch event and
    hides it from the QUEUED redrive. The parent collector tick clears
    the hold on the next child exactly when all lower-index siblings
    are terminal — sequential ordering is thereby a hard guarantee
    proven by execution timestamps, while actual dispatch, capacity,
    cancellation, recovery and outcome rollup all reuse the standard
    machinery unchanged. Terminal means any terminal state: ordering,
    not fail-stop — member failure surfaces in the parent rollup.

    Snapshot-at-dispatch: membership is read once up-front and frozen
    into the immutable child snapshots — concurrent membership edits
    during creation cannot alter this run. Up-front validation means a
    non-dispatchable member aborts BEFORE the transaction creates
    anything; a failure mid-creation raises out of the single
    transaction, so a partial run can never be committed.

    Returns (parent, children). Raises CollectionError before creating
    anything if any member target is missing or non-dispatchable.
    """
    plan = _collection_dispatch_plan(collection)
    base = dict(run_config_base)
    parent = _create_collection_parent(collection, username, base, plan)
    children = []
    for idx, (entry, suite, item) in enumerate(plan):
        children.append(_create_collection_child(
            collection, parent, username, base, idx, entry, suite, item))
    parent.unit_count = len(children)
    db.session.commit()
    return parent, children
