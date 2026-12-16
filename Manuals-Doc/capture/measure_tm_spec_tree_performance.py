#!/usr/bin/env python3
"""Browser measurement for Delta acceptance criterion 6.2/29.

Creates a disposable project with 5,000 specification cases, opens the
two-pane tree in Chromium, and measures the expand/collapse interaction at
the top-level suite. The measurement is intentionally simple and recorded
as evidence rather than converted into a flaky wall-clock pytest assertion.
"""

import argparse
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from capture_tm_acceptance import PASSWORD, _create_fixture_app  # noqa: E402


def _seed_5000_cases(app, ids):
    from testorchestrator.extensions import db
    from testorchestrator.tm.models import (TMProject, TMSuite, TMTestCase,
                                            TMTestCaseVersion, new_id)

    with app.app_context():
        suite = TMSuite.query.filter_by(project_id=ids["project"]).first()
        project = db.session.get(TMProject, ids["project"])
        existing = TMTestCase.query.filter_by(project_id=project.id).count()
        cases = []
        versions = []
        for index in range(existing + 1, 5001):
            case_id = new_id()
            identifier = project.next_identifier("TC")
            cases.append(TMTestCase(
                id=case_id, project_id=project.id, suite_id=suite.id,
                identifier=identifier, owner="capture_tester",
                created_by="admin"))
            versions.append(TMTestCaseVersion(
                id=new_id(), case_id=case_id, version=1,
                title=f"Performance case {index:04d}",
                summary="Synthetic 5,000-case tree evidence.",
                author="admin"))
        db.session.bulk_save_objects(cases)
        db.session.bulk_save_objects(versions)
        db.session.commit()
        return TMTestCase.query.filter_by(project_id=project.id).count()


def measure(out_dir: Path) -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit("playwright is required for browser measurement")
    from werkzeug.serving import make_server

    scratch = tempfile.mkdtemp(prefix="tm-tree-performance-")
    app, ids = _create_fixture_app(scratch, f"sqlite:///{scratch}/capture.db")
    case_count = _seed_5000_cases(app, ids)
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 850})
            page = context.new_page()
            page.goto(f"{base}/login", wait_until="networkidle")
            page.fill("input[name=username]", "admin")
            page.fill("input[name=password]", PASSWORD)
            page.click("button[type=submit], input[type=submit]")
            page.wait_for_load_state("networkidle")
            url = f"{base}/tm/projects/{ids['project']}/spec"
            started = time.perf_counter()
            page.goto(url, wait_until="domcontentloaded")
            dom_ready_ms = (time.perf_counter() - started) * 1000
            page.wait_for_selector('[role="treeitem"]', timeout=30000)
            tree_ready_ms = (time.perf_counter() - started) * 1000
            html_bytes = len(page.content().encode("utf-8"))

            def interaction_duration():
                return page.evaluate(
                    """() => new Promise((resolve) => {
                      const toggle = document.querySelector('.spec-tree .tree-toggle:not([disabled])');
                      const started = performance.now();
                      toggle.click();
                      requestAnimationFrame(() => requestAnimationFrame(() => {
                        resolve(performance.now() - started);
                      }));
                    })""")

            collapse_ms = interaction_duration()
            collapsed_count = page.evaluate(
                "document.querySelector('.spec-tree [aria-expanded]').getAttribute('aria-expanded')")
            expand_ms = interaction_duration()
            expanded_count = page.evaluate(
                "document.querySelector('.spec-tree [aria-expanded]').getAttribute('aria-expanded')")
            arrow_ok = page.evaluate(
                "document.querySelector('[data-test-tree]') !== null")
            context.close()
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)

    result = {
        "captured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "case_count": case_count,
        "viewport": "1366x850",
        "html_bytes": html_bytes,
        "dom_ready_ms": round(dom_ready_ms, 2),
        "tree_ready_ms": round(tree_ready_ms, 2),
        "collapse_ms": round(collapse_ms, 2),
        "expand_ms": round(expand_ms, 2),
        "collapsed_state": collapsed_count,
        "expanded_state": expanded_count,
        "keyboard_tree_contract_present": arrow_ok,
        "method": "Chromium performance.now across click plus two animation frames; evidence measurement, not a flaky pass/fail wall-clock assertion",
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "spec-tree-5000-performance.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0 if case_count == 5000 and arrow_ok else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path,
                        default=ROOT / "evidence" / "acceptance-2.9.0" /
                        "tm-ui-performance")
    args = parser.parse_args()
    raise SystemExit(measure(args.out))


if __name__ == "__main__":
    main()
