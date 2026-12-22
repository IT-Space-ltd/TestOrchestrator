"""Test specification (spec §7.3): suite tree, test cases, versioning.

The controlled review workflow (REV-01) is a depth-phase area; the
status values already exist, and editing an approved case always
creates a new immutable version (VER-01) so no history is ever lost.
"""

from .keyword_svc import (keyword_map_for_versions,
                          version_ids_with_keyword)  # noqa: E402
from .kw_routes import keywords_of  # noqa: E402  (re-exported helper)

import re
from urllib.parse import urlencode

from flask import (abort, flash, jsonify, redirect, render_template, request,
                   url_for)
from flask_login import current_user, login_required
from sqlalchemy.orm import selectinload

from .. import audit_catalogue as audit_events
from ..audit_foundation import (changed_object_fields, created_object_fields,
                                snapshot_object_fields)
from ..extensions import db
from ..models import record_audit
from ..settings import get as get_setting
from . import tm_bp
from .models import (TMCaseRelationType, TMCaseVersionKeyword,
                     TMCustomFieldValue,
                     TMExecutionType, TMImportance, TMKeyword, TMMainStatus,
                     TMReqCaseLink, TMRequirement, TMReviewComment, TMStep,
                     TMSuite, TMTestCase, TMTestCaseVersion,
                     new_id, origin_reference_text)
from .permissions import can, can_any_active_project
from .relation_svc import delete_relations_for_case, relation_rows_for_case
from .routes import _get_project_or_404
from .signatures import (SignatureAuthenticationError,
                         case_has_signed_execution, object_has_signature,
                         prepare_signature, sign_object, signature_comment)
from .template_svc import default_contents
from .version_compare import (compare_case_versions,
                              requested_version_numbers, requested_view_mode)
from .versioning import (case_content_signature,
                         case_version_content_hash,
                         case_version_content_reference,
                         case_version_delete_blocker, case_version_locked,
                         copy_case_version, delete_case_version,
                         initial_status_for_copied_case_version,
                         retire_version_step_attachment_files,
                         version_delete_blocker_explanation)
from .workflow import (WorkflowError, apply_case_transition,
                       content_copy_required, transition_action_for_status,
                       validate_case_transition)

SPEC_EDIT_PERMISSION = "spec.edit"
TM_SPEC_TREE_ENDPOINT = "tm.spec_tree"
TM_CASE_DETAIL_ENDPOINT = "tm.case_detail"
UNKNOWN_SUITE_LABEL = "unknown suite"


# ---------- helpers ----------


def _suite_tree(project_id):
    """Suites nested by parent with per-suite case counts (SPEC-05),
    ordered for display."""
    suites = TMSuite.query.filter_by(project_id=project_id).order_by(
        TMSuite.order, TMSuite.name).all()
    cases = TMTestCase.query.filter_by(project_id=project_id).options(
        selectinload(TMTestCase.versions)).all()
    count_by_suite = {}
    for c in cases:
        count_by_suite[c.suite_id] = count_by_suite.get(c.suite_id, 0) + 1
    children = {}
    for s in suites:
        children.setdefault(s.parent_id, []).append(s)

    def walk(parent_id, depth):
        out = []
        for s in children.get(parent_id, []):
            out.append({"suite": s, "depth": depth,
                        "case_count": count_by_suite.get(s.id, 0)})
            out.extend(walk(s.id, depth + 1))
        return out

    return walk(None, 0), [c for c in cases if c.suite_id is None], cases


def _group_spec_cases(visible_cases):
    by_suite = {}
    root_cases = []
    for case in visible_cases:
        if case.suite_id is None:
            root_cases.append(case)
        else:
            by_suite.setdefault(case.suite_id, []).append(case)
    return by_suite, root_cases


def _spec_include_ids(suites, by_id, visible_cases, filtering, text_filter):
    include_ids = {suite.id for suite in suites}
    if not filtering:
        return include_ids
    include_ids = set()
    needle = (text_filter or "").strip().lower()

    def add_ancestors(suite_id):
        current = by_id.get(suite_id)
        while current is not None and current.id not in include_ids:
            include_ids.add(current.id)
            current = by_id.get(current.parent_id)

    for case in visible_cases:
        if case.suite_id:
            add_ancestors(case.suite_id)
    if needle:
        for suite in suites:
            if needle in suite.name.lower():
                add_ancestors(suite.id)
    return include_ids


def _display_specification_nodes(project_id, visible_cases, filtering=False,
                                 text_filter=""):
    """Nested suite/case nodes for the D20 two-pane specification screen.

    ``visible_cases`` is the server-filtered case list. During filtering a
    suite remains visible when it matches the text itself or is an ancestor of
    a matching case; counts beside the rows describe the currently visible
    direct cases, while total counts disclose the unfiltered direct content.
    """
    suites = TMSuite.query.filter_by(project_id=project_id).order_by(
        TMSuite.order, TMSuite.name).all()
    all_cases = TMTestCase.query.filter_by(project_id=project_id).options(
        selectinload(TMTestCase.versions)).all()
    direct_totals = {}
    for case in all_cases:
        direct_totals[case.suite_id] = direct_totals.get(case.suite_id, 0) + 1
    by_suite, root_cases = _group_spec_cases(visible_cases)

    children = {}
    by_id = {}
    for suite in suites:
        by_id[suite.id] = suite
        children.setdefault(suite.parent_id, []).append(suite)

    include_ids = _spec_include_ids(
        suites, by_id, visible_cases, filtering, text_filter)

    def build(suite):
        child_nodes = [build(child) for child in children.get(suite.id, [])
                       if child.id in include_ids]
        cases = sorted(by_suite.get(suite.id, []), key=_case_order_key)
        child_visible = sum(node["display_count"] for node in child_nodes)
        child_total = sum(node["total_count"] for node in child_nodes)
        return {
            "suite": suite,
            "children": child_nodes,
            "cases": cases,
            "display_count": len(cases),
            "total_count": direct_totals.get(suite.id, 0),
            "aggregate_display_count": len(cases) + child_visible,
            "aggregate_total_count": direct_totals.get(suite.id, 0) + child_total,
        }

    nodes = [build(suite) for suite in children.get(None, [])
             if suite.id in include_ids]
    return nodes, sorted(root_cases, key=_case_order_key)


def _spec_node_map(nodes):
    """Flatten nested display nodes so detail panes can reuse their counts."""
    out = {}
    for node in nodes:
        out[node["suite"].id] = node
        out.update(_spec_node_map(node["children"]))
    return out


def _editable(project, _case=None):
    return can(current_user, project, SPEC_EDIT_PERMISSION) and not project.is_readonly


def _retire_specification_attachment_files(project_id, suite_ids=(), cases=()):
    """STO-09 object-deletion semantics: attachment metadata stays as an
    immutable tombstone, but byte objects leave the destination through the
    durable retrying deletion queue in the same transaction as the object
    deletion. Execution evidence objects are not involved here."""
    from .attachment_models import TMAttachment
    from .storage_jobs import retire_attachment_files
    case_ids = {case.id for case in cases}
    step_ids = {step.id for case in cases for version in case.versions
                for step in version.steps}
    wanted = {"suite": set(suite_ids), "case": case_ids,
              "step": step_ids}
    rows = []
    for row in TMAttachment.query.filter_by(
            project_id=project_id, file_state="stored").all():
        if row.object_type in wanted and \
                row.object_id in wanted[row.object_type]:
            rows.append(row)
    return retire_attachment_files(rows)


def _parse_bulk_steps(bulk: str) -> list[dict]:
    steps = []
    for line in bulk.splitlines():
        line = line.strip("\n")
        if not line.strip():
            continue
        if "\t" in line:
            action, _, expected = line.partition("\t")
        elif " | " in line:
            action, _, expected = line.partition(" | ")
        else:
            action, expected = line, ""
        steps.append({"action": action.strip(),
                      "expected": expected.strip()})
    return steps


def _parse_step_row_inputs(form) -> list[dict]:
    steps = []
    actions = form.getlist("step_action")
    expecteds = form.getlist("step_expected")
    step_ids = form.getlist("step_id")
    for index, (action, expected) in enumerate(zip(actions, expecteds)):
        action, expected = action.strip(), expected.strip()
        if action or expected:
            steps.append({
                "action": action,
                "expected": expected,
                "step_id": (step_ids[index].strip()
                            if index < len(step_ids) else ""),
            })
    return steps


def _parse_steps(form) -> list[dict]:
    """Step rows from the editor (SPEC-11): indexed action/expected
    inputs plus a bulk-paste block of tab/newline separated rows.

    Browser-authored rows optionally carry the persisted step row id purely as
    editing context. It is never trusted without being resolved against the
    version being edited, but preserving it lets draft edits keep attachment
    ownership stable while reordering or rewording steps.
    """
    steps = _parse_step_row_inputs(form)
    bulk = (form.get("steps_bulk") or "").strip()
    if bulk:
        steps.extend(_parse_bulk_steps(bulk))
    return steps


def _write_steps(version_row, steps):
    for i, s in enumerate(steps):
        db.session.add(TMStep(version_id=version_row.id, order=i,
                              action=s["action"][:4000],
                              expected=s["expected"][:4000]))


def _case_form_validation(form) -> tuple[list[str], dict[str, str]]:
    errors = []
    field_errors = {}

    def add(field, message):
        errors.append(message)
        field_errors.setdefault(field, message)

    title = (form.get("title") or "").strip()
    if not title:
        add("title", "Title is required.")
    elif len(title) > 255:
        add("title", "Title must be at most 255 characters.")
    est = (form.get("estimated_minutes") or "").strip()
    if est:
        try:
            if int(est) < 0:
                raise ValueError
        except ValueError:
            add("estimated_minutes",
                "Estimated duration must be a positive number of minutes.")
    if form.get("not_automatable") == "1" and not (
            form.get("not_automatable_reason") or "").strip():
        add("not_automatable_reason",
            "A reason is required when flagging a case as not automatable.")
    return errors, field_errors


