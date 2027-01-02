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
                     TMTestCase, TMTestCaseRelation, TMTestCaseVersion)
from .relation_svc import (RelationError, create_relation,
                           find_duplicate_relation, relation_type_value)
from .repo_svc import (RepositoryError, copy_script_links,
                       parse_script_links_cell, payloads_with_connection_ids,
                       replace_script_links, script_links_export_cell)
from .permissions import can
from .routes import _get_project_or_404
from .spec_routes import _editable  # noqa: F401
from .versioning import allocate_next_case_version

COLUMNS = ["identifier", "suite", "title", "summary", "preconditions",
           "postconditions",
           "steps", "importance", "execution_type", "owner",
           "estimated_minutes", "keywords", "relations", "script_links"]
SIGNATURE_EXPORT_COLUMNS = ["signature_meanings", "signature_signers",
                            "signature_signed_at_utc", "signature_content_hashes"]
EXPORT_COLUMNS = COLUMNS + SIGNATURE_EXPORT_COLUMNS
TEMPLATE_NOTE = ("steps: one per line as 'action | expected'. "
                 "importance: low/medium/high. execution_type: "
                 "manual/automated/both. keywords: comma-separated names "
                 "for the exported/imported case version; escape a literal "
                 "comma or backslash in a name with a backslash. relations: "
                 "semicolon-separated type:identifier entries using forward "
                 "types such as depends_on:PROJ-TC-0002. script_links: JSON array of "
                 "{\"connection\",\"path\",\"ref_type\",\"ref_value\"} objects for the "
                 "exported/imported case version.")
TM_IMPORT_CASES_ENDPOINT = "tm.import_cases"
CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_export_cell(value):
    text = "" if value is None else str(value)
    if text.startswith(CSV_FORMULA_PREFIXES):
        return "'" + text
    return text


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


def _case_relations_export(case):
    """Serialize forward-stored outgoing relations for the CSV row."""
    rows = TMTestCaseRelation.query.filter_by(case_id=case.id).order_by(
        TMTestCaseRelation.created_at, TMTestCaseRelation.id).all()
    values = []
    for relation in rows:
        other = relation.related_case
        if other is not None:
            values.append(f"{relation.relation_type.value}:{other.identifier}")
    return ";".join(values)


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
            if version else "", _case_relations_export(case),
            script_links_export_cell(version)]


def extension_import_formats() -> dict:
    try:
        from .extension_svc import extension_contributions
        return extension_contributions("import_formats")
    except Exception:
        return {}


def extension_export_formats() -> dict:
    try:
        from .extension_svc import extension_contributions
        return extension_contributions("export_formats")
    except Exception:
        return {}


def _case_signature_export_values(case):
    version = case.version_row()
    if version is None:
        return ["", "", "", ""]
    from .signatures import signatures_for_object
    rows = [row for row in signatures_for_object("case", case.id)
            if row.object_version == str(version.version)]
    if not rows:
        return ["", "", "", ""]
    return ["; ".join(row.meaning for row in rows),
            "; ".join(f"{row.signer_printed_name} ({row.signer_username})"
                      for row in rows),
            "; ".join(row.signed_at.isoformat() if row.signed_at else ""
                      for row in rows),
            "; ".join(row.content_hash for row in rows)]


def _case_export_dicts(project, suite_id=None):
    cases = TMTestCase.query.filter_by(project_id=project.id).all()
    rows = []
    for case in cases:
        if suite_id and case.suite_id != suite_id:
            continue
        values = _case_export_row(case)
        row = dict(zip(COLUMNS, values))
        row.update(dict(zip(SIGNATURE_EXPORT_COLUMNS,
                            _case_signature_export_values(case))))
        rows.append(row)
    return rows


def _csv_export_response(project, suite_id=None):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(EXPORT_COLUMNS)
    for row in _case_export_dicts(project, suite_id):
        writer.writerow([_csv_export_cell(row.get(column, ""))
                         for column in EXPORT_COLUMNS])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition":
                             f"attachment; filename={project.code}"
                             "-cases.csv"})


