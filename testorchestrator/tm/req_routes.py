"""Requirements (main spec §7.4 + delta D8): specifications, tree,
versioning, typed relations, traceability and revisioned coverage."""

from collections import Counter

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .document_builders import build_requirement_specification_content
from .document_exports import OUTPUT_FORMATS, document_branding
from .document_jobs import deliver_document, validate_format
from .exec_models import (TMExecution, TMResultStatus, effective_execution,
                          execution_order_clause)
from .models import (TMKeyword, TMPlan, TMReqCaseLink, TMRequirement,
                     TMRequirementGroup, TMRequirementRelation,
                     TMRequirementRelationType, TMRequirementSpecification,
                     TMRequirementSpecificationStatus,
                     TMRequirementSpecificationType, TMRequirementStatus,
                     TMRequirementType, TMRequirementVersion, TMSuite,
                     TMTestCase, origin_reference_text, utcnow)
from .kw_routes import keywords_of_requirement
from .permissions import can, can_any_active_project
from .routes import _get_project_or_404
from .signatures import (SignatureAuthenticationError, prepare_signature,
                         sign_object, signature_comment)
from .template_svc import default_content
from .version_compare import (compare_requirement_versions,
                              requested_version_numbers, requested_view_mode)
from .versioning import (allocate_next_requirement_version,
                         requirement_version_content_hash,
                         requirement_version_content_reference,
                         delete_requirement_version,
                         requirement_content_copy_required,
                         requirement_version_delete_blocker,
                         requirement_version_locked,
                         version_delete_blocker_explanation)

REQUIREMENTS_MANAGE_PERMISSION = "requirements.manage"
TITLE_REQUIRED_MESSAGE = "Title is required."
TM_REQ_TREE_ENDPOINT = "tm.req_tree"
TM_REQ_DETAIL_ENDPOINT = "tm.req_detail"
TM_REQ_EDIT_ENDPOINT = "tm.req_edit"


def _editable(project):
    return can(current_user, project, REQUIREMENTS_MANAGE_PERMISSION) \
        and not project.is_readonly


def _external_source_link(req):
    """ERS-05 source-master reference for one requirement, when present."""
    if req is None:
        return None
    from .ers_svc import source_link_for_requirement
    return source_link_for_requirement(req.id)


def _mapped_source_edit_attempted(req, version) -> bool:
    """Server-side ERS-05 enforcement for externally mastered fields.

    Disabled browser controls are a convenience only; a forged POST must not
    move identifier/title/description/status/priority/type away from the
    source-mastered values either.
    """
    if _external_source_link(req) is None or version is None:
        return False
    checks = (
        ("title", (request.form.get("title") or "").strip(), version.title),
        ("description", request.form.get("description"), version.description),
        ("type", request.form.get("type"), req.type.value),
        ("status", request.form.get("status"), req.status.value),
        ("priority", request.form.get("priority"), req.priority),
    )
    for field, posted, current in checks:
        if field in request.form and (posted or "") != (current or ""):
            return True
    return False


def _get_req_project_or_404(project_id):
    """Project lookup plus the OPT-03 requirements-area switch."""
    project = _get_project_or_404(project_id)
    if not project.opt_requirements:
        abort(404)
    return project


def _get_req_or_404(project, req_id):
    req = db.session.get(TMRequirement, req_id)
    if req is None or req.project_id != project.id:
        abort(404)
    return req


def _get_spec_or_404(project, spec_id):
    spec = db.session.get(TMRequirementSpecification, spec_id)
    if spec is None or spec.project_id != project.id:
        abort(404)
    return spec


def ensure_default_requirement_specification(project):
    """REQ-01: every project has at least one specification. The migration
    creates it for upgraded projects; this lazy path covers projects created
    directly through legacy code paths and keeps tests honest."""
    spec = TMRequirementSpecification.query.filter_by(
        project_id=project.id).order_by(
        TMRequirementSpecification.order,
        TMRequirementSpecification.title).first()
    if spec is not None:
        return spec, False
    spec = TMRequirementSpecification(
        project_id=project.id, title="Requirements",
        scope="Default requirement specification.",
        type=TMRequirementSpecificationType.FUNCTIONAL,
        status=TMRequirementSpecificationStatus.VALID,
        created_by=project.created_by or "system")
    db.session.add(spec)
    db.session.flush()
    return spec, True


def _commit_if_created(created):
    if created:
        db.session.commit()


def _spec_from_form(project, key="specification_id"):
    spec_id = (request.form.get(key) or "").strip()
    if spec_id:
        return _get_spec_or_404(project, spec_id)
    spec, _created = ensure_default_requirement_specification(project)
    return spec


def _ordered_specifications(project):
    return TMRequirementSpecification.query.filter_by(
        project_id=project.id).order_by(
        TMRequirementSpecification.order,
        TMRequirementSpecification.title).all()


def _specs_for_form(project):
    _spec, created = ensure_default_requirement_specification(project)
    _commit_if_created(created)
    return _ordered_specifications(project)


def _tree_for_specification(spec):
    groups = TMRequirementGroup.query.filter_by(
        specification_id=spec.id).order_by(TMRequirementGroup.order,
                                           TMRequirementGroup.name).all()
    reqs = TMRequirement.query.filter_by(specification_id=spec.id).all()

    def walk(parent, depth):
        out = []
        for group in [g for g in groups if g.parent_id == parent]:
            out.append({"group": group, "depth": depth,
                        "reqs": [r for r in reqs
                                 if r.group_id == group.id]})
            out.extend(walk(group.id, depth + 1))
        return out

    return walk(None, 0), [r for r in reqs if r.group_id is None]


