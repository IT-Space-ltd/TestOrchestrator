"""Behavioral coverage for specification copy-engine dependency decisions."""

from types import SimpleNamespace

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm import copy_engine
from testorchestrator.tm.attachment_models import (
    AttachmentValidationError)
from testorchestrator.tm.copy_models import TMCopyItem, TMCopyRun
from testorchestrator.tm.link_models import (
    LINK_ACTIVE, LINK_BROKEN, TMObjectLink, TMProjectLink)
from testorchestrator.tm.models import (
    TMCaseRelationType, TMCaseVersionKeyword, TMCustomField,
    TMCustomFieldProject, TMCustomFieldValue, TMKeyword, TMMainStatus,
    TMProject, TMProjectMember, TMProjectStatus, TMReqCaseLink,
    TMRequirement, TMRequirementKeyword, TMRequirementSpecification,
    TMRequirementVersion, TMStep, TMSuite, TMTestCase, TMTestCaseRelation,
    TMTestCaseVersion, tm_set_setting)
from testorchestrator.tm.storage_svc import TMStorageError, TMStorageObjectMissing
from testorchestrator.tm.template_models import TMTextTemplate


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _project(code, name, status=TMProjectStatus.ACTIVE, **overrides):
    values = dict(code=code, name=name, owner="admin", created_by="admin",
                  status=status)
    values.update(overrides)
    row = TMProject(**values)
    db.session.add(row)
    db.session.flush()
    return row


def _suite(project, name, parent_id=None, order=0, **overrides):
    values = dict(project_id=project.id, parent_id=parent_id, name=name,
                  description=f"{name} description", details="", order=order)
    values.update(overrides)
    row = TMSuite(**values)
    db.session.add(row)
    db.session.flush()
    return row


def _case(project, title="Copy case", suite_id=None,
          status=TMMainStatus.APPROVED, versions=1, current_version=None,
          **overrides):
    values = dict(project_id=project.id, suite_id=suite_id, status=status,
                  owner="author", created_by="author",
                  current_version=(current_version if current_version is not None
                                   else versions))
    values.update(overrides)
    row = TMTestCase(**values)
    row.identifier = project.next_identifier("TC")
    db.session.add(row)
    db.session.flush()
    version_rows = []
    for number in range(1, versions + 1):
        version = TMTestCaseVersion(
            case_id=row.id, version=number,
            title=title if number == versions else f"{title} v{number}",
            summary="summary", preconditions="pre", postconditions="post",
            author="author", change_note=f"note {number}")
        db.session.add(version)
        db.session.flush()
        db.session.add(TMStep(version_id=version.id, order=0,
                              action="action", expected="expected"))
        version_rows.append(version)
    db.session.flush()
    return row, version_rows


def _requirement(project, title="Covered requirement", spec=None):
    if spec is None:
        spec = TMRequirementSpecification(
            project_id=project.id, title=f"{project.code} specification",
            created_by="admin")
        db.session.add(spec)
        db.session.flush()
    row = TMRequirement(project_id=project.id, specification_id=spec.id,
                        status="valid", owner="admin", created_by="admin",
                        current_version=1)
    row.identifier = project.next_identifier("REQ")
    db.session.add(row)
    db.session.flush()
    version = TMRequirementVersion(
        requirement_id=row.id, version=1, title=title, description="",
        author="admin", change_note="created")
    db.session.add(version)
    db.session.flush()
    return row, version


def _copy_options(**overrides):
    values = {
        "target_suite_id": "", "include_cases": "1", "status_filter": "",
        "keyword_filter": "", "wrapper_suite": "0", "keep_origin": "1",
        "version_mode": "latest", "status_mode": "keep",
        "keep_original_author": "0", "copy_attachments": "1",
        "keyword_missing": "create", "enable_custom_fields": "0",
        "already_copied": "reuse", "name_conflict": "suffix",
        "invalid_policy": "atomic", "match_links_by_title": "0",
        "copy_automation_links": "0", "copy_templates": "0",
    }
    values.update(overrides)
    return values


def _planner(user, source, target, suite_ids=None, case_ids=None, **overrides):
    return copy_engine.SpecCopyPlanner(
        user, source, target, suite_ids or [], case_ids or [],
        _copy_options(**overrides), None)


def _admin():
    return User.query.filter_by(username="admin").one()


def _run(source, target, user):
    row = TMCopyRun(source_project_id=source.id, target_project_id=target.id,
                    content_mode="specification", status="running",
                    created_by=user.username, created_by_id=user.id)
    db.session.add(row)
    db.session.flush()
    return row


def test_copy_configuration_name_resolution_and_target_keys(app):
    with app.app_context():
        tm_set_setting("copy.default_name_conflict", "not-a-rule")
        assert copy_engine._configured_name_conflict() == "suffix"
        tm_set_setting("copy.default_name_conflict", "allow")
        assert copy_engine._configured_name_conflict() == "allow"
        tm_set_setting("copy.max_objects", "not-a-number")
        assert copy_engine._copy_max_objects() == 10000
        tm_set_setting("copy.max_objects", "0")
        assert copy_engine._copy_max_objects() == 1

        taken = {"Name", "Name (copy)", "Name (copy 2)"}
        assert copy_engine._resolve_name("Fresh", taken, "skip") == (
            "Fresh", False, False)
        assert copy_engine._resolve_name("Name", taken, "allow") == (
            "Name", True, False)
        assert copy_engine._resolve_name("Name", taken, "suffix") == (
            "Name (copy 3)", True, False)
        assert copy_engine._resolve_name("Name", taken, "skip") == (
            "Name", True, True)

        reserved = {"root": {"Reserved"}}
        assert copy_engine._taken_suite_names("project", "root", reserved) == {
            "Reserved"}
        project = _project("CCE", "Copy coverage")
        _suite(project, "Existing root")
        assert copy_engine._taken_suite_names(project.id, "root", {}) == {
            "Existing root"}
        assert copy_engine._target_key_for_suite(
            {"outcome": "copied", "key": "suite:1"}) == "planned:suite:1"
        assert copy_engine._target_key_for_suite(
            {"outcome": "reused", "existing_target_id": "abc"}) == "existing:abc"
        assert copy_engine._target_key_for_suite({"outcome": "skipped"}) is None


