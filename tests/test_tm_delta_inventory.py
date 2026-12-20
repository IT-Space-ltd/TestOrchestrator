"""Delta 1 — D6 test environment inventory (INV-01..04)."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm.exec_models import TMExecution, TMResultStatus
from testorchestrator.tm.models import (TMBuild, TMInventoryItem, TMPlan,
                                        TMProject, TMProjectMember,
                                        TMTestCase)
from tests.conftest import login


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


@pytest.fixture
def project(client, app):
    with app.app_context():
        p = TMProject(code="INV", name="InventoryProj", owner="admin",
                      created_by="admin", opt_inventory=True)
        db.session.add(p)
        db.session.commit()
        pid = p.id
    login(client, "admin")
    return pid


def _create_item(client, project_id, name="Alpha rig", **extra):
    data = {"action": "create", "name": name, "address": "rack-1",
            "purpose": "nightly regression", "hardware": "x86_64, 16 GB",
            "notes": "primary environment"}
    data.update(extra)
    return client.post(f"/tm/projects/{project_id}/inventory", data=data,
                       follow_redirects=True)


def test_inventory_crud_validation_sorting_option_and_audit(client, app,
                                                            project):
    owner_id = None
    with app.app_context():
        owner_id = User.query.filter_by(username="tester").one().id
    resp = _create_item(client, project, owner_user_id=str(owner_id))
    assert resp.status_code == 200
    with app.app_context():
        item = TMInventoryItem.query.filter_by(project_id=project).one()
        assert item.name == "Alpha rig"
        assert item.owner_user_id == owner_id
        assert item.active is True

    # name required, notes capped at 2,000 characters, project-local unique
    resp = _create_item(client, project, name="")
    assert "Name is required" in resp.get_data(as_text=True)
    resp = _create_item(client, project, name="Alpha rig")
    assert "already exists" in resp.get_data(as_text=True)
    resp = _create_item(client, project, name="Too long", notes="x" * 2001)
    assert "2,000" in resp.get_data(as_text=True)
    with app.app_context():
        assert TMInventoryItem.query.filter_by(project_id=project).count() == 1
        item = TMInventoryItem.query.filter_by(project_id=project).one()
        iid = item.id

    # edit all inventory fields
    resp = client.post(f"/tm/projects/{project}/inventory", data={
        "action": "edit", "item_id": iid, "name": "Beta device",
        "address": "lab shelf 4", "purpose": "device certification",
        "hardware": "ARM64", "notes": "updated",
        "owner_user_id": str(owner_id)}, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        item = db.session.get(TMInventoryItem, iid)
        assert item.name == "Beta device"
        assert item.address == "lab shelf 4"
        assert item.purpose == "device certification"
        assert item.hardware == "ARM64"
        assert item.notes == "updated"

    # sorting is server-side and the option gate hides the area without data loss
    _create_item(client, project, name="Aardvark host")
    body = client.get(f"/tm/projects/{project}/inventory?sort=name&direction=asc") \
        .get_data(as_text=True)
    assert body.index("Aardvark host") < body.index("Beta device")
    with app.app_context():
        p = db.session.get(TMProject, project)
        p.opt_inventory = False
        db.session.commit()
    assert client.get(f"/tm/projects/{project}/inventory").status_code == 404
    body = client.get(f"/tm/projects/{project}").get_data(as_text=True)
    assert "Inventory</a>" not in body
    with app.app_context():
        assert TMInventoryItem.query.filter_by(project_id=project).count() == 2
        events = {e.event for e in AuditEvent.query.all()}
        assert "tm.inventory.created" in events
        assert "tm.inventory.updated" in events


def test_inventory_crud_permissions(client, app, project):
    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.add(TMProjectMember(
            project_id=project, user_id=tester.id,
            project_role="test_designer", added_by="admin"))
        db.session.commit()

    login(client, "tester")
    assert client.get(f"/tm/projects/{project}/inventory").status_code == 200
    resp = _create_item(client, project, name="Forbidden")
    assert resp.status_code == 403

    with app.app_context():
        member = TMProjectMember.query.filter_by(project_id=project).one()
        member.project_role = "test_manager"
        db.session.commit()
    resp = _create_item(client, project, name="Allowed")
    assert resp.status_code == 200
    with app.app_context():
        assert TMInventoryItem.query.filter_by(name="Allowed").count() == 1


@pytest.fixture
def execution_scenario(client, app, project):
    """project + one plan/case/build, ready to execute."""
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Inventory execution", "importance": "high",
        "execution_type": "manual"}, follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/new",
                data={"name": "Inventory plan"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=project).one()
        case = TMTestCase.query.filter_by(project_id=project).one()
        ids = {"project": project, "plan": plan.id, "case": case.id}
    client.post(f"/tm/projects/{project}/plans/{ids['plan']}/entries/add",
                data={"case_ids": [ids["case"]]}, follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/{ids['plan']}/state",
                data={"action": "activate", "reason": "test lifecycle reason"}, follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/{ids['plan']}/builds/new",
                data={"name": "b1"}, follow_redirects=True)
    with app.app_context():
        ids["build"] = TMBuild.query.filter_by(plan_id=ids["plan"]).one().id
    return ids


def _record(client, ids, **extra):
    data = {"build_id": ids["build"], "status": "passed", "notes": "run"}
    data.update(extra)
    return client.post(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}"
        f"/execute/{ids['case']}/record", data=data, follow_redirects=True)


def test_execution_references_inventory_item_and_delete_blocked(
        client, app, project, execution_scenario):
    _create_item(client, project, name="Execution rig")
    with app.app_context():
        item = TMInventoryItem.query.filter_by(
            project_id=project, name="Execution rig").one()
        iid = item.id

    page = client.get(
        f"/tm/projects/{project}/plans/{execution_scenario['plan']}"
        f"/execute?build={execution_scenario['build']}").get_data(as_text=True)
    assert "Run on" in page
    assert "Execution rig" in page

    resp = _record(client, execution_scenario, inventory_item_id=iid)
    assert resp.status_code == 200
    with app.app_context():
        exe = TMExecution.query.one()
        assert exe.inventory_item_id == iid

    page = client.get(
        f"/tm/projects/{project}/plans/{execution_scenario['plan']}"
        f"/execute?build={execution_scenario['build']}").get_data(as_text=True)
    assert "Execution rig" in page  # visible in execution history

    # referenced items cannot be deleted; deactivation keeps history but
    # removes the item from the selectable run-on choices
    resp = client.post(f"/tm/projects/{project}/inventory", data={
        "action": "delete", "item_id": iid,
        "reason": "test coverage deletion"}, follow_redirects=True)
    assert "cannot be deleted" in resp.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(TMInventoryItem, iid) is not None
    client.post(f"/tm/projects/{project}/inventory", data={
        "action": "toggle", "item_id": iid,
        "reason": "environment temporarily retired"}, follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMInventoryItem, iid).active is False
    page = client.get(
        f"/tm/projects/{project}/plans/{execution_scenario['plan']}"
        f"/execute?build={execution_scenario['build']}").get_data(as_text=True)
    assert f'option value="{iid}"' not in page
    assert page.count("Execution rig") == 1  # history only, not the select
    with app.app_context():
        events = {e.event for e in AuditEvent.query.all()}
        assert "tm.inventory.deactivated" in events


def test_execution_inventory_report_filter_and_group(client, app, project,
                                                     execution_scenario):
    _create_item(client, project, name="Rig one")
    _create_item(client, project, name="Rig two")
    with app.app_context():
        items = TMInventoryItem.query.filter_by(project_id=project).order_by(
            TMInventoryItem.name).all()
        one, two = items[0].id, items[1].id

    _record(client, execution_scenario, inventory_item_id=one)
    # a second execution on another item makes filtering visible in history
    _record(client, execution_scenario, inventory_item_id=two,
            status="failed")

    base = (f"/tm/projects/{project}/plans/{execution_scenario['plan']}"
            "/reports?report=execution_history")
    body = client.get(base).get_data(as_text=True)
    assert "Run on" in body
    assert "Rig one" in body
    assert "Rig two" in body

    filtered = client.get(base + f"&inventory_item={one}") \
        .get_data(as_text=True)
    assert "Rig one" in filtered
    rows_section = filtered.split("<tbody>", 1)[-1]
    assert "Rig two" not in rows_section

    grouped = client.get(base + "&group=inventory").get_data(as_text=True)
    assert "Grouped by inventory item" in grouped
    assert "Rig one" in grouped
    assert "Rig two" in grouped

    csv_text = client.get(base + "&format=csv").get_data(as_text=True)
    assert "inventory item" in csv_text.splitlines()[0]
    assert "Rig one" in csv_text


def test_unreferenced_inventory_item_can_be_deleted(client, app, project):
    _create_item(client, project, name="Temporary rig")
    with app.app_context():
        item = TMInventoryItem.query.filter_by(name="Temporary rig").one()
        iid = item.id
    resp = client.post(f"/tm/projects/{project}/inventory", data={
        "action": "delete", "item_id": iid,
        "reason": "test coverage deletion"}, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        assert db.session.get(TMInventoryItem, iid) is None
        assert AuditEvent.query.filter_by(
            event="tm.inventory.deleted").count() == 1


def test_bulk_execution_can_reference_inventory_item(client, app, project,
                                                     execution_scenario):
    _create_item(client, project, name="Bulk rig")
    with app.app_context():
        iid = TMInventoryItem.query.filter_by(name="Bulk rig").one().id
    resp = client.post(
        f"/tm/projects/{project}/plans/{execution_scenario['plan']}"
        "/execute/bulk",
        data={"build_id": execution_scenario["build"], "status": "passed",
              "case_ids": [execution_scenario["case"]], "notes": "bulk",
              "inventory_item_id": iid}, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        exe = TMExecution.query.one()
        assert exe.inventory_item_id == iid


def test_invalid_foreign_or_inactive_inventory_reference_rejected(
        client, app, project, execution_scenario):
    with app.app_context():
        other_project = TMProject(code="INV2", name="Other", owner="admin",
                                  created_by="admin")
        db.session.add(other_project)
        db.session.flush()
        foreign = TMInventoryItem(project_id=other_project.id,
                                  name="Foreign rig")
        inactive = TMInventoryItem(project_id=project, name="Inactive rig",
                                   active=False)
        db.session.add_all([foreign, inactive])
        db.session.commit()
        foreign_id, inactive_id = foreign.id, inactive.id

    _record(client, execution_scenario, inventory_item_id=foreign_id)
    _record(client, execution_scenario, inventory_item_id=inactive_id)
    with app.app_context():
        assert TMExecution.query.count() == 0

    missing = client.post(
        f"/tm/projects/{project}/inventory", data={
            "action": "delete", "item_id": foreign_id},
        follow_redirects=False)
    assert missing.status_code == 404
