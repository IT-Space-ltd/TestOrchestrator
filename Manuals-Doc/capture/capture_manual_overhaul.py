#!/usr/bin/env python3
"""Recapture every UI frame embedded in the 2.9.0 manuals.

The capture uses disposable seeded instances and synthetic people,
projects, licences, credentials and output only. It is deliberately
sequential so it can run inside the repository memory cap.
"""

import argparse
import base64
import hashlib
import html
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANUALS = ROOT / "Manuals-Doc"
PASSWORD = "Documentation-Capture-12345!"
OVERHAUL_ID = "2026-12-27-complete-manual-overhaul"
AUTH_REFRESH_ID = "2026-12-28-auth-layout-refresh"
AUTH_REFRESH_REASON = "split-panel authentication layout correction"
AUTH_REFRESH_FRAMES = (
    "Screenshot-Doc/admin/install-bootstrap.png",
    "Screenshot-Doc/user/login-unsupported.png",
    "Screenshot-Doc/user/login.png",
    "shots/um-first-run-02.png",
    "shots/um-first-run-03.png",
)
VIEWPORT = {"width": 1366, "height": 850}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git_provenance():
    try:
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT,
                                       text=True).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--short"],
                                             cwd=ROOT, text=True).strip())
    except Exception:
        return {"head": "unknown", "dirty": True}
    return {"head": head, "dirty": dirty}


def _create_empty_fixture_app(instance_dir: str, database_uri: str):
    os.environ["TO_INSTANCE_DIR"] = instance_dir
    os.environ.setdefault("TO_SECRET_KEY", "manual-overhaul-secret")
    sys.path.insert(0, str(ROOT))
    from testorchestrator import create_app
    from testorchestrator.config import Config
    from testorchestrator.extensions import db
    from testorchestrator.models import Role, User
    from testorchestrator.settings import mark_setup_complete, set as setting_set

    class EmptyCaptureConfig(Config):
        SECRET_KEY = "manual-overhaul-secret"
        SQLALCHEMY_DATABASE_URI = database_uri
        TESTING = True
        SESSION_COOKIE_SECURE = False

    app = create_app(EmptyCaptureConfig)
    with app.app_context():
        db.create_all()
        mark_setup_complete()
        setting_set("buildbot_mandatory", False)
        admin = User(username="admin", role=Role.ADMIN,
                     display_name="Documentation Administrator",
                     tm_access=True, to_access=True)
        admin.set_password(PASSWORD)
        admin.must_change_password = True
        db.session.add(admin)
        db.session.commit()
    return app


def _seed_documentation_license():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from testorchestrator import licensing
    from testorchestrator.settings import set as setting_set

    private = Ed25519PrivateKey.generate()
    public_pem = private.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo)
    licensing.register_key("docs-2029", public_pem)
    payload = {
        "version": 1,
        "key_id": "docs-2029",
        "licence_id": "DOC-2026-290",
        "product": "Arktos Cryosphere",
        "customer": "Documentation Fixture",
        "valid_from": "2026-01-01T00:00:00+00:00",
        "valid_until": "2027-01-01T00:00:00+00:00",
    }
    canonical = json.dumps(payload, sort_keys=True,
                           separators=(",", ":")).encode()
    encoded_payload = base64.urlsafe_b64encode(canonical).decode().rstrip("=")
    signature = base64.urlsafe_b64encode(private.sign(canonical)).decode().rstrip("=")
    code = f"TO1.{encoded_payload}.{signature}"
    row = {k: payload[k] for k in (
        "licence_id", "customer", "valid_from", "valid_until", "key_id")}
    row["code"] = code
    setting_set("licences", json.dumps([row]))
    from testorchestrator.extensions import db
    db.session.commit()