def test_attachment_copy_classification_reports_every_refusal_reason(
        app, monkeypatch):
    row = SimpleNamespace(id="att1", project_id="project", file_state="stored",
                          size_bytes=10, content_type="text/plain")
    events = []
    monkeypatch.setattr(copy_engine, "emit_operational",
                        lambda *args, **kwargs: events.append((args, kwargs)))
    with app.app_context():
        assert copy_engine._attachment_copy_outcome(row, False, 100) == (
            "dropped", "attachments disabled for this copy")

        monkeypatch.setattr(copy_engine, "object_exists", lambda *_: True)
        row.file_state = "pruned"
        assert copy_engine._attachment_copy_outcome(row, True, 100) == (
            "dropped", "stored file is missing")
        row.file_state = "stored"
        monkeypatch.setattr(copy_engine, "object_exists", lambda *_: False)
        assert copy_engine._attachment_copy_outcome(row, True, 100) == (
            "dropped", "stored file is missing")

        def invalid_reference(*_):
            raise AttachmentValidationError("bad reference")
        monkeypatch.setattr(copy_engine, "object_exists", invalid_reference)
        assert copy_engine._attachment_copy_outcome(row, True, 100) == (
            "dropped", "stored file reference is invalid")

        def missing_object(*_):
            raise TMStorageObjectMissing("missing")
        monkeypatch.setattr(copy_engine, "object_exists", missing_object)
        assert copy_engine._attachment_copy_outcome(row, True, 100) == (
            "dropped", "stored file is missing")

        def unavailable(*_):
            raise TMStorageError("backend offline")
        monkeypatch.setattr(copy_engine, "object_exists", unavailable)
        outcome, note = copy_engine._attachment_copy_outcome(row, True, 100)
        assert outcome == "dropped"
        assert "backend offline" in note
        assert events
        assert events[-1][1]["severity"] == "error"

        monkeypatch.setattr(copy_engine, "object_exists", lambda *_: True)
        row.size_bytes = 101
        assert copy_engine._attachment_copy_outcome(row, True, 100) == (
            "dropped", "file exceeds the target attachment size limit")
        row.size_bytes = 10
        monkeypatch.setattr(copy_engine, "type_is_allowed", lambda *_: False)
        assert copy_engine._attachment_copy_outcome(row, True, 100) == (
            "dropped",
            "file type is not allowed by the target attachment settings")
        monkeypatch.setattr(copy_engine, "type_is_allowed", lambda *_: True)
        assert copy_engine._attachment_copy_outcome(row, True, 100) == (
            "copied", "")


def test_custom_field_copy_classification_preserves_validation_and_enablement():
    target = SimpleNamespace(opt_custom_fields=True)
    value = SimpleNamespace(value="abc")
    field = SimpleNamespace(id="field1", retired=False, applies_to="case",
                            type="text", label="Field", validation_pattern="",
                            min_length=None, max_length=None, min_value="",
                            max_value="", options="")
    assert copy_engine._custom_field_copy_outcome(
        field, value, "case", SimpleNamespace(opt_custom_fields=False),
        set(), True) == ("dropped", "custom fields are disabled in the target project")
    assert copy_engine._custom_field_copy_outcome(
        None, value, "case", target, set(), True) == (
        "dropped", "custom field no longer exists or is retired")
    field.retired = True
    assert copy_engine._custom_field_copy_outcome(
        field, value, "case", target, set(), True)[0] == "dropped"
    field.retired = False
    assert copy_engine._custom_field_copy_outcome(
        field, value, "suite", target, set(), True) == (
        "dropped", "custom field does not apply to this object type")
    assert copy_engine._custom_field_copy_outcome(
        field, value, "case", target, set(), False) == (
        "dropped", "custom field is not enabled in the target project")
    field.type = "number"
    outcome, note = copy_engine._custom_field_copy_outcome(
        field, value, "case", target, {"field1"}, True)
    assert outcome == "dropped"
    assert note
    field.type = "text"
    assert copy_engine._custom_field_copy_outcome(
        field, value, "case", target, set(), True) == (
        "copied", "custom field will be enabled in the target project")
    assert copy_engine._custom_field_copy_outcome(
        field, value, "case", target, {"field1"}, True) == ("copied", "")


def test_keyword_copy_classification_and_missing_keyword_dependencies(app):
    with app.app_context():
        source = _project("KWS", "Keyword source")
        target = _project("KWT", "Keyword target")
        source_keyword = TMKeyword(project_id=source.id, name="smoke",
                                   description="source smoke")
        db.session.add(source_keyword)
        db.session.flush()

        assert copy_engine._keyword_copy_outcome(
            source_keyword, target, "drop", {}) == (
            "dropped", "missing keywords are dropped by option")
        state = {}
        assert copy_engine._keyword_copy_outcome(
            source_keyword, target, "create", state) == (
            "copied", "missing keyword will be created in target")
        assert state == {"smoke": True}
        assert copy_engine._keyword_copy_outcome(
            source_keyword, target, "drop", state) == (
            "reused", "created earlier in this copy run")
        db.session.add(TMKeyword(project_id=target.id, name="smoke"))
        db.session.flush()
        assert copy_engine._keyword_copy_outcome(
            source_keyword, target, "drop", {}) == (
            "reused", "matched by name in target")

        missing_link = SimpleNamespace(keyword_id="missing-keyword")
        missing = copy_engine._missing_keyword_dependency(missing_link)
        assert missing["outcome"] == "dropped"
        assert missing["note"] == "source keyword no longer exists"
        valid_link = SimpleNamespace(keyword_id=source_keyword.id)
        deps = copy_engine._keyword_dependencies_for_links(
            [missing_link, valid_link], target, "create", {})
        assert [dep["outcome"] for dep in deps] == ["dropped", "reused"]
        assert deps[1]["keyword_description"] == "source smoke"


