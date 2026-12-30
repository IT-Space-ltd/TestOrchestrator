"""Regression coverage for source-discovery failure preservation."""

import json
from pathlib import Path

from dulwich import porcelain

from testorchestrator import gitsync
from testorchestrator.execution import (DiscoveredItem, FrameworkProject,
                                        GitBinding, Project)
from testorchestrator.extensions import db

_ID = b"Test <t@example>"
MISSING_WORKTREE_ERROR = "bound worktree/subdirectory missing"
ADAPTER_ERROR = "adapter exploded"


def _write(root: Path, files: dict):
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    return root


def _katalon_files():
    return {
        "P.prj": "<ProjectEntity></ProjectEntity>",
        "Test Cases/smoke/case1.tc": "<TestCaseEntity/>",
        "Test Suites/main.ts": "<TestSuiteEntity/>",
        "Profiles/default.glbl": "<GlobalVariableEntity/>",
    }


def _binding(worktree):
    project = Project(name="P")
    db.session.add(project)
    db.session.flush()
    binding = GitBinding(project_id=project.id, name="src", url="x",
                         worktree_path=str(worktree),
                         last_synced_sha="sha1", status="synced")
    db.session.add(binding)
    db.session.commit()
    return binding


def test_failed_project_discovery_preserves_inventory_and_persists_state(
        app, tmp_path):
    wt = _write(tmp_path / "wt", _katalon_files())
    with app.app_context():
        binding = _binding(wt)
        first = gitsync.discover_project(binding)
        assert first["cases"] == 1
        count = DiscoveredItem.query.filter_by(binding_id=binding.id).count()
        assert count > 0
        binding_id = binding.id

        binding.worktree_path = str(tmp_path / "missing")
        db.session.commit()
        out = gitsync.discover_project(binding)

        assert MISSING_WORKTREE_ERROR in out["error"]
        assert DiscoveredItem.query.filter_by(
            binding_id=binding_id).count() == count
        db.session.expunge_all()
        saved = db.session.get(GitBinding, binding_id)
        assert saved.discovery_status == "failed"
        assert MISSING_WORKTREE_ERROR in saved.discovery_error
        assert saved.discovered_sha == "sha1"


def test_successful_binding_sync_is_not_masked_by_discovery_failure(
        app, tmp_path):
    porcelain.init(str(tmp_path / "remote.git"), bare=True)
    seed = tmp_path / "seed"
    porcelain.clone(str(tmp_path / "remote.git"), str(seed))
    files = _katalon_files()
    del files["P.prj"]
    _write(seed, files)
    porcelain.add(str(seed))
    porcelain.commit(str(seed), message=b"seed", author=_ID,
                     committer=_ID)
    sink = tmp_path / "push.log"
    with sink.open("wb") as stream:
        porcelain.push(str(seed), "origin", b"HEAD:refs/heads/master",
                       outstream=stream, errstream=stream)

    with app.app_context():
        project = Project(name="B")
        db.session.add(project)
        db.session.flush()
        binding = GitBinding(project_id=project.id, name="src",
                             url=str(tmp_path / "remote.git"), ref="master")
        db.session.add(binding)
        db.session.commit()
        binding_id = binding.id

        result = gitsync.sync_binding(binding_id)

        assert result["sha"]
        db.session.expunge_all()
        saved = db.session.get(GitBinding, binding_id)
        assert saved.status == "synced"
        assert saved.last_error == ""
        assert saved.discovery_status == "failed"
        assert "no Katalon .prj file found" in saved.discovery_error
        assert gitsync.list_test_cases(saved) == [
            "Test Cases/smoke/case1.tc"]


def test_framework_discovery_exception_preserves_inventory_and_state(
        app, tmp_path, monkeypatch):
    wt = _write(tmp_path / "wt", {
        "pytest.ini": "[pytest]\ntestpaths = tests\n",
        "tests/test_math.py": "def test_add(): pass\n",
    })
    with app.app_context():
        project = Project(name="P")
        db.session.add(project)
        db.session.flush()
        binding = GitBinding(project_id=project.id, name="src", url="x",
                             worktree_path=str(wt), last_synced_sha="sha1",
                             status="synced")
        db.session.add(binding)
        db.session.flush()
        fp = FrameworkProject(
            name="pytest-area", framework="pytest", binding_id=binding.id,
            project_id=project.id,
            test_roots_json=json.dumps(["tests"]))
        db.session.add(fp)
        db.session.commit()
        fp_id = fp.id

        first = gitsync.sync_framework_project(fp, binding)
        assert first["items"] > 0
        count = DiscoveredItem.query.filter_by(
            framework_project_id=fp_id).count()
        assert count > 0

        def explode(_fp, _binding):
            raise RuntimeError(ADAPTER_ERROR)

        monkeypatch.setattr("testorchestrator.discovery.discover", explode)
        out = gitsync.sync_framework_project(fp, binding)

        assert ADAPTER_ERROR in out["error"]
        assert DiscoveredItem.query.filter_by(
            framework_project_id=fp_id).count() == count
        db.session.expunge_all()
        saved = db.session.get(FrameworkProject, fp_id)
        assert saved.discovery_status == "failed"
        assert ADAPTER_ERROR in saved.discovery_error


def test_behave_missing_feature_title_does_not_fail_discovery(
        app, tmp_path):
    wt = _write(tmp_path / "wt", {
        "features/untitled.feature":
            "Scenario: anonymous\n  Given a step\n",
        "features/steps/steps.py":
            "from behave import given\n@given('a step')\ndef s(c): pass\n",
    })
    with app.app_context():
        project = Project(name="P")
        db.session.add(project)
        db.session.flush()
        binding = GitBinding(project_id=project.id, name="src", url="x",
                             worktree_path=str(wt), last_synced_sha="sha1",
                             status="synced")
        db.session.add(binding)
        db.session.flush()
        fp = FrameworkProject(
            name="behave-area", framework="behave", binding_id=binding.id,
            project_id=project.id,
            feature_roots_json=json.dumps(["features"]),
            stepdef_roots_json=json.dumps(["features/steps"]))
        db.session.add(fp)
        db.session.commit()

        out = gitsync.sync_framework_project(fp, binding)

        assert "error" not in out
        assert out["items"] >= 2
        scenario = DiscoveredItem.query.filter_by(
            framework_project_id=fp.id, kind="scenario").one()
        assert scenario.parent == "untitled"
        assert fp.discovery_status == "ok"
