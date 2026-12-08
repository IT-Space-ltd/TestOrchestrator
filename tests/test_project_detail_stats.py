"""Project-detail case statistics must aggregate in SQL, not hydrate the
complete result history into ORM objects (large-result scalability)."""

from sqlalchemy import event

from testorchestrator.execution import (CaseStatus, DiscoveredItem,
                                        Execution, ExecutionState,
                                        GitBinding, Outcome, Project,
                                        TestResult, utcnow)
from testorchestrator.extensions import db


def test_project_detail_case_stats_do_not_hydrate_result_history(
        app, client, login_as):
    with app.app_context():
        p = Project(name="stats-scale")
        db.session.add(p)
        db.session.flush()
        b = GitBinding(project_id=p.id, name="repo", url="/tmp/x",
                       worktree_path="", last_synced_sha="sha1",
                       status="synced")
        db.session.add(b)
        db.session.flush()
        db.session.add(DiscoveredItem(
            binding_id=b.id, project_id=p.id, sha="sha1", kind="case",
            path="cases/case-a", name="case-a"))
        for idx, (outcome, status, duration) in enumerate((
                (Outcome.PASSED, CaseStatus.PASSED, 1.0),
                (Outcome.FAILED, CaseStatus.FAILED, 2.0))):
            ex = Execution(project_id=p.id, state=ExecutionState.COMPLETED,
                           outcome=outcome, created_by="tester",
                           finished_at=utcnow())
            ex.snapshot_json = "{}"
            db.session.add(ex)
            db.session.flush()
            db.session.add(TestResult(
                execution_id=ex.id, case_name="case-a", status=status,
                duration_s=duration))
            # Rows unrelated to the visible case still belong to the
            # project's history. The page must aggregate them in the
            # database rather than instantiating one ORM object per row.
            for n in range(500):
                db.session.add(TestResult(
                    execution_id=ex.id, case_name=f"filler-{idx}-{n}",
                    status=CaseStatus.PASSED, duration_s=0.0,
                    attempt=n + 1))
        # Enough finished executions that hydrating all history would be
        # visibly different from the bounded recent-execution list.
        for n in range(40):
            ex = Execution(project_id=p.id, state=ExecutionState.COMPLETED,
                           outcome=Outcome.PASSED, created_by="tester",
                           finished_at=utcnow())
            ex.snapshot_json = "{}"
            db.session.add(ex)
        db.session.commit()
        pid = p.id

    inits = []
    exec_inits = []
    def _count_init(instance, args, kwargs):
        inits.append(instance)

    def _count_exec_init(instance, args, kwargs):
        exec_inits.append(instance)

    event.listen(TestResult, "init", _count_init)
    event.listen(Execution, "init", _count_exec_init)
    try:
        login_as("admin")
        resp = client.get(f"/projects/{pid}?tab=test&subtab=case")
    finally:
        event.remove(TestResult, "init", _count_init)
        event.remove(Execution, "init", _count_exec_init)

    assert resp.status_code == 200
    assert inits == []
    # The template shows a bounded recent-execution list; dashboard
    # outcome totals must come from SQL aggregation rather than one ORM
    # object per historical execution.
    assert len(exec_inits) <= 25
    body = resp.data.decode()
    assert "case-a" in body
    assert "1.5s" in body
    assert "50.0%" in body