def test_requirement_title_matching_and_coverage_dependency_classification(app):
    with app.app_context():
        source = _project("CVS", "Coverage source")
        target = _project("CVT", "Coverage target")
        source_req, _version = _requirement(source, "Shared title")

        assert copy_engine._exact_title_requirement_match(source_req, source) == (
            source_req, "")
        assert copy_engine._coverage_copy_target(
            source_req, target, False) == (
            None, "links outside the copied object set are dropped by option")
        assert copy_engine._coverage_copy_target(
            source_req, target, True) == (
            None, "no exact-title requirement match in target")

        target_req, _target_version = _requirement(target, "Shared title")
        assert copy_engine._exact_title_requirement_match(
            source_req, target) == (target_req, "")
        copied = copy_engine._coverage_link_dependency(source_req, target_req, "")
        assert copied["outcome"] == "copied"
        assert copied["target_requirement_id"] == target_req.id
        dropped = copy_engine._coverage_link_dependency(
            source_req, None, "no match")
        assert dropped["outcome"] == "dropped"
        assert dropped["note"] == "no match"

        _requirement(target, "Shared title")
        assert copy_engine._exact_title_requirement_match(
            source_req, target) == (
            None, "exact-title match is ambiguous in target")

        case, _versions = _case(source, "Linked case")
        db.session.add(TMReqCaseLink(
            requirement_id=source_req.id, case_id=case.id,
            requirement_version=source_req.current_version))
        db.session.flush()
        target.opt_requirements = False
        disabled = copy_engine._coverage_dependencies(case, target, True)
        assert len(disabled) == 1
        assert disabled[0]["note"] == "requirements are disabled in the target project"

        target.opt_requirements = True
        deps = copy_engine._coverage_dependencies(case, target, True)
        assert deps[0]["outcome"] == "dropped"
        assert deps[0]["note"] == "exact-title match is ambiguous in target"

        db.session.add(TMReqCaseLink(
            requirement_id="missing-requirement", case_id=case.id,
            requirement_version=1))
        db.session.flush()
        deps = copy_engine._coverage_dependencies(case, target, False)
        assert any(dep["note"] == "source requirement no longer exists"
                   for dep in deps)


def test_shared_automation_bridge_requires_shared_active_project_link(
        app, monkeypatch):
    with app.app_context():
        source = _project("ALS", "Automation link source")
        target = _project("ALT", "Automation link target")
        source.opt_automation = False
        assert copy_engine._shared_automation_project_link(source, target) == (
            None, "automation support is disabled in the source or target project")
        source.opt_automation = True

        monkeypatch.setattr(modules, "both_enabled", lambda: False)
        assert copy_engine._shared_automation_project_link(source, target) == (
            None, "automation links are unavailable while either module is off")
        monkeypatch.setattr(modules, "both_enabled", lambda: True)

        assert copy_engine._shared_automation_project_link(source, target) == (
            None, "source and target projects are not both linked to Arktos Firn")
        source_link = TMProjectLink(
            tm_project_id=source.id, to_project_id="to-source",
            state=LINK_ACTIVE, created_by="admin")
        target_link = TMProjectLink(
            tm_project_id=target.id, to_project_id="to-target",
            state=LINK_ACTIVE, created_by="admin")
        db.session.add_all([source_link, target_link])
        db.session.flush()
        assert copy_engine._shared_automation_project_link(source, target) == (
            None,
            "source and target projects are not linked to the same Arktos Firn project")
        target_link.to_project_id = "to-source"
        db.session.flush()
        assert copy_engine._shared_automation_project_link(source, target) == (
            target_link, "")


def test_copied_versions_honour_full_pinned_current_and_fallback_rules(app):
    with app.app_context():
        project = _project("VER", "Versioned copies")
        case, versions = _case(project, versions=3, current_version=2)
        assert copy_engine._copied_versions(case, "full") == versions
        assert copy_engine._copied_versions(case, "latest", 1) == [versions[0]]
        assert copy_engine._copied_versions(case, "latest", 99) == [versions[1]]
        case.current_version = 99
        assert copy_engine._copied_versions(case, "latest") == [versions[-1]]
        empty, _empty_versions = _case(project, "Empty", versions=0,
                                       current_version=1)
        empty.versions = []
        assert copy_engine._copied_versions(empty, "latest") == []


def test_planned_case_relation_outcomes_cover_endpoint_and_duplicate_rules(app):
    with app.app_context():
        project = _project("REL", "Relation outcomes")
        left, _lv = _case(project, "Left")
        right, _rv = _case(project, "Right")
        relation = TMTestCaseRelation(
            project_id=project.id, case_id=left.id, related_case_id=right.id,
            relation_type=TMCaseRelationType.RELATED_TO, created_by="admin")
        assert copy_engine._planned_case_relation_outcome(
            project, relation, False, {}, {}) == (
            "dropped", "one relation endpoint is outside the copy set")
        assert copy_engine._planned_case_relation_outcome(
            project, relation, True, {"outcome": "skipped"},
            {"outcome": "copied"}) == (
            "dropped", "one relation endpoint was not copied or reused")
        reused_left = {"outcome": "reused", "existing_target_id": left.id}
        reused_right = {"outcome": "reused", "existing_target_id": right.id}
        assert copy_engine._planned_case_relation_outcome(
            project, relation, True, reused_left, reused_right) == (
            "copied", "both relation endpoints are in the copy set")
        db.session.add(relation)
        db.session.flush()
        assert copy_engine._planned_case_relation_outcome(
            project, relation, True, reused_left, reused_right) == (
            "reused", "relation already exists in target")


def test_planner_basic_and_source_validation_errors_are_explicit(app):
    with app.app_context():
        user = _admin()
        source = _project("PVS", "Planner validation source")
        target = _project("PVT", "Planner validation target")
        closed = _project("PVC", "Planner closed",
                          status=TMProjectStatus.CLOSED)
        case, _versions = _case(source, "Selected case")

        inactive = _planner(user, source, closed, case_ids=[case.id])
        assert not inactive._validate_basic()
        assert inactive.plan["errors"] == ["The target project must be Active."]

        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.add(TMProjectMember(
            project_id=target.id, user_id=tester.id, project_role="tester",
            added_by="admin"))
        db.session.flush()
        unauthorized = _planner(
            tester, source, target, case_ids=[case.id], enable_custom_fields="1")
        assert not unauthorized._validate_basic()
        assert "Only Admin or Test Manager users" in unauthorized.plan["errors"][0]

        source_suite = _suite(source, "Source suite")
        wrong_target = _planner(
            user, source, target, case_ids=[case.id],
            target_suite_id=source_suite.id)
        assert not wrong_target._validate_basic()
        assert wrong_target.plan["errors"] == [
            "Target suite is not in the target project."]

        empty = _planner(user, source, target)
        assert not empty._validate_basic()
        assert empty.plan["errors"] == ["Select at least one suite or test case."]
        valid = _planner(user, source, target, case_ids=[case.id])
        assert valid._validate_basic()

        valid._load_source_rows()
        assert valid._validate_source_rows()
        missing_suite = _planner(user, source, target, suite_ids=["missing"])
        missing_suite._load_source_rows()
        assert not missing_suite._validate_source_rows()
        assert "suites no longer exist" in missing_suite.plan["errors"][0]
        missing_case = _planner(user, source, target, case_ids=["missing"])
        missing_case._load_source_rows()
        assert not missing_case._validate_source_rows()
        assert "test cases no longer exist" in missing_case.plan["errors"][0]

        child = _suite(source, "Child", parent_id=source_suite.id)
        same_project = _planner(
            user, source, source, suite_ids=[source_suite.id],
            target_suite_id=child.id)
        same_project._load_source_rows()
        assert same_project._marks_subtree(source_suite.id, child.id)
        assert not same_project._marks_subtree(child.id, source_suite.id)
        assert not same_project._validate_source_rows()
        assert "own descendant" in same_project.plan["errors"][0]


