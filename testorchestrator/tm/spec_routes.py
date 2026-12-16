"""Test specification (spec §7.3): suite tree, test cases, versioning.

The controlled review workflow (REV-01) is a depth-phase area; the
status values already exist, and editing an approved case always
creates a new immutable version (VER-01) so no history is ever lost.
"""

from .kw_routes import keywords_of  # noqa: E402  (re-exported helper)

from urllib.parse import urlencode

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.orm import selectinload

from ..extensions import db
from ..models import record_audit
from ..settings import get as get_setting
from . import tm_bp
from .models import (TMCaseKeyword, TMCustomFieldValue, TMExecutionType, TMImportance, TMKeyword, TMMainStatus, TMReqCaseLink, TMRequirement, TMReviewComment, TMStep,
                     TMSuite, TMTestCase, TMTestCaseVersion,
                     origin_reference_text)
from .permissions import can, can_any_active_project
from .routes import _get_project_or_404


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
    by_suite = {}
    root_cases = []
    for case in visible_cases:
        if case.suite_id is None:
            root_cases.append(case)
        else:
            by_suite.setdefault(case.suite_id, []).append(case)

    children = {}
    by_id = {}
    for suite in suites:
        by_id[suite.id] = suite
        children.setdefault(suite.parent_id, []).append(suite)

    include_ids = {suite.id for suite in suites}
    if filtering:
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

    def build(suite):
        child_nodes = [build(child) for child in children.get(suite.id, [])
                       if child.id in include_ids]
        cases = sorted(by_suite.get(suite.id, []),
                       key=lambda row: row.identifier)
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
    return nodes, sorted(root_cases, key=lambda row: row.identifier)


def _spec_node_map(nodes):
    """Flatten nested display nodes so detail panes can reuse their counts."""
    out = {}
    for node in nodes:
        out[node["suite"].id] = node
        out.update(_spec_node_map(node["children"]))
    return out


def _editable(project, case=None):
    return can(current_user, project, "spec.edit") and not project.is_readonly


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


def _parse_steps(form) -> list[dict]:
    """Step rows from the editor (SPEC-11): indexed action/expected
    inputs plus a bulk-paste block of tab/newline separated rows."""
    steps = []
    actions = form.getlist("step_action")
    expecteds = form.getlist("step_expected")
    for action, expected in zip(actions, expecteds):
        action, expected = action.strip(), expected.strip()
        if action or expected:
            steps.append({"action": action, "expected": expected})
    bulk = (form.get("steps_bulk") or "").strip()
    if bulk:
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


def _write_steps(version_row, steps):
    for i, s in enumerate(steps):
        db.session.add(TMStep(version_id=version_row.id, order=i,
                              action=s["action"][:4000],
                              expected=s["expected"][:4000]))


def _case_form_errors(form) -> list[str]:
    errors = []
    title = (form.get("title") or "").strip()
    if not title:
        errors.append("Title is required.")
    if len(title) > 255:
        errors.append("Title must be at most 255 characters.")
    est = (form.get("estimated_minutes") or "").strip()
    if est:
        try:
            if int(est) < 0:
                raise ValueError
        except ValueError:
            errors.append("Estimated duration must be a positive number "
                          "of minutes.")
    if form.get("not_automatable") == "1" and not (
            form.get("not_automatable_reason") or "").strip():
        errors.append("A reason is required when flagging a case as "
                      "not automatable (LNK-27).")
    return errors


def _apply_case_fields(case, version_row, form):
    version_row.title = (form.get("title") or "").strip()
    version_row.summary = (form.get("summary") or "").strip()
    version_row.preconditions = (form.get("preconditions") or "").strip()
    version_row.postconditions = (form.get("postconditions") or "").strip()
    case.execution_type = TMExecutionType(
        form.get("execution_type") if form.get("execution_type")
        in ("manual", "automated", "both") else "manual")
    case.importance = TMImportance(
        form.get("importance") if form.get("importance")
        in ("high", "medium", "low") else "medium")
    status = form.get("status") or "draft"
    if status in TMMainStatus.__members__ or status in {
            s.value for s in TMMainStatus}:
        case.status = TMMainStatus(status)
    case.owner = (form.get("owner") or "").strip()
    est = (form.get("estimated_minutes") or "").strip()
    case.estimated_minutes = int(est) if est else None
    case.not_automatable = form.get("not_automatable") == "1"
    case.not_automatable_reason = (
        (form.get("not_automatable_reason") or "").strip()
        if case.not_automatable else "")


