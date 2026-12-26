#!/usr/bin/env python3
"""Capture the 2.9.0 Test Management manual screenshot set.

The script creates a disposable, seeded documentation instance, serves it
locally with ``make_server`` and captures the exact frames embedded in the
User and Admin manuals.  It is intentionally sequential and uses synthetic
people, projects and credentials only.

Usage:
  .venv/bin/python Manuals-Doc/capture/capture_tm_manual.py
"""

import argparse
import gzip
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PASSWORD = "Documentation-Capture-12345!"
USER_FRAME_SET = (
    ("tm-home", "/tm/home"),
    ("tm-projects", "/tm/projects"),
    ("tm-project-overview", "/tm/projects/{project}"),
    ("tm-specification", "/tm/projects/{project}/spec"),
    ("tm-requirements", "/tm/projects/{project}/requirements"),
    ("tm-plan-detail", "/tm/projects/{project}/plans/{plan}"),
    ("tm-plan-add-cases", "/tm/projects/{project}/plans/{plan}/entries/add"),
    ("tm-execution", "/tm/projects/{project}/plans/{plan}/execute"),
    ("tm-workspace-reports", "/tm/reports"),
    ("tm-project-reports", "/tm/projects/{project}/reports"),
    ("tm-settings-signatures", "/tm/projects/{project}/settings/signatures"),
    ("tm-audit-reviews", "/tm/audit-reviews"),
    ("tm-baselines", "/tm/projects/{project}/baselines"),
    ("tm-xml-exchange", "/tm/projects/{project}/xml-exchange"),
    ("tm-automation-link", "/tm/projects/{project}/links"),
)
ADMIN_FRAME_SET = (
    ("settings-groups", "/system/settings"),
    ("tm-module-settings", "/tm/settings/project-options"),
    ("tm-storage-settings", "/tm/settings/storage"),
    ("tm-audit-review-settings", "/tm/settings/audit-review"),
    ("operational-logs", "/system/logs"),
    ("validation", "/system/validation"),
)