def test_suite_copy_outcomes_and_conflict_names_follow_copy_options(app):
    with app.app_context():
        user = _admin()
        source = _project("STS", "Suite target source")
        target = _project("STT", "Suite target")
        suite = _suite(source, "Regression")
        existing = _suite(
            target, "Regression", origin_project_code=source.code,
            origin_identifier=suite.id)

        inherited = _planner(user, source, target, suite_ids=[suite.id])
        assert inherited._selected_suite_outcome(suite, True) == (
            "skipped", "ancestor suite was skipped", None)
        reuse = _planner(user, source, target, suite_ids=[suite.id])
        assert reuse._selected_suite_outcome(suite, False) == (
            "reused", copy_engine.ALREADY_COPIED_REASON, existing)
        skip = _planner(user, source, target, suite_ids=[suite.id],
                        already_copied="skip")
        assert skip._selected_suite_outcome(suite, False) == (
            "skipped", copy_engine.ALREADY_COPIED_REASON, existing)
        again = _planner(user, source, target, suite_ids=[suite.id],
                         already_copied="copy_again")
        assert again._selected_suite_outcome(suite, False) == (
            "copied", "copied before; copy-again option selected", existing)

        assert reuse._resolve_selected_suite_name(
            suite, "root", "reused", "note", existing) == (
            "Regression", "reused", "note")
        assert reuse._resolve_selected_suite_name(
            suite, "root", "skipped", "note", None) == (
            "Regression", "skipped", "note")

        conflict_skip = _planner(user, source, target, suite_ids=[suite.id],
                                 already_copied="copy_again",
                                 name_conflict="skip")
        assert conflict_skip._resolve_selected_suite_name(
            suite, "root", "copied", "", None) == (
            "Regression", "skipped", "name conflict at target location")
        conflict_suffix = _planner(user, source, target, suite_ids=[suite.id],
                                   already_copied="copy_again",
                                   name_conflict="suffix")
        name, outcome, note = conflict_suffix._resolve_selected_suite_name(
            suite, "root", "copied", "copied before", None)
        assert (name, outcome) == ("Regression (copy)", "copied")
        assert "renamed because of a target name conflict" in note


def test_case_filters_and_copy_outcomes_cover_status_keyword_and_reuse_rules(app):
    with app.app_context():
        user = _admin()
        source = _project("CFS", "Case filter source")
        target = _project("CFT", "Case filter target")
        approved, approved_versions = _case(
            source, "Approved", status=TMMainStatus.APPROVED)
        draft, _draft_versions = _case(
            source, "Draft", status=TMMainStatus.DRAFT)
        keyword = TMKeyword(project_id=source.id, name="smoke")
        db.session.add(keyword)
        db.session.flush()
        db.session.add(TMCaseVersionKeyword(
            keyword_id=keyword.id, version_id=approved_versions[-1].id))
        db.session.flush()

        status_planner = _planner(
            user, source, target, case_ids=[approved.id], status_filter="approved")
        assert status_planner._case_matches_filters(approved)
        assert not status_planner._case_matches_filters(draft)
        keyword_planner = _planner(
            user, source, target, case_ids=[approved.id],
            keyword_filter=keyword.id)
        assert keyword_planner._case_matches_filters(approved)
        assert not keyword_planner._case_matches_filters(draft)
        missing_keyword_planner = _planner(
            user, source, target, case_ids=[approved.id], keyword_filter="missing")
        assert not missing_keyword_planner._case_matches_filters(approved)
        unversioned, _uv = _case(source, "Unversioned", versions=0,
                                 current_version=1)
        unversioned.versions = []
        assert not keyword_planner._case_matches_filters(unversioned)

        existing_case, _ev = _case(
            target, "Existing", origin_project_code=source.code,
            origin_identifier=approved.identifier)
        outcome_planner = _planner(user, source, target, case_ids=[approved.id])
        assert outcome_planner._case_copy_outcome(True, existing_case) == (
            "skipped", "containing suite was skipped")
        assert outcome_planner._case_copy_outcome(False, existing_case) == (
            "reused", copy_engine.ALREADY_COPIED_REASON)
        skip_planner = _planner(user, source, target, case_ids=[approved.id],
                                already_copied="skip")
        assert skip_planner._case_copy_outcome(False, existing_case) == (
            "skipped", copy_engine.ALREADY_COPIED_REASON)
        again_planner = _planner(user, source, target, case_ids=[approved.id],
                                 already_copied="copy_again")
        assert again_planner._case_copy_outcome(False, existing_case) == (
            "copied", "copied before; copy-again option selected")
        assert again_planner._case_copy_outcome(False, None) == ("copied", "")