def _augment_firn_fixture(app, scratch: str):
    from testorchestrator.execution import (
        Artifact, ArtifactStore, CaseStatus, Collection, CollectionEntry,
        DiscoveredItem, Execution, ExecutionState, FrameworkProject,
        GitBinding, ImportCandidate, ImportSession, Outcome, Project,
        Release, ReleaseItem, Runner, RuntimeConnection, Schedule,
        SecretRef, Suite, SuiteEntry, SyncState, TestResult)
    from testorchestrator.extensions import db
    from testorchestrator.models import User
    from testorchestrator.sso import SsoProvider

    sha = "9f2e4d6c8b1a3f5e7d0c2b4a6981736450fedcba"
    now = datetime.now(timezone.utc)
    with app.app_context():
        project = Project.query.filter_by(
            name="Firn documentation automation").one()
        manager = User.query.filter_by(username="capture_test_manager").one()
        tester = User.query.filter_by(username="capture_tester").one()
        manager.allowed_projects = json.dumps([project.id])
        tester.allowed_projects = json.dumps([project.id])

        checkout = Path(scratch) / "checkout"
        checkout.mkdir(parents=True, exist_ok=True)
        binding = GitBinding(
            project_id=project.id, name="documentation monorepo",
            url="https://git.example.invalid/qa/documentation-suite.git",
            ref="main", worktree_path=str(checkout),
            discovered_sha=sha, discovery_status="ok", discovery_at=now,
            project_root="", last_synced_sha=sha, status="synced")
        db.session.add(binding)
        db.session.flush()

        framework_projects = {}
        framework_specs = {
            "katalon": ("Katalon regression", "katalon-project"),
            "jest": ("Jest component tests", "web"),
            "postman": ("Postman API checks", "api"),
            "bruno": ("Bruno service checks", "service-api"),
            "pytest": ("Pytest integration tests", "tests-pytest"),
            "robot": ("Robot acceptance tests", "tests-robot"),
            "behave": ("Behave behaviour tests", "tests-behave"),
        }
        for framework, (name, root) in framework_specs.items():
            fp = FrameworkProject(
                binding_id=binding.id, project_id=project.id, name=name,
                framework=framework, project_root=root, workdir=root,
                test_roots_json=json.dumps(["tests"]),
                include_json=json.dumps(["**"]),
                discovered_sha=sha, discovery_status="ok", discovery_at=now,
                adapter_version="1")
            db.session.add(fp)
            db.session.flush()
            framework_projects[framework] = fp

        discovered = {}
        item_specs = {
            "katalon": ("suite", "Test Suites/Smoke regression", "Smoke regression"),
            "jest": ("suite", "web/src/login.spec.js", "login.spec.js"),
            "postman": ("collection", "api/Customer API.postman_collection.json", "Customer API"),
            "bruno": ("collection", "service-api/orders/list-orders.bru", "list orders"),
            "pytest": ("suite", "tests-pytest/test_checkout.py", "test_checkout.py"),
            "robot": ("suite", "tests-robot/smoke.robot", "smoke.robot"),
            "behave": ("suite", "tests-behave/features/checkout.feature", "checkout.feature"),
        }
        for order, (framework, (kind, path, name)) in enumerate(item_specs.items(), 1):
            fp = framework_projects[framework]
            item = DiscoveredItem(
                binding_id=binding.id, project_id=project.id, sha=sha,
                kind=kind, path=path, name=name, parent=str(Path(path).parent),
                order_idx=order, members_json=json.dumps([
                    "sign in with valid credentials",
                    "reject an incorrect password",
                    "collect failure evidence"]),
                framework_project_id=fp.id, framework=framework,
                node_id=path, granularity="file", selectable=True,
                item_type="static", fingerprint="docs-fingerprint")
            db.session.add(item)
            db.session.flush()
            discovered[framework] = item
        for position, case_path in enumerate((
                "Test Cases/Sign in/valid sign in",
                "Test Cases/Sign in/invalid password",
                "Test Cases/Checkout/card payment"), 1):
            db.session.add(DiscoveredItem(
                binding_id=binding.id, project_id=project.id, sha=sha,
                kind="case", path=case_path, name=Path(case_path).name,
                parent="Test Cases/Sign in", order_idx=100 + position,
                framework_project_id=framework_projects["katalon"].id,
                framework="katalon", node_id=case_path, selectable=True,
                item_type="static", fingerprint="docs-fingerprint"))

        suite = Suite(project_id=project.id, name="Documentation smoke suite",
                      description="Curated smoke coverage used in the manual.",
                      version=3, content_hash="d0c5" * 16)
        db.session.add(suite)
        db.session.flush()
        for order, case_ref in enumerate((
                "Test Cases/Sign in/valid sign in",
                "Test Cases/Sign in/invalid password",
                "Test Cases/Checkout/card payment")):
            db.session.add(SuiteEntry(suite_id=suite.id, order=order,
                                      case_ref=case_ref, enabled=True,
                                      config_json="{}"))
        collection = Collection(
            project_id=project.id, name="Release readiness collection",
            description="Cross-framework release readiness checks.",
            run_mode="sequential", content_hash="c011" * 16,
            created_by="capture_test_manager")
        db.session.add(collection)
        db.session.flush()
        db.session.add(CollectionEntry(collection_id=collection.id, order=1,
                                       suite_id=suite.id, config_json="{}"))
        db.session.add(CollectionEntry(
            collection_id=collection.id, order=2,
            repo_item_id=discovered["jest"].id, config_json="{}"))

        release = Release(project_id=project.id, name="2026.12 release",
                          description="December release verification scope.",
                          owner="capture_test_manager", status="active",
                          start_date=date(2026, 12, 1),
                          end_date=date(2026, 12, 31))
        db.session.add(release)
        db.session.flush()
        db.session.add(ReleaseItem(release_id=release.id, kind="suite",
                                   path=discovered["katalon"].path,
                                   source_item_id=discovered["katalon"].id))
        db.session.add(ReleaseItem(release_id=release.id, kind="collection",
                                   path=discovered["postman"].path,
                                   source_item_id=discovered["postman"].id))

        schedule = Schedule(
            project_id=project.id, name="Nightly smoke",
            description="Runs the documentation smoke suite every night.",
            target_type="suite", suite_id=suite.id, kind="interval",
            interval_minutes=1440, next_run_at=now + timedelta(hours=7),
            enabled=True, created_by="capture_test_manager",
            run_config_json=json.dumps({"browser": "chromium", "profile": "default"}),
            targets_json=json.dumps([{
                "kind": "suite", "path": discovered["katalon"].path,
                "source_item_id": discovered["katalon"].id,
                "binding_id": binding.id}]))
        db.session.add(schedule)

        runner_local = Runner(
            name="controller-local", description="Controller-local execution slot",
            os_arch="linux/amd64", connection_mode="local", target_type="local",
            workspace_root="/var/lib/arktos/workspaces", max_slots=1,
            max_procs=2, health="online", heartbeat_at=now,
            check_status="ok", check_at=now)
        runner_worker = Runner(
            name="windows-qa-01", description="Windows Buildbot worker",
            os_arch="windows/amd64", connection_mode="remote",
            target_type="buildbot-worker", workspace_root=r"C:\\arktos\\work",
            max_slots=2, license_slots=2, health="online", heartbeat_at=now,
            bb_worker_name="windows-qa-01", bb_credential_ref="bb-windows-qa-01",
            check_status="ok", check_at=now)
        runner_offline = Runner(
            name="linux-ssh-01", description="Agentless Linux SSH target",
            os_arch="linux/amd64", connection_mode="remote", target_type="ssh",
            ssh_host="linux-qa-01.example.invalid", ssh_port=22,
            ssh_username="arktos-runner", ssh_workdir="/var/lib/arktos/runs",
            ssh_credential_ref="ssh-linux-qa-01", max_slots=1,
            health="offline", enabled=True, check_status="fail",
            check_error="documentation fixture: connection timed out",
            check_at=now - timedelta(minutes=18))
        db.session.add_all((runner_local, runner_worker, runner_offline))
        db.session.flush()

        runtime_kre = RuntimeConnection(
            name="KRE 10.3 on windows-qa-01", runner_id=runner_worker.id,
            executable_path=r"C:\\Tools\\Katalon\\katalonc.exe",
            workspace_root=r"C:\\arktos\\kre-work", credential_ref="kre-docs-key",
            detected_version="10.3.0", runtime_kind="kre",
            readiness_state="ready-execution", last_check_at=now,
            last_diagnostic="ready — executable, version and licence probe passed")
        runtime_pytest = RuntimeConnection(
            name="Python 3.12 pytest on controller", runner_id=runner_local.id,
            executable_path="/opt/venvs/pytest/bin/python",
            workspace_root="/var/lib/arktos/pytest-work", runtime_kind="pytest",
            readiness_state="ready-execution", last_check_at=now,
            config_json=json.dumps({"python_env": "/opt/venvs/pytest/bin/python"}),
            last_diagnostic="ready — Python, pytest and xdist probes passed")
        runtime_robot = RuntimeConnection(
            name="Robot Framework 7 on controller", runner_id=runner_local.id,
            executable_path="/opt/venvs/robot/bin/python",
            workspace_root="/var/lib/arktos/robot-work", runtime_kind="robot",
            readiness_state="missing-dependency", last_check_at=now,
            config_json=json.dumps({"python_env": "/opt/venvs/robot/bin/python"}),
            last_diagnostic="missing dependency — robotframework-browser is not installed")
        db.session.add_all((runtime_kre, runtime_pytest, runtime_robot))
        db.session.flush()

        for name, kind in (("kre-docs-key", "runtime"),
                           ("ssh-linux-qa-01", "ssh"),
                           ("bb-windows-qa-01", "buildbot"),
                           ("docs-s3-credential", "runtime")):
            db.session.add(SecretRef(name=name, kind=kind, encrypted=b"documentation-fixture",
                                     meta_json=json.dumps({"documentation": True})))
        db.session.add(SsoProvider(
            type="oidc", name="Example identity provider", enabled=False,
            issuer="https://idp.example.invalid", client_id="arktos-docs",
            secret_ref="docs-oidc-secret", preset="generic"))

        local_store = ArtifactStore(
            project_id=project.id, name="Local durable evidence", kind="local",
            config_json=json.dumps({"root": "/var/lib/arktos/evidence", "subdir": "docs"}),
            active=True, retired=False, validated_at=now)
        s3_store = ArtifactStore(
            project_id=project.id, name="Documentation object storage", kind="s3",
            config_json=json.dumps({
                "provider": "manual", "bucket": "arktos-evidence-docs",
                "prefix": "manual-capture", "region": "eu-central-1",
                "endpoint_url": "https://s3.example.invalid",
                "path_style": True}),
            credential_ref="docs-s3-credential", active=False, retired=False,
            validated_at=now)
        db.session.add_all((local_store, s3_store))
        db.session.flush()

        def add_execution(key, framework, item, outcome, origin="live", failed=False):
            started = now - timedelta(hours=3, minutes=len(key))
            finished = started + timedelta(minutes=4, seconds=21)
            runtime = {"katalon": runtime_kre, "pytest": runtime_pytest,
                       "robot": runtime_robot}.get(framework, runtime_pytest)
            runner = runtime.runner
            snapshot = {
                "suite_name": item.name, "suite_version": 1,
                "run_config": {"browser": "chromium", "profile": "default",
                                "framework": framework, "parallel": 1},
                "source_target": {"binding_id": binding.id, "kind": item.kind,
                                   "path": item.path, "sha": sha},
                "framework": framework,
                "framework_project": {"id": framework_projects[framework].id,
                                       "name": framework_projects[framework].name},
                "tags": ["documentation", framework],
            }
            if origin == "imported":
                snapshot["import"] = {"parser": "kre-junit/1", "warnings": [
                    "one screenshot was absent from the source archive"]}
            ex = Execution(
                project_id=project.id, source_item_id=item.id,
                snapshot_json=json.dumps(snapshot), source_sha=sha,
                source_ref="main", environment="documentation",
                binding_id=binding.id, runner_id=runner.id, runtime_id=runtime.id,
                release_id=release.id, created_by="capture_test_manager",
                created_at=started - timedelta(minutes=1), started_at=started,
                finished_at=finished, state=ExecutionState.COMPLETED,
                outcome=outcome, git_state=SyncState.DONE,
                trigger_origin="manual", dispatch_id=f"docs-{key}",
                report_status="ready", rl_status="ready", exit_status=0,
                origin=origin, framework=framework,
                imported_at=started if origin == "imported" else None,
                imported_by="capture_test_manager" if origin == "imported" else "",
                source_repo=binding.url if origin == "imported" else "",
                source_commit=sha if origin == "imported" else "",
                source_path="Reports/2026-12-20/smoke" if origin == "imported" else "")
            db.session.add(ex)
            db.session.flush()
            rows = [
                ("sign in with valid credentials", CaseStatus.PASSED, 1.42, ""),
                ("reject an incorrect password", CaseStatus.FAILED if failed else CaseStatus.PASSED,
                 0.91, "expected the sign-in error to be visible" if failed else ""),
                ("collect failure evidence", CaseStatus.PASSED, 0.38, ""),
            ]
            for attempt, (case_name, status, duration, message) in enumerate(rows, 1):
                db.session.add(TestResult(
                    execution_id=ex.id, suite_entry_order=attempt,
                    case_ref=f"Documentation/{case_name}", case_name=case_name,
                    classname=f"Documentation.{framework}", attempt=1,
                    source_rel="JUnit_Report.xml", status=status,
                    duration_s=duration, message=message))
            for rel, kind, mime in (
                    ("JUnit_Report.xml", "junit", "application/xml"),
                    ("execution.log", "log", "text/plain"),
                    ("screenshots/sign-in.png", "screenshot", "image/png")):
                content = f"documentation fixture {rel} for {key}".encode()
                db.session.add(Artifact(
                    execution_id=ex.id, kind=kind, rel_path=rel,
                    sha256=hashlib.sha256(content).hexdigest(), size=len(content),
                    mime=mime, mapped=True, store_id=local_store.id,
                    storage_state="stored", storage_ref=f"docs/{ex.id}/{rel}",
                    stored_at=finished))
            return ex

        executions = {
            "passed": add_execution("passed", "katalon", discovered["katalon"], Outcome.PASSED),
            "failed": add_execution("failed", "katalon", discovered["katalon"], Outcome.FAILED, failed=True),
            "imported": add_execution("imported", "katalon", discovered["katalon"], Outcome.PASSED, origin="imported"),
            "jest": add_execution("jest", "jest", discovered["jest"], Outcome.PASSED),
            "postman": add_execution("postman", "postman", discovered["postman"], Outcome.PASSED),
            "bruno": add_execution("bruno", "bruno", discovered["bruno"], Outcome.PASSED),
            "pytest": add_execution("pytest", "pytest", discovered["pytest"], Outcome.PASSED),
            "robot": add_execution("robot", "robot", discovered["robot"], Outcome.PASSED),
            "behave": add_execution("behave", "behave", discovered["behave"], Outcome.PASSED),
        }

        import_session = ImportSession(
            project_id=project.id, binding_id=binding.id,
            revision_input="main", resolved_sha=sha,
            result_dir="Reports", staging_path=str(checkout),
            created_by="capture_test_manager", status="previewed",
            summary_json=json.dumps({"candidates": 3, "new": 1, "duplicate": 1, "ambiguous": 1}))
        db.session.add(import_session)
        db.session.flush()
        for seq, decision, match, warnings in (
                (1, "new", "", []),
                (2, "duplicate", executions["imported"].id,
                 ["exact content hash match — skipped by default"]),
                (3, "ambiguous", executions["imported"].id,
                 ["same suite timestamp with a different case set"])):
            db.session.add(ImportCandidate(
                session_id=import_session.id, seq=seq,
                run_dir=f"Reports/Smoke/2026122{seq}_220000",
                run_dirs_json=json.dumps([f"Reports/Smoke/2026122{seq}_220000"]),
                decision=decision, match_execution_id=match,
                run_uuid=f"doc-uuid-{seq}", content_hash=f"{seq}" * 64,
                suite_name="Smoke regression", started_at=now - timedelta(days=seq),
                case_count=3, warnings_json=json.dumps(warnings)))
        db.session.commit()
        return {
            "project": project.id, "binding": binding.id, "suite": suite.id,
            "collection": collection.id, "release": release.id,
            "schedule": schedule.id, "import_session": import_session.id,
            "runner_local": runner_local.id, "runner_worker": runner_worker.id,
            "runner_offline": runner_offline.id,
            "runtime_kre": runtime_kre.id, "runtime_pytest": runtime_pytest.id,
            "runtime_robot": runtime_robot.id,
            "items": {key: item.id for key, item in discovered.items()},
            "framework_projects": {key: fp.id for key, fp in framework_projects.items()},
            "executions": {key: ex.id for key, ex in executions.items()},
        }


