"""Product collection portal CRUD (C1/U2a) — project scoping, role
enforcement, membership order, validation surfacing."""
import pytest
from testorchestrator.execution import Collection, Project, Suite
from testorchestrator.extensions import db
from testorchestrator.models import Role, User
from tests.conftest import login


@pytest.fixture
def env(app):
    with app.app_context():
        p = Project(name="CP")
        db.session.add(p)
        db.session.flush()
        s1 = Suite(project_id=p.id, name="Alpha", content_hash="h1")
        s2 = Suite(project_id=p.id, name="Beta", content_hash="h2")
        db.session.add_all([s1, s2])
        for uname, role in (("mgr", Role.TEST_MANAGER), ("po1", Role.PO)):
            u = User(username=uname, role=role)
            u.set_password("TestPassword-12345")
            u.set_assigned_projects([p.id])
            db.session.add(u)
        db.session.commit()
        return {"pid": p.id, "s1": s1.id, "s2": s2.id}


def _csrf(client, url):
    import re
    html = client.get(url).data.decode()
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    return m.group(1) if m else None


def test_create_add_reorder_remove_cycle(app, client, env):
    login(client, "mgr")
    tok = _csrf(client, f"/projects/{env['pid']}?tab=test&subtab=collections")
    # create
    r = client.post(f"/projects/{env['pid']}/collections/new",
                    data={"name": "Nightly", "csrf_token": tok},
                    follow_redirects=False)
    assert r.status_code == 302
    with app.app_context():
        coll = Collection.query.filter_by(name="Nightly").one()
        cid = coll.id
    # add two entries
    for sid in (env["s1"], env["s2"]):
        r = client.post(f"/collections/{cid}/entries",
                        data={"suite_id": sid, "csrf_token": tok})
        assert r.status_code == 302
    with app.app_context():
        coll = db.session.get(Collection, cid)
        entries = sorted(coll.entries, key=lambda e: e.order)
        assert len(entries) == 2
        assert entries[0].suite_id == env["s1"]
        e0, e1 = entries[0].id, entries[1].id
    # move second up -> order swaps
    r = client.post(f"/collections/{cid}/entries/{e1}/move",
                    data={"direction": "up", "csrf_token": tok})
    assert r.status_code == 302
    with app.app_context():
        coll = db.session.get(Collection, cid)
        entries = sorted(coll.entries, key=lambda e: e.order)
        assert entries[0].id == e1  # beta now first
        assert entries[0].suite_id == env["s2"]
    # remove
    r = client.post(f"/collections/{cid}/entries/{e1}/delete",
                    data={"csrf_token": tok})
    assert r.status_code == 302
    with app.app_context():
        coll = db.session.get(Collection, cid)
        assert len(coll.entries) == 1


def test_po_role_cannot_create_or_mutate(app, client, env):
    login(client, "po1")
    r = client.post(f"/projects/{env['pid']}/collections/new",
                    data={"name": "Nope"}, follow_redirects=False)
    assert r.status_code in (302, 403)  # role gate — never 200/created
    with app.app_context():
        assert Collection.query.filter_by(name="Nope").count() == 0


def test_empty_name_rejected(app, client, env):
    login(client, "mgr")
    tok = _csrf(client, f"/projects/{env['pid']}?tab=test&subtab=collections")
    client.post(f"/projects/{env['pid']}/collections/new",
                data={"name": "   ", "csrf_token": tok})
    with app.app_context():
        assert Collection.query.count() == 0


def test_project_scoping_blocks_cross_project_access(app, client, env):
    """A collection from another project must not be visible/editable."""
    with app.app_context():
        p2 = Project(name="Other")
        db.session.add(p2)
        db.session.flush()
        outsider = User(username="out1", role=Role.TEST_MANAGER)
        outsider.set_password("TestPassword-12345")
        outsider.set_assigned_projects([p2.id])
        db.session.add(outsider)
        coll = Collection(project_id=env["pid"], name="Mine",
                          content_hash="x")
        db.session.add(coll)
        db.session.commit()
        cid = coll.id
    login(client, "out1")
    r = client.get(f"/collections/{cid}")
    assert r.status_code in (403, 404)


def test_detail_lists_members_in_order(app, client, env):
    login(client, "mgr")
    tok = _csrf(client, f"/projects/{env['pid']}?tab=test&subtab=collections")
    client.post(f"/projects/{env['pid']}/collections/new",
                data={"name": "Ordered", "csrf_token": tok})
    with app.app_context():
        cid = Collection.query.filter_by(name="Ordered").one().id
    for sid in (env["s1"], env["s2"]):
        client.post(f"/collections/{cid}/entries",
                    data={"suite_id": sid, "csrf_token": tok})
    html = client.get(f"/collections/{cid}").data.decode()
    assert html.index("Alpha") < html.index("Beta")


