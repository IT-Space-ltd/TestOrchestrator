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
from .keyword_svc import (copy_case_version_keywords,
                          keyword_names_of_version, replace_version_keywords)
from .models import (TMExecutionType, TMImportance, TMKeyword, TMStep, TMSuite,
                     TMTestCase, TMTestCaseVersion)
from .permissions import can
from .routes import _get_project_or_404
from .spec_routes import _editable  # noqa: F401
from .versioning import allocate_next_case_version

COLUMNS = ["identifier", "suite", "title", "summary", "preconditions",
           "postconditions",
           "steps", "importance", "execution_type", "owner",
           "estimated_minutes", "keywords"]
TEMPLATE_NOTE = ("steps: one per line as 'action | expected'. "
                 "importance: low/medium/high. execution_type: "
                 "manual/automated/both. keywords: comma-separated names "
                 "for the exported/imported case version; escape a literal "
                 "comma or backslash in a name with a backslash.")


def _escape_keyword_name(name):
    return name.replace("\\", "\\\\").replace(",", "\\,")


def _split_keyword_names(text):
    names, current, escaped = [], [], False
    for char in text or "":
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ",":
            names.append("".join(current))
            current = []
        else:
            current.append(char)
    if escaped:
        current.append("\\")
    names.append("".join(current))
    return names


def _case_export_row(case):
    """Serialize one case's current version using the CSV exchange columns."""
    version = case.version_row()
    suite = db.session.get(TMSuite, case.suite_id) if case.suite_id else None
    steps = "\n".join(f"{step.action} | {step.expected}"
                       for step in (version.steps if version else []))
    return [case.identifier, suite.name if suite else "",
            version.title if version else "",
            version.summary if version else "",
            version.preconditions if version else "",
            version.postconditions if version else "", steps,
            case.importance.value, case.execution_type.value, case.owner,
            case.estimated_minutes or "",
            ", ".join(_escape_keyword_name(name)
                      for name in keyword_names_of_version(version))
            if version else ""]


@tm_bp.route("/projects/<project_id>/spec/export")
@login_required
def export_cases(project_id):
    """IMP-01: CSV export of the project's cases, suite-filterable."""
    project = _get_project_or_404(project_id)
    suite_id = request.args.get("suite") or None
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(COLUMNS)
    cases = TMTestCase.query.filter_by(project_id=project.id).all()
    for case in cases:
        if not suite_id or case.suite_id == suite_id:
            writer.writerow(_case_export_row(case))
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition":
                             f"attachment; filename={project.code}"
                             "-cases.csv"})


def _parse_step_lines(text):
    """Parse newline-separated ``action | expected`` CSV cell content."""
    steps = []
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        if "|" in line:
            action, _, expected = line.partition("|")
        else:
            action, expected = line, ""
        steps.append({"action": action.strip(),
                      "expected": expected.strip()})
    return steps


def _parse_case_row(raw):
    """Normalize one CSV mapping into the import row shape."""
    imp = (raw.get("importance") or "medium").strip().lower()
    execution_type = (raw.get("execution_type") or "manual").strip().lower()
    return {
        "identifier": (raw.get("identifier") or "").strip(),
        "suite": (raw.get("suite") or "").strip(),
        "title": (raw.get("title") or "").strip(),
        "summary": (raw.get("summary") or ""),
        "preconditions": (raw.get("preconditions") or ""),
        "postconditions": (raw.get("postconditions") or ""),
        "steps": _parse_step_lines(raw.get("steps")),
        "importance": imp if imp in ("low", "medium", "high")
        else "medium",
        "execution_type": execution_type if execution_type in
        ("manual", "automated", "both") else "manual",
        "owner": (raw.get("owner") or "").strip(),
        "estimated_minutes": (raw.get("estimated_minutes") or "")
        .strip(),
        "keywords": [name.strip()[:128]
                     for name in _split_keyword_names(raw.get("keywords"))
                     if name.strip()],
        "keywords_present": "keywords" in raw,
    }


def parse_cases_csv(text):
    """Parse CSV rows into case dicts; returns (rows, errors)."""
    rows, errors = [], []
    try:
        reader = csv.DictReader(io.StringIO(text))
        if reader.fieldnames is None or "title" not in reader.fieldnames:
            return [], ["CSV must carry a header row with at least the "
                        "title column."]
        for line_number, raw in enumerate(reader, start=2):
            row = _parse_case_row(raw)
            if not row["title"]:
                errors.append(f"line {line_number}: missing title — skipped")
                continue
            rows.append(row)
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


def _add_import_steps(version_id, steps):
    for index, step in enumerate(steps):
        db.session.add(TMStep(version_id=version_id, order=index,
                              action=step["action"],
                              expected=step["expected"]))


