"""Shared deterministic report-route world construction for coverage tests."""

from datetime import datetime, timezone
from types import SimpleNamespace

from testorchestrator.extensions import db
from testorchestrator.models import ElectronicSignature, User
from testorchestrator.tm.assign_models import TMAssignment
from testorchestrator.tm.exec_models import (TMExecution, TMResultOrigin,
                                             TMResultStatus)
from testorchestrator.tm.issue_models import (TMIssueLink,
                                              TMIssueTrackerConnection)
from testorchestrator.tm.models import (TMBuild, TMInventoryItem, TMPlan,
                                        TMPlanEntry, TMPlanPlatform,
                                        TMPlatform, TMProject, TMSuite,
                                        TMTestCase, TMTestCaseVersion)


def build_report_world():
    """Create one permission-visible project with entries, executions,
    assignments, signatures and consistent/inconsistent issue-link shapes.

    The inconsistent cross-project link is deliberate: report fallback logic
    must never let execution-provenanced rows surface data owned by another
    project, even if legacy denormalized rows are internally inconsistent.
    """
    admin = User.query.filter_by(username="admin").one()
    tester = User.query.filter_by(username="tester").one()

    project = TMProject(code="RRC", name="Report route coverage",
                        owner="admin", created_by="admin")
    other_project = TMProject(code="ORC", name="Other report project",
                              owner="admin", created_by="admin")
    db.session.add_all([project, other_project])
    db.session.flush()

    suite = TMSuite(project_id=project.id, name="Report root", order=1)
    db.session.add(suite)
    db.session.flush()

    def make_case(owner_project, title, estimated=None, in_suite=True):
        case = TMTestCase(
            project_id=owner_project.id,
            suite_id=suite.id if in_suite and owner_project is project else None,
            identifier=owner_project.next_identifier("TC"),
            owner="alice", estimated_minutes=estimated,
            created_by="admin")
        db.session.add(case)
        db.session.flush()
        version = TMTestCaseVersion(case_id=case.id, version=1, title=title,
                                    author="admin")
        db.session.add(version)
        db.session.flush()
        return case, version

    alpha, alpha_version = make_case(project, "Alpha report case", 30)
    beta, beta_version = make_case(project, "Beta report case", 20)
    gamma, gamma_version = make_case(project, "Gamma report case", 45)
    detached, detached_version = make_case(project, "Detached report case", 15)
    orphan, orphan_version = make_case(project, "Planless issue case", 10)
    other_case, other_version = make_case(
        other_project, "Other project case", 5, in_suite=False)

    plan = TMPlan(project_id=project.id,
                  identifier=project.next_identifier("PLAN"),
                  name="Report route plan", created_by="admin",
                  created_at=datetime(2026, 1, 1, 8, 0, 0))
    db.session.add(plan)
    db.session.flush()
    build = TMBuild(plan_id=plan.id, name="coverage build", created_by="admin",
                    created_at=datetime(2026, 1, 2, 9, 0, 0), active=True)
    inactive_build = TMBuild(plan_id=plan.id, name="inactive build",
                             created_by="admin",
                             created_at=datetime(2026, 1, 3, 9, 0, 0),
                             active=False)
    db.session.add_all([build, inactive_build])
    platform = TMPlatform(project_id=project.id, name="Linux")
    db.session.add(platform)
    db.session.flush()
    db.session.add(TMPlanPlatform(plan_id=plan.id, platform_id=platform.id))

    entries = []
    for position, (case, version) in enumerate(
            ((alpha, alpha_version), (beta, beta_version),
             (gamma, gamma_version)), start=1):
        entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                            pinned_version_id=version.id, position=position)
        db.session.add(entry)
        entries.append(entry)
    detached_entry = TMPlanEntry(
        plan_id=plan.id, case_id=detached.id,
        pinned_version_id=detached_version.id, position=4, detached=True)
    db.session.add(detached_entry)

    inventory_item = TMInventoryItem(project_id=project.id,
                                     name="coverage environment",
                                     created_by="admin")
    db.session.add(inventory_item)
    db.session.flush()

    def execute(case, version, status, executor, when, notes="",
                item=None):
        row = TMExecution(
            plan_id=plan.id, case_id=case.id, build_id=build.id,
            platform_id=platform.id, case_version_id=version.id,
            status=TMResultStatus(status), origin=TMResultOrigin.MANUAL,
            executor=executor, executed_at=when, recorded_at=when,
            duration_seconds=120, notes=notes,
            inventory_item_id=item.id if item else None)
        db.session.add(row)
        db.session.flush()
        return row

    execution_alpha = execute(
        alpha, alpha_version, "passed", admin.username,
        datetime(2026, 1, 4, 10, 0, 0), "alpha latest note",
        item=inventory_item)
    execution_beta = execute(
        beta, beta_version, "failed", tester.username,
        datetime(2026, 1, 4, 11, 0, 0), "beta failure note")
    execution_orphan = execute(
        orphan, orphan_version, "failed", tester.username,
        datetime(2026, 1, 4, 12, 0, 0), "orphan failure note")

    signature = ElectronicSignature(
        signer_user_id=admin.id, signer_username=admin.username,
        signer_printed_name="Administrator",
        signed_at=datetime(2026, 1, 4, 10, 5, 0, tzinfo=timezone.utc),
        meaning="Verified", action="result_recording",
        object_type="execution", object_id=execution_alpha.id,
        object_identifier=alpha.identifier, project_id=project.id,
        content_hash="a" * 64, auth_method="password")
    db.session.add(signature)

    connection = TMIssueTrackerConnection(
        name="coverage tracker", tracker_type="link_only", created_by="admin")
    db.session.add(connection)
    db.session.flush()

    def issue_link(execution, case, owner_project, external_id, summary):
        row = TMIssueLink(
            project_id=owner_project.id, connection_id=connection.id,
            execution_id=execution.id, case_id=case.id,
            external_id=external_id, summary=summary, status="Open",
            created_by="admin")
        db.session.add(row)
        db.session.flush()
        return row

    issue_alpha = issue_link(execution_alpha, alpha, project, "RRC-1",
                             "alpha linked issue")
    issue_orphan = issue_link(execution_orphan, orphan, project, "RRC-2",
                              "orphan linked issue")
    issue_cross_project = issue_link(
        execution_alpha, other_case, other_project, "ORC-9",
        "cross project issue")

    assignment = TMAssignment(entry_id=entries[2].id, build_id=build.id,
                              platform_id=platform.id, user_id=tester.id,
                              assigned_by="admin")
    db.session.add(assignment)
    db.session.commit()

    return SimpleNamespace(
        admin=admin, tester=tester, project=project,
        other_project=other_project, suite=suite, plan=plan, build=build,
        inactive_build=inactive_build, platform=platform,
        inventory_item=inventory_item, entries=entries,
        detached_entry=detached_entry,
        cases=SimpleNamespace(alpha=alpha, beta=beta, gamma=gamma,
                              detached=detached, orphan=orphan,
                              other=other_case),
        versions=SimpleNamespace(alpha=alpha_version, beta=beta_version,
                                 gamma=gamma_version,
                                 detached=detached_version,
                                 orphan=orphan_version,
                                 other=other_version),
        executions=SimpleNamespace(alpha=execution_alpha,
                                   beta=execution_beta,
                                   orphan=execution_orphan),
        signature=signature, connection=connection,
        issues=SimpleNamespace(alpha=issue_alpha, orphan=issue_orphan,
                               cross_project=issue_cross_project),
        assignment=assignment)
