"""Keywords (spec §7.5) and TM search (spec §7.16 basics)."""

import json
from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .keyword_svc import keywords_of_version, replace_version_keywords
from .models import (TMCaseKeyword, TMCaseRelationType, TMCaseVersionKeyword,
                     TMCustomField, TMKeyword, TMRequirement,
                     TMRequirementKeyword, TMSearchFilter, TMTestCase,
                     TMTestCaseRelation, TMProject, TMProjectStatus)
from .permissions import can, can_view_project, role_in_project
from .routes import _get_project_or_404

TM_SEARCH_ENDPOINT = "tm.search"


def _usage(keyword_id) -> int:
    return (TMCaseVersionKeyword.query.filter_by(keyword_id=keyword_id).count()
            + TMRequirementKeyword.query.filter_by(keyword_id=keyword_id).count())


def _create_keyword(project):
    name = (request.form.get("name") or "").strip()
    if not name:
        flash("Keyword name is required.", "error")
        return
    if TMKeyword.query.filter_by(project_id=project.id, name=name).first():
        flash("A keyword with this name already exists.", "error")
        return
    db.session.add(TMKeyword(
        project_id=project.id, name=name[:128],
        description=(request.form.get("description") or "").strip()[:512]))
    db.session.commit()
    record_audit(current_user.username, "tm.keyword.created",
                 f"{project.code}: {name}")
    flash(f"Keyword {name} created.", "info")


def _rename_keyword(project):
    keyword = db.session.get(TMKeyword, request.form.get("keyword_id"))
    name = (request.form.get("name") or "").strip()
    if keyword is None or keyword.project_id != project.id:
        abort(404)
    if not name:
        flash("Keyword name is required.", "error")
        return
    duplicate = TMKeyword.query.filter(
        TMKeyword.project_id == project.id,
        TMKeyword.name == name, TMKeyword.id != keyword.id).first()
    if duplicate:
        flash("A keyword with this name already exists — use merge instead.",
              "error")
        return
    old_name = keyword.name
    keyword.name = name[:128]
    keyword.description = (request.form.get("description") or "").strip()[:512]
    db.session.commit()
    record_audit(current_user.username, "tm.keyword.renamed",
                 f"{project.code}: {old_name} -> {name}")
    flash("Keyword renamed — all uses follow automatically.", "info")


def _merge_case_keyword_links(source, target):
    moved = 0
    for row in TMCaseVersionKeyword.query.filter_by(keyword_id=source.id).all():
        if not TMCaseVersionKeyword.query.filter_by(
                keyword_id=target.id, version_id=row.version_id).first():
            db.session.add(TMCaseVersionKeyword(
                keyword_id=target.id, version_id=row.version_id))
            moved += 1
        db.session.delete(row)
    for row in TMCaseKeyword.query.filter_by(keyword_id=source.id).all():
        db.session.delete(row)
    return moved


def _merge_requirement_keyword_links(source, target):
    moved = 0
    for row in TMRequirementKeyword.query.filter_by(keyword_id=source.id).all():
        if not TMRequirementKeyword.query.filter_by(
                keyword_id=target.id,
                requirement_id=row.requirement_id).first():
            db.session.add(TMRequirementKeyword(
                keyword_id=target.id, requirement_id=row.requirement_id))
            moved += 1
        db.session.delete(row)
    return moved


def _merge_keywords(project):
    source = db.session.get(TMKeyword, request.form.get("keyword_id"))
    target = db.session.get(TMKeyword, request.form.get("merge_into"))
    invalid = (source is None or target is None
               or source.project_id != project.id
               or target.project_id != project.id or source.id == target.id)
    if invalid:
        flash("Choose two different keywords to merge.", "error")
        return
    moved = (_merge_case_keyword_links(source, target)
             + _merge_requirement_keyword_links(source, target))
    db.session.delete(source)
    db.session.commit()
    record_audit(current_user.username, "tm.keyword.merged",
                 f"{project.code}: {source.name} into {target.name} "
                 f"({moved} assignments moved)")
    flash(f"Merged into {target.name}.", "info")


def _delete_keyword(project):
    keyword = db.session.get(TMKeyword, request.form.get("keyword_id"))
    if keyword is None or keyword.project_id != project.id:
        abort(404)
    uses = _usage(keyword.id)
    if uses and request.form.get("confirm_uses") != "1":
        flash(f"Keyword is used on {uses} objects — confirm removal "
              "from all of them.", "error")
        return
    for row in TMCaseVersionKeyword.query.filter_by(keyword_id=keyword.id).all():
        db.session.delete(row)
    for row in TMCaseKeyword.query.filter_by(keyword_id=keyword.id).all():
        db.session.delete(row)
    for row in TMRequirementKeyword.query.filter_by(keyword_id=keyword.id).all():
        db.session.delete(row)
    db.session.delete(keyword)
    db.session.commit()
    record_audit(current_user.username, "tm.keyword.deleted",
                 f"{project.code}: {keyword.name} ({uses} uses)")
    flash("Keyword deleted.", "info")