def _version_from_import_row(case_id, version, row, user, change_note):
    return TMTestCaseVersion(case_id=case_id, version=version,
                             title=row["title"][:255],
                             summary=row["summary"],
                             preconditions=row["preconditions"],
                             postconditions=row["postconditions"],
                             execution_type=TMExecutionType(row["execution_type"]),
                             importance=TMImportance(row["importance"]),
                             author=user, change_note=change_note)


def _import_keyword_ids(project, names):
    ids = []
    for name in dict.fromkeys(names):
        keyword = TMKeyword.query.filter_by(
            project_id=project.id, name=name).first()
        if keyword is None:
            keyword = TMKeyword(project_id=project.id, name=name,
                                description="")
            db.session.add(keyword)
            db.session.flush()
        ids.append(keyword.id)
    return ids


def _apply_import_keywords(project, version, row):
    if not row.get("keywords_present"):
        return
    replace_version_keywords(
        project, version, _import_keyword_ids(project, row.get("keywords", [])))


def _apply_import_update(project, item, row, user):
    case = item["case"]
    source_version = case.version_row()
    number = allocate_next_case_version(case)
    version = _version_from_import_row(
        case.id, number, row, user, "imported update")
    case.execution_type = version.execution_type
    case.importance = version.importance
    case.owner = row["owner"][:64]
    try:
        case.estimated_minutes = (int(row["estimated_minutes"])
                                  if row["estimated_minutes"] else None)
    except ValueError:
        case.estimated_minutes = None
    db.session.add(version)
    db.session.flush()
    copy_case_version_keywords(source_version, version)
    _apply_import_keywords(project, version, row)
    _add_import_steps(version.id, row["steps"])


def _import_suite_id(project, suite_name):
    if not suite_name:
        return None
    suite = TMSuite.query.filter_by(project_id=project.id,
                                    name=suite_name).first()
    if suite is None:
        suite = TMSuite(project_id=project.id, name=suite_name)
        db.session.add(suite)
        db.session.flush()
    return suite.id


def _create_import_case(project, row, user):
    case = TMTestCase(project_id=project.id,
                      identifier=project.next_identifier("TC"),
                      suite_id=_import_suite_id(project, row["suite"]),
                      execution_type=TMExecutionType(
                          row["execution_type"]),
                      importance=TMImportance(row["importance"]),
                      owner=row["owner"], created_by=user)
    try:
        case.estimated_minutes = (int(row["estimated_minutes"])
                                  if row["estimated_minutes"] else None)
    except ValueError:
        case.estimated_minutes = None
    db.session.add(case)
    db.session.flush()
    version = _version_from_import_row(
        case.id, 1, row, user, "imported")
    db.session.add(version)
    db.session.flush()
    _apply_import_keywords(project, version, row)
    _add_import_steps(version.id, row["steps"])


def apply_import(project, plan, user):
    """IMP-04: atomic — caller wraps in one transaction."""
    created = updated = skipped = 0
    for item in plan:
        row, action = item["row"], item["action"]
        if action == "skip":
            skipped += 1
        elif action == "update":
            _apply_import_update(project, item, row, user)
            updated += 1
        else:
            _create_import_case(project, row, user)
            created += 1
    return created, updated, skipped


def _import_preview_response(project):
    upload = request.files.get("csvfile")
    if upload is None or not upload.filename:
        flash("Choose a CSV file.", "error")
        return redirect(url_for("tm.import_cases", project_id=project.id))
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


def _confirmed_import_plan(project):
    try:
        payload = json.loads(request.form.get("payload") or "{}")
    except json.JSONDecodeError:
        abort(400)
    rows = payload.get("rows") or []
    policy = payload.get("policy") or "create"
    return plan_import(project, rows, policy)


def _import_confirm_response(project):
    plan = _confirmed_import_plan(project)
    try:
        created, updated, skipped = apply_import(
            project, plan, current_user.username)
        db.session.commit()
    except Exception:
        db.session.rollback()
        flash("Import failed — nothing was imported (atomic).", "error")
        return redirect(url_for("tm.import_cases", project_id=project.id))
    record_audit(current_user.username, "tm.spec.imported",
                 f"{project.code}: +{created} ~{updated} ={skipped}")
    flash(f"Import complete: {created} created, {updated} "
          f"updated, {skipped} skipped.", "info")
    return redirect(url_for("tm.spec_tree", project_id=project.id))


@tm_bp.route("/projects/<project_id>/spec/import", methods=["GET", "POST"])
@login_required
def import_cases(project_id):
    """IMP-02/03/04/08: upload → preview (create/update/skip/errors) →
    explicit confirm; atomic per run."""
    project = _get_project_or_404(project_id)
    if (not can(current_user, project, "import_export")
            or project.is_readonly):
        abort(403)
    if request.method == "POST":
        stage = request.form.get("stage")
        if stage == "preview":
            return _import_preview_response(project)
        if stage == "confirm":
            return _import_confirm_response(project)
    return render_template("tm/import.html", project=project,
                           template_note=TEMPLATE_NOTE,
                           columns=", ".join(COLUMNS))