def _case_form_errors(form) -> list[str]:
    return _case_form_validation(form)[0]


def _form_execution_type(form, version=None):
    raw = form.get("execution_type")
    if raw is None and version is not None:
        raw = getattr(version.execution_type, "value", version.execution_type)
    return TMExecutionType(
        raw if raw in ("manual", "automated", "both") else "manual")


def _form_importance(form, version=None):
    raw = form.get("importance")
    if raw is None and version is not None:
        raw = getattr(version.importance, "value", version.importance)
    return TMImportance(
        raw if raw in ("high", "medium", "low") else "medium")


def _form_text_field(form, key, version=None):
    if key in form:
        return (form.get(key) or "").strip()
    return (getattr(version, key, "") or "") if version is not None else ""


def _form_steps(form, version=None):
    editor_keys = {"step_action", "step_expected", "steps_bulk"}
    if version is not None and not any(key in form for key in editor_keys):
        if form.get("steps_editor_present") == "1":
            return []
        return [{"action": step.action, "expected": step.expected,
                 "order": step.order, "step_id": step.id}
                for step in version.steps]
    return _parse_steps(form)


def _case_form_value(form, key, default=""):
    if form is not None and key in form:
        return (form.get(key) or "").strip()
    return default or ""


def _version_text_default(version, defaults, key, default_key=""):
    if version is not None:
        return getattr(version, key, "") or ""
    return defaults.get(default_key or key, "") or ""


def _enum_value(value, default):
    if value is None:
        return default
    return getattr(value, "value", value)


def _version_enum_value(version, key, default):
    if version is None:
        return default
    return _enum_value(getattr(version, key), default)


def _case_field_value(case, key, default=""):
    if case is None:
        return default
    return getattr(case, key) or default


def _case_enum_field_value(case, key, default):
    if case is None:
        return default
    return _enum_value(getattr(case, key), default)


def _case_estimated_minutes_value(case):
    if case is None or case.estimated_minutes is None:
        return ""
    return str(case.estimated_minutes)


def _case_not_automatable_value(form, case):
    if form is not None:
        return form.get("not_automatable") == "1"
    return bool(case and case.not_automatable)


def _case_form_text_defaults(case, version, template_defaults) -> dict:
    defaults = template_defaults or {}
    return {
        "title": _version_text_default(version, defaults, "title"),
        "suite_id": _case_field_value(case, "suite_id"),
        "status": _case_enum_field_value(case, "status", "draft"),
        "execution_type": _version_enum_value(
            version, "execution_type", "manual"),
        "importance": _version_enum_value(version, "importance", "medium"),
        "owner": _case_field_value(case, "owner"),
        "estimated_minutes": _case_estimated_minutes_value(case),
        "not_automatable_reason": _case_field_value(
            case, "not_automatable_reason"),
        "summary": _version_text_default(
            version, defaults, "summary", "case_summary"),
        "preconditions": _version_text_default(
            version, defaults, "preconditions", "case_preconditions"),
        "postconditions": _version_text_default(
            version, defaults, "postconditions", "case_postconditions"),
        "steps_bulk": "",
        "change_note": "",
    }


def _case_form_values(form=None, case=None, version=None,
                      template_defaults=None) -> dict:
    values = {
        key: _case_form_value(form, key, default)
        for key, default in _case_form_text_defaults(
            case, version, template_defaults).items()
    }
    values["not_automatable"] = _case_not_automatable_value(form, case)
    return values


def _case_form_render_steps(form=None, version=None,
                            template_defaults=None) -> list[dict]:
    if form is not None:
        rows = _parse_step_row_inputs(form)
    elif version is not None:
        rows = [{"action": step.action, "expected": step.expected,
                 "step_id": step.id} for step in version.steps]
    else:
        rows = []
    if not rows:
        defaults = (template_defaults or {}) if form is None else {}
        rows = [{
            "action": defaults.get("step_action", ""),
            "expected": defaults.get("step_expected", ""),
            "step_id": "",
        }]
    return rows


def _replace_steps_preserving_identity(version_row, steps):
    """Rewrite ordered draft-version steps while retaining matching row ids.

    Step attachments are owned by concrete step rows. Reordering or editing a
    draft must therefore not needlessly delete and recreate every row, or
    permission-checked embedded images would lose their owning object even
    though the logical step is still present.
    """
    existing = {step.id: step for step in version_row.steps}
    used_ids = set()
    used_steps = set()
    for index, row in enumerate(steps):
        step = None
        requested_id = (row.get("step_id") or "").strip()
        if requested_id and requested_id not in used_ids:
            step = existing.get(requested_id)
        if step is None:
            step = TMStep(version_id=version_row.id)
            db.session.add(step)
        step.order = index
        step.action = row["action"][:4000]
        step.expected = row["expected"][:4000]
        if step.id:
            used_ids.add(step.id)
        used_steps.add(step)
    for step in version_row.steps[:]:
        if step not in used_steps:
            db.session.delete(step)


def _apply_case_content_fields(case, version_row, form, source_version=None):
    version_row.title = _form_text_field(form, "title", source_version)
    version_row.summary = _form_text_field(form, "summary", source_version)
    version_row.preconditions = _form_text_field(
        form, "preconditions", source_version)
    version_row.postconditions = _form_text_field(
        form, "postconditions", source_version)
    version_row.execution_type = _form_execution_type(form, source_version)
    version_row.importance = _form_importance(form, source_version)
    case.execution_type = version_row.execution_type
    case.importance = version_row.importance


def _apply_case_unlocked_fields(case, form, include_status=True):
    status = form.get("status") or "draft"
    if include_status and (status in TMMainStatus.__members__ or status in {
            s.value for s in TMMainStatus}):
        case.status = TMMainStatus(status)
    case.owner = (form.get("owner") or "").strip()
    est = (form.get("estimated_minutes") or "").strip()
    case.estimated_minutes = int(est) if est else None
    case.not_automatable = form.get("not_automatable") == "1"
    case.not_automatable_reason = (
        (form.get("not_automatable_reason") or "").strip()
        if case.not_automatable else "")


def _apply_case_fields(case, version_row, form):
    _apply_case_content_fields(case, version_row, form)
    _apply_case_unlocked_fields(case, form)


def _form_content_signature(form, version=None) -> dict:
    return {
        "title": _form_text_field(form, "title", version),
        "summary": _form_text_field(form, "summary", version),
        "preconditions": _form_text_field(form, "preconditions", version),
        "postconditions": _form_text_field(form, "postconditions", version),
        "execution_type": _form_execution_type(form, version).value,
        "importance": _form_importance(form, version).value,
        "steps": [(row["action"], row["expected"])
                  for row in _form_steps(form, version)],
    }


def _case_content_changed(version, form) -> bool:
    if version is None:
        return True
    return case_content_signature(version) != _form_content_signature(form, version)


# ---------- tree ----------


def _spec_filter_values(args):
    keys = ("q", "status", "execution_type", "importance", "keyword",
            "cf_field", "cf_value")
    return {key: (args.get(key) or "").strip() for key in keys}


def _filtered_spec_cases(all_cases, project, filters):
    filtered = all_cases
    q = filters["q"].lower()
    if q:
        filtered = [case for case in filtered
                    if q in case.identifier.lower()
                    or (case.version_row() and q in
                        case.version_row().title.lower())]
    if filters["status"]:
        filtered = [case for case in filtered
                    if case.status.value == filters["status"]]
    if filters["execution_type"]:
        filtered = [case for case in filtered
                    if case.execution_type.value == filters["execution_type"]]
    if filters["importance"]:
        filtered = [case for case in filtered
                    if case.importance.value == filters["importance"]]
    if filters["keyword"]:
        versions_by_case = {case.id: case.version_row() for case in filtered}
        tagged_versions = version_ids_with_keyword(
            filters["keyword"],
            [version.id for version in versions_by_case.values()
             if version is not None])
        filtered = [case for case in filtered
                    if versions_by_case.get(case.id) is not None
                    and versions_by_case[case.id].id in tagged_versions]
    if filters["cf_value"]:
        from .cf_routes import filter_cases_by_custom_field
        filtered = filter_cases_by_custom_field(
            filtered, project, filters["cf_field"], filters["cf_value"])
    return filtered


def _spec_filtering_active(filters):
    return bool(filters["q"] or filters["status"] or filters["execution_type"]
                or filters["importance"] or filters["keyword"]
                or filters["cf_value"])


def _selected_spec_objects(project, args, display_nodes, root_cases):
    selected_case = None
    selected_suite = None
    selected_case_id = (args.get("case") or "").strip()
    selected_suite_id = (args.get("suite") or "").strip()
    if selected_case_id:
        candidate = db.session.get(TMTestCase, selected_case_id)
        if candidate is not None and candidate.project_id == project.id:
            selected_case = candidate
    elif selected_suite_id:
        candidate = db.session.get(TMSuite, selected_suite_id)
        if candidate is not None and candidate.project_id == project.id:
            selected_suite = candidate
    if selected_case is None and selected_suite is None:
        if display_nodes:
            selected_suite = display_nodes[0]["suite"]
        elif root_cases:
            selected_case = root_cases[0]
    return selected_case, selected_suite


