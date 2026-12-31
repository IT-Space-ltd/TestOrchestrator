"""Regression coverage for portable repository-relative path identity.

Git object paths are logical identifiers shared by Linux and Windows
controllers. They must use forward slashes regardless of the host filesystem
separator, while legacy Windows backslash spellings remain readable at
persistence boundaries.
"""

import json
import re
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace

import pytest

from werkzeug.datastructures import MultiDict

from testorchestrator import authoring, dispatch, gitsync
from testorchestrator.discovery import resolve_base
from testorchestrator.execution import (DiscoveredItem, FrameworkProject,
                                        GitBinding, Project, Release,
                                        ReleaseItem, Suite, SuiteEntry)
from testorchestrator.extensions import db
from testorchestrator.repo_paths import (canonical_repo_path,
                                         repo_rel_posix)


def test_windows_relative_path_serialization_is_posix():
    base = PureWindowsPath("C:/wt")

    assert repo_rel_posix(
        PureWindowsPath("C:/wt/Test Cases/smoke/case1.tc"), base) == \
        "Test Cases/smoke/case1.tc"
    assert repo_rel_posix(
        PureWindowsPath("C:/wt/Test Suites/main.ts"), base) == \
        "Test Suites/main.ts"
    assert canonical_repo_path("Test Cases\\smoke\\case1.tc") == \
        "Test Cases/smoke/case1.tc"


def _write(root: Path, files: dict):
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return root


def _katalon_files():
    return {
        "P.prj": "<ProjectEntity></ProjectEntity>",
        "Test Cases/smoke/case1.tc": "<TestCaseEntity/>",
        "Test Suites/main.ts":
            "<TestSuiteEntity><testCaseLink>"
            "<testCaseId>Test Cases\\smoke\\case1.tc</testCaseId>"
            "</testCaseLink></TestSuiteEntity>",
        "Profiles/default.glbl": "<GlobalVariableEntity/>",
    }


def _binding(project, worktree, subdirectory=""):
    binding = GitBinding(project_id=project.id, name="src", url="x",
                         worktree_path=str(worktree), subdirectory=subdirectory,
                         last_synced_sha="sha1", status="synced")
    db.session.add(binding)
    db.session.commit()
    return binding


def test_list_cases_and_suites_are_posix_for_direct_and_subdirectory_bindings(
        app, tmp_path):
    direct_wt = _write(tmp_path / "direct", _katalon_files())
    parent_root = tmp_path / "parent"
    _write(parent_root / "nested", _katalon_files())
    with app.app_context():
        project = Project(name="P")
        db.session.add(project)
        db.session.flush()
        direct = _binding(project, direct_wt)
        nested = _binding(project, parent_root, subdirectory="nested")

        expected_cases = ["Test Cases/smoke/case1.tc"]
        expected_suites = ["Test Suites/main.ts"]
        assert gitsync.list_test_cases(direct) == expected_cases
        assert gitsync.list_test_suites(direct) == expected_suites
        assert gitsync.list_test_cases(nested) == expected_cases
        assert gitsync.list_test_suites(nested) == expected_suites


def test_legacy_katalon_discovery_canonicalizes_and_reuses_windows_rows(
        app, tmp_path):
    worktree = _write(tmp_path / "wt", _katalon_files())
    with app.app_context():
        project = Project(name="P")
        db.session.add(project)
        db.session.flush()
        binding = _binding(project, worktree)
        legacy = DiscoveredItem(
            binding_id=binding.id, project_id=project.id, sha="old",
            kind="case", path="Test Cases\\smoke\\case1.tc",
            name="case1", parent="Test Cases\\smoke")
        db.session.add(legacy)
        db.session.commit()
        legacy_id = legacy.id

        out = gitsync.discover_project(binding)

        assert "error" not in out
        cases = DiscoveredItem.query.filter_by(
            binding_id=binding.id, kind="case").all()
        assert len(cases) == 1
        assert cases[0].id == legacy_id
        assert cases[0].path == "Test Cases/smoke/case1.tc"
        assert cases[0].parent == "Test Cases/smoke"
        suite = DiscoveredItem.query.filter_by(
            binding_id=binding.id, kind="suite").one()
        assert suite.path == "Test Suites/main.ts"
        assert suite.parent == "Test Suites"
        assert json.loads(suite.members_json) == [
            "Test Cases/smoke/case1.tc"]
        profile = DiscoveredItem.query.filter_by(
            binding_id=binding.id, kind="profile").one()
        assert profile.path == "Profiles/default.glbl"
        assert binding.project_root == "."


