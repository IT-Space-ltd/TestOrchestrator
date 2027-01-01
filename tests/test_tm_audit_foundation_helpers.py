"""Behavioral unit coverage for audit-foundation capture/correlation helpers."""

import enum
from types import SimpleNamespace

import pytest
from flask import g, session
from sqlalchemy import inspect as sqlalchemy_inspect

from testorchestrator import audit_foundation as foundation
from testorchestrator.audit_foundation import (
    AuditWriteError, allocate_sequence, expanded_changes, write_audit_record)
from testorchestrator.extensions import db
from testorchestrator.models import (
    AuditActorIdentity, AuditEvent, AuditSequenceState, Role, User)
from testorchestrator.tm.models import (
    TMCaseVersionKeyword, TMProject, TMStep, TMSuite, TMTestCase,
    TMTestCaseVersion)


class _ChangeStatus(enum.Enum):
    DRAFT = "draft"
    APPROVED = "approved"


class _PortableValue:
    def __init__(self, label):
        self.label = label

    def __str__(self):
        return f"portable-{self.label}"


def _column_attr(obj, key):
    return next(attr for attr in sqlalchemy_inspect(obj).mapper.column_attrs
                if attr.key == key)


def _new_user(username):
    user = User(username=username, role=Role.TESTER)
    user.set_password("TestPassword-12345")
    return user


def test_json_safe_and_list_change_serialization_preserves_realistic_values(app):
    assert foundation._json_safe(_ChangeStatus.DRAFT) == "draft"
    container = {"steps": ["open", "assert"], "count": 2}
    assert foundation._json_safe(container) == container
    assert foundation._json_safe(_PortableValue("scalar")) == "portable-scalar"

    assert foundation._list_change_entry(
        {"field": "status", "old": "draft", "new": "approved"}) == (
        "status", "draft", "approved")
    assert foundation._list_change_entry({"old": "draft"}) is None
    assert foundation._list_change_entry("not-a-change") is None
    assert foundation._change_entries("unsupported-shape") == []
    assert foundation._change_entries({
        "tuple_pair": (1, 2),
        "mapping_pair": {"old": "off", "new": "on"},
        "bad_pair": (1, 2, 3),
    }) == [("tuple_pair", 1, 2), ("mapping_pair", "off", "on")]

    with app.app_context():
        row = write_audit_record(
            "admin", "settings.changed", "structured helper coverage",
            object_type="settings", object_id="helper-coverage",
            changes=[
                {"field": "status", "old": _ChangeStatus.DRAFT,
                 "new": _ChangeStatus.APPROVED},
                {"field": "metadata",
                 "old": {"steps": ["open"], "count": 1},
                 "new": {"steps": ["open", "assert"], "count": 2}},
                {"field": "portable", "old": _PortableValue("before"),
                 "new": _PortableValue("after")},
                {"field": "large", "old": "old-" + "x" * 4100,
                 "new": "new-" + "y" * 4100},
                {"field": " ", "old": "hidden", "new": "hidden-again"},
                {"old": "missing-field", "new": "missing-field-again"},
                "not-a-change-dictionary",
            ])
        db.session.commit()

        fields = {item["field"]: item for item in expanded_changes(row)}
        assert sorted(fields) == ["large", "metadata", "portable", "status"]
        assert fields["status"]["old"] == "draft"
        assert fields["status"]["new"] == "approved"
        assert fields["metadata"]["old"] == {"steps": ["open"], "count": 1}
        assert fields["metadata"]["new"] == {
            "steps": ["open", "assert"], "count": 2}
        assert fields["portable"]["old"] == "portable-before"
        assert fields["portable"]["new"] == "portable-after"
        assert fields["large"]["old"] == "old-" + "x" * 4100
        assert fields["large"]["new"] == "new-" + "y" * 4100
        assert fields["large"]["old_oversize"] is True
        assert len(fields["large"]["old_hash"]) == 64

    malformed = AuditEvent(username="admin", event="settings.changed",
                           changes_json="not-json")
    assert expanded_changes(malformed) == []


