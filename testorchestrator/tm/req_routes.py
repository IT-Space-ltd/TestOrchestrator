"""Requirements (spec §7.4): tree, versioning, traceability, coverage."""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .exec_models import effective_execution
from .models import (TMPlan, TMReqCaseLink, TMRequirement,
                     TMRequirementGroup, TMRequirementStatus,
                     TMRequirementType, TMRequirementVersion, TMSuite,
                     TMTestCase)
from .permissions import can
from .routes import _get_project_or_404


def _editable(project):
    return can(current_user, project, "requirements.manage") \
        and not project.is_readonly


def _get_req_or_404(project, req_id):
    req = db.session.get(TMRequirement, req_id)
    if req is None or req.project_id != project.id:
        abort(404)
    return req


def _tree(project):
    groups = TMRequirementGroup.query.filter_by(
        project_id=project.id).order_by(TMRequirementGroup.order,
                                        TMRequirementGroup.name).all()
    reqs = TMRequirement.query.filter_by(project_id=project.id).all()

    def walk(parent, depth):
        out = []
        for g in [g for g in groups if g.parent_id == parent]:
            out.append({"group": g, "depth": depth,
                        "reqs": [r for r in reqs if r.group_id == g.id]})
            out.extend(walk(g.id, depth + 1))
        return out

    return walk(None, 0), [r for r in reqs if r.group_id is None]


@tm_bp.route("/projects/<project_id>/requirements")
@login_required
def req_tree(project_id):
    project = _get_project_or_404(project_id)
    if not project.opt_requirements:
        abort(404)  # OPT-03: option off hides the area
    tree, ungrouped = _tree(project)
    versions = {r.id: r.version_row() for r in
                TMRequirement.query.filter_by(project_id=project.id)}
    links = {}
    for row in TMReqCaseLink.query.all():
        links.setdefault(row.requirement_id, 0)
        links[row.requirement_id] += 1
    return render_template("tm/req_tree.html", project=project, tree=tree,
                           ungrouped=ungrouped, versions=versions,
                           links=links, editable=_editable(project),
                           groups=[g["group"] for g in tree])


@tm_bp.route("/projects/<project_id>/requirements/groups/new",
             methods=["POST"])
@login_required
def group_new(project_id):
    project = _get_project_or_404(project_id)
    if not _editable(project):
        abort(403)
    name = (request.form.get("name") or "").strip()
    parent = request.form.get("parent_id") or None
    if parent:
        pg = db.session.get(TMRequirementGroup, parent)
        if pg is None or pg.project_id != project.id:
            abort(404)
    if name:
        db.session.add(TMRequirementGroup(project_id=project.id,
                                          parent_id=parent, name=name[:255]))
        db.session.commit()
        flash(f"Group {name} created.", "info")
    return redirect(url_for("tm.req_tree", project_id=project.id))


@tm_bp.route("/projects/<project_id>/requirements/new",
             methods=["GET", "POST"])
@login_required
def req_new(project_id):
    project = _get_project_or_404(project_id)
    if not _editable(project):
        abort(403)
    if request.method == "POST":
        title = (request.form.get("title") or "").strip()
        if not title:
            flash("Title is required.", "error")
        else:
            req = TMRequirement(
                project_id=project.id,
                identifier=project.next_identifier("REQ"),
                group_id=request.form.get("group_id") or None,
                type=TMRequirementType(
                    request.form.get("type") or "functional"),
                priority=(request.form.get("priority") or "medium")[:16],
                owner=(request.form.get("owner") or "").strip()[:64],
                external_ref=(request.form.get("external_ref") or "")
                .strip()[:512],
                created_by=current_user.username)
            db.session.add(req)
            db.session.flush()
            db.session.add(TMRequirementVersion(
                requirement_id=req.id, version=1, title=title[:255],
                description=(request.form.get("description") or ""),
                author=current_user.username, change_note="created"))
            db.session.commit()
            record_audit(current_user.username, "tm.requirement.created",
                         req.identifier)
            flash(f"Requirement {req.identifier} created.", "info")
            return redirect(url_for("tm.req_detail", project_id=project.id,
                                    req_id=req.id))
    groups = TMRequirementGroup.query.filter_by(project_id=project.id).all()
    return render_template("tm/req_form.html", project=project, req=None,
                           version=None, groups=groups,
                           types=list(TMRequirementType),
                           statuses=list(TMRequirementStatus))