@tm_bp.route("/projects/<project_id>/spec")
@login_required
def spec_tree(project_id):
    """SPEC-01/04/05: the specification tree with filters — matching
    nodes render with their ancestors."""
    project = _get_project_or_404(project_id)
    tree, _root_cases, all_cases = _suite_tree(project.id)
    filters = _spec_filter_values(request.args)
    filtered = _filtered_spec_cases(all_cases, project, filters)
    filtering = _spec_filtering_active(filters)
    visible = filtered if filtering else all_cases
    by_suite, root_cases_out = _group_spec_cases(visible)
    display_nodes, root_cases_out = _display_specification_nodes(
        project.id, visible, filtering=filtering, text_filter=filters["q"])
    selected_case, selected_suite = _selected_spec_objects(
        project, request.args, display_nodes, root_cases_out)

    filter_keys = ("q", "status", "execution_type", "importance", "keyword",
                   "cf_field", "cf_value")

    def selection_url(suite_id=None, case_id=None):
        params = {key: request.args.get(key) for key in filter_keys
                  if request.args.get(key)}
        if suite_id:
            params["suite"] = suite_id
        if case_id:
            params["case"] = case_id
        query = urlencode(params)
        return url_for(TM_SPEC_TREE_ENDPOINT, project_id=project.id) + \
            (f"?{query}" if query else "")

    from .cf_routes import fields_for
    case_fields = fields_for(project.id, "case") \
        if project.opt_custom_fields else []
    from .attachment_routes import attachment_map
    suite_attachment_map = attachment_map(
        current_user, project, "suite",
        [row["suite"].id for row in tree])
    return render_template(
        "tm/spec_tree.html", project=project, tree=tree,
        include_tiptap=True,
        display_nodes=display_nodes,
        spec_node_map=_spec_node_map(display_nodes),
        cases=all_cases, by_suite=by_suite, root_cases=root_cases_out,
        filtering=filtering,
        selected_case=selected_case, selected_suite=selected_suite,
        selected_version=(selected_case.version_row()
                          if selected_case is not None else None),
        selection_url=selection_url,
        statuses=list(TMMainStatus), types=list(TMExecutionType),
        importances=list(TMImportance),
        editable=_editable(project),
        copy_available=can_any_active_project(current_user, SPEC_EDIT_PERMISSION),
        copy_history_available=can(current_user, project, "copy.history"),
        xml_exchange_available=can(current_user, project, "import_export"),
        suite_attachment_map=suite_attachment_map,
        suite_origin_map={row["suite"].id: origin_reference_text(row["suite"])
                          for row in tree},
        case_origin_map={case.id: origin_reference_text(case)
                         for case in all_cases},
        keywords=TMKeyword.query.filter_by(project_id=project.id)
        .order_by(TMKeyword.name).all(),
        case_fields=case_fields,
        args=request.args)


@tm_bp.route("/projects/<project_id>/suites/new", methods=["POST"])
@login_required
def suite_new(project_id):
    project = _get_project_or_404(project_id)
    if not _editable(project):
        abort(403)
    name = (request.form.get("name") or "").strip()
    if not name:
        flash("Suite name is required.", "error")
        return redirect(url_for(TM_SPEC_TREE_ENDPOINT, project_id=project.id))
    parent_id = (request.form.get("parent_id") or "").strip() or None
    if parent_id:
        parent = db.session.get(TMSuite, parent_id)
        if parent is None or parent.project_id != project.id:
            abort(400)
    suite = TMSuite(
        project_id=project.id, parent_id=parent_id, name=name[:255],
        description=(request.form.get("description") or "").strip(),
        details=(request.form.get("details") or "").strip())
    db.session.add(suite)
    db.session.flush()
    record_audit(current_user.username, "tm.suite.created",
                 f"{project.code}: {name}",
                 object_type="test_suite", object_id=suite.id,
                 project_id=project.id,
                 changes=created_object_fields(
                     suite, ("parent_id", "name", "description", "details",
                             "order")))
    flash(f"Suite {name} created.", "info")
    return redirect(url_for(TM_SPEC_TREE_ENDPOINT, project_id=project.id))


def _suite_parent_cycle(suite, new_parent) -> bool:
    cursor = new_parent
    seen = set()
    while cursor and cursor not in seen:
        seen.add(cursor)
        if cursor == suite.id:
            return True
        row = db.session.get(TMSuite, cursor)
        cursor = row.parent_id if row else None
    return False


def _validate_suite_parent(project, new_parent):
    if not new_parent:
        return
    parent = db.session.get(TMSuite, new_parent)
    if parent is None or parent.project_id != project.id:
        abort(400)


def _move_wants_json() -> bool:
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


def _move_response(project, message, status=200, extra=None):
    if _move_wants_json():
        payload = {"ok": status < 400, "message": message}
        payload.update(extra or {})
        return jsonify(payload), status
    flash(message, "error" if status >= 400 else "info")
    return redirect(url_for(TM_SPEC_TREE_ENDPOINT, project_id=project.id))


def _move_permission_denied(project, message):
    if _move_wants_json():
        return _move_response(project, message, 403)
    abort(403)


def _suite_location_labels(suite_ids):
    labels = {None: "tree root"}
    wanted = {suite_id for suite_id in suite_ids if suite_id}
    if wanted:
        for suite in TMSuite.query.filter(TMSuite.id.in_(wanted)).all():
            labels[suite.id] = suite.name
    return labels


def _move_target_suite(project, raw_suite_id):
    suite_id = (raw_suite_id or "").strip() or None
    if suite_id is None:
        return None, None
    suite = db.session.get(TMSuite, suite_id)
    if suite is None or suite.project_id != project.id:
        return None, "Choose a suite in this project."
    return suite, None


def _case_order_key(row):
    return ((row.order or 0), row.identifier or "", row.id)


def _ordered_cases_in_suite(project_id, suite_id):
    rows = TMTestCase.query.filter_by(
        project_id=project_id, suite_id=suite_id).all()
    return sorted(rows, key=_case_order_key)


def _ordered_suites_in_parent(project_id, parent_id):
    rows = TMSuite.query.filter_by(
        project_id=project_id, parent_id=parent_id).all()
    return sorted(rows, key=lambda row: ((row.order or 0), row.name, row.id))


def _resequence_cases(project_id, suite_id, moving_cases, anchor_case=None,
                      drop_position=None):
    """Write contiguous sibling order and return whether logical order changed."""
    rows = _ordered_cases_in_suite(project_id, suite_id)
    before_ids = [row.id for row in rows]
    moving_ids = {row.id for row in moving_cases}
    base = [row for row in rows if row.id not in moving_ids]
    insert_at = len(base)
    if anchor_case is not None:
        for index, row in enumerate(base):
            if row.id == anchor_case.id:
                insert_at = index + (1 if drop_position == "after" else 0)
                break
    final_rows = base[:insert_at] + list(moving_cases) + base[insert_at:]
    for index, row in enumerate(final_rows, 1):
        row.order = index
    return before_ids != [row.id for row in final_rows]


def _resequence_suites(project_id, parent_id, moving_suite, anchor_suite=None,
                       drop_position=None):
    """Write contiguous sibling order and return whether logical order changed."""
    rows = _ordered_suites_in_parent(project_id, parent_id)
    before_ids = [row.id for row in rows]
    base = [row for row in rows if row.id != moving_suite.id]
    insert_at = len(base)
    if anchor_suite is not None:
        for index, row in enumerate(base):
            if row.id == anchor_suite.id:
                insert_at = index + (1 if drop_position == "after" else 0)
                break
    final_rows = base[:insert_at] + [moving_suite] + base[insert_at:]
    for index, row in enumerate(final_rows, 1):
        row.order = index
    return before_ids != [row.id for row in final_rows]


def _valid_drop_position(value):
    return value in {"before", "after"}


def _case_move_anchor(project, target_id, cases):
    raw_anchor = (request.form.get("anchor_case_id") or "").strip()
    position = (request.form.get("drop_position") or "").strip()
    if not raw_anchor:
        if position:
            return None, None, "A drop position requires an anchor test case."
        return None, None, None
    if not _valid_drop_position(position):
        return None, None, "Drop position must be before or after."
    anchor_case = db.session.get(TMTestCase, raw_anchor)
    if anchor_case is None or anchor_case.project_id != project.id:
        return None, None, "Choose an anchor test case in this project."
    if anchor_case.suite_id != target_id:
        return None, None, "The anchor test case must be in the target location."
    if anchor_case.id in {case.id for case in cases}:
        return None, None, "A selected test case cannot be its own drop anchor."
    return anchor_case, position, None


def _suite_move_anchor(project, suite, requested_parent):
    raw_anchor = (request.form.get("anchor_suite_id") or "").strip()
    position = (request.form.get("drop_position") or "").strip()
    if not raw_anchor:
        if position:
            return None, None, requested_parent, "A drop position requires an anchor suite."
        return None, None, requested_parent, None
    if not _valid_drop_position(position):
        return None, None, requested_parent, "Drop position must be before or after."
    anchor_suite = db.session.get(TMSuite, raw_anchor)
    if anchor_suite is None or anchor_suite.project_id != project.id:
        return None, None, requested_parent, "Choose an anchor suite in this project."
    if anchor_suite.id == suite.id:
        return None, None, requested_parent, "A suite cannot be its own drop anchor."
    if requested_parent and requested_parent != anchor_suite.parent_id:
        return None, None, requested_parent, "The anchor suite must be in the target parent location."
    return anchor_suite, position, anchor_suite.parent_id, None


