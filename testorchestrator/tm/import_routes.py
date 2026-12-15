"""Import and export (spec §7.15 core): CSV case export/import with
preview + confirm, atomic per run. The versioned JSON/XML exchange
format, results migration and background jobs land in a later phase."""

import csv
import io
import json

from flask import abort, flash, redirect, render_template, request, \
    Response, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .models import (TMExecutionType, TMImportance, TMStep, TMSuite,
                     TMTestCase, TMTestCaseVersion)
from .permissions import can
from .routes import _get_project_or_404
from .spec_routes import _editable  # noqa: F401

COLUMNS = ["identifier", "suite", "title", "summary", "preconditions",
           "postconditions",
           "steps", "importance", "execution_type", "owner",
           "estimated_minutes"]
TEMPLATE_NOTE = ("steps: one per line as 'action | expected'. "
                 "importance: low/medium/high. execution_type: "
                 "manual/automated/both.")


@tm_bp.route("/projects/<project_id>/spec/export")
@login_required
def export_cases(project_id):
    """IMP-01: CSV export of the project's cases, suite-filterable."""
    project = _get_project_or_404(project_id)
    suite_id = request.args.get("suite") or None
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(COLUMNS)
    cases = TMTestCase.query.filter_by(project_id=project.id).all()
    for c in cases:
        if suite_id and c.suite_id != suite_id:
            continue
        v = c.version_row()
        suite = db.session.get(TMSuite, c.suite_id) if c.suite_id else None
        steps = "\n".join(f"{s.action} | {s.expected}"
                          for s in (v.steps if v else []))
        w.writerow([c.identifier, suite.name if suite else "",
                    v.title if v else "", v.summary if v else "",
                    v.preconditions if v else "", v.postconditions if v else "", steps,
                    c.importance.value, c.execution_type.value, c.owner,
                    c.estimated_minutes or ""])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition":
                             f"attachment; filename={project.code}"
                             "-cases.csv"})


def parse_cases_csv(text):
    """Parse CSV rows into case dicts; returns (rows, errors)."""
    rows, errors = [], []
    try:
        reader = csv.DictReader(io.StringIO(text))
        if reader.fieldnames is None or "title" not in reader.fieldnames:
            return [], ["CSV must carry a header row with at least the "
                        "title column."]
        for i, raw in enumerate(reader, start=2):
            title = (raw.get("title") or "").strip()
            if not title:
                errors.append(f"line {i}: missing title — skipped")
                continue
            steps = []
            for line in (raw.get("steps") or "").splitlines():
                if not line.strip():
                    continue
                if "|" in line:
                    action, _, expected = line.partition("|")
                else:
                    action, expected = line, ""
                steps.append({"action": action.strip(),
                              "expected": expected.strip()})
            imp = (raw.get("importance") or "medium").strip().lower()
            et = (raw.get("execution_type") or "manual").strip().lower()
            rows.append({
                "identifier": (raw.get("identifier") or "").strip(),
                "suite": (raw.get("suite") or "").strip(),
                "title": title, "summary": (raw.get("summary") or ""),
                "preconditions": (raw.get("preconditions") or ""),
                "postconditions": (raw.get("postconditions") or ""),
                "steps": steps,
                "importance": imp if imp in ("low", "medium", "high")
                else "medium",
                "execution_type": et if et in
                ("manual", "automated", "both") else "manual",
                "owner": (raw.get("owner") or "").strip(),
                "estimated_minutes": (raw.get("estimated_minutes") or "")
                .strip()})
    except csv.Error as exc:
        errors.append(f"CSV parse error: {exc}")
    return rows, errors


def plan_import(project, rows, policy):
    """IMP-03: classify rows as create/update/skip per duplicates
    policy."""
    plan = []
    by_ident = {c.identifier: c for c in
                TMTestCase.query.filter_by(project_id=project.id).all()}
    for row in rows:
        existing = by_ident.get(row["identifier"]) if row["identifier"] \
            else None
        if existing is not None:
            if policy == "skip":
                plan.append({"action": "skip", "row": row})
            elif policy == "update":
                plan.append({"action": "update", "row": row,
                             "case": existing})
            else:
                plan.append({"action": "create", "row": row})
        else:
            plan.append({"action": "create", "row": row})
    return plan