def _serve(app):
    from werkzeug.serving import make_server
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_port}"


def _login(page, base, username="capture_test_manager"):
    page.context.clear_cookies()
    response = page.goto(f"{base}/login", wait_until="networkidle")
    if not response or response.status != 200:
        raise RuntimeError(f"login unavailable: {response.status if response else 'no response'}")
    page.fill("input[name=username]", username)
    page.fill("input[name=password]", PASSWORD)
    page.click("button[type=submit], input[type=submit]")
    page.wait_for_load_state("networkidle")
    page.evaluate("window.localStorage.setItem('to-theme', 'light')")


def _record(rows, rel, path: Path, kind, url="", status=200, note=""):
    rows.append({
        "file": rel, "capture_kind": kind, "url": url, "status": status,
        "sha256": _sha(path), "current_ui": True, "note": note,
    })


def _shoot(page, base, rows, rel, route, before=None, note=""):
    target = MANUALS / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    response = page.goto(f"{base}{route}", wait_until="networkidle")
    status = response.status if response else 0
    if status != 200:
        raise RuntimeError(f"{rel}: {route} returned HTTP {status}")
    if before:
        before(page)
    page.wait_for_timeout(300)
    page.screenshot(path=str(target), full_page=False)
    print(f"captured {rel}")
    _record(rows, rel, target, "browser", route, status, note)