def _validated_suite_move_target(project, suite):
    requested_parent = (request.form.get("parent_id")
                        or request.form.get("target_parent_id")
                        or "").strip() or None
    anchor_suite, drop_position, new_parent, anchor_error = _suite_move_anchor(
        project, suite, requested_parent)
    if anchor_error:
        return (anchor_suite, drop_position, new_parent,
                _move_response(project, anchor_error, 400))
    if new_parent:
        parent = db.session.get(TMSuite, new_parent)
        if parent is None or parent.project_id != project.id:
            return (anchor_suite, drop_position, new_parent,
                    _move_response(
                        project, "Choose a parent suite in this project.", 400))
    if _suite_parent_cycle(suite, new_parent):
        return (anchor_suite, drop_position, new_parent,
                _move_response(
                    project,
                    "A suite cannot be moved into itself or its own descendant.",
                    409))
    return anchor_suite, drop_position, new_parent, None


def _apply_suite_move(project, suite, new_parent, anchor_suite=None,
                      drop_position=None):
    old_parent = suite.parent_id
    append_at_end = request.form.get("append_at_end") == "1"
    if old_parent == new_parent and anchor_suite is None and not append_at_end:
        return _move_response(
            project, "The suite is already in that location.", 200,
            {"moved": 0, "parent_id": new_parent})
    order_changed = _resequence_suites(
        project.id, new_parent, suite, anchor_suite, drop_position)
    if old_parent == new_parent and not order_changed:
        return _move_response(
            project, "The suite is already in that location.", 200,
            {"moved": 0, "parent_id": new_parent,
             "anchor_suite_id": anchor_suite.id if anchor_suite else None,
             "drop_position": drop_position})
    labels = _suite_location_labels((old_parent, new_parent))
    suite.parent_id = new_parent
    record_audit(
        current_user.username, "tm.suite.moved",
        f"{project.code}: {suite.name}: "
        f"{labels.get(old_parent, UNKNOWN_SUITE_LABEL)} -> "
        f"{labels.get(new_parent, UNKNOWN_SUITE_LABEL)}")
    return _move_response(
        project,
        f"Moved suite {suite.name} to "
        f"{labels.get(new_parent, 'the selected location')}.",
        200, {"moved": 1, "parent_id": new_parent,
              "anchor_suite_id": anchor_suite.id if anchor_suite else None,
              "drop_position": drop_position})


def _cases_requested_for_move(project):
    case_ids = list(dict.fromkeys(
        request.form.getlist("case_ids") + request.form.getlist("case_id")))
    if not case_ids:
        return [], _move_response(
            project, "Choose at least one test case to move.", 400)
    cases = []
    for case_id in case_ids:
        case = db.session.get(TMTestCase, case_id)
        if case is None or case.project_id != project.id:
            return [], _move_response(
                project, "Every moved test case must belong to this project.",
                400)
        cases.append(case)
    return cases, None


def _apply_case_move(project, cases, target_id, anchor_case=None,
                     drop_position=None, append_at_end=False):
    positional = anchor_case is not None
    moving_cases = (list(cases) if positional or append_at_end else
                    [case for case in cases if case.suite_id != target_id])
    moved = [(case, case.suite_id, case.order) for case in moving_cases]
    labels = _suite_location_labels(
        [target_id] + [old_suite for _case, old_suite, _order in moved])
    if not moved:
        return 0, labels
    order_changed = _resequence_cases(
        project.id, target_id, moving_cases, anchor_case, drop_position)
    for case, _old_suite, _old_order in moved:
        case.suite_id = target_id
    effective = [
        (case, old_suite, old_order)
        for case, old_suite, old_order in moved
        if old_suite != target_id or
        ((positional or append_at_end) and order_changed)]
    if not effective:
        return 0, labels
    from ..audit_foundation import write_audit_record
    for case, old_suite, old_order in effective:
        changes = {"suite_id": {"old": old_suite or "",
                                "new": target_id or ""}}
        if old_order != case.order:
            changes["order"] = {"old": old_order, "new": case.order}
        write_audit_record(
            current_user.username, "tm.case.moved",
            f"{project.code}: {case.identifier}: "
            f"{labels.get(old_suite, UNKNOWN_SUITE_LABEL)} -> "
            f"{labels.get(target_id, UNKNOWN_SUITE_LABEL)}",
            actor_user=current_user, object_type="test_case",
            object_id=case.id, project_id=project.id,
            changes=changes)
    return len(effective), labels


def _move_result_message(count, labels, target_id):
    if not count:
        return "Selected test cases are already in that location."
    return (f"Moved {count} test case{'s' if count != 1 else ''} "
            f"to {labels.get(target_id, 'the selected location')}.")


@tm_bp.route("/projects/<project_id>/spec/cases/move", methods=["POST"])
@login_required
def spec_cases_move(project_id):
    """Move one or more cases to a suite or the specification root.

    Suite membership is organizational case-level metadata rather than version
    content. Moving therefore never creates a version copy, needs no change
    note and is valid for cases in every workflow state, including locked or
    approved cases.
    """
    project = _get_project_or_404(project_id)
    if not _editable(project):
        return _move_permission_denied(
            project, "You do not have permission to move test cases.")
    cases, error_response = _cases_requested_for_move(project)
    if error_response is not None:
        return error_response
    raw_target_suite = (request.form.get("target_suite_id")
                        if "target_suite_id" in request.form
                        else request.form.get("suite_id"))
    target_suite, target_error = _move_target_suite(
        project, raw_target_suite)
    if target_error:
        return _move_response(project, target_error, 400)
    target_id = target_suite.id if target_suite is not None else None
    anchor_case, drop_position, anchor_error = _case_move_anchor(
        project, target_id, cases)
    if anchor_error:
        return _move_response(project, anchor_error, 400)
    count, labels = _apply_case_move(
        project, cases, target_id, anchor_case, drop_position,
        append_at_end=request.form.get("append_at_end") == "1")
    db.session.commit()
    message = _move_result_message(count, labels, target_id)
    return _move_response(
        project, message, 200,
        {"moved": count, "target_suite_id": target_id,
         "anchor_case_id": anchor_case.id if anchor_case else None,
         "drop_position": drop_position})


@tm_bp.route("/projects/<project_id>/suites/<suite_id>/move", methods=["POST"])
@login_required
def suite_move(project_id, suite_id):
    """Move a suite under another suite or back to the tree root.

    The server is the authoritative cycle guard: a drop or form post can never
    move a suite into itself or any suite already inside its subtree.
    """
    project = _get_project_or_404(project_id)
    if not _editable(project):
        return _move_permission_denied(
            project, "You do not have permission to move suites.")
    suite = db.session.get(TMSuite, suite_id)
    if suite is None or suite.project_id != project.id:
        return _move_response(project, "Suite not found in this project.", 404)
    anchor_suite, drop_position, new_parent, target_error = (
        _validated_suite_move_target(project, suite))
    if target_error is not None:
        return target_error
    return _apply_suite_move(
        project, suite, new_parent, anchor_suite, drop_position)


@tm_bp.route("/projects/<project_id>/suites/<suite_id>/edit", methods=["POST"])
@login_required
def suite_edit(project_id, suite_id):
    project = _get_project_or_404(project_id)
    if not _editable(project):
        abort(403)
    suite = db.session.get(TMSuite, suite_id)
    if suite is None or suite.project_id != project.id:
        abort(404)
    suite_fields = ("name", "description", "details", "parent_id")
    before = snapshot_object_fields(suite, suite_fields)
    name = (request.form.get("name") or "").strip()
    if name:
        suite.name = name[:255]
    suite.description = (request.form.get("description") or "").strip()
    suite.details = (request.form.get("details") or "").strip()
    # SPEC-03 move: reparent, never into own descendant.
    new_parent = (request.form.get("parent_id") or "").strip() or None
    if new_parent != suite.parent_id:
        if _suite_parent_cycle(suite, new_parent):
            flash("A suite cannot be moved into itself or its own "
                  "descendant.", "error")
            return redirect(url_for(TM_SPEC_TREE_ENDPOINT, project_id=project.id))
        _validate_suite_parent(project, new_parent)
        suite.parent_id = new_parent
    record_audit(current_user.username, "tm.suite.updated",
                 f"{project.code}: {suite.name}",
                 object_type="test_suite", object_id=suite.id,
                 project_id=project.id,
                 changes=changed_object_fields(suite, before, suite_fields))
    flash("Suite saved.", "info")
    return redirect(url_for(TM_SPEC_TREE_ENDPOINT, project_id=project.id))


def _suite_subtree_ids(suite_id):
    ids = [suite_id]
    for child in TMSuite.query.filter_by(parent_id=suite_id).all():
        ids.extend(_suite_subtree_ids(child.id))
    return ids


def _suite_delete_reason():
    from ..audit_foundation import (AuditReasonRequired, require_valid_reason)
    try:
        return require_valid_reason(
            audit_events.AUDIT_EVENT_TM_OBJECT_DELETED, request.form.get("reason"))
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return None


def _delete_suite_contents(ids, cases):
    relations_removed = 0
    for case in cases:
        relations_removed += _delete_case_dependent_rows(case)
        for version in case.versions:
            db.session.delete(version)
        db.session.delete(case)
    for sid in reversed(ids):
        row = db.session.get(TMSuite, sid)
        if row:
            db.session.delete(row)
    return relations_removed


def _write_suite_delete_audit(project, suite, suite_id, cases, child_suites,
                              relations_removed, reason):
    from ..audit_foundation import write_audit_record
    audit_detail = (f"{project.code}: {suite.name} "
                    f"({len(cases)} cases, {child_suites} child suites)")
    if relations_removed:
        audit_detail += f"; {relations_removed} relations removed"
    write_audit_record(
        current_user.username, "tm.suite.deleted", audit_detail,
        actor_user=current_user, object_type="test_suite", object_id=suite_id,
        project_id=project.id, reason=reason,
        changes={"test_suite": {"old": suite.name, "new": ""}},
        enforce_reason=True)


@tm_bp.route("/projects/<project_id>/suites/<suite_id>/delete",
             methods=["POST"])