def test_sqlite_sequence_allocation_bootstraps_with_insert_or_ignore(
        app, monkeypatch):
    with app.app_context():
        db.session.query(AuditSequenceState).delete()
        db.session.commit()
        real_execute = db.session.execute
        statements = []

        def recording_execute(statement, *args, **kwargs):
            statements.append(str(statement))
            return real_execute(statement, *args, **kwargs)

        monkeypatch.setattr(db.session, "execute", recording_execute)
        assert allocate_sequence() == 1
        assert any("INSERT OR IGNORE INTO audit_sequence_state" in statement
                   for statement in statements)
        assert db.session.get(AuditSequenceState, 1).next_sequence == 2
        assert allocate_sequence() == 2


def test_postgres_sequence_insert_uses_conflict_safe_shape(app, monkeypatch):
    with app.app_context():
        postgres_bind = SimpleNamespace(
            dialect=SimpleNamespace(name="postgresql"))
        monkeypatch.setattr(
            db.session, "get_bind", lambda *args, **kwargs: postgres_bind)
        statements = []

        def capture_execute(statement, *args, **kwargs):
            statements.append(str(statement))
            return SimpleNamespace(rowcount=1)

        monkeypatch.setattr(db.session, "execute", capture_execute)
        foundation._ensure_sequence_row()
        assert len(statements) == 1
        assert "ON CONFLICT (id) DO NOTHING" in statements[0]


def test_sequence_allocation_fails_closed_when_counter_update_cannot_write(
        app, monkeypatch):
    with app.app_context():
        real_execute = db.session.execute

        def missing_counter_execute(statement, *args, **kwargs):
            if str(statement).startswith("UPDATE audit_sequence_state"):
                return SimpleNamespace(rowcount=0)
            return real_execute(statement, *args, **kwargs)

        monkeypatch.setattr(db.session, "execute", missing_counter_execute)
        with pytest.raises(AuditWriteError, match="sequence counter"):
            allocate_sequence()


def test_unknown_dialect_sequence_fallback_creates_one_counter_row(
        app, monkeypatch):
    with app.app_context():
        db.session.query(AuditSequenceState).delete()
        db.session.commit()
        mysql_bind = SimpleNamespace(dialect=SimpleNamespace(name="mysql"))
        monkeypatch.setattr(
            db.session, "get_bind", lambda *args, **kwargs: mysql_bind)

        foundation._ensure_sequence_row()
        row = db.session.get(AuditSequenceState, 1)
        assert row is not None
        assert row.next_sequence == 1

        foundation._ensure_sequence_row()
        assert db.session.get(AuditSequenceState, 1).next_sequence == 1
        assert db.session.query(AuditSequenceState).count() == 1


def test_request_session_and_token_actor_correlation(app, monkeypatch):
    assert foundation._request_id() == ""
    assert foundation._session_id() == ""
    assert foundation._token_id() == ""

    with app.test_request_context("/"):
        generated = foundation._request_id()
        assert len(generated) == 32
        assert g.audit_request_id == generated
        assert foundation._request_id() == generated
        app_globals = g._get_current_object()
        monkeypatch.setattr(
            app_globals, "audit_request_id", "caller-correlation")
        assert foundation._request_id() == "caller-correlation"

        assert foundation._session_id() == ""
        session["audit_session_id"] = "browser-session-1"
        assert foundation._session_id() == "browser-session-1"

        monkeypatch.setattr(
            app_globals, "tm_api_token", SimpleNamespace(id="tm-token-1"),
            raising=False)
        assert foundation._token_id() == "tm-token-1"
        assert foundation.infer_source(None) == "api"
        monkeypatch.setattr(app_globals, "tm_api_token", None)
        monkeypatch.setattr(
            app_globals, "api_token", SimpleNamespace(id="legacy-token-1"),
            raising=False)
        assert foundation._token_id() == "legacy-token-1"
        monkeypatch.setattr(app_globals, "api_token", None)
        assert foundation._token_id() == ""
        assert foundation.infer_source(None) == "ui"
        assert foundation.infer_source("worker") == "worker"

    class BrokenSession:
        def get(self, *_args):
            raise RuntimeError("session store detached")

    monkeypatch.setattr(foundation, "session", BrokenSession())
    with app.test_request_context("/"):
        assert foundation._session_id() == ""