@tm_bp.route("/projects/<project_id>/requirements/<req_id>")
@login_required
def req_detail(project_id, req_id):
    project = _get_project_or_404(project_id)
    req = _get_req_or_404(project, req_id)
    version = req.version_row()
    linked = []
    for row in TMReqCaseLink.query.filter_by(requirement_id=req.id):
        case = db.session.get(TMTestCase, row.case_id)
        if case is not None:
            linked.append({"case": case, "version": case.version_row()})
    versions = TMRequirementVersion.query.filter_by(
        requirement_id=req.id).order_by(
        TMRequirementVersion.version.desc()).all()
    cases = TMTestCase.query.filter_by(project_id=project.id).all()
    linked_ids = {row.case_id for row in
                  TMReqCaseLink.query.filter_by(requirement_id=req.id)}
    suites = TMSuite.query.filter_by(project_id=project.id).all()
    return render_template(
        "tm/req_detail.html", project=project, req=req, version=version,
        linked=linked, versions=versions, editable=_editable(project),
        all_cases=[{"case": c, "version": c.version_row()} for c in cases],
        linked_ids=linked_ids, suites=suites)


@tm_bp.route("/projects/<project_id>/requirements/<req_id>/edit",
             methods=["GET", "POST"])
@login_required
def req_edit(project_id, req_id):
    """REQ-03 (VER analog): draft requirements edit in place; any other
    status creates a new immutable version with mandatory change note."""
    project = _get_project_or_404(project_id)
    req = _get_req_or_404(project, req_id)
    if not _editable(project):
        abort(403)
    version = req.version_row()
    if request.method == "POST":
        title = (request.form.get("title") or "").strip()
        if not title:
            flash("Title is required.", "error")
            return redirect(url_for("tm.req_edit", project_id=project.id,
                                    req_id=req.id))
        req.type = TMRequirementType(request.form.get("type") or
                                     req.type.value)
        try:
            req.status = TMRequirementStatus(
                request.form.get("status") or req.status.value)
        except ValueError:
            pass
        req.priority = (request.form.get("priority") or req.priority)[:16]
        req.owner = (request.form.get("owner") or "").strip()[:64]
        req.external_ref = (request.form.get("external_ref") or "") \
            .strip()[:512]
        note = (request.form.get("change_note") or "").strip()
        if req.status == TMRequirementStatus.DRAFT \
                or version.version == 1 and req.current_version == 1 \
                and req.status == TMRequirementStatus.DRAFT:
            version.title = title[:255]
            version.description = request.form.get("description") or ""
            db.session.commit()
            flash("Requirement updated in place (draft).", "info")
        else:
            if not note:
                db.session.rollback()
                flash("A change note is required once the requirement "
                      "leaves Draft.", "error")
                return redirect(url_for("tm.req_edit",
                                        project_id=project.id,
                                        req_id=req.id))
            req.current_version += 1
            db.session.add(TMRequirementVersion(
                requirement_id=req.id, version=req.current_version,
                title=title[:255],
                description=request.form.get("description") or "",
                author=current_user.username, change_note=note[:512]))
            db.session.commit()
            record_audit(current_user.username, "tm.requirement.versioned",
                         f"{req.identifier} v{req.current_version}")
            flash(f"New version v{req.current_version} created.", "info")
        return redirect(url_for("tm.req_detail", project_id=project.id,
                                req_id=req.id))
    groups = TMRequirementGroup.query.filter_by(project_id=project.id).all()
    return render_template("tm/req_form.html", project=project, req=req,
                           version=version, groups=groups,
                           types=list(TMRequirementType),
                           statuses=list(TMRequirementStatus))


# ---------- traceability (REQ-04) ----------


@tm_bp.route("/projects/<project_id>/requirements/<req_id>/links",
             methods=["POST"])
