"""Keywords (spec §7.5) and TM search (spec §7.16 basics)."""

import json
from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .models import (TMCaseKeyword, TMCustomField, TMKeyword,
                     TMRequirement, TMRequirementKeyword, TMSearchFilter,
                     TMTestCase, TMProject, TMProjectStatus)
from .permissions import can, can_view_project, role_in_project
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


# ---------- search (SRC-01..04) ----------

SEARCH_CRITERIA_KEYS = (
    "q", "identifier", "version", "text", "status", "importance",
    "execution_type", "owner", "keyword", "keyword_mode", "requirement",
    "cf_field", "cf_value", "origin",
)
SEARCH_CRITERIA_LIMITS = {
    "q": 512, "identifier": 64, "version": 16, "text": 512,
    "status": 32, "importance": 32, "execution_type": 32,
    "owner": 64, "keyword": 512, "keyword_mode": 8,
    "requirement": 64, "cf_field": 64, "cf_value": 512,
    "origin": 255,
}


def _clean_search_criteria(values):
    """Whitelist and size-limit SRC-03 criteria from a query string, form
    or saved JSON payload. Criteria are AND-combined; keyword_mode only has
    meaning together with the keyword criterion."""
    out = {}
    for key in SEARCH_CRITERIA_KEYS:
        raw = values.get(key)
        if raw is None:
            continue
        raw = str(raw).strip()
        if raw:
            out[key] = raw[:SEARCH_CRITERIA_LIMITS[key]]
    mode = out.get("keyword_mode", "any")
    out["keyword_mode"] = mode if mode in ("any", "all") else "any"
    return out


def _search_criteria_active(criteria) -> bool:
    return any(value for key, value in criteria.items()
               if key != "keyword_mode")


def _case_search_fields(user):
    """Active case fields enabled in at least one project visible to the
    user. This keeps unrelated system field definitions out of the global
    selector while value matching still re-checks enablement per project."""
    from .models import TMCustomFieldProject
    projects = [project for project in TMProject.query.filter(
        TMProject.status != TMProjectStatus.ARCHIVED).all()
        if can_view_project(user, project)]
    project_ids = [project.id for project in projects]
    if not project_ids:
        return []
    enabled = {row.field_id for row in TMCustomFieldProject.query.filter(
        TMCustomFieldProject.project_id.in_(project_ids)).all()}
    return [field for field in TMCustomField.query.filter_by(
        retired=False).order_by(TMCustomField.position,
                                TMCustomField.label).all()
            if field.id in enabled
            and "case" in field.applies_to.split(",")]


def _visible_search_filters(user):
    rows = TMSearchFilter.query.order_by(
        TMSearchFilter.shared.desc(), TMSearchFilter.name).all()
    visible = []
    for row in rows:
        if row.user_id == user.id:
            visible.append(row)
            continue
        if row.shared and row.project_id:
            project = db.session.get(TMProject, row.project_id)
            if project is not None and can_view_project(user, project):
                visible.append(row)
    return visible


def _share_projects(user):
    """Projects in which the user may create shared search filters: actual
    membership is required (internal-visibility read-only non-members cannot
    add shared project configuration); admins are membership-exempt."""
    rows = TMProject.query.filter(
        TMProject.status != TMProjectStatus.ARCHIVED).order_by(
        TMProject.code).all()
    rows = [project for project in rows if not project.is_readonly]
    if getattr(user, "is_admin", False):
        return rows
    return [project for project in rows
            if role_in_project(user, project.id) is not None]


def _search_filter_or_404(user, filter_id):
    row = db.session.get(TMSearchFilter, filter_id)
    if row is not None and row.user_id == user.id:
        return row
    if row is not None and row.shared and row.project_id:
        project = db.session.get(TMProject, row.project_id)
        if project is not None and can_view_project(user, project):
            return row
    abort(404)


def _can_delete_search_filter(user, row) -> bool:
    if row.user_id == user.id:
        return True
    if not row.shared or not row.project_id:
        return False
    project = db.session.get(TMProject, row.project_id)
    return project is not None and can(user, project, "project.edit")


