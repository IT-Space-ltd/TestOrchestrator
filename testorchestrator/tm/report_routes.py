"""TM reports (spec §7.14): server-computed, permission-scoped,
CSV-exportable. REP-06/07/12/13 land with requirements and the link
bridge; REP-09 is the workload report."""

import csv
import io

from flask import abort, render_template, request, Response
from flask_login import login_required

from ..extensions import db
from . import tm_bp
from .assign_models import TMAssignment
from .exec_models import (TMExecution, TMResultOrigin, effective_execution)
from .models import (TMBuild, TMInventoryItem, TMPlan, TMPlanEntry,
                     TMProject, TMSuite, TMTestCase)
from .plan_routes import _get_plan_or_404
from .routes import _get_project_or_404

REPORTS = {
    "plan_status": "REP-01 Plan status",
    "case_overview": "REP-02 Test case overview",
    "failed_blocked": "REP-03 Failed / blocked cases",
    "not_run": "REP-04 Not run cases",
    "build_comparison": "REP-05 Build comparison",
    "req_coverage": "REP-06 Requirements coverage",
    "traceability": "REP-07 Traceability matrix",
    "platform_matrix": "REP-08 Platform matrix",
    "execution_history": "REP-10 Execution history",
    "milestones": "REP-38 Milestone goals",
    "time_summary": "REP-39 Time summary (estimated vs actual)",
}


def _entries_ctx(plan):
    rows = []
    for e in plan.entries:
        if e.detached:
            continue
        case = db.session.get(TMTestCase, e.case_id)
        rows.append({"entry": e, "case": case,
                     "version": case.version_row() if case else None})
    return rows


