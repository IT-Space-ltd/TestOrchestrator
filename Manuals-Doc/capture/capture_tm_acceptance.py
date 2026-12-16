#!/usr/bin/env python3
"""Capture the Delta-1/UIX-23d Test Management release screenshot set.

The script builds a disposable synthetic instance, serves it locally, and
uses Chromium/Playwright to capture the principal Test Management screens
for every default TM role in explicit light and dark themes. It is
sequential by design so it can run inside the repository's memory-capped
verification environment.

Usage:
  .venv/bin/python Manuals-Doc/capture/capture_tm_acceptance.py \
      --out evidence/acceptance-2.9.0/tm-ui-screenshots
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PASSWORD = "Acceptance-Review-12345!"
ROLES = ("admin", "test_manager", "test_designer", "tester", "viewer")
THEMES = ("light", "dark")
SCREENS = (
    ("home", "/tm/home"),
    ("projects", "/tm/projects"),
    ("project-overview", "/tm/projects/{project}"),
    ("specification", "/tm/projects/{project}/spec"),
    ("requirements", "/tm/projects/{project}/requirements"),
    ("plan-detail", "/tm/projects/{project}/plans/{plan}"),
    ("execution", "/tm/projects/{project}/plans/{plan}/execute"),
    ("reports", "/tm/projects/{project}/reports"),
)


def _create_fixture_app(instance_dir: str, database_uri: str):
    os.environ["TO_INSTANCE_DIR"] = instance_dir
    os.environ.setdefault("TO_SECRET_KEY", "tm-acceptance-capture-secret")

    sys.path.insert(0, str(ROOT))
    from testorchestrator import create_app, modules
    from testorchestrator.config import Config
    from testorchestrator.extensions import db
    from testorchestrator.models import Role, User
    from testorchestrator.settings import mark_setup_complete, set as setting_set
    from testorchestrator.tm.exec_models import (TMExecution, TMResultOrigin,
                                                 TMResultStatus)
    from testorchestrator.tm.models import (
        TMBuild, TMPlan, TMPlanEntry, TMPlanStatus, TMProject,
        TMProjectMember, TMRequirement, TMRequirementGroup,
        TMRequirementSpecification, TMRequirementVersion, TMSuite,
        TMTestCase, TMTestCaseVersion)

    class CaptureConfig(Config):
        SECRET_KEY = "tm-acceptance-capture-secret"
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

        users = {}
        admin = User(username="admin", role=Role.ADMIN,
                     display_name="Release Reviewer", tm_access=True,
                     to_access=True)
        admin.set_password(PASSWORD)
        db.session.add(admin)
        db.session.flush()
        users["admin"] = admin
        for tm_role in ROLES[1:]:
            username = f"capture_{tm_role}"
            user = User(username=username, role=Role.PO,
                        display_name=username.replace("_", " ").title(),
                        tm_access=True, tm_role=tm_role, to_access=True)
            user.set_password(PASSWORD)
            db.session.add(user)
            db.session.flush()
            users[tm_role] = user

        project = TMProject(code="CAP", name="Capture acceptance",
                            description="Synthetic release-review project.",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.flush()
        for tm_role, user in users.items():
            if tm_role != "admin":
                db.session.add(TMProjectMember(project_id=project.id,
                                               user_id=user.id,
                                               added_by="admin"))

        suite = TMSuite(project_id=project.id, name="Release regression",
                        description="Critical release coverage.", order=1)
        db.session.add(suite)
        db.session.flush()
        cases = []
        versions = []
        for position, title in enumerate(("Sign in smoke", "Report export"), 1):
            case = TMTestCase(project_id=project.id, suite_id=suite.id,
                              created_by="admin", owner="capture_tester")
            case.identifier = project.next_identifier("TC")
            db.session.add(case)
            db.session.flush()
            version = TMTestCaseVersion(
                case_id=case.id, version=1, title=title,
                summary=f"Validate {title.lower()} for the release.",
                preconditions="A seeded reviewer account exists.",
                postconditions="No persistent test data remains.",
                author="admin")
            db.session.add(version)
            db.session.flush()
            cases.append(case)
            versions.append(version)

        spec = TMRequirementSpecification(
            project_id=project.id, title="Release requirements",
            scope="Synthetic requirements for visual acceptance.",
            created_by="admin")
        db.session.add(spec)
        db.session.flush()
        group = TMRequirementGroup(project_id=project.id,
                                   specification_id=spec.id,
                                   name="Core workflows", order=1)
        db.session.add(group)
        db.session.flush()
        req = TMRequirement(project_id=project.id, specification_id=spec.id,
                            group_id=group.id, created_by="admin",
                            owner="capture_test_manager")
        req.identifier = project.next_identifier("REQ")
        db.session.add(req)
        db.session.flush()
        db.session.add(TMRequirementVersion(
            requirement_id=req.id, version=1,
            title="Reviewers can inspect release evidence",
            description="The release review exposes role and theme evidence.",
            author="admin"))

        plan = TMPlan(project_id=project.id,
                      identifier=project.next_identifier("PLAN"),
                      name="2.9.0 release regression",
                      status=TMPlanStatus.ACTIVE, created_by="admin")
        db.session.add(plan)
        db.session.flush()
        build = TMBuild(plan_id=plan.id, name="2.9.0-rc1", created_by="admin")
        db.session.add(build)
        for position, (case, version) in enumerate(zip(cases, versions), 1):
            db.session.add(TMPlanEntry(plan_id=plan.id, case_id=case.id,
                                       pinned_version_id=version.id,
                                       position=position))
        db.session.flush()
        db.session.add(TMExecution(
            plan_id=plan.id, case_id=cases[0].id, build_id=build.id,
            case_version_id=versions[0].id, status=TMResultStatus.PASSED,
            origin=TMResultOrigin.MANUAL, executor="capture_tester",
            notes="Seeded passing release evidence."))
        db.session.commit()
        return app, {"project": project.id, "plan": plan.id,
                     "case": cases[0].id, "requirement": req.id}


def _git_provenance():
    try:
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT,
                                       text=True).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--short"],
                                             cwd=ROOT, text=True).strip())
    except Exception:
        return {"head": "unknown", "dirty": True}
    return {"head": head, "dirty": dirty}


def capture(out_dir: Path) -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit("playwright is required for screenshot capture")
    from werkzeug.serving import make_server

    scratch = tempfile.mkdtemp(prefix="tm-acceptance-capture-")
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
            for role in ROLES:
                username = "admin" if role == "admin" else f"capture_{role}"
                context = browser.new_context(
                    viewport={"width": 1366, "height": 850},
                    color_scheme="light")
                page = context.new_page()
                response = page.goto(f"{base}/login", wait_until="networkidle")
                if not response or response.status != 200:
                    failures.append({"role": role, "screen": "login",
                                     "status": response.status if response else None})
                    context.close()
                    continue
                page.fill("input[name=username]", username)
                page.fill("input[name=password]", PASSWORD)
                page.click("button[type=submit], input[type=submit]")
                page.wait_for_load_state("networkidle")

                for theme in THEMES:
                    page.evaluate(
                        "(theme) => window.localStorage.setItem('to-theme', theme)",
                        theme)
                    for screen, pattern in SCREENS:
                        path = pattern.format(**ids)
                        response = page.goto(f"{base}{path}",
                                             wait_until="networkidle")
                        status = response.status if response else 0
                        page.wait_for_timeout(250)
                        applied = page.evaluate(
                            "document.documentElement.dataset.theme")
                        name = f"tm-{role}-{theme}-{screen}.png"
                        target = out_dir / name
                        if status == 200 and applied == theme:
                            page.screenshot(path=str(target), full_page=False)
                            digest = hashlib.sha256(target.read_bytes()).hexdigest()
                            frames.append({
                                "file": name, "role": role, "theme": theme,
                                "screen": screen, "url": path, "status": status,
                                "sha256": digest,
                            })
                            print(f"captured {name}")
                        else:
                            failures.append({
                                "role": role, "theme": theme, "screen": screen,
                                "url": path, "status": status,
                                "applied_theme": applied,
                            })
                            print(f"FAILED {role}/{theme}/{screen}: "
                                  f"status={status} theme={applied}")
                context.close()
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)

    manifest = {
        "captured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "base": "disposable local Flask instance",
        "provenance": _git_provenance(),
        "viewport": "1366x850",
        "roles": list(ROLES),
        "themes": list(THEMES),
        "screens": [screen for screen, _pattern in SCREENS],
        "expected_frames": len(ROLES) * len(THEMES) * len(SCREENS),
        "frame_count": len(frames),
        "frames": frames,
        "failures": failures,
    }
    (out_dir / "capture-manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8")
    lines = [
        "# Test Management 2.9.0 UI acceptance screenshots",
        "",
        f"Captured: `{manifest['captured_at']}` from a disposable synthetic instance.",
        f"Git provenance: `{manifest['provenance']['head']}`"
        + (" (dirty working tree)" if manifest["provenance"]["dirty"] else ""),
        f"Viewport: `{manifest['viewport']}`; roles: {', '.join(ROLES)}; themes: {', '.join(THEMES)}.",
        "",
        "| Role | Theme | Screen | File | SHA-256 |",
        "|---|---|---|---|---|"
    ]
    for frame in frames:
        lines.append(
            f"| {frame['role']} | {frame['theme']} | {frame['screen']} "
            f"| `{frame['file']}` | `{frame['sha256'][:16]}` |")
    if failures:
        lines.extend(["", "## Failures", "", "```json",
                      json.dumps(failures, indent=2), "```"])
    (out_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"manifest written: {out_dir / 'capture-manifest.json'}")
    if len(frames) != manifest["expected_frames"] or failures:
        print(f"capture incomplete: {len(frames)}/{manifest['expected_frames']} frames")
        return 1
    print(f"capture complete: {len(frames)} frames")
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path,
                        default=ROOT / "evidence" / "acceptance-2.9.0" /
                        "tm-ui-screenshots")
    args = parser.parse_args()
    raise SystemExit(capture(args.out))


if __name__ == "__main__":
    main()