def test_wrapper_plan_build_and_preserved_hierarchy_are_real_dry_runs(app):
    with app.app_context():
        user = _admin()
        source = _project("WPS", "Wrapper source")
        target = _project("WPT", "Wrapper target")
        root = _suite(source, "Regression")
        child = _suite(source, "Billing", parent_id=root.id)
        first, _fv = _case(source, "First", suite_id=child.id)
        second, _sv = _case(source, "Second", suite_id=child.id)
        loose, _lv = _case(source, "Loose")

        plan = copy_engine.build_spec_copy_plan(
            user, source, target, [root.id], [],
            _copy_options(wrapper_suite="1"),
            preserve_case_hierarchy=True,
            include_project_templates=False)
        assert not plan["errors"]
        wrapper = next(item for item in plan["suite_items"] if item["wrapper"])
        assert wrapper["name"] == "Regression"
        assert wrapper["parent_key"] == "root"
        assert plan["suite_items"][1]["parent_key"] == "planned:wrapper"

        multi = copy_engine.build_spec_copy_plan(
            user, source, target, [], [first.id],
            _copy_options(wrapper_suite="1"), include_project_templates=False)
        assert not multi["errors"]
        assert multi["suite_items"][0]["name"] == "WPS test case copy"

        _suite(target, "WPS test case copy")
        conflict = copy_engine.build_spec_copy_plan(
            user, source, target, [], [first.id],
            _copy_options(wrapper_suite="1", name_conflict="skip"),
            include_project_templates=False)
        assert conflict["errors"] == ["Wrapper suite conflicts at the target location."]

        tm_set_setting("copy.max_objects", "1")
        too_large = copy_engine.build_spec_copy_plan(
            user, source, target, [root.id], [],
            _copy_options(), include_project_templates=False)
        assert "above the configured maximum" in too_large["errors"][0]
        tm_set_setting("copy.max_objects", "10000")

        preserve = copy_engine.build_spec_copy_plan(
            user, source, target, [], [first.id, second.id, loose.id],
            _copy_options(), preserve_case_hierarchy=True,
            include_project_templates=False)
        assert not preserve["errors"]
        suite_names = [item["name"] for item in preserve["suite_items"]]
        assert suite_names == ["Regression", "Billing"]
        assert len(preserve["suite_items"]) == 2

        conflicting_target_root = _suite(target, "Regression")
        skipped_hierarchy = copy_engine.build_spec_copy_plan(
            user, source, target, [], [first.id],
            _copy_options(name_conflict="skip", invalid_policy="skip_invalid"),
            preserve_case_hierarchy=True, include_project_templates=False)
        assert not skipped_hierarchy["errors"]
        assert [item["outcome"] for item in skipped_hierarchy["suite_items"]] == [
            "skipped", "skipped"]
        case_item = skipped_hierarchy["case_items"][0]
        assert case_item["outcome"] == "skipped"
        assert case_item["note"] == "containing suite was skipped"
        assert conflicting_target_root.id

        atomic = copy_engine.build_spec_copy_plan(
            user, source, target, [], [first.id],
            _copy_options(name_conflict="skip"), preserve_case_hierarchy=True,
            include_project_templates=False)
        assert any("Atomic copy cannot complete" in error
                   for error in atomic["errors"])
        non_atomic_planner = _planner(
            user, source, target, case_ids=[first.id], invalid_policy="skip_invalid")
        non_atomic_planner._validate_atomic_policy()
        assert non_atomic_planner.plan["errors"] == []

        missing = copy_engine.build_spec_copy_plan(
            user, source, target, ["missing-suite"], [], _copy_options(),
            include_project_templates=False)
        assert missing["errors"] == ["Some selected suites no longer exist."]
        invalid_target = copy_engine.build_spec_copy_plan(
            user, source, target, [], [], _copy_options(),
            include_project_templates=False)
        assert invalid_target["errors"] == ["Select at least one suite or test case."]


def test_template_execution_reports_missing_copied_reused_and_dropped_rows(app):
    with app.app_context():
        user = _admin()
        source = _project("TPS", "Template source")
        target = _project("TPT", "Template target")
        run = _run(source, target, user)
        template = TMTextTemplate(
            name="Smoke summary", target_field="case_summary",
            content="summary **template**", scope="project", project_id=source.id,
            scope_owner_key=f"project:{source.id}", is_default=True,
            created_by="admin", updated_by="admin")
        db.session.add(template)
        db.session.flush()
        plan = {"target_project": target, "user": user, "template_items": []}
        copy_engine._execute_project_template_items(plan, run)
        assert run.items == []

        plan["template_items"] = [
            {"type": "text_template", "source_id": "missing-template",
             "source_identifier": "Missing", "outcome": "copied", "note": ""},
            {"type": "text_template", "source_id": template.id,
             "source_identifier": template.name, "outcome": "copied", "note": ""},
            {"type": "text_template", "source_id": template.id,
             "source_identifier": template.name, "outcome": "reused", "note": ""},
            {"type": "text_template", "source_id": template.id,
             "source_identifier": template.name, "outcome": "dropped",
             "note": "not selected"},
        ]
        copy_engine._execute_project_template_items(plan, run)
        rows = run.items
        assert [row.outcome for row in rows] == [
            "dropped", "copied", "reused", "dropped"]
        assert rows[0].note == "source template no longer exists"
        copied = TMTextTemplate.query.filter_by(
            scope="project", project_id=target.id,
            name="Smoke summary").one()
        assert rows[1].new_object_id == copied.id
        assert rows[2].new_object_id == copied.id
        assert rows[3].note == "not selected"


def test_attachment_and_custom_field_dependency_execution_failure_shapes(app):
    with app.app_context():
        user = _admin()
        target = _project("DPT", "Dependency target")
        written = []
        attachment_map = {}
        outcome, note, identifier, object_id = \
            copy_engine._process_attachment_dependency(
                {"source_id": "missing-attachment"}, target, "case", "case1",
                user, written, attachment_map, "copied", "")
        assert (outcome, identifier, object_id) == ("dropped", "", "")
        assert "source attachment no longer exists" in note
        assert attachment_map == {}

        with pytest.raises(AttachmentValidationError,
                           match="source attachment no longer exists"):
            copy_engine._copy_one_attachment(
                {"source_id": "missing-attachment"}, target, "case", "case1",
                user, written)

        missing_field = copy_engine._process_custom_field_dependency(
            {"field_id": "missing-field", "value": "x"}, target, "case", "case1",
            "copied", "")
        assert missing_field == (
            "dropped", "custom field no longer exists", "", "")

        field = TMCustomField(name="copy-field", label="Copy field", type="text",
                              applies_to="case")
        db.session.add(field)
        db.session.flush()
        copied = copy_engine._process_custom_field_dependency(
            {"field_id": field.id, "value": "portable"}, target, "case", "case1",
            "copied", "")
        assert copied == ("copied", "", "copy-field", field.id)
        assert TMCustomFieldProject.query.filter_by(
            project_id=target.id, field_id=field.id).count() == 1
        assert TMCustomFieldValue.query.filter_by(
            field_id=field.id, object_id="case1", value="portable").count() == 1
        copy_engine._process_custom_field_dependency(
            {"field_id": field.id, "value": "again"}, target, "case", "case2",
            "copied", "")
        assert TMCustomFieldProject.query.filter_by(
            project_id=target.id, field_id=field.id).count() == 1