def compute_report(project, plan, kind, args):
    """REP-23: aggregation computed on the server in Python."""
    entries = _entries_ctx(plan)
    builds = {b.id: b for b in plan.builds}
    include_inactive = args.get("include_inactive") == "1"
    active = [b for b in plan.builds if b.active]
    # BLD-06 (delta): inactive builds are excluded unless requested.
    if not include_inactive:
        builds = {bid: b for bid, b in builds.items() if b.active}
    build_id = args.get("build") or (active[-1].id if active else
                                     (plan.builds[-1].id if plan.builds
                                      else None))
    platforms = plan.platforms
    pids = [p.id for p in platforms] or [None]

    def eff(case_id, bid=None, pid=None):
        return effective_execution(plan.id, case_id, bid or build_id, pid)

    if kind == "plan_status":
        counts = {"not run": 0, "passed": 0, "failed": 0, "blocked": 0,
                  "skipped": 0}
        per_suite, per_tester = {}, {}
        for r in entries:
            st = "not run"
            for pid in pids:
                e = eff(r["case"].id, pid=pid)
                if e is not None:
                    st = e.status.value
                    who = e.executor
                    per_tester[who] = per_tester.get(who, {})
                    per_tester[who][st] = per_tester[who].get(st, 0) + 1
                    break
            counts[st] = counts.get(st, 0) + 1
            suite = db.session.get(TMSuite, r["case"].suite_id) \
                if r["case"].suite_id else None
            key = suite.name if suite else "(no suite)"
            per_suite.setdefault(key, {"not run": 0, "passed": 0,
                                       "failed": 0, "blocked": 0,
                                       "skipped": 0})
            per_suite[key][st] = per_suite[key].get(st, 0) + 1
        total = len(entries) or 1
        return {"counts": counts,
                "pct": {k: round(100 * v / total) for k, v in
                        counts.items()},
                "total": len(entries), "per_suite": per_suite,
                "per_tester": per_tester,
                "headers": ["suite", "not run", "passed", "failed",
                            "blocked", "skipped"],
                "rows": [[k] + [v.get(s, 0) for s in
                                ("not run", "passed", "failed", "blocked",
                                 "skipped")]
                         for k, v in sorted(per_suite.items())]}
    if kind in ("case_overview", "failed_blocked", "not_run"):
        rows = []
        for r in entries:
            e = eff(r["case"].id)
            st = e.status.value if e else "not run"
            if kind == "failed_blocked" and st not in ("failed", "blocked"):
                continue
            if kind == "not_run" and st != "not run":
                continue
            rows.append({
                "case": r["case"], "version": r["version"], "status": st,
                "notes": e.notes if e else "",
                "executor": e.executor if e else ""})
        return {"entries": rows,
                "headers": ["identifier", "title", "result", "executor",
                            "notes"],
                "rows": [[r["case"].identifier,
                          r["version"].title if r["version"] else "",
                          r["status"], r["executor"], r["notes"]]
                         for r in rows]}
    if kind == "build_comparison":
        a_id, b_id = args.get("build_a"), args.get("build_b")
        rows = []
        regressions = 0
        rank = {"passed": 3, "skipped": 2, "blocked": 1, "failed": 0}
        if a_id and b_id and a_id != b_id:
            for r in entries:
                ea, eb = eff(r["case"].id, a_id), eff(r["case"].id, b_id)
                sa = ea.status.value if ea else "not run"
                sb = eb.status.value if eb else "not run"
                if sa != sb:
                    reg = rank.get(sb, -1) < rank.get(sa, -1) \
                        and sa != "not run"
                    regressions += 1 if reg else 0
                    rows.append({"case": r["case"], "version": r["version"],
                                 "a": sa, "b": sb, "regression": reg})
        return {"rows_in": rows, "regressions": regressions,
                "build_a": builds.get(a_id), "build_b": builds.get(b_id),
                "headers": ["identifier", "title", "build A", "build B",
                            "regression"],
                "rows": [[r["case"].identifier,
                          r["version"].title if r["version"] else "",
                          r["a"], r["b"], "yes" if r["regression"] else ""]
                         for r in rows]}
    if kind in ("req_coverage", "traceability"):
        from .models import TMReqCaseLink, TMRequirement
        from .req_routes import coverage_for_project
        rows, counts = coverage_for_project(project, plan)
        if kind == "req_coverage":
            out_rows = []
            for r in rows:
                latest = "not run"
                stats = list(r["results"].values())
                if stats:
                    # worst result wins for the requirement rollup
                    for cand in ("failed", "blocked", "not run", "skipped",
                                 "passed"):
                        if cand in stats:
                            latest = cand
                            break
                out_rows.append({
                    "req": r["req"], "version": r["version"],
                    "cases": r["cases"], "bucket": r["bucket"],
                    "latest": latest,
                    "outdated_links": r["outdated_links"],
                    "link_rows": r["link_rows"]})
            return {"cov_rows": out_rows, "counts": counts,
                    "headers": ["identifier", "title", "status",
                                "coverage", "cases", "latest result",
                                "revision flag"],
                    "rows": [[r["req"].identifier,
                              r["version"].title if r["version"] else "",
                              r["req"].status.value, r["bucket"],
                              len(r["cases"]), r["latest"],
                              (f"covered at revision "
                               f"{r['link_rows'][0]['covered_version']}, "
                               f"current revision "
                               f"{r['req'].current_version}")
                              if r["outdated_links"] else ""]
                             for r in out_rows]}
        # traceability matrix: requirements x cases with result flags
        matrix = []
        for r in rows:
            link_by_case = {row["case"].id: row for row in r["link_rows"]}
            matrix.append({
                "req": r["req"], "version": r["version"],
                "cells": [{"case": c,
                           "result": r["results"].get(c.id, "not run"),
                           "link": link_by_case.get(c.id)}
                          for c in r["cases"]]})
        return {"matrix": matrix,
                "headers": ["requirement", "case", "result"],
                "rows": [[m["req"].identifier, c["case"].identifier,
                          c["result"]]
                         for m in matrix for c in m["cells"]]}
    if kind == "platform_matrix":
        matrix = []
        for r in entries:
            row = {"case": r["case"], "version": r["version"], "cells": []}
            for p in platforms:
                e = eff(r["case"].id, pid=p.id)
                row["cells"].append(e.status.value if e else "not run")
            matrix.append(row)
        return {"matrix": matrix, "platforms": platforms,
                "headers": ["identifier", "title"] + [p.name for p in
                                                      platforms],
                "rows": [[m["case"].identifier,
                          m["version"].title if m["version"] else ""]
                         + m["cells"] for m in matrix]}
    if kind == "execution_history":
        rows = []
        inventory_enabled = project.opt_inventory
        inventory_items = TMInventoryItem.query.filter_by(
            project_id=project.id).order_by(TMInventoryItem.name).all() \
            if inventory_enabled else []
        inventory_filter = (args.get("inventory_item") or "") \
            if inventory_enabled else ""
        for ex in TMExecution.query.filter_by(plan_id=plan.id).order_by(
                TMExecution.executed_at.desc()).all():
            case = db.session.get(TMTestCase, ex.case_id)
            build = db.session.get(TMBuild, ex.build_id)
            if build is not None and not build.active \
                    and not include_inactive:
                continue  # BLD-06 (delta)
            if inventory_filter == "none" and ex.inventory_item_id:
                continue
            if inventory_filter and inventory_filter != "none" \
                    and ex.inventory_item_id != inventory_filter:
                continue  # INV-03: report filter by inventory item
            rows.append({"ex": ex, "case": case, "build": build,
                         "item": ex.inventory_item})

        grouped = {}
        for row in rows:
            item = row["item"]
            key = item.id if item else ""
            label = item.name if item else "(no inventory item)"
            bucket = grouped.setdefault(
                key, {"item": item, "label": label, "total": 0,
                      "passed": 0, "failed": 0, "blocked": 0,
                      "skipped": 0})
            bucket["total"] += 1
            bucket[row["ex"].status.value] += 1
        grouped_rows = sorted(grouped.values(),
                              key=lambda r: r["label"].lower())

        headers = ["when", "identifier", "build", "result",
                   "origin", "executor"]
        if inventory_enabled:
            headers.append("inventory item")
        headers.append("notes")
        csv_rows = []
        for r in rows:
            out = [str(r["ex"].executed_at),
                   r["case"].identifier if r["case"] else "",
                   r["build"].name if r["build"] else "",
                   r["ex"].status.value, r["ex"].origin.value,
                   r["ex"].executor]
            if inventory_enabled:
                out.append(r["item"].name if r["item"] else "")
            out.append(r["ex"].notes)
            csv_rows.append(out)

        return {"history": rows, "inventory_items": inventory_items,
                "inventory_enabled": inventory_enabled,
                "inventory_filter": inventory_filter,
                "group_inventory": inventory_enabled
                and args.get("group") == "inventory",
                "grouped_inventory": grouped_rows,
                "headers": headers,
                "rows": csv_rows}
    if kind == "milestones":
        from .milestones import milestone_rows, ordered_builds
        candidates = ordered_builds(plan)
        if not include_inactive:
            candidates = [b for b in candidates if b.active]
        requested_build = args.get("build") or None
        build = next((b for b in candidates if b.id == requested_build), None)
        if requested_build is None:
            build = candidates[-1] if candidates else None
        milestone_data = milestone_rows(project, plan, build)

        def backing(row):
            return "; ".join(
                f"{scope}: {d['done']}/{d['total']} · "
                f"{d['pct']}% of {d['goal']}%"
                for scope, d in row["details"].items())

        return {"milestone_rows": milestone_data, "milestone_build": build,
                "headers": ["milestone", "target date", "goal basis",
                            "state", "completion / goals"],
                "rows": [[r["milestone"].name, r["milestone"].target_date,
                          r["milestone"].goal_basis, r["state_label"],
                          backing(r)] for r in milestone_data]}
    if kind == "time_summary":
        # TIM-03 (delta): estimated vs actual totals and remaining
        # estimated time of not-run entries per suite, tester and build.
        def mins(secs):
            return round((secs or 0) / 60, 1)

        per_suite, per_tester, per_build = {}, {}, {}
        for r in entries:
            est = r["case"].estimated_minutes or 0
            e = eff(r["case"].id)
            suite = db.session.get(TMSuite, r["case"].suite_id) \
                if r["case"].suite_id else None
            skey = suite.name if suite else "(no suite)"
            srow = per_suite.setdefault(skey, {"est": 0, "act": 0.0,
                                               "rem": 0})
            srow["est"] += est
            if e is None:
                srow["rem"] += est
            acts = [x for x in TMExecution.query.filter_by(
                plan_id=plan.id, case_id=r["case"].id,
                build_id=build_id).all() if x.duration_seconds]
            act_total = sum(mins(x.duration_seconds) for x in acts)
            srow["act"] += act_total
            for x in acts:
                trow = per_tester.setdefault(
                    x.executor, {"est": 0, "act": 0.0, "rem": 0})
                trow["act"] += mins(x.duration_seconds)
            bobj = builds.get(build_id)
            brow = per_build.setdefault(
                bobj.name if bobj else "(build)", {"est": 0, "act": 0.0,
                                                   "rem": 0})
            brow["est"] += est
            brow["act"] += act_total
            if e is None:
                brow["rem"] += est
        # remaining estimated time per tester: not-run entries assigned
        # to them in this build
        from .assign_models import TMAssignment
        for r in entries:
            if eff(r["case"].id) is not None:
                continue
            for pid in pids:
                a = TMAssignment.query.filter_by(
                    entry_id=r["entry"].id, build_id=build_id,
                    platform_id=pid).first()
                if a is not None:
                    from ..models import User
                    au = db.session.get(User, a.user_id)
                    trow = per_tester.setdefault(
                        au.username if au else "?", {"est": 0, "act": 0.0,
                                                     "rem": 0})
                    trow["rem"] += r["case"].estimated_minutes or 0
                    break
        hdr = ["scope", "estimated (min)", "actual (min)",
               "remaining est. (min)"]

        def trows(d):
            return [[k, round(v["est"], 1), round(v["act"], 1),
                     round(v["rem"], 1)] for k, v in sorted(d.items())]

        return {"per_suite_t": trows(per_suite),
                "per_tester_t": trows(per_tester),
                "per_build_t": trows(per_build),
                "headers": hdr,
                "rows": [["(per suite)"]] + trows(per_suite)
                + [["(per tester)"]] + trows(per_tester)
                + [["(per build)"]] + trows(per_build)}
    abort(400)


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/reports")
@login_required
def plan_reports(project_id, plan_id):
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    kind = request.args.get("report") or "plan_status"
    if kind not in REPORTS:
        abort(400)
    data = compute_report(project, plan, kind, request.args)
    if request.args.get("format") == "csv":
        # REP-20: CSV export of the current report table
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(data["headers"])
        w.writerows(data["rows"])
        return Response(
            buf.getvalue(), mimetype="text/csv",
            headers={"Content-Disposition":
                     f"attachment; filename={plan.identifier}-{kind}.csv"})
    return render_template("tm/reports.html", project=project, plan=plan,
                           kind=kind, reports=REPORTS, data=data,
                           builds=plan.builds, args=request.args)