def test_legacy_framework_project_root_and_binding_subdirectory_resolve(
        app, tmp_path):
    root = tmp_path / "wt" / "nested" / "area" / "service"
    root.mkdir(parents=True)
    with app.app_context():
        project = Project(name="P")
        db.session.add(project)
        db.session.flush()
        binding = _binding(project, tmp_path / "wt",
                           subdirectory="nested")
        fp = FrameworkProject(
            name="legacy-root", framework="pytest", binding_id=binding.id,
            project_id=project.id, project_root="area\\service",
            test_roots_json=json.dumps(["tests\\unit"]))

        assert resolve_base(binding, fp) == root.resolve()
        assert fp.test_roots() == ["tests/unit"]


def test_native_inventory_normalizes_legacy_windows_separator_spellings(
        app, tmp_path):
    worktree = _write(tmp_path / "wt", {
        "tests/test_math.py": "def test_one(): pass\n",
    })
    with app.app_context():
        project = Project(name="P")
        db.session.add(project)
        db.session.flush()
        binding = _binding(project, worktree)
        fp = FrameworkProject(
            name="pytest-area", framework="pytest", binding_id=binding.id,
            project_id=project.id, test_roots_json=json.dumps(["tests"]))
        db.session.add(fp)
        db.session.commit()
        legacy = DiscoveredItem(
            binding_id=binding.id, project_id=project.id,
            framework_project_id=fp.id, sha="old", kind="test",
            path="tests\\test_math.py", name="test_one",
            item_type="native", selectable=False)
        db.session.add(legacy)
        db.session.commit()
        legacy_id = legacy.id
        execution = dispatch.create_execution(
            "u", binding=binding, source_sha="sha1",
            run_config={"native_collect": True, "fp_id": fp.id})
        collect = tmp_path / "collect.json"
        collect.write_text(json.dumps({"complete": True, "items": [
            {"kind": "test", "path": "tests\\test_math.py",
             "name": "test_one", "parent": "",
             "node_id": "tests\\test_math.py::test_one",
             "granularity": "test", "tags": [],
             "parent2": "tests\\test_math.py"}]}), encoding="utf-8")

        out = gitsync.apply_native_inventory(execution, collect)

        assert not out.get("error")
        row = DiscoveredItem.query.filter_by(
            framework_project_id=fp.id, name="test_one").one()
        assert row.id == legacy_id
        assert row.path == "tests/test_math.py"
        assert row.node_id == "tests/test_math.py::test_one"
        assert row.selectable


def test_suite_create_accepts_legacy_backslash_refs_and_stores_canonical(
        client, app, tmp_path, login_as):
    login_as("admin")
    worktree = _write(tmp_path / "wt", _katalon_files())
    with app.app_context():
        project = Project(name="P")
        db.session.add(project)
        db.session.flush()
        binding = _binding(project, worktree)
        db.session.add(binding)
        db.session.commit()
        project_id = project.id

    response = client.post(
        f"/projects/{project_id}/suites",
        data=MultiDict([
            ("name", "Portable"), ("description", ""),
            ("case_refs", "Test Cases\\smoke\\case1.tc"),
        ]), follow_redirects=True)

    assert response.status_code == 200
    with app.app_context():
        suite = Suite.query.filter_by(name="Portable").one()
        assert [entry.case_ref for entry in suite.entries] == [
            "Test Cases/smoke/case1.tc"]


def test_authoring_draft_reads_legacy_item_paths_and_members_portably(
        app, tmp_path):
    worktree = _write(tmp_path / "wt", _katalon_files())
    with app.app_context():
        project = Project(name="P")
        db.session.add(project)
        db.session.flush()
        binding = _binding(project, worktree)
        item = DiscoveredItem(
            binding_id=binding.id, project_id=project.id, sha="sha1",
            kind="suite", path="Test Suites\\main.ts", name="main",
            members_json=json.dumps(["Test Cases\\smoke\\case1.tc"]))
        db.session.add(item)
        db.session.commit()

        draft = authoring.open_draft("user", item)

        assert draft.path == "Test Suites/main.ts"
        assert draft.members() == ["Test Cases/smoke/case1.tc"]
        assert list(draft.member_cfg()) == ["Test Cases/smoke/case1.tc"]


