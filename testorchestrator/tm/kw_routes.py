"""Keywords (spec §7.5) and TM search (spec §7.16 basics)."""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .models import (TMCaseKeyword, TMKeyword, TMRequirement,
                     TMRequirementKeyword, TMTestCase, TMProject,
                     TMProjectStatus)
from .permissions import can, can_view_project
from .routes import _get_project_or_404


def _usage(keyword_id) -> int:
    return (TMCaseKeyword.query.filter_by(keyword_id=keyword_id).count()
            + TMRequirementKeyword.query.filter_by(keyword_id=keyword_id).count())


@tm_bp.route("/projects/<project_id>/keywords", methods=["GET", "POST"])
@login_required
def keywords(project_id):
    """KW-01/03: per-project keyword management — create, rename (all
    uses follow automatically since rows reference the keyword), merge,
    delete with the usage count shown."""
    project = _get_project_or_404(project_id)
    editable = can(current_user, project, "keywords.manage") \
        and not project.is_readonly
    if request.method == "POST":
        if not editable:
            abort(403)
        action = request.form.get("action")
        if action == "create":
            name = (request.form.get("name") or "").strip()
            if not name:
                flash("Keyword name is required.", "error")
            elif TMKeyword.query.filter_by(project_id=project.id,
                                           name=name).first():
                flash("A keyword with this name already exists.", "error")
            else:
                db.session.add(TMKeyword(
                    project_id=project.id, name=name[:128],
                    description=(request.form.get("description") or "")
                    .strip()[:512]))
                db.session.commit()
                record_audit(current_user.username, "tm.keyword.created",
                             f"{project.code}: {name}")
                flash(f"Keyword {name} created.", "info")
        elif action == "rename":
            kw = db.session.get(TMKeyword, request.form.get("keyword_id"))
            name = (request.form.get("name") or "").strip()
            if kw is None or kw.project_id != project.id:
                abort(404)
            if not name:
                flash("Keyword name is required.", "error")
            elif TMKeyword.query.filter(
                    TMKeyword.project_id == project.id,
                    TMKeyword.name == name, TMKeyword.id != kw.id).first():
                flash("A keyword with this name already exists — use "
                      "merge instead.", "error")
            else:
                old = kw.name
                kw.name = name[:128]
                kw.description = (
                    request.form.get("description") or "").strip()[:512]
                db.session.commit()
                record_audit(current_user.username, "tm.keyword.renamed",
                             f"{project.code}: {old} -> {name}")
                flash("Keyword renamed — all uses follow automatically.",
                      "info")
        elif action == "merge":
            src = db.session.get(TMKeyword, request.form.get("keyword_id"))
            dst = db.session.get(TMKeyword, request.form.get("merge_into"))
            if src is None or dst is None or src.project_id != project.id \
                    or dst.project_id != project.id or src.id == dst.id:
                flash("Choose two different keywords to merge.", "error")
            else:
                moved = 0
                for row in TMCaseKeyword.query.filter_by(
                        keyword_id=src.id).all():
                    if not TMCaseKeyword.query.filter_by(
                            keyword_id=dst.id, case_id=row.case_id).first():
                        db.session.add(TMCaseKeyword(
                            keyword_id=dst.id, case_id=row.case_id))
                        moved += 1
                    db.session.delete(row)
                for row in TMRequirementKeyword.query.filter_by(
                        keyword_id=src.id).all():
                    if not TMRequirementKeyword.query.filter_by(
                            keyword_id=dst.id,
                            requirement_id=row.requirement_id).first():
                        db.session.add(TMRequirementKeyword(
                            keyword_id=dst.id,
                            requirement_id=row.requirement_id))
                        moved += 1
                    db.session.delete(row)
                db.session.delete(src)
                db.session.commit()
                record_audit(current_user.username, "tm.keyword.merged",
                             f"{project.code}: {src.name} into {dst.name} "
                             f"({moved} assignments moved)")
                flash(f"Merged into {dst.name}.", "info")
        elif action == "delete":
            kw = db.session.get(TMKeyword, request.form.get("keyword_id"))
            if kw is None or kw.project_id != project.id:
                abort(404)
            uses = _usage(kw.id)
            if uses and request.form.get("confirm_uses") != "1":
                flash(f"Keyword is used on {uses} objects — confirm removal "
                      "from all of them.", "error")
            else:
                for row in TMCaseKeyword.query.filter_by(
                        keyword_id=kw.id).all():
                    db.session.delete(row)
                for row in TMRequirementKeyword.query.filter_by(
                        keyword_id=kw.id).all():
                    db.session.delete(row)
                db.session.delete(kw)
                db.session.commit()
                record_audit(current_user.username, "tm.keyword.deleted",
                             f"{project.code}: {kw.name} ({uses} uses)")
                flash("Keyword deleted.", "info")
        return redirect(url_for("tm.keywords", project_id=project.id))
    rows = [{"kw": k, "uses": _usage(k.id)} for k in
            TMKeyword.query.filter_by(project_id=project.id)
            .order_by(TMKeyword.name).all()]
    return render_template("tm/keywords.html", project=project, rows=rows,
                           editable=editable,
                           all_keywords=[r["kw"] for r in rows])