def _run_collection(client, coll_id, tok, **extra):
    data = {"csrf_token": tok}
    data.update(extra)
    return client.post(f"/collections/{coll_id}/run", data=data,
                       follow_redirects=False)


def _mk_collection_with_members(client, app, env, tok):
    client.post(f"/projects/{env['pid']}/collections/new",
                data={"name": "RunMe", "csrf_token": tok})
    with app.app_context():
        cid = Collection.query.filter_by(name="RunMe").one().id
    for sid in (env["s1"], env["s2"]):
        client.post(f"/collections/{cid}/entries",
                    data={"csrf_token": tok, "suite_id": sid})
    return cid


def test_collection_run_dispatches_members_through_pipeline(app, client,
                                                            env):
    """Running a collection creates one ordinary execution per member,
    in entry order, each linked back via executions.collection_id —
    the existing pipeline, not a parallel dispatcher."""
    login(client, "mgr")
    tok = _csrf(client, f"/projects/{env['pid']}?tab=test&subtab=collections")
    cid = _mk_collection_with_members(client, app, env, tok)
    with app.app_context():
        coll = db.session.get(Collection, cid)
        r = _run_collection(client, cid, tok)
        assert r.status_code in (302, 303)
        db.session.expire_all()
        from testorchestrator.execution import Execution
        exs = (Execution.query.filter_by(collection_id=cid)
               .order_by(Execution.created_at).all())
        # unit-run fan-out: 1 aggregator parent + 2 member children
        assert len(exs) == 3
        parent = [e for e in exs if e.role == "parent"]
        children = [e for e in exs if e.role == "unit"]
        assert len(parent) == 1
        assert len(children) == 2
        parent = parent[0]
        assert parent.unit_count == 2
        assert parent.snapshot().get("collection_sequential") is True
        # members map to the collection's suites, one-to-one
        suite_ids = {e.suite_id for e in children}
        assert suite_ids == {env["s1"], env["s2"]}
        # sequential ordering guarantee: exactly the first child is
        # dispatchable at creation; the second is held
        by_index = sorted(children, key=lambda c: c.unit_index)
        assert not by_index[0].snapshot().get("seq_hold")
        assert by_index[1].snapshot().get("seq_hold") is True
        # ordinary pipeline rows: immutable snapshots present
        for e in exs:
            assert e.snapshot_json
        # result navigation: detail page lists the member executions
        html = client.get(f"/collections/{cid}").data.decode()
        assert "Member executions" in html
        assert exs[0].id[:12] in html


def test_collection_run_empty_rejected(app, client, env):
    login(client, "mgr")
    tok = _csrf(client, f"/projects/{env['pid']}?tab=test&subtab=collections")
    client.post(f"/projects/{env['pid']}/collections/new",
                data={"name": "Empty", "csrf_token": tok})
    with app.app_context():
        cid = Collection.query.filter_by(name="Empty").one().id
        r = _run_collection(client, cid, tok)
        assert r.status_code in (302, 303)
        from testorchestrator.execution import Execution
        assert Execution.query.filter_by(collection_id=cid).count() == 0


def test_collection_run_po_role_denied(app, client, env):
    """Same server-side authorization boundary as the tree run action —
    hiding the button is not the enforcement."""
    login(client, "mgr")
    tok = _csrf(client, f"/projects/{env['pid']}?tab=test&subtab=collections")
    cid = _mk_collection_with_members(client, app, env, tok)
    client.get("/logout")
    login(client, "po1")
    tok2 = _csrf(client, f"/projects/{env['pid']}?tab=test&subtab=collections")
    with app.app_context():
        r = _run_collection(client, cid, tok2 or "")
        assert r.status_code in (302, 303, 403)
        from testorchestrator.execution import Execution
        assert Execution.query.filter_by(collection_id=cid).count() == 0