def _safe_download_component(value):
    return "".join(ch if ch.isalnum() or ch in "-_." else "-"
                   for ch in str(value or "export"))[:80].strip("-.") or "export"


def _extension_export_response(project, contribution, suite_id, user):
    """Run one PLG export format and validate its byte-stream contract."""
    from .extension_svc import invoke_extension, service_for
    key = contribution["extension"]
    service = service_for(key, actor_username=user.username)

    def _run():
        result = contribution["exporter"](
            service, project_id=project.id,
            rows=_case_export_dicts(project, suite_id))
        if isinstance(result, (bytes, str)):
            result = {"content": result}
        if not isinstance(result, dict) or "content" not in result:
            raise ValueError("extension export must return content bytes/text")
        content = result["content"]
        if isinstance(content, str):
            content = content.encode("utf-8")
        if not isinstance(content, bytes):
            raise ValueError("extension export content must be bytes or text")
        if len(content) > 50 * 1024 * 1024:
            raise ValueError("extension export exceeds the 50 MiB response limit")
        return {
            "content": content,
            "content_type": str(result.get("content_type")
                                or contribution["content_type"]),
            "filename": str(result.get("filename") or
                            f"{project.code}-cases{contribution['file_extension']}"),
        }

    ok, result = invoke_extension(
        key, f"export format {contribution['format']}", _run)
    if not ok:
        flash("The extension export failed; details are shown in Settings → Extensions.",
              "error")
        return redirect(url_for(TM_IMPORT_CASES_ENDPOINT, project_id=project.id))
    filename = _safe_download_component(result["filename"])
    # Preserve the extension's declared/file suffix when the custom filename is
    # simple text; unsafe characters have already been removed component-wise.
    return Response(result["content"], mimetype=result["content_type"],
                    headers={"Content-Disposition":
                             f"attachment; filename={filename}"})


@tm_bp.route("/projects/<project_id>/spec/export")
@login_required
def export_cases(project_id):
    """IMP-01/PLG-03: CSV or enabled extension format case export."""
    project = _get_project_or_404(project_id)
    if not can(current_user, project, "import_export"):
        abort(403)
    suite_id = request.args.get("suite") or None
    format_key = request.args.get("format") or "csv"
    if format_key == "csv":
        response = _csv_export_response(project, suite_id)
    else:
        contribution = extension_export_formats().get(format_key)
        if contribution is None:
            abort(404)
        response = _extension_export_response(project, contribution, suite_id,
                                              current_user)
    if response.status_code == 200:
        scope = f"suite {suite_id}" if suite_id else "all suites"
        record_audit(current_user.username, "tm.spec.exported",
                     f"{project.code}: {format_key} export, {scope}")
    return response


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
        "relations": [part.strip() for part in
                      (raw.get("relations") or "").split(";")
                      if part.strip()],
        "relations_present": "relations" in raw,
        "script_links": parse_script_links_cell(raw.get("script_links")),
        "script_links_present": "script_links" in raw,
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
            try:
                row = _parse_case_row(raw)
            except RepositoryError as exc:
                errors.append(f"line {line_number}: {exc.message} — skipped")
                continue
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
    copy_script_links(source_version, version)
    if row.get("script_links_present"):
        replace_script_links(
            project, case, version,
            payloads_with_connection_ids(project, row.get("script_links", [])), user)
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
    if row.get("script_links_present"):
        replace_script_links(
            project, case, version,
            payloads_with_connection_ids(project, row.get("script_links", [])), user)
    _add_import_steps(version.id, row["steps"])
    return case


def _parse_import_relation_spec(spec):
    relation_type, sep, identifier = spec.partition(":")
    if not sep or not relation_type.strip() or not identifier.strip():
        raise RelationError(
            f"invalid relation '{spec}'; use type:identifier")
    return relation_type_value(relation_type), identifier.strip()