def _tree(project):
    spec_rows = []
    for spec in _ordered_specifications(project):
        tree, ungrouped = _tree_for_specification(spec)
        # The flat depth list remains the interchange/document/copy shape;
        # the two-pane UI additionally needs real parent/child nesting for
        # ARIA tree expansion. Build that view without changing the flat rows.
        by_group = {item["group"].id: item for item in tree}
        for item in tree:
            item["children"] = []
        roots = []
        for item in tree:
            parent = by_group.get(item["group"].parent_id)
            if parent is None:
                roots.append(item)
            else:
                parent["children"].append(item)

        def annotate(item):
            direct = len(item["reqs"])
            subtree = direct + sum(annotate(child)
                                   for child in item["children"])
            item["direct_count"] = direct
            item["subtree_count"] = subtree
            return subtree

        for item in roots:
            annotate(item)
        spec_rows.append({"spec": spec, "tree": tree, "roots": roots,
                          "ungrouped": ungrouped})
    return spec_rows


@tm_bp.route("/projects/<project_id>/requirements")
@login_required
def req_tree(project_id):
    project = _get_req_project_or_404(project_id)
    _spec, created = ensure_default_requirement_specification(project)
    _commit_if_created(created)
    spec_rows = _tree(project)
    requirements = TMRequirement.query.filter_by(project_id=project.id).all()
    versions = {r.id: r.version_row() for r in requirements}
    links = _requirement_link_counts(requirements)
    stats = {row["spec"].id: requirement_specification_stats(project, row["spec"])
             for row in spec_rows}
    group_origins = {
        item["group"].id: origin_reference_text(item["group"])
        for spec_row in spec_rows for item in spec_row["tree"]}
    selected_req, selected_group, selected_spec = _selected_requirement_objects(
        project, spec_rows)
    selected_relations = (_relation_rows(selected_req)
                          if selected_req is not None else [])
    selected_group_item, selected_group_reqs = _selected_group_context(
        selected_group, requirements, spec_rows)
    return render_template(
        "tm/req_tree.html", project=project, spec_rows=spec_rows,
        versions=versions, links=links, editable=_editable(project),
        copy_available=can_any_active_project(
            current_user, REQUIREMENTS_MANAGE_PERMISSION),
        copy_history_available=can(current_user, project, "copy.history"),
        stats=stats, group_origins=group_origins,
        selected_spec=selected_spec, selected_group=selected_group,
        selected_group_item=selected_group_item,
        selected_group_reqs=selected_group_reqs,
        selected_req=selected_req, selected_relations=selected_relations,
        relation_types=list(TMRequirementRelationType))


def _requirement_link_counts(requirements):
    links = {}
    req_ids = {r.id for r in requirements}
    for row in TMReqCaseLink.query.all():
        if row.requirement_id in req_ids:
            links[row.requirement_id] = links.get(row.requirement_id, 0) + 1
    return links


def _selected_requirement_objects(project, spec_rows):
    selected_req = None
    selected_group = None
    selected_spec = None
    if request.args.get("req"):
        selected_req = _get_req_or_404(project, request.args.get("req"))
        selected_spec = db.session.get(
            TMRequirementSpecification, selected_req.specification_id)
        selected_group = db.session.get(
            TMRequirementGroup, selected_req.group_id) if selected_req.group_id else None
    elif request.args.get("group"):
        selected_group = db.session.get(
            TMRequirementGroup, request.args.get("group"))
        if selected_group is None or selected_group.project_id != project.id:
            abort(404)
        selected_spec = db.session.get(
            TMRequirementSpecification, selected_group.specification_id)
    elif request.args.get("spec"):
        selected_spec = _get_spec_or_404(project, request.args.get("spec"))
    if selected_spec is None and spec_rows:
        selected_spec = spec_rows[0]["spec"]
    return selected_req, selected_group, selected_spec


def _selected_group_context(selected_group, requirements, spec_rows):
    selected_group_item = None
    selected_group_reqs = []
    if selected_group is None:
        return None, []
    selected_group_reqs = [req for req in requirements
                           if req.group_id == selected_group.id]
    for spec_row in spec_rows:
        for item in spec_row["tree"]:
            if item["group"].id == selected_group.id:
                selected_group_item = item
                break
        if selected_group_item is not None:
            break
    return selected_group_item, selected_group_reqs


# ---------- requirement specifications (REQ-01/REQ-09) ----------


def _spec_form_values(_spec):
    return {
        "title": (request.form.get("title") or "").strip(),
        "scope": request.form.get("scope") or "",
        "acceptance_criteria": request.form.get("acceptance_criteria") or "",
        "type_raw": request.form.get("type") or "functional",
        "status_raw": request.form.get("status") or "draft",
    }


def _apply_spec_form(spec, values):
    spec.title = values["title"][:255]
    spec.scope = values["scope"]
    spec.acceptance_criteria = values["acceptance_criteria"]
    spec.type = TMRequirementSpecificationType(values["type_raw"])
    spec.status = TMRequirementSpecificationStatus(values["status_raw"])


def _spec_form_context(project, spec=None):
    return {"project": project, "spec": spec, "include_tiptap": True,
            "types": list(TMRequirementSpecificationType),
            "statuses": list(TMRequirementSpecificationStatus)}


@tm_bp.route("/projects/<project_id>/requirements/specifications/new",
             methods=["GET", "POST"])
