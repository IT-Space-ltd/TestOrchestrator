import hashlib
import json
import os
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ["TO_INSTANCE_DIR"] = "/home/szefi/to-chart-verify-85c/data"

import sys
sys.path.insert(0, "/home/szefi/Documents/TestOrchestrator")

from testorchestrator import create_app
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, Role, User
from testorchestrator import settings as settings_mod
from testorchestrator.execution import (
    Artifact, CaseStatus, DiscoveredItem, Execution, ExecutionState,
    FrameworkProject, GitBinding, Outcome, Plan, PlanEntry, Project,
    Release, Runner, RuntimeConnection, Schedule, Suite, SuiteEntry,
    TestResult,
)

random.seed(2800)
app = create_app()

CASES = {
    "katalon": [
        "Login with valid credentials", "Reject expired password",
        "Add item to cart", "Apply valid coupon", "Reject expired coupon",
        "Checkout as guest", "Verify order confirmation", "Search product catalog",
    ],
    "pytest": [
        "test_token_refresh", "test_create_customer", "test_payment_authorization",
        "test_refund_flow", "test_rate_limit", "test_audit_event_written",
    ],
    "robot": [
        "Open Account Overview", "Transfer Between Accounts",
        "Validate Balance After Transfer", "Block Card Journey",
    ],
    "playwright": [
        "homepage loads", "user can sign in", "cart badge updates",
        "checkout address validation", "order history pagination",
    ],
    "cypress": [
        "login smoke", "navigation smoke", "profile edit smoke",
        "checkout smoke", "logout smoke",
    ],
}
FRAMEWORKS = ["katalon", "pytest", "robot", "playwright", "cypress"]
USERS = ["Admin", "manager", "tester", "po"]
ENVS = ["qa", "staging", "preprod"]
REFS = ["main", "release/2.8", "develop"]
TRIGGERS = ["manual", "manual", "schedule", "api"]


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def write_artifact(root, ex, rel, body, kind, mime):
    path = root / ex.id
    path.mkdir(parents=True, exist_ok=True)
    fp = path / rel
    fp.parent.mkdir(parents=True, exist_ok=True)
    fp.write_text(body)
    data = fp.read_bytes()
    db.session.add(Artifact(
        execution_id=ex.id, kind=kind, rel_path=rel,
        sha256=hashlib.sha256(data).hexdigest(), size=len(data), mime=mime,
        storage_state="staged"))


