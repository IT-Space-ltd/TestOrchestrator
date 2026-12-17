"""REP-12/REP-13 server-side Link Bridge report aggregation."""

from __future__ import annotations

from ..execution import Execution, TestResult
from ..extensions import db
from .exec_models import (TMExecution, TMResultOrigin, TMResultStatus,
                          effective_execution, execution_order_clause)
from .intake_svc import (_active_case_links, _discovered_for_result,
                         _map_status)
from .link_models import LINK_ACTIVE, TMObjectLink
from .models import (TMMainStatus, TMReqCaseLink, TMRequirement,
                     TMRequirementStatus, TMTestCase)
from .version_adoption import entry_result_needs_retest

NOT_RUN_STATUS = "not run"


def _zero_counts():
    return dict.fromkeys(
        (NOT_RUN_STATUS, "passed", "failed", "blocked", "skipped"), 0)


def _pct(part: int, total: int) -> int:
    return round((part / total) * 100) if total else 0


def _coverage_case_row(case, case_links, to_access):
    latest = TMExecution.query.filter_by(
        case_id=case.id, origin=TMResultOrigin.AUTOMATED).order_by(
        *execution_order_clause(descending=True)).first()
    latest_status = latest.status.value if latest else NOT_RUN_STATUS
    automation_paths = []
    for link in case_links:
        resolved = link.to_object_id
        # Display data stays a live reference; missing counterpart names
        # are represented honestly rather than copied into the report.
        from ..execution import DiscoveredItem
        item = db.session.get(DiscoveredItem, resolved)
        automation_paths.append(item.path if item else "(missing automation)")
    automation_hidden = bool(automation_paths) and not to_access
    if not to_access:
        automation_paths = []
    return {
        "case": case, "linked": bool(case_links),
        "automation_paths": automation_paths,
        "automation_hidden": automation_hidden,
        "latest_status": latest_status,
        "latest_execution": latest,
    }


def automation_coverage_report(project, project_link, user=None) -> dict:
    """REP-12/LNK-27: active automation links over automation-eligible cases."""
    from .link_svc import user_can_access_to_project
    to_access = bool(user is not None and user_can_access_to_project(
        user, project_link.to_project_id))
    cases = TMTestCase.query.filter(
        TMTestCase.project_id == project.id,
        TMTestCase.status != TMMainStatus.OBSOLETE).order_by(
        TMTestCase.identifier).all()
    links = TMObjectLink.query.filter_by(
        project_link_id=project_link.id, kind="case", state=LINK_ACTIVE).all()
    links_by_case = {}
    for link in links:
        links_by_case.setdefault(link.tm_object_id, []).append(link)

    rows = []
    eligible = 0
    covered = 0
    excluded = 0
    status_counts = _zero_counts()
    for case in cases:
        if case.not_automatable:
            excluded += 1
            continue
        eligible += 1
        case_links = links_by_case.get(case.id, [])
        if case_links:
            covered += 1
        row = _coverage_case_row(case, case_links, to_access)
        status_counts[row["latest_status"]] += 1
        rows.append(row)
    percent = _pct(covered, eligible)
    headers = ["identifier", "title", "covered", "automation", "latest automated result"]
    csv_rows = []
    for row in rows:
        version = row["case"].version_row()
        csv_rows.append([
            row["case"].identifier, version.title if version else "",
            "yes" if row["linked"] else "no",
            "; ".join(row["automation_paths"]), row["latest_status"]])
    return {"coverage_rows": rows, "eligible": eligible, "covered": covered,
            "excluded": excluded, "coverage_percent": percent, "to_access": to_access,
            "status_counts": status_counts,
            "headers": headers, "rows": csv_rows}


def _final_automated_results(release, project_link):
    executions = Execution.query.filter(
        Execution.project_id == project_link.to_project_id,
        Execution.release_id == release.id,
        Execution.finished_at.isnot(None),
        Execution.role != "parent").order_by(Execution.finished_at).all()
    grouped = {}
    order = []
    for execution in executions:
        for result in execution.results:
            key = (result.case_ref or "", result.classname or "",
                   result.case_name or "", result.iteration or 0)
            if key not in grouped:
                grouped[key] = []
                order.append(key)
            grouped[key].append((execution, result))
    rows = []
    settings = project_link.settings()
    for key in order:
        # Latest execution finish wins; within one execution the greatest
        # attempt is the effective row (LNK-44).
        execution, result = max(
            grouped[key], key=lambda pair: (
                pair[0].finished_at.timestamp() if pair[0].finished_at else 0,
                pair[1].attempt or 0))
        rows.append({"execution": execution, "result": result,
                     "status": _map_status(result, settings)})
    return rows