@login_required
def suite_delete(project_id, suite_id):
    """SPEC-03: empty suites delete directly; non-empty suites need the
    explicit delete-with-contents confirmation. Cases with executions
    are protected (SPEC-30) — execution records arrive with the manual
    execution area; the protection hook is already enforced here."""
    project = _get_project_or_404(project_id)
    if not _editable(project):
        abort(403)
    suite = db.session.get(TMSuite, suite_id)
    if suite is None or suite.project_id != project.id:
        abort(404)

    ids = _suite_subtree_ids(suite.id)
    child_suites = len(ids) - 1
    cases = TMTestCase.query.filter(TMTestCase.suite_id.in_(ids)).all()
    if (cases or child_suites) and request.form.get("with_contents") != "1":
        flash(f"Suite is not empty ({len(cases)} cases, {child_suites} "
              "child suites) — confirm delete-with-contents explicitly.",
              "error")
        return redirect(url_for(TM_SPEC_TREE_ENDPOINT, project_id=project.id))
    signed_cases = [case.identifier for case in cases
                    if object_has_signature("case", case.id) or
                    case_has_signed_execution(case.id)]
    if signed_cases:
        flash("Suite delete-with-contents left everything unchanged: "
              "signed test cases and results must remain available as evidence "
              f"({', '.join(signed_cases[:5])}). Set them Obsolete instead.",
              "error")
        return redirect(url_for(TM_SPEC_TREE_ENDPOINT, project_id=project.id))
    reason = _suite_delete_reason()
    if reason is None:
        return redirect(url_for(TM_SPEC_TREE_ENDPOINT, project_id=project.id))
    _retire_specification_attachment_files(project.id, suite_ids=ids,
                                           cases=cases)
    relations_removed = _delete_suite_contents(ids, cases)
    _write_suite_delete_audit(project, suite, suite_id, cases, child_suites,
                              relations_removed, reason)
    db.session.commit()
    flash("Suite deleted.", "info")
    return redirect(url_for(TM_SPEC_TREE_ENDPOINT, project_id=project.id))


# ---------- test cases ----------


def _render_case_form(project, case=None, version=None, form=None,
                      errors=None, field_errors=None):
    suites = TMSuite.query.filter_by(project_id=project.id).order_by(
        TMSuite.name).all()
    if case is None:
        template_defaults = default_contents(
            current_user, project,
            ("case_summary", "case_preconditions", "case_postconditions",
             "step_action", "step_expected"))
    else:
        template_defaults = {}
    return render_template(
        "tm/case_form.html", project=project, case=case, version=version,
        include_tiptap=True,
        suites=suites, statuses=list(TMMainStatus),
        types=list(TMExecutionType), importances=list(TMImportance),
        steps=_case_form_render_steps(form, version, template_defaults),
        template_defaults=template_defaults,
        values=_case_form_values(form, case, version, template_defaults),
        errors=errors or [], field_errors=field_errors or {},
        content_locked=case_version_locked(version),
        content_copy_required=content_copy_required(
            case, version, bool(get_setting("tm_always_version", False)))
        if case is not None and version is not None else False)


@tm_bp.route("/projects/<project_id>/cases/new", methods=["GET", "POST"])
@login_required
def case_new(project_id):
    project = _get_project_or_404(project_id)
    if not _editable(project):
        abort(403)
    if request.method == "POST":
        errors, field_errors = _case_form_validation(request.form)
        if not errors:
            suite_id = (request.form.get("suite_id") or "").strip() or None
            if suite_id and (db.session.get(TMSuite, suite_id) is None or
                             db.session.get(TMSuite,
                                            suite_id).project_id != project.id):
                abort(400)
            case = TMTestCase(project_id=project.id, suite_id=suite_id,
                              created_by=current_user.username)
            case.identifier = project.next_identifier("TC")
            db.session.add(case)
            db.session.flush()
            version = TMTestCaseVersion(
                case_id=case.id, version=1, author=current_user.username,
                change_note=(request.form.get("change_note") or
                             "Initial version").strip())
            _apply_case_fields(case, version, request.form)
            db.session.add(version)
            db.session.flush()
            _write_steps(version, _parse_steps(request.form))
            record_audit(
                current_user.username, "tm.case.created", case.identifier,
                object_type="test_case", object_id=case.id,
                project_id=project.id,
                content_reference=case_version_content_reference(version),
                content_hash=case_version_content_hash(version))
            from .extension_svc import notify_after_save
            notify_after_save("case", project.id, case.id,
                              actor_username=current_user.username,
                              summary=f"created {case.identifier}")
            flash(f"Test case {case.identifier} created.", "info")
            return redirect(url_for(TM_CASE_DETAIL_ENDPOINT, project_id=project.id,
                                    case_id=case.id))
        return _render_case_form(
            project, form=request.form, errors=errors,
            field_errors=field_errors), 400
    return _render_case_form(project)


def _requested_keyword_version(case):
    raw = (request.args.get("keyword_version") or "").strip()
    if not raw:
        return case.version_row()
    try:
        number = int(raw)
    except ValueError:
        abort(404)
    version = case.version_row(number)
    if version is None:
        abort(404)
    return version


@tm_bp.route("/projects/<project_id>/cases/<case_id>")
@login_required
def case_detail(project_id, case_id):
    project = _get_project_or_404(project_id)
    case = db.session.get(TMTestCase, case_id)
    if case is None or case.project_id != project.id:
        abort(404)
    version = case.version_row()
    keyword_version = _requested_keyword_version(case)
    req_link_rows = []
    if project.opt_requirements:
        for link in TMReqCaseLink.query.filter_by(case_id=case.id).all():
            req = db.session.get(TMRequirement, link.requirement_id)
            if req is not None:
                req_link_rows.append({
                    "requirement": req, "link": link,
                    "outdated": link.requirement_version
                    != req.current_version})
    from .attachment_routes import attachment_map, attachment_rows
    from .link_svc import object_panel_tm
    step_rows = attachment_map(
        current_user, project, "step",
        [step.id for step in version.steps] if version else [])
    issue_links = []
    if project.opt_issue_tracker:
        from .issue_models import TMIssueLink
        from .issue_svc import issue_display_rows, issue_link_visible
        issue_links = issue_display_rows([
            link for link in TMIssueLink.query.filter_by(case_id=case.id)
            .order_by(TMIssueLink.created_at.desc(), TMIssueLink.id.desc())
            .all()
            if issue_link_visible(current_user, link)])
    from .repo_routes import script_link_context
    from .extension_svc import render_extension_panels
    repository_ctx = script_link_context(project, case, version)
    extension_panels = render_extension_panels(
        "case", project,
        {"object_type": "case", "project_id": project.id,
         "case_id": case.id, "identifier": case.identifier},
        current_user)
    from .signatures import signatures_for_object
    signature_map = {}
    for signature in signatures_for_object("case", case.id):
        try:
            version_number = int(signature.object_version)
        except (TypeError, ValueError):
            continue
        signature_map.setdefault(version_number, []).append(signature)
    return render_template("tm/case_detail.html", project=project,
                           case=case, version=version,
                           extension_panels=extension_panels,
                           **repository_ctx,
                           link_panel=object_panel_tm(
                               current_user, project, "case", case.id),
                           case_attachments=attachment_rows(
                               current_user, project, "case", case.id),
                           step_attachment_map=step_rows,
                           keywords=keywords_of(keyword_version),
                           keyword_version=keyword_version,
                           version_keyword_map=keyword_map_for_versions(
                               [row.id for row in case.versions]),
                           origin_text=origin_reference_text(case),
                           transitions=_transitions_ctx(current_user, project, case),
                           cf_rows=_cf_ctx(project, case),
                           review_comments=TMReviewComment.query.filter_by(case_id=case.id).order_by(TMReviewComment.created_at.desc()).all(),
                           requirements=(TMRequirement.query.filter_by(
                               project_id=project.id).all()
                               if project.opt_requirements else None),
                           req_linked=[row["requirement"] for row in req_link_rows],
                           req_link_rows=req_link_rows,
                           all_keywords=TMKeyword.query.filter_by(
                               project_id=project.id)
                           .order_by(TMKeyword.name).all(),
                           editable=_editable(project),
                           version_states={
                               row.version: {
                                   "locked": case_version_locked(row),
                                   "delete_blocker": case_version_delete_blocker(row),
                               } for row in case.versions},
                           blocker_explanation=(
                               version_delete_blocker_explanation),
                           signature_map=signature_map,
                           current_signatures=signature_map.get(
                               case.current_version, []),
                           issue_links=issue_links,
                           relation_rows=relation_rows_for_case(case),
                           relation_candidates=TMTestCase.query.filter(
                               TMTestCase.project_id == project.id,
                               TMTestCase.id != case.id).order_by(
                               TMTestCase.identifier).all(),
                           relation_types=list(TMCaseRelationType),
                           can_manage_relations=can(
                               current_user, project, "relations.manage")
                           and not project.is_readonly,
                           can_manage_issues=False,
                           current_return_to=request.path,
                           copy_available=can_any_active_project(
                               current_user, SPEC_EDIT_PERMISSION))


