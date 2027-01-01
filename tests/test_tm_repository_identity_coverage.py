"""Focused repository-identity and synchronization coverage for P0-3."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from testorchestrator import dispatch, gitsync, git_backend
from testorchestrator import settings as settings_mod
from testorchestrator.execution import (Artifact, Execution, GitBinding,
                                        Outcome, Project, Suite)
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.repo_paths import (canonical_repo_path,
                                         clean_repo_path,
                                         repo_path_spellings)
from testorchestrator.results import sha256_file
from testorchestrator.secrets_store import store_secret


def _namespace(**kwargs):
    return SimpleNamespace(**kwargs)


def _project_binding(project_name="P", **binding_kwargs):
    project = Project(name=project_name)
    db.session.add(project)
    db.session.flush()
    values = {"project_id": project.id, "name": "src", "url": "x",
              "ref": "main"}
    values.update(binding_kwargs)
    binding = GitBinding(**values)
    db.session.add(binding)
    db.session.flush()
    return project, binding


def _suite_execution(binding=None, suite=None, username="operator"):
    if suite is None:
        suite = Suite(project_id=binding.project_id if binding else "",
                      name="suite")
        db.session.add(suite)
        db.session.flush()
    return dispatch.create_execution(
        username, suite=suite, binding=binding,
        source_sha=(binding.last_synced_sha if binding else "sha1"))


def test_repo_path_spellings_and_cleaning_cover_legacy_boundaries():
    assert repo_path_spellings("Test Cases\\smoke\\case.tc") == [
        "Test Cases/smoke/case.tc", "Test Cases\\smoke\\case.tc"]
    assert repo_path_spellings("plain-name") == ["plain-name"]
    assert repo_path_spellings("") == [""]
    assert clean_repo_path("  /parent\\child/  ", strip_slashes=True) == \
        "parent/child"
    assert clean_repo_path("  /parent\\child/  ") == "/parent/child/"
    assert canonical_repo_path(None) == ""


def test_repository_listing_empty_and_missing_suite_boundaries(tmp_path):
    missing = _namespace(worktree_path="", subdirectory="")
    assert gitsync.list_test_cases(missing) == []
    assert gitsync.list_test_suites(missing) == []

    root = tmp_path / "checkout"
    (root / "Test Cases").mkdir(parents=True)
    (root / "Test Cases" / ".hidden.tc").write_text("hidden")
    (root / "Test Cases" / "case.tc").write_text("case")
    binding = _namespace(worktree_path=str(root), subdirectory="")
    assert gitsync.list_test_cases(binding) == ["Test Cases/case.tc"]
    assert gitsync.list_test_suites(binding) == []

    legacy_subdirectory = _namespace(
        worktree_path=str(tmp_path), subdirectory="checkout\\")
    assert gitsync.list_test_cases(legacy_subdirectory) == \
        ["Test Cases/case.tc"]
    assert gitsync.list_test_suites(legacy_subdirectory) == []


def test_sync_binding_unknown_id_and_backend_failure_are_honest(
        app, monkeypatch):
    with app.app_context():
        with pytest.raises(gitsync.SyncError, match="unknown binding"):
            gitsync.sync_binding("missing-binding")

        _project, binding = _project_binding(last_synced_sha="sha1")
        binding_id = binding.id
        worktree = gitsync.binding_worktree(binding_id)
        (worktree / ".git").mkdir(parents=True)
        db.session.commit()

        def fail_backend(operation, *args, **kwargs):
            raise RuntimeError(f"{operation} backend unavailable")

        monkeypatch.setattr(git_backend, "run", fail_backend)
        with pytest.raises(gitsync.SyncError,
                           match="update backend unavailable"):
            gitsync.sync_binding(binding_id)

        db.session.expunge_all()
        saved = db.session.get(GitBinding, binding_id)
        assert saved.status == "failed"
        assert "update backend unavailable" in saved.last_error
        assert saved.last_synced_sha == "sha1"


def test_binding_auth_https_secret_shapes_and_failures(app):
    with app.app_context():
        store_secret(app, "https-pair", "git", "user:password")
        store_secret(app, "https-token", "git", "token-only")
        base = {"project_id": "p", "name": "src",
                "url": "https://example.invalid/repo.git"}
        assert gitsync._binding_auth(GitBinding(**base)) is None
        ssh_binding = GitBinding(
            **dict(base, url="ssh://git@example.invalid/repo.git",
                   credential_ref="https-pair"))
        assert gitsync._binding_auth(ssh_binding) is None
        pair = GitBinding(**dict(base, credential_ref="https-pair"))
        token = GitBinding(**dict(base, credential_ref="https-token"))
        missing = GitBinding(**dict(base, credential_ref="missing"))
        assert gitsync._binding_auth(pair) == ("user", "password")
        assert gitsync._binding_auth(token) == ("token-only", "")
        with pytest.raises(gitsync.SyncError,
                           match="credential 'missing'"):
            gitsync._binding_auth(missing)


def test_remote_auth_uses_export_credential_without_embedding_secrets(app):
    with app.app_context():
        assert gitsync._remote_auth() is None
        store_secret(app, "export-pair", "git", "user:secret")
        store_secret(app, "export-token", "git", "token")
        settings_mod.update({"git_export_credential_ref": "export-pair"})
        assert gitsync._remote_auth() == ("user", "secret")
        assert gitsync._remote_auth("export-token") == ("token", "")
        with pytest.raises(gitsync.SyncError,
                           match="credential 'missing'"):
            gitsync._remote_auth("missing")


def test_export_serialization_preserves_enum_values_not_member_names():
    assert gitsync._serializable(Outcome.PASSED) == "passed"
    assert gitsync._serializable("already-text") == "already-text"
    assert gitsync._serializable(7) == 7


def test_xml_root_and_suite_details_cover_malformed_and_dynamic_shapes(
        tmp_path):
    valid = tmp_path / "valid.ts"
    valid.write_text("<TestSuiteEntity><name>smoke</name></TestSuiteEntity>",
                     encoding="utf-8")
    malformed = tmp_path / "malformed.ts"
    malformed.write_text("not xml", encoding="utf-8")
    empty = tmp_path / "empty.ts"
    empty.write_text("", encoding="utf-8")
    oversized = tmp_path / "oversized.ts"
    oversized.write_bytes(b"x" * (gitsync._MAX_FILE + 1))

    assert gitsync._xml_root(valid) == ("TestSuiteEntity", None)
    assert gitsync._xml_root(malformed)[1].startswith("malformed: ParseError")
    assert gitsync._xml_root(empty)[1].startswith("malformed:")
    assert gitsync._xml_root(oversized) == (None, "oversized")

    hinted = tmp_path / "hinted.ts"
    hinted.write_text(
        "<TestSuiteEntity><name>Dynamic smoke</name>"
        "<testCaseLink><testCaseId>Test Cases\\one.tc</testCaseId>"
        "</testCaseLink></TestSuiteEntity>", encoding="utf-8")
    dynamic, members, warning = gitsync._suite_xml_details(
        hinted, "TestSuiteEntity", "suite", "")
    assert dynamic is False
    assert members == ["Test Cases/one.tc"]
    assert "name suggests dynamic" in warning

    explicit = tmp_path / "explicit.ts"
    explicit.write_text(
        "<TestSuiteEntity><name>Dynamic smoke</name>"
        "<testCaseRunType>Parameterized</testCaseRunType>"
        "</TestSuiteEntity>", encoding="utf-8")
    assert gitsync._suite_xml_details(
        explicit, "TestSuiteEntity", "suite", "")[:2] == (True, [])
    malformed_details = gitsync._suite_xml_details(
        malformed, "TestSuiteEntity", "suite", "root warning")
    assert "members unparseable" in malformed_details[2]
    assert gitsync._suite_xml_details(valid, "", "suite", "keep") == \
        (False, [], "keep")


def test_discovery_symlink_escape_is_warned_and_not_inventoried(tmp_path):
    base = tmp_path / "checkout"
    outside = tmp_path / "outside"
    (base / "Test Cases").mkdir(parents=True)
    (base / "Profiles").mkdir()
    outside.mkdir()
    (outside / "secret.tc").write_text("case", encoding="utf-8")
    (outside / "secret.glbl").write_text("profile", encoding="utf-8")
    (base / "Test Cases" / "escape.tc").symlink_to(outside / "secret.tc")
    (base / "Profiles" / "escape.glbl").symlink_to(outside / "secret.glbl")
    binding = _namespace(id="b", project_id="p")
    out = {"warnings": [], "profiles": 0}

    cases = gitsync._discover_case_items(
        binding, "sha", base, base, base.resolve(), _namespace, out)
    profiles = gitsync._discover_profile_items(
        binding, "sha", base, base, base.resolve(), _namespace, out)

    assert cases == []
    assert profiles == []
    assert out["profiles"] == 0
    assert "Test Cases/escape.tc: symlink escape skipped" in out["warnings"]
    assert "Profiles/escape.glbl: symlink escape skipped" in out["warnings"]


@pytest.mark.parametrize(("node_id", "raw_path", "framework", "expected"), [
    ("", "tests\\x.py", "pytest", ""),
    ("tests\\test_x.py::test_one", "", "pytest",
     "tests/test_x.py::test_one"),
    ("tests\\test_x.py", "", "pytest-bdd", "tests\\test_x.py"),
    ("features\\login.feature:12", "", "behave",
     "features/login.feature:12"),
    ("features\\login.feature:scenario title", "", "behave",
     "features\\login.feature:scenario title"),
    ("bin\\suite.exe||Suite.Test", "", "gtest",
     "bin/suite.exe||Suite.Test"),
    ("tests\\test_x.py", "tests/test_x.py", "robot",
     "tests/test_x.py"),
    ("Test name with \\ literal", "other/path", "robot",
     "Test name with \\ literal"),
])
def test_canonical_native_node_id_only_normalizes_repository_path_parts(
        node_id, raw_path, framework, expected):
    assert gitsync._canonical_native_node_id(
        node_id, raw_path, framework) == expected


def test_snapshot_suite_path_precedence_and_legacy_normalization():
    def execution(snapshot):
        return _namespace(snapshot=lambda: snapshot)

    selected = execution({"run_config": {
        "suite_path": "Test Suites\\selected.ts"},
        "entries": [{"enabled": True,
                     "case_ref": "Test Cases\\ignored.tc"}]})
    fallback = execution({"run_config": {}, "entries": [
        {"enabled": False, "case_ref": "Test Cases\\disabled.tc"},
        {"enabled": True, "case_ref": "Test Cases\\chosen.tc"}]})
    empty = execution({"run_config": {}, "entries": []})

    assert dispatch._snapshot_suite_path(selected) == \
        "Test Suites/selected.ts"
    assert dispatch._snapshot_suite_path(fallback) == \
        "Test Cases/chosen.tc"
    assert dispatch._snapshot_suite_path(empty) == "Test Suites/suite"


def test_collection_filter_matches_legacy_snapshot_separator_spelling(app):
    with app.app_context():
        project = Project(name="reports")
        db.session.add(project)
        db.session.flush()
        snapshots = []
        for path in ("Test Suites\\main.ts", "Test Suites/main.ts"):
            execution = Execution(
                project_id=project.id, created_by="operator",
                snapshot_json=json.dumps({"source_target": {
                    "binding_id": "binding1", "kind": "collection",
                    "path": path}}))
            db.session.add(execution)
            snapshots.append(execution)
        other = Execution(
            project_id=project.id, created_by="operator",
            snapshot_json=json.dumps({"source_target": {
                "binding_id": "binding1", "kind": "suite",
                "path": "Test Suites/main.ts"}}))
        db.session.add(other)
        db.session.commit()
        admin = User.query.filter_by(username="admin").one()

        from testorchestrator.reporting.queries import (
            collection_key_encode, scoped_executions)
        key = collection_key_encode("binding1", "Test Suites\\main.ts")
        query, _days = scoped_executions(
            admin, {"collection_key": key}, windowed=False)
        matched = {row.id for row in query.all()}

        assert matched == {row.id for row in snapshots}
        bad_query, _days = scoped_executions(
            admin, {"collection_key": "not-a-valid-key"}, windowed=False)
        assert bad_query.all() == []


def test_release_scope_matches_mixed_separator_execution_identity():
    from testorchestrator.portal.routes import (
        _latest_release_executions_by_config, _release_scope_rows)

    execution = _namespace(
        outcome=_namespace(value="passed"),
        snapshot=lambda: {
            "run_config": {},
            "source_target": {"path": "Test Suites/main.ts",
                              "kind": "suite", "binding_id": "b"}})
    latest = _latest_release_executions_by_config([execution])
    legacy_item = _namespace(source_item_id="",
                             path="Test Suites\\main.ts")
    rows, unexecuted, unavailable = _release_scope_rows([legacy_item], latest)

    assert (unexecuted, unavailable) == (0, 0)
    assert rows[0]["state"] == "passed"
    assert rows[0]["latest"] is execution


def _configure_export_repo(tmp_path):
    settings_mod.update({"git_export_repo": str(tmp_path / "export-repo")})


def test_export_execution_skips_unexportable_missing_and_unavailable_files(
        app, tmp_path):
    with app.app_context():
        _configure_export_repo(tmp_path)
        project, binding = _project_binding()
        db.session.commit()
        execution = _suite_execution(binding)
        missing_report = tmp_path / "missing-report"
        execution.report_dir = str(missing_report)
        db.session.add_all([
            Artifact(execution_id=execution.id, kind="har",
                     rel_path="capture.har", sha256="0" * 64,
                     size=1, mime="application/json"),
            Artifact(execution_id=execution.id, kind="junit",
                     rel_path="missing.xml", sha256="1" * 64,
                     size=1, mime="text/xml"),
        ])
        db.session.commit()

        result = gitsync.export_execution(execution)

        exported = Path(result["path"])
        assert result["commit"]
        assert (exported / "snapshot.json").is_file()
        assert not (exported / "evidence").exists()
        reporting = json.loads((exported / "reporting.json").read_text())
        assert [row["kind"] for row in reporting["artifacts"]] == [
            "har", "junit"]


def test_export_execution_checksum_mismatch_removes_bad_copy(app, tmp_path):
    with app.app_context():
        _configure_export_repo(tmp_path)
        project, binding = _project_binding()
        db.session.commit()
        execution = _suite_execution(binding)
        report = tmp_path / "report"
        report.mkdir()
        payload = report / "result.xml"
        payload.write_text("<testsuite/>", encoding="utf-8")
        execution.report_dir = str(report)
        db.session.add(Artifact(
            execution_id=execution.id, kind="junit", rel_path="result.xml",
            sha256="0" * 64, size=payload.stat().st_size, mime="text/xml"))
        db.session.commit()

        with pytest.raises(gitsync.SyncError, match="checksum mismatch"):
            gitsync.export_execution(execution)

        copied = (Path(gitsync._export_repo()) / gitsync.EXPORT_ROOT /
                  "projects" / execution.project_id / "executions" /
                  execution.id / "evidence" / "junit" / "result.xml")
        assert not copied.exists()


def test_export_execution_copies_integrity_verified_whitelisted_evidence(
        app, tmp_path):
    with app.app_context():
        _configure_export_repo(tmp_path)
        project, binding = _project_binding()
        db.session.commit()
        execution = _suite_execution(binding)
        report = tmp_path / "report"
        nested = report / "nested"
        nested.mkdir(parents=True)
        payload = nested / "result.xml"
        payload.write_text("<testsuite/>", encoding="utf-8")
        execution.report_dir = str(report)
        db.session.add(Artifact(
            execution_id=execution.id, kind="junit",
            rel_path="nested/result.xml", sha256=sha256_file(payload),
            size=payload.stat().st_size, mime="text/xml"))
        db.session.commit()

        result = gitsync.export_execution(execution)

        copied = (Path(result["path"]) / "evidence" / "junit" /
                  "result.xml")
        assert copied.read_text(encoding="utf-8") == "<testsuite/>"


def test_copy_report_assets_covers_empty_missing_and_nested_report_trees(
        tmp_path):
    destination = tmp_path / "dest"
    empty = _namespace(report_dir="")
    gitsync._copy_report_assets(empty, destination)
    missing = _namespace(report_dir=str(tmp_path / "missing"))
    gitsync._copy_report_assets(missing, destination)
    assert not destination.exists()

    report = tmp_path / "report"
    (report / "nested").mkdir(parents=True)
    (report / "nested" / "result.xml").write_text("xml", encoding="utf-8")
    (report / "run.log").write_text("log", encoding="utf-8")
    source = _namespace(report_dir=str(report))
    gitsync._copy_report_assets(source, destination)
    assert (destination / "report" / "nested" /
            "result.xml").read_text() == "xml"
    assert (destination / "report" / "run.log").read_text() == "log"


def _publishable_execution(binding):
    suite = Suite(project_id=binding.project_id, name="publish-suite")
    db.session.add(suite)
    db.session.flush()
    execution = dispatch.create_execution(
        "operator", suite=suite, binding=binding,
        source_sha=binding.last_synced_sha or "sha1")
    return execution


def test_publish_locked_refuses_unknown_deleting_and_unbound_executions(app):
    with app.app_context():
        assert gitsync._publish_report_locked("missing") == {
            "error": "unknown execution"}
        _project, binding = _project_binding()
        db.session.commit()
        deleting = _publishable_execution(binding)
        deleting.deletion_status = "pending"
        unbound = _publishable_execution(binding)
        unbound.binding_id = None
        db.session.commit()

        assert gitsync._publish_report_locked(deleting.id) == {
            "error": "deletion requested — publication blocked"}
        assert gitsync._publish_report_locked(unbound.id) == {
            "error": gitsync.NO_SOURCE_BINDING}
        db.session.refresh(unbound)
        assert unbound.report_pub_status == "failed"
        assert unbound.report_pub_error == gitsync.NO_SOURCE_BINDING


def test_publish_push_failure_preserves_execution_and_records_error(
        app, tmp_path, monkeypatch):
    with app.app_context():
        _project, binding = _project_binding(
            url="https://example.invalid/repo.git", report_writable=True,
            ref="main")
        db.session.commit()
        execution = _publishable_execution(binding)
        report = tmp_path / "publish-report"
        report.mkdir()
        (report / "result.xml").write_text("xml", encoding="utf-8")
        execution.report_dir = str(report)
        db.session.commit()
        calls = []

        def fake_git(operation, *args, **kwargs):
            calls.append(operation)
            if operation == "clone":
                worktree = Path(args[1])
                (worktree / ".git").mkdir(parents=True)
                return None
            if operation == "commit_all":
                return "c" * 40
            if operation == "push":
                raise RuntimeError("push denied")
            return None

        monkeypatch.setattr(git_backend, "run", fake_git)
        result = gitsync._publish_report_inner(execution, binding)

        assert result == {"error": "push denied"}
        assert calls == ["clone", "commit_all", "push"]
        db.session.refresh(execution)
        assert execution.report_pub_status == "failed"
        assert execution.report_pub_error.startswith("push failed: push denied")
        assert execution.state.value == "queued"
        worktree = gitsync._pub_worktree(binding.id, execution.id)
        assert (worktree / gitsync._report_dir(execution) /
                "report" / "result.xml").is_file()


def test_delete_report_unknown_unpublished_and_guarded_mismatch(
        app, tmp_path, monkeypatch):
    with app.app_context():
        assert gitsync.delete_report("missing") == {
            "error": "unknown execution"}
        _project, binding = _project_binding()
        db.session.commit()
        unpublished = _publishable_execution(binding)
        unpublished_id = unpublished.id
        report_dir = str(tmp_path / "local-report")
        workspace = str(tmp_path / "workspace")
        unpublished.report_dir = report_dir
        unpublished.workspace_path = workspace
        removed = []
        monkeypatch.setattr(
            "testorchestrator.evidence.remove_owned",
            lambda eid, rd, wp: removed.append((eid, rd, wp)))

        assert gitsync.delete_report(unpublished_id) == {
            "removed": True, "absent": True}
        assert db.session.get(Execution, unpublished_id) is None
        assert removed == [(unpublished_id, report_dir, workspace)]

        unbound = _publishable_execution(binding)
        unbound.binding_id = None
        unbound.report_pub_dir = "TestOrchestrator/Reports/x"
        mismatch = _publishable_execution(binding)
        mismatch.report_pub_dir = "other/location"
        db.session.commit()

        assert gitsync.delete_report(unbound.id) == {
            "error": gitsync.NO_SOURCE_BINDING}
        assert gitsync.delete_report(mismatch.id) == {"error": "dir mismatch"}
        assert db.session.get(Execution, unbound.id).deletion_status == \
            "failed"
        assert db.session.get(Execution, mismatch.id).deletion_status == \
            "failed"


def test_delete_report_commit_push_success_and_clone_failure(
        app, tmp_path, monkeypatch):
    with app.app_context():
        _project, binding = _project_binding(
            url="https://example.invalid/repo.git", ref="main",
            report_writable=True)
        db.session.commit()
        execution = _publishable_execution(binding)
        execution.report_pub_dir = gitsync._report_dir(execution)
        execution.report_pub_branch = "main"
        db.session.commit()
        calls = []
        removed = []
        monkeypatch.setattr(
            "testorchestrator.evidence.remove_owned",
            lambda eid, rd, wp: removed.append(eid))

        def fake_git(operation, *args, **kwargs):
            calls.append(operation)
            if operation == "clone":
                worktree = Path(args[1])
                target = worktree / execution.report_pub_dir
                target.mkdir(parents=True)
                (target / "manifest.json").write_text("{}")
                (worktree / ".git").mkdir()
                return None
            if operation == "commit_all":
                return "d" * 40
            return None

        monkeypatch.setattr(git_backend, "run", fake_git)
        execution_id = execution.id
        assert gitsync.delete_report(execution_id) == {"removed": True}
        assert calls == ["clone", "commit_all", "push"]
        assert db.session.get(Execution, execution_id) is None
        assert removed == [execution_id]

        failing = _publishable_execution(binding)
        failing.report_pub_dir = gitsync._report_dir(failing)
        db.session.commit()

        def failing_clone(operation, *args, **kwargs):
            raise RuntimeError("clone unavailable")

        monkeypatch.setattr(git_backend, "run", failing_clone)
        assert gitsync.delete_report(failing.id) == {
            "error": "clone unavailable"}
        db.session.refresh(failing)
        assert failing.deletion_status == "failed"
        assert failing.deletion_error == "clone unavailable"


def test_parse_collection_detail_canonicalizes_members_and_rejects_bad_xml(
        tmp_path):
    malformed = tmp_path / "malformed.tsc"
    malformed.write_text("<TestSuiteCollectionEntity>", encoding="utf-8")
    wrong = tmp_path / "wrong.tsc"
    wrong.write_text("<TestSuiteEntity/>", encoding="utf-8")
    valid = tmp_path / "valid.tsc"
    valid.write_text(
        "<TestSuiteCollectionEntity>"
        "<executionMode>Parallel</executionMode>"
        "<delayBetweenInstances>5</delayBetweenInstances>"
        "<maxConcurrentInstances>2</maxConcurrentInstances>"
        "<TestSuiteRunConfigurations>"
        "<TestSuiteRunConfiguration>"
        "<testSuiteEntity>Test Suites\\smoke\\main.ts</testSuiteEntity>"
        "<runEnabled>true</runEnabled>"
        "<profileName>default</profileName>"
        "<runConfigurationId>firefox</runConfigurationId>"
        "<runWith>Firefox</runWith>"
        "</TestSuiteRunConfiguration>"
        "<TestSuiteRunConfiguration>"
        "<runEnabled>false</runEnabled>"
        "</TestSuiteRunConfiguration>"
        "</TestSuiteRunConfigurations>"
        "</TestSuiteCollectionEntity>", encoding="utf-8")

    assert gitsync.parse_collection_detail(malformed) is None
    assert gitsync.parse_collection_detail(wrong) is None
    parsed = gitsync.parse_collection_detail(valid)
    assert parsed["executionMode"] == "Parallel"
    assert parsed["delayBetweenInstances"] == "5"
    assert parsed["maxConcurrentInstances"] == "2"
    assert parsed["members"] == [{
        "ref": "Test Suites/smoke/main.ts",
        "runEnabled": "true",
        "profileName": "default",
        "runConfigurationId": "firefox",
        "runWith": "Firefox",
    }]


def test_export_repo_requires_configuration(app):
    with app.app_context():
        settings_mod.update({"git_export_repo": ""})
        with pytest.raises(gitsync.NotConfigured,
                           match="git_export_repo is not configured"):
            gitsync._export_repo()


def test_katalon_project_root_rejects_missing_and_multiple_projects(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(gitsync.SyncError, match="no Katalon .prj file"):
        gitsync._katalon_project_root(empty)

    (tmp_path / "one").mkdir()
    (tmp_path / "two").mkdir()
    (tmp_path / "one" / "a.prj").write_text("x", encoding="utf-8")
    (tmp_path / "two" / "b.prj").write_text("x", encoding="utf-8")
    with pytest.raises(gitsync.SyncError, match="multiple .prj files"):
        gitsync._katalon_project_root(tmp_path)


def test_apply_removal_policy_preserves_referenced_and_deletes_unreferenced(
        app):
    from testorchestrator.execution import (Collection, CollectionEntry,
                                            DiscoveredItem)
    with app.app_context():
        project, binding = _project_binding()
        db.session.commit()
        referenced = DiscoveredItem(
            binding_id=binding.id, project_id=project.id, sha="sha1",
            kind="suite", path="Test Suites/kept.ts", name="kept")
        unreferenced = DiscoveredItem(
            binding_id=binding.id, project_id=project.id, sha="sha1",
            kind="suite", path="Test Suites/dropped.ts", name="dropped")
        db.session.add_all([referenced, unreferenced])
        db.session.flush()
        collection = Collection(project_id=project.id, name="regression")
        db.session.add(collection)
        db.session.flush()
        db.session.add(CollectionEntry(
            collection_id=collection.id, order=0,
            repo_item_id=referenced.id))
        db.session.commit()
        referenced_id = referenced.id
        unreferenced_id = unreferenced.id
        sha = "f" * 40

        out = gitsync._apply_removal_policy(
            [referenced, unreferenced], sha)
        db.session.commit()

        assert out == {"preserved": 1, "deleted": 1}
        survivor = db.session.get(DiscoveredItem, referenced_id)
        assert survivor.selectable is False
        assert survivor.warnings.count("removed-from-source@") == 1
        assert f"removed-from-source@{sha[:12]}" in survivor.warnings
        assert db.session.get(DiscoveredItem, unreferenced_id) is None

        # Re-application is idempotent — the marker is not duplicated.
        again = gitsync._apply_removal_policy([survivor], sha)
        db.session.commit()
        assert again == {"preserved": 1, "deleted": 0}
        assert survivor.warnings.count("removed-from-source@") == 1
        # The collection entry itself is never removed.
        assert CollectionEntry.query.filter_by(
            repo_item_id=referenced_id).count() == 1


def _write_katalon_project(root):
    (root / "Test Cases" / "smoke").mkdir(parents=True)
    (root / "Test Suites").mkdir(parents=True)
    (root / "Profiles").mkdir(parents=True)
    (root / "P.prj").write_text("<ProjectEntity/>", encoding="utf-8")
    (root / "Test Cases" / "smoke" / "case1.tc").write_text(
        "<TestCaseEntity/>", encoding="utf-8")
    (root / "Test Suites" / "main.ts").write_text(
        "<TestSuiteEntity/>", encoding="utf-8")
    (root / "Profiles" / "default.glbl").write_text(
        "<GlobalVariableEntity/>", encoding="utf-8")


def test_discover_project_subdirectory_reconciliation_and_stale_skip(
        app, tmp_path):
    from testorchestrator.execution import DiscoveredItem
    worktree = tmp_path / "wt"
    sub = worktree / "sub"
    _write_katalon_project(sub)
    with app.app_context():
        _project, binding = _project_binding(
            worktree_path=str(worktree), subdirectory="sub\\",
            last_synced_sha="sha1", status="synced")
        db.session.commit()

        first = gitsync.discover_project(binding)
        assert first["cases"] == 1
        assert first["added"] >= 3
        assert "stale_skip" not in first
        db.session.refresh(binding)
        assert binding.discovered_sha == "sha1"
        assert binding.project_root == "."

        # A vanished, unreferenced item is deleted and reported honestly.
        (sub / "Test Cases" / "smoke" / "case1.tc").unlink()
        binding.last_synced_sha = "sha2"
        db.session.commit()
        second = gitsync.discover_project(binding)
        assert second["cases"] == 0
        assert second["removed_deleted"] == 1
        assert second["removed_preserved"] == 0
        assert any("no longer exist" in warning
                   for warning in second["warnings"])
        assert DiscoveredItem.query.filter_by(
            binding_id=binding.id, kind="case").count() == 0

        # A discovery for an older SHA never overwrites newer inventory.
        third = gitsync.discover_project(binding, sha="sha1")
        assert third["stale_skip"] is True
        db.session.refresh(binding)
        assert binding.discovered_sha == "sha2"
        assert binding.discovery_status == "ok"


def test_discover_suite_items_warns_escape_malformed_and_reads_collection(
        tmp_path):
    base = tmp_path / "checkout"
    (base / "Test Suites").mkdir(parents=True)
    outside = tmp_path / "outside.ts"
    outside.write_text("<TestSuiteEntity/>", encoding="utf-8")
    (base / "Test Suites" / "escape.ts").symlink_to(outside)
    (base / "Test Suites" / "broken.ts").write_text(
        "not xml", encoding="utf-8")
    (base / "Test Suites" / "chain.tsc").write_text(
        "<TestSuiteCollectionEntity><TestSuiteRunConfigurations>"
        "<TestSuiteRunConfiguration>"
        "<testSuiteEntity>Test Suites\\main.ts</testSuiteEntity>"
        "</TestSuiteRunConfiguration>"
        "</TestSuiteRunConfigurations>"
        "</TestSuiteCollectionEntity>", encoding="utf-8")
    binding = _namespace(id="b", project_id="p")
    out = {"warnings": [], "suites": 0, "collections": 0}

    items = gitsync._discover_suite_items(
        binding, "sha", base, base, base.resolve(), _namespace, out)

    by_name = {item.name: item for item in items}
    assert "escape" not in by_name
    assert "Test Suites/escape.ts: symlink escape skipped" in out["warnings"]
    assert any(warning.startswith("Test Suites/broken.ts: malformed")
               for warning in out["warnings"])
    assert by_name["chain"].kind == "collection"
    assert json.loads(by_name["chain"].members_json) == [
        "Test Suites/main.ts"]
    assert out["collections"] == 1
    assert out["suites"] == 1   # malformed XML still inventories as a suite


def _framework_project(binding, project, framework="pytest"):
    from testorchestrator.execution import FrameworkProject
    fp = FrameworkProject(name="area", framework=framework,
                          binding_id=binding.id, project_id=project.id)
    db.session.add(fp)
    db.session.commit()
    return fp


def test_sync_framework_project_warning_without_items_marks_failed(
        app, tmp_path, monkeypatch):
    from testorchestrator.discovery.base import Result
    with app.app_context():
        project, binding = _project_binding(
            worktree_path=str(tmp_path), last_synced_sha="sha1")
        db.session.commit()
        fp = _framework_project(binding, project)

        def warning_only(_fp, _binding):
            result = Result()
            result.warnings.append("project root escapes the checkout")
            return result

        monkeypatch.setattr("testorchestrator.discovery.discover",
                            warning_only)
        out = gitsync.sync_framework_project(fp, binding)

        assert out["error"] == "project root escapes the checkout"
        db.session.refresh(fp)
        assert fp.discovery_status == "failed"
        assert fp.discovery_error == "project root escapes the checkout"
        assert json.loads(fp.discovery_warnings_json) == [
            "project root escapes the checkout"]


def test_sync_framework_project_reconciles_kept_added_and_removed_items(
        app, tmp_path, monkeypatch):
    from testorchestrator.discovery.base import Item, Result
    from testorchestrator.execution import (Collection, CollectionEntry,
                                            DiscoveredItem)
    with app.app_context():
        project, binding = _project_binding(
            worktree_path=str(tmp_path), last_synced_sha="sha1")
        db.session.commit()
        fp = _framework_project(binding, project)

        def suite_item(path):
            return Item(kind="suite", path=path,
                        name=path.rsplit("/", 1)[-1], parent="tests")

        def result_paths(paths):
            result = Result()
            result.items = [suite_item(path) for path in paths]
            return result

        monkeypatch.setattr(
            "testorchestrator.discovery.discover",
            lambda _fp, _binding: result_paths(["tests/a.py", "tests/b.py"]))
        first = gitsync.sync_framework_project(fp, binding)
        assert first["added"] == 2
        assert first["kept"] == 0

        rows = {row.path: row for row in DiscoveredItem.query.filter_by(
            framework_project_id=fp.id)}
        row_a_id = rows["tests/a.py"].id
        collection = Collection(project_id=project.id, name="nightly")
        db.session.add(collection)
        db.session.flush()
        db.session.add(CollectionEntry(
            collection_id=collection.id, order=0,
            repo_item_id=rows["tests/b.py"].id))
        db.session.commit()

        monkeypatch.setattr(
            "testorchestrator.discovery.discover",
            lambda _fp, _binding: result_paths(["tests/a.py", "tests/c.py"]))
        second = gitsync.sync_framework_project(fp, binding)

        assert second["kept"] == 1
        assert second["added"] == 1
        assert second["removed"] == 1
        assert second["removed_preserved"] == 1
        assert second["removed_deleted"] == 0
        assert any("no longer exist" in warning
                   for warning in second["warnings"])
        rows = {row.path: row for row in DiscoveredItem.query.filter_by(
            framework_project_id=fp.id)}
        # Unchanged rows keep their identity so references survive.
        assert rows["tests/a.py"].id == row_a_id
        # The collection-referenced removal is preserved non-selectable.
        assert rows["tests/b.py"].selectable is False
        assert "removed-from-source@" in rows["tests/b.py"].warnings
        db.session.refresh(fp)
        assert fp.discovery_status == "ok"


def test_collection_filter_empty_key_leaves_query_unfiltered(app):
    with app.app_context():
        project = Project(name="unfiltered")
        db.session.add(project)
        db.session.flush()
        execution = Execution(
            project_id=project.id, created_by="operator",
            snapshot_json=json.dumps({"source_target": {
                "binding_id": "binding1", "kind": "collection",
                "path": "Test Suites/main.ts"}}))
        db.session.add(execution)
        db.session.commit()
        admin = User.query.filter_by(username="admin").one()

        from testorchestrator.reporting.queries import scoped_executions
        for filters in ({}, {"collection_key": ""},
                        {"collection_key": "   "}):
            query, _days = scoped_executions(admin, filters, windowed=False)
            assert execution.id in {row.id for row in query.all()}


def test_export_execution_skips_exportable_artifacts_without_report_dir(
        app, tmp_path):
    with app.app_context():
        _configure_export_repo(tmp_path)
        _project, binding = _project_binding()
        db.session.commit()
        execution = _suite_execution(binding)
        execution.report_dir = ""
        db.session.add(Artifact(
            execution_id=execution.id, kind="junit", rel_path="result.xml",
            sha256="0" * 64, size=1, mime="text/xml"))
        db.session.commit()

        result = gitsync.export_execution(execution)

        exported = Path(result["path"])
        assert not (exported / "evidence").exists()
        reporting = json.loads((exported / "reporting.json").read_text())
        assert [row["kind"] for row in reporting["artifacts"]] == ["junit"]


def test_canonical_native_node_id_gtest_without_separator_stays_literal():
    assert gitsync._canonical_native_node_id(
        "bin\\suite.exe", "", "gtest") == "bin\\suite.exe"


def test_publish_report_public_entry_success_skip_and_destination_refusals(
        app, tmp_path, monkeypatch):
    with app.app_context():
        _project, binding = _project_binding(
            url="https://example.invalid/repo.git", report_writable=True,
            ref="main")
        db.session.commit()
        execution = _publishable_execution(binding)
        report = tmp_path / "pub-report"
        report.mkdir()
        (report / "result.xml").write_text("xml", encoding="utf-8")
        execution.report_dir = str(report)
        db.session.commit()
        operations = []

        def fake_git(operation, *args, **kwargs):
            operations.append(operation)
            if operation == "clone":
                (Path(args[1]) / ".git").mkdir(parents=True)
                return None
            if operation == "commit_all":
                return "e" * 40
            return None

        monkeypatch.setattr(git_backend, "run", fake_git)
        result = gitsync.publish_report(execution.id)

        assert result == {"published": True, "sha": "e" * 40}
        db.session.refresh(execution)
        assert execution.report_pub_status == "published"
        assert execution.report_pub_sha == "e" * 40
        assert execution.report_pub_branch == "main"
        assert execution.report_pub_repo == binding.url
        assert execution.report_pub_error == ""

        # Unchanged content is idempotent — no second push, and the
        # existing worktree is updated rather than re-cloned.
        operations.clear()
        again = gitsync.publish_report(execution.id)
        assert again == {"published": True, "skipped": True}
        assert "update" in operations
        assert "clone" not in operations
        assert "push" not in operations

        binding.ref = "refs/tags/v1"
        db.session.commit()
        tagged = _publishable_execution(binding)
        assert gitsync.publish_report(tagged.id) == {
            "error": "invalid branch"}
        db.session.refresh(tagged)
        assert tagged.report_pub_error == \
            "destination must be a named branch"

        binding.ref = "main"
        binding.report_writable = False
        db.session.commit()
        opted_out = _publishable_execution(binding)
        assert gitsync.publish_report(opted_out.id) == {
            "error": "unconfigured"}
        db.session.refresh(opted_out)
        assert "not enabled for report write-back" in \
            opted_out.report_pub_error