def _manual_execution_query(plan, case, build, platform_id):
    query = TMExecution.query.filter_by(
        plan_id=plan.id, case_id=case.id, build_id=build.id,
        origin=TMResultOrigin.MANUAL)
    if platform_id:
        return query.filter_by(platform_id=platform_id)
    return query.filter(TMExecution.platform_id.is_(None))


def _manual_platform_statuses(plan, case, build, platforms, counts, entry=None):
    statuses = []
    combined_statuses = []
    total = 0
    needs_retest = 0
    for platform_id in platforms:
        effective = _manual_execution_query(
            plan, case, build, platform_id).order_by(
            *execution_order_clause(descending=True)).first()
        status = effective.status.value if effective else NOT_RUN_STATUS
        counts[status] += 1
        total += 1
        statuses.append(status)
        if entry is not None and entry_result_needs_retest(
                entry, effective, build):
            needs_retest += 1
        combined = effective_execution(
            plan.id, case.id, build.id, platform_id)
        combined_statuses.append(
            combined.status.value if combined else NOT_RUN_STATUS)
    return statuses, combined_statuses, total, needs_retest


def _worst_status(values):
    return next((status for status in
                 ("failed", "blocked", NOT_RUN_STATUS, "skipped", "passed")
                 if status in values), NOT_RUN_STATUS)


def _manual_case_rows_for_build(plan, build, platforms, counts):
    from .models import TMTestCase
    rows = []
    total = 0
    needs_retest = 0
    for entry in plan.entries:
        if entry.detached:
            continue
        case = db.session.get(TMTestCase, entry.case_id)
        if case is None:
            continue
        statuses, combined_statuses, additions, retest_units = (
            _manual_platform_statuses(
                plan, case, build, platforms, counts, entry=entry))
        total += additions
        needs_retest += retest_units
        rows.append({"case": case, "build": build, "plan": plan,
                     "statuses": statuses,
                     "worst": _worst_status(statuses),
                     "combined_worst": _worst_status(combined_statuses),
                     "needs_retest": retest_units})
    return rows, total, needs_retest


def _manual_counts_for_builds(build_links):
    counts = _zero_counts()
    total = 0
    needs_retest = 0
    builds = []
    case_rows = []
    for link in build_links:
        from .models import TMBuild, TMPlan
        build = db.session.get(TMBuild, link.tm_object_id)
        if build is None:
            continue
        plan = db.session.get(TMPlan, build.plan_id)
        if plan is None:
            continue
        builds.append({"build": build, "plan": plan})
        platforms = [platform.id for platform in plan.platforms] or [None]
        rows, additions, retest_units = _manual_case_rows_for_build(
            plan, build, platforms, counts)
        case_rows.extend(rows)
        total += additions
        needs_retest += retest_units
    return counts, total, builds, case_rows, needs_retest


def _uncovered_requirements(project, case_rows):
    rows = []
    case_status = {}
    for row in case_rows:
        current = case_status.get(row["case"].id)
        status = row.get("combined_worst", row["worst"])
        rank = {"failed": 5, "blocked": 4, NOT_RUN_STATUS: 3, "skipped": 2,
                "passed": 1}
        if current is None or rank.get(status, 0) > rank.get(current, 0):
            case_status[row["case"].id] = status
    requirements = TMRequirement.query.filter_by(project_id=project.id).filter(
        TMRequirement.status != TMRequirementStatus.NOT_TESTABLE).order_by(
        TMRequirement.identifier).all()
    for req in requirements:
        links = TMReqCaseLink.query.filter_by(requirement_id=req.id).all()
        if not links:
            rows.append({"req": req, "reason": "no covering test case"})
            continue
        statuses = [case_status.get(link.case_id, NOT_RUN_STATUS) for link in links]
        if "passed" not in statuses:
            rows.append({"req": req, "reason": "no passed linked case in release scope"})
    return rows


