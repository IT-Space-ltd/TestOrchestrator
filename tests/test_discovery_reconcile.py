"""Discovery reconciliation (defect #10) — identity preservation,
collection integrity, scoping, removal policy and failure rollback.

The pre-fix behavior blanket-deleted every discovered item of the
binding on each sync: any collection reference aborted the transaction
(silent permanent staleness), and other frameworks' inventory was
wiped with it. These tests pin the required reconciliation semantics.
"""

from testorchestrator.extensions import db
from testorchestrator.execution import (Collection, CollectionEntry,
                                        DiscoveredItem, FrameworkProject,
                                        GitBinding, Project)
from testorchestrator.gitsync import discover_project, sync_framework_project

from test_discovery import COLL, SUITE, CASE, PROF, _base_files, _binding, _fixture


def _collection_with(app, item, order=0):
    c = Collection(project_id=item.project_id, name="coll")
    db.session.add(c)
    db.session.flush()
    e = CollectionEntry(collection_id=c.id, order=order,
                        repo_item_id=item.id)
    db.session.add(e)
    db.session.commit()
    return c, e


def _item(app, binding, name, kind="case"):
    return DiscoveredItem.query.filter_by(
        binding_id=binding.id, name=name, kind=kind).first()


def test_unchanged_items_keep_identity_and_collection_references(app, tmp_path):
    wt = _fixture(tmp_path / "wt", _base_files())
    with app.app_context():
        b = _binding(app, wt)
        discover_project(b)
        case = _item(app, b, "tc1")
        suite = _item(app, b, "S1", kind="suite")
        cid, sid = case.id, suite.id
        coll, entry = _collection_with(app, case)
        # re-discover an UNCHANGED tree
        r = discover_project(b)
        assert not r.get("error")
        case2 = db.session.get(DiscoveredItem, cid)
        assert case2 is not None, "unchanged item lost its row identity"
        assert case2.id == cid
        assert _item(app, b, "S1", kind="suite").id == sid
        # collection membership, ordering and reference intact
        entries = CollectionEntry.query.filter_by(collection_id=coll.id).all()
        assert len(entries) == 1
        assert entries[0].id == entry.id
        assert entries[0].repo_item_id == cid
        assert entries[0].order == 0


def test_added_items_appear_without_duplicates(app, tmp_path):
    files = _base_files()
    wt = _fixture(tmp_path / "wt", files)
    with app.app_context():
        b = _binding(app, wt)
        discover_project(b)
        n0 = DiscoveredItem.query.filter_by(binding_id=b.id).count()
        (wt / "Test Cases" / "API" / "tc9.tc").write_text(CASE)
        b.last_synced_sha = "sha2"
        db.session.commit()
        r = discover_project(b, sha="sha2")
        assert not r.get("error")
        items = DiscoveredItem.query.filter_by(
            binding_id=b.id, name="tc9").all()
        assert len(items) == 1, f"tc9 duplicated or missing: {len(items)}"
        # unchanged rows kept identity — total grew exactly by one
        assert DiscoveredItem.query.filter_by(
            binding_id=b.id).count() == n0 + 1


def test_removed_referenced_item_preserved_but_not_executable(app, tmp_path):
    wt = _fixture(tmp_path / "wt", _base_files())
    with app.app_context():
        b = _binding(app, wt)
        discover_project(b)
        case = _item(app, b, "tc1")
        coll, entry = _collection_with(app, case)
        # remove the source file, re-discover
        (wt / "Test Cases" / "API" / "tc1.tc").unlink()
        b.last_synced_sha = "sha2"
        db.session.commit()
        r = discover_project(b, sha="sha2")
        assert not r.get("error")
        row = db.session.get(DiscoveredItem, case.id)
        assert row is not None, \
            "referenced removed item must be preserved for collection integrity"
        assert row.selectable is False, \
            "removed item must not remain apparently executable"
        assert "removed" in (row.warnings or "").lower()
        # collection entry still points at it — membership preserved
        assert db.session.get(CollectionEntry, entry.id) is not None
        assert db.session.get(CollectionEntry, entry.id).repo_item_id == row.id


def test_removed_unreferenced_item_deleted(app, tmp_path):
    wt = _fixture(tmp_path / "wt", _base_files())
    with app.app_context():
        b = _binding(app, wt)
        discover_project(b)
        deep = DiscoveredItem.query.filter_by(
            binding_id=b.id, name="deep tc Ünicode").first()
        assert deep is not None
        did = deep.id
        (wt / "Test Cases" / "API" / "nested" / "deep tc Ünicode.tc").unlink()
        b.last_synced_sha = "sha2"
        db.session.commit()
        r = discover_project(b, sha="sha2")
        assert not r.get("error")
        assert db.session.get(DiscoveredItem, did) is None, \
            "unreferenced removed item should be deleted"


def test_resurrected_item_becomes_executable_again(app, tmp_path):
    wt = _fixture(tmp_path / "wt", _base_files())
    with app.app_context():
        b = _binding(app, wt)
        discover_project(b)
        case = _item(app, b, "tc1")
        _collection_with(app, case)
        content = (wt / "Test Cases" / "API" / "tc1.tc").read_text()
        (wt / "Test Cases" / "API" / "tc1.tc").unlink()
        b.last_synced_sha = "sha2"   # real flow: sync advances the sha first
        db.session.commit()
        discover_project(b, sha="sha2")
        row = db.session.get(DiscoveredItem, case.id)
        assert row.selectable is False
        # file returns — the SAME row must resurrect, preserving references
        (wt / "Test Cases" / "API" / "tc1.tc").write_text(content)
        b.last_synced_sha = "sha3"
        db.session.commit()
        discover_project(b, sha="sha3")
        row = db.session.get(DiscoveredItem, case.id)
        assert row is not None
        assert row.selectable is True