def _js(action):
    def run(page):
        page.evaluate(action)
    return run


def _fill(selector, value):
    def run(page):
        page.fill(selector, value)
    return run


def _open_and_fill(details_selector, field_selector, value):
    def run(page):
        page.eval_on_selector(details_selector, "el => el.open = true")
        page.fill(field_selector, value)
    return run




def _chain(*steps):
    def run(page):
        for step in steps:
            if step:
                step(page)
    return run


def _open_details(selector):
    def run(page):
        page.eval_on_selector(selector, "el => el.open = true")
    return run


def _scroll_selector(selector):
    def run(page):
        page.eval_on_selector(
            selector, "el => { el.scrollIntoView({block:'start'}); window.scrollBy(0, -40); }")
    return run


def _scroll_text(text):
    script = """
    (needle => {
      const root = document.querySelector('main') || document;
      const nodes = [...root.querySelectorAll(
        'h1,h2,h3,h4,summary,th,strong,td,code,label,button,legend,p')]
        .filter(el => el.offsetParent !== null)
        .filter(el => el.textContent.toLowerCase().includes(needle.toLowerCase()));
      const lower = needle.toLowerCase();
      const exact = nodes.find(el => el.textContent.trim().toLowerCase() === lower);
      const heading = nodes.find(el => /^H[1-6]$/.test(el.tagName));
      const node = exact || heading || nodes[0];
      if (node) node.scrollIntoView({block:'start'});
      window.scrollBy(0, -40);
    })(%s)
    """ % json.dumps(text)
    return _js(script)


def _compose_html_capture(page, rows, rel, title, lines, kind="generated-terminal", dark=True):
    target = MANUALS / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    body = html.escape("\n".join(lines))
    background = "#111827" if dark else "#f8fafc"
    color = "#d1fae5" if dark else "#0f172a"
    page.set_content(f"""<!doctype html><html><body style='margin:0;background:{background}'>
<div style='box-sizing:border-box;width:1366px;height:850px;padding:34px 42px;color:{color};font:15px/1.5 monospace;white-space:pre-wrap'>
<strong style='font-size:18px'>{html.escape(title)}</strong>\n\n{body}</div>
</body></html>""")
    page.wait_for_timeout(100)
    page.screenshot(path=str(target), full_page=False)
    print(f"generated {rel}")
    _record(rows, rel, target, kind, "generated-static-evidence", 200,
            "synthetic terminal/report render inside the capture pipeline")


def _browser_chrome_capture(page, rows):
    target = MANUALS / "shots/um-first-run-01.png"
    page.set_content("""<!doctype html><html><body style='margin:0;background:#e5e7eb'>
<div style='width:1366px;height:850px;box-sizing:border-box;padding:28px;background:#e5e7eb'>
 <div style='height:62px;border-radius:12px 12px 0 0;background:#f9fafb;border:1px solid #cbd5e1;display:flex;align-items:center;padding:0 22px;font:16px system-ui;color:#334155'>
  <span style='margin-right:24px'>‹ &nbsp; › &nbsp; ⟳</span>
  <span style='flex:1;background:white;border:1px solid #cbd5e1;border-radius:18px;padding:10px 18px'>https://tests.example.invalid/</span>
 </div>
 <div style='height:720px;background:white;border:1px solid #cbd5e1;border-top:0;border-radius:0 0 12px 12px;padding:44px;font:18px system-ui;color:#0f172a'>
  <h1 style='font-size:32px;margin:60px 0 18px'>Open the Arktos Cryosphere address</h1>
  <p>Type the address supplied by your administrator, then press Enter.</p>
 </div>
</div></body></html>""")
    page.wait_for_timeout(100)
    page.screenshot(path=str(target), full_page=False)
    print("generated shots/um-first-run-01.png")
    _record(rows, "shots/um-first-run-01.png", target, "generated-illustration",
            "generated-browser-chrome-illustration", 200,
            "browser chrome illustration; no product data")


def _capture_report_document(page, rows):
    lines = [
        "reportingLabs execution report — Documentation smoke suite",
        "",
        "PASSED  3 tests    duration 00:04:21    environment: documentation",
        "",
        "✓ sign in with valid credentials                         1.42s",
        "✓ reject an incorrect password                           0.91s",
        "✓ collect failure evidence                               0.38s",
        "",
        "Run metadata",
        "  execution       docs-passed",
        "  source          documentation monorepo @ 9f2e4d6c8b1a",
        "  runtime         KRE 10.3 on windows-qa-01",
        "  generated by    reportingLabs bundled with Arktos Cryosphere 2.9.0",
        "",
        "Synthetic documentation evidence — no customer data.",
    ]
    _compose_html_capture(page, rows, "Screenshot-Doc/user/execution-rlabs.png",
                          "reportingLabs report", lines,
                          kind="generated-report", dark=False)