def _create_fixture_app(instance_dir: str, database_uri: str):
    os.environ["TO_INSTANCE_DIR"] = instance_dir
    os.environ.setdefault("TO_SECRET_KEY", "tm-manual-capture-secret")

    sys.path.insert(0, str(ROOT))
    from testorchestrator import create_app, modules
    from testorchestrator.config import Config
    from testorchestrator.execution import Project
    from testorchestrator.extensions import db
    from testorchestrator.logs import emit
    from testorchestrator.models import (AuditException, AuditReview, Role,
                                             User, record_audit)
    from testorchestrator.settings import mark_setup_complete, set as setting_set
    from testorchestrator.tm.baseline_models import TMBaseline
    from testorchestrator.tm.exec_models import (TMExecution, TMResultOrigin,
                                                 TMResultStatus)
    from testorchestrator.tm.link_models import LINK_ACTIVE, TMProjectLink
    from testorchestrator.tm.models import (
        TMBuild, TMPlan, TMPlanEntry, TMPlanStatus, TMProject,
        TMProjectMember, TMRequirement, TMRequirementGroup,
        TMRequirementSpecification, TMRequirementVersion, TMSuite,
        TMTestCase, TMTestCaseVersion)

    class CaptureConfig(Config):
        SECRET_KEY = "tm-manual-capture-secret"
        SQLALCHEMY_DATABASE_URI = database_uri
        TESTING = True
        SESSION_COOKIE_SECURE = False

    app = create_app(CaptureConfig)
    with app.app_context():
        db.create_all()
        mark_setup_complete()
        setting_set("buildbot_mandatory", False)
        modules.set_enabled(modules.MODULE_TM, True, "capture")
        modules.invalidate_cache()

        admin = User(username="admin", role=Role.ADMIN,
                     display_name="Documentation Administrator",
                     tm_access=True, to_access=True)
        admin.set_password(PASSWORD)
        db.session.add(admin)
        manager = User(username="capture_test_manager", role=Role.TEST_MANAGER,
                       display_name="Dana Documentation",
                       tm_access=True, tm_role="test_manager",
                       to_access=True)
        manager.set_password(PASSWORD)
        tester = User(username="capture_tester", role=Role.PO,
                      display_name="Taylor Documentation",
                      tm_access=True, tm_role="tester", to_access=True)
        tester.set_password(PASSWORD)
        db.session.add_all((manager, tester))
        db.session.flush()

        project = TMProject(
            code="DRUM", name="Drumlin documentation",
            description="Synthetic project used only for manual screenshots.",
            owner="capture_test_manager", created_by="capture_test_manager",
            opt_requirements=True, opt_prioritization=True,
            opt_automation=True, opt_platforms=True,
            opt_custom_fields=True, opt_assignments=True,
            opt_issue_tracker=True, opt_inventory=True,
            opt_enforce_dependencies=True, opt_auto_baselines=True)
        db.session.add(project)
        db.session.flush()
        for user in (manager, tester):
            db.session.add(TMProjectMember(
                project_id=project.id, user_id=user.id,
                added_by="capture_test_manager"))

        automation_project = Project(
            name="Firn documentation automation",
            description="Synthetic automation project linked for documentation.")
        db.session.add(automation_project)
        db.session.flush()
        link = TMProjectLink(
            tm_project_id=project.id, to_project_id=automation_project.id,
            active_tm_key=project.id, active_to_key=automation_project.id,
            state=LINK_ACTIVE, created_by="capture_test_manager")
        link.set_settings({})
        db.session.add(link)

        suite = TMSuite(project_id=project.id, name="Release regression",
                        description="Critical end-to-end documentation coverage.",
                        order=1)
        db.session.add(suite)
        db.session.flush()
        cases, versions = [], []
        case_rows = (
            ("Sign in with workspace access", "passed"),
            ("Create a release regression plan", "passed"),
            ("Record a blocked manual result", "failed"),
            ("Export the execution evidence", "not_run"),
        )
        for position, (title, _status) in enumerate(case_rows, 1):
            case = TMTestCase(project_id=project.id, suite_id=suite.id,
                              created_by="capture_test_manager",
                              owner="capture_tester")
            case.identifier = project.next_identifier("TC")
            db.session.add(case)
            db.session.flush()
            version = TMTestCaseVersion(
                case_id=case.id, version=1, title=title,
                summary=f"Confirm that {title.lower()} behaves as documented.",
                preconditions="The disposable documentation instance is seeded.",
                postconditions="No real customer data is present.",
                author="capture_test_manager")
            db.session.add(version)
            db.session.flush()
            cases.append(case)
            versions.append(version)

        spec = TMRequirementSpecification(
            project_id=project.id, title="Documentation requirements",
            scope="Synthetic requirements for screenshot documentation.",
            created_by="capture_test_manager")
        db.session.add(spec)
        db.session.flush()
        group = TMRequirementGroup(project_id=project.id,
                                   specification_id=spec.id,
                                   name="Manual accuracy", order=1)
        db.session.add(group)
        db.session.flush()
        requirement = TMRequirement(
            project_id=project.id, specification_id=spec.id,
            group_id=group.id, created_by="capture_test_manager",
            owner="capture_test_manager")
        requirement.identifier = project.next_identifier("REQ")
        db.session.add(requirement)
        db.session.flush()
        db.session.add(TMRequirementVersion(
            requirement_id=requirement.id, version=1,
            title="Manuals describe the implemented Test Management surface",
            description="Screenshots and procedures match the seeded application.",
            author="capture_test_manager"))

        plan = TMPlan(project_id=project.id,
                      identifier=project.next_identifier("PLAN"),
                      name="2.9.0 documentation regression",
                      status=TMPlanStatus.ACTIVE,
                      created_by="capture_test_manager")
        db.session.add(plan)
        db.session.flush()
        build = TMBuild(plan_id=plan.id, name="2.9.0-docs-build",
                        created_by="capture_test_manager")
        db.session.add(build)
        db.session.flush()
        for position, (case, version) in enumerate(zip(cases, versions), 1):
            db.session.add(TMPlanEntry(plan_id=plan.id, case_id=case.id,
                                       pinned_version_id=version.id,
                                       position=position))
        db.session.flush()
        statuses = (TMResultStatus.PASSED, TMResultStatus.PASSED,
                    TMResultStatus.FAILED)
        notes = ("Seed evidence: sign-in and navigation passed.",
                 "Seed evidence: plan assembly passed.",
                 "Seed evidence: one dependent environment is unavailable.")
        for case, version, status, note in zip(cases, versions, statuses, notes):
            db.session.add(TMExecution(
                plan_id=plan.id, case_id=case.id, build_id=build.id,
                case_version_id=version.id, status=status,
                origin=TMResultOrigin.MANUAL, executor="capture_tester",
                notes=note))
        db.session.flush()

        payload = gzip.compress(json.dumps({
            "kind": "specification", "project": project.code,
            "exact_versions": [
                {"object_type": "case_version", "object_id": versions[0].id,
                 "object_identifier": cases[0].identifier, "object_number": 1},
            ],
        }, sort_keys=True).encode("utf-8"))
        db.session.add(TMBaseline(
            project_id=project.id, kind="specification",
            name="Documentation scope baseline",
            description="Synthetic immutable snapshot for the manual capture.",
            creator="capture_test_manager", payload_blob=payload,
            checksum_sha256=hashlib.sha256(payload).hexdigest(),
            size_bytes=len(payload)))
        db.session.commit()

        # Populate governed evidence screens with realistic synthetic entries.
        audit_rows = []
        for event, detail, object_type, object_id in (
            ("tm.case.created", "DRUM TC-1 created for documentation", "case", cases[0].id),
            ("tm.plan.created", "Documentation regression plan activated", "plan", plan.id),
            ("result.recorded", "Manual result recorded for DRUM TC-1", "execution", plan.id),
            ("settings.changed", "Documentation capture settings seeded", "settings", "tm"),
        ):
            audit_rows.append(record_audit(
                "capture_test_manager", event, detail,
                object_type=object_type, object_id=object_id,
                project_id=project.id, commit=False))
        db.session.commit()
        now = datetime.now(timezone.utc)
        review = AuditReview(
            status="open", scope_start=now - timedelta(days=1),
            scope_end=now + timedelta(minutes=1), project_id=project.id,
            comment="Documentation review scope for the seeded regression evidence.",
            procedure_reference="DOC-PROC-001", entry_count=len(audit_rows),
            created_by_user_id=manager.id,
            created_by="capture_test_manager")
        db.session.add(review)
        db.session.flush()
        db.session.add(AuditException(
            audit_event_id=audit_rows[2].id, review_id=review.id,
            comment="Example follow-up: confirm the documented failed-result evidence before review closure.",
            owner_user_id=manager.id, owner_username="capture_test_manager",
            flagged_by_user_id=manager.id, flagged_by="capture_test_manager"))
        db.session.commit()
        emit("tm-documentation", "Disposable manual-capture instance seeded",
             severity="info", category="system", project_id=None,
             event_code="operational.event")
        emit("tm-documentation", "Synthetic storage health check completed",
             severity="info", category="system", project_id=None,
             event_code="operational.storage_event")

        return app, {"project": project.id, "plan": plan.id,
                     "case": cases[0].id, "requirement": requirement.id}