def _keyword_post(project):
    action = request.form.get("action")
    if action == "create":
        _create_keyword(project)
    elif action == "rename":
        _rename_keyword(project)
    elif action == "merge":
        _merge_keywords(project)
    elif action == "delete":
        _delete_keyword(project)


@tm_bp.route("/projects/<project_id>/keywords", methods=["GET", "POST"])
@login_required
def keywords(project_id):
    """KW-01/03: per-project keyword management — create, rename (all
    uses follow automatically since rows reference the keyword), merge,
    delete with the usage count shown."""
    project = _get_project_or_404(project_id)
    editable = (can(current_user, project, "keywords.manage")
                and not project.is_readonly)
    if request.method == "POST":
        if not editable:
            abort(403)
        _keyword_post(project)
        return redirect(url_for("tm.keywords", project_id=project.id))
    rows = [{"kw": keyword, "uses": _usage(keyword.id)} for keyword in
            TMKeyword.query.filter_by(project_id=project.id)
            .order_by(TMKeyword.name).all()]
    return render_template("tm/keywords.html", project=project, rows=rows,
                           editable=editable,
                           all_keywords=[row["kw"] for row in rows])


def _posted_keyword_version(case):
    try:
        number = int(request.form.get("version_number")
                 or case.current_version)
    except (TypeError, ValueError):
        abort(400)
    version = case.version_row(number)
    if version is None:
        abort(404)
    return version


def _keyword_audit_detail(case, version, added, removed, remaining) -> str:
    added_text = ",".join(keyword.name for keyword in added) or "-"
    removed_text = ",".join(keyword.name for keyword in removed) or "-"
    return (f"{case.identifier} v{version.version}: "
            f"+{added_text} -{removed_text} "
            f"({len(remaining)} keywords)")


@tm_bp.route("/projects/<project_id>/cases/<case_id>/keywords",
             methods=["POST"])
@login_required
def case_keywords(project_id, case_id):
    """KW-02/KWV-01/05: assign keywords to one case version.

    Keyword metadata remains editable even when the version's content is
    locked; the fixed spec-edit capability and project read-only rules still
    apply. The selected version is explicit so historical pinned versions
    can be corrected without creating a new content version.
    """
    project = _get_project_or_404(project_id)
    case = db.session.get(TMTestCase, case_id)
    if case is None or case.project_id != project.id:
        abort(404)
    if not can(current_user, project, "spec.edit") or project.is_readonly:
        abort(403)
    version = _posted_keyword_version(case)
    added, removed, remaining = replace_version_keywords(
        project, version, request.form.getlist("keyword_ids"))
    db.session.commit()
    record_audit(current_user.username, "tm.case.keywords_updated",
                 _keyword_audit_detail(case, version, added, removed,
                                       remaining))
    flash(f"Keywords updated for version {version.version}.", "info")
    return redirect(url_for("tm.case_detail", project_id=project.id,
                            case_id=case.id,
                            keyword_version=version.version))