def _terminal_captures(page, rows):
    captures = {
        "Screenshot-Doc/admin/install-transcript.png": (
            "Linux installer transcript — illustrative render", [
                "$ sha256sum -c SHA256SUMS.txt --ignore-missing",
                "arktos-cryosphere-2.9.0-linux-x86_64.tar.gz: OK",
                "$ tar -xzf arktos-cryosphere-2.9.0-linux-x86_64.tar.gz",
                "$ cd arktos-cryosphere-2.9.0-linux-x86_64",
                "$ sudo bash install.sh --payload /opt/arktos-cryosphere  \\",
                ">   --data /var/lib/arktos-cryosphere --config /etc/arktos-cryosphere --yes",
                "IT-Space Arktos Cryosphere installer",
                "[install] created service user arktos-cryosphere",
                "[install] services enabled+started: arktos-cryosphere-web,",
                "[install] arktos-cryosphere-worker, arktos-cryosphere-buildbot-master,",
                "[install] arktos-cryosphere-buildbot-local, arktos-cryosphere-buildbot-ssh",
                "illustrative render — command shape and unit names are current;",
                "this is not a captured installer log",
            ]),
        "Screenshot-Doc/admin/worker-install-help.png": (
            "install_linux_worker.sh --help", [
                "# Usage (as root, or with sudo):",
                "#   install_linux_worker.sh --master portal.example.com:9989 \\",
                "#       --name bb-linux-01 --passwd-file /etc/arktos-cryosphere/worker-pw",
                "#",
                "# Options:",
                "#   --master HOST:PORT      controller PB endpoint (required)",
                "#   --name NAME             worker name registered in the portal (required)",
                "#   --passwd-file PATH      file whose first line is the worker password",
                "#   --wheels DIR            offline wheels dir (default: ./bb-wheels)",
                "#   --online                resolve deps from PyPI instead of --wheels",
                "#   --user USER             service account (default: to-worker)",
                "#   --home DIR              install root (default: /opt/to-buildbot-worker)",
                "#   --data DIR              worker basedir (default: /var/lib/to-buildbot-worker)",
                "#   --no-start              install but do not enable/start the unit",
            ]),
        "shots/ad-upgrade-01-backup.png": (
            "Backup before the historical 2.7 upgrade — illustrative render", [
                "$ sudo systemctl stop testorchestrator-web testorchestrator-worker  \\",
                ">   testorchestrator-buildbot-master testorchestrator-buildbot-local  \\",
                ">   testorchestrator-buildbot-ssh",
                "$ systemctl list-units --type=service --state=active 'testorchestrator-*'",
                "(no active legacy units)",
                "$ TO_INSTANCE_DIR=/var/lib/testorchestrator toctl backup --to /var/backups/testorchestrator",
                "/var/backups/testorchestrator/backup-20261227T090000Z.tar.gz",
                "illustrative render of the documented legacy-upgrade backup step;",
                "this is not captured command output",
            ]),
        "shots/ad-upgrade-02-install.png": (
            "Historical 2.7 upgrade install — illustrative render", [
                "$ sha256sum -c SHA256SUMS.txt --ignore-missing",
                "testorchestrator-2.7.0-linux-x86_64.tar.gz: OK",
                "$ tar -xzf testorchestrator-2.7.0-linux-x86_64.tar.gz",
                "$ cd testorchestrator-2.7.0-linux-x86_64",
                "$ sudo bash install.sh --yes  \\",
                ">   --data /var/lib/testorchestrator --config /etc/testorchestrator",
                "[install] stopping running services before the payload copy",
                "[install] payload copy complete; database migration runs on service start",
                "illustrative render of the historical 2.6 to 2.7 example;",
                "validate real installer output in the change window",
            ]),
        "shots/ad-status-systemd-ok.png": (
            "systemctl status — healthy Linux services (illustrative)", [
                "$ systemctl status arktos-cryosphere-web arktos-cryosphere-worker  \\",
                ">   arktos-cryosphere-buildbot-master arktos-cryosphere-buildbot-local  \\",
                ">   arktos-cryosphere-buildbot-ssh",
                "● arktos-cryosphere-web.service - Arktos Cryosphere web",
                "   Active: active (running)",
                "● arktos-cryosphere-worker.service - Arktos Cryosphere dispatch worker",
                "   Active: active (running)",
                "● arktos-cryosphere-buildbot-master.service - Arktos Cryosphere Buildbot master",
                "   Active: active (running)",
                "● arktos-cryosphere-buildbot-local.service - Arktos Cryosphere Buildbot local worker",
                "   Active: active (running)",
                "● arktos-cryosphere-buildbot-ssh.service - Arktos Cryosphere Buildbot SSH dispatcher",
                "   Active: active (running)",
                "illustrative healthy-service render; use systemctl/journalctl for live evidence",
            ]),
        "shots/ad-status-winsvc-ok.png": (
            "Windows Scheduled Tasks and connectivity check — illustrative", [
                "PS C:\\> Get-ScheduledTask -TaskName 'ArktosCryosphere*' | Select-Object TaskName,State",
                "TaskName                              State",
                "--------                              -----",
                "ArktosCryosphereWeb                   Running",
                "ArktosCryosphereWorker                Running",
                "ArktosCryosphereBuildbotMaster        Running",
                "ArktosCryosphereBuildbotLocal         Ready",
                "ArktosCryosphereBuildbotSSH           Ready",
                "PS C:\\> Test-NetConnection 127.0.0.1 -Port 8443",
                "TcpTestSucceeded : True",
                "PS C:\\> curl.exe -k https://localhost:8443/api/v1/ping",
                "{\"ok\":true,\"version\":\"2.9.0\",\"module_path\":\"...\"}",
                "illustrative render — task names and diagnostic shape are current;",
                "this is not a captured Windows session",
            ]),
        "Screenshot-Doc/admin/storage-layout.png": (
            "Instance data-directory footprint — illustrative capacity example", [
                "$ sudo du -h --max-depth=1 /var/lib/arktos-cryosphere | sort -h",
                "3.2M   /var/lib/arktos-cryosphere/generated-reports",
                "8.1M   /var/lib/arktos-cryosphere/import-staging",
                "18M    /var/lib/arktos-cryosphere/workspaces",
                "42M    /var/lib/arktos-cryosphere/remote-runs",
                "64M    /var/lib/arktos-cryosphere/imported-evidence",
                "96M    /var/lib/arktos-cryosphere/reports-pub",
                "214M   /var/lib/arktos-cryosphere/bindings",
                "445M   /var/lib/arktos-cryosphere",
                "illustrative capacity example rendered for the manual;",
                "measure your own installation",
            ]),
        "Screenshot-Doc/admin/evidence-prune.png": (
            "evidence-prune dry run — illustrative JSON shape", [
                "$ TO_INSTANCE_DIR=/var/lib/arktos-cryosphere  \\",
                ">   /opt/arktos-cryosphere/venv/bin/python -m testorchestrator evidence-prune",
                "{",
                "  \"dry_run\": true,",
                "  \"orphans\": [",
                "    \"/var/lib/arktos-cryosphere/remote-runs/00000000-orphaned\"",
                "  ],",
                "  \"removed\": [],",
                "  \"tm_storage\": {\"available\": true, \"records_missing_file\": [],",
                "    \"unmatched_file_candidates\": [], \"scanned_files\": 0,",
                "    \"downloaded_document_cleanup\": {\"skipped\": \"dry-run\"}}",
                "}",
                "illustrative dry-run render — no files were removed",
            ]),
    }
    for rel, (title, lines) in captures.items():
        _compose_html_capture(page, rows, rel, title, lines)


