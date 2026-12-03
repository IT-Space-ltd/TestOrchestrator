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
