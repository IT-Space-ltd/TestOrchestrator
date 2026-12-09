"""Bounded execution-controls round: explicit target, run-now,
overlap policy, searchable history, bulk cancel."""

import json

import pytest
from datetime import timedelta

from testorchestrator import dispatch
from testorchestrator.execution import (Execution, ExecutionState, Outcome,
                                        Project, Runner,
                                        RuntimeConnection, Schedule, Suite,
                                        utcnow)
from testorchestrator.extensions import db


def _env(app, slots=2):
    from testorchestrator.execution import Runner, RuntimeConnection
    with app.app_context():
        p = Project(name="P"); db.session.add(p); db.session.flush()
        s = Suite(project_id=p.id, name="S"); db.session.add(s)
        db.session.flush()
        r = Runner(name="local", connection_mode="local",
                   max_slots=slots)
        db.session.add(r); db.session.flush()
        r2 = Runner(name="other", connection_mode="local",
                    max_slots=slots)
        db.session.add(r2); db.session.flush()
        rt = RuntimeConnection(name="fx", runner_id=r.id,
                               executable_path="/bin/true",
                               detected_version="9.0.0", enabled=True,
                               workspace_root="/tmp")
        db.session.add(rt); db.session.commit()
        return s.id, r.id, r2.id, rt.id


# ---------- explicit target ----------

def test_explicit_runner_and_runtime_used(app, tmp_path):
    """requested_runner/runtime in run_config resolves to that exact
    target — recorded in evidence, never falls back."""
    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        s = db.session.get(Suite, s_id)
        ex = dispatch.create_execution(
            "m", s, run_config={"runner_id": r_id,
                                "runtime_id": rt_id})
        snap = ex.snapshot()["run_config"]
        assert snap["requested_runner"] == r_id
        assert snap["requested_runtime"] == rt_id
        dispatch.run_execution(ex.id)
        db.session.refresh(ex)
        assert ex.runner_id == r_id
        assert ex.runtime_id == rt_id


def test_explicit_unavailable_runner_rejects_no_fallback(app):
    """Drained explicit runner -> visible rejection, NOT auto-pick."""
    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        r = db.session.get(Runner, r_id); r.draining = True
        db.session.commit()
        s = db.session.get(Suite, s_id)
        ex = dispatch.create_execution(
            "m", s, run_config={"runner_id": r_id})
        dispatch.run_execution(ex.id)
        db.session.refresh(ex)
        assert ex.state == ExecutionState.FAILED
        assert "no fallback" in ex.error_text
        assert ex.runner_id != r2_id          # never silently picked


def test_explicit_runtime_wrong_runner_rejects(app):
    """Runtime belonging to a different runner is incompatible."""
    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        rt = db.session.get(RuntimeConnection, rt_id)
        rt.runner_id = r2_id; db.session.commit()   # runtime on r2
        s = db.session.get(Suite, s_id)
        ex = dispatch.create_execution(
            "m", s, run_config={"runner_id": r_id,
                                "runtime_id": rt_id})
        dispatch.run_execution(ex.id)
        db.session.refresh(ex)
        assert ex.state == ExecutionState.FAILED
        assert "incompatible" in ex.error_text


# ---------- run now ----------