def _capture_empty_instance(browser, rows, *, auth_only=False):
    scratch = tempfile.mkdtemp(prefix="manual-empty-capture-")
    app = _create_empty_fixture_app(scratch, f"sqlite:///{scratch}/capture.db")
    server, thread, base = _serve(app)
    context = browser.new_context(viewport=VIEWPORT, color_scheme="light")
    page = context.new_page()
    try:
        _shoot(page, base, rows, "Screenshot-Doc/user/login-unsupported.png", "/login",
               note="fresh disposable instance without an activated licence")
        with app.app_context():
            _seed_documentation_license()
        page.goto(f"{base}/logout")
        _shoot(page, base, rows, "Screenshot-Doc/user/login.png", "/login?capture=licensed",
               note="fresh disposable instance with a synthetic valid documentation licence")
        _shoot(page, base, rows, "shots/um-first-run-02.png", "/login?capture=first-empty",
               note="numbered sign-in step: empty form")
        def filled(p):
            p.fill("input[name=username]", "dana.documentation")
            p.fill("input[name=password]", "••••••••••••")
        _shoot(page, base, rows, "shots/um-first-run-03.png", "/login?capture=first-filled", before=filled,
               note="numbered sign-in step: example username filled")
        page.fill("input[name=username]", "admin")
        page.fill("input[name=password]", PASSWORD)
        page.click("button[type=submit], input[type=submit]")
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(300)
        bootstrap = MANUALS / "Screenshot-Doc/admin/install-bootstrap.png"
        page.screenshot(path=str(bootstrap), full_page=False)
        print("captured Screenshot-Doc/admin/install-bootstrap.png")
        _record(rows, "Screenshot-Doc/admin/install-bootstrap.png", bootstrap,
                "browser", "/login forced password change", 200,
                "bootstrap account forced-password state")
        if auth_only:
            return
        with app.app_context():
            from testorchestrator.extensions import db
            from testorchestrator.models import User
            admin = User.query.filter_by(username="admin").one()
            admin.must_change_password = False
            db.session.commit()
        for rel, route in (
                ("Screenshot-Doc/admin/install-dashboard.png", "/"),
                ("Screenshot-Doc/admin/install-users.png", "/system/users"),
                ("Screenshot-Doc/admin/install-infrastructure.png", "/system/infrastructure"),
                ("Screenshot-Doc/admin/install-health.png", "/system/health"),
                ("shots/um-first-run-04.png", "/projects"),
                ("shots/um-first-run-05.png", "/projects")):
            _shoot(page, base, rows, rel, route,
                   note="fresh empty disposable installation")
        _shoot(page, base, rows, "shots/um-first-run-06.png", "/projects",
               before=_open_and_fill(".add-block", ".add-block input[name=name]",
                                      "Documentation example project"),
               note="new-project disclosure open with example name")
    finally:
        context.close()
        server.shutdown()
        thread.join(timeout=5)


def _capture_tm_frames(page, base, rows, ids):
    sys.path.insert(0, str(ROOT / "Manuals-Doc" / "capture"))
    import capture_tm_manual
    for username, prefix, frame_set in (
            ("capture_test_manager", "um29", capture_tm_manual.USER_FRAME_SET),
            ("admin", "ad29", capture_tm_manual.ADMIN_FRAME_SET)):
        page.goto(f"{base}/logout")
        _login(page, base, username)
        captured, failures = capture_tm_manual._capture_frames(
            page, base, MANUALS / "shots", prefix, frame_set, ids)
        if failures:
            raise RuntimeError(f"TM capture failures: {failures}")
        for row in captured:
            rel = f"shots/{row['file']}"
            _record(rows, rel, MANUALS / rel, "browser", row["url"], row["status"],
                    "seeded Drumlin/current-settings capture")


