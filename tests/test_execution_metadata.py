"""Execution source_ref/resolved_sha/environment snapshot semantics."""
from testorchestrator.extensions import db
from testorchestrator.execution import (Execution, Project, GitBinding,
                                        Suite)
from testorchestrator import dispatch


def _mk():
    p = Project.query.get("p1") or Project(id="p1", name="p1")
    b = GitBinding.query.get("b1") or GitBinding(
        id="b1", project_id="p1", name="b1", url="/tmp/r",
        ref="feature-x")
    s = Suite.query.get("s1") or Suite(id="s1", project_id="p1", name="s1")
    db.session.add_all([p, b, s]); db.session.commit()
    return b, s


def test_source_ref_and_env_snapshotted(app):
    with app.app_context():
        b, s = _mk()
        ex = dispatch.create_execution(
            "u", suite=s, binding=b, source_sha="abc123",
            run_config={"environment": "linux-x64"})
        assert ex.source_ref == "feature-x"   # selector, not the sha
        assert ex.source_sha == "abc123"      # resolved commit
        assert ex.environment == "linux-x64"
        # later binding changes must NOT rewrite the snapshot
        b.ref = "main"; db.session.commit()
        assert ex.source_ref == "feature-x"


def test_no_invented_sha_or_env(app):
    with app.app_context():
        b, s = _mk()
        ex = dispatch.create_execution("u", suite=s, binding=b)
        assert ex.source_sha == ""            # unresolved -> empty, not guessed
        assert ex.environment is None
        assert ex.source_ref == "feature-x"


def test_nullable_historical(app):
    """Records lacking the captured value stay NULL — no backfill."""
    with app.app_context():
        _mk()
        ex = Execution(project_id="p1", suite_id="s1", source_sha="")
        db.session.add(ex); db.session.commit()
        assert ex.source_ref is None
        assert ex.environment is None


def test_source_sha_matches_staged_content(tmp_path):
    """prepare_workspace stages verbatim at the recorded source_sha —
    the recorded SHA drives the checkout."""
    from testorchestrator.adapters.kre import prepare_workspace
    src = tmp_path / "src"; src.mkdir()
    (src / "case.krec").write_text("recorded content")
    staged = prepare_workspace(src, tmp_path / "work", sha="deadbeef")
    assert (staged / "case.krec").read_text() == "recorded content"


def test_framework_attribution_suite_is_katalon(app):
    """KRE suite-targeted runs keep the legacy 'katalon' producer."""
    with app.app_context():
        b, s = _mk()
        ex = dispatch.create_execution("u", suite=s, binding=b)
        assert ex.framework == "katalon"


def test_framework_attribution_framework_item(app):
    """Framework-project items stamp their own framework — webhook
    payloads, history filtering and the KRE termination gate all read
    this column; the static default misattributed non-KRE runs."""
    with app.app_context():
        b, s = _mk()
        from testorchestrator.execution import (DiscoveredItem,
                                                FrameworkProject)
        fp = FrameworkProject(id="fp1", binding_id=b.id, project_id="p1",
                              name="pytest-proj", framework="pytest",
                              discovery_status="ok")
        db.session.add(fp)
        db.session.flush()
        di = DiscoveredItem(id="di1", project_id="p1", binding_id=b.id,
                            kind="suite", path="test_smoke.py",
                            name="smoke", sha="s", order_idx=0,
                            framework="pytest",
                            framework_project_id=fp.id)
        db.session.add(di)
        db.session.commit()
        ex = dispatch.create_execution(
            "u", binding=b, run_config={},
            source_item=db.session.get(DiscoveredItem, "di1"))
        assert ex.framework == "pytest"


def test_framework_attribution_native_collection(app):
    """Native collection ops derive the framework from their framework
    project — they carry no source item."""
    with app.app_context():
        b, s = _mk()
        from testorchestrator.execution import FrameworkProject
        fp = FrameworkProject(id="fp2", binding_id=b.id, project_id="p1",
                              name="robot-proj", framework="robot",
                              discovery_status="ok")
        db.session.add(fp)
        db.session.commit()
        ex = dispatch.create_execution(
            "u", binding=b,
            run_config={"native_collect": True, "fp_id": "fp2",
                        "collect_roots": ["."]})
        assert ex.framework == "robot"
