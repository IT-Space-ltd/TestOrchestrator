#!/usr/bin/env python3
"""Rebuild the manual screenshot index from the T124 capture manifest."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANUALS = ROOT / "Manuals-Doc"
MANIFEST = MANUALS / "shots" / "t124-manual-overhaul-manifest.json"
OUT = MANUALS / "Screenshot-Doc" / "Screenshot-Index.md"

DESCRIPTIONS = {
    "Screenshot-Doc/user/login.png": "Current split-panel sign-in page with a valid synthetic documentation licence",
    "Screenshot-Doc/user/login-unsupported.png": "Current sign-in page with no application licence; the unsupported-version notice is informational and the form remains usable",
    "Screenshot-Doc/user/dashboard.png": "Arktos Firn dashboard with live tiles, project health, outcome counts, schedules, and charts",
    "Screenshot-Doc/user/projects.png": "Project list as a Test Manager, including search, project cards, activity, and creation/edit controls",
    "Screenshot-Doc/user/project-detail.png": "Project dashboard tab with the Arktos Drumlin link card, project navigation tabs, execution metrics, and trend chart",
    "Screenshot-Doc/user/project-inventory.png": "Project inventory tab with framework-aware discovered suites, collections, paths, and item metadata",
    "Screenshot-Doc/user/discovered-suite-run.png": "Discovered source-item detail and complete Run form, including worker/runtime, browser, parallelism, retry, and timeout controls",
    "Screenshot-Doc/user/suite-new.png": "Native suite editor with name, description, source binding, and two-panel case selector",
    "Screenshot-Doc/user/suite-detail.png": "Native suite detail with immutable launch context, source pin, entries, and run controls",
    "Screenshot-Doc/user/release-new.png": "Releases tab with the Create release disclosure open",
    "Screenshot-Doc/user/release-detail.png": "Release detail with scope, state, run history, and progress",
    "Screenshot-Doc/user/schedule-new.png": "Schedules-Executions project tab at the schedule creation controls",
    "Screenshot-Doc/user/schedules.png": "Schedules-Executions project tab with schedule state and recent executions",
    "Screenshot-Doc/user/execution-history.png": "Global execution history with filters, origin, state, outcome, and provenance columns",
    "Screenshot-Doc/user/execution-detail-imported.png": "Imported execution detail showing parser/source provenance, results, artifacts, and state",
    "Screenshot-Doc/user/execution-detail-failed.png": "Failed execution detail with a genuine test failure and failure evidence",
    "Screenshot-Doc/user/import-new.png": "Historical-result import start form",
    "Screenshot-Doc/user/import-preview-duplicates.png": "Import preview with new, duplicate, and ambiguous candidate decisions before confirmation",
    "Screenshot-Doc/user/execution-rlabs.png": "Synthetic rendering of a reportingLabs execution report document, not portal chrome",
    "Screenshot-Doc/admin/install-bootstrap.png": "Fresh-install bootstrap account forced to replace its temporary password in the shared split-panel authentication layout",
    "Screenshot-Doc/admin/install-dashboard.png": "Fresh installation dashboard immediately after bootstrap sign-in",
    "Screenshot-Doc/admin/install-users.png": "Fresh installation user administration containing only the bootstrap administrator",
    "Screenshot-Doc/admin/install-infrastructure.png": "Fresh installation Workers & Test Framework Runtimes page before targets are added",
    "Screenshot-Doc/admin/install-health.png": "Fresh installation system-health page",
    "Screenshot-Doc/admin/infrastructure.png": "Populated Workers & Test Framework Runtimes page with local, Buildbot, and SSH targets plus readiness states",
    "Screenshot-Doc/admin/worker-installers.png": "Infrastructure page scrolled to the remote worker installer section; the source-tree instance honestly shows the missing release-artifact warning",
    "Screenshot-Doc/admin/runner-new-worker.png": "Add execution target form with Buildbot worker selected",
    "Screenshot-Doc/admin/runner-new-ssh.png": "Add execution target form with Agentless SSH selected",
    "Screenshot-Doc/admin/runtime-new-remote.png": "Runtime registration wizard with a remote Buildbot worker selected",
    "Screenshot-Doc/admin/health.png": "System health page for a populated installation",
    "Screenshot-Doc/admin/users.png": "User administration with roles, access flags, project access, and account-state controls",
    "Screenshot-Doc/admin/user-new.png": "User administration with the create-user disclosure open and a synthetic example username",
    "Screenshot-Doc/admin/licence.png": "Licence administration with the synthetic documentation licence active",
    "Screenshot-Doc/admin/network.png": "Network and certificate settings",
    "Screenshot-Doc/admin/secrets.png": "Secret reference administration; values are never displayed",
    "Screenshot-Doc/admin/dr-restored-executions.png": "Execution history representing the restored disaster-recovery state",
    "Screenshot-Doc/admin/dr-restored-release.png": "Release detail representing restored release scope and progress",
}

KIND_LABELS = {
    "browser": "current-build browser capture",
    "generated-terminal": "generated terminal evidence render",
    "generated-report": "generated report evidence render",
    "generated-diagram-verified": "generated asset verified against committed Mermaid source",
    "generated-illustration": "generated visual illustration",
}


def build_index() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    frames = manifest["frames"]
    lines = [
        "# Screenshot Index — Arktos Cryosphere 2.9.0",
        "",
        "## Complete 2.9.0 manual overhaul provenance",
        "",
        "Every image embedded in `User-Manual.md` and `Admin-Manual.md` is listed",
        "below. The complete set was recaptured or regenerated for the 2.9.0",
        "complete manual overhaul on **2026-12-27**; no pre-overhaul UI frame is",
        "embedded in either manual. Scoped refreshes after that overhaul are",
        "listed in the manifest refresh history, while unaffected frames retain",
        "their overhaul capture evidence. Browser frames came from disposable seeded",
        "documentation instances of the current codebase through",
        "`Manuals-Doc/capture/capture_manual_overhaul.py`, using Chromium/",
        "Playwright at 1366×850 in the light theme. Terminal and report frames",
        "and explanatory illustrations are explicit synthetic renders produced by",
        "the same pipeline; they contain no customer output. Fixture users, projects, licence,",
        "credentials, repositories, workers and object-storage values are all",
        "demonstration-only.",
        "",
        f"Capture manifest: `shots/t124-manual-overhaul-manifest.json`",
        f"({manifest['frame_count']} unique embedded assets). Recorded git",
        f"provenance: `{manifest['provenance']['head']}`",
        f"({'dirty working tree' if manifest['provenance']['dirty'] else 'clean working tree'}).",
        f"Latest capture-pipeline run: `{manifest['captured_at']}`",
        f"(`{manifest.get('capture_scope', 'complete-manual-overhaul')}`).",
        "",
        "The scripted completeness check in `tests/test_tm_manual_docs.py` reads",
        "the same manifest, resolves every Markdown image reference in both",
        "manuals, verifies that each file exists, and compares each file's",
        "current SHA-256 with the manifest row. A frame cannot therefore drift",
        "back to an old capture without failing the check.",
        "",
        "A manual sampling pass on 2026-12-27 inspected the rendered licensed",
        "and unlicensed sign-in frames, populated Workers & Test Framework",
        "Runtimes frame, Firn project-dashboard frame, execution evidence list,",
        "create-user disclosure, and object-storage form against the live seeded",
        "application pages. The sample confirmed the current split-panel sign-in",
        "presentation and licence-notice difference, current settings",
        "breadcrumb/sidebar/workspace switcher, runtime/worker terminology,",
        "project tabs, Drumlin link card, dashboard counters, Evidence table,",
        "current user-creation controls, and current storage-provider controls.",
        "The scripted hash check remains the exhaustive control; the sampling",
        "pass is a human visual check, not a substitute for it.",
        "A follow-up geometry pass on 2026-12-28 found the authentication inputs",
        "visually colliding with the curved branding boundary. The shared",
        "authentication layout was corrected, the affected frames refreshed, and",
        "the browser regression suite now measures that boundary directly.",
        "",
        "Unembedded historical image files, if still present in the repository,",
        "are retired documentation artifacts. They are not provenance for the",
        "2.9.0 manuals and must not be re-embedded without a fresh capture and",
        "a new manifest row.",
        "",
        "The architecture and flow PNGs are generated explanatory assets, not",
        "application UI captures. They remain tied to their committed `.mmd`",
        "sources and were re-verified during the overhaul. They are rendered",
        "with the Mermaid 10.9.5 browser bundle and headless Chromium/",
        "Playwright.",
        "",
    ]
    refresh_history = manifest.get("refresh_history", [])
    if refresh_history:
        lines.extend(["### Scoped refresh history", ""])
        for refresh in refresh_history:
            frame_count = len(refresh.get("frames", []))
            lines.append(
                f"- `{refresh['captured_at']}` `{refresh['id']}`: refreshed "
                f"{frame_count} frame(s) — {refresh['reason']}.")
        lines.append("")
    lines.extend([
        "| File | Shows | Capture type | SHA-256 |",
        "|---|---|---|---|",
    ])
    for row in frames:
        rel = row["file"]
        desc = DESCRIPTIONS.get(rel) or row.get("note") or "Current 2.9.0 documentation asset"
        kind = KIND_LABELS[row["capture_kind"]]
        file_cell = f"`{rel}`"
        if row["capture_kind"] == "generated-diagram-verified":
            stem = Path(rel).stem
            file_cell = f"`{stem}.png`"
            desc = (f"{desc} — generated asset, not a UI capture; full path "
                    f"`{rel}`; source `{stem}.mmd`")
        lines.append(f"| {file_cell} | {desc} | {kind} | `{row['sha256']}` |")
    lines.extend([
        "",
        "**Not captured:** destructive production actions, real customer data,",
        "real secrets, or licensed third-party execution. Confirmation-step",
        "reason controls and destructive dialogs are represented in the current",
        "UI captures where they are part of ordinary pages; no procedure in the",
        "manual depends on a stale screenshot of a destructive action.",
        "",
    ])
    OUT.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    if not MANIFEST.is_file():
        raise SystemExit(f"missing capture manifest: {MANIFEST}")
    build_index()
    print(OUT)
