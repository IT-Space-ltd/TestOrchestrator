"""Collections service layer — failing-test-first for C1."""
import pytest

from testorchestrator.extensions import db
from testorchestrator.execution import Project, Suite


@pytest.fixture(autouse=True)
def _ctx(app):
    with app.app_context():
        yield


def _project():
    p = Project(name="P")
    db.session.add(p)
    db.session.flush()
    return p


def _suite(project):
    s = Suite(project_id=project.id, name="S")
    db.session.add(s)
    db.session.flush()
    return s


class TestCreateCollection:
    def test_sequential_default(self):
        from testorchestrator.collections_svc import create_collection
        c = create_collection(_project().id, "nightly")
        assert c.run_mode == "sequential"
        assert c.content_hash

    def test_parallel_rejected_in_slice1(self):
        from testorchestrator.collections_svc import (CollectionError,
                                                      create_collection)
        project = _project()
        with pytest.raises(CollectionError, match="parallel"):
            create_collection(project.id, "x", run_mode="parallel")

    def test_empty_name_rejected(self):
        from testorchestrator.collections_svc import (CollectionError,
                                                      create_collection)
        project = _project()
        with pytest.raises(CollectionError, match="name"):
            create_collection(project.id, "  ")


class TestAddEntry:
    def test_suite_target_accepted(self):
        from testorchestrator.collections_svc import add_entry, create_collection
        p = _project()
        c = create_collection(p.id, "c")
        e = add_entry(c, suite_id=_suite(p).id)
        assert e.order == 0
        assert e.suite_id

    def test_neither_target_rejected(self):
        from testorchestrator.collections_svc import (CollectionError,
                                                      add_entry,
                                                      create_collection)
        c = create_collection(_project().id, "c")
        with pytest.raises(CollectionError, match="exactly one"):
            add_entry(c)

    def test_both_targets_rejected(self):
        from testorchestrator.collections_svc import (CollectionError,
                                                      add_entry,
                                                      create_collection)
        p = _project()
        c = create_collection(p.id, "c")
        suite = _suite(p)
        with pytest.raises(CollectionError, match="exactly one"):
            add_entry(c, suite_id=suite.id, repo_item_id="x")

    def test_cross_project_suite_rejected(self):
        from testorchestrator.collections_svc import (CollectionError,
                                                      add_entry,
                                                      create_collection)
        p1, p2 = _project(), Project(name="P2")
        db.session.add(p2)
        db.session.flush()
        c = create_collection(p1.id, "c")
        suite = _suite(p2)
        with pytest.raises(CollectionError, match="different project"):
            add_entry(c, suite_id=suite.id)

    def test_unknown_suite_rejected(self):
        from testorchestrator.collections_svc import (CollectionError,
                                                      add_entry,
                                                      create_collection)
        c = create_collection(_project().id, "c")
        with pytest.raises(CollectionError, match="not found"):
            add_entry(c, suite_id="nonexistent")

    def test_content_hash_changes_on_mutation(self):
        from testorchestrator.collections_svc import (add_entry,
                                                      create_collection,
                                                      remove_entry)
        p = _project()
        c = create_collection(p.id, "c")
        h0 = c.content_hash
        e = add_entry(c, suite_id=_suite(p).id)
        h1 = c.content_hash
        assert h1 != h0
        remove_entry(c, e.id)
        assert c.content_hash == h0  # same membership, same hash

    def test_order_auto_increments(self):
        from testorchestrator.collections_svc import add_entry, create_collection
        p = _project()
        c = create_collection(p.id, "c")
        s = _suite(p)
        e1 = add_entry(c, suite_id=s.id)
        e2 = add_entry(c, suite_id=s.id)  # repeated entries allowed
        assert (e1.order, e2.order) == (0, 1)