def test_keyword_assignment_and_processing_cover_all_object_type_outcomes(app):
    with app.app_context():
        target = _project("KPT", "Keyword processing target")
        case, versions = _case(target, "Keyword target case")
        requirement, _rv = _requirement(target)
        keyword = TMKeyword(project_id=target.id, name="copy-smoke")
        db.session.add(keyword)
        db.session.flush()

        assert copy_engine._assign_keyword_link(
            keyword, "case_version", versions[-1].id)
        assert TMCaseVersionKeyword.query.filter_by(
            keyword_id=keyword.id, version_id=versions[-1].id).count() == 1
        assert copy_engine._assign_keyword_link(
            keyword, "case_version", versions[-1].id)
        assert TMCaseVersionKeyword.query.filter_by(
            keyword_id=keyword.id, version_id=versions[-1].id).count() == 1
        assert copy_engine._assign_keyword_link(
            keyword, "requirement", requirement.id)
        assert copy_engine._assign_keyword_link(
            keyword, "requirement", requirement.id)
        assert TMRequirementKeyword.query.filter_by(
            keyword_id=keyword.id, requirement_id=requirement.id).count() == 1
        assert not copy_engine._assign_keyword_link(keyword, "suite", "object")

        dropped_missing = copy_engine._process_keyword_dependency(
            {"keyword_name": "not-created"}, target, "case_version",
            versions[-1].id, {}, "dropped", "original drop")
        assert dropped_missing == (
            "dropped", "keyword could not be created in target", "", "")
        unsupported = copy_engine._process_keyword_dependency(
            {"keyword_name": "created-for-unsupported"}, target, "suite", "x", {},
            "copied", "")
        assert unsupported == (
            "dropped", "keywords cannot be assigned to this object type", "", "")
        assigned = copy_engine._process_keyword_dependency(
            {"keyword_name": "new-copy-keyword"}, target, "case_version",
            versions[-1].id, {}, "copied", "")
        assert assigned[0] == "copied"
        assert assigned[2] == "new-copy-keyword"
        reused = copy_engine._process_keyword_dependency(
            {"keyword_name": "copy-smoke"}, target, "case_version",
            versions[-1].id, {}, "reused", "matched")
        assert reused[:2] == ("reused", "matched")


def test_coverage_dependency_processing_recreates_without_duplicating_links(app):
    with app.app_context():
        target = _project("CPT", "Coverage processing target")
        other = _project("CPO", "Other project")
        requirement, _rv = _requirement(target, "Target requirement")
        wrong_project_req, _wrv = _requirement(other, "Wrong project")
        case, _versions = _case(target, "Coverage target case")

        missing = copy_engine._process_coverage_dependency(
            {"target_requirement_id": "missing"}, target, case.id, "copied", "")
        assert missing == (
            "dropped", "matched requirement no longer exists in target", "", "")
        wrong = copy_engine._process_coverage_dependency(
            {"target_requirement_id": wrong_project_req.id}, target, case.id,
            "copied", "")
        assert wrong[0] == "dropped"

        copied = copy_engine._process_coverage_dependency(
            {"target_requirement_id": requirement.id}, target, case.id,
            "copied", "matched")
        assert copied == ("copied", "matched", requirement.identifier,
                          requirement.id)
        assert TMReqCaseLink.query.filter_by(
            requirement_id=requirement.id, case_id=case.id).count() == 1
        repeated = copy_engine._process_coverage_dependency(
            {"target_requirement_id": requirement.id}, target, case.id,
            "copied", "matched")
        assert repeated[0] == "copied"
        assert TMReqCaseLink.query.filter_by(
            requirement_id=requirement.id, case_id=case.id).count() == 1


def test_automation_dependency_processing_reuses_or_creates_only_active_bridge(app):
    with app.app_context():
        user = _admin()
        target = _project("APT", "Automation processing target")
        other = _project("APO", "Automation other")
        active = TMProjectLink(tm_project_id=target.id, to_project_id="to-project",
                               state=LINK_ACTIVE, created_by="admin")
        broken = TMProjectLink(tm_project_id=target.id, to_project_id="to-project",
                               state=LINK_BROKEN, created_by="admin")
        wrong_project = TMProjectLink(tm_project_id=other.id, to_project_id="to-project",
                                      state=LINK_ACTIVE, created_by="admin")
        db.session.add_all([active, broken, wrong_project])
        db.session.flush()

        assert copy_engine._active_target_project_link(
            {"target_project_link_id": "missing"}, target) is None
        assert copy_engine._active_target_project_link(
            {"target_project_link_id": broken.id}, target) is None
        assert copy_engine._active_target_project_link(
            {"target_project_link_id": wrong_project.id}, target) is None
        assert copy_engine._active_target_project_link(
            {"target_project_link_id": active.id}, target) is active

        base_dep = {"target_project_link_id": active.id, "to_object_type": "case",
                    "to_object_id": "automation-case", "source_identifier": "auto label"}
        inactive_result = copy_engine._process_automation_dependency(
            {**base_dep, "target_project_link_id": broken.id}, target, "case1",
            user, "copied", "")
        assert inactive_result == (
            "dropped", "shared Arktos Firn project bridge is no longer active", "", "")

        duplicate = TMObjectLink(
            project_link_id=active.id, kind="case", tm_object_type="case",
            tm_object_id="case1", to_object_type="case",
            to_object_id="automation-case", state=LINK_ACTIVE, created_by="admin")
        db.session.add(duplicate)
        db.session.flush()
        reused = copy_engine._process_automation_dependency(
            base_dep, target, "case1", user, "copied", "")
        assert reused == ("reused", "target case already has this automation link",
                          "auto label", duplicate.id)

        copied = copy_engine._process_automation_dependency(
            base_dep, target, "case2", user, "copied", "copy it")
        assert copied[:2] == ("copied", "copy it")
        new_link = db.session.get(TMObjectLink, copied[3])
        assert new_link is not None
        assert new_link.project_link_id == active.id
        assert new_link.tm_object_id == "case2"
        assert any(event.object_link_id == new_link.id for event in active.events)


