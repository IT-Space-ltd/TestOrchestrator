"""Fresh-install runtime verification, migration-built schema only.
Harness note: instance runs with TO_SECURE_COOKIES=0 because urllib is not
a browser (browsers exempt localhost Secure cookies; urllib does not).
The Secure-default itself was verified present on first boot."""
import json, re, urllib.request, urllib.parse, http.cookiejar

BASE = "http://127.0.0.1:8094"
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
check("login page renders", st == 200, f"status {st}")

tok = csrf(body)
st, body, url = open_url("/login", {"username": "Admin", "password": "Admin", "csrf_token": tok})
check("bootstrap login accepted (reaches change-password)", "change-password" in url or "change" in body.lower(), f"final {url}")

tok = csrf(body)
st, body, url = open_url("/change-password", {"current_password": "Admin",
    "new_password": "Fi-verification-1", "confirm_password": "Fi-verification-1", "csrf_token": tok})
st2, body2, url2 = open_url("/login")
if "login" in url2 and st2 == 200 and "change-password" not in body2:
    # session may have rotated; re-login with new password
    tok = csrf(body2)
    st, body, url = open_url("/login", {"username": "Admin", "password": "Fi-verification-1", "csrf_token": tok})
check("password changed + re-login works", st == 200 and "login" not in url, f"final {url}")

def authed_page(path, label, expect=None):
    st, body, url = open_url(path)
    on_login = "login" in url and path != "/login"
    err500 = st >= 500
    ok = st == 200 and not on_login and (expect in body if expect else True)
    detail = f"status {st}" + (" redirected-to-login" if on_login else "") + (" missing-content" if expect and expect not in body else "")
    check(label, ok, detail)
    return body

authed_page("/system/logs", "operational logs renders (no 500)")
b = authed_page("/system/database", "database status renders", expect="sqlite")
authed_page("/system/sso/", "SSO admin renders")
body = authed_page("/reports?type=trends&days=30", "trends report renders")

# ingestion end-to-end: provision an ingest token via the product model layer
# (tokens are API credentials; creation is an admin-UI surface but direct
# model provisioning mirrors what tests and docs do)
import sys, os
sys.path.insert(0, "/home/szefi/Documents/TestOrchestrator")
os.environ["TO_INSTANCE_DIR"] = "/tmp/to-fi-inst"
from testorchestrator import create_app
app = create_app()
with app.app_context():
    from testorchestrator.execution import ApiToken, Project
    from testorchestrator.extensions import db
    import hashlib
    p = Project.query.filter_by(name="fi-proj").first()
    if not p:
        p = Project(name="fi-proj")
        db.session.add(p)
    if not ApiToken.query.filter_by(name="fi-ingest").first():
        raw = "to_fiingesttoken01"
        db.session.add(ApiToken(name="fi-ingest", scope="ingest",
            allowed_projects="[]", token_hash=hashlib.sha256(raw.encode()).hexdigest()))
    db.session.commit()
    pid = p.id
    print("project id:", pid)

# push a junit through the real client zipapp
import subprocess
junit = "/tmp/fi-junit.xml"
open(junit, "w").write('<?xml version="1.0"?>\n<testsuite name="fi" tests="2" failures="1" timestamp="2026-12-01T09:00:00">\n  <testcase classname="fi" name="pass1" time="0.1"/>\n  <testcase classname="fi" name="fail1" time="0.2"><failure>boom</failure></testcase>\n</testsuite>')
open("/tmp/fi-token", "w").write("to_fiingesttoken01")
r = subprocess.run(["python3", "/home/szefi/Documents/TestOrchestrator/tools/to-ingest.pyz",
    "--server", BASE, "--token-file", "/tmp/fi-token", "--project", pid,
    "--system", "jenkins", "--job", "fi-job", "--build", "1", junit],
    capture_output=True, text=True)
out = (r.stdout + r.stderr).strip()
try:
    verdict = json.loads(out.splitlines()[-1])
    check("ingestion push accepted on migration schema", "execution_id" in verdict, out[:90])
except Exception:
    check("ingestion push accepted on migration schema", False, out[:120])

# report now counts the pushed run
st, body, url = open_url("/reports?type=trends&days=1")
m = re.search(r"(\d+)\s*</td>\s*<td[^>]*>\s*(\d+)", body or "")
has_rows = "2026-12-01" in (body or "") or "fi-job" in (body or "")
check("trends report counts ingested run", has_rows, "row present" if has_rows else "no row")
print("---")
print("SUMMARY:", sum(1 for _n, ok, _d in results if ok), "/", len(results), "passed")