@login_required
def req_spec_new(project_id):
    project = _get_req_project_or_404(project_id)
    if not _editable(project):
        abort(403)
    if request.method == "POST":
        values = _spec_form_values(None)
        if not values["title"]:
            flash(TITLE_REQUIRED_MESSAGE, "error")
        else:
            try:
                spec = TMRequirementSpecification(
                    project_id=project.id,
                    created_by=current_user.username)
                _apply_spec_form(spec, values)
            except ValueError:
                flash("Unknown specification type or status.", "error")
            else:
                db.session.add(spec)
                record_audit(current_user.username,
                             "tm.requirement_specification.created",
                             f"{project.code}: {spec.title}")
                flash(f"Requirement specification {spec.title} created.",
                      "info")
                return redirect(url_for("tm.req_spec_detail",
                                        project_id=project.id,
                                        spec_id=spec.id))
    return render_template("tm/req_spec_form.html",
                           **_spec_form_context(project))


@tm_bp.route("/projects/<project_id>/requirements/specifications/<spec_id>/edit",
             methods=["GET", "POST"])
@login_required
def req_spec_edit(project_id, spec_id):
    project = _get_req_project_or_404(project_id)
    spec = _get_spec_or_404(project, spec_id)
    if not _editable(project):
        abort(403)
    if request.method == "POST":
        values = _spec_form_values(spec)
        if not values["title"]:
            flash(TITLE_REQUIRED_MESSAGE, "error")
        else:
            try:
                _apply_spec_form(spec, values)
            except ValueError:
                flash("Unknown specification type or status.", "error")
            else:
                record_audit(current_user.username,
                             "tm.requirement_specification.updated",
                             f"{project.code}: {spec.title}")
                flash("Requirement specification updated.", "info")
                return redirect(url_for("tm.req_spec_detail",
                                        project_id=project.id,
                                        spec_id=spec.id))
    return render_template("tm/req_spec_form.html",
                           **_spec_form_context(project, spec))


def requirement_specification_stats(project, spec):
    """REQ-09: status counts plus coverage metrics. Not-testable
    requirements are visible but excluded from every percentage/count
    metric other than their own explicit count (REQ-10)."""
    reqs = TMRequirement.query.filter_by(specification_id=spec.id).all()
    status_counts = Counter(r.status.value for r in reqs)
    rows, _project_counts = coverage_for_project(project)
    rows = [r for r in rows if r["req"].specification_id == spec.id]
    counts, executed, passed = _specification_coverage_counts(rows)
    testable = counts["covered"] + counts["uncovered"]
    coverage_percent = round((counts["covered"] / testable) * 100) \
        if testable else 0
    return {"status_counts": status_counts, "counts": counts,
            "coverage_percent": coverage_percent,
            "covered_by_executed": executed,
            "covered_by_passed": passed,
            "total": len(reqs), "testable": testable}


def _specification_coverage_counts(rows):
    counts = {"covered": 0, "uncovered": 0, "not_testable": 0}
    executed = 0
    passed = 0
    for row in rows:
        counts[row["bucket"]] += 1
        if row["bucket"] == "not_testable":
            continue
        case_ids = [c.id for c in row["cases"]]
        if not case_ids:
            continue
        latest = []
        for case_id in case_ids:
            execution = TMExecution.query.filter_by(case_id=case_id).order_by(
                *execution_order_clause(descending=True)).first()
            if execution is not None:
                latest.append(execution.status)
        if len(latest) == len(case_ids):
            executed += 1
            if all(status == TMResultStatus.PASSED for status in latest):
                passed += 1
    return counts, executed, passed


@tm_bp.route("/projects/<project_id>/requirements/specifications/<spec_id>")
@login_required
def req_spec_detail(project_id, spec_id):
    project = _get_req_project_or_404(project_id)
    spec = _get_spec_or_404(project, spec_id)
    tree, ungrouped = _tree_for_specification(spec)
    reqs = TMRequirement.query.filter_by(specification_id=spec.id).all()
    versions = {r.id: r.version_row() for r in reqs}
    stats = requirement_specification_stats(project, spec)
    from .attachment_routes import attachment_rows
    spec_attachments = attachment_rows(
        current_user, project, "requirement_specification", spec.id)
    return render_template(
        "tm/req_spec_detail.html", project=project, spec=spec, tree=tree,
        ungrouped=ungrouped, versions=versions, stats=stats,
        spec_attachments=spec_attachments,
        editable=_editable(project),
        sources_manage=can(current_user, project, "connections.bind"),
        copy_available=can_any_active_project(
            current_user, REQUIREMENTS_MANAGE_PERMISSION),
        origin_text=origin_reference_text(spec))


@tm_bp.route("/projects/<project_id>/requirements/specifications/<spec_id>/document",
             methods=["GET", "POST"])
@login_required
def req_spec_document(project_id, spec_id):
    """REQ-09 specification document with D12 output formats."""
    project = _get_req_project_or_404(project_id)
    spec = _get_spec_or_404(project, spec_id)
    export_format = request.form.get("format") if request.method == "POST" else None
    if request.method == "GET" and request.args.get("format"):
        abort(405)
    if export_format:
        try:
            export_format = validate_format(export_format)
        except ValueError:
            abort(400)
        content = build_requirement_specification_content(project, spec)
        payload = {"project_id": project.id, "specification_id": spec.id}
        return deliver_document(current_user, project,
                                "requirement_specification", content["title"],
                                export_format, payload, content)
    tree, ungrouped = _tree_for_specification(spec)
    reqs = TMRequirement.query.filter_by(specification_id=spec.id).all()
    versions = {r.id: r.version_row() for r in reqs}
    links = {}
    for req in reqs:
        rows = []
        for link in TMReqCaseLink.query.filter_by(requirement_id=req.id):
            case = db.session.get(TMTestCase, link.case_id)
            if case is not None:
                rows.append({"case": case, "link": link,
                             "outdated": link.requirement_version
                             != req.current_version})
        links[req.id] = rows
    relations = {r.id: _relation_rows(r) for r in reqs}
    stats = requirement_specification_stats(project, spec)
    return render_template(
        "tm/req_spec_document.html", project=project, spec=spec, tree=tree,
        ungrouped=ungrouped, versions=versions, links=links,
        relations=relations, stats=stats, export_formats=OUTPUT_FORMATS,
        branding=document_branding(), generated_at=utcnow())