@login_required
def req_links(project_id, req_id):
    """Assign cases to the requirement — checkbox set plus optional
    whole-suite bulk assignment."""
    project = _get_project_or_404(project_id)
    req = _get_req_or_404(project, req_id)
    if not _editable(project):
        abort(403)
    valid = {c.id for c in
             TMTestCase.query.filter_by(project_id=project.id)}
    want = {cid for cid in request.form.getlist("case_ids") if cid in valid}
    # bulk: whole suite adds all nested cases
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
        db.session.add(TMReqCaseLink(requirement_id=req.id, case_id=cid))
    db.session.commit()
    record_audit(current_user.username, "tm.requirement.linked",
                 f"{req.identifier}: {len(want)} cases")
    flash("Linked cases updated.", "info")
    return redirect(url_for("tm.req_detail", project_id=project.id,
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
    project = _get_project_or_404(project_id)
    case = db.session.get(TMTestCase, case_id)
    if case is None or case.project_id != project.id:
        abort(404)
    if not _editable(project):
        abort(403)
    valid = {r.id for r in
             TMRequirement.query.filter_by(project_id=project.id)}
    want = {rid for rid in request.form.getlist("requirement_ids")
            if rid in valid}
    for row in TMReqCaseLink.query.filter_by(case_id=case.id).all():
        if row.requirement_id not in want:
            db.session.delete(row)
    have = {r.requirement_id for r in
            TMReqCaseLink.query.filter_by(case_id=case.id).all()}
    for rid in want - have:
        db.session.add(TMReqCaseLink(requirement_id=rid, case_id=case.id))
    db.session.commit()
    flash("Requirements updated.", "info")
    return redirect(url_for("tm.case_detail", project_id=project.id,
                            case_id=case.id))


# ---------- auto-generation (REQ-07) ----------


@tm_bp.route("/projects/<project_id>/requirements/generate",
             methods=["POST"])
@login_required
def req_generate(project_id):
    """REQ-07: one placeholder Draft case per selected requirement in a
    chosen suite, pre-linked."""
    project = _get_project_or_404(project_id)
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
        db.session.add(TMReqCaseLink(requirement_id=req.id,
                                     case_id=case.id))
        created += 1
    db.session.commit()
    record_audit(current_user.username, "tm.requirement.generated",
                 f"{project.code}: {created} placeholder cases")
    flash(f"{created} placeholder case{'s' if created != 1 else ''} "
          "generated and pre-linked.", "info")
    return redirect(url_for("tm.req_tree", project_id=project.id))


# ---------- coverage (REQ-05) ----------


def coverage_for_project(project, plan=None, build=None):
    """REQ-05: per-requirement coverage + latest result against the
    selected plan/build; project counts."""
    reqs = TMRequirement.query.filter_by(project_id=project.id).all()
    out = []
    counts = {"covered": 0, "uncovered": 0, "not_testable": 0}
    for req in reqs:
        links = TMReqCaseLink.query.filter_by(requirement_id=req.id).all()
        cases = [db.session.get(TMTestCase, row.case_id) for row in links]
        cases = [c for c in cases if c is not None]
        if req.status == TMRequirementStatus.NOT_TESTABLE:
            bucket = "not_testable"
        elif cases:
            bucket = "covered"
        else:
            bucket = "uncovered"
        counts[bucket] += 1
        results = {}
        if plan is not None and cases:
            for c in cases:
                eff = effective_execution(
                    plan.id, c.id, build.id if build else
                    (plan.builds[-1].id if plan.builds else None), None)
                results[c.id] = eff.status.value if eff else "not run"
        out.append({"req": req, "version": req.version_row(),
                    "cases": cases, "bucket": bucket, "results": results})
    return out, counts


@tm_bp.route("/projects/<project_id>/requirements/coverage")
@login_required
def coverage(project_id):
    project = _get_project_or_404(project_id)
    plan_id = request.args.get("plan") or None
    plan = db.session.get(TMPlan, plan_id) if plan_id else None
    if plan is not None and plan.project_id != project.id:
        abort(404)
    build_id = request.args.get("build") or None
    build = None
    if plan is not None:
        build = next((b for b in plan.builds if b.id == build_id), None) \
            or (plan.builds[-1] if plan.builds else None)
    rows, counts = coverage_for_project(project, plan, build)
    coverage_filter = (request.args.get("coverage") or "").strip()
    if coverage_filter:
        rows = [r for r in rows if r["bucket"] == coverage_filter]
    plans = TMPlan.query.filter_by(project_id=project.id).all()
    return render_template("tm/coverage.html", project=project, rows=rows,
                           counts=counts, plans=plans, plan=plan,
                           build=build, args=request.args)