# ---------- tree ----------


@tm_bp.route("/projects/<project_id>/spec")
@login_required
def spec_tree(project_id):
    """SPEC-01/04/05: the specification tree with filters — matching
    nodes render with their ancestors."""
    project = _get_project_or_404(project_id)
    tree, root_cases, all_cases = _suite_tree(project.id)
    q = (request.args.get("q") or "").strip().lower()
    status_f = (request.args.get("status") or "").strip()
    type_f = (request.args.get("execution_type") or "").strip()
    importance_f = (request.args.get("importance") or "").strip()
    filtered = all_cases
    if q:
        filtered = [c for c in filtered
                    if q in c.identifier.lower()
                    or (c.version_row() and q in
                        c.version_row().title.lower())]
    if status_f:
        filtered = [c for c in filtered if c.status.value == status_f]
    if type_f:
        filtered = [c for c in filtered if c.execution_type.value == type_f]
    if importance_f:
        filtered = [c for c in filtered if c.importance.value == importance_f]
    kw_f = (request.args.get("keyword") or "").strip()
    if kw_f:
        from .models import TMCaseKeyword
        tagged = {r.case_id for r in
                  TMCaseKeyword.query.filter_by(keyword_id=kw_f).all()}
        filtered = [c for c in filtered if c.id in tagged]
    cf_field = (request.args.get("cf_field") or "").strip()
    cf_value = (request.args.get("cf_value") or "").strip()
    if cf_value:
        from .cf_routes import filter_cases_by_custom_field
        filtered = filter_cases_by_custom_field(
            filtered, project, cf_field, cf_value)
    filtering = bool(q or status_f or type_f or importance_f or kw_f
                     or cf_value)
    visible = filtered if filtering else all_cases
    by_suite: dict = {}
    root_cases_out = []
    for c in visible:
        if c.suite_id is None:
            root_cases_out.append(c)
        else:
            by_suite.setdefault(c.suite_id, []).append(c)
    display_nodes, root_cases_out = _display_specification_nodes(
        project.id, visible, filtering=filtering, text_filter=q)

    selected_case = None
    selected_suite = None
    selected_case_id = (request.args.get("case") or "").strip()
    selected_suite_id = (request.args.get("suite") or "").strip()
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
        elif root_cases_out:
            selected_case = root_cases_out[0]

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
        return url_for("tm.spec_tree", project_id=project.id) + \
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
        copy_available=can_any_active_project(current_user, "spec.edit"),
        copy_history_available=can(current_user, project, "copy.history"),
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
        return redirect(url_for("tm.spec_tree", project_id=project.id))
    parent_id = (request.form.get("parent_id") or "").strip() or None
    if parent_id:
        parent = db.session.get(TMSuite, parent_id)
        if parent is None or parent.project_id != project.id:
            abort(400)
    db.session.add(TMSuite(
        project_id=project.id, parent_id=parent_id, name=name[:255],
        description=(request.form.get("description") or "").strip(),
        details=(request.form.get("details") or "").strip()))
    db.session.commit()
    record_audit(current_user.username, "tm.suite.created",
                 f"{project.code}: {name}")
    flash(f"Suite {name} created.", "info")
    return redirect(url_for("tm.spec_tree", project_id=project.id))


