"""Collections slice 1 — schema and service foundations.

Slice-1 scope per owner decisions: sequential mode, run-now only,
Katalon members only, snapshot-at-dispatch (no version rows),
exactly-one-target CHECK constraint. Service layer (CRUD + validation)
follows in this file as slice 1 proceeds; fan-out uses the existing
unit-run machinery — no dispatcher hot-path changes.
"""
import pytest
from sqlalchemy.exc import IntegrityError

from testorchestrator.execution import Project
from testorchestrator.extensions import db



@pytest.fixture(autouse=True)
def _ctx(app):
    with app.app_context():
        yield


class TestCollectionSchema:
    def test_collection_created_with_defaults(self, app):
        from testorchestrator.execution import Collection
        project = Project(name="P"); db.session.add(project); db.session.flush()
        c = Collection(project_id=project.id, name="nightly-core")
        db.session.add(c)
        db.session.commit()
        assert c.run_mode == "sequential"
        assert c.id

    def test_entry_requires_exactly_one_target(self, app):
        from testorchestrator.execution import Collection, CollectionEntry
        project = Project(name="P"); db.session.add(project); db.session.flush()
        c = Collection(project_id=project.id, name="x")
        db.session.add(c)
        db.session.commit()
        # neither target set -> CHECK violation
        e = CollectionEntry(collection_id=c.id)
        db.session.add(e)
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

    def test_entry_rejects_both_targets(self, app):
        from testorchestrator.execution import (Collection, CollectionEntry,
                                                Suite)
        project = Project(name="P"); db.session.add(project); db.session.flush()
        c = Collection(project_id=project.id, name="x")
        s = Suite(project_id=project.id, name="s")
        db.session.add_all([c, s])
        db.session.commit()
        e = CollectionEntry(collection_id=c.id, suite_id=s.id,
                            repo_item_id="fake-item")
        db.session.add(e)
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

    def test_entry_accepts_suite_target(self, app):
        from testorchestrator.execution import (Collection, CollectionEntry,
                                                Suite)
        project = Project(name="P"); db.session.add(project); db.session.flush()
        c = Collection(project_id=project.id, name="x")
        s = Suite(project_id=project.id, name="s")
        db.session.add_all([c, s])
        db.session.commit()
        e = CollectionEntry(collection_id=c.id, suite_id=s.id, order=0)
        db.session.add(e)
        db.session.commit()
        assert c.entries[0].suite_id == s.id

    def test_cascade_delete(self, app):
        from testorchestrator.execution import (Collection, CollectionEntry,
                                                Suite)
        project = Project(name="P"); db.session.add(project); db.session.flush()
        c = Collection(project_id=project.id, name="x")
        s = Suite(project_id=project.id, name="s")
        db.session.add_all([c, s])
        db.session.commit()
        db.session.add(CollectionEntry(collection_id=c.id, suite_id=s.id))
        db.session.commit()
        db.session.delete(c)
        db.session.commit()
        assert CollectionEntry.query.count() == 0