def _import_relation_targets(project, rows, case_by_row):
    """Resolve CSV/source identifiers after all rows have been created."""
    by_identifier = {case.identifier: case for case in
                     TMTestCase.query.filter_by(project_id=project.id).all()}
    # Source identifiers are the exchange-format keys. Newly created cases get
    # fresh target identifiers, so this mapping intentionally uses the CSV
    # identifier rather than the regenerated database identifier.
    for row in rows:
        case = case_by_row.get(id(row))
        if case is None:
            continue
        source_identifier = row.get("identifier")
        if source_identifier:
            # A create-policy duplicate or an update row both refer to the row
            # being imported; the in-run object is the most precise target.
            by_identifier[source_identifier] = case
    return by_identifier


def _create_import_relation(project, targets, seen, case, spec, user):
    relation_type, target_identifier = _parse_import_relation_spec(spec)
    target = targets.get(target_identifier)
    if target is None:
        raise RelationError(
            f"relation target {target_identifier} was not found")
    key = (case.id, target.id, relation_type)
    if key in seen or find_duplicate_relation(
            project.id, case.id, target.id, relation_type):
        return False
    seen.add(key)
    create_relation(project, case, target, relation_type, user)
    return True


def _apply_import_row_relations(project, targets, seen, row, case, user):
    created = 0
    for spec in row.get("relations") or []:
        try:
            if _create_import_relation(
                    project, targets, seen, case, spec, user):
                created += 1
        except RelationError as exc:
            label = row.get("identifier") or row.get("title")
            raise RelationError(f"{label}: {exc.message}",
                                chain=exc.chain) from exc
    return created


def _apply_import_relations(project, rows, case_by_row, user):
    """Create REL-09 relations in a second pass after endpoint creation.

    Relation problems are validation failures of the atomic import run, not
    optional partial outcomes: raising here makes the caller roll back every
    case/version row as IMP-04 requires. Already-satisfied exact relations
    are the one idempotent no-op.
    """
    created = 0
    targets = _import_relation_targets(project, rows, case_by_row)
    seen = set()
    for row in rows:
        case = case_by_row.get(id(row))
        if case is None or not row.get("relations_present"):
            continue
        created += _apply_import_row_relations(
            project, targets, seen, row, case, user)
    return created, []


def apply_import_report(project, plan, user):
    """IMP-04/REL-09: atomic case import with a second-pass relation map."""
    created = updated = skipped = 0
    rows, case_by_row = [], {}
    for item in plan:
        row, action = item["row"], item["action"]
        rows.append(row)
        if action == "skip":
            skipped += 1
        elif action == "update":
            _apply_import_update(project, item, row, user)
            case_by_row[id(row)] = item["case"]
            updated += 1
        else:
            case_by_row[id(row)] = _create_import_case(project, row, user)
            created += 1
    relations, relation_errors = _apply_import_relations(
        project, rows, case_by_row, user)
    return {"created": created, "updated": updated, "skipped": skipped,
            "relations": relations, "relation_errors": relation_errors}


def apply_import(project, plan, user):
    """Backward-compatible IMP-04 triple used by existing callers/tests."""
    report = apply_import_report(project, plan, user)
    return report["created"], report["updated"], report["skipped"]


def _extension_step_line(step) -> str:
    if isinstance(step, dict):
        return f"{step.get('action', '')} | {step.get('expected', '')}"
    return str(step)


def _extension_steps_cell(value) -> str:
    return "\n".join(_extension_step_line(step) for step in value)


def _extension_keywords_cell(value) -> str:
    return ",".join(_escape_keyword_name(str(item)) for item in value)


def _extension_relations_cell(value) -> str:
    return ";".join(str(item) for item in value)


_EXTENSION_IMPORT_LIST_CONVERTERS = {
    "steps": _extension_steps_cell,
    "keywords": _extension_keywords_cell,
    "relations": _extension_relations_cell,
    "script_links": json.dumps,
}


def _extension_import_value(key, value):
    converter = _EXTENSION_IMPORT_LIST_CONVERTERS.get(key)
    if converter is not None and isinstance(value, list):
        value = converter(value)
    elif isinstance(value, (int, float, bool)):
        value = str(value)
    return value if value is not None else ""