# ---------- groups and requirements ----------


@tm_bp.route("/projects/<project_id>/requirements/groups/new",
             methods=["POST"])
@login_required
def group_new(project_id):
    project = _get_req_project_or_404(project_id)
    if not _editable(project):
        abort(403)
    name = (request.form.get("name") or "").strip()
    parent = request.form.get("parent_id") or None
    parent_group = None
    if parent:
        parent_group = db.session.get(TMRequirementGroup, parent)
        if parent_group is None or parent_group.project_id != project.id:
            abort(404)
    spec = _spec_from_form(project)
    if parent_group is not None and parent_group.specification_id != spec.id:
        flash("The parent group belongs to another specification.",
              "error")
        return redirect(url_for(TM_REQ_TREE_ENDPOINT, project_id=project.id))
    if name:
        db.session.add(TMRequirementGroup(
            project_id=project.id, specification_id=spec.id,
            parent_id=parent, name=name[:255]))
        record_audit(current_user.username, "tm.requirement_group.created",
                     f"{project.code}: {name}")
        flash(f"Group {name} created.", "info")
    return redirect(url_for(TM_REQ_TREE_ENDPOINT, project_id=project.id))


@tm_bp.route("/projects/<project_id>/requirements/new",
             methods=["GET", "POST"])
@login_required
def req_new(project_id):
    project = _get_req_project_or_404(project_id)
    if not _editable(project):
        abort(403)
    if request.method == "POST":
        response = _create_requirement_from_form(project)
        if response is not None:
            return response
    specs = _specs_for_form(project)
    groups = TMRequirementGroup.query.filter_by(project_id=project.id).all()
    return render_template("tm/req_form.html", project=project, req=None,
                           include_tiptap=True,
                           version=None, groups=groups, specs=specs,
                           types=list(TMRequirementType),
                           statuses=list(TMRequirementStatus),
                           template_defaults={
                               "requirement_description": default_content(
                                   current_user, project,
                                   "requirement_description")})


def _create_requirement_from_form(project):
    title = (request.form.get("title") or "").strip()
    if not title:
        flash(TITLE_REQUIRED_MESSAGE, "error")
        return None
    group_id = request.form.get("group_id") or None
    group = None
    if group_id:
        group = db.session.get(TMRequirementGroup, group_id)
        if group is None or group.project_id != project.id:
            abort(404)
    spec = _spec_from_form(project)
    if group is not None and group.specification_id != spec.id:
        flash("The selected group belongs to another "
              "specification.", "error")
        return redirect(url_for("tm.req_new", project_id=project.id))
    req = TMRequirement(
        project_id=project.id,
        specification_id=spec.id,
        identifier=project.next_identifier("REQ"),
        group_id=group_id,
        type=TMRequirementType(
            request.form.get("type") or "functional"),
        priority=(request.form.get("priority") or "medium")[:16],
        owner=(request.form.get("owner") or "").strip()[:64],
        external_ref=(request.form.get("external_ref") or "")
        .strip()[:512],
        created_by=current_user.username)
    db.session.add(req)
    db.session.flush()
    version = TMRequirementVersion(
        requirement_id=req.id, version=1, title=title[:255],
        description=(request.form.get("description") or ""),
        author=current_user.username, change_note="created")
    db.session.add(version)
    db.session.flush()
    record_audit(
        current_user.username, "tm.requirement.created", req.identifier,
        object_type="requirement", object_id=req.id, project_id=project.id,
        content_reference=requirement_version_content_reference(version),
        content_hash=requirement_version_content_hash(version))
    from .extension_svc import notify_after_save
    notify_after_save("requirement", project.id, req.id,
                      actor_username=current_user.username,
                      summary=f"created {req.identifier}")
    flash(f"Requirement {req.identifier} created.", "info")
    return redirect(url_for(TM_REQ_DETAIL_ENDPOINT, project_id=project.id,
                            req_id=req.id))


def _relation_rows(req):
    rows = []
    outgoing = TMRequirementRelation.query.filter_by(
        requirement_id=req.id).all()
    incoming = TMRequirementRelation.query.filter_by(
        related_requirement_id=req.id).all()
    for rel in outgoing:
        rows.append({"relation": rel, "other": rel.related_requirement,
                     "label": rel.relation_type.forward_label,
                     "direction": "outgoing"})
    for rel in incoming:
        rows.append({"relation": rel, "other": rel.requirement,
                     "label": rel.relation_type.inverse_label,
                     "direction": "incoming"})
    return rows