@tm_bp.route("/search/filters", methods=["POST"])
@login_required
def search_filters():
    """SRC-03: save, update and delete personal or project-shared advanced
    search filters. Filters store criteria only, never result rows."""
    action = request.form.get("action")
    if action == "delete_filter":
        row = db.session.get(TMSearchFilter, request.form.get("filter_id"))
        if row is None or not _can_delete_search_filter(current_user, row):
            abort(404)
        name = row.name
        db.session.delete(row)
        db.session.commit()
        record_audit(current_user.username, "tm.search_filter.deleted", name)
        flash(f"Search filter '{name}' deleted.", "info")
        return redirect(url_for("tm.search"))

    if action != "save_filter":
        abort(400)
    name = (request.form.get("name") or "").strip()[:128]
    criteria = _clean_search_criteria(request.form)
    if not name:
        flash("A name is required to save the search filter.", "error")
        return redirect(url_for("tm.search"))
    if not _search_criteria_active(criteria):
        flash("Enter at least one search criterion before saving a filter.",
              "error")
        return redirect(url_for("tm.search"))

    shared = request.form.get("scope") == "shared"
    project = None
    project_id = None
    if shared:
        project = _get_project_or_404(request.form.get("project_id"))
        if not getattr(current_user, "is_admin", False) and \
                role_in_project(current_user, project.id) is None:
            abort(403)
        if project.is_readonly:
            flash("Read-only projects cannot gain shared search filters.",
                  "error")
            return redirect(url_for("tm.search"))
        project_id = project.id

    existing = TMSearchFilter.query.filter_by(
        name=name, shared=shared, project_id=project_id)
    if not shared:
        existing = existing.filter_by(user_id=current_user.id)
    conflict = existing.filter(TMSearchFilter.user_id != current_user.id) \
        .first()
    if conflict is not None:
        flash("A shared search filter with this name already exists.",
              "error")
        return redirect(url_for("tm.search"))
    row = existing.filter_by(user_id=current_user.id).first()
    if row is None:
        row = TMSearchFilter(name=name, user_id=current_user.id,
                             created_by=current_user.username,
                             project_id=project_id, shared=shared)
        db.session.add(row)
    row.criteria_json = json.dumps(criteria, sort_keys=True)
    db.session.commit()
    scope = f"shared in {project.code}" if project is not None else "personal"
    record_audit(current_user.username, "tm.search_filter.saved",
                 f"{name} ({scope})")
    flash(f"Search filter '{name}' saved.", "info")
    return redirect(url_for("tm.search", filter_id=row.id))


def _content_haystack(version):
    if version is None:
        return ""
    steps_text = " ".join(
        (step.action + " " + (step.expected or "")).lower()
        for step in version.steps)
    return " ".join(filter(None, [
        version.title.lower(),
        (version.summary or "").lower(),
        (version.preconditions or "").lower(),
        (version.postconditions or "").lower(),
        steps_text,
    ]))


def _origin_haystack(case):
    copied_at = case.origin_copied_at
    copied_date = copied_at.date().isoformat() if copied_at else ""
    return " ".join(filter(None, [
        (case.origin_project_code or "").lower(),
        (case.origin_identifier or "").lower(),
        str(case.origin_version or ""),
        copied_date,
        (case.origin_copied_by or "").lower(),
    ]))