def _git_provenance():
    try:
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT,
                                       text=True).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--short"],
                                             cwd=ROOT, text=True).strip())
    except Exception:
        return {"head": "unknown", "dirty": True}
    return {"head": head, "dirty": dirty}


def _login(page, base, username):
    response = page.goto(f"{base}/login", wait_until="networkidle")
    if not response or response.status != 200:
        raise RuntimeError(f"login page unavailable for {username}")
    page.fill("input[name=username]", username)
    page.fill("input[name=password]", PASSWORD)
    page.click("button[type=submit], input[type=submit]")
    page.wait_for_load_state("networkidle")
    page.evaluate("window.localStorage.setItem('to-theme', 'light')")


def _capture_frames(page, base, out_dir, prefix, frames, ids):
    rows = []
    failures = []
    for key, pattern in frames:
        path = pattern.format(**ids)
        response = page.goto(f"{base}{path}", wait_until="networkidle")
        status = response.status if response else 0
        page.wait_for_timeout(350)
        filename = f"{prefix}-{key}.png"
        target = out_dir / filename
        if status == 200:
            if key == "settings-groups":
                page.evaluate(
                    "document.querySelector('#settings-section-drumlin')"
                    "?.scrollIntoView({block: 'start'})")
                page.evaluate("window.scrollBy(0, -70)")
                page.wait_for_timeout(150)
            elif key == "validation":
                page.evaluate(
                    "document.querySelector('#validation-pack')"
                    "?.scrollIntoView({block: 'start'})")
                page.evaluate("window.scrollBy(0, -60)")
                page.wait_for_timeout(150)
            page.screenshot(path=str(target), full_page=False)
            rows.append({
                "file": filename, "screen": key, "url": path,
                "status": status,
                "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            })
            print(f"captured {filename}")
        else:
            failures.append({"screen": key, "url": path, "status": status})
            print(f"FAILED {filename}: HTTP {status}")
    return rows, failures


def capture(out_dir: Path) -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit("playwright is required for screenshot capture")
    from werkzeug.serving import make_server

    scratch = tempfile.mkdtemp(prefix="tm-manual-capture-")
    app, ids = _create_fixture_app(scratch, f"sqlite:///{scratch}/capture.db")
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    out_dir.mkdir(parents=True, exist_ok=True)
    frames = []
    failures = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            for username, prefix, frame_set in (
                ("capture_test_manager", "um29", USER_FRAME_SET),
                ("admin", "ad29", ADMIN_FRAME_SET),
            ):
                context = browser.new_context(
                    viewport={"width": 1366, "height": 850},
                    color_scheme="light")
                page = context.new_page()
                try:
                    _login(page, base, username)
                    rows, errors = _capture_frames(page, base, out_dir,
                                                   prefix, frame_set, ids)
                    frames.extend(rows)
                    failures.extend(errors)
                finally:
                    context.close()
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)

    manifest = {
        "captured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "base": "disposable seeded documentation instance",
        "provenance": _git_provenance(),
        "viewport": "1366x850",
        "theme": "light",
        "frame_count": len(frames),
        "frames": frames,
        "failures": failures,
    }
    (out_dir / "tm-manual-capture-manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"manifest written to {out_dir / 'tm-manual-capture-manifest.json'}")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path,
                        default=ROOT / "Manuals-Doc" / "shots")
    args = parser.parse_args()
    return capture(args.out)


if __name__ == "__main__":
    raise SystemExit(main())