def test_parent_resolution_and_suite_case_execution_terminal_outcomes(app):
    with app.app_context():
        user = _admin()
        source = _project("EXS", "Execution source")
        target = _project("EXT", "Execution target")
        run = _run(source, target, user)
        plan = copy_engine.build_spec_copy_plan(
            user, source, target, [], [], _copy_options(),
            include_project_templates=False)
        ctx = copy_engine._spec_execution_context(plan, run, [])

        assert copy_engine._resolve_parent_suite_id("root", {}) is None
        assert copy_engine._resolve_parent_suite_id("existing:abc", {}) == "abc"
        assert copy_engine._resolve_parent_suite_id(
            "planned:suite:1", {"suite:1": "created"}) == "created"
        assert copy_engine._resolve_parent_suite_id("unexpected", {}) is None

        reused_missing = {
            "key": "suite:missing", "source": None, "source_id": "source-suite",
            "source_identifier": "source-suite", "parent_key": "root",
            "outcome": "reused", "note": "reuse missing",
            "existing_target_id": "missing-target",
            "existing_target_identifier": "missing-target", "dependencies": []}
        copy_engine._execute_suite_item(reused_missing, ctx, {})
        assert ctx["created_suite_keys"]["suite:missing"] == "missing-target"
        skipped_suite = dict(reused_missing, key="suite:skipped", outcome="skipped",
                             existing_target_id="", existing_target_identifier="",
                             note="skip suite")
        copy_engine._execute_suite_item(skipped_suite, ctx, {})
        suite_rows = [row for row in run.items if row.object_type == "suite"]
        assert [row.outcome for row in suite_rows] == ["reused", "skipped"]

        source_case, _versions = _case(source, "Execution case")
        reused_case = {
            "source": source_case, "source_id": source_case.id,
            "source_identifier": source_case.identifier, "parent_key": "root",
            "outcome": "reused", "note": "reuse missing case",
            "existing_target_id": "missing-case",
            "existing_target_identifier": "missing-case", "dependencies": []}
        case_map = {}
        copy_engine._execute_case_item(reused_case, ctx, case_map)
        assert case_map == {}
        skipped_case = dict(reused_case, outcome="skipped", note="skip case",
                            existing_target_id="", existing_target_identifier="")
        copy_engine._execute_case_item(skipped_case, ctx, case_map)
        case_rows = [row for row in run.items if row.object_type == "case"]
        assert [row.outcome for row in case_rows] == ["reused", "skipped"]

        no_origin_ctx = dict(ctx)
        no_origin_ctx["options"] = copy_engine.normalize_options(
            _copy_options(keep_origin="0"), False)
        target_case, _tv = _case(target, "No origin")
        copy_engine._set_copied_case_origin(
            {"pinned_version_number": 1}, source_case, target_case, no_origin_ctx)
        assert target_case.origin_project_code is None


def test_case_relation_recreation_reports_missing_duplicate_cycle_and_copy(app):
    with app.app_context():
        user = _admin()
        source = _project("RRS", "Relation recreation source")
        target = _project("RRT", "Relation recreation target")
        source_left, _slv = _case(source, "Source left")
        source_right, _srv = _case(source, "Source right")
        relation = TMTestCaseRelation(
            project_id=source.id, case_id=source_left.id,
            related_case_id=source_right.id,
            relation_type=TMCaseRelationType.RELATED_TO, created_by="admin")
        db.session.add(relation)
        target_left, _tlv = _case(target, "Target left")
        target_right, _trv = _case(target, "Target right")
        plan = {"target_project": target, "user": user}

        assert copy_engine._recreate_case_relation(plan, relation, {}) == (
            "dropped", "one relation endpoint has no target copy", "", "")
        case_map = {source_left.id: target_left, source_right.id: target_right}
        created_result = copy_engine._recreate_case_relation(
            plan, relation, case_map)
        assert created_result[0] == "copied"
        assert "related to" in created_result[2]
        duplicate_result = copy_engine._recreate_case_relation(
            plan, relation, case_map)
        assert duplicate_result[0] == "reused"
        assert duplicate_result[3] == created_result[3]

        dependency_relation = TMTestCaseRelation(
            project_id=source.id, case_id=source_right.id,
            related_case_id=source_left.id,
            relation_type=TMCaseRelationType.DEPENDS_ON, created_by="admin")
        db.session.add(TMTestCaseRelation(
            project_id=target.id, case_id=target_left.id,
            related_case_id=target_right.id,
            relation_type=TMCaseRelationType.DEPENDS_ON, created_by="admin"))
        cycle_result = copy_engine._recreate_case_relation(
            plan, dependency_relation, case_map)
        assert cycle_result[0] == "dropped"
        assert "cycle" in cycle_result[1]


def test_discard_written_files_compensates_and_tolerates_delete_failures(
        app, monkeypatch):
    deleted = []

    class Backend:
        def __init__(self, fail=False):
            self.fail = fail

        def delete(self, relative):
            deleted.append(relative)
            if self.fail:
                raise OSError("delete unavailable")

    good = Backend()
    bad = Backend(fail=True)
    backends = {"good": good, "bad": bad}
    monkeypatch.setattr(copy_engine, "backend_for_destination",
                        lambda destination, purpose: backends[destination])
    copy_engine._discard_written_files([])
    copy_engine._discard_written_files(
        [("good-key", "good"), ("bad-key", "bad")])
    assert deleted == ["good-key", "bad-key"]


def test_cancelled_copy_rolls_back_immediate_and_marks_existing_run(app):
    with app.app_context():
        user = _admin()
        source = _project("CNS", "Cancel source")
        target = _project("CNT", "Cancel target")
        case, _versions = _case(source, "Cancel me")
        plan = copy_engine.build_spec_copy_plan(
            user, source, target, [], [case.id], _copy_options(),
            include_project_templates=False)
        assert not plan["errors"]

        with pytest.raises(copy_engine.CopyExecutionError,
                           match="copy cancellation requested"):
            copy_engine.execute_spec_copy(plan, cancel_checker=lambda: True)
        assert TMTestCase.query.filter_by(project_id=target.id).count() == 0

        queued = TMCopyRun(source_project_id=source.id, target_project_id=target.id,
                           content_mode="specification", status="queued",
                           created_by=user.username, created_by_id=user.id)
        db.session.add(queued)
        db.session.commit()
        cancelled = copy_engine.execute_spec_copy(
            plan, existing_run=queued, cancel_checker=lambda: True)
        assert cancelled.id == queued.id
        assert cancelled.status == "cancelled"
        assert cancelled.cancel_requested
        assert cancelled.progress_message == "cancelled before commit; no partial result"
        assert TMTestCase.query.filter_by(project_id=target.id).count() == 0
        assert TMCopyItem.query.filter_by(copy_run_id=queued.id).count() == 0