with app.app_context():
    if Execution.query.count():
        print("already seeded", Execution.query.count())
        raise SystemExit(0)

    admin = User(username="Admin", display_name="Demo Administrator", role=Role.ADMIN)
    admin.set_password("admin123")
    admin.must_change_password = False
    db.session.add(admin)
    for username, role, display in [
        ("manager", Role.TEST_MANAGER, "Marta Manager"),
        ("tester", Role.TESTER, "Tamas Tester"),
        ("po", Role.PO, "Peter Product Owner"),
    ]:
        u = User(username=username, display_name=display, role=role)
        u.set_password("Demo-Password-2026!")
        db.session.add(u)

    settings_mod.set("setup_completed", True)
    settings_mod.set("external_enabled", True)
    settings_mod.set("advertised_base_url", "https://localhost:8443")
    settings_mod.set("https_port", 8443)
    settings_mod.set("certificate_mode", "local")

    projects = []
    for name, desc in [
        ("WebStore", "Customer-facing webshop regression and release testing"),
        ("Mobile Banking", "Mobile web and service-layer banking journeys"),
        ("API Platform", "Backend API contract and integration testing"),
    ]:
        p = Project(name=name, description=desc)
        db.session.add(p)
        projects.append(p)
    db.session.flush()

    for u in User.query.filter(User.username != "Admin"):
        u.set_assigned_projects([p.id for p in projects[:2]])

    runner = Runner(
        name="demo-linux-runner", description="Synthetic local demo runner",
        connection_mode="local", os_arch="linux-x86_64", workspace_root="/tmp/demo-runs",
        max_slots=4, max_procs=8, health="online", heartbeat_at=datetime.now(timezone.utc),
        enabled=True, target_type="local", tags=json.dumps(["linux", "demo"]),
        capabilities=json.dumps(["katalon", "pytest", "robot", "playwright", "cypress"]))
    db.session.add(runner)
    db.session.flush()

    runtimes = {}
    for kind, exe, version in [
        ("kre", "/opt/katalon/katalonc", "10.4.0"),
        ("pytest", "/opt/robot-venv/bin/pytest", "8.4.2"),
        ("robot", "/opt/robot-venv/bin/robot", "7.3.1"),
        ("playwright", "/usr/bin/npx", "1.56.1"),
        ("cypress", "/usr/bin/npx", "15.7.0"),
    ]:
        rt = RuntimeConnection(
            name=f"Demo {kind} runtime", description="Synthetic demo runtime",
            runner_id=runner.id, transport="local", executable_path=exe,
            workspace_root="/tmp/demo-runs", detected_version=version,
            concurrency=2, enabled=True, runtime_kind=("kre" if kind == "katalon" else kind),
            readiness_state="ready-execution",
            verified_capabilities=json.dumps(["execution", "junit"]),
            last_check_at=datetime.now(timezone.utc),
            last_diagnostic="Synthetic demo runtime — seeded for UI demonstration")
        db.session.add(rt)
        runtimes[kind] = rt
    runtimes["katalon"] = runtimes.pop("kre")
    db.session.flush()

    evidence_root = Path("/home/szefi/to-chart-verify-85c/data/demo-evidence")
    evidence_root.mkdir(parents=True, exist_ok=True)
    total_execs = 0
    total_results = 0

    for pi, project in enumerate(projects):
        binding = GitBinding(
            project_id=project.id, name="demo-repository",
            url="https://git.example.test/demo/%s.git" % project.name.lower().replace(" ", "-"),
            ref="main", report_writable=True, authoring_writable=True,
            status="ok", discovery_status="ok",
            last_synced_sha=sha(project.name)[:40], discovered_sha=sha(project.name)[:40],
            discovery_at=datetime.now(timezone.utc))
        db.session.add(binding)
        db.session.flush()

        fps = {}
        for fw in FRAMEWORKS:
            fp = FrameworkProject(
                binding_id=binding.id, project_id=project.id,
                name=f"{project.name} {fw}", framework=fw,
                project_root=("e2e" if fw in ("playwright", "cypress") else ""),
                test_roots_json=json.dumps(["e2e" if fw in ("playwright", "cypress") else "tests"]),
                discovery_status="ok", discovered_sha=binding.discovered_sha,
                discovery_at=datetime.now(timezone.utc))
            db.session.add(fp)
            fps[fw] = fp
        db.session.flush()

        collections = []
        for fw in FRAMEWORKS:
            for kind, path, name in [
                ("collection", f"Collections/{fw}-smoke", f"{fw.title()} smoke collection"),
                ("suite", f"Suites/{fw}-regression", f"{fw.title()} regression suite"),
            ]:
                item = DiscoveredItem(
                    binding_id=binding.id, project_id=project.id, sha=binding.discovered_sha,
                    kind=kind, path=path, name=name, framework=fw,
                    framework_project_id=fps[fw].id, node_id=path,
                    granularity="file", selectable=True,
                    tags="smoke, regression" if kind == "collection" else "regression")
                db.session.add(item)
                if kind == "collection":
                    collections.append((fw, item))
        suites = []
        for fw in FRAMEWORKS[:3] if pi == 0 else FRAMEWORKS:
            s = Suite(project_id=project.id,
                      name=f"{fw.title()} {'checkout' if pi == 0 else 'core'} regression",
                      description=f"Synthetic {fw} regression suite")
            db.session.add(s)
            db.session.flush()
            for order, case in enumerate(CASES[fw][:5]):
                db.session.add(SuiteEntry(suite_id=s.id, order=order, case_ref=case))
            suites.append((fw, s))

        plan = Plan(project_id=project.id, name=f"{project.name} release verification",
                    description="Synthetic release verification plan", parallelism=2)
        db.session.add(plan)
        db.session.flush()
        for order, (_fw, suite) in enumerate(suites[:3]):
            db.session.add(PlanEntry(plan_id=plan.id, order=order, suite_id=suite.id))

        release = Release(project_id=project.id, name="2.8.0 Demo Release",
                          description="Synthetic release content for dashboard/report demo",
                          owner="manager", status="in-progress", plan_id=plan.id)
        db.session.add(release)
        db.session.flush()

        schedule = Schedule(project_id=project.id, name="Nightly regression",
                            description="Synthetic nightly schedule", target_type="suite",
                            suite_id=suites[0][1].id, kind="interval", interval_minutes=1440,
                            enabled=True, created_by="manager",
                            next_run_at=datetime.now(timezone.utc) + timedelta(hours=8))
        db.session.add(schedule)
        db.session.flush()

        # Roughly three completed terminal executions per day across frameworks,
        # with a small number of active/failed infrastructure rows for realism.
        for day in range(30, -1, -1):
            for slot, (fw, suite) in enumerate(suites):
                if (day + slot + pi) % 2 and day not in (0, 1):
                    continue
                base = datetime.now(timezone.utc) - timedelta(
                    days=day, hours=random.randint(1, 8), minutes=random.randint(0, 59))
                created = base
                started = created + timedelta(minutes=random.randint(1, 12))
                duration = timedelta(minutes=random.randint(4, 28), seconds=random.randint(0, 59))
                finished = started + duration
                failed_run = random.random() < (0.24 if fw != "robot" else 0.16)
                incomplete = (not failed_run and random.random() < 0.05)
                outcome = Outcome.FAILED if failed_run else (Outcome.INCOMPLETE if incomplete else Outcome.PASSED)
                state = ExecutionState.COMPLETED
                if incomplete:
                    state = ExecutionState.CANCELED
                fp = fps[fw]
                tags = "smoke, regression" if slot == 0 else "regression"
                snap = {
                    "suite_id": suite.id,
                    "plan_id": plan.id if slot == 0 else "",
                    "run_config": {"environment": ENVS[(day + slot) % len(ENVS)]},
                    "source_target": {
                        "binding_id": binding.id,
                        "framework_project_id": fp.id,
                        "framework": fw,
                        "kind": "suite",
                        "path": f"Suites/{fw}-regression",
                        "tags": tags,
                    },
                }
                trigger = TRIGGERS[(day + slot + pi) % len(TRIGGERS)]
                ex = Execution(
                    project_id=project.id, suite_id=suite.id,
                    release_id=release.id if day < 14 and slot == 0 else None,
                    binding_id=binding.id, runner_id=runner.id,
                    runtime_id=runtimes[fw].id,
                    created_by=USERS[(day + slot + pi) % len(USERS)],
                    created_at=created, started_at=started, finished_at=finished,
                    state=state, outcome=outcome,
                    schedule_id=schedule.id if trigger == "schedule" else None,
                    trigger_origin=trigger,
                    report_status="ready", rl_status="ready",
                    exit_status=(1 if failed_run else 0),
                    snapshot_json=json.dumps(snap),
                    source_sha=sha(f"{project.id}-{day}-{slot}")[:40],
                    source_ref=REFS[(day + pi) % len(REFS)],
                    environment=ENVS[(day + slot) % len(ENVS)],
                    framework=fw, result_format="junit",
                    content_hash=sha(f"content-{project.id}-{day}-{slot}")[:64],
                    provenance_json=(json.dumps({
                        "system": "github-actions", "job": "nightly-regression",
                        "build_number": str(1000 + day), "attempt": "1",
                        "url": "https://ci.example.test/run/1000",
                    }) if trigger == "api" else ""),
                    report_dir=str(evidence_root / "placeholder"),
                )
                db.session.add(ex)
                db.session.flush()
                ex.report_dir = str(evidence_root / ex.id)
                total_execs += 1

                case_names = CASES[fw]
                for ci, case in enumerate(case_names):
                    if outcome == Outcome.PASSED:
                        status = CaseStatus.PASSED
                        msg = ""
                    elif outcome == Outcome.INCOMPLETE and ci >= 4:
                        status = CaseStatus.SKIPPED
                        msg = "not reached — execution canceled"
                    elif failed_run and ci in (2, 4):
                        status = CaseStatus.FAILED if ci == 2 else CaseStatus.ERROR
                        msg = ("expected HTTP 200, got 500" if ci == 2
                               else "TimeoutError: element not visible after 30s")
                    else:
                        status = CaseStatus.PASSED
                        msg = ""
                    db.session.add(TestResult(
                        execution_id=ex.id, suite_entry_order=ci,
                        case_ref=case, case_name=case, classname=suite.name,
                        status=status, duration_s=round(random.uniform(0.4, 8.5), 2),
                        message=msg))
                    total_results += 1

                junit = """<?xml version='1.0' encoding='utf-8'?>\n<testsuite name='%s' tests='%s' failures='%s'>\n</testsuite>\n""" % (
                    suite.name, len(case_names), 1 if failed_run else 0)
                write_artifact(evidence_root, ex, "Reports/junit/results.xml", junit,
                               "junit", "application/xml")
                write_artifact(evidence_root, ex, "logs/execution.log",
                               "INFO synthetic demo execution\nINFO completed\n",
                               "log", "text/plain")

        # A couple of non-terminal rows so queue/state filters are visibly useful.
        for state, wait in [(ExecutionState.QUEUED, "waiting for runner capacity"),
                            (ExecutionState.RUNNING, "")]:
            ex = Execution(
                project_id=project.id, suite_id=suites[0][1].id,
                binding_id=binding.id, runner_id=runner.id,
                runtime_id=runtimes[FRAMEWORKS[0]].id, created_by="manager",
                created_at=datetime.now(timezone.utc) - timedelta(minutes=15),
                started_at=(datetime.now(timezone.utc) - timedelta(minutes=5)
                            if state == ExecutionState.RUNNING else None),
                state=state, outcome=Outcome.NONE, trigger_origin="manual",
                wait_reason=wait, report_status="pending", rl_status="pending",
                snapshot_json=json.dumps({
                    "suite_id": suites[0][1].id,
                    "source_target": {
                        "binding_id": binding.id,
                        "framework_project_id": fps[FRAMEWORKS[0]].id,
                        "framework": FRAMEWORKS[0], "kind": "suite",
                        "path": f"Suites/{FRAMEWORKS[0]}-regression",
                        "tags": "smoke, regression",
                    },
                }),
                source_sha=sha(project.id + state.value)[:40], source_ref="main",
                environment="qa", framework=FRAMEWORKS[0], result_format="junit")
            db.session.add(ex)
            total_execs += 1

    now = datetime.now(timezone.utc)
    for i, (user, event, detail) in enumerate([
        ("Admin", "setup.completed", "Demo environment initialized"),
        ("manager", "report.export", "execution-summary-csv rows=24 total=24"),
        ("tester", "execution.launch", "manual demo execution"),
        ("Admin", "settings.updated", "network and demo settings"),
    ]):
        db.session.add(AuditEvent(occurred_at=now - timedelta(hours=i + 1),
                                  username=user, event=event, detail=detail))

    db.session.commit()
    print(f"seeded executions={total_execs} results={total_results} users={User.query.count()}")