def _normalize_extension_import_row(row):
    """Convert extension row objects into the canonical CSV row shape.

    Extensions may return either the serialized CSV field representation or
    structured lists for steps/keywords/relations/script links. Core import
    then applies exactly the same validation, defaults and duplicate policy
    as native CSV rows.
    """
    if not isinstance(row, dict):
        raise ValueError("extension import rows must be objects")
    normalized = {}
    for key, value in row.items():
        normalized[str(key)] = _extension_import_value(key, value)
    return _parse_case_row(normalized)


def _extension_import_result_parts(result):
    if isinstance(result, tuple) and len(result) == 2:
        rows, errors = result
    elif isinstance(result, dict):
        rows, errors = result.get("rows"), result.get("errors", [])
    else:
        raise ValueError("extension import parser must return rows and errors")
    if not isinstance(rows, list) or not isinstance(errors, list):
        raise ValueError("extension import rows/errors must be lists")
    return rows, errors


def _clean_extension_import_rows(rows, errors):
    clean_rows = []
    clean_errors = [str(item)[:512] for item in errors]
    for index, raw in enumerate(rows, start=1):
        try:
            row = _normalize_extension_import_row(raw)
        except Exception as exc:
            clean_errors.append(f"row {index}: {exc} — skipped")
            continue
        if not row["title"]:
            clean_errors.append(f"row {index}: missing title — skipped")
            continue
        clean_rows.append(row)
    return clean_rows, clean_errors


def _parse_extension_import(project, contribution, content: bytes, user):
    """Run a PLG import parser inside the fault-isolation boundary."""
    from .extension_svc import invoke_extension, service_for
    key = contribution["extension"]
    service = service_for(key, actor_username=user.username)

    def _run():
        result = contribution["parser"](
            service, project_id=project.id, content=content)
        rows, errors = _extension_import_result_parts(result)
        return _clean_extension_import_rows(rows, errors)

    ok, result = invoke_extension(
        key, f"import format {contribution['format']}", _run)
    if not ok:
        return [], ["The extension import parser failed; details are shown in Settings → Extensions."]
    return result


def _import_preview_response(project):
    upload = request.files.get("csvfile")
    if upload is None or not upload.filename:
        flash("Choose an import file.", "error")
        return redirect(url_for(TM_IMPORT_CASES_ENDPOINT, project_id=project.id))
    content = upload.read()
    format_key = request.form.get("format") or "csv"
    if format_key == "csv":
        text = content.decode("utf-8-sig", errors="replace")
        rows, errors = parse_cases_csv(text)
    else:
        contribution = extension_import_formats().get(format_key)
        if contribution is None:
            flash("Choose a supported import format.", "error")
            return redirect(url_for(TM_IMPORT_CASES_ENDPOINT, project_id=project.id))
        rows, errors = _parse_extension_import(
            project, contribution, content, current_user)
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
        report = apply_import_report(
            project, plan, current_user.username)
        created = report["created"]
        updated = report["updated"]
        skipped = report["skipped"]
        record_audit(current_user.username, "tm.spec.imported",
                     f"{project.code}: +{created} ~{updated} ={skipped}; "
                     f"{report['relations']} relations")
    except RelationError as exc:
        db.session.rollback()
        flash("Import failed — nothing was imported (atomic): "
              f"{exc.message}", "error")
        return redirect(url_for(TM_IMPORT_CASES_ENDPOINT, project_id=project.id))
    except Exception:
        db.session.rollback()
        flash("Import failed — nothing was imported (atomic).", "error")
        return redirect(url_for(TM_IMPORT_CASES_ENDPOINT, project_id=project.id))
    message = (f"Import complete: {created} created, {updated} "
               f"updated, {skipped} skipped")
    if report["relations"]:
        message += f", {report['relations']} relations created"
    if report["relation_errors"]:
        message += ("; relation problems: "
                    + "; ".join(report["relation_errors"][:4]))
        flash(message + ".", "warning")
    else:
        flash(message + ".", "info")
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
                           columns=", ".join(COLUMNS),
                           extension_imports=extension_import_formats(),
                           extension_exports=extension_export_formats())
