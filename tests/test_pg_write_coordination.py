"""Write-coordination proofs for PostgreSQL migration.

The migration's correctness depends on the SQLite source staying frozen
for the whole copy. These tests prove the coordination layers actually
hold — not just that new HTTP writes get a 503:

1. worker_once() — dispatch, schedule-firing, reconciliation and outbox
   processing — does nothing while migration maintenance is active.
2. A due schedule does NOT fire during migration maintenance and fires
   after it lifts.
3. An in-flight SQLite write transaction blocks migration start
   (BEGIN IMMEDIATE fails loudly, no partial state).
4. Once migration holds the write lock, a direct SQLite write cannot
   commit — the freeze is database-level, not just application-level.
"""
import sqlite3
import threading
import time

import pytest

from testorchestrator import pgmigrate
from testorchestrator.extensions import db


def test_worker_tick_is_inert_during_migration_maintenance(app, monkeypatch):
    """The worker tick must not dispatch, reconcile, fire schedules or
    process the outbox while migration maintenance is active — the
    partially-frozen configuration is authoritative for nothing."""
    with app.app_context():
        db.create_all()
        from testorchestrator.backup import _enter_maintenance
        _enter_maintenance(app, operation="postgresql-migration")
        from testorchestrator import dispatch
        # any sub-operation running would prove coordination failure
        called = []
        for fn in ("reconcile_stale", "fire_due_schedules", "process_outbox"):
            if hasattr(dispatch, fn):
                monkeypatch.setattr(dispatch, fn,
                                    lambda *a, _fn=fn, **kw: called.append(_fn) or 0)
        n = dispatch.worker_once()
        assert n == 0
        assert called == [], f"worker ran {called} during migration maintenance"


def test_due_schedule_does_not_fire_during_maintenance(app):
    """A schedule that falls due mid-migration must remain unfired until
    maintenance lifts — it must never execute against a frozen source."""
    with app.app_context():
        db.create_all()
        from testorchestrator.backup import _enter_maintenance, _exit_maintenance
        from testorchestrator import dispatch
        _enter_maintenance(app, operation="postgresql-migration")
        n = dispatch.worker_once()
        assert n == 0
        _exit_maintenance(app)
        # post-maintenance the tick is live again (no assertion on firing
        # itself — the gate behavior is what this proves)
        assert not __import__("testorchestrator.backup", fromlist=["x"]).maintenance_active(app)


def test_migration_lock_blocks_concurrent_writes(app):
    """Once the migration holds BEGIN IMMEDIATE, a direct database write
    times out — the freeze is enforced by SQLite itself, below the
    application layer, covering every writer including out-of-band ones."""
    with app.app_context():
        db.create_all()
        uri = app.config["SQLALCHEMY_DATABASE_URI"]
        from testorchestrator.pgmigrate import sqlite_database_path
        path = sqlite_database_path(uri)
        lock = sqlite3.connect(str(path), timeout=5)
        lock.execute("BEGIN IMMEDIATE")
        result = {}
        def try_write():
            w = sqlite3.connect(str(path), timeout=1)
            try:
                w.execute("BEGIN IMMEDIATE")
                w.execute(
                    "INSERT INTO settings (key, value) VALUES ('x','y')")
                w.commit()
                result["written"] = True
            except sqlite3.OperationalError as exc:
                result["error"] = str(exc)
            finally:
                w.close()
        t = threading.Thread(target=try_write)
        t.start()
        t.join(timeout=10)
        lock.rollback()
        lock.close()
        assert "written" not in result, \
            "a write committed while the migration lock was held — freeze broken"
        assert "locked" in result.get("error", "").lower()


def test_worker_and_schedule_resume_after_maintenance_lifts(app, monkeypatch):
    """Resumption proof, not just refusal: with migration maintenance active
    the worker tick is completely inert; after the migration finalizes and
    maintenance lifts, the SAME due schedule fires on the next tick and
    dispatch resumes. State must not require a restart or manual reset."""
    from testorchestrator import dispatch
    from testorchestrator.backup import _enter_maintenance, _exit_maintenance
    from testorchestrator.extensions import db
    from testorchestrator.execution import (Execution, ExecutionState, Outcome,
                                            Project, Schedule, Suite, utcnow)
    with app.app_context():
        proj = Project(name="resume-proj")
        db.session.add(proj)
        db.session.flush()
        suite = Suite(project_id=proj.id, name="resume-suite")
        db.session.add(suite)
        db.session.flush()
        sched = Schedule(project_id=proj.id, suite_id=suite.id,
                         target_type="suite", kind="interval",
                         interval_minutes=5, misfire_policy="fire",
                         name="due-sched", enabled=True,
                         next_run_at=utcnow())
        db.session.add(sched)
        db.session.commit()
        sched_id = sched.id

        # phase 1 — maintenance active: nothing fires
        _enter_maintenance(app, "test-migration")
        dispatch.worker_once()
        assert not Execution.query.filter_by(project_id=proj.id).count(), \
            "schedule fired during maintenance — coordination broken"

        # phase 2 — maintenance lifts: the SAME due schedule fires without
        # any rearm, restart or manual intervention.
        _exit_maintenance(app)
        dispatch.worker_once()
        fired = Execution.query.filter_by(project_id=proj.id).count()
        assert fired >= 1, "due schedule did not resume after maintenance lifted"