@tm_bp.route("/projects/<project_id>/requirements/<req_id>")
@login_required
def req_detail(project_id, req_id):
    project = _get_req_project_or_404(project_id)
    req = _get_req_or_404(project, req_id)
    version = req.version_row()
    linked = []
    for row in TMReqCaseLink.query.filter_by(requirement_id=req.id):
        case = db.session.get(TMTestCase, row.case_id)
        if case is not None:
            linked.append({"case": case, "version": case.version_row(),
                           "link": row,
                           "covered_version": row.requirement_version,
                           "outdated": row.requirement_version
                           != req.current_version})
    versions = TMRequirementVersion.query.filter_by(
        requirement_id=req.id).order_by(
        TMRequirementVersion.version.desc()).all()
    cases = TMTestCase.query.filter_by(project_id=project.id).all()
    linked_ids = {row.case_id for row in
                  TMReqCaseLink.query.filter_by(requirement_id=req.id)}
    suites = TMSuite.query.filter_by(project_id=project.id).all()
    candidates = TMRequirement.query.filter(
        TMRequirement.project_id == project.id,
        TMRequirement.id != req.id).order_by(TMRequirement.identifier).all()
    from .attachment_routes import attachment_rows
    from .extension_svc import render_extension_panels
    extension_panels = render_extension_panels(
        "requirement", project,
        {"object_type": "requirement", "project_id": project.id,
         "requirement_id": req.id, "identifier": req.identifier},
        current_user)
    from .signatures import signatures_for_object
    signature_map = {}
    for signature in signatures_for_object("requirement", req.id):
        try:
            version_number = int(signature.object_version)
        except (TypeError, ValueError):
            continue
        signature_map.setdefault(version_number, []).append(signature)
    return render_template(
        "tm/req_detail.html", project=project, req=req, version=version,
        extension_panels=extension_panels,
        linked=linked, versions=versions, editable=_editable(project),
        version_states={
            row.version: {
                "locked": requirement_version_locked(row),
                "delete_blocker": requirement_version_delete_blocker(row),
            } for row in versions},
        blocker_explanation=version_delete_blocker_explanation,
        signature_map=signature_map,
        current_signatures=signature_map.get(req.current_version, []),
        copy_available=can_any_active_project(
            current_user, REQUIREMENTS_MANAGE_PERMISSION),
        origin_text=origin_reference_text(req),
        keywords=keywords_of_requirement(req.id),
        all_keywords=TMKeyword.query.filter_by(project_id=project.id)
        .order_by(TMKeyword.name).all(),
        req_attachments=attachment_rows(current_user, project,
                                        "requirement", req.id),
        all_cases=[{"case": c, "version": c.version_row()} for c in cases],
        linked_ids=linked_ids, suites=suites,
        relations=_relation_rows(req), relation_candidates=candidates,
        relation_types=list(TMRequirementRelationType),
        source_link=_external_source_link(req))


@tm_bp.route("/projects/<project_id>/requirements/<req_id>/edit",
             methods=["GET", "POST"])
@login_required
def req_edit(project_id, req_id):
    """REQ-03/VER-06: draft requirements edit in place; once non-Draft or
    exactly coverage-linked, content editing creates an immutable copy with
    a mandatory change note."""
    project = _get_req_project_or_404(project_id)
    req = _get_req_or_404(project, req_id)
    if not _editable(project):
        abort(403)
    version = req.version_row()
    if request.method == "POST":
        if _mapped_source_edit_attempted(req, version):
            flash("Mapped fields are mastered by the external requirement "
                  "source and cannot be edited locally.", "error")
            return redirect(url_for(TM_REQ_EDIT_ENDPOINT,
                                    project_id=project.id, req_id=req.id))
        return _update_requirement_from_form(project, req, version)
    specs = _specs_for_form(project)
    groups = TMRequirementGroup.query.filter_by(project_id=project.id).all()
    return render_template("tm/req_form.html", project=project, req=req,
                           include_tiptap=True,
                           version=version, groups=groups, specs=specs,
                           types=list(TMRequirementType),
                           statuses=list(TMRequirementStatus),
                           template_defaults={},
                           content_locked=requirement_version_locked(version),
                           source_link=_external_source_link(req))


def _requirement_form_status(req):
    try:
        return TMRequirementStatus(
            request.form.get("status") or req.status.value)
    except ValueError:
        return req.status


def _requirement_form_values(req, title, version=None):
    description = request.form.get("description")
    if description is None and version is not None:
        description = version.description
    return {
        "title": title,
        "type": TMRequirementType(request.form.get("type") or req.type.value),
        "status": _requirement_form_status(req),
        "priority": (request.form.get("priority") or req.priority)[:16],
        "owner": (request.form.get("owner") or "").strip()[:64],
        "external_ref": (request.form.get("external_ref") or "").strip()[:512],
        "note": (request.form.get("change_note") or "").strip(),
        "description": description or "",
    }


def _requirement_form_content_changed(values, version):
    return values["title"][:255] != version.title or \
        values["description"] != version.description


def _apply_requirement_form_fields(req, values):
    req.type = values["type"]
    req.status = values["status"]
    req.priority = values["priority"]
    req.owner = values["owner"]
    req.external_ref = values["external_ref"]


def _requirement_approval_transition(previous_status, new_status) -> bool:
    return previous_status != new_status and new_status == TMRequirementStatus.VALID


def _sign_requirement_approval(project, req, version, auth):
    if auth is None:
        return None
    return sign_object(
        current_user, auth, action="requirement_approval",
        object_type="requirement", object_id=req.id,
        object_version=version.version, object_identifier=req.identifier,
        content_hash=requirement_version_content_hash(version),
        project_id=project.id, comment=signature_comment(),
        content_reference=requirement_version_content_reference(version))


def _save_unlocked_requirement_edit(req, version, values, content_changed):
    if content_changed:
        version.title = values["title"][:255]
        version.description = values["description"]
    # Keep the normally compatibility-committed audit row inside the caller's
    # transaction. Approval signing happens immediately after this helper and
    # must commit or roll back together with the status/content mutation.
    record_audit(current_user.username, "tm.requirement.updated",
                 f"{req.identifier} v{version.version}", commit=False)
    from .extension_svc import notify_after_save
    notify_after_save("requirement", req.project_id, req.id,
                      actor_username=current_user.username,
                      summary=f"saved {req.identifier} v{version.version}")
    flash("Requirement updated.", "info")


