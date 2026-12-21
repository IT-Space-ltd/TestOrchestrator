"""Manual publish and intake-log routes for automated results (LNK-40..49)."""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..execution import Execution, TestResult
from ..extensions import db
from ..logs import emit
from . import tm_bp
from .intake_models import TMResultIntakeItem, TMResultIntakeRun
from .intake_svc import (IntakeError, preview_execution, project_to_execution,
                         validate_projection_target)
from .link_svc import (LinkError, active_project_link_for_tm,
                       create_object_link, link_area_enabled,
                       user_can_access_to_project)
from .models import (TMBuild, TMBuildState, TMExecutionType, TMImportance,
                     TMMainStatus, TMPlan, TMPlanEntry, TMProject, TMTestCase,
                     TMTestCaseVersion, TMSuite)
from .permissions import can
from .signatures import object_has_signature
from .routes import _get_project_or_404

TM_INTAKE_RUN_DETAIL_ENDPOINT = "tm.intake_run_detail"


def _project_and_link(project_id):
    project = _get_project_or_404(project_id)
    if not link_area_enabled(project):
        abort(404)
    link = active_project_link_for_tm(project.id)
    if link is None:
        abort(404)
    return project, link


def _publish_allowed(project, link) -> bool:
    return can(current_user, project, "links.manage") \
        and not project.is_readonly \
        and user_can_access_to_project(current_user, link.to_project_id)


def _execution_or_404(link, execution_id: str):
    execution = db.session.get(Execution, execution_id or "")
    if execution is None or execution.project_id != link.to_project_id:
        abort(404)
    return execution


def _target_choices(project):
    rows = []
    plans = TMPlan.query.filter_by(project_id=project.id).order_by(
        TMPlan.identifier).all()
    for plan in plans:
        for build in TMBuild.query.filter_by(
                plan_id=plan.id, state=TMBuildState.OPEN,
                active=True).order_by(TMBuild.created_at.desc()).all():
            rows.append({"value": f"{plan.id}:{build.id}", "plan": plan,
                         "build": build,
                         "label": f"{plan.identifier} / {build.name}"})
    return rows


def _parse_target(project, raw: str):
    plan_id, sep, build_id = (raw or "").partition(":")
    if not sep:
        raise IntakeError("Choose an Arktos Drumlin plan and build.")
    plan = db.session.get(TMPlan, plan_id)
    build = db.session.get(TMBuild, build_id)
    if plan is None or build is None or plan.project_id != project.id:
        raise IntakeError("Choose an Arktos Drumlin plan and build from this project.")
    return plan, build


def _finish_manual_publish(project, link, execution, plan, build, run):
    from ..audit_foundation import write_audit_record
    detail = (f"{project.code}: TO execution {execution.id[:8]} -> "
              f"{plan.identifier}/{build.name}; "
              f"projected={run.projected_count} updated={run.updated_count} "
              f"unmapped={run.unmapped_count} errors={run.error_count}")
    write_audit_record(
        current_user.username, "tm.intake.published", detail,
        actor_user=current_user, event_code="result.imported",
        object_type="result_intake_run", object_id=run.id,
        project_id=project.id,
        changes={"projected_count": {"old": 0, "new": run.projected_count},
                 "updated_count": {"old": 0, "new": run.updated_count},
                 "unmapped_count": {"old": 0, "new": run.unmapped_count},
                 "error_count": {"old": 0, "new": run.error_count}})
    db.session.commit()
    from .intake_svc import notify_created_intake_results
    notify_created_intake_results(run, actor_username=current_user.username)
    emit("tm-links",
         f"Result intake for {project.code}: {run.projected_count} projected, "
         f"{run.updated_count} updated, {run.skipped_count} skipped, "
         f"{run.unmapped_count} unmapped, {run.error_count} errors",
         severity="warning" if run.error_count else "info",
         project_id=link.to_project_id, execution_id=execution.id)


@tm_bp.route("/projects/<project_id>/links/intake")
@login_required
def intake_log(project_id):
    """Manual publish picker/preview plus the durable intake log (LNK-41/49)."""
    project, link = _project_and_link(project_id)
    if not user_can_access_to_project(current_user, link.to_project_id):
        # Counterpart permission mismatches are placeholders, never object
        # disclosure or errors (SYN-06).
        return render_template("tm/intake.html", project=project, link=link,
                               to_access=False, executions=[], targets=[],
                               selected_execution=None, selected_target="",
                               preview_rows=None, runs=[], can_publish=False)
    executions = Execution.query.filter(
        Execution.project_id == link.to_project_id,
        Execution.finished_at.isnot(None)).order_by(
        Execution.finished_at.desc()).limit(100).all()
    targets = _target_choices(project)
    selected_execution_id = request.args.get("execution_id") or ""
    selected_target = request.args.get("target") or ""
    selected_execution = None
    preview_rows = None
    target_error = ""
    if selected_execution_id:
        selected_execution = _execution_or_404(link, selected_execution_id)
        if selected_target:
            try:
                plan, build = _parse_target(project, selected_target)
                validate_projection_target(link, selected_execution, plan, build)
                preview_rows = preview_execution(link, selected_execution)
            except IntakeError as exc:
                target_error = str(exc)
    runs = TMResultIntakeRun.query.filter_by(project_link_id=link.id).order_by(
        TMResultIntakeRun.created_at.desc()).limit(50).all()
    return render_template(
        "tm/intake.html", project=project, link=link, to_access=True,
        executions=executions, targets=targets,
        selected_execution=selected_execution,
        selected_target=selected_target, preview_rows=preview_rows,
        target_error=target_error, runs=runs,
        can_publish=_publish_allowed(project, link))