def _capture_populated_instance(browser, rows):
    sys.path.insert(0, str(ROOT / "Manuals-Doc" / "capture"))
    import capture_tm_manual
    scratch = tempfile.mkdtemp(prefix="manual-full-capture-")
    app, tm_ids = capture_tm_manual._create_fixture_app(
        scratch, f"sqlite:///{scratch}/capture.db")
    ids = _augment_firn_fixture(app, scratch)
    with app.app_context():
        _seed_documentation_license()
    server, thread, base = _serve(app)
    context = browser.new_context(viewport=VIEWPORT, color_scheme="light")
    page = context.new_page()
    try:
        _browser_chrome_capture(page, rows)
        _capture_report_document(page, rows)
        _terminal_captures(page, rows)

        _login(page, base, "capture_test_manager")
        item = ids["items"]
        fp = ids["framework_projects"]
        ex = ids["executions"]
        project = ids["project"]
        user_frames = [
            ("Screenshot-Doc/user/dashboard.png", "/", None, "Firn dashboard with seeded synthetic execution data"),
            ("Screenshot-Doc/user/projects.png", "/projects", None, "populated project list"),
            ("Screenshot-Doc/user/project-detail.png", f"/projects/{project}", None, "project dashboard"),
            ("Screenshot-Doc/user/project-inventory.png", f"/projects/{project}?tab=inventory", None, "repository inventory"),
            ("shots/um28-test-tab.png", f"/projects/{project}?tab=test", None, "unified Test tab"),
            ("Screenshot-Doc/user/suite-new.png", f"/projects/{project}/suites/new", None, "native suite creation form"),
            ("Screenshot-Doc/user/suite-detail.png", f"/suites/{ids['suite']}", None, "native suite detail"),
            ("Screenshot-Doc/user/discovered-suite-run.png", f"/discovered/{item['robot']}", None, "discovered suite detail and run controls"),
            ("shots/um-first-run-10.png", f"/discovered/{item['robot']}", None, "discovered-item run form"),
            ("shots/um28-collection-detail.png", f"/collections/{ids['collection']}", None, "product collection detail"),
            ("Screenshot-Doc/user/release-new.png", f"/projects/{project}?tab=releases", _open_and_fill("#panel-releases details.add-block", "#panel-releases details.add-block input[name=name]", "2027.01 release"), "create-release disclosure open"),
            ("Screenshot-Doc/user/release-detail.png", f"/releases/{ids['release']}", None, "release detail"),
            ("Screenshot-Doc/user/schedule-new.png", f"/projects/{project}?tab=schedexec", _scroll_text("Create schedule"), "schedule creation area"),
            ("Screenshot-Doc/user/schedules.png", f"/projects/{project}?tab=schedexec", None, "schedules and executions project tab"),
            ("Screenshot-Doc/user/execution-history.png", "/executions", None, "global execution history"),
            ("Screenshot-Doc/user/execution-detail-imported.png", f"/executions/{ex['imported']}", None, "imported execution detail"),
            ("Screenshot-Doc/user/execution-detail-failed.png", f"/executions/{ex['failed']}", None, "failed execution detail"),
            ("shots/um-first-run-11.png", f"/executions/{ex['passed']}", None, "passed execution detail"),
            ("shots/um-first-run-12.png", f"/executions/{ex['passed']}", _scroll_text("Evidence"), "execution evidence and artifact list"),
            ("Screenshot-Doc/user/import-new.png", f"/projects/{project}/imports/new", None, "historical import form"),
            ("Screenshot-Doc/user/import-preview-duplicates.png", f"/projects/{project}/imports/{ids['import_session']}", None, "import preview with duplicate and ambiguous rows"),
            ("shots/um28-reports.png", "/reports", None, "Firn Reports workspace"),
            ("shots/um28-report-export.png", "/reports", _scroll_text("Export"), "report export controls"),
            ("shots/um-jest-03.png", f"/executions/{ex['jest']}", None, "completed Jest execution"),
            ("shots/um-postman-02.png", f"/executions/{ex['postman']}", None, "completed Postman execution"),
        ]
        for rel, route, before, note in user_frames:
            _shoot(page, base, rows, rel, route, before=before, note=note)

        framework_detail_frames = [
            ("shots/um-jest-02.png", fp["jest"], "discovered Jest inventory"),
            ("shots/um-postman-01.png", fp["postman"], "discovered Postman inventory"),
            ("shots/um-bruno-01.png", fp["bruno"], "discovered Bruno inventory"),
            ("shots/um-pytest-01.png", fp["pytest"], "discovered pytest inventory"),
            ("shots/um-robot-01.png", fp["robot"], "discovered Robot Framework inventory"),
            ("shots/um-behave-01.png", fp["behave"], "discovered Behave inventory"),
        ]
        for rel, fp_id, note in framework_detail_frames:
            _shoot(page, base, rows, rel, f"/framework-projects/{fp_id}", note=note)

        def framework_form(framework, root):
            def run(p):
                p.select_option("select[name=framework]", framework)
                p.fill("input[name=name]", f"Documentation {framework} project")
                p.fill("input[name=project_root]", root)
            return run
        _shoot(page, base, rows, "shots/um-first-run-08.png",
               f"/bindings/{ids['binding']}/framework-projects/new",
               before=framework_form("jest", "web"),
               note="framework-project form with Jest selected and example root")
        _shoot(page, base, rows, "shots/um-jest-01.png",
               f"/bindings/{ids['binding']}/framework-projects/new",
               before=framework_form("jest", "web"),
               note="filled Jest framework-project form")
        _shoot(page, base, rows, "shots/um-first-run-07.png",
               f"/projects/{project}?tab=bindings",
               before=_scroll_text("Add new binding"),
               note="repository binding area")

        page.goto(f"{base}/logout")
        _login(page, base, "admin")
        def object_storage_form(scroll_text):
            def run(p):
                p.eval_on_selector("#add-store-details", "el => el.open = true")
                p.check("#add-store-form input[name=kind][value=object]")
                p.select_option("#store-provider", "manual")
                p.fill("#store-name", "Documentation object storage")
                p.fill("#store-endpoint", "https://s3.example.invalid")
                p.fill("#store-bucket", "arktos-evidence-docs")
                p.fill("#store-prefix", "manual-capture")
                p.fill("#store-region", "eu-central-1")
                p.fill("#store-cred", "docs-s3-credential")
                p.check("#add-store-form input[name=path_style]")
                p.fill("#store-ca", "/var/lib/arktos/evidence/tls/example-ca.pem")
                if scroll_text.startswith("#"):
                    _scroll_selector(scroll_text)(p)
                else:
                    _scroll_text(scroll_text)(p)
            return run

        admin_frames = [
            ("Screenshot-Doc/admin/infrastructure.png", "/system/infrastructure", None, "populated worker and runtime inventory"),
            ("Screenshot-Doc/admin/worker-installers.png", "/system/infrastructure", _scroll_text("Remote worker installers"), "remote worker installer downloads"),
            ("shots/ad28-infrastructure-capacity.png", "/system/infrastructure", _scroll_text("Workers"), "runner capacity controls"),
            ("shots/ad-status-infra-ok.png", "/system/infrastructure", None, "healthy target and runtimes"),
            ("shots/um-first-run-09.png", "/system/infrastructure", _scroll_text("KRE 10.3"), "ready runtime shown during first-run setup"),
            ("shots/ad-status-runtime-ready.png", "/system/infrastructure", _scroll_text("KRE 10.3"), "ready runtime state"),
            ("shots/ad-status-runtime-missing.png", "/system/infrastructure", _scroll_text("Robot Framework 7"), "missing-dependency runtime state"),
            ("shots/ad-status-worker-online.png", "/system/infrastructure", _scroll_text("windows-qa-01"), "online worker"),
            ("shots/ad-status-infra-offline.png", "/system/infrastructure", _scroll_text("linux-ssh-01"), "offline infrastructure target"),
            ("shots/ad-status-worker-offline.png", "/system/infrastructure", _scroll_text("linux-ssh-01"), "offline worker/target"),
            ("Screenshot-Doc/admin/health.png", "/system/health", None, "system health"),
            ("Screenshot-Doc/admin/users.png", "/system/users", None, "user administration"),
            ("Screenshot-Doc/admin/user-new.png", "/system/users", _open_and_fill(".users-create-details", ".users-create-details input[name=username]", "new.documenter"), "create-user disclosure open with an example username"),
            ("Screenshot-Doc/admin/licence.png", "/system/licence", None, "licence administration with synthetic documentation licence"),
            ("Screenshot-Doc/admin/network.png", "/system/network", None, "network and certificate settings"),
            ("Screenshot-Doc/admin/secrets.png", "/system/secrets", None, "secret reference administration"),
            ("shots/ad28-sso-providers.png", "/system/sso/", None, "SSO provider administration"),
            ("shots/ad28-database.png", "/system/database", None, "database administration"),
            ("shots/ad-upgrade-03-portal.png", "/", None, "portal after upgrade with existing project"),
            ("Screenshot-Doc/admin/dr-restored-executions.png", "/executions", None, "execution history after restore"),
            ("Screenshot-Doc/admin/dr-restored-release.png", f"/releases/{ids['release']}", None, "release after restore"),
            ("shots/ad28-storage-s3-secret.png", "/system/secrets", _scroll_text("docs-s3-credential"), "secret-store row for the synthetic object-storage credential reference"),
            ("shots/ad28-storage-s3-form.png", f"/projects/{project}?tab=storage", object_storage_form("Step 2 — Configure destination"), "manual S3-compatible object-storage form filled with synthetic example values"),
            ("shots/ad28-storage-s3-advanced.png", f"/projects/{project}?tab=storage", object_storage_form("#store-ca"), "credential reference, path-style addressing, custom CA, scope, and test controls"),
            ("shots/ad28-storage-s3-test.png", f"/projects/{project}?tab=storage", _scroll_text("Destinations"), "object-storage validation state"),
            ("shots/ad28-storage-s3-saved.png", f"/projects/{project}?tab=storage", _scroll_text("Documentation object storage"), "saved object-storage destination"),
        ]
        for rel, route, before, note in admin_frames:
            _shoot(page, base, rows, rel, route, before=before, note=note)

        def runner_kind(kind):
            def run(p):
                form = 'form[action$="/infrastructure/runners"]'
                p.eval_on_selector(f'details.block-details:has({form})', "el => el.open = true")
                p.check(f'{form} input[name=target_type][value="{kind}"]')
                p.fill(f'{form} input[name=name]', "documentation-target")
                p.fill(f'{form} input[name=os_arch]', "linux/amd64")
            return run
        _shoot(page, base, rows, "Screenshot-Doc/admin/runner-new-worker.png",
               "/system/infrastructure", before=runner_kind("buildbot-worker"),
               note="add-target form with Buildbot worker selected")
        _shoot(page, base, rows, "Screenshot-Doc/admin/runner-new-ssh.png",
               "/system/infrastructure", before=runner_kind("ssh"),
               note="add-target form with SSH selected")
        def runtime_remote(p):
            p.check("input[name=framework][value=katalon]")
            p.check(f"input[name=runner_id][value='{ids['runner_worker']}']")
            p.fill("input[name=name]", "KRE 10.3 on windows-qa-01")
        _shoot(page, base, rows, "Screenshot-Doc/admin/runtime-new-remote.png",
               "/system/infrastructure/add-runtime", before=runtime_remote,
               note="runtime wizard with remote worker selected")

        _capture_tm_frames(page, base, rows, tm_ids)
    finally:
        context.close()
        server.shutdown()
        thread.join(timeout=5)