@tm_bp.route("/projects/<project_id>/suites/<suite_id>/edit", methods=["POST"])
@login_required
def suite_edit(project_id, suite_id):
    project = _get_project_or_404(project_id)
    if not _editable(project):
        abort(403)
    suite = db.session.get(TMSuite, suite_id)
    if suite is None or suite.project_id != project.id:
        abort(404)
    name = (request.form.get("name") or "").strip()
    if name:
        suite.name = name[:255]
    suite.description = (request.form.get("description") or "").strip()
    suite.details = (request.form.get("details") or "").strip()
    # SPEC-03 move: reparent, never into own descendant.
    new_parent = (request.form.get("parent_id") or "").strip() or None
    if new_parent != suite.parent_id:
        cursor, cycle = new_parent, False
        while cursor:
            if cursor == suite.id:
                cycle = True
                break
            row = db.session.get(TMSuite, cursor)
            cursor = row.parent_id if row else None
        if cycle:
            flash("A suite cannot be moved into itself or its own "
                  "descendant.", "error")
            return redirect(url_for("tm.spec_tree", project_id=project.id))
        if new_parent and (db.session.get(TMSuite, new_parent) is None or
                           db.session.get(TMSuite,
                                          new_parent).project_id != project.id):
            abort(400)
        suite.parent_id = new_parent
    db.session.commit()
    record_audit(current_user.username, "tm.suite.updated",
                 f"{project.code}: {suite.name}")
    flash("Suite saved.", "info")
    return redirect(url_for("tm.spec_tree", project_id=project.id))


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

    def subtree_ids(sid):
        ids = [sid]
        for child in TMSuite.query.filter_by(parent_id=sid).all():
            ids.extend(subtree_ids(child.id))
        return ids

    ids = subtree_ids(suite.id)
    child_suites = len(ids) - 1
    cases = TMTestCase.query.filter(TMTestCase.suite_id.in_(ids)).all()
    if (cases or child_suites) and request.form.get("with_contents") != "1":
        flash(f"Suite is not empty ({len(cases)} cases, {child_suites} "
              "child suites) — confirm delete-with-contents explicitly.",
              "error")
        return redirect(url_for("tm.spec_tree", project_id=project.id))
    _retire_specification_attachment_files(project.id, suite_ids=ids,
                                           cases=cases)
    for c in cases:
        for v in c.versions:
            db.session.delete(v)
        db.session.delete(c)
    for sid in reversed(ids):
        row = db.session.get(TMSuite, sid)
        if row:
            db.session.delete(row)
    db.session.commit()
    record_audit(current_user.username, "tm.suite.deleted",
                 f"{project.code}: {suite.name} "
                 f"({len(cases)} cases, {child_suites} child suites)")
    flash("Suite deleted.", "info")
    return redirect(url_for("tm.spec_tree", project_id=project.id))


# ---------- test cases ----------


@tm_bp.route("/projects/<project_id>/cases/new", methods=["GET", "POST"])
@login_required
def case_new(project_id):
    project = _get_project_or_404(project_id)
    if not _editable(project):
        abort(403)
    if request.method == "POST":
        errors = _case_form_errors(request.form)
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
            db.session.commit()
            record_audit(current_user.username, "tm.case.created",
                         case.identifier)
            flash(f"Test case {case.identifier} created.", "info")
            return redirect(url_for("tm.case_detail", project_id=project.id,
                                    case_id=case.id))
        for e in errors:
            flash(e, "error")
    suites = TMSuite.query.filter_by(project_id=project.id).order_by(
        TMSuite.name).all()
    return render_template("tm/case_form.html", project=project, case=None,
                           suites=suites, statuses=list(TMMainStatus),
                           types=list(TMExecutionType),
                           importances=list(TMImportance), steps=[])


@tm_bp.route("/projects/<project_id>/cases/<case_id>")
@login_required
def case_detail(project_id, case_id):
    project = _get_project_or_404(project_id)
    case = db.session.get(TMTestCase, case_id)
    if case is None or case.project_id != project.id:
        abort(404)
    version = case.version_row()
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
    return render_template("tm/case_detail.html", project=project,
                           case=case, version=version,
                           link_panel=object_panel_tm(
                               current_user, project, "case", case.id),
                           case_attachments=attachment_rows(
                               current_user, project, "case", case.id),
                           step_attachment_map=step_rows,
                           keywords=keywords_of(case.id),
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
                           issue_links=issue_links,
                           can_manage_issues=False,
                           current_return_to=request.path,
                           copy_available=can_any_active_project(
                               current_user, "spec.edit"))