def _update_requirement_from_form(project, req, version):
    title = (request.form.get("title") or "").strip()
    if not title and _external_source_link(req) is not None and \
            "title" not in request.form and version is not None:
        title = version.title
    if not title:
        flash(TITLE_REQUIRED_MESSAGE, "error")
        return redirect(url_for(TM_REQ_EDIT_ENDPOINT, project_id=project.id,
                                req_id=req.id))
    values = _requirement_form_values(req, title, version)
    previous_status = req.status
    content_changed = _requirement_form_content_changed(values, version)
    needs_new_version = requirement_content_copy_required(
        version, previous_status, values["status"], content_changed)
    approval = _requirement_approval_transition(previous_status, values["status"])
    signature_auth = None
    if approval:
        try:
            signature_auth = prepare_signature(
                current_user, project, "requirement_approval",
                object_type="requirement", object_id=req.id)
        except SignatureAuthenticationError as exc:
            db.session.rollback()
            flash(str(exc), "error")
            return redirect(url_for(TM_REQ_EDIT_ENDPOINT,
                                    project_id=project.id, req_id=req.id))
    _apply_requirement_form_fields(req, values)
    if not needs_new_version:
        _save_unlocked_requirement_edit(req, version, values, content_changed)
        if approval:
            # The hash must bind the post-edit bytes even when the unlocked
            # draft row is updated in place rather than copied forward.
            db.session.flush()
            _sign_requirement_approval(project, req, version, signature_auth)
        db.session.commit()
    else:
        response = _version_requirement_from_form(
            project, req, values, signature_auth=signature_auth,
            sign_approval=approval)
        if response is not None:
            return response
    if needs_new_version:
        return redirect(url_for(TM_REQ_EDIT_ENDPOINT, project_id=project.id,
                                req_id=req.id))
    return redirect(url_for(TM_REQ_DETAIL_ENDPOINT, project_id=project.id,
                            req_id=req.id))


def _version_requirement_from_form(project, req, values, *,
                                   signature_auth=None, sign_approval=False):
    note = values["note"]
    if not note:
        db.session.rollback()
        flash("A change note is required once the requirement "
              "leaves Draft or is used by coverage.", "error")
        return redirect(url_for(TM_REQ_EDIT_ENDPOINT,
                                project_id=project.id,
                                req_id=req.id))
    source_number = req.current_version
    number = allocate_next_requirement_version(req)
    version = TMRequirementVersion(
        requirement_id=req.id, version=number,
        title=values["title"][:255],
        description=values["description"],
        author=current_user.username, change_note=note[:512])
    db.session.add(version)
    db.session.flush()
    if sign_approval:
        _sign_requirement_approval(project, req, version, signature_auth)
    record_audit(
        current_user.username, "tm.requirement.version_created",
        f"{req.identifier} v{source_number} -> v{number}",
        object_type="requirement", object_id=req.id,
        project_id=req.project_id,
        content_reference=requirement_version_content_reference(version),
        content_hash=requirement_version_content_hash(version))
    from .extension_svc import notify_after_save
    notify_after_save("requirement", req.project_id, req.id,
                      actor_username=current_user.username,
                      summary=f"saved {req.identifier} v{number}")
    flash(f"New version v{number} created.", "info")
    return None


@tm_bp.route("/projects/<project_id>/requirements/<req_id>/versions/<int:version_number>/delete",
             methods=["POST"])