def keywords_of(version) -> list:
    return keywords_of_version(version)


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
    record_audit(current_user.username, "tm.requirement.keywords_updated",
                 f"{req.identifier}: {len(want)} keywords")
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
    "cf_field", "cf_value", "origin", "relation_type",
)
SEARCH_CRITERIA_LIMITS = {
    "q": 512, "identifier": 64, "version": 16, "text": 512,
    "status": 32, "importance": 32, "execution_type": 32,
    "owner": 64, "keyword": 512, "keyword_mode": 8,
    "requirement": 64, "cf_field": 64, "cf_value": 512,
    "origin": 255, "relation_type": 32,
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
        return _delete_search_filter()
    if action != "save_filter":
        abort(400)
    name = (request.form.get("name") or "").strip()[:128]
    criteria = _clean_search_criteria(request.form)
    validation_response = _validate_search_filter_form(name, criteria)
    if validation_response is not None:
        return validation_response
    shared, project, project_id, scope_response = _search_filter_scope()
    if scope_response is not None:
        return scope_response
    row, conflict_response = _upsert_search_filter(
        name, criteria, shared, project_id)
    if conflict_response is not None:
        return conflict_response
    db.session.commit()
    scope = f"shared in {project.code}" if project is not None else "personal"
    record_audit(current_user.username, "tm.search_filter.saved",
                 f"{name} ({scope})")
    flash(f"Search filter '{name}' saved.", "info")
    return redirect(url_for(TM_SEARCH_ENDPOINT, filter_id=row.id))


def _delete_search_filter():
    row = db.session.get(TMSearchFilter, request.form.get("filter_id"))
    if row is None or not _can_delete_search_filter(current_user, row):
        abort(404)
    name = row.name
    db.session.delete(row)
    db.session.commit()
    record_audit(current_user.username, "tm.search_filter.deleted", name)
    flash(f"Search filter '{name}' deleted.", "info")
    return redirect(url_for(TM_SEARCH_ENDPOINT))


def _validate_search_filter_form(name, criteria):
    if not name:
        flash("A name is required to save the search filter.", "error")
        return redirect(url_for(TM_SEARCH_ENDPOINT))
    if not _search_criteria_active(criteria):
        flash("Enter at least one search criterion before saving a filter.",
              "error")
        return redirect(url_for(TM_SEARCH_ENDPOINT))
    return None


def _search_filter_scope():
    shared = request.form.get("scope") == "shared"
    if not shared:
        return False, None, None, None
    project = _get_project_or_404(request.form.get("project_id"))
    if not getattr(current_user, "is_admin", False) and \
            role_in_project(current_user, project.id) is None:
        abort(403)
    if project.is_readonly:
        flash("Read-only projects cannot gain shared search filters.",
              "error")
        return True, project, None, redirect(url_for(TM_SEARCH_ENDPOINT))
    return True, project, project.id, None


def _upsert_search_filter(name, criteria, shared, project_id):
    existing = TMSearchFilter.query.filter_by(
        name=name, shared=shared, project_id=project_id)
    if not shared:
        existing = existing.filter_by(user_id=current_user.id)
    conflict = existing.filter(TMSearchFilter.user_id != current_user.id) \
        .first()
    if conflict is not None:
        flash("A shared search filter with this name already exists.",
              "error")
        return None, redirect(url_for(TM_SEARCH_ENDPOINT))
    row = existing.filter_by(user_id=current_user.id).first()
    if row is None:
        row = TMSearchFilter(name=name, user_id=current_user.id,
                             created_by=current_user.username,
                             project_id=project_id, shared=shared)
        db.session.add(row)
    row.criteria_json = json.dumps(criteria, sort_keys=True)
    return row, None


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


def _visible_search_scope(user):
    """Return visible projects, their id map, and their candidate cases."""
    projects = [project for project in TMProject.query.filter(
        TMProject.status != TMProjectStatus.ARCHIVED).all()
        if can_view_project(user, project)]
    visible = {project.id: project for project in projects}
    cases = []
    if visible:
        cases = TMTestCase.query.filter(
            TMTestCase.project_id.in_(visible.keys())).all()
    return projects, visible, cases


def _custom_field_match_ids(projects, cases, criteria):
    if not criteria.get("cf_value"):
        return None
    from .cf_routes import filter_cases_by_custom_field
    matches = set()
    for project in projects:
        project_cases = [case for case in cases
                         if case.project_id == project.id]
        for case in filter_cases_by_custom_field(
                project_cases, project, criteria.get("cf_field", ""),
                criteria.get("cf_value", "")):
            matches.add(case.id)
    return matches


def _keyword_match_state(criteria):
    if not criteria.get("keyword"):
        return None, False
    wanted = {word.strip() for word in criteria["keyword"].lower().split(",")
              if word.strip()}
    known_names = {keyword.name.lower() for keyword in TMKeyword.query.all()}
    return wanted, bool(wanted - set(known_names))


def _requirement_case_ids(criteria):
    if not criteria.get("requirement"):
        return None
    from .models import TMReqCaseLink
    needle = criteria["requirement"].lower()
    case_ids = set()
    for requirement in TMRequirement.query.all():
        if needle in requirement.identifier.lower():
            for link in TMReqCaseLink.query.filter_by(
                    requirement_id=requirement.id).all():
                case_ids.add(link.case_id)
    return case_ids


def _relation_case_ids(criteria):
    """Case ids having any endpoint in a relation of the requested type."""
    if not criteria.get("relation_type"):
        return None
    try:
        relation_type = TMCaseRelationType(criteria["relation_type"])
    except ValueError:
        return set()
    rows = TMTestCaseRelation.query.filter_by(
        relation_type=relation_type).all()
    matches = set()
    for row in rows:
        matches.add(row.case_id)
        matches.add(row.related_case_id)
    return matches


def _case_matches_scalar_criteria(case, criteria, identifier_needle):
    if (criteria.get("status")
            and case.status.value != criteria["status"]):
        return False
    if (criteria.get("importance")
            and case.importance.value != criteria["importance"]):
        return False
    if (criteria.get("execution_type")
            and case.execution_type.value != criteria["execution_type"]):
        return False
    if (criteria.get("owner") and criteria["owner"].lower()
            not in (case.owner or "").lower()):
        return False
    if identifier_needle and identifier_needle not in case.identifier.lower():
        return False
    if criteria.get("version") and str(case.current_version) != criteria["version"]:
        return False
    return True


def _case_matches_keywords(version, criteria, keyword_names, keyword_missing):
    if not criteria.get("keyword"):
        return True
    if not keyword_names or version is None:
        return False
    own = {keyword.name.lower() for keyword in keywords_of_version(version)}
    if criteria["keyword_mode"] == "all":
        return not keyword_missing and keyword_names <= own
    return bool(keyword_names & own)


def _case_matches_text(case, version, _criteria, needle, text_needle, origin_needle):
    content_haystack = _content_haystack(version)
    if text_needle and text_needle not in content_haystack:
        return False
    origin_haystack = _origin_haystack(case)
    if origin_needle and origin_needle not in origin_haystack:
        return False
    if needle:
        broad_haystack = " ".join(filter(None, [
            case.identifier.lower(), content_haystack, origin_haystack]))
        if needle not in broad_haystack:
            return False
    return True


def _case_matches_search(case, version, criteria, match_state):
    if not _case_matches_scalar_criteria(
            case, criteria, match_state["identifier_needle"]):
        return False
    if not _case_matches_keywords(
            version, criteria, match_state["keyword_names"],
            match_state["keyword_missing"]):
        return False
    if (match_state["requirement_case_ids"] is not None
            and case.id not in match_state["requirement_case_ids"]):
        return False
    if (match_state["cf_match_ids"] is not None
            and case.id not in match_state["cf_match_ids"]):
        return False
    if (match_state["relation_case_ids"] is not None
            and case.id not in match_state["relation_case_ids"]):
        return False
    return _case_matches_text(
        case, version, criteria, match_state["needle"],
        match_state["text_needle"], match_state["origin_needle"])


def _search_results(projects, visible, cases, criteria, query):
    match_state = {
        "cf_match_ids": _custom_field_match_ids(projects, cases, criteria),
        "requirement_case_ids": _requirement_case_ids(criteria),
        "relation_case_ids": _relation_case_ids(criteria),
        "needle": query.lower(),
        "text_needle": criteria.get("text", "").lower(),
        "identifier_needle": criteria.get("identifier", "").lower(),
        "origin_needle": criteria.get("origin", "").lower(),
    }
    (match_state["keyword_names"], match_state["keyword_missing"]) = (
        _keyword_match_state(criteria))
    results = []
    for case in cases:
        version = case.version_row()
        if _case_matches_search(case, version, criteria, match_state):
            results.append({"case": case, "version": version,
                            "project": visible[case.project_id]})
        if len(results) >= 200:
            break
    return results


def _search_criteria_from_request():
    if not request.args.get("filter_id"):
        return None, _clean_search_criteria(request.args)
    selected_filter = _search_filter_or_404(
        current_user, request.args.get("filter_id"))
    return selected_filter, _clean_search_criteria(selected_filter.criteria())


@tm_bp.route("/search")
@login_required
def search():
    """SRC-01/03/04: global case search with combinable advanced criteria.

    Results are still restricted to projects visible to the current user.
    Saved filters supply only criteria; every load re-evaluates permissions
    and current data rather than replaying stored results."""
    selected_filter, criteria = _search_criteria_from_request()
    query = criteria.get("q", "")
    active = _search_criteria_active(criteria)
    results = []
    if active:
        projects, visible, cases = _visible_search_scope(current_user)
        results = _search_results(projects, visible, cases, criteria, query)
    saved_filters = _visible_search_filters(current_user)
    filter_projects = {row.id: db.session.get(TMProject, row.project_id)
                       for row in saved_filters if row.project_id}
    filter_delete_allowed = {
        row.id: _can_delete_search_filter(current_user, row)
        for row in saved_filters}
    return render_template(
        "tm/search.html", q=query, results=results, crit=criteria,
        active=active, case_fields=_case_search_fields(current_user),
        saved_filters=saved_filters, filter_projects=filter_projects,
        filter_delete_allowed=filter_delete_allowed,
        share_projects=_share_projects(current_user),
        selected_filter=selected_filter,
        search_filter_keys=SEARCH_CRITERIA_KEYS)