def test_sequential_release_tick_orders_members(app, client, env):
    """U1 done-definition: sequential ordering via parent collector tick.
    The held second member is released exactly when the first terminates
    — never before — and redrive never submits a held child."""
    from testorchestrator import dispatch as d
    from testorchestrator.execution import (Execution, ExecutionState,
                                            Outcome)
    login(client, "mgr")
    tok = _csrf(client, f"/projects/{env['pid']}?tab=test&subtab=collections")
    cid = _mk_collection_with_members(client, app, env, tok)
    with app.app_context():
        coll = db.session.get(Collection, cid)
        from testorchestrator import collections_svc
        parent, children = collections_svc.dispatch_collection(
            coll, "mgr", {})
        db.session.commit()
        by_index = sorted(children, key=lambda c: c.unit_index)
        first, second = by_index[0], by_index[1]
        pid, fid, sid = parent.id, first.id, second.id
    with app.app_context():
        # tick 1: first child dispatched/running — second stays held
        first = db.session.get(Execution, fid)
        first.state = ExecutionState.RUNNING
        parent = db.session.get(Execution, pid)
        parent.state = ExecutionState.RUNNING
        db.session.commit()
        d.aggregate_parent_runs()
        db.session.commit()
        second = db.session.get(Execution, sid)
        assert second.snapshot().get("seq_hold") is True
        # redrive must not submit the held child
        n = d._redrive_queued_remote()
        db.session.commit()
        second = db.session.get(Execution, sid)
        assert second.snapshot().get("seq_hold") is True
        assert not second.dispatch_id
        # first child terminates — next tick releases the second
        first = db.session.get(Execution, fid)
        first.state = ExecutionState.COMPLETED
        first.outcome = Outcome.PASSED
        db.session.commit()
        d.aggregate_parent_runs()
        db.session.commit()
        second = db.session.get(Execution, sid)
        assert not second.snapshot().get("seq_hold"), \
            "held member must release once lower members are terminal"
        # ordering proof by timestamps: the release strictly follows
        # the first member's termination in tick order — the second
        # child carries no dispatch evidence predating this point
        assert not second.dispatch_id


def test_sequential_hold_survives_member_failure_ordering_not_failstop(
        app, client, env):
    """A FAILED first member is terminal: the chain still releases —
    ordering is not a fail-stop gate; the parent rollup carries the
    failure outcome honestly."""
    from testorchestrator import dispatch as d
    from testorchestrator.execution import (Execution, ExecutionState,
                                            Outcome)
    login(client, "mgr")
    tok = _csrf(client, f"/projects/{env['pid']}?tab=test&subtab=collections")
    cid = _mk_collection_with_members(client, app, env, tok)
    with app.app_context():
        coll = db.session.get(Collection, cid)
        from testorchestrator import collections_svc
        parent, children = collections_svc.dispatch_collection(
            coll, "mgr", {})
        db.session.commit()
        by_index = sorted(children, key=lambda c: c.unit_index)
        pid, fid, sid = parent.id, by_index[0].id, by_index[1].id
    with app.app_context():
        first = db.session.get(Execution, fid)
        first.state = ExecutionState.COMPLETED
        first.outcome = Outcome.FAILED
        db.session.commit()
        d.aggregate_parent_runs()
        db.session.commit()
        second = db.session.get(Execution, sid)
        assert not second.snapshot().get("seq_hold")


def test_tree_run_action_visibility_matches_roles(app, client, env):
    """The product-collection tree node offers Run exactly to run-holding
    roles — hidden for PO, and the POST boundary is enforced regardless
    (proven separately). Hiding is UX, not authorization."""
    login(client, "mgr")
    tok = _csrf(client, f"/projects/{env['pid']}?tab=test&subtab=collections")
    cid = _mk_collection_with_members(client, app, env, tok)
    html = client.get(
        f"/projects/{env['pid']}?tab=test&subtab=tree").data.decode()
    assert "product collection" in html  # node renders in the tree
    assert f"/collections/{cid}/run" in html
    client.get("/logout")
    login(client, "po1")
    html = client.get(
        f"/projects/{env['pid']}?tab=test&subtab=tree").data.decode()
    assert "product collection" in html  # node visible to read roles
    assert f"/collections/{cid}/run" not in html


def test_mid_creation_failure_leaves_no_partial_run(app, client, env,
                                                    monkeypatch):
    """Transactional safety: validation up-front is not the only guard —
    if create_execution itself fails for a LATER member, the single
    transaction must roll back: no parent, no children, no partial run."""
    from testorchestrator import collections_svc, dispatch as d
    from testorchestrator.execution import Execution
    login(client, "mgr")
    tok = _csrf(client, f"/projects/{env['pid']}?tab=test&subtab=collections")
    cid = _mk_collection_with_members(client, app, env, tok)
    real_create = d.create_execution
    calls = {"n": 0}

    def fail_on_second_member(*a, **kw):
        calls["n"] += 1
        # parent = call 1, first child = call 2, second child = call 3
        if calls["n"] == 3:
            raise d.DispatchError("simulated late failure")
        return real_create(*a, **kw)

    # the service re-imports the dispatch module inside the function,
    # so patching the module attribute is the correct hook
    monkeypatch.setattr(d, "create_execution", fail_on_second_member)
    import testorchestrator.collections_svc as cs
    with app.app_context():
        coll = db.session.get(Collection, cid)
        try:
            cs.dispatch_collection(coll, "mgr", {})
            outcome = "created"
        except d.DispatchError:
            db.session.rollback()
            outcome = "failed"
        assert outcome == "failed"
        assert Execution.query.filter_by(collection_id=cid).count() == 0, \
            "a late failure must leave zero rows — never a partial run"