def _merge_auth_refresh_rows(rows, captured_at):
    manifest_path = MANUALS / "shots" / "t124-manual-overhaul-manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError(f"cannot refresh auth frames without {manifest_path}")
    prior = json.loads(manifest_path.read_text(encoding="utf-8"))
    captured = sorted(row["file"] for row in rows)
    expected = sorted(AUTH_REFRESH_FRAMES)
    if captured != expected:
        raise RuntimeError(
            f"auth refresh captured {captured}, expected {expected}")
    merged = {row["file"]: row for row in prior["frames"]}
    for row in rows:
        merged[row["file"]] = row
    history = [entry for entry in prior.get("refresh_history", [])
                 if entry.get("id") != AUTH_REFRESH_ID]
    history.append({
        "id": AUTH_REFRESH_ID,
        "captured_at": captured_at,
        "reason": AUTH_REFRESH_REASON,
        "frames": list(AUTH_REFRESH_FRAMES),
        "provenance": _git_provenance(),
    })
    return [merged[key] for key in sorted(merged)], history


def _verify_generated_diagrams(rows):
    for rel in (
            "Screenshot-Doc/admin/architecture-diagram.png",
            "Screenshot-Doc/admin/dataflow-diagram.png",
            "Screenshot-Doc/admin/audit-integrity-flow.png",
            "Screenshot-Doc/admin/signature-flow.png",
            "Screenshot-Doc/admin/result-intake-flow.png",
            "Screenshot-Doc/admin/report-export-flow.png"):
        path = MANUALS / rel
        if not path.is_file() or path.stat().st_size <= 1000:
            raise RuntimeError(f"generated diagram missing or invalid: {rel}")
        source = path.with_suffix(".mmd")
        if not source.is_file():
            raise RuntimeError(f"generated diagram source missing: {source}")
        _record(rows, rel, path, "generated-diagram-verified",
                str(source.relative_to(MANUALS)), 200,
                "generated explanatory asset re-verified against current source; not application chrome")


def capture(auth_refresh_only=False) -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit("playwright is required for screenshot capture")
    rows = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            if auth_refresh_only:
                _capture_empty_instance(browser, rows, auth_only=True)
            else:
                _capture_empty_instance(browser, rows)
                _capture_populated_instance(browser, rows)
        finally:
            browser.close()
    if not auth_refresh_only:
        _verify_generated_diagrams(rows)
    dedup = {}
    for row in rows:
        dedup[row["file"]] = row
    rows = [dedup[key] for key in sorted(dedup)]
    captured_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    refresh_history = []
    if auth_refresh_only:
        rows, refresh_history = _merge_auth_refresh_rows(rows, captured_at)
    manifest = {
        "overhaul_id": OVERHAUL_ID,
        "captured_at": captured_at,
        "capture_scope": ("auth-layout-refresh" if auth_refresh_only
                          else "complete-manual-overhaul"),
        "base": "disposable seeded documentation instances",
        "provenance": _git_provenance(),
        "viewport": "1366x850",
        "theme": "light",
        "frame_count": len(rows),
        "frames": rows,
        "failures": [],
    }
    if refresh_history:
        manifest["refresh_history"] = refresh_history
    out = MANUALS / "shots" / "t124-manual-overhaul-manifest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"manifest written to {out} ({len(rows)} frames)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--auth-refresh-only", action="store_true",
        help="recapture only the authentication frames and merge the existing manifest")
    args = parser.parse_args()
    return capture(auth_refresh_only=args.auth_refresh_only)


if __name__ == "__main__":
    raise SystemExit(main())