@tm_bp.route("/projects/<project_id>/cases/<case_id>/keywords",
             methods=["POST"])
@login_required
def case_keywords(project_id, case_id):
    """KW-02: assign keywords to a case as a checked set."""
    project = _get_project_or_404(project_id)
    case = db.session.get(TMTestCase, case_id)
    if case is None or case.project_id != project.id:
        abort(404)
    if not can(current_user, project, "spec.edit") or project.is_readonly:
        abort(403)
    valid = {k.id for k in TMKeyword.query.filter_by(project_id=project.id)}
    want = {kid for kid in request.form.getlist("keyword_ids")
            if kid in valid}
    for row in TMCaseKeyword.query.filter_by(case_id=case.id).all():
        if row.keyword_id not in want:
            db.session.delete(row)
    have = {r.keyword_id for r in
            TMCaseKeyword.query.filter_by(case_id=case.id).all()}
    for kid in want - have:
        db.session.add(TMCaseKeyword(keyword_id=kid, case_id=case.id))
    db.session.commit()
    flash("Keywords updated.", "info")
    return redirect(url_for("tm.case_detail", project_id=project.id,
                            case_id=case.id))


def keywords_of(case_id) -> list:
    rows = TMCaseKeyword.query.filter_by(case_id=case_id).all()
    return [db.session.get(TMKeyword, r.keyword_id) for r in rows]


@tm_bp.route("/projects/<project_id>/requirements/<req_id>/keywords",
             methods=["POST"])
@login_required
def requirement_keywords(project_id, req_id):
    """KW-02: assign keywords to a requirement as a checked set."""
    project = _get_project_or_404(project_id)
    req = db.session.get(TMRequirement, req_id)
    if req is None or req.project_id != project.id:
        abort(404)
    if not can(current_user, project, "requirements.manage") or project.is_readonly:
        abort(403)
    valid = {k.id for k in TMKeyword.query.filter_by(project_id=project.id)}
    want = {kid for kid in request.form.getlist("keyword_ids")
            if kid in valid}
    for row in TMRequirementKeyword.query.filter_by(requirement_id=req.id).all():
        if row.keyword_id not in want:
            db.session.delete(row)
    have = {r.keyword_id for r in
            TMRequirementKeyword.query.filter_by(requirement_id=req.id).all()}
    for kid in want - have:
        db.session.add(TMRequirementKeyword(keyword_id=kid, requirement_id=req.id))
    db.session.commit()
    flash("Keywords updated.", "info")
    return redirect(url_for("tm.req_detail", project_id=project.id,
                            req_id=req.id))


def keywords_of_requirement(req_id) -> list:
    rows = TMRequirementKeyword.query.filter_by(requirement_id=req_id).all()
    return [db.session.get(TMKeyword, r.keyword_id) for r in rows]