def test_token_owner_and_actor_resolution_do_not_misattribute_api_rows(
        app, monkeypatch):
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        user_id = user.id

    with app.test_request_context("/"):
        assert foundation._request_token_owner("admin") is None
        assert foundation._actor_user("api") is None
        owner = db.session.get(User, user_id)
        monkeypatch.setattr(
            g._get_current_object(), "api_token_owner", owner, raising=False)
        assert foundation._request_token_owner("api") is owner
        assert foundation._request_token_owner("api:integration") is owner
        assert foundation._actor_user("api") is owner
        assert foundation._actor_user("api:integration") is owner
        assert foundation._actor_user("admin") is owner
        assert foundation._actor_user("missing-user") is None
        explicit = SimpleNamespace(id="explicit")
        assert foundation._actor_user("admin", explicit) is explicit


def test_mapper_primary_key_and_safe_attribute_helpers_fail_closed(app):
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        assert foundation._object_table(user) == "users"
        assert foundation._object_table(object()) == ""
        assert foundation._mapper_for_object(user) is not None
        assert foundation._mapper_for_object(object()) is None
        mapper, table = foundation._mapper_and_table(user)
        assert mapper is not None
        assert table.name == "users"
        assert foundation._mapper_and_table(object()) == (None, None)
        assert foundation._object_primary_key_fields(user) == {"id"}
        assert foundation._object_primary_key_fields(object()) == set()

        id_attr = _column_attr(user, "id")
        username_attr = _column_attr(user, "username")
        assert foundation._primary_key_column(id_attr).name == "id"
        assert foundation._primary_key_column(username_attr) is None
        assert foundation._primary_key_column(
            SimpleNamespace(columns=[])) is None

    class ExplodingAttributes:
        @property
        def broken(self):
            raise RuntimeError("property load failed")

    broken = ExplodingAttributes()
    assert foundation._safe_attr(broken, "broken") is None
    assert foundation._safe_attr(broken, "missing") is None
    assert foundation._safe_related_object(broken, "broken") is None
    assert foundation._safe_related_object(broken, "missing") is None

    assert foundation._history_old_value(
        SimpleNamespace(deleted=["old"], unchanged=["current"])) == "old"
    assert foundation._history_old_value(
        SimpleNamespace(deleted=[], unchanged=["current"])) == "current"
    assert foundation._history_old_value(
        SimpleNamespace(deleted=[], unchanged=[])) is None

    class BrokenMapper:
        @property
        def primary_key(self):
            raise RuntimeError("mapper metadata unavailable")

    assert foundation._single_primary_id(BrokenMapper(), object()) == ""


def test_capture_column_state_covers_new_dirty_deleted_and_capture_failure(app):
    with app.app_context():
        new_user = _new_user("capture-new")
        username_attr = _column_attr(new_user, "username")
        key, is_primary, primary_value, pair, failed = \
            foundation._capture_column_state(new_user, username_attr, "new")
        assert (key, is_primary, primary_value, pair, failed) == (
            "username", False, "capture-new",
            {"old": None, "new": "capture-new"}, False)

        id_attr = _column_attr(new_user, "id")
        key, is_primary, primary_value, pair, failed = \
            foundation._capture_column_state(new_user, id_attr, "new")
        assert key == "id"
        assert is_primary is True
        assert primary_value is None
        assert pair == {"old": None, "new": None}
        assert failed is False

        user = User.query.filter_by(username="admin").one()
        original_display = user.display_name
        user.display_name = "Changed audit capture"
        display_attr = _column_attr(user, "display_name")
        _, _, _, pair, failed = foundation._capture_column_state(
            user, display_attr, "dirty")
        assert failed is False
        assert pair == {"old": original_display,
                        "new": "Changed audit capture"}

        db.session.delete(user)
        _, _, _, pair, failed = foundation._capture_column_state(
            user, display_attr, "deleted")
        assert failed is False
        assert pair == {"old": "Changed audit capture", "new": None}
        db.session.rollback()

        key, is_primary, primary_value, pair, failed = \
            foundation._capture_column_state(
                object(), SimpleNamespace(key="unavailable", columns=[]),
                "dirty")
        assert (key, is_primary, primary_value, pair, failed) == (
            "unavailable", False, None, None, True)