@tm_bp.route("/projects/<project_id>/cases/<case_id>/edit",
             methods=["GET", "POST"])
@login_required
def case_edit(project_id, case_id):
    """VER-01/02: editing an approved case creates a new immutable
    version (change note required); editing a draft may modify in place
    unless the versioning policy setting demands always-versioning."""
    project = _get_project_or_404(project_id)
    case = db.session.get(TMTestCase, case_id)
    if case is None or case.project_id != project.id:
        abort(404)
    if not _editable(project):
        abort(403)
    version = case.version_row()
    if request.method == "POST":
        errors = _case_form_errors(request.form)
        needs_new_version = (
            case.status in (TMMainStatus.APPROVED,) or
            get_setting("tm_always_version", False))
        note = (request.form.get("change_note") or "").strip()
        if needs_new_version and case.status == TMMainStatus.APPROVED \
                and not note:
            errors.append("A change note is required when editing an "
                          "approved case (VER-02).")
        if not errors:
            if needs_new_version:
                new_version = TMTestCaseVersion(
                    case_id=case.id, version=case.current_version + 1,
                    author=current_user.username, change_note=note)
                _apply_case_fields(case, new_version, request.form)
                case.current_version += 1
                db.session.add(new_version)
                db.session.flush()
                _write_steps(new_version, _parse_steps(request.form))
                target = new_version
            else:
                _apply_case_fields(case, version, request.form)
                for step in list(version.steps):
                    db.session.delete(step)
                db.session.flush()
                _write_steps(version, _parse_steps(request.form))
                target = version
            suite_id = (request.form.get("suite_id") or "").strip() or None
            if suite_id != case.suite_id:
                if suite_id and (db.session.get(TMSuite, suite_id) is None
                                 or db.session.get(
                                     TMSuite, suite_id).project_id != project.id):
                    abort(400)
                case.suite_id = suite_id
            db.session.commit()
            record_audit(
                current_user.username, "tm.case.updated",
                f"{case.identifier} v{target.version}")
            flash(f"Test case saved (version {target.version}).", "info")
            return redirect(url_for("tm.case_detail",
                                    project_id=project.id, case_id=case.id))
        for e in errors:
            flash(e, "error")
    suites = TMSuite.query.filter_by(project_id=project.id).order_by(
        TMSuite.name).all()
    steps = [{"action": s.action, "expected": s.expected}
             for s in version.steps] if version else []
    return render_template("tm/case_form.html", project=project, case=case,
                           version=version, suites=suites,
                           statuses=list(TMMainStatus),
                           types=list(TMExecutionType),
                           importances=list(TMImportance), steps=steps)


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
    used = _case_in_use(case)
    if used and not current_user.is_admin:
        flash(f"{case.identifier} has {used} — it cannot be deleted. "
              "Set it to Obsolete instead; it stays in history.", "error")
        return redirect(url_for("tm.case_detail", project_id=project.id,
                                case_id=case.id))
    _retire_specification_attachment_files(project.id, cases=[case])
    _delete_case_dependent_rows(case)
    for v in case.versions:
        db.session.delete(v)
    identifier = case.identifier
    db.session.delete(case)
    db.session.commit()
    record_audit(current_user.username, "tm.case.deleted", identifier)
    flash(f"Test case {identifier} deleted.", "info")
    return redirect(url_for("tm.spec_tree", project_id=project.id))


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