@tm_bp.route("/projects/<project_id>/cases/<case_id>/compare")
@login_required
def case_compare(project_id, case_id):
    """VER-10/11/13/14: read-only word- and step-level case comparison."""
    project = _get_project_or_404(project_id)
    case = db.session.get(TMTestCase, case_id)
    if case is None or case.project_id != project.id:
        abort(404)
    try:
        left_no, right_no = requested_version_numbers(
            request.args, case.current_version)
        view_mode = requested_view_mode(request.args)
    except ValueError:
        abort(400)
    versions = TMTestCaseVersion.query.filter_by(case_id=case.id).order_by(
        TMTestCaseVersion.version).all()
    available = {row.version for row in versions}
    if left_no not in available or right_no not in available:
        abort(404)
    compared = TMTestCaseVersion.query.filter(
        TMTestCaseVersion.case_id == case.id,
        TMTestCaseVersion.version.in_((left_no, right_no))).options(
        selectinload(TMTestCaseVersion.steps)).all()
    by_number = {row.version: row for row in compared}
    left = by_number.get(left_no)
    right = by_number.get(right_no)
    if left is None or right is None:
        abort(404)
    comparison = compare_case_versions(project, case, left, right)
    return render_template("tm/version_compare.html", project=project,
                           comparison=comparison, versions=versions,
                           view_mode=view_mode)


def _case_edit_validation(case, version, form):
    errors, field_errors = _case_form_validation(form)
    content_changed = _case_content_changed(version, form)
    locked = case_version_locked(version)
    always_version = bool(get_setting("tm_always_version", False))
    policy_copies = content_copy_required(case, version, always_version)
    needs_new_version = content_changed and policy_copies
    note = (form.get("change_note") or "").strip()
    if needs_new_version and not note:
        reason = "a version with execution results" if locked else \
            "a version covered by the project's versioning workflow"
        message = ("A change note is required when editing "
                   f"{reason}.")
        errors.append(message)
        field_errors.setdefault("change_note", message)
    return errors, field_errors, needs_new_version, note, content_changed, locked


_ATTACHMENT_REF_RE = re.compile(r"attachment:([A-Za-z0-9]+)")


def _remap_step_attachment_references(text, id_map):
    if not text or not id_map:
        return text or ""

    def replace(match):
        old_id = match.group(1)
        return f"attachment:{id_map.get(old_id, old_id)}"

    return _ATTACHMENT_REF_RE.sub(replace, text)


def _source_step_for_form_row(row, index, source_steps, source_by_id,
                              used_source_ids, positional_fallback):
    requested_id = (row.get("step_id") or "").strip()
    source_step = source_by_id.get(requested_id)
    if source_step is not None and source_step.id not in used_source_ids:
        return source_step
    if not positional_fallback or index >= len(source_steps):
        return None
    positional = source_steps[index]
    if positional.id in used_source_ids:
        return None
    return positional


def _copy_one_step_attachment(project, source_attachment, target_step):
    from .attachment_models import (AttachmentValidationError, TMAttachment)
    from .storage_svc import (PURPOSE_ATTACHMENT, TMStorageError,
                              copy_attachment_file, object_exists)

    if source_attachment.file_state != "stored":
        return ""
    copied_id = new_id()
    try:
        if not object_exists(source_attachment, PURPOSE_ATTACHMENT):
            return ""
        relative, destination = copy_attachment_file(
            source_attachment, project.id, copied_id)
    except (AttachmentValidationError, OSError, TMStorageError):
        return ""
    db.session.add(TMAttachment(
        id=copied_id, project_id=project.id, object_type="step",
        object_id=target_step.id,
        filename=source_attachment.filename,
        content_type=source_attachment.content_type,
        size_bytes=source_attachment.size_bytes,
        checksum_sha256=source_attachment.checksum_sha256,
        storage_path=relative, storage_destination=destination,
        description=source_attachment.description,
        uploaded_by=current_user.username,
        uploaded_by_id=getattr(current_user, "id", None)))
    return copied_id


def _copy_step_attachments(project, source_step, target_step):
    from .attachment_models import TMAttachment

    attachments = TMAttachment.query.filter_by(
        project_id=project.id, object_type="step",
        object_id=source_step.id).order_by(TMAttachment.created_at).all()
    id_map = {}
    for source_attachment in attachments:
        copied_id = _copy_one_step_attachment(
            project, source_attachment, target_step)
        if copied_id:
            id_map[source_attachment.id] = copied_id
    if id_map:
        target_step.action = _remap_step_attachment_references(
            target_step.action, id_map)
        target_step.expected = _remap_step_attachment_references(
            target_step.expected, id_map)


def _copy_step_attachments_for_version(project, source_version, new_version,
                                       form_steps):
    """Copy step-owned files onto their replacement rows in a copied version.

    Step attachments are polymorphic by concrete step id, so creating a new
    version (and therefore new step rows) would otherwise leave embedded
    ``attachment:<id>`` images owned by the immutable old rows. The visible
    editor rows carry source step ids as untrusted context; each id is
    resolved only inside the source version. Once any posted id resolves,
    the submission is identity-aware and blank rows are new steps; positional
    matching is only a fallback for legacy posts with no usable step ids.
    """
    target_steps = sorted(new_version.steps, key=lambda row: row.order)
    source_steps = sorted(source_version.steps, key=lambda row: row.order)
    source_by_id = {row.id: row for row in source_steps}
    positional_fallback = not any(
        (row.get("step_id") or "").strip() in source_by_id
        for row in form_steps)
    used_source_ids = set()
    for index, row in enumerate(form_steps):
        if index >= len(target_steps):
            break
        source_step = _source_step_for_form_row(
            row, index, source_steps, source_by_id, used_source_ids,
            positional_fallback)
        if source_step is None:
            continue
        used_source_ids.add(source_step.id)
        _copy_step_attachments(project, source_step, target_steps[index])


def _copy_case_version_for_edit(project, case, version, form, note):
    form_steps = _form_steps(form, version)
    new_version = copy_case_version(
        case, version, current_user.username, note, steps=form_steps)
    db.session.flush()
    _copy_step_attachments_for_version(
        project, version, new_version, form_steps)
    _apply_case_content_fields(case, new_version, form, source_version=version)
    return new_version


def _write_case_edit_version(project, case, version, form, needs_new_version,
                             note, content_changed):
    if needs_new_version:
        new_version = _copy_case_version_for_edit(
            project, case, version, form, note)
        case.status = initial_status_for_copied_case_version(project)
        return new_version
    if content_changed:
        old_steps = case_content_signature(version)["steps"]
        new_steps = _form_content_signature(form, version)["steps"]
        _apply_case_content_fields(case, version, form, source_version=version)
        if old_steps != new_steps:
            _replace_steps_preserving_identity(
                version, _form_steps(form, version))
            db.session.flush()
    return version


def _validate_case_edit_suite(project, case, form):
    suite_id = (form.get("suite_id") or "").strip() or None
    if suite_id == case.suite_id:
        return
    if suite_id:
        suite = db.session.get(TMSuite, suite_id)
        if suite is None or suite.project_id != project.id:
            abort(400)
    case.suite_id = suite_id


def _save_case_edit(project, case, version, form, needs_new_version, note,
                    content_changed):
    source_number = version.version
    target = _write_case_edit_version(
        project, case, version, form, needs_new_version, note, content_changed)
    _apply_case_unlocked_fields(case, form, include_status=False)
    _validate_case_edit_suite(project, case, form)
    event = "tm.case.version_created" if needs_new_version else "tm.case.updated"
    detail = (f"{case.identifier} v{source_number} -> v{target.version}"
              if needs_new_version else f"{case.identifier} v{target.version}")
    record_audit(
        current_user.username, event, detail,
        object_type="test_case", object_id=case.id, project_id=project.id,
        content_reference=case_version_content_reference(target),
        content_hash=case_version_content_hash(target))
    from .extension_svc import notify_after_save
    notify_after_save("case", project.id, case.id,
                      actor_username=current_user.username,
                      summary=f"saved {case.identifier} v{target.version}")
    if needs_new_version:
        flash(f"Version {source_number} is locked or approved, so version "
              f"{target.version} was created as a copy and opened for editing.",
              "info")
    else:
        flash(f"Test case saved (version {target.version}).", "info")
    if needs_new_version:
        return redirect(url_for("tm.case_edit", project_id=project.id,
                                case_id=case.id))
    return redirect(url_for(TM_CASE_DETAIL_ENDPOINT,
                            project_id=project.id, case_id=case.id))


@tm_bp.route("/projects/<project_id>/cases/<case_id>/edit",
             methods=["GET", "POST"])
@login_required
def case_edit(project_id, case_id):
    """VER-01/02: editing locked or approved content creates an immutable
    copy version (change note required); metadata and unlocked content may
    modify in place unless the versioning policy demands always-versioning."""
    project = _get_project_or_404(project_id)
    case = db.session.get(TMTestCase, case_id)
    if case is None or case.project_id != project.id:
        abort(404)
    if not _editable(project):
        abort(403)
    version = case.version_row()
    if request.method == "POST":
        errors, field_errors, needs_new_version, note, content_changed, \
            _locked = _case_edit_validation(case, version, request.form)
        if not errors:
            return _save_case_edit(project, case, version, request.form,
                                   needs_new_version, note, content_changed)
        return _render_case_form(
            project, case=case, version=version, form=request.form,
            errors=errors, field_errors=field_errors), 400
    return _render_case_form(project, case=case, version=version)


@tm_bp.route("/projects/<project_id>/cases/<case_id>/versions/<int:version_number>/delete",
             methods=["POST"])