def apply_import(project, plan, user):
    """IMP-04: atomic — caller wraps in one transaction."""
    created = updated = skipped = 0
    for item in plan:
        row, action = item["row"], item["action"]
        if action == "skip":
            skipped += 1
            continue
        if action == "update":
            case = item["case"]
            case.current_version += 1
            v = TMTestCaseVersion(case_id=case.id,
                                  version=case.current_version,
                                  title=row["title"][:255],
                                  summary=row["summary"],
                                  preconditions=row["preconditions"],
                                  postconditions=row["postconditions"],
                                  author=user,
                                  change_note="imported update")
            db.session.add(v)
            db.session.flush()
            for i, st in enumerate(row["steps"]):
                db.session.add(TMStep(version_id=v.id, order=i,
                                      action=st["action"],
                                      expected=st["expected"]))
            updated += 1
            continue
        suite_id = None
        if row["suite"]:
            suite = TMSuite.query.filter_by(project_id=project.id,
                                            name=row["suite"]).first()
            if suite is None:
                suite = TMSuite(project_id=project.id, name=row["suite"])
                db.session.add(suite)
                db.session.flush()
            suite_id = suite.id
        case = TMTestCase(project_id=project.id,
                          identifier=project.next_identifier("TC"),
                          suite_id=suite_id,
                          execution_type=TMExecutionType(
                              row["execution_type"]),
                          importance=TMImportance(row["importance"]),
                          owner=row["owner"], created_by=user)
        try:
            case.estimated_minutes = int(row["estimated_minutes"]) \
                if row["estimated_minutes"] else None
        except ValueError:
            case.estimated_minutes = None
        db.session.add(case)
        db.session.flush()
        v = TMTestCaseVersion(case_id=case.id, version=1,
                              title=row["title"][:255],
                              summary=row["summary"],
                              preconditions=row["preconditions"],
                              postconditions=row["postconditions"],
                              author=user, change_note="imported")
        db.session.add(v)
        db.session.flush()
        for i, st in enumerate(row["steps"]):
            db.session.add(TMStep(version_id=v.id, order=i,
                                  action=st["action"],
                                  expected=st["expected"]))
        created += 1
    return created, updated, skipped


@tm_bp.route("/projects/<project_id>/spec/import", methods=["GET", "POST"])
@login_required
def import_cases(project_id):
    """IMP-02/03/04/08: upload → preview (create/update/skip/errors) →
    explicit confirm; atomic per run."""
    project = _get_project_or_404(project_id)
    if not can(current_user, project, "import_export") \
            or project.is_readonly:
        abort(403)
    if request.method == "POST":
        stage = request.form.get("stage")
        if stage == "preview":
            upload = request.files.get("csvfile")
            if upload is None or not upload.filename:
                flash("Choose a CSV file.", "error")
                return redirect(url_for("tm.import_cases",
                                        project_id=project.id))
            text = upload.read().decode("utf-8-sig", errors="replace")
            rows, errors = parse_cases_csv(text)
            policy = request.form.get("policy") or "create"
            plan = plan_import(project, rows, policy)
            counts = {"create": 0, "update": 0, "skip": 0}
            for item in plan:
                counts[item["action"]] += 1
            return render_template(
                "tm/import_preview.html", project=project, plan=plan,
                errors=errors, counts=counts, policy=policy,
                payload=json.dumps({"rows": rows, "policy": policy}))
        if stage == "confirm":
            try:
                payload = json.loads(request.form.get("payload") or "{}")
            except json.JSONDecodeError:
                abort(400)
            rows = payload.get("rows") or []
            policy = payload.get("policy") or "create"
            plan = plan_import(project, rows, policy)
            try:
                created, updated, skipped = apply_import(
                    project, plan, current_user.username)
                db.session.commit()
            except Exception:
                db.session.rollback()
                flash("Import failed — nothing was imported (atomic).",
                      "error")
                return redirect(url_for("tm.import_cases",
                                        project_id=project.id))
            record_audit(current_user.username, "tm.spec.imported",
                         f"{project.code}: +{created} ~{updated} "
                         f"={skipped}")
            flash(f"Import complete: {created} created, {updated} "
                  f"updated, {skipped} skipped.", "info")
            return redirect(url_for("tm.spec_tree", project_id=project.id))
    return render_template("tm/import.html", project=project,
                           template_note=TEMPLATE_NOTE,
                           columns=", ".join(COLUMNS))