def _delete_case_dependent_rows(case) -> None:
    """Remove rows whose lifecycle is owned by a hard-deleted case.

    Attachment metadata is deliberately not included: STO-09 tombstones it
    through ``_retire_specification_attachment_files`` so execution and audit
    history remain explainable. Automation object links intentionally remain
    for Link Bridge health/history because they have no hard object foreign
    key and are resolution-checked rather than database-cascaded.
    """
    TMCaseKeyword.query.filter_by(case_id=case.id).delete(
        synchronize_session=False)
    TMReqCaseLink.query.filter_by(case_id=case.id).delete(
        synchronize_session=False)
    TMReviewComment.query.filter_by(case_id=case.id).delete(
        synchronize_session=False)
    TMCustomFieldValue.query.filter_by(
        object_type="case", object_id=case.id).delete(
        synchronize_session=False)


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
        return redirect(url_for("tm.spec_tree", project_id=project.id))
    cases = []
    for case_id in case_ids:
        case = db.session.get(TMTestCase, case_id)
        if case is None or case.project_id != project.id:
            abort(400)
        cases.append(case)

    keyword = None
    if operation in {"add_keyword", "remove_keyword"}:
        keyword = db.session.get(TMKeyword,
                                 request.form.get("keyword_id") or "")
        if keyword is None or keyword.project_id != project.id:
            flash("Choose a project keyword for the bulk operation.", "error")
            return redirect(url_for("tm.spec_tree", project_id=project.id))
    target_suite = None
    if operation == "move":
        suite_id = (request.form.get("suite_id") or "").strip()
        if suite_id:
            target_suite = db.session.get(TMSuite, suite_id)
            if target_suite is None or target_suite.project_id != project.id:
                abort(400)

    if operation == "delete":
        protected = [(case, _case_in_use(case)) for case in cases]
        protected = [(case, used) for case, used in protected
                     if used and not current_user.is_admin]
        if protected:
            names = ", ".join(case.identifier for case, _used in protected[:5])
            flash(f"Bulk delete left {len(cases)} cases unchanged: "
                  f"{len(protected)} selected cases have plan or execution "
                  f"history ({names}). Set them Obsolete instead.", "error")
            return redirect(url_for("tm.spec_tree", project_id=project.id))

    changed = 0
    if operation == "importance":
        try:
            value = TMImportance(request.form.get("importance") or "")
        except ValueError:
            abort(400)
        for case in cases:
            if case.importance != value:
                case.importance = value
                changed += 1
    elif operation == "status":
        try:
            value = TMMainStatus(request.form.get("status") or "")
        except ValueError:
            abort(400)
        for case in cases:
            if case.status != value:
                case.status = value
                changed += 1
    elif operation == "execution_type":
        try:
            value = TMExecutionType(request.form.get("execution_type") or "")
        except ValueError:
            abort(400)
        for case in cases:
            if case.execution_type != value:
                case.execution_type = value
                changed += 1
    elif operation == "owner":
        value = (request.form.get("owner") or "").strip()[:64]
        for case in cases:
            if case.owner != value:
                case.owner = value
                changed += 1
    elif operation in {"add_keyword", "remove_keyword"}:
        for case in cases:
            row = TMCaseKeyword.query.filter_by(
                case_id=case.id, keyword_id=keyword.id).first()
            if operation == "add_keyword" and row is None:
                db.session.add(TMCaseKeyword(case_id=case.id,
                                             keyword_id=keyword.id))
                changed += 1
            elif operation == "remove_keyword" and row is not None:
                db.session.delete(row)
                changed += 1
    elif operation == "move":
        target_id = target_suite.id if target_suite is not None else None
        for case in cases:
            if case.suite_id != target_id:
                case.suite_id = target_id
                changed += 1
    elif operation == "delete":
        _retire_specification_attachment_files(project.id, cases=cases)
        for case in cases:
            _delete_case_dependent_rows(case)
            for version in case.versions:
                db.session.delete(version)
            db.session.delete(case)
            changed += 1

    db.session.commit()
    identifiers = ", ".join(case.identifier for case in cases[:10])
    record_audit(current_user.username, "tm.spec.bulk",
                 f"{project.code}: {operation} on {len(cases)} cases "
                 f"({identifiers})")
    if operation == "delete":
        flash(f"Bulk operation applied: deleted {changed} test cases.", "info")
    else:
        flash(f"Bulk operation {operation.replace('_', ' ')} applied to "
              f"{len(cases)} selected test cases ({changed} changed).", "info")
    return redirect(url_for("tm.spec_tree", project_id=project.id))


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