# ---------- search (SRC-01/02 basics) ----------


@tm_bp.route("/search")
@login_required
def search():
    """SRC-01: global TM search — identifiers exact/substring, titles
    case-insensitive substring, across projects the user may see
    (SRC-04). Scoped search inside a tree is the specification filter."""
    q = (request.args.get("q") or "").strip()
    # SRC-03 (delta): combinable criteria. Each non-empty criterion must
    # match (logical AND); keyword matching supports any/all.
    crit = {
        "status": (request.args.get("status") or "").strip(),
        "importance": (request.args.get("importance") or "").strip(),
        "execution_type": (request.args.get("execution_type") or "").strip(),
        "owner": (request.args.get("owner") or "").strip().lower(),
        "keyword": (request.args.get("keyword") or "").strip().lower(),
        "keyword_mode": (request.args.get("keyword_mode") or "any"),
        "requirement": (request.args.get("requirement") or "").strip().lower(),
    }
    active = bool(q) or any(v for k, v in crit.items() if k != "keyword_mode")
    results = []
    if active:
        needle = q.lower()
        projects = [p for p in TMProject.query.filter(
            TMProject.status != TMProjectStatus.ARCHIVED).all()
            if can_view_project(current_user, p)]
        visible = {p.id: p for p in projects}
        kw_ids = None
        if crit["keyword"]:
            wanted = [w.strip() for w in crit["keyword"].split(",") if w.strip()]
            kw_ids = {}
            for kw in TMKeyword.query.all():
                if kw.name.lower() in wanted:
                    kw_ids[kw.id] = kw.name.lower()
        req_case_ids = None
        if crit["requirement"]:
            from .models import TMReqCaseLink, TMRequirement
            req_case_ids = set()
            for req in TMRequirement.query.all():
                if crit["requirement"] in req.identifier.lower():
                    for link in TMReqCaseLink.query.filter_by(
                            requirement_id=req.id).all():
                        req_case_ids.add(link.case_id)
        for case in TMTestCase.query.filter(
                TMTestCase.project_id.in_(visible.keys())).all():
            v = case.version_row()
            if crit["status"] and case.status.value != crit["status"]:
                continue
            if crit["importance"] and case.importance.value != crit["importance"]:
                continue
            if crit["execution_type"] \
                    and case.execution_type.value != crit["execution_type"]:
                continue
            if crit["owner"] and crit["owner"] not in (case.owner or "").lower():
                continue
            if crit["keyword"]:
                if kw_ids is not None:
                    own = {r.keyword_id for r in
                           TMCaseKeyword.query.filter_by(case_id=case.id)}
                    wanted_ids = set(kw_ids.keys())
                    if crit["keyword_mode"] == "all":
                        if not wanted_ids <= own:
                            continue
                    elif not (wanted_ids & own):
                        continue
            if req_case_ids is not None and case.id not in req_case_ids:
                continue
            if needle:
                steps_text = " ".join(
                    (s.action + " " + (s.expected or "")).lower()
                    for s in (v.steps if v else []))
                hay_id = case.identifier.lower()
                hay_title = v.title.lower() if v else ""
                hay_text = " ".join(filter(None, [
                    v.summary.lower() if v else "",
                    v.preconditions.lower() if v else "",
                    v.postconditions.lower() if v else "",
                    steps_text,
                    (case.origin_identifier or "").lower(),
                    (case.origin_project_code or "").lower()]))
                hay_origin = " ".join(filter(None, [
                    (case.origin_project_code or "").lower(),
                    (case.origin_identifier or "").lower(),
                    (case.origin_copied_by or "").lower()]))
                if not (needle in hay_id or needle in hay_title
                        or needle in hay_text or needle in hay_origin):
                    continue
            results.append({"case": case, "version": v,
                            "project": visible[case.project_id]})
            if len(results) >= 200:
                break
    return render_template("tm/search.html", q=q, results=results,
                           crit=crit)