@login_required
def req_version_delete(project_id, req_id, version_number):
    """VER-06/VER-04: delete only an unlocked newest requirement version."""
    project = _get_req_project_or_404(project_id)
    req = _get_req_or_404(project, req_id)
    if not _editable(project):
        abort(403)
    version = req.version_row(version_number)
    if version is None:
        abort(404)
    blocker = requirement_version_delete_blocker(version)
    if blocker:
        flash(f"Version {version_number} cannot be deleted: {blocker}.", "error")
        return redirect(url_for(TM_REQ_DETAIL_ENDPOINT,
                                project_id=project.id, req_id=req.id))
    from ..audit_foundation import (AuditReasonRequired, require_valid_reason,
                                    write_audit_record)
    try:
        reason = require_valid_reason(
            "tm.object_deleted", request.form.get("reason"))
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(TM_REQ_DETAIL_ENDPOINT,
                                project_id=project.id, req_id=req.id))
    identifier = req.identifier
    delete_requirement_version(version)
    write_audit_record(
        current_user.username, "tm.requirement.version_deleted",
        f"{identifier} v{version_number}", actor_user=current_user,
        object_type="requirement_version", object_id=f"{req_id}:{version_number}",
        project_id=project.id, reason=reason,
        changes={"requirement_version": {"old": version_number, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    flash(f"Requirement version {version_number} deleted; its number is never reused.",
          "info")
    return redirect(url_for(TM_REQ_DETAIL_ENDPOINT,
                            project_id=project.id, req_id=req.id))


@tm_bp.route("/projects/<project_id>/requirements/<req_id>/compare")
@login_required
def req_compare(project_id, req_id):
    """VER-12/13: read-only word-level comparison of requirement versions."""
    project = _get_req_project_or_404(project_id)
    req = _get_req_or_404(project, req_id)
    try:
        left_no, right_no = requested_version_numbers(
            request.args, req.current_version)
        view_mode = requested_view_mode(request.args)
    except ValueError:
        abort(400)
    versions = TMRequirementVersion.query.filter_by(
        requirement_id=req.id).order_by(TMRequirementVersion.version).all()
    by_number = {row.version: row for row in versions}
    left = by_number.get(left_no)
    right = by_number.get(right_no)
    if left is None or right is None:
        abort(404)
    comparison = compare_requirement_versions(project, req, left, right)
    return render_template("tm/req_compare.html", project=project,
                           comparison=comparison, versions=versions,
                           view_mode=view_mode)


# ---------- requirement relations (REQ-11) ----------


@tm_bp.route("/projects/<project_id>/requirements/<req_id>/relations",
             methods=["POST"])
@login_required
def req_relation_new(project_id, req_id):
    project = _get_req_project_or_404(project_id)
    req = _get_req_or_404(project, req_id)
    if not _editable(project):
        abort(403)
    other = _get_req_or_404(
        project, request.form.get("related_requirement_id") or "")
    if other.id == req.id:
        flash("A requirement cannot be related to itself.", "error")
        return redirect(url_for(TM_REQ_DETAIL_ENDPOINT, project_id=project.id,
                                req_id=req.id))
    try:
        rel_type = TMRequirementRelationType(
            request.form.get("relation_type") or "")
    except ValueError:
        flash("Unknown relation type.", "error")
        return redirect(url_for(TM_REQ_DETAIL_ENDPOINT, project_id=project.id,
                                req_id=req.id))
    duplicate = TMRequirementRelation.query.filter_by(
        requirement_id=req.id, related_requirement_id=other.id,
        relation_type=rel_type).first()
    if rel_type in (TMRequirementRelationType.RELATED,
                    TMRequirementRelationType.DUPLICATE):
        duplicate = duplicate or TMRequirementRelation.query.filter_by(
            requirement_id=other.id, related_requirement_id=req.id,
            relation_type=rel_type).first()
    if duplicate is not None:
        flash("This relation already exists.", "error")
        return redirect(url_for(TM_REQ_DETAIL_ENDPOINT, project_id=project.id,
                                req_id=req.id))
    rel = TMRequirementRelation(
        project_id=project.id, requirement_id=req.id,
        related_requirement_id=other.id, relation_type=rel_type,
        created_by=current_user.username)
    db.session.add(rel)
    record_audit(current_user.username, "tm.requirement.relation_created",
                 f"{req.identifier} {rel_type.value} {other.identifier}")
    flash("Requirement relation added.", "info")
    return redirect(url_for(TM_REQ_DETAIL_ENDPOINT, project_id=project.id,
                            req_id=req.id))


@tm_bp.route("/projects/<project_id>/requirements/relations/<relation_id>/delete",
             methods=["POST"])
@login_required
def req_relation_delete(project_id, relation_id):
    project = _get_req_project_or_404(project_id)
    rel = db.session.get(TMRequirementRelation, relation_id)
    if rel is None or rel.project_id != project.id:
        abort(404)
    if not _editable(project):
        abort(403)
    source = db.session.get(TMRequirement, rel.requirement_id)
    target = db.session.get(TMRequirement, rel.related_requirement_id)
    redirect_req_id = source.id if source is not None else target.id
    label = (f"{source.identifier if source else '?'} "
             f"{rel.relation_type.value} "
             f"{target.identifier if target else '?'}")
    db.session.delete(rel)
    record_audit(current_user.username, "tm.requirement.relation_deleted",
                 label)
    flash("Requirement relation removed.", "info")
    return redirect(url_for(TM_REQ_DETAIL_ENDPOINT, project_id=project.id,
                            req_id=redirect_req_id))


# ---------- traceability (REQ-04/REQ-12) ----------


@tm_bp.route("/projects/<project_id>/requirements/<req_id>/links",
             methods=["POST"])
@login_required
def req_links(project_id, req_id):
    """Assign cases to the requirement — checkbox set plus optional
    whole-suite bulk assignment. New links pin the requirement revision
    current at link time (REQ-12); untouched existing links keep theirs."""
    project = _get_req_project_or_404(project_id)
    req = _get_req_or_404(project, req_id)
    if not _editable(project):
        abort(403)
    valid = {c.id for c in
             TMTestCase.query.filter_by(project_id=project.id)}
    want = {cid for cid in request.form.getlist("case_ids") if cid in valid}
    for suite_id in request.form.getlist("suite_ids"):
        acc = []
        _cases_in_suite(suite_id, acc)
        want |= {c.id for c in acc if c.id in valid}
    for row in TMReqCaseLink.query.filter_by(requirement_id=req.id).all():
        if row.case_id not in want:
            db.session.delete(row)
    have = {r.case_id for r in
            TMReqCaseLink.query.filter_by(requirement_id=req.id).all()}
    for cid in want - have:
        db.session.add(TMReqCaseLink(
            requirement_id=req.id, case_id=cid,
            requirement_version=req.current_version))
    record_audit(current_user.username, "tm.requirement.linked",
                 f"{req.identifier}: {len(want)} cases")
    flash("Linked cases updated.", "info")
    return redirect(url_for(TM_REQ_DETAIL_ENDPOINT, project_id=project.id,
                            req_id=req.id))


def _cases_in_suite(suite_id, acc):
    for c in TMTestCase.query.filter_by(suite_id=suite_id).all():
        acc.append(c)
    for sub in TMSuite.query.filter_by(parent_id=suite_id).all():
        _cases_in_suite(sub.id, acc)


@tm_bp.route("/projects/<project_id>/cases/<case_id>/requirements",
             methods=["POST"])
@login_required
def case_reqs(project_id, case_id):
    """The other direction: assign requirement coverage from the case."""
    project = _get_req_project_or_404(project_id)
    case = db.session.get(TMTestCase, case_id)
    if case is None or case.project_id != project.id:
        abort(404)
    if not _editable(project):
        abort(403)
    requirements = {r.id: r for r in
                    TMRequirement.query.filter_by(project_id=project.id)}
    want = {rid for rid in request.form.getlist("requirement_ids")
            if rid in requirements}
    for row in TMReqCaseLink.query.filter_by(case_id=case.id).all():
        if row.requirement_id not in want:
            db.session.delete(row)
    have = {r.requirement_id for r in
            TMReqCaseLink.query.filter_by(case_id=case.id).all()}
    for rid in want - have:
        db.session.add(TMReqCaseLink(
            requirement_id=rid, case_id=case.id,
            requirement_version=requirements[rid].current_version))
    record_audit(current_user.username, "tm.case.requirements_linked",
                 f"{case.identifier}: {len(want)} requirements")
    flash("Requirements updated.", "info")
    return redirect(url_for("tm.case_detail", project_id=project.id,
                            case_id=case.id))


# ---------- auto-generation (REQ-07) ----------


@tm_bp.route("/projects/<project_id>/requirements/generate",
             methods=["POST"])
@login_required
def req_generate(project_id):
    """REQ-07: one placeholder Draft case per selected requirement in a
    chosen suite, pre-linked at the requirement's current revision."""
    project = _get_req_project_or_404(project_id)
    if not _editable(project):
        abort(403)
    suite_id = request.form.get("suite_id") or None
    if suite_id and (db.session.get(TMSuite, suite_id) is None or
                     db.session.get(TMSuite, suite_id).project_id
                     != project.id):
        abort(404)
    created = 0
    for rid in request.form.getlist("requirement_ids"):
        req = _get_req_or_404(project, rid)
        v = req.version_row()
        case = TMTestCase(project_id=project.id,
                          identifier=project.next_identifier("TC"),
                          suite_id=suite_id,
                          created_by=current_user.username)
        db.session.add(case)
        db.session.flush()
        from .models import TMTestCaseVersion
        db.session.add(TMTestCaseVersion(
            case_id=case.id, version=1,
            title=(v.title if v else req.identifier)[:255],
            summary=f"Placeholder generated for {req.identifier}.",
            author=current_user.username,
            change_note="generated from requirement"))
        db.session.flush()
        db.session.add(TMReqCaseLink(
            requirement_id=req.id, case_id=case.id,
            requirement_version=req.current_version))
        created += 1
    record_audit(current_user.username, "tm.requirement.generated",
                 f"{project.code}: {created} placeholder cases")
    flash(f"{created} placeholder case{'s' if created != 1 else ''} "
          "generated and pre-linked.", "info")
    return redirect(url_for(TM_REQ_TREE_ENDPOINT, project_id=project.id))


# ---------- coverage (REQ-05/REQ-10/REQ-12) ----------


def coverage_for_project(project, plan=None, build=None):
    """REQ-05: per-requirement coverage + latest result against the
    selected plan/build. REQ-10 keeps Not testable visible in its own
    bucket and out of coverage metrics; REQ-12 exposes the revision pin."""
    reqs = TMRequirement.query.filter_by(project_id=project.id).all()
    out = []
    counts = {"covered": 0, "uncovered": 0, "not_testable": 0}
    for req in reqs:
        row = _coverage_row(req, plan, build)
        counts[row["bucket"]] += 1
        out.append(row)
    return out, counts


def _coverage_row(req, plan, build):
    cases, link_rows = _coverage_cases_and_links(req)
    if req.status == TMRequirementStatus.NOT_TESTABLE:
        bucket = "not_testable"
    elif cases:
        bucket = "covered"
    else:
        bucket = "uncovered"
    return {"req": req, "version": req.version_row(),
            "specification": req.specification,
            "cases": cases, "link_rows": link_rows,
            "bucket": bucket, "results": _coverage_results(plan, build, cases),
            "outdated_links": sum(1 for row in link_rows
                                  if row["outdated"])}


def _coverage_cases_and_links(req):
    link_rows = []
    cases = []
    for link in TMReqCaseLink.query.filter_by(requirement_id=req.id).all():
        case = db.session.get(TMTestCase, link.case_id)
        if case is None:
            continue
        cases.append(case)
        link_rows.append({
            "case": case, "link": link,
            "covered_version": link.requirement_version,
            "current_version": req.current_version,
            "outdated": link.requirement_version != req.current_version})
    return cases, link_rows


def _coverage_results(plan, build, cases):
    results = {}
    if plan is None or not cases:
        return results
    for case in cases:
        if build:
            result_build_id = build.id
        else:
            from .milestones import latest_active_build
            latest = latest_active_build(plan)
            result_build_id = latest.id if latest is not None else None
        eff = effective_execution(plan.id, case.id, result_build_id, None)
        results[case.id] = eff.status.value if eff else "not run"
    return results


@tm_bp.route("/projects/<project_id>/requirements/coverage")
@login_required
def coverage(project_id):
    project = _get_req_project_or_404(project_id)
    plan_id = request.args.get("plan") or None
    plan = db.session.get(TMPlan, plan_id) if plan_id else None
    if plan is not None and plan.project_id != project.id:
        abort(404)
    build_id = request.args.get("build") or None
    build = None
    if plan is not None:
        build = next((b for b in plan.builds if b.id == build_id), None)
        if build is None and build_id is None:
            from .milestones import latest_active_build
            build = latest_active_build(plan)
    rows, counts = coverage_for_project(project, plan, build)
    coverage_filter = (request.args.get("coverage") or "").strip()
    if coverage_filter:
        rows = [r for r in rows if r["bucket"] == coverage_filter]
    plans = TMPlan.query.filter_by(project_id=project.id).all()
    return render_template("tm/coverage.html", project=project, rows=rows,
                           counts=counts, plans=plans, plan=plan,
                           build=build, args=request.args)
