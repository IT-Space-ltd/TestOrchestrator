"""e2e arrangement preflight — verifies every prerequisite the
installed-package UI suite depends on BEFORE any browser run:
  1. frozen artifact serving HTTPS (web tier) + dispatch worker process
  2. buildbot master REST/PB + controller-local workers attached
  3. VM worker reachable over ssh with all runtimes + fixture present
  4. fixture repository valid (master ref, .prj, cases, suite,
     framework files the dispatch cells execute)
  5. instance database migrated and seedable (tables present)
Exits non-zero listing every FAILED check; prints PASS/FAIL per item.
"""
import json
import os
import sqlite3
import subprocess
import sys
import urllib.request
import ssl

FAILS = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (" — " + detail if detail else ""))
    if not ok:
        FAILS.append(name)


def sh(cmd, timeout=20):
    return subprocess.run(cmd, shell=True, capture_output=True,
                          text=True, timeout=timeout)


ENV_FILE = os.environ.get("TO_APP_ENV_FILE", "/tmp/to-inst/config/web.env")
env = {}
for line in open(ENV_FILE):
    if "=" in line and not line.startswith("#"):
        k, v = line.strip().split("=", 1)
        env[k] = v
inst = env.get("TO_INSTANCE_DIR", "/tmp/to-inst/data")
port = env.get("TO_HTTPS_PORT", "8443")
VM_HOST = os.environ.get("TO_VM_HOST", "10.97.0.3")
VM_KEY = os.path.expanduser(os.environ.get("TO_VM_KEY", "~/.ssh/id_to_worker"))
FIXTURE = os.environ.get("TO_E2E_FIXTURE_URL",
                         "file:///tmp/to-fixture-repo").replace("file://", "")

# 1 — frozen web tier + worker
ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE
try:
    r = urllib.request.urlopen(f"https://localhost:{port}/login",
                               context=ctx, timeout=10)
    check("frozen-https-login", r.status == 200, f"HTTP {r.status}")
except Exception as e:
    check("frozen-https-login", False, str(e))
r = sh("pgrep -f 'toctl worker'")
check("frozen-dispatch-worker", r.returncode == 0, r.stdout.strip()[:60])
r = sh("pgrep -f 'toctl web'")
check("frozen-web-process", r.returncode == 0, r.stdout.strip()[:60])

# 2 — buildbot master + local workers
try:
    sec = json.load(open(f"{inst}/buildbot/secrets.json"))
    req = urllib.request.Request("http://127.0.0.1:8010/api/v2/workers")
    import base64
    auth = base64.b64encode(
        f"{sec['api_user']}:{sec['api_password']}".encode()).decode()
    req.add_header("Authorization", "Basic " + auth)
    ws = json.load(urllib.request.urlopen(req, timeout=10))["workers"]
    byname = {w["name"]: bool(w["connected_to"]) for w in ws}
    check("bb-master-rest", True, f"{len(ws)} workers known")
    for w in ("to-local", "to-ssh-dispatcher"):
        check(f"bb-worker-{w}", byname.get(w, False),
              "connected" if byname.get(w) else "OFFLINE")
except Exception as e:
    check("bb-master-rest", False, str(e))
r = sh("timeout 5 bash -c 'echo > /dev/tcp/127.0.0.1/9989' && echo ok")
check("bb-pb-port-9989", "ok" in r.stdout)

# 3 — VM worker ssh + runtime prerequisites
def vm(cmd):
    return sh(f"ssh -i {VM_KEY} -o BatchMode=yes "
              f"-o StrictHostKeyChecking=no ubuntu@{VM_HOST} '{cmd}'",
              timeout=30)
r = vm("hostname")
check("vm-ssh-reachable", r.returncode == 0 and "to-worker" in r.stdout,
      r.stdout.strip() or r.stderr.strip()[:80])
for path, label in (("/opt/fake-kre/katalonc", "vm-kre"),
                    ("/opt/fake-node/npx", "vm-fake-node"),
                    ("/opt/robot-venv/bin/python", "vm-robot-python"),
                    ("/var/lib/testorchestrator/fixture/Fixture.prj",
                     "vm-fixture-copy")):
    r = vm(f"test -e {path} && echo yes")
    check(label, "yes" in r.stdout, path)
r = vm("timeout 5 bash -c \"echo > /dev/tcp/10.97.0.1/9989\" && echo ok")
check("vm-reaches-host-pb", "ok" in r.stdout,
      r.stderr.strip()[:80])

# 4 — fixture repo (server-side clone source)
check("fixture-dir", os.path.isdir(FIXTURE), FIXTURE)
r = sh(f"git -C {FIXTURE} rev-parse master 2>&1")
check("fixture-master-ref", r.returncode == 0, r.stdout.strip()[:12])
for rel in ("Fixture.prj", "Test Cases/TC1.tc", "Test Suites/TS1.ts",
            "Test Suites/TSC1.tsc", "pytest/test_smoke.py",
            "tests/smoke.robot", "tests/fail.robot",
            "pytest/test_fail.py", "specs/smoke.spec.js",
            "e2e/cy.cy.js"):
    check(f"fixture-file:{rel}", os.path.exists(os.path.join(FIXTURE, rel)))

# 5 — database migrated + seedable
try:
    db = sqlite3.connect(f"{inst}/testorchestrator.db")
    tables = {r[0] for r in db.execute(
        "select name from sqlite_master where type='table'")}
    need = {"projects", "git_bindings", "discovered_items",
            "framework_projects", "runners", "executions", "users"}
    check("db-schema-migrated", need <= tables,
          f"{len(tables)} tables")
    rev = db.execute("select version_num from alembic_version").fetchone()
    check("db-alembic-head", bool(rev), rev[0] if rev else "?")
except Exception as e:
    check("db-schema-migrated", False, str(e))

print()
if FAILS:
    print("PREFLIGHT-FAILED:", ", ".join(FAILS))
    sys.exit(1)
print("PREFLIGHT-ALL-PASS")
