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


def dispatch_collection(collection, username: str, run_config_base: dict):
    """Dispatch every member of a product collection through the
    EXISTING execution pipeline (dispatch.create_execution) — no
    parallel dispatcher. Entries are validated project-scoped targets
    already; each member becomes an ordinary execution row linked back
    via executions.collection_id, so result navigation reuses the
    existing execution detail/history pages unchanged.

    Ordering: members are created in entry order and enter the standard
    queue in that order. Strict completion-gated chaining (member N+1
    starting only after N terminates) is NOT implemented in this slice
    — the queue's slot machinery governs actual concurrency, exactly as
    for any set of manually dispatched runs. sequential run_mode is
    therefore an ordering/grouping semantic here, not a concurrency
    guarantee; that limitation is explicit in the changelog.

    Snapshot-at-dispatch: entry membership is read once, up-front —
    concurrent membership edits during dispatch cannot alter the set
    this run creates. Returns the list of created executions; raises
    CollectionError before creating anything if any member target is
    no longer dispatchable, so a collection run is never half-created.
    """
    from . import dispatch as _dispatch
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
        if suite is None and item is None:
            raise CollectionError(
                "a member target no longer exists — repair the "
                "collection before running it")
        if item is not None and not (
                item.kind in ("suite", "collection") or
                (item.framework_project_id and item.selectable)):
            raise CollectionError(
                f"member {item.path!r} is not dispatchable")
        plan.append((entry, suite, item))
    created = []
    for entry, suite, item in plan:
        rc = dict(run_config_base)
        if item is not None:
            rc["suite_path"] = item.path
            rc["collection"] = item.kind == "collection"
        binding = None
        if item is not None and item.binding_id:
            from .execution import GitBinding
            binding = db.session.get(GitBinding, item.binding_id)
        ex = _dispatch.create_execution(
            username, suite=suite, binding=binding,
            source_sha=(binding.last_synced_sha
                        if binding else ""),
            run_config=rc, source_item=item,
            trigger_origin="manual", commit=False)
        ex.collection_id = collection.id
        created.append(ex)
    db.session.commit()
    return created