def test_capture_error_merging_and_entry_primary_key_fallbacks():
    entry = {"errors": ["first"]}
    foundation._merge_capture_errors(
        entry, ["first", "second", "second", "third"])
    foundation._merge_capture_errors(entry, ["second", "fourth"])
    assert entry["errors"] == ["first", "second", "third", "fourth"]

    user = User(username="transient-pk", role=Role.TESTER)
    assert foundation._entry_primary_key(
        {"object": user, "primary_keys": {"id": 891}}) == "891"
    assert foundation._entry_primary_key(
        {"object": user, "primary_keys": {}}) == ""

    link = TMCaseVersionKeyword(keyword_id="keyword-1", version_id="version-1")
    assert foundation._entry_primary_key(
        {"object": link, "primary_keys": {}}) == "keyword-1:version-1"

    legacy = SimpleNamespace(id="legacy-id", identifier="legacy-identifier",
                             human_identifier="LEGACY-1")
    assert foundation._entry_primary_key({"object": legacy}) == "legacy-id"
    legacy.id = None
    assert foundation._entry_primary_key({"object": legacy}) == "legacy-identifier"
    legacy.identifier = ""
    assert foundation._entry_primary_key({"object": legacy}) == "LEGACY-1"
    legacy.human_identifier = None
    assert foundation._entry_primary_key({"object": legacy}) == ""
    assert foundation._entry_primary_key({"object": object()}) == ""