def test_execution_snapshots_canonicalize_repo_relative_selectors(app):
    with app.app_context():
        project = Project(name="P")
        db.session.add(project)
        db.session.flush()
        suite = Suite(project_id=project.id, name="snapshot")
        db.session.add(suite)
        db.session.flush()
        db.session.add(SuiteEntry(
            suite_id=suite.id, order=0,
            case_ref="Test Cases\\smoke\\case1.tc"))
        db.session.commit()

        execution = dispatch.create_execution(
            "u", suite=suite, source_sha="sha1")

        snapshot = json.loads(execution.snapshot_json)
        assert snapshot["entries"][0]["case_ref"] == \
            "Test Cases/smoke/case1.tc"


def test_inventory_tree_matches_mixed_separator_identity():
    binding_id = "binding1"
    suite = DiscoveredItem(
        binding_id=binding_id, kind="suite", path="Test Suites\\main.ts",
        name="main",
        members_json=json.dumps(["Test Cases\\smoke\\case1.tc"]))
    case = DiscoveredItem(
        binding_id=binding_id, kind="case",
        path="Test Cases/smoke/case1.tc", name="case1")

    from testorchestrator.portal.testtree import build_tree
    tree = build_tree([suite, case], {})

    assert tree["suites"][0]["case_count"] == 1
    assert tree["suites"][0]["stale_count"] == 0


def test_release_export_uses_portable_repo_paths():
    release = Release(name="R", description="", status="draft")
    item = ReleaseItem(kind="suite", path="Test Suites\\main.ts")

    from testorchestrator.portal.routes import _release_export
    export = _release_export(release, [item])

    assert export["scope"] == [
        {"kind": "suite", "path": "Test Suites/main.ts"}]


def test_canonicalized_project_root_cannot_escape_checkout(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    binding = SimpleNamespace(
        worktree_path=str(worktree), subdirectory="")
    fp = SimpleNamespace(project_root="..\\outside")

    from testorchestrator.discovery.base import ContainmentError
    with pytest.raises(ContainmentError):
        resolve_base(binding, fp)


def test_imported_report_paths_use_portable_separators(tmp_path):
    base = tmp_path / "checkout"
    report = base / "Reports" / "run1"
    report.mkdir(parents=True)
    (report / "JUnit_Report.xml").write_text("<testsuite/>", encoding="utf-8")

    from testorchestrator.importer import parse_run_dir
    parsed = parse_run_dir(report, "Reports/run1", base)

    assert "Reports/run1/JUnit_Report.xml" in [
        rel for _path, rel in parsed.files]
    assert all("\\" not in rel for _path, rel in parsed.files)


def test_collection_filter_keys_match_legacy_snapshot_paths():
    from testorchestrator.reporting.queries import (
        _collection_matches_snapshot, collection_key_decode,
        collection_key_encode)

    key = collection_key_encode("binding1", "Test Suites\\main.ts")

    assert collection_key_decode(key) == ("binding1", "Test Suites/main.ts")
    assert _collection_matches_snapshot(
        {"binding_id": "binding1", "kind": "collection",
         "path": "Test Suites\\main.ts"}, key)


def test_repo_identity_producers_do_not_use_host_native_relative_strings():
    importer_source = Path("testorchestrator/importer.py").read_text(
        encoding="utf-8")
    assert not re.search(r"str\([^\n]*relative_to", importer_source)

    gitsync_source = Path("testorchestrator/gitsync.py").read_text(
        encoding="utf-8")
    for function_name in (
            "list_test_cases", "list_test_suites", "_discover_case_items",
            "_discover_suite_items", "_discover_profile_items",
            "_persist_project_inventory"):
        match = re.search(rf"^def {function_name}.*?(?=^def |\Z)",
                          gitsync_source, re.M | re.S)
        assert match, function_name
        assert not re.search(r"str\([^\n]*relative_to", match.group(0)), \
            function_name

    for path in Path("testorchestrator/discovery").glob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"parent=str\([^\n]*relative_to", source), \
            path.name
        assert not re.search(r"rel\s*=\s*str\([^\n]*relative_to", source), \
            path.name
