"""Frozen-compatible seed for the non-.prj framework inventory of the
VM-E2E project — pure sqlite3, NO application imports.

Rationale (release-arrangement requirement): the frozen artifact is a
PyInstaller binary that cannot be imported as a library, so the seed
must not depend on source-tree application code. The rows written here
mirror exactly what host_seed.py writes through the ORM — column
values were taken from the ORM defaults in testorchestrator/execution.py
(DiscoveredItem/FrameworkProject) and verified against the live schema.

The database location is resolved from the install's env file
(TO_SEED_ENV_FILE, default /opt/to-final/config/web.env) or directly
via TO_SEED_DB. Katalon items still arrive through the real binding
Sync — this seeds only the framework-project inventory the dispatch
cells exercise (documented suite boundary).
"""
import os
import sqlite3
import sys
import uuid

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


def _db_path():
    if os.environ.get("TO_SEED_DB"):
        return os.environ["TO_SEED_DB"]
    env_file = os.environ.get("TO_SEED_ENV_FILE",
                              "/opt/to-final/config/web.env")
    instance = "/opt/to-final/data"
    for line in open(env_file):
        if line.startswith("TO_INSTANCE_DIR="):
            instance = line.strip().split("=", 1)[1]
    return os.path.join(instance, "testorchestrator.db")


def nid():
    return uuid.uuid4().hex


def main():
    db = sqlite3.connect(_db_path(), timeout=15)
    db.execute("PRAGMA foreign_keys=ON")
    p = db.execute("select id from projects where name='VM-E2E'").fetchone()
    assert p, "VM-E2E project missing"
    pid = p[0]
    b = db.execute(
        "select id, last_synced_sha from git_bindings"
        " where project_id=? and name='vm-bind'", (pid,)).fetchone()
    assert b, "vm-bind binding missing"
    bid, sha = b[0], b[1] or "seed"

    fps = {}
    for fw in ("pytest", "robot", "playwright", "cypress"):
        row = db.execute(
            "select id from framework_projects"
            " where binding_id=? and framework=?", (bid, fw)).fetchone()
        root = fw if fw in ("playwright", "cypress") else ""
        troots = ('["' + fw + '"]' if fw in ("playwright", "cypress")
                  else '["."]')
        if row is None:
            fpid = nid()
            db.execute(
                "insert into framework_projects (id, binding_id,"
                " project_id, name, framework, project_root, workdir,"
                " config_file, test_roots_json, include_json,"
                " exclude_json, feature_roots_json, stepdef_roots_json,"
                " support_roots_json, settings_json, adapter_version,"
                " discovered_sha, discovery_status, discovery_error,"
                " discovery_warnings_json, discovery_fingerprint,"
                " created_at, discovery_at) values (?,?,?,?,?,?,?,?,?,"
                "'[]','[]','[]','[]','[]','{}',?,?,?,?,'[]','',"
                "datetime('now'),datetime('now'))",
                (fpid, bid, pid, f"vm-e2e-{fw}", fw, root, "", "",
                 troots, "", sha, "ok", ""))
        else:
            fpid = row[0]
            db.execute(
                "update framework_projects set discovery_status='ok',"
                " discovered_sha=? where id=?", (sha, fpid))
        fps[fw] = fpid

    for name, path, fw in ITEMS:
        row = db.execute(
            "select id from discovered_items"
            " where binding_id=? and name=?", (bid, name)).fetchone()
        vals = dict(framework_project_id=fps[fw], sha=sha, kind="case",
                    path=path, framework=fw, node_id=path,
                    granularity="file", selectable=1)
        if row is None:
            db.execute(
                "insert into discovered_items (id, binding_id,"
                " project_id, sha, kind, path, name, parent,"
                " order_idx, dynamic, warnings, members_json,"
                " framework, node_id, granularity, selectable,"
                " framework_project_id, tags, fingerprint, item_type,"
                " created_at) values (?,?,?,?,?,?,?,?,0,0,'','[]',"
                "?,?,?,?,?,'','','static',datetime('now'))",
                (nid(), bid, pid, sha, "case", path, name, "", fw,
                 path, "file", 1, fps[fw]))
        else:
            db.execute(
                "update discovered_items set framework_project_id=?,"
                " sha=?, kind=?, path=?, framework=?, node_id=?,"
                " granularity=?, selectable=? where id=?",
                (vals["framework_project_id"], sha, "case", path, fw,
                 path, "file", 1, row[0]))
    db.commit()
    print("SEEDED-ITEMS", len(ITEMS), "sha", sha[:12])


if __name__ == "__main__":
    sys.exit(main())