@tm_bp.route("/search")
@login_required
def search():
    """SRC-01/03/04: global case search with combinable advanced criteria.

    Results are still restricted to projects visible to the current user.
    Saved filters supply only criteria; every load re-evaluates permissions
    and current data rather than replaying stored results."""
    selected_filter = None
    if request.args.get("filter_id"):
        selected_filter = _search_filter_or_404(
            current_user, request.args.get("filter_id"))
        criteria = _clean_search_criteria(selected_filter.criteria())
    else:
        criteria = _clean_search_criteria(request.args)
    q = criteria.get("q", "")
    active = _search_criteria_active(criteria)
    results = []
    if active:
        projects = [p for p in TMProject.query.filter(
            TMProject.status != TMProjectStatus.ARCHIVED).all()
            if can_view_project(current_user, p)]
        visible = {p.id: p for p in projects}
        cases = []
        if visible:
            cases = TMTestCase.query.filter(
                TMTestCase.project_id.in_(visible.keys())).all()

        cf_match_ids = None
        if criteria.get("cf_value"):
            from .cf_routes import filter_cases_by_custom_field
            cf_match_ids = set()
            for project in projects:
                project_cases = [case for case in cases
                                 if case.project_id == project.id]
                for case in filter_cases_by_custom_field(
                        project_cases, project, criteria.get("cf_field", ""),
                        criteria.get("cf_value", "")):
                    cf_match_ids.add(case.id)

        kw_ids = None
        kw_missing = False
        if criteria.get("keyword"):
            wanted = {w.strip() for w in criteria["keyword"].lower()
                      .split(",") if w.strip()}
            known_names = {kw.name.lower(): kw.id for kw in
                           TMKeyword.query.all()}
            kw_ids = {known_names[name] for name in wanted
                      if name in known_names}
            kw_missing = bool(wanted - set(known_names))
        req_case_ids = None
        if criteria.get("requirement"):
            from .models import TMReqCaseLink
            req_needle = criteria["requirement"].lower()
            req_case_ids = set()
            for req in TMRequirement.query.all():
                if req_needle in req.identifier.lower():
                    for link in TMReqCaseLink.query.filter_by(
                            requirement_id=req.id).all():
                        req_case_ids.add(link.case_id)

        needle = q.lower()
        text_needle = criteria.get("text", "").lower()
        identifier_needle = criteria.get("identifier", "").lower()
        origin_needle = criteria.get("origin", "").lower()
        for case in cases:
            version = case.version_row()
            if criteria.get("status") \
                    and case.status.value != criteria["status"]:
                continue
            if criteria.get("importance") \
                    and case.importance.value != criteria["importance"]:
                continue
            if criteria.get("execution_type") \
                    and case.execution_type.value != criteria["execution_type"]:
                continue
            if criteria.get("owner") and criteria["owner"].lower() \
                    not in (case.owner or "").lower():
                continue
            if identifier_needle and identifier_needle \
                    not in case.identifier.lower():
                continue
            if criteria.get("version") and str(case.current_version) \
                    != criteria["version"]:
                continue
            if criteria.get("keyword"):
                if not kw_ids:
                    continue
                own = {row.keyword_id for row in
                       TMCaseKeyword.query.filter_by(case_id=case.id)}
                if criteria["keyword_mode"] == "all":
                    if kw_missing or not kw_ids <= own:
                        continue
                elif not (kw_ids & own):
                    continue
            if req_case_ids is not None and case.id not in req_case_ids:
                continue
            if cf_match_ids is not None and case.id not in cf_match_ids:
                continue
            content_hay = _content_haystack(version)
            if text_needle and text_needle not in content_hay:
                continue
            origin_hay = _origin_haystack(case)
            if origin_needle and origin_needle not in origin_hay:
                continue
            if needle:
                broad_hay = " ".join(filter(None, [
                    case.identifier.lower(), content_hay, origin_hay]))
                if needle not in broad_hay:
                    continue
            results.append({"case": case, "version": version,
                            "project": visible[case.project_id]})
            if len(results) >= 200:
                break
    saved_filters = _visible_search_filters(current_user)
    filter_projects = {row.id: db.session.get(TMProject, row.project_id)
                       for row in saved_filters if row.project_id}
    filter_delete_allowed = {
        row.id: _can_delete_search_filter(current_user, row)
        for row in saved_filters}
    return render_template(
        "tm/search.html", q=q, results=results, crit=criteria,
        active=active, case_fields=_case_search_fields(current_user),
        saved_filters=saved_filters, filter_projects=filter_projects,
        filter_delete_allowed=filter_delete_allowed,
        share_projects=_share_projects(current_user),
        selected_filter=selected_filter,
        search_filter_keys=SEARCH_CRITERIA_KEYS)