@login_required
def case_version_delete(project_id, case_id, version_number):
    """VER-04: delete only the newest result-free, unreferenced version."""
    project = _get_project_or_404(project_id)
    case = db.session.get(TMTestCase, case_id)
    if case is None or case.project_id != project.id:
        abort(404)
    if not _editable(project):
        abort(403)
    version = case.version_row(version_number)
    if version is None:
        abort(404)
    blocker = case_version_delete_blocker(version)
    if blocker:
        flash(f"Version {version_number} cannot be deleted: {blocker}.", "error")
        return redirect(url_for(TM_CASE_DETAIL_ENDPOINT,
                                project_id=project.id, case_id=case.id))
    from ..audit_foundation import (AuditReasonRequired, require_valid_reason,
                                    write_audit_record)
    try:
        reason = require_valid_reason(
            audit_events.AUDIT_EVENT_TM_OBJECT_DELETED, request.form.get("reason"))
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(TM_CASE_DETAIL_ENDPOINT,
                                project_id=project.id, case_id=case.id))
    identifier = case.identifier
    retire_version_step_attachment_files(project.id, version)
    delete_case_version(version)
    write_audit_record(
        current_user.username, "tm.case.version_deleted",
        f"{identifier} v{version_number}", actor_user=current_user,
        object_type="test_case_version", object_id=f"{case_id}:{version_number}",
        project_id=project.id, reason=reason,
        changes={"test_case_version": {"old": version_number, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    flash(f"Version {version_number} deleted; its number is never reused.",
          "info")
    return redirect(url_for(TM_CASE_DETAIL_ENDPOINT,
                            project_id=project.id, case_id=case.id))


@tm_bp.route("/projects/<project_id>/cases/<case_id>/delete",
             methods=["POST"])
@login_required
def case_delete(project_id, case_id):
    """SPEC-30: a case that has been executed or is in a plan cannot be
    hard-deleted — set it obsolete instead. Executions/plans arrive in
    later areas; the protection hook checks them here already."""
    project = _get_project_or_404(project_id)
    case = db.session.get(TMTestCase, case_id)
    if case is None or case.project_id != project.id:
        abort(404)
    if not _editable(project):
        abort(403)
    from .baseline_svc import case_has_baseline_versions
    if case_has_baseline_versions(case):
        flash(f"{case.identifier} is contained in a baseline — it cannot be "
              "deleted. Set it to Obsolete instead; it stays in history.",
              "error")
        return redirect(url_for(TM_CASE_DETAIL_ENDPOINT, project_id=project.id,
                                case_id=case.id))
    if object_has_signature("case", case.id) or \
            case_has_signed_execution(case.id):
        flash(f"{case.identifier} has electronic signatures — it cannot be "
              "deleted because signed versions and results must remain "
              "available. Set it to Obsolete instead.", "error")
        return redirect(url_for(TM_CASE_DETAIL_ENDPOINT, project_id=project.id,
                                case_id=case.id))
    used = _case_in_use(case)
    if used and not current_user.is_admin:
        flash(f"{case.identifier} has {used} — it cannot be deleted. "
              "Set it to Obsolete instead; it stays in history.", "error")
        return redirect(url_for(TM_CASE_DETAIL_ENDPOINT, project_id=project.id,
                                case_id=case.id))
    from ..audit_foundation import (AuditReasonRequired, require_valid_reason,
                                    write_audit_record)
    try:
        reason = require_valid_reason(
            audit_events.AUDIT_EVENT_TM_OBJECT_DELETED, request.form.get("reason"))
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(TM_CASE_DETAIL_ENDPOINT, project_id=project.id,
                                case_id=case.id))
    _retire_specification_attachment_files(project.id, cases=[case])
    relations_removed = _delete_case_dependent_rows(case)
    for v in case.versions:
        db.session.delete(v)
    identifier = case.identifier
    db.session.delete(case)
    detail = identifier
    if relations_removed:
        detail += f"; {relations_removed} relations removed"
    write_audit_record(
        current_user.username, "tm.case.deleted", detail,
        actor_user=current_user, object_type="test_case", object_id=case_id,
        project_id=project.id, reason=reason,
        changes={"test_case": {"old": identifier, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    flash(f"Test case {identifier} deleted.", "info")
    return redirect(url_for(TM_SPEC_TREE_ENDPOINT, project_id=project.id))


def _case_in_use(case) -> str:
    """SPEC-30 protection hook: executed or planned cases cannot be
    hard-deleted except by an administrator through the explicit delete path."""
    from .exec_models import TMExecution
    from .models import TMPlanEntry
    if TMPlanEntry.query.filter_by(case_id=case.id, detached=False).count():
        return "plan membership"
    if TMExecution.query.filter_by(case_id=case.id).count():
        return "execution history"
    return ""


def _delete_case_dependent_rows(case) -> int:
    """Remove rows whose lifecycle is owned by a hard-deleted case.

    Attachment metadata is deliberately not included: STO-09 tombstones it
    through ``_retire_specification_attachment_files`` so execution and audit
    history remain explainable. Automation object links intentionally remain
    for Link Bridge health/history because they have no hard object foreign
    key and are resolution-checked rather than database-cascaded.
    """
    relations_removed = delete_relations_for_case(case)
    version_ids = [version.id for version in case.versions]
    if version_ids:
        TMCaseVersionKeyword.query.filter(
            TMCaseVersionKeyword.version_id.in_(version_ids)).delete(
            synchronize_session=False)
    coverage_links = TMReqCaseLink.query.filter_by(case_id=case.id).all()
    if coverage_links:
        from .watch_svc import publish_bulk_req_case_link_removal
        publish_bulk_req_case_link_removal(coverage_links)
    TMReqCaseLink.query.filter_by(case_id=case.id).delete(
        synchronize_session=False)
    TMReviewComment.query.filter_by(case_id=case.id).delete(
        synchronize_session=False)
    TMCustomFieldValue.query.filter_by(
        object_type="case", object_id=case.id).delete(
        synchronize_session=False)
    return relations_removed


def _bulk_selected_cases(project, case_ids):
    cases = []
    for case_id in case_ids:
        case = db.session.get(TMTestCase, case_id)
        if case is None or case.project_id != project.id:
            abort(400)
        cases.append(case)
    return cases


def _bulk_operation_keyword(project, operation, form):
    if operation not in {"add_keyword", "remove_keyword"}:
        return None, None
    keyword = db.session.get(TMKeyword, form.get("keyword_id") or "")
    if keyword is None or keyword.project_id != project.id:
        flash("Choose a project keyword for the bulk operation.", "error")
        return None, redirect(url_for(TM_SPEC_TREE_ENDPOINT,
                                      project_id=project.id))
    return keyword, None


def _bulk_target_suite(project, operation, form):
    if operation != "move":
        return None
    suite_id = (form.get("suite_id") or "").strip()
    if not suite_id:
        return None
    target_suite = db.session.get(TMSuite, suite_id)
    if target_suite is None or target_suite.project_id != project.id:
        abort(400)
    return target_suite


def _protected_bulk_delete_cases(cases):
    from .baseline_svc import case_has_baseline_versions
    protected = []
    for case in cases:
        if object_has_signature("case", case.id) or \
                case_has_signed_execution(case.id):
            protected.append((case, "electronic signatures"))
            continue
        used = "a baseline" if case_has_baseline_versions(case) \
            else _case_in_use(case)
        if used == "a baseline" or (used and not current_user.is_admin):
            protected.append((case, used))
    return protected


def _bulk_content_copy_needed(case, version) -> bool:
    return content_copy_required(
        case, version, bool(get_setting("tm_always_version", False)))


def _set_content_enum_bulk_value(project, cases, form, operation):
    enum_type = TMImportance if operation == "importance" else TMExecutionType
    try:
        value = enum_type(form.get(operation) or "")
    except ValueError:
        abort(400)
    changed = copied = 0
    for case in cases:
        version = case.version_row()
        if version is None or getattr(version, operation) == value:
            continue
        if _bulk_content_copy_needed(case, version):
            note = f"Bulk {operation.replace('_', ' ')} change to {value.label}"
            new_version = copy_case_version(
                case, version, current_user.username, note)
            setattr(new_version, operation, value)
            setattr(case, operation, value)
            case.status = initial_status_for_copied_case_version(project)
            copied += 1
        else:
            setattr(version, operation, value)
            setattr(case, operation, value)
        changed += 1
    return changed, copied


def _planned_status_transitions(project, cases, value):
    planned = []
    for case in cases:
        if case.status == value:
            continue
        action = transition_action_for_status(case.status, value)
        if action is None:
            raise WorkflowError(
                f"{case.identifier}: no allowed workflow transition "
                f"{case.status.value} -> {value.value}", 409)
        validate_case_transition(current_user, project, case, action)
        planned.append((case, action))
    return planned


def _bulk_approval_signature_auth(project, planned):
    if any(action == "approve" for _case, action in planned):
        return prepare_signature(
            current_user, project, "case_approval",
            object_type="project", object_id=project.id)
    return None


def _sign_bulk_case_approval(project, case, signature_auth):
    version = case.version_row()
    sign_object(
        current_user, signature_auth, action="case_approval",
        object_type="case", object_id=case.id,
        object_version=version.version if version is not None else "",
        object_identifier=case.identifier,
        content_hash=case_version_content_hash(version),
        project_id=project.id, comment=signature_comment(),
        content_reference=case_version_content_reference(version)
        if version is not None else "")


def _apply_planned_status_transitions(project, planned, signature_auth):
    outcomes = []
    copied = 0
    for case, action in planned:
        outcome = apply_case_transition(current_user, project, case, action)
        copied += 1 if outcome.created_version_number is not None else 0
        if action == "approve" and signature_auth is not None:
            _sign_bulk_case_approval(project, case, signature_auth)
        outcomes.append(outcome)
    return len(outcomes), copied, outcomes


def _set_status_bulk_value(project, cases, form):
    """Apply WFL-controlled status transitions as one validated bulk step."""
    try:
        value = TMMainStatus(form.get("status") or "")
    except ValueError:
        abort(400)
    planned = _planned_status_transitions(project, cases, value)
    signature_auth = _bulk_approval_signature_auth(project, planned)
    return _apply_planned_status_transitions(
        project, planned, signature_auth)


def _set_enum_bulk_value(project, cases, form, operation):
    if operation in {"importance", "execution_type"}:
        changed, copied = _set_content_enum_bulk_value(
            project, cases, form, operation)
        return changed, copied, []
    return _set_status_bulk_value(project, cases, form)


def _set_owner_bulk_value(cases, form):
    value = (form.get("owner") or "").strip()[:64]
    changed = 0
    for case in cases:
        if case.owner != value:
            case.owner = value
            changed += 1
    return changed


def _apply_keyword_bulk(cases, operation, keyword):
    changed = 0
    for case in cases:
        version = case.version_row()
        if version is None:
            continue
        row = TMCaseVersionKeyword.query.filter_by(
            version_id=version.id, keyword_id=keyword.id).first()
        if operation == "add_keyword" and row is None:
            db.session.add(TMCaseVersionKeyword(
                version_id=version.id, keyword_id=keyword.id))
            changed += 1
        elif operation == "remove_keyword" and row is not None:
            db.session.delete(row)
            changed += 1
    return changed


def _apply_move_bulk(cases, target_suite):
    target_id = target_suite.id if target_suite is not None else None
    changed = 0
    for case in cases:
        if case.suite_id != target_id:
            case.suite_id = target_id
            changed += 1
    return changed


def _apply_delete_bulk(project, cases):
    _retire_specification_attachment_files(project.id, cases=cases)
    changed = 0
    relations_removed = 0
    for case in cases:
        relations_removed += _delete_case_dependent_rows(case)
        for version in case.versions:
            db.session.delete(version)
        db.session.delete(case)
        changed += 1
    return changed, 0, [], relations_removed


def _normalise_bulk_operation_result(result):
    if not isinstance(result, tuple):
        return result, 0, [], 0
    if len(result) == 4:
        return result
    if len(result) == 3:
        return result[0], result[1], result[2], 0
    return result[0], result[1], [], 0


def _apply_spec_bulk_operation(project, cases, operation, form, keyword,
                               target_suite):
    handlers = {
        "importance": lambda: _set_enum_bulk_value(
            project, cases, form, operation),
        "status": lambda: _set_enum_bulk_value(
            project, cases, form, operation),
        "execution_type": lambda: _set_enum_bulk_value(
            project, cases, form, operation),
        "owner": lambda: _set_owner_bulk_value(cases, form),
        "add_keyword": lambda: _apply_keyword_bulk(cases, operation, keyword),
        "remove_keyword": lambda: _apply_keyword_bulk(cases, operation, keyword),
        "move": lambda: _apply_move_bulk(cases, target_suite),
        "delete": lambda: _apply_delete_bulk(project, cases),
    }
    result = handlers.get(operation, lambda: 0)()
    return _normalise_bulk_operation_result(result)


def _record_bulk_transition_audits(transition_outcomes, project, reason):
    from ..audit_foundation import write_audit_record
    for outcome in transition_outcomes:
        write_audit_record(
            current_user.username, "tm.case.transition", outcome.audit_detail,
            actor_user=current_user, object_type="test_case",
            object_id=outcome.case.id, project_id=project.id, reason=reason,
            changes={"status": {"old": outcome.old_status.value,
                                "new": outcome.new_status.value}},
            enforce_reason=True)
        for run in outcome.adoption_runs:
            write_audit_record(
                current_user.username, "tm.plan.version_adoption",
                run["audit_detail"], actor_user=current_user,
                object_type="test_plan",
                object_id=run["plan"].id if run.get("plan") is not None else "",
                project_id=project.id)


def _bulk_audit_identifiers(cases, operation):
    if operation in {"add_keyword", "remove_keyword"}:
        return ", ".join(f"{case.identifier} v{case.current_version}"
                         for case in cases[:10])
    return ", ".join(case.identifier for case in cases[:10])


def _bulk_audit_detail(project, operation, cases, keyword, copied_versions):
    identifiers = _bulk_audit_identifiers(cases, operation)
    keyword_text = f" {keyword.name}" if keyword is not None else ""
    return (f"{project.code}: {operation}{keyword_text} "
            f"on {len(cases)} cases "
            f"({identifiers}); {copied_versions} copy versions")


def _bulk_reason_or_error(project, operation):
    if operation not in {"status", "delete"}:
        return "", None
    from ..audit_foundation import AuditReasonRequired, require_valid_reason
    reason_code = (audit_events.AUDIT_EVENT_TM_OBJECT_STATUS_CHANGED if operation == "status"
                   else audit_events.AUDIT_EVENT_TM_OBJECT_DELETED)
    try:
        return require_valid_reason(
            reason_code, request.form.get("reason")), None
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        response = redirect(url_for(TM_SPEC_TREE_ENDPOINT, project_id=project.id))
        return None, response


def _bulk_delete_protection_error(project, cases, operation):
    if operation != "delete":
        return None
    protected = _protected_bulk_delete_cases(cases)
    if not protected:
        return None
    names = ", ".join(case.identifier for case, _used in protected[:5])
    flash(f"Bulk delete left {len(cases)} cases unchanged: "
          f"{len(protected)} selected cases have protected history or "
          f"electronic signatures ({names}). Set them Obsolete instead.",
          "error")
    return redirect(url_for(TM_SPEC_TREE_ENDPOINT, project_id=project.id))


def _apply_bulk_operation_or_error(project, cases, operation, keyword,
                                   target_suite):
    try:
        return _apply_spec_bulk_operation(
            project, cases, operation, request.form, keyword, target_suite), None
    except SignatureAuthenticationError as exc:
        db.session.rollback()
        flash(f"Bulk status change left every selected case unchanged: {exc}",
              "error")
        response = redirect(url_for(TM_SPEC_TREE_ENDPOINT, project_id=project.id))
        return None, response
    except WorkflowError as exc:
        db.session.rollback()
        flash(f"Bulk status change left every selected case unchanged: "
              f"{exc.message}.", "error")
        response = redirect(url_for(TM_SPEC_TREE_ENDPOINT, project_id=project.id))
        return None, response


def _write_spec_bulk_audit(project, operation, cases, keyword,
                           copied_versions, relation_count, audit_reason,
                           transition_outcomes):
    from ..audit_foundation import write_audit_record
    audit_detail = _bulk_audit_detail(
        project, operation, cases, keyword, copied_versions)
    if operation == "delete" and relation_count:
        audit_detail += f"; {relation_count} relations removed"
    write_audit_record(
        current_user.username, "tm.spec.bulk", audit_detail,
        actor_user=current_user, object_type="test_case",
        object_id=",".join(case.id for case in cases[:10]),
        project_id=project.id, reason=audit_reason,
        enforce_reason=operation in {"status", "delete"})
    _record_bulk_transition_audits(transition_outcomes, project, audit_reason)


def _flash_spec_bulk_result(operation, cases, changed, copied_versions):
    if operation == "delete":
        flash(f"Bulk operation applied: deleted {changed} test cases.", "info")
        return
    copy_text = (f"; {copied_versions} locked or approved cases moved to "
                 "new copy versions" if copied_versions else "")
    flash(f"Bulk operation {operation.replace('_', ' ')} applied to "
          f"{len(cases)} selected test cases ({changed} changed)"
          f"{copy_text}.", "info")


@tm_bp.route("/projects/<project_id>/spec/bulk", methods=["POST"])
@login_required
def spec_bulk(project_id):
    """SPEC-13: atomic bulk operations on ticked specification cases.

    The visible selection bar carries the count-aware browser confirmation;
    this route repeats validation server-side and either applies the whole
    operation or leaves every selected case unchanged (REL-01).
    """
    project = _get_project_or_404(project_id)
    if not _editable(project):
        abort(403)
    operation = (request.form.get("operation") or "").strip()
    valid_operations = {
        "importance", "status", "execution_type", "owner",
        "add_keyword", "remove_keyword", "move", "delete",
    }
    if operation not in valid_operations:
        abort(400)
    case_ids = list(dict.fromkeys(request.form.getlist("case_ids")))
    if not case_ids:
        flash("Select at least one test case first.", "error")
        return redirect(url_for(TM_SPEC_TREE_ENDPOINT, project_id=project.id))
    cases = _bulk_selected_cases(project, case_ids)
    audit_reason, error_response = _bulk_reason_or_error(project, operation)
    if error_response is not None:
        return error_response
    keyword, keyword_error = _bulk_operation_keyword(
        project, operation, request.form)
    if keyword_error is not None:
        return keyword_error
    target_suite = _bulk_target_suite(project, operation, request.form)
    protection_error = _bulk_delete_protection_error(project, cases, operation)
    if protection_error is not None:
        return protection_error
    outcome, error_response = _apply_bulk_operation_or_error(
        project, cases, operation, keyword, target_suite)
    if error_response is not None:
        return error_response
    changed, copied_versions, transition_outcomes, relation_count = outcome
    _write_spec_bulk_audit(
        project, operation, cases, keyword, copied_versions, relation_count,
        audit_reason, transition_outcomes)
    db.session.commit()
    _flash_spec_bulk_result(operation, cases, changed, copied_versions)
    return redirect(url_for(TM_SPEC_TREE_ENDPOINT, project_id=project.id))


def _transitions_ctx(user, project, case):
    try:
        from .review_routes import ACTION_LABELS, allowed_actions
        return [(a, ACTION_LABELS[a]) for a in
                allowed_actions(user, project, case)]
    except ImportError:
        return []


def _cf_ctx(project, case):
    try:
        from .cf_routes import fields_for, parse_options, values_for
        vals = values_for("case", case.id)
        return [{"field": f, "value": vals.get(f.id, f.default_value),
                 "options": parse_options(f)}
                for f in fields_for(project.id, "case")
                if f.show_in_spec]  # CF-01 (delta) visibility flag
    except ImportError:
        return []