def test_project_row_foreign_key_and_object_inference_paths(app, monkeypatch):
    with app.app_context():
        project = TMProject(code="AUDH", name="Audit helper project",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.flush()
        suite = TMSuite(project_id=project.id, name="Helper suite")
        db.session.add(suite)
        case = TMTestCase(project_id=project.id,
                          identifier="AUDH-TC-0001", created_by="admin")
        db.session.add(case)
        db.session.flush()
        version = TMTestCaseVersion(case_id=case.id, version=1,
                                    title="Helper case", author="admin")
        db.session.add(version)
        db.session.flush()
        step = TMStep(version_id=version.id, order=1,
                      action="Open", expected="Shown")
        db.session.add(step)
        db.session.flush()

        row = foundation._project_probe_row(
            TMProject.__table__, TMProject.__table__.c.id, project.id)
        assert row["code"] == "AUDH"
        assert foundation._tracked_project_row(
            TMProject.__table__, TMProject.__table__.c.id,
            project.id, 0, set()) == project.id
        assert foundation._tracked_project_row(
            TMSuite.__table__, TMSuite.__table__.c.id,
            suite.id, 0, set()) == project.id
        assert foundation._tracked_project_row(
            TMStep.__table__, TMStep.__table__.c.id,
            step.id, 0, set()) == project.id
        assert foundation._tracked_project_row(
            TMStep.__table__, TMStep.__table__.c.id,
            "missing-step-row", 0, set()) == ""

        project_candidates = list(foundation._row_column_fk_candidates(
            TMSuite.__table__, TMSuite.__table__.c.project_id, project.id))
        assert [(table.name, column.name, value)
                for table, column, value in project_candidates] == [
            ("tm_projects", "id", project.id)]
        assert list(foundation._row_column_fk_candidates(
            TMSuite.__table__, TMSuite.__table__.c.parent_id, suite.id)) == []

        assert foundation._project_id_for_object(project) == project.id
        assert foundation._project_id_for_object(step) == project.id
        assert foundation._project_id_for_object(
            SimpleNamespace(project_id=project.id)) == project.id
        assert foundation._project_id_for_object(None) == ""
        assert foundation._project_id_for_object(project, depth=5) == ""
        assert foundation._project_id_for_object(object()) == ""
        seen_object = object()
        assert foundation._project_id_for_object(
            seen_object, seen={id(seen_object)}) == ""

        def broken_execute(*_args, **_kwargs):
            raise RuntimeError("probe connection failed")

        monkeypatch.setattr(db.session, "execute", broken_execute)
        assert foundation._project_probe_row(
            TMProject.__table__, TMProject.__table__.c.id, project.id) is None


def test_tracked_project_row_guards_depth_cycles_and_missing_values():
    table = TMStep.__table__
    column = TMStep.__table__.c.id
    assert foundation._tracked_project_row(table, column, None, 0, set()) == ""
    assert foundation._tracked_project_row(table, column, "step", 6, set()) == ""
    key = (table.name, str(column), "step")
    assert foundation._tracked_project_row(
        table, column, "step", 0, {key}) == ""


def test_values_equal_and_composite_single_primary_key_edges():
    assert foundation._values_equal({"a": [1]}, {"a": [1]}) is True
    assert foundation._values_equal({"a": [1]}, {"a": [2]}) is False

    class ExplodingEquality:
        def __eq__(self, _other):
            raise RuntimeError("comparison unavailable")

    assert foundation._values_equal(ExplodingEquality(), 1) is False

    composite = TMCaseVersionKeyword(
        keyword_id="keyword-1", version_id="version-1")
    mapper = sqlalchemy_inspect(composite).mapper
    assert foundation._single_primary_id(mapper, composite) == ""


def test_user_audit_footprint_covers_legacy_rows_and_identity_snapshots(app):
    with app.app_context():
        assert foundation.user_has_audit_footprint(99999999) is False

        clean = _new_user("no-audit-footprint")
        db.session.add(clean)
        db.session.flush()
        assert foundation.user_has_audit_footprint(clean.id) is False

        legacy_user = _new_user("legacy-audit-user")
        db.session.add(legacy_user)
        db.session.flush()
        db.session.add(AuditEvent(
            username=legacy_user.username, event="legacy.delete",
            detail="legacy compatibility row", is_legacy=True))
        db.session.flush()
        assert foundation.user_has_audit_footprint(legacy_user.id) is True

        key_user = _new_user("legacy-actor-key-user")
        db.session.add(key_user)
        db.session.flush()
        db.session.add(AuditEvent(
            username="different-projection", actor_key=key_user.username,
            event="legacy.actor_key", detail="actor key compatibility",
            is_legacy=True))
        db.session.flush()
        assert foundation.user_has_audit_footprint(key_user.id) is True

        stable_user = _new_user("stable-actor-user")
        db.session.add(stable_user)
        db.session.flush()
        db.session.add(AuditEvent(
            username="different-projection", actor_user_id=stable_user.id,
            event="stable.actor", detail="stable actor compatibility"))
        db.session.flush()
        assert foundation.user_has_audit_footprint(stable_user.id) is True

        identity_user = _new_user("identity-only-user")
        db.session.add(identity_user)
        db.session.flush()
        row = AuditEvent(username="another-user", event="identity.snapshot",
                         detail="identity-only compatibility")
        db.session.add(row)
        db.session.flush()
        db.session.add(AuditActorIdentity(
            audit_event_id=row.id, user_id=identity_user.id,
            actor_key="identity-only-user", username="identity-only-user",
            display_name="Identity Only"))
        db.session.flush()
        assert foundation.user_has_audit_footprint(identity_user.id) is True


def test_changed_object_fields_source_and_identifier_inference(app, monkeypatch):
    obj = SimpleNamespace(name="new-name", unchanged=10, extra="ignored")
    before = {"name": "old-name", "unchanged": 10, "missing": "gone"}
    assert foundation.changed_object_fields(obj, before) == {
        "name": {"old": "old-name", "new": "new-name"},
        "missing": {"old": "gone", "new": None},
    }
    assert foundation.changed_object_fields(obj, before, ["name"]) == {
        "name": {"old": "old-name", "new": "new-name"}}

    assert foundation._singular_table_name("tm_categories") == "category"
    assert foundation._singular_table_name("tm_statuses") == "status"
    assert foundation._singular_table_name("tm_runs") == "run"
    assert foundation._singular_table_name("tm_business") == "business"
    assert foundation._singular_table_name("tm_audit") == "audit"

    assert foundation._presence_change("new") == {
        "presence": {"old": False, "new": True}}
    assert foundation._presence_change("deleted") == {
        "presence": {"old": True, "new": False}}
    assert foundation._presence_change("dirty") == {}

    assert foundation.infer_source(None) == "system"
    for thread_name, expected in (
            ("scheduler-main", "scheduler"),
            ("worker-result-intake", "worker"),
            ("dispatch-runner", "worker")):
        monkeypatch.setattr(
            foundation.threading, "current_thread",
            lambda name=thread_name: SimpleNamespace(name=name))
        assert foundation.infer_source(None) == expected
    monkeypatch.setattr(
        foundation.threading, "current_thread",
        lambda: SimpleNamespace(name="main"))
    assert foundation.infer_source(None) == "system"

    hex32 = "abcdef0123456789abcdef0123456789"
    assert foundation._infer_object_id("run AUDI-TC-0007 now") == "AUDI-TC-0007"
    assert foundation._infer_object_id(f"object {hex32} done") == hex32
    assert foundation._infer_object_id("ordinary detail") == ""
    assert foundation._infer_object_id(None) == ""

    with app.app_context():
        project = TMProject(code="AUDI", name="Inference project",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.flush()
        assert foundation._infer_project_id("AUDI-TC-0007 edited") == project.id
        assert foundation._infer_project_id("AUDI: project prefix") == project.id
        assert foundation._infer_project_id("MISSING-TC-0007") == ""
        assert foundation._infer_project_id("ordinary detail") == ""
        assert foundation._infer_project_id("") == ""

        import testorchestrator.tm.models as tm_models

        class BrokenProjectQuery:
            def filter_by(self, **_kwargs):
                raise RuntimeError("project lookup unavailable")

        class BrokenProject:
            query = BrokenProjectQuery()

        monkeypatch.setattr(tm_models, "TMProject", BrokenProject)
        assert foundation._infer_project_id("AUDI-TC-0007 edited") == ""


def test_validation_outcome_and_chain_start_failure_edges(app, monkeypatch):
    assert foundation.validate_event_code("result.deleted") == "result.deleted"
    with pytest.raises(ValueError, match="unknown audit event"):
        foundation.validate_event_code("invented.uncontrolled")
    assert foundation._validated_outcome("result.recorded", None) == "success"
    assert foundation._validated_outcome("x", "DENIED") == "denied"
    with pytest.raises(ValueError, match="audit outcome"):
        foundation._validated_outcome("x", "partial")

    monkeypatch.setattr(
        "testorchestrator.audit_integrity.previous_hash_for", lambda _sequence: "")
    row = SimpleNamespace(sequence_no=99)
    with app.app_context():
        with pytest.raises(AuditWriteError, match="starting record"):
            foundation._apply_chain_hash(row)


def test_actor_lookup_empty_username_and_database_failure_are_blank(
        monkeypatch):
    assert foundation._actor_user("") is None

    class BrokenQuery:
        def filter_by(self, **_kwargs):
            raise RuntimeError("identity store unavailable")

        def first(self):
            raise AssertionError("filter_by must fail before first()")

    class BrokenUser:
        query = BrokenQuery()

    monkeypatch.setattr(foundation, "User", BrokenUser)
    assert foundation._actor_user("admin") is None