def test_case_relation_copy_items_plan_partial_and_complete_endpoint_outcomes(app):
    with app.app_context():
        source = _project("RPS", "Relation planning source")
        target = _project("RPT", "Relation planning target")
        left, _lv = _case(source, "Relation left")
        right, _rv = _case(source, "Relation right")
        outside, _ov = _case(source, "Relation outside")
        complete = TMTestCaseRelation(
            project_id=source.id, case_id=left.id, related_case_id=right.id,
            relation_type=TMCaseRelationType.RELATED_TO, created_by="admin")
        partial = TMTestCaseRelation(
            project_id=source.id, case_id=left.id, related_case_id=outside.id,
            relation_type=TMCaseRelationType.RELATED_TO, created_by="admin")
        db.session.add_all([complete, partial])
        db.session.flush()

        assert copy_engine._case_relation_copy_items(source, target, [], []) == []
        case_items = [
            {"source_id": left.id, "outcome": "copied"},
            {"source_id": right.id, "outcome": "copied"},
        ]
        items = copy_engine._case_relation_copy_items(
            source, target, [left.id, right.id], case_items)
        by_relation = {item["source_id"]: item for item in items}
        assert by_relation[complete.id]["outcome"] == "copied"
        assert by_relation[complete.id]["note"] == (
            "both relation endpoints are in the copy set")
        assert by_relation[partial.id]["outcome"] == "dropped"
        assert by_relation[partial.id]["note"] == (
            "one relation endpoint is outside the copy set")
        assert left.identifier in by_relation[complete.id]["source_identifier"]
        assert right.identifier in by_relation[complete.id]["source_identifier"]


def test_pinned_case_version_returns_requested_row_or_current_fallback(app):
    with app.app_context():
        user = _admin()
        source = _project("PNS", "Pinned source")
        target = _project("PNT", "Pinned target")
        case, versions = _case(source, versions=3, current_version=2)
        planner = _planner(user, source, target, case_ids=[case.id])
        assert planner._pinned_case_version(case, 1) is versions[0]
        assert planner._pinned_case_version(case, 99) is versions[1]
        assert planner._pinned_case_version(case, None) is versions[1]


def _project_template(project, name, target_field="case_summary",
                      is_default=False):
    row = TMTextTemplate(
        name=name, target_field=target_field, content=f"{name} content",
        scope="project", project_id=project.id,
        scope_owner_key=f"project:{project.id}", is_default=is_default,
        created_by="admin", updated_by="admin")
    db.session.add(row)
    db.session.flush()
    return row


def test_project_template_copy_plan_reuse_default_conflicts_and_counts(app):
    with app.app_context():
        source = _project("TCS", "Template copy source")
        target = _project("TCT", "Template copy target")
        reused_source = _project_template(source, "Shared summary")
        reused_target = _project_template(target, "Shared summary")
        conflict_source = _project_template(
            source, "Source default", is_default=True)
        _project_template(target, "Target default", is_default=True)
        clean_default = _project_template(
            source, "Clean default", target_field="case_preconditions",
            is_default=True)
        plain = _project_template(source, "Plain copy")

        disabled_plan = {"options": {"copy_templates": False},
                         "source_project": source, "target_project": target}
        assert copy_engine.include_project_templates_in_plan(disabled_plan)[
            "template_items"] == []

        plan = {"options": {"copy_templates": True}, "source_project": source,
                "target_project": target}
        result = copy_engine.include_project_templates_in_plan(plan)
        assert result is plan
        items = {item["source_identifier"]: item
                 for item in plan["template_items"]}
        assert items[reused_source.name]["outcome"] == "reused"
        assert items[reused_source.name]["existing_target_id"] == reused_target.id
        assert items[conflict_source.name]["outcome"] == "copied"
        assert items[conflict_source.name]["note"] == (
            copy_engine.TEMPLATE_COPY_DEFAULT_CONFLICT_NOTE)
        assert items[clean_default.name]["note"] == "project template copied"
        assert items[plain.name]["outcome"] == "copied"
        assert plan["counts"]["text_template"] == {
            "copied": 3, "reused": 1, "skipped": 0, "dropped": 0, "total": 4}

        count_plan = {}
        copy_engine._increment_plan_count(count_plan, "case", "copied")
        copy_engine._increment_plan_count(count_plan, "case", "copied")
        assert count_plan["counts"]["case"]["copied"] == 2
        assert count_plan["counts"]["case"]["total"] == 2


def test_execute_case_relation_items_reports_missing_skipped_and_recreated_rows(app):
    with app.app_context():
        user = _admin()
        source = _project("ERS", "Execute relation source")
        target = _project("ERT", "Execute relation target")
        run = _run(source, target, user)
        source_left, _slv = _case(source, "Execute relation left")
        source_right, _srv = _case(source, "Execute relation right")
        target_left, _tlv = _case(target, "Execute target left")
        target_right, _trv = _case(target, "Execute target right")
        relation = TMTestCaseRelation(
            project_id=source.id, case_id=source_left.id,
            related_case_id=source_right.id,
            relation_type=TMCaseRelationType.RELATED_TO, created_by="admin")
        db.session.add(relation)
        db.session.flush()

        empty_plan = {"target_project": target, "user": user,
                      "relation_items": []}
        case_map = {source_left.id: target_left, source_right.id: target_right}
        copy_engine._execute_case_relation_items(empty_plan, run, case_map)
        assert run.items == []

        plan = {"target_project": target, "user": user, "relation_items": [
            {"source_id": "missing-relation", "source_identifier": "missing",
             "outcome": "copied", "note": ""},
            {"source_id": relation.id, "source_identifier": "copy relation",
             "outcome": "copied", "note": ""},
            {"source_id": relation.id, "source_identifier": "skip relation",
             "outcome": "skipped", "note": "dry-run skip"},
        ]}
        copy_engine._execute_case_relation_items(plan, run, case_map)
        rows = run.items
        assert [row.outcome for row in rows] == ["dropped", "copied", "skipped"]
        assert rows[0].note == "source relation no longer exists"
        assert rows[1].new_object_id
        assert rows[1].note == "both relation endpoints are in the copy set"
        assert rows[2].note == "dry-run skip"
        assert rows[2].new_object_id == ""
        assert TMTestCaseRelation.query.filter_by(
            project_id=target.id, case_id=target_left.id,
            related_case_id=target_right.id).count() == 1