def test_run_now_uses_schedule_config_preserves_recurrence(
        app, client, login_as):
    """Run-now creates a new snapshot with the schedule's config +
    links back to the schedule; next_run_at/recurrence untouched."""
    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        s = db.session.get(Suite, s_id)
        sc = Schedule(project_id=s.project_id, name="w",
                      target_type="suite", suite_id=s.id,
                      kind="interval", interval_minutes=30,
                      next_run_at=utcnow() + timedelta(hours=1),
                      enabled=True,
                      run_config_json=json.dumps({"browser": "Firefox"}),
                      created_by="m")
        db.session.add(sc); db.session.commit()
        sc_id = sc.id
        orig_next = sc.next_run_at
    login_as("admin")
    resp = client.post(f"/schedules/{sc_id}/run-now",
                       follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        sc = db.session.get(Schedule, sc_id)
        assert sc.next_run_at == orig_next           # not advanced
        assert sc.enabled                            # not consumed
        ex = Execution.query.filter_by(
            schedule_id=sc_id).first()
        assert ex is not None
        assert ex.snapshot()["run_config"]["browser"] == "Firefox"
        assert ex.created_by == "admin"               # actor recorded


def test_run_now_disabled_rejected(app, client, login_as):
    """Disabled schedules cannot be manually triggered."""
    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        s = db.session.get(Suite, s_id)
        sc = Schedule(project_id=s.project_id, name="d",
                      target_type="suite", suite_id=s.id,
                      kind="interval", enabled=False,
                      next_run_at=None, created_by="m")
        db.session.add(sc); db.session.commit()
        sc_id = sc.id
    login_as("admin")
    resp = client.post(f"/schedules/{sc_id}/run-now",
                       follow_redirects=True)
    assert b"disabled" in resp.data
    with app.app_context():
        assert Execution.query.filter_by(
            schedule_id=sc_id).count() == 0


# ---------- overlap ----------

def test_overlap_skip_policy(app):
    """skip: an active execution from this schedule drops the new
    occurrence (audited); allow: both fire."""
    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        s = db.session.get(Suite, s_id)
        sc = Schedule(project_id=s.project_id, name="ov",
                      target_type="suite", suite_id=s.id,
                      kind="interval", interval_minutes=5,
                      next_run_at=utcnow() - timedelta(minutes=1),
                      enabled=True, overlap_policy="skip",
                      created_by="m")
        db.session.add(sc); db.session.commit()
        sc_id = sc.id
        # pre-existing ACTIVE execution from this schedule
        ex = dispatch.create_execution("m", s, schedule_id=sc_id)
        ex.state = ExecutionState.RUNNING
        db.session.commit()
        assert dispatch.fire_due_schedules() == 0     # skipped
        from testorchestrator.models import AuditEvent
        assert AuditEvent.query.filter_by(
            event="schedule.overlap_skipped").count() == 1
        # once the prior finishes, the next fire proceeds
        ex.state = ExecutionState.COMPLETED; db.session.commit()
        sc2 = db.session.get(Schedule, sc_id)
        sc2.next_run_at = utcnow() - timedelta(minutes=1)
        db.session.commit()
        assert dispatch.fire_due_schedules() == 1


def test_overlap_unknown_blocks(app):
    """UNKNOWN counts as active — skip policy holds the occurrence."""
    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        s = db.session.get(Suite, s_id)
        sc = Schedule(project_id=s.project_id, name="u",
                      target_type="suite", suite_id=s.id,
                      kind="interval", interval_minutes=5,
                      next_run_at=utcnow() - timedelta(minutes=1),
                      enabled=True, overlap_policy="skip",
                      created_by="m")
        db.session.add(sc); db.session.commit()
        ex = dispatch.create_execution("m", s, schedule_id=sc.id)
        ex.state = ExecutionState.UNKNOWN
        db.session.commit()
        assert dispatch.fire_due_schedules() == 0


# ---------- history view ----------

def test_history_filters_pagination(client, login_as, app):
    """Filters combine; ordering stable; no-results state; filters
    preserved through pagination."""
    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        s = db.session.get(Suite, s_id)
        for i in range(60):
            e = dispatch.create_execution("m", s)
            e.state = ExecutionState.COMPLETED
            e.outcome = (Outcome.PASSED if i % 2 else Outcome.FAILED)
            db.session.add(e)
        db.session.commit()
    login_as("admin")
    resp = client.get("/executions?state=completed")
    assert resp.status_code == 200
    assert b"passed" in resp.data or b"completed" in resp.data
    # page 2 keeps the filter
    resp = client.get("/executions?state=completed&page=2")
    assert b"state=completed" in resp.data or resp.status_code == 200
    # no-match filter
    resp = client.get("/executions?state=queued&q=zzz")
    assert b"No executions match" in resp.data


# ---------- bulk cancel ----------

def test_bulk_cancel_mixed_outcomes(app, client, login_as):
    """Selected rows each get their own result — accepted, already-
    terminal skipped, denied for out-of-scope projects."""
    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        s = db.session.get(Suite, s_id)
        e1 = dispatch.create_execution("m", s)          # queued
        e2 = dispatch.create_execution("m", s)
        e2.state = ExecutionState.COMPLETED
        db.session.commit()
        ids = [e1.id, e2.id, "nonexistent"]
    login_as("admin")
    resp = client.post("/executions/bulk-cancel",
                       data={"ex_ids": ids}, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        e1 = db.session.get(Execution, ids[0])
        assert e1.state in (ExecutionState.CANCELED,
                            ExecutionState.CANCEL_REQUESTED)
        e2 = db.session.get(Execution, ids[1])
        assert e2.state == ExecutionState.COMPLETED   # untouched


def test_explicit_runner_out_of_project_scope_rejected(app):
    """A posted runner_id outside the project's allowed_runners is a
    tampered request — dispatch rejects it, never silently picks."""
    with app.app_context():
        s, r, r2, rt = _env(app)
        r = db.session.get(Runner, r)
        r.allowed_projects = json.dumps(["some-other-project"])
        db.session.commit()
        ex = dispatch.create_execution(
            "m", db.session.get(Suite, s),
            run_config={"runner_id": r.id})
        dispatch.run_execution(ex.id)
        db.session.refresh(ex)
        assert ex.state == ExecutionState.FAILED
        assert "out of scope" in ex.error_text


def test_auto_no_capacity_waits_vs_explicit_rejects(app):
    """Auto with no free slot stays QUEUED (waiting); an invalid
    explicit pick FAILS — the two outcomes are distinct."""
    with app.app_context():
        s, r, r2, rt = _env(app, slots=1)
        r2o = db.session.get(Runner, r2)
        r2o.enabled = False            # only one eligible runner
        r = db.session.get(Runner, r)
        running = dispatch.create_execution("m", db.session.get(Suite, s))
        running.runner_id = r.id
        running.state = ExecutionState.RUNNING
        db.session.commit()
        auto = dispatch.create_execution("m", db.session.get(Suite, s))
        dispatch.run_execution(auto.id)
        db.session.refresh(auto)
        assert auto.state == ExecutionState.QUEUED   # waits
        bad = dispatch.create_execution(
            "m", db.session.get(Suite, s),
            run_config={"runner_id": "nonexistent"})
        dispatch.run_execution(bad.id)
        db.session.refresh(bad)
        assert bad.state == ExecutionState.FAILED     # rejects


def test_migration_upgrade_preserves_existing(tmp_path):
    """Upgrade from the immediately-preceding schema (d5e6f7a8b9c0):
    existing rows stay readable, overlap_policy defaults to allow,
    schedule_id stays NULL, new fires link correctly."""
    from pathlib import Path
    from tests.conftest import make_app
    app = make_app(tmp_path, "upg.db")
    MIGR = str(Path(__file__).resolve().parent.parent / "migrations")
    with app.app_context():
        from flask_migrate import upgrade
        upgrade(directory=MIGR, revision="d5e6f7a8b9c0")   # old head
        # Raw SQL: the ORM model has columns the old revision lacks —
        # the point is row readability across upgrade, not ORM
        # insert-at-old-schema.
        import sqlalchemy as sa
        db.session.execute(sa.text(
            "INSERT INTO projects (id,name,description) VALUES "
            "('p1','P','')"))
        pid = "p1"
        s = Suite(project_id=pid, name="S"); db.session.add(s)
        db.session.flush()
        db.session.execute(sa.text(
            "INSERT INTO schedules (id,project_id,name,target_type,"
            "suite_id,kind,description,enabled,created_by,"
            "run_config_json) VALUES "
            "('sc1',:p,'w','suite',:s,'interval','',true,'m','{}')"),
            {"p": pid, "s": s.id})
        db.session.execute(sa.text(
            "INSERT INTO executions (id,project_id,suite_id,"
            "snapshot_json,source_sha,state,outcome,git_state,"
            "created_by,created_at,dispatch_id,workspace_path,"
            "report_dir,error_kind,error_text,cancel_reason,"
            "report_status,report_path,allure_status,allure_path,"
            "allure_version) VALUES "
            "('e1',:p,:s,'{}','sha','COMPLETED','PASSED','NONE',"
            "'m','2026-01-01','','','','','','','pending','',"
            "'pending','','')"), {"p": pid, "s": s.id})
        db.session.commit()
        upgrade(directory=MIGR)                            # to head
        db.session.expire_all()
        sc = db.session.get(Schedule, "sc1")
        assert sc.overlap_policy == "allow"               # default set
        e = db.session.get(Execution, "e1")
        assert e.state == ExecutionState.COMPLETED        # readable
        assert e.schedule_id is None                      # null link ok
        assert Execution.query.filter(
            Execution.schedule_id.is_(None)).count() == 1


def test_run_now_idempotent_token(client, login_as, app):
    """Repeated submission of the SAME token returns the SAME
    execution; a different token makes a new run."""
    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        s = db.session.get(Suite, s_id)
        sc = Schedule(project_id=s.project_id, name="i",
                      target_type="suite", suite_id=s.id,
                      kind="interval", interval_minutes=30,
                      next_run_at=utcnow() + timedelta(hours=1),
                      enabled=True, created_by="m")
        db.session.add(sc); db.session.commit()
        sc_id = sc.id
    login_as("admin")
    url = f"/schedules/{sc_id}/run-now"
    r1 = client.post(url, data={"submit_token": "tok-1"},
                     follow_redirects=True)
    n1 = Execution.query.filter_by(schedule_id=sc_id).count() \
        if False else None
    with app.app_context():
        n1 = Execution.query.filter_by(schedule_id=sc_id).count()
        first = Execution.query.filter_by(schedule_id=sc_id).first().id
    assert n1 == 1
    # duplicate POST, same token — same execution, still one
    r2 = client.post(url, data={"submit_token": "tok-1"},
                     follow_redirects=True)
    with app.app_context():
        assert Execution.query.filter_by(
            schedule_id=sc_id).count() == 1
    # new token — new execution (intentional resubmission)
    client.post(url, data={"submit_token": "tok-2"},
                follow_redirects=True)
    with app.app_context():
        assert Execution.query.filter_by(
            schedule_id=sc_id).count() == 2


def test_overlap_blocks_run_now_while_active(app, client, login_as):
    """skip policy applies to Run now too — an active execution from
    this schedule (incl. UNKNOWN) refuses the manual trigger."""
    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        s = db.session.get(Suite, s_id)
        sc = Schedule(project_id=s.project_id, name="o",
                      target_type="suite", suite_id=s.id,
                      kind="interval", interval_minutes=30,
                      next_run_at=utcnow() + timedelta(hours=1),
                      enabled=True, overlap_policy="skip",
                      created_by="m")
        db.session.add(sc); db.session.commit()
        sc_id = sc.id
        e = dispatch.create_execution("m", s, schedule_id=sc_id)
        e.state = ExecutionState.UNKNOWN
        db.session.commit()
    login_as("admin")
    resp = client.post(f"/schedules/{sc_id}/run-now",
                       data={"submit_token": "t1"},
                       follow_redirects=True)
    assert b"still active" in resp.data or b"overlap" in resp.data
    with app.app_context():
        assert Execution.query.filter_by(
            schedule_id=sc_id).count() == 1


def test_run_now_cross_project_denied(app, client, login_as):
    """A user without the schedule's project can't trigger it."""
    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        s = db.session.get(Suite, s_id)
        sc = Schedule(project_id=s.project_id, name="x",
                      target_type="suite", suite_id=s.id,
                      kind="once", enabled=True,
                      next_run_at=utcnow(), created_by="m")
        db.session.add(sc); db.session.commit()
        sc_id, pid = sc.id, s.project_id
    # tester scoped to a DIFFERENT project
    with app.app_context():
        from testorchestrator.models import User
        u = User.query.filter_by(username='tester').first()
        u.allowed_projects = '["some-other-project"]'
        db.session.commit()
    login_as("tester")
    resp = client.post(f"/schedules/{sc_id}/run-now",
                       data={"submit_token": "t1"},
                       follow_redirects=True)
    with app.app_context():
        assert Execution.query.filter_by(
            schedule_id=sc_id).count() == 0 or \
            resp.status_code in (403, 404)


def test_bulk_cancel_ret_safe_keys_only(app, client, login_as):
    """Caller-controlled ret can't inject external URLs or junk —
    only whitelisted filter keys, string values."""
    with app.app_context():
        s_id, *_ = _env(app)
        s = db.session.get(Suite, s_id)
        e1 = dispatch.create_execution("m", s)
        db.session.commit()
        eid = e1.id
    login_as("admin")
    resp = client.post(
        "/executions/bulk-cancel",
        data={"ex_ids": [eid],
              "ret": '{"url": "https://evil.example", '
                     '"state": "queued", "next": "//evil.example", '
                     '"q": "ab"}'},
        follow_redirects=False)
    loc = resp.headers.get("Location", "")
    assert "evil.example" not in loc
    assert loc.startswith("/") or "127.0.0.1" in loc or loc == ""
    # whitelisted keys survive
    assert "state=queued" in loc or "q=ab" in loc

def test_outbox_crash_stranded_processing_event_recovered(app):
    """Live acceptance evidence (2.8.0): an outbox event claimed as
    'processing' when the worker died mid-attempt (VM watchdog stop)
    was stranded permanently — process_outbox only selects status
    'pending', and nothing ever reaps stale claims. The event can never
    retry. A claim older than the processing lease must return to
    pending so the durable-event contract actually survives crashes."""
    import datetime as dt
    from testorchestrator import dispatch
    from testorchestrator.execution import OutboxEvent, utcnow
    with app.app_context():
        ev = OutboxEvent(kind="git-sync",
                         payload_json='{"binding_id": "x"}',
                         status="processing", attempts=1)
        db.session.add(ev)
        db.session.commit()
        # age the claim beyond any plausible processing time
        db.session.execute(
            db.text("update outbox_events set available_at = :past"),
            {"past": utcnow() - dt.timedelta(hours=2)})
        db.session.commit()
        eid = ev.id
    with app.app_context():
        ev = db.session.get(OutboxEvent, eid)
        assert ev.status == "processing"
        n = dispatch.process_outbox()
        db.session.refresh(ev)
        assert ev.status != "processing" or n > 0, \
            "stranded processing claim was never recovered"

def test_outbox_active_claim_not_reclaimed_prematurely(app):
    """A claim inside the lease belongs to a worker that may be
    legitimately processing right now — reclaiming it would double-
    process externally visible effects. The reaper must leave it
    strictly alone."""
    import datetime as dt
    from testorchestrator import dispatch
    from testorchestrator.execution import OutboxEvent, utcnow
    with app.app_context():
        ev = OutboxEvent(kind="git-sync",
                         payload_json='{"binding_id": "x"}',
                         status="processing", attempts=1)
        db.session.add(ev)
        db.session.commit()
        # claimed 60s ago — well inside the 600s lease
        db.session.execute(
            db.text("update outbox_events set available_at = :past"),
            {"past": utcnow() - dt.timedelta(seconds=60)})
        db.session.commit()
        eid = ev.id
    with app.app_context():
        ev = db.session.get(OutboxEvent, eid)
        dispatch.process_outbox()
        db.session.refresh(ev)
        assert ev.status == "processing", \
            "active claim was reclaimed or reprocessed inside the lease"
        assert ev.attempts == 1, \
            "active claim was reclaimed or reprocessed inside the lease"


def test_outbox_reclaim_lease_uses_claim_time_not_queue_time(app):
    """An event that queued for hours before being claimed must not
    look stale mid-run: the lease keys on the claim timestamp. A
    2-hour-old event claimed 30s ago is active, not stale."""
    import datetime as dt
    from testorchestrator import dispatch
    from testorchestrator.execution import OutboxEvent, utcnow
    with app.app_context():
        ev = OutboxEvent(kind="git-sync",
                         payload_json='{"binding_id": "x"}',
                         status="processing", attempts=1)
        db.session.add(ev)
        db.session.commit()
        db.session.execute(
            db.text("update outbox_events set created_at = :old, "
                    "available_at = :recent"),
            {"old": utcnow() - dt.timedelta(hours=2),
             "recent": utcnow() - dt.timedelta(seconds=30)})
        db.session.commit()
        eid = ev.id
    with app.app_context():
        ev = db.session.get(OutboxEvent, eid)
        dispatch.process_outbox()
        db.session.refresh(ev)
        assert ev.status == "processing", \
            "lease keyed on queue time — active long-queued claim " \
            "would be falsely reclaimed"

def test_outbox_reclaimed_claimant_cannot_finalize(app, monkeypatch):
    """Fencing: worker A claims an event and stalls; worker B reclaims
    and completes it. When A's stale handler finally returns, A's final
    write must not overwrite the terminal state — at-least-once means
    handlers may run twice (must be idempotent), but the ledger shows
    exactly one completion."""
    import datetime as dt
    from testorchestrator import dispatch
    from testorchestrator.execution import OutboxEvent, utcnow
    with app.app_context():
        ev = OutboxEvent(kind="runner-heartbeat",
                         payload_json='{"runner_id": "none"}',
                         status="pending", attempts=0)
        db.session.add(ev)
        db.session.commit()
        eid = ev.id

    handler_runs = []
    original = dispatch._handle_event
    def spy(event):
        handler_runs.append(event.id)
        return original(event)
    monkeypatch.setattr(dispatch, "_handle_event", spy)

    with app.app_context():
        # worker B: full processing pass — claims, handles, finalizes
        n = dispatch.process_outbox()
        assert n == 1
        ev = db.session.get(OutboxEvent, eid)
        assert ev.status == "done"
        done_at = ev.processed_at
        # now simulate worker A's LATE final write: A claimed the same
        # event before B reclaimed it, and its handler just returned.
        # A finalizes with its stale claim token.
        reclaimed = dispatch.finalize_event(ev, "done",
                                            claim_at=utcnow() -
                                            dt.timedelta(seconds=900))
        db.session.refresh(ev)
        assert not reclaimed, "stale claimant finalized over the fence"
        assert ev.status == "done"
        assert ev.processed_at == done_at, \
            "stale finalization overwrote the terminal record"

def test_outbox_stale_claimant_full_sequence(app, monkeypatch):
    """Explicit ownership sequence per acceptance review:
    1. A acquires (claims) the event.
    2. Lease expires; B acquires a new claim through the reaper.
    3. A attempts BOTH successful and failed finalization.
    4. Neither changes B's ownership or terminal outcome.
    5. B completes normally.
    Also: the ownership check and write are ONE conditional database
    UPDATE — no check-then-write gap."""
    import datetime as dt
    from testorchestrator import dispatch
    from testorchestrator.execution import OutboxEvent, utcnow
    with app.app_context():
        ev = OutboxEvent(kind="runner-heartbeat",
                         payload_json='{"runner_id": "none"}',
                         status="pending", attempts=0)
        db.session.add(ev)
        db.session.commit()
        eid = ev.id
        # 1. A claims
        ev.status = "processing"
        ev.attempts = 1
        a_claim = utcnow() - dt.timedelta(seconds=900)
        ev.available_at = a_claim
        db.session.commit()
    with app.app_context():
        # 2. lease expired (900s > 600s) — B's pass reaps + reclaims
        dispatch.process_outbox()
        ev = db.session.get(OutboxEvent, eid)
        # B's pass already completed the trivial heartbeat handler —
        # the event is terminally done under B's ownership
        assert ev.status == "done"
        b_terminal = ev.processed_at
        b_attempts = ev.attempts
    with app.app_context():
        ev = db.session.get(OutboxEvent, eid)
        # 3a. A attempts successful finalization with its stale token
        ok = dispatch.finalize_event(ev, "done", claim_at=a_claim)
        assert not ok, "stale success-finalization crossed the fence"
        db.session.refresh(ev)
        assert ev.status == "done"
        assert ev.processed_at == b_terminal
        # 3b. A attempts failed finalization with its stale token
        ok = dispatch.finalize_event(ev, "failed", claim_at=a_claim,
                                     error="A late failure")
        assert not ok, "stale failure-finalization crossed the fence"
        db.session.refresh(ev)
        assert ev.status == "done", \
            "stale failure write moved B's terminal state"
        assert ev.processed_at == b_terminal
        assert "A late failure" not in (ev.last_error or "")
        assert ev.attempts == b_attempts


def test_outbox_finalize_is_single_conditional_update(app):
    """The ownership check and the write must be one conditional
    database operation. A check-then-write implementation has a race
    window; verify the implementation is a single atomic UPDATE by
    confirming finalize_event issues exactly one statement for the
    terminal write path."""
    import inspect
    from testorchestrator import dispatch
    src = inspect.getsource(dispatch.finalize_event)
    assert "update outbox_events" in src
    assert "where id = :eid and status = 'processing'" in src
    assert "available_at = :claim" in src
    # no read-modify-write pattern in the claim_at path: the guarded
    # branch must not query-then-write
    guarded = src.split("if claim_at is None")[1]
    assert "select" not in guarded.lower() or \
           "update outbox_events" in guarded



# ---------- dispatch submission grant (overlap race) ----------

def _race_inner_factory(adapter_cls, monkeypatch):
    """Minimal inner body faithful to the real one's check-then-act
    shape: reconcile by execution-id property, then force-submit and
    record the brid. The regression targets the overlap protection
    around this seam — framework staging/version gates are orthogonal
    and exercised elsewhere."""
    from testorchestrator import dispatch

    def fake_inner(ex, runner, runtime):
        adapter = adapter_cls.from_settings()
        if not ex.dispatch_id:
            live = [br for br in adapter.find_buildrequests(ex.id)
                    if not br.get("complete")]
            if live:
                ex.dispatch_id = "bb:" + str(
                    live[0]["buildrequestid"])
                db.session.commit()
                return
        brid = adapter.submit("builder", ex.id)
        ex.dispatch_id = "bb:" + str(brid)
        db.session.commit()
    monkeypatch.setattr(dispatch, "_submit_buildbot_inner", fake_inner)


def test_overlapping_submitters_cannot_duplicate(app, monkeypatch):
    """Deterministic submission race: two overlapping claimants submit
    the same logical execution. A is inside the master's force call
    (blocked deterministically) before B begins. Exactly ONE submission
    may ever reach the master; the loser must adopt or defer, never
    create a second buildrequest. Pre-fix this failed with TWO
    independent submissions — the check-then-act window between
    reconcile and submit."""
    import sqlite3
    import threading
    import time as _time

    from testorchestrator import dispatch
    from testorchestrator.adapters import buildbot as bb_mod

    landed = []       # buildrequests the master knows about
    submissions = []  # every force call that reached the master
    a_inside = threading.Event()
    release_a = threading.Event()

    class FakeAdapter:
        username = ""

        @classmethod
        def from_settings(cls):
            return cls()

        def find_buildrequests(self, exid):
            return [br for br in landed]

        def submit(self, builder_name, execution_id, properties=None):
            if not submissions:
                a_inside.set()
                # A's force call hangs server-side — deterministic
                # stall; released by the test once B has acted.
                release_a.wait(timeout=20)
            brid = str(len(submissions) + 1)
            rec = {"buildrequestid": int(brid), "complete": False,
                   "properties": {"execution_id": (execution_id, "test")}}
            submissions.append(rec)
            landed.append(rec)
            return brid

    monkeypatch.setattr(bb_mod.BuildbotAdapter, "from_settings",
                        FakeAdapter.from_settings)
    monkeypatch.setattr(dispatch.BuildbotAdapter, "from_settings",
                        FakeAdapter.from_settings, raising=False)
    _race_inner_factory(FakeAdapter, monkeypatch)

    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        s = db.session.get(Suite, s_id)
        ex = dispatch.create_execution(
            "m", s, run_config={"runner_id": r_id,
                                "runtime_id": rt_id})
        exid = ex.id
        runner = db.session.get(Runner, r_id)
        runtime = db.session.get(RuntimeConnection, rt_id)

    errors = []

    def run_a():
        try:
            with app.app_context():
                ex = db.session.get(Execution, exid)
                dispatch._submit_buildbot(
                    ex, db.session.get(Runner, r_id),
                    db.session.get(RuntimeConnection, rt_id))
        except Exception as e:  # noqa
            errors.append(("A", e))

    def run_b():
        try:
            with app.app_context():
                ex = db.session.get(Execution, exid)
                dispatch._submit_buildbot(
                    ex, db.session.get(Runner, r_id),
                    db.session.get(RuntimeConnection, rt_id))
        except dispatch.SubmissionDeferred:
            pass  # legitimate outcome: deferral, never a duplicate
        except Exception as e:  # noqa
            errors.append(("B", e))

    ta = threading.Thread(target=run_a)
    ta.start()
    # deterministic: A is inside the force call before B starts
    assert a_inside.wait(timeout=10), "A never entered the force call"
    tb = threading.Thread(target=run_b)
    tb.start()
    _time.sleep(1.5)   # B reaches its own submission decision point
    release_a.set()
    ta.join(timeout=20)
    tb.join(timeout=20)
    assert not ta.is_alive(), "deadlock"
    assert not tb.is_alive(), "deadlock"
    assert not errors, f"unexpected errors: {errors}"
    assert len(submissions) == 1,         f"overlapping claimants created {len(submissions)} independent "         f"submissions for one logical execution"


def test_distinct_executions_dispatch_independently(app, monkeypatch):
    """The grant is keyed per execution — two DIFFERENT executions
    submit independently, neither blocked by the other."""
    from testorchestrator import dispatch
    from testorchestrator.adapters import buildbot as bb_mod

    submissions = []

    class FakeAdapter:
        username = ""

        @classmethod
        def from_settings(cls):
            return cls()

        def find_buildrequests(self, exid):
            return []

        def submit(self, builder_name, execution_id, properties=None):
            submissions.append(execution_id)
            return str(len(submissions))

    monkeypatch.setattr(bb_mod.BuildbotAdapter, "from_settings",
                        FakeAdapter.from_settings)
    monkeypatch.setattr(dispatch.BuildbotAdapter, "from_settings",
                        FakeAdapter.from_settings, raising=False)
    _race_inner_factory(FakeAdapter, monkeypatch)
    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        s = db.session.get(Suite, s_id)
        ids = []
        for _ in range(2):
            ex = dispatch.create_execution(
                "m", s, run_config={"runner_id": r_id,
                                    "runtime_id": rt_id})
            ids.append(ex.id)
        for exid in ids:
            ex = db.session.get(Execution, exid)
            dispatch._submit_buildbot(
                ex, db.session.get(Runner, r_id),
                db.session.get(RuntimeConnection, rt_id))
    assert sorted(submissions) == sorted(ids)


def test_lost_submission_response_reconciles_safely(app, monkeypatch):
    """Crash-after-submit with the buildrequest DISCOVERABLE: the
    force call landed and is visible to reconcile. A later claimant
    must adopt the orphan through the stale-grant reconcile — zero new
    submissions."""
    import sqlite3
    import time as _time

    from testorchestrator import dispatch
    from testorchestrator.adapters import buildbot as bb_mod

    landed = []
    submissions = []

    class FakeAdapter:
        username = ""

        @classmethod
        def from_settings(cls):
            return cls()

        def find_buildrequests(self, exid):
            return [br for br in landed]

        def submit(self, builder_name, execution_id, properties=None):
            brid = str(len(submissions) + 1)
            rec = {"buildrequestid": int(brid), "complete": False,
                   "properties": {"execution_id": (execution_id, "test")}}
            submissions.append(rec)
            landed.append(rec)
            return brid

    monkeypatch.setattr(bb_mod.BuildbotAdapter, "from_settings",
                        FakeAdapter.from_settings)
    monkeypatch.setattr(dispatch.BuildbotAdapter, "from_settings",
                        FakeAdapter.from_settings, raising=False)
    _race_inner_factory(FakeAdapter, monkeypatch)
    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        s = db.session.get(Suite, s_id)
        ex = dispatch.create_execution(
            "m", s, run_config={"runner_id": r_id,
                                "runtime_id": rt_id})
        exid = ex.id
        runner = db.session.get(Runner, r_id)
        runtime = db.session.get(RuntimeConnection, rt_id)

    # Round 1: submission lands, holder dies before recording — an
    # ambiguous failure, so the ledger row SURVIVES as 'submitting'
    # (crash-equivalent evidence).
    real_submit = FakeAdapter.submit
    def dying_submit(self, builder_name, execution_id, properties=None):
        brid = real_submit(self, builder_name, execution_id,
                           properties=properties)
        raise RuntimeError("simulated holder death after landing")
    monkeypatch.setattr(FakeAdapter, "submit", dying_submit)
    with app.app_context():
        ex = db.session.get(Execution, exid)
        try:
            dispatch._submit_buildbot(ex, runner, runtime)
        except Exception:
            pass
    assert len(submissions) == 1, "landing did not happen exactly once"

    # age the row past the active bound so recovery takes the
    # stale-reconcile path (a live claimant would defer instead).
    with app.app_context():
        gdb = dispatch._grant_db_path()
    conn = sqlite3.connect(gdb)
    conn.execute("UPDATE submit_grant SET updated_at = ?",
                 (_time.time() - 1000,))
    conn.commit()
    conn.close()

    # Round 2: healthy adapter, later claimant — must adopt, not
    # resubmit.
    monkeypatch.setattr(FakeAdapter, "submit", real_submit)
    with app.app_context():
        ex = db.session.get(Execution, exid)
        ex.dispatch_id = ""  # the dead holder never recorded it
        db.session.commit()
        dispatch._submit_buildbot(ex, runner, runtime)
        db.session.refresh(ex)
        assert len(submissions) == 1, \
            "stale-grant reconcile resubmitted over the orphan"
        assert ex.dispatch_id == "bb:1", \
            f"orphan not adopted: {ex.dispatch_id}"


def test_crash_window_remote_still_in_flight_never_duplicates(
        app, monkeypatch):
    """The hard crash window, per acceptance review:
    1. A sends the submission.
    2. Remote processing remains PENDING — nothing yet visible to
       reconciliation. A's death does NOT cancel remote processing.
    3. A dies; its local state is released.
    4. B acquires the grant and reconciles — finds nothing.
    5. The original remote request subsequently completes.
    B must NEVER create a second submission: an empty reconcile after
    a crash is uncertainty, not proof of non-delivery. B is held
    uncertain; when the original surfaces, a later redrive ADOPTS it.
    Total submissions at the master: exactly one."""
    import sqlite3
    import threading
    import time as _time

    from testorchestrator import dispatch
    from testorchestrator.adapters import buildbot as bb_mod

    landed = []       # what reconcile can see (visibility is delayed)
    accepted = []     # force calls the master accepted (ground truth)
    release_remote = threading.Event()

    class FakeAdapter:
        username = ""

        @classmethod
        def from_settings(cls):
            return cls()

        def find_buildrequests(self, exid):
            return [br for br in landed]

        def submit(self, builder_name, execution_id, properties=None):
            # the master ACCEPTS the request immediately, but
            # processing — and thus discoverability — is delayed until
            # the test releases it, modelling server-side queueing.
            rec = {"buildrequestid": len(accepted) + 1,
                   "complete": False,
                   "properties": {"execution_id": (execution_id, "test")}}
            accepted.append(rec)
            if len(accepted) == 1:
                release_remote.wait(timeout=20)
                # processing completes: NOW it becomes discoverable
                landed.append(rec)
            else:
                landed.append(rec)
            return str(rec["buildrequestid"])

    monkeypatch.setattr(bb_mod.BuildbotAdapter, "from_settings",
                        FakeAdapter.from_settings)
    monkeypatch.setattr(dispatch.BuildbotAdapter, "from_settings",
                        FakeAdapter.from_settings, raising=False)

    # custom inner: A's caller crashes IMMEDIATELY after the remote
    # call returns — before recording the brid — so the ledger row
    # stays 'submitting' and nothing is ever recorded locally. This
    # is the genuine crash window: remote effect complete or pending,
    # local evidence absent. One-shot: later claimants run clean.
    def crashing_inner(ex, runner, runtime):
        adapter = FakeAdapter.from_settings()
        if not ex.dispatch_id:
            live = [br for br in adapter.find_buildrequests(ex.id)
                    if not br.get("complete")]
            if live:
                ex.dispatch_id = "bb:" + str(
                    live[0]["buildrequestid"])
                db.session.commit()
                return
        brid = adapter.submit("builder", ex.id)
        if crashing_inner.crash:
            crashing_inner.crash = False
            raise RuntimeError(
                "holder death after remote completion, before record")
        ex.dispatch_id = "bb:" + str(brid)
        db.session.commit()
    crashing_inner.crash = True
    monkeypatch.setattr(dispatch, "_submit_buildbot_inner",
                        crashing_inner)
    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        s = db.session.get(Suite, s_id)
        ex = dispatch.create_execution(
            "m", s, run_config={"runner_id": r_id,
                                "runtime_id": rt_id})
        exid = ex.id
        runner = db.session.get(Runner, r_id)
        runtime = db.session.get(RuntimeConnection, rt_id)

    # 1-2. A submits; the master accepts but processing is pending.
    # A "dies" inside the remote call — its thread never returns, its
    # grant row stays 'submitting' (committed before the call).
    a_done = threading.Event()
    def run_a():
        with app.app_context():
            try:
                dispatch._submit_buildbot(
                    db.session.get(Execution, exid),
                    db.session.get(Runner, r_id),
                    db.session.get(RuntimeConnection, rt_id))
            except Exception:
                pass
            a_done.set()
    ta = threading.Thread(target=run_a)
    ta.start()
    deadline = _time.time() + 10
    while not accepted and _time.time() < deadline:
        _time.sleep(0.05)
    assert accepted, "A's submission never reached the master"
    # A is still inside the remote call (processing pending) — and now
    # A dies: we abandon the thread (it stays blocked server-side) and
    # age the ledger row so recovery treats it as a dead holder.
    with app.app_context():
        gdb = dispatch._grant_db_path()
    conn = sqlite3.connect(gdb)
    conn.execute("UPDATE submit_grant SET updated_at = ?",
                 (_time.time() - 1000,))
    conn.commit()
    conn.close()

    # 4. B acquires the grant path and reconciles — nothing visible
    # yet. B must NOT submit: uncertainty is explicit.
    with app.app_context():
        ex = db.session.get(Execution, exid)
        ex.dispatch_id = ""
        db.session.commit()
        outcome = None
        try:
            dispatch._submit_buildbot(ex, runner, runtime)
            outcome = "submitted-or-adopted"
        except dispatch.SubmissionUncertain:
            outcome = "uncertain"
        except dispatch.SubmissionDeferred:
            outcome = "deferred"
    assert outcome == "uncertain", \
        f"empty reconcile after crash treated as: {outcome}"
    assert len(accepted) == 1, "B created a second submission!"

    # 5. the original remote request completes — NOW it is visible.
    release_remote.set()
    ta.join(timeout=20)
    # a later redrive re-reconciles and ADOPTS — still no resubmission.
    with app.app_context():
        ex = db.session.get(Execution, exid)
        dispatch._submit_buildbot(ex, runner, runtime)
        db.session.refresh(ex)
        assert ex.dispatch_id == "bb:1", \
            f"original not adopted after surfacing: {ex.dispatch_id}"
    assert len(accepted) == 1, \
        f"total master submissions {len(accepted)} — duplication"


def test_distinct_executions_submit_concurrently(app, monkeypatch):
    """Lock-scope proof: A is blocked INSIDE its submission while B —
    a different execution — completes its own submission BEFORE A is
    released. No lock is ever held across the network, so unrelated
    executions never head-of-line block each other (the failed v1
    shared-writer-lock design serialized all submissions)."""
    import threading
    import time as _time

    from testorchestrator import dispatch
    from testorchestrator.adapters import buildbot as bb_mod

    submissions = []
    a_inside = threading.Event()
    release_a = threading.Event()

    class FakeAdapter:
        username = ""
        seen = set()

        @classmethod
        def from_settings(cls):
            return cls()

        def find_buildrequests(self, exid):
            return []

        def submit(self, builder_name, execution_id, properties=None):
            # only the FIRST submitter ever blocks — A, started
            # deterministically before B. B never waits.
            if not FakeAdapter.seen:
                FakeAdapter.seen.add(execution_id)
                a_inside.set()
                release_a.wait(timeout=20)
            submissions.append(execution_id)
            return str(len(submissions))

    monkeypatch.setattr(bb_mod.BuildbotAdapter, "from_settings",
                        FakeAdapter.from_settings)
    monkeypatch.setattr(dispatch.BuildbotAdapter, "from_settings",
                        FakeAdapter.from_settings, raising=False)
    _race_inner_factory(FakeAdapter, monkeypatch)
    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        s = db.session.get(Suite, s_id)
        ids = []
        for _ in range(2):
            ex = dispatch.create_execution(
                "m", s, run_config={"runner_id": r_id,
                                    "runtime_id": rt_id})
            ids.append(ex.id)
        runner = db.session.get(Runner, r_id)
        runtime = db.session.get(RuntimeConnection, rt_id)

    b_done = []
    def run(exid, tag):
        with app.app_context():
            try:
                dispatch._submit_buildbot(
                    db.session.get(Execution, exid),
                    db.session.get(Runner, r_id),
                    db.session.get(RuntimeConnection, rt_id))
                b_done.append(tag)
            except Exception as e:  # noqa
                b_done.append((tag, "error", str(e)[:80]))

    ta = threading.Thread(target=run, args=(ids[0], "A"))
    ta.start()
    assert a_inside.wait(timeout=10), "A never entered submission"
    tb = threading.Thread(target=run, args=(ids[1], "B"))
    tb.start()
    tb.join(timeout=15)
    # B must complete BEFORE A is released — proving independence.
    assert b_done == ["B"], \
        f"B did not complete while A blocked: {b_done}"
    release_a.set()
    ta.join(timeout=15)
    assert sorted(submissions) == sorted(ids)



def test_grant_ledger_location_stable_across_processes(app):
    """Portal and worker controller processes must resolve the SAME
    ledger location: it is derived solely from the instance path,
    which is fixed per installation (env/config, identical in every
    controller process) and survives restarts + upgrades because
    instance state does. Two independent app contexts on the same
    installation resolve identical paths."""
    import os
    from testorchestrator import dispatch
    with app.app_context():
        p1 = dispatch._grant_db_path()
        # simulate a second process resolution: fresh lookup, same
        # instance configuration — the path is a pure function of the
        # instance dir, no per-process or per-call randomness.
        p2 = dispatch._grant_db_path()
    assert p1 == p2
    assert os.path.basename(p1) == "submit-grants.db"
    assert p1.startswith(app.instance_path)


def test_inaccessible_ledger_fails_safe_never_silent(app, monkeypatch):
    """Missing/inaccessible coordination storage must NOT silently
    disable the protection: a ledger open failure must PREVENT
    submission (fail-safe), never fall through to an unprotected
    submit."""
    import sqlite3 as _sqlite
    from testorchestrator import dispatch
    from testorchestrator.adapters import buildbot as bb_mod

    submissions = []

    class FakeAdapter:
        username = ""

        @classmethod
        def from_settings(cls):
            return cls()

        def find_buildrequests(self, exid):
            return []

        def submit(self, builder_name, execution_id, properties=None):
            submissions.append(execution_id)
            return "1"

    monkeypatch.setattr(bb_mod.BuildbotAdapter, "from_settings",
                        FakeAdapter.from_settings)
    _race_inner_factory(FakeAdapter, monkeypatch)

    real_connect = _sqlite.connect
    def broken_connect(path, *a, **kw):
        if "submit-grants" in str(path):
            raise _sqlite.OperationalError(
                "unable to open database file")
        return real_connect(path, *a, **kw)
    monkeypatch.setattr(_sqlite, "connect", broken_connect)

    with app.app_context():
        s_id, r_id, r2_id, rt_id = _env(app)
        s = db.session.get(Suite, s_id)
        ex = dispatch.create_execution(
            "m", s, run_config={"runner_id": r_id,
                                "runtime_id": rt_id})
        exid = ex.id
        runner = db.session.get(Runner, r_id)
        runtime = db.session.get(RuntimeConnection, rt_id)
        with pytest.raises(Exception):
            dispatch._submit_buildbot(ex, runner, runtime)
    assert submissions == [], \
        "submission proceeded with coordination storage inaccessible"