@tm_bp.route("/projects/<project_id>/links/intake/publish", methods=["POST"])
@login_required
def intake_publish(project_id):
    project, link = _project_and_link(project_id)
    if not _publish_allowed(project, link):
        abort(403)
    execution = _execution_or_404(link, request.form.get("execution_id"))
    try:
        plan, build = _parse_target(project, request.form.get("target"))
        run = project_to_execution(
            link, execution, plan, build, actor=current_user.username,
            mode="manual")
        _finish_manual_publish(project, link, execution, plan, build, run)
    except IntakeError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for("tm.intake_log", project_id=project.id,
                                execution_id=execution.id,
                                target=request.form.get("target") or ""))
    flash(f"Result intake completed: {run.projected_count} projected, "
          f"{run.updated_count} updated, {run.skipped_count} skipped, "
          f"{run.unmapped_count} unmapped, {run.error_count} errors.", "info")
    return redirect(url_for(TM_INTAKE_RUN_DETAIL_ENDPOINT, project_id=project.id,
                            run_id=run.id))


def _run_or_404(link, run_id):
    run = db.session.get(TMResultIntakeRun, run_id or "")
    if run is None or run.project_link_id != link.id:
        abort(404)
    return run


@tm_bp.route("/projects/<project_id>/links/intake/runs/<run_id>")
@login_required
def intake_run_detail(project_id, run_id):
    project, link = _project_and_link(project_id)
    run = _run_or_404(link, run_id)
    items = TMResultIntakeItem.query.filter_by(run_id=run.id).order_by(
        TMResultIntakeItem.created_at).all()
    to_access = user_can_access_to_project(current_user, link.to_project_id)
    rows = []
    if to_access:
        for item in items:
            result = db.session.get(TestResult, item.to_result_id)
            case = db.session.get(TMTestCase, item.tm_case_id) if item.tm_case_id else None
            rows.append({"item": item, "result": result, "case": case,
                         "payload": item.payload()})
    cases = TMTestCase.query.filter_by(project_id=project.id).order_by(
        TMTestCase.identifier).all()
    suites = TMSuite.query.filter_by(project_id=project.id).order_by(
        TMSuite.name).all()
    return render_template(
        "tm/intake_run.html", project=project, link=link, run=run, rows=rows,
        cases=cases, suites=suites,
        can_publish=_publish_allowed(project, link), to_access=to_access,
        execution=db.session.get(Execution, run.to_execution_id)
        if to_access else None)


@tm_bp.route("/projects/<project_id>/links/intake/runs/<run_id>/retry",
             methods=["POST"])
@login_required
def intake_run_retry(project_id, run_id):
    project, link = _project_and_link(project_id)
    if not _publish_allowed(project, link):
        abort(403)
    old_run = _run_or_404(link, run_id)
    execution = _execution_or_404(link, old_run.to_execution_id)
    plan = db.session.get(TMPlan, old_run.tm_plan_id or "")
    build = db.session.get(TMBuild, old_run.tm_build_id or "")
    if plan is None or build is None:
        flash("The original plan or build no longer exists; publish manually instead.",
              "error")
        return redirect(url_for(TM_INTAKE_RUN_DETAIL_ENDPOINT, project_id=project.id,
                                run_id=old_run.id))
    try:
        run = project_to_execution(
            link, execution, plan, build, actor=current_user.username,
            mode="manual")
        _finish_manual_publish(project, link, execution, plan, build, run)
    except IntakeError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for(TM_INTAKE_RUN_DETAIL_ENDPOINT, project_id=project.id,
                                run_id=old_run.id))
    flash("Intake retried idempotently; existing projections were updated, not duplicated.",
          "info")
    return redirect(url_for(TM_INTAKE_RUN_DETAIL_ENDPOINT, project_id=project.id,
                            run_id=run.id))


