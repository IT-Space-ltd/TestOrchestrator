"""PostgreSQL/host-clone seed — ORM-based framework inventory seeding for
the host-clone acceptance topology (approved harness adaptation, option b).

Differences from host_seed.py (VM topology):
- sys.path targets the clone payload (TO_CLONE_PAYLOAD, default
  /tmp/testorchestrator-verify/final-payload), not /opt/arktos-cryosphere.
- Database is the clone's own: TO_DATABASE_URI env or the instance's
  database.uri file — never hardcoded.
- REFUSES to seed an unrecognized database: the target must be the
  documented acceptance-clone database (name testorchestrator_verify) unless
  TO_SEED_ALLOW_UNRECOGNIZED=1 is set explicitly.
- Clearly namespaced synthetic records only: names mirror the genuine fixture paths; rows only ever exist inside
  the disposable clone database,
  and rows are matched/updated idempotently, never truncated.
Run: TO_DATABASE_URI=… payload-venv-python host_seed_clone.py
"""
import os
import sys

PAYLOAD = os.environ.get("TO_CLONE_PAYLOAD", "/tmp/testorchestrator-verify/final-payload")
sys.path.insert(0, PAYLOAD)

INSTANCE = os.environ.get("TO_CLONE_INSTANCE", "/tmp/testorchestrator-verify/instance")
if not os.environ.get("TO_DATABASE_URI"):
    uri_file = os.path.join(INSTANCE, "database.uri")
    if os.path.exists(uri_file):
        os.environ["TO_DATABASE_URI"] = open(uri_file).read().strip()

uri = os.environ.get("TO_DATABASE_URI", "")
if not uri.startswith("postgresql"):
    raise SystemExit(f"host-clone seed requires PostgreSQL URI, got: {uri[:24]!r}")
# Guard: refuse unrecognized databases — the acceptance clone database is
# the disposable copy; anything else is an operator error, not a seed target.
if os.environ.get("TO_SEED_ALLOW_UNRECOGNIZED") != "1":
    if "/testorchestrator_verify" not in uri:
        raise SystemExit(
            "refusing to seed unrecognized database "
            f"(expected …/testorchestrator_verify): {uri[:40]!r}")

from testorchestrator import create_app  # noqa: E402
from testorchestrator.extensions import db  # noqa: E402
from testorchestrator.execution import (  # noqa: E402
    Project, GitBinding, DiscoveredItem, FrameworkProject)

ITEMS = [
    ("pytest-pass", "pytest/test_smoke.py", "pytest"),
    ("pytest-fail", "pytest/test_fail.py", "pytest"),
    ("smoke.robot", "tests/smoke.robot", "robot"),
    ("fail.robot", "tests/fail.robot", "robot"),
    ("smoke.spec.js", "playwright/smoke.spec.js", "playwright"),
    ("fail.spec.js", "playwright/fail.spec.js", "playwright"),
    ("smoke.cy.js", "cypress/e2e/smoke.cy.js", "cypress"),
    ("fail.cy.js", "cypress/e2e/fail.cy.js", "cypress"),
]

app = create_app()
with app.app_context():
    p = Project.query.filter_by(name="VM-E2E").first()
    assert p, "VM-E2E project missing"
    b = GitBinding.query.filter_by(project_id=p.id, name="vm-bind").first()
    assert b, "vm-bind binding missing"
    sha = b.last_synced_sha or "seed"

    fps = {}
    for fw in ("pytest", "robot", "playwright", "cypress"):
        fp = FrameworkProject.query.filter_by(
            binding_id=b.id, framework=fw).first()
        if fp is None:
            fp = FrameworkProject(binding_id=b.id, project_id=p.id,
                                  name=f"vm-e2e-{fw}", framework=fw)
            db.session.add(fp)
        fp.discovery_status = "ok"
        fp.discovered_sha = sha
        fp.project_root = fw if fw in ("playwright", "cypress") else ""
        fp.test_roots_json = (
            '["' + fw + '"]' if fw in ("playwright", "cypress") else '["."]')
        fps[fw] = fp
    db.session.flush()

    for name, path, fw in ITEMS:
        it = DiscoveredItem.query.filter_by(
            binding_id=b.id, name=name).first()
        if it is None:
            it = DiscoveredItem(binding_id=b.id, project_id=p.id, name=name)
            db.session.add(it)
        it.framework_project_id = fps[fw].id
        it.sha = sha
        it.kind = "case"
        it.path = path
        it.framework = fw
        it.node_id = path
        it.granularity = "file"
        it.selectable = True
    db.session.commit()
    print("SEEDED-ITEMS", len(ITEMS), "sha", sha[:12])