def test_katalon_discovery_does_not_touch_framework_items(app, tmp_path):
    wt = _fixture(tmp_path / "wt", _base_files())
    with app.app_context():
        b = _binding(app, wt)
        # simulate playwright-framework inventory under the same binding
        fp = FrameworkProject(binding_id=b.id, project_id=b.project_id,
                              name="fp-pw", framework="playwright")
        db.session.add(fp)
        db.session.flush()
        pwitem = DiscoveredItem(
            binding_id=b.id, project_id=b.project_id,
            framework_project_id=fp.id, sha="sha1", kind="case",
            path="playwright/pw.spec.js", name="pw.spec.js",
            framework="playwright")
        db.session.add(pwitem)
        db.session.commit()
        r = discover_project(b)
        assert not r.get("error")
        assert db.session.get(DiscoveredItem, pwitem.id) is not None, \
            "katalon discovery wiped another framework's inventory"


def test_failed_discovery_rolls_back_with_actionable_status(app, tmp_path):
    wt = _fixture(tmp_path / "wt", _base_files())
    with app.app_context():
        b = _binding(app, wt)
        discover_project(b)
        n1 = DiscoveredItem.query.filter_by(binding_id=b.id).count()
        sha_before = b.discovered_sha
        b.worktree_path = str(tmp_path / "gone")
        db.session.commit()
        r = discover_project(b)
        assert r.get("error")
        assert b.discovery_status == "failed"
        assert b.discovery_error, "failure must produce actionable detail"
        # inventory preserved AND rows unchanged in identity
        assert DiscoveredItem.query.filter_by(
            binding_id=b.id).count() == n1
        assert b.discovered_sha == sha_before


def test_framework_project_removal_policy_matches(app, tmp_path):
    """sync_framework_project must apply the same removal policy:
    referenced removed items survive non-selectable; unreferenced go."""
    wt = _fixture(tmp_path / "wt", _base_files())
    with app.app_context():
        b = _binding(app, wt)
        fp = FrameworkProject(binding_id=b.id, project_id=b.project_id,
                              name="fp-k", framework="katalon",
                              project_root="")
        db.session.add(fp)
        db.session.commit()
        r1 = sync_framework_project(fp, b, sha="sha1")
        assert not r1.get("error"), r1.get("error")
        tc = DiscoveredItem.query.filter_by(
            framework_project_id=fp.id, name="tc1").first()
        assert tc is not None
        coll, entry = _collection_with(app, tc)
        (wt / "Test Cases" / "API" / "tc1.tc").unlink()
        r2 = sync_framework_project(fp, b, sha="sha2")
        assert not r2.get("error"), r2.get("error")
        row = db.session.get(DiscoveredItem, tc.id)
        assert row is not None, \
            "framework path must also preserve referenced removed items"
        assert row.selectable is False


def test_removed_legacy_suite_blocked_in_collection_dispatch(app, tmp_path):
    """Enforcement proof (defect #10 completion): a collection member that
    discovery marked removed-from-source (selectable=False) must produce a
    defined, actionable dispatch-time failure — never silent dispatch of
    stale content — even for legacy kind='suite' items, which pre-fix
    bypassed every selectable gate."""
    from testorchestrator import collections_svc
    files = dict(_base_files())
    wt = _fixture(tmp_path / "wt", files)
    with app.app_context():
        b = _binding(app, wt)
        discover_project(b)
        item = DiscoveredItem.query.filter_by(
            binding_id=b.id, kind="suite").first()
        assert item is not None
        assert item.selectable
        coll, _e = _collection_with(app, item)
        iid = item.id
        # remove the suite source file, rediscover through the normal path
        (wt / "Test Suites" / "S1.ts").unlink()
        b.last_synced_sha = "sha2"
        db.session.commit()
        r = discover_project(b, sha="sha2")
        assert not r.get("error")
        item = db.session.get(DiscoveredItem, iid)
        assert item is not None, "removed suite must be retained"
        assert not item.selectable, "removed suite must be unavailable"
        try:
            collections_svc.dispatch_collection(coll, "tester", {})
            assert False, "dispatch with unavailable member must not succeed"
        except collections_svc.CollectionError as exc:
            msg = str(exc).lower()
            assert ("not dispatchable" in msg or "unavailable" in msg
                    or "removed" in msg), msg


def test_available_legacy_suite_passes_collection_validation(app, tmp_path):
    """Positive control: a healthy selectable suite member must NOT be
    blocked by the enforcement — the validation error path stays specific."""
    from testorchestrator import collections_svc
    files = dict(_base_files())
    wt = _fixture(tmp_path / "wt", files)
    with app.app_context():
        b = _binding(app, wt)
        discover_project(b)
        item = DiscoveredItem.query.filter_by(
            binding_id=b.id, kind="suite").first()
        coll, _e = _collection_with(app, item)
        try:
            collections_svc.dispatch_collection(coll, "tester", {})
        except collections_svc.CollectionError as exc:
            assert "not dispatchable" not in str(exc).lower(), \
                f"healthy member must not be blocked: {exc}"
        except Exception:
            pass  # downstream target/runtime validation is out of scope
