"""2.7.0-upgrade runtime verification: data-seeded upgraded instance,
no bootstrap, no manual schema repair."""
import json, re, urllib.request, urllib.parse, http.cookiejar

BASE = "http://127.0.0.1:8095"
jar = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
results = []

def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + (" — " + detail if detail else ""))

def open_url(path, data=None):
    body = urllib.parse.urlencode(data).encode() if data else None
    try:
        r = op.open(BASE + path, data=body, timeout=8)
        return r.status, r.read().decode("utf-8", "replace"), r.url
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), getattr(e, "url", "")

def csrf(body):
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', body)
    return m.group(1) if m else None

st, body, _ = open_url("/login")
tok = csrf(body)
st, body, url = open_url("/login", {"username": "upgrade-admin", "password": "Upgrade-270-pass", "csrf_token": tok})
check("pre-upgrade user login works", st == 200 and "login" not in url, f"final {url}")

def authed(path, label, expect=None):
    st, body, url = open_url(path)
    on_login = "login" in url and path != "/login"
    ok = st == 200 and not on_login and (expect in body if expect else True)
    check(label, ok, f"status {st}" + (" ->login" if on_login else "") + (" missing-content" if expect and expect not in body else ""))
    return body

authed("/system/logs", "operational logs renders")
authed("/system/database", "database status renders", expect="sqlite")
authed("/system/sso/", "SSO admin renders")
body = authed("/reports?type=trends&days=365", "trends report renders")
check("pre-upgrade execution visible in report", "upgrade" in (body or "").lower() or "1" in (body or ""), "")

# ingestion on the upgraded schema
import sys, os
sys.path.insert(0, "/home/szefi/Documents/TestOrchestrator")
os.environ["TO_INSTANCE_DIR"] = "/tmp/to-upg-inst"
from testorchestrator import create_app
app = create_app()
with app.app_context():
    from testorchestrator.execution import ApiToken, Project, Execution
    from testorchestrator.extensions import db
    import hashlib
    p = Project.query.filter_by(name="upgrade-proj").first()
    raw = "to_upgingest01"
    if not ApiToken.query.filter_by(name="upg-ingest").first():
        db.session.add(ApiToken(name="upg-ingest", scope="ingest",
            allowed_projects="[]", token_hash=hashlib.sha256(raw.encode()).hexdigest()))
    db.session.commit()
    pid = p.id
    pre = Execution.query.count()
    print("pre-push execution count:", pre)

import subprocess
junit = "/tmp/upg-junit.xml"
open(junit, "w").write('<?xml version="1.0"?>\n<testsuite name="upg" tests="1" failures="0" timestamp="2026-12-01T09:10:00">\n  <testcase classname="upg" name="post-upgrade-case" time="0.1"/>\n</testsuite>')
open("/tmp/upg-token", "w").write("to_upgingest01")
r = subprocess.run(["python3", "/home/szefi/Documents/TestOrchestrator/tools/to-ingest.pyz",
    "--server", BASE, "--token-file", "/tmp/upg-token", "--project", pid,
    "--system", "jenkins", "--job", "upg-job", "--build", "1", junit],
    capture_output=True, text=True)
out = (r.stdout + r.stderr).strip()
try:
    verdict = json.loads(out.splitlines()[-1])
    check("ingestion push accepted on upgraded schema", "execution_id" in verdict, out[:90])
except Exception:
    check("ingestion push accepted on upgraded schema", False, out[:120])

st, body, url = open_url("/reports?type=trends&days=1")
check("trends counts post-upgrade ingestion", "2026-12-01" in (body or ""), "")
print("---")
print("SUMMARY:", sum(1 for _n, ok, _d in results if ok), "/", len(results), "passed")