def _verdict(settings, manual_counts, manual_total, automated_counts,
             automated_total):
    manual_pct = _pct(manual_counts["passed"], manual_total)
    automated_pct = _pct(automated_counts["passed"], automated_total)

    def clean(counts, total):
        return total > 0 and counts["passed"] == total

    manual_ready = clean(manual_counts, manual_total)
    automated_ready = clean(automated_counts, automated_total)
    rule = settings.get("verdict_rule", "all_must_pass")
    if rule == "manual_only":
        ready = manual_ready
        reason = "manual verdict only"
    elif rule == "automated_only":
        ready = automated_ready
        reason = "automated verdict only"
    elif rule == "thresholds":
        ready = manual_total > 0 and automated_total > 0 and \
            manual_pct >= int(settings.get("manual_threshold", 100)) and \
            automated_pct >= int(settings.get("automated_threshold", 100))
        reason = (f"manual {manual_pct}% of {settings.get('manual_threshold', 100)}%, "
                  f"automated {automated_pct}% of {settings.get('automated_threshold', 100)}%")
    else:
        ready = manual_ready and automated_ready
        reason = "all manual and automated results must pass"
    return {"ready": ready, "label": "Ready" if ready else "Not ready",
            "reason": reason, "manual_pct": manual_pct,
            "automated_pct": automated_pct,
            "manual_ready": manual_ready, "automated_ready": automated_ready}


def _counted_automated_rows(automated_rows, inventory, linked_by_item):
    automated_counts = _zero_counts()
    automated_only = []
    counted_rows = []
    for row in automated_rows:
        if row["status"] is None:
            continue  # unknown TO statuses intentionally produce no record
        counted_rows.append(row)
        status = row["status"].value
        automated_counts[status] += 1
        item = _discovered_for_result(
            row["execution"], row["result"], inventory)
        if item is None or item.id not in linked_by_item:
            automated_only.append(row)
    return automated_counts, counted_rows, automated_only


def _release_readiness_row(project, release, build_links, project_link,
                           inventory, linked_by_item, linked_by_case):
    manual_counts, manual_total, builds, case_rows, manual_needs_retest = \
        _manual_counts_for_builds(build_links)
    automated_counts, automated_rows, automated_only = \
        _counted_automated_rows(
            _final_automated_results(release, project_link),
            inventory, linked_by_item)
    automated_total = sum(automated_counts.values())
    manual_only = [row for row in case_rows
                   if row["case"].id not in linked_by_case]
    verdict = _verdict(project_link.settings(), manual_counts, manual_total,
                       automated_counts, automated_total)
    blockers = manual_counts["failed"] + manual_counts["blocked"] + \
        automated_counts["failed"] + automated_counts["blocked"]
    return {
        "release": release, "builds": builds,
        "manual_counts": manual_counts, "manual_total": manual_total,
        "manual_needs_retest": manual_needs_retest,
        "automated_counts": automated_counts,
        "automated_total": automated_total,
        "automated_rows": automated_rows,
        "verdict": verdict, "blockers": blockers,
        "uncovered_requirements": _uncovered_requirements(project, case_rows),
        "manual_only": manual_only, "automated_only": automated_only,
    }


def release_readiness_report(project, project_link, user=None) -> dict:
    """REP-13/LNK-32/34/35 readiness rows for active release links."""
    from ..execution import DiscoveredItem, Release
    from .link_svc import user_can_access_to_project
    to_access = bool(user is not None and user_can_access_to_project(
        user, project_link.to_project_id))

    release_links = TMObjectLink.query.filter_by(
        project_link_id=project_link.id, kind="release", state=LINK_ACTIVE).order_by(
        TMObjectLink.created_at).all()
    grouped = {}
    order = []
    for link in release_links:
        if link.to_object_id not in grouped:
            grouped[link.to_object_id] = []
            order.append(link.to_object_id)
        grouped[link.to_object_id].append(link)

    linked_by_item, linked_by_case = _active_case_links(project_link)
    inventory = DiscoveredItem.query.filter_by(
        project_id=project_link.to_project_id, kind="case").all()
    rows = []
    for release_id in order:
        release = db.session.get(Release, release_id)
        if release is None:
            continue
        rows.append(_release_readiness_row(
            project, release, grouped[release_id], project_link,
            inventory, linked_by_item, linked_by_case))
    headers = ["release", "release status", "verdict", "manual pass %",
               "automated pass %", "manual needs re-test", "open blockers",
               "uncovered requirements", "manual-only scope",
               "automated-only scope"]
    csv_rows = [[
        row["release"].name if to_access else "(counterpart hidden)",
        row["release"].status if to_access else "",
        row["verdict"]["label"],
        row["verdict"]["manual_pct"], row["verdict"]["automated_pct"],
        row["manual_needs_retest"], row["blockers"],
        len(row["uncovered_requirements"]),
        len(row["manual_only"]), len(row["automated_only"])]
        for row in rows]
    return {"readiness_rows": rows, "headers": headers, "rows": csv_rows,
            "to_access": to_access}