def _ensure_plan_entry(plan, case):
    entry = TMPlanEntry.query.filter_by(plan_id=plan.id, case_id=case.id).first()
    if entry is not None:
        return entry
    if object_has_signature("plan", plan.id):
        raise IntakeError(
            "The selected plan has electronic signatures; adding a remediation "
            "case would alter signed plan content. Copy the plan or choose a "
            "case already pinned in it.")
    from .workflow import plan_case_eligibility_error
    project = db.session.get(TMProject, plan.project_id)
    eligibility_error = plan_case_eligibility_error(case, project=project)
    if eligibility_error:
        raise IntakeError(eligibility_error)
    from .version_adoption import newest_eligible_version
    version = newest_eligible_version(case, project)
    if version is None:
        raise IntakeError("The selected Arktos Drumlin case has no eligible version row.")
    positions = [row.position for row in TMPlanEntry.query.filter_by(
        plan_id=plan.id).all()]
    position = max(positions, default=0) + 1
    entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                        pinned_version_id=version.id, position=position)
    db.session.add(entry)
    db.session.flush()
    return entry


def _remediation_case(project, result, execution, action):
    """Resolve or create the Drumlin case requested by remediation."""
    if action == "link_existing":
        case = db.session.get(TMTestCase, request.form.get("case_id") or "")
        if case is None or case.project_id != project.id:
            raise IntakeError("Choose an Arktos Drumlin case from this project.")
        return case
    if action != "create_case":
        abort(400)
    suite = db.session.get(TMSuite, request.form.get("suite_id") or "")
    if suite is not None and suite.project_id != project.id:
        raise IntakeError("Choose a suite from this project.")
    identifier = project.next_identifier("TC")
    title = (result.case_name or result.case_ref or "Automated test")[:255]
    case = TMTestCase(
        project_id=project.id, suite_id=suite.id if suite else None,
        identifier=identifier, execution_type=TMExecutionType.AUTOMATED,
        status=TMMainStatus.DRAFT, owner=current_user.username,
        created_by=current_user.username)
    db.session.add(case)
    db.session.flush()
    db.session.add(TMTestCaseVersion(
        case_id=case.id, version=1, title=title,
        summary=(f"Created from Arktos Firn result intake. "
                 f"Origin: execution {execution.id}, result "
                 f"{result.case_name or result.case_ref}."),
        execution_type=TMExecutionType.AUTOMATED,
        importance=TMImportance.MEDIUM,
        author=current_user.username,
        change_note="created from automated result intake"))
    db.session.flush()
    return case


def _perform_intake_remediation(project, link, execution, result, plan, run, item):
    """Link the selected case and republish the originating intake once."""
    case = _remediation_case(project, result, execution,
                             request.form.get("action"))
    create_object_link(current_user, link, "case", f"case:{case.id}",
                       f"discovered_item:{item.discovered_item_id}")
    _ensure_plan_entry(plan, case)
    build = db.session.get(TMBuild, run.tm_build_id or "")
    if build is None:
        raise IntakeError("The original build no longer exists; publish manually instead.")
    new_run = project_to_execution(
        link, execution, plan, build, actor=current_user.username,
        mode="manual")
    _finish_manual_publish(project, link, execution, plan, build, new_run)
    return new_run


@tm_bp.route("/projects/<project_id>/links/intake/runs/<run_id>/items/<item_id>/remediate",
             methods=["POST"])
@login_required
def intake_unmapped_remediate(project_id, run_id, item_id):
    """LNK-46 one-click create/link remediation plus immediate republication."""
    project, link = _project_and_link(project_id)
    if not _publish_allowed(project, link):
        abort(403)
    run = _run_or_404(link, run_id)
    item = db.session.get(TMResultIntakeItem, item_id or "")
    if item is None or item.run_id != run.id or item.action != "unmapped":
        abort(404)
    if not item.discovered_item_id:
        flash("This result has no confidently identified Arktos Firn inventory item; link it from the object-link page first.",
              "error")
        return redirect(url_for(TM_INTAKE_RUN_DETAIL_ENDPOINT, project_id=project.id,
                                run_id=run.id))
    execution = _execution_or_404(link, run.to_execution_id)
    result = db.session.get(TestResult, item.to_result_id)
    plan = db.session.get(TMPlan, run.tm_plan_id or "")
    if result is None or plan is None:
        flash("The original result or plan no longer exists.", "error")
        return redirect(url_for(TM_INTAKE_RUN_DETAIL_ENDPOINT, project_id=project.id,
                                run_id=run.id))
    try:
        new_run = _perform_intake_remediation(
            project, link, execution, result, plan, run, item)
    except (IntakeError, LinkError) as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for(TM_INTAKE_RUN_DETAIL_ENDPOINT, project_id=project.id,
                                run_id=run.id))
    flash("Arktos Drumlin case linked and the intake was republished idempotently.",
          "info")
    return redirect(url_for(TM_INTAKE_RUN_DETAIL_ENDPOINT, project_id=project.id,
                            run_id=new_run.id))
