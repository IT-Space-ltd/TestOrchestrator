"""Canonical TM XML exchange import engine (Delta2 XCH-01..08)."""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
from datetime import datetime, timezone

from ..extensions import db
from ..models import User
from .assign_models import TMAssignment
from .attachment_models import (AttachmentValidationError, TMAttachment,
                                delete_stored_file, store_upload)
from .cf_routes import validate_value
from .exec_models import (TMExecution, TMExecutionStep, TMResultOrigin,
                          TMResultStatus)
from .keyword_svc import replace_version_keywords
from .models import (CF_OBJECTS, CF_TYPES, TMBuild, TMBuildState,
                     TMCustomField, TMCustomFieldProject, TMCustomFieldValue,
                     TMExecutionType, TMImportance, TMInventoryItem, TMKeyword,
                     TMMainStatus, TMMilestone, TMPlan, TMPlanEntry,
                     TMPlanPlatform, TMPlanStatus, TMPlatform, TMReqCaseLink,
                     TMRequirement, TMRequirementGroup, TMRequirementKeyword,
                     TMRequirementRelation, TMRequirementRelationType,
                     TMRequirementSpecification,
                     TMRequirementSpecificationStatus,
                     TMRequirementSpecificationType, TMRequirementStatus,
                     TMRequirementType, TMRequirementVersion, TMStep, TMSuite,
                     TMTestCase, TMTestCaseVersion, new_id)
from .relation_svc import (create_relation, find_duplicate_relation,
                           relation_type_value)
from .repo_models import TMCaseScriptLink, TMRepositoryConnection, \
    TMRepositoryProjectBinding
from .repo_svc import RepositoryError, validate_ref, validate_script_path
from .signatures import (execution_content_hash, sign_object,
                         signature_comment)
from .storage_svc import TMStorageError
from .xml_format import (FORMAT_PROJECT, MAX_ARCHIVE_TOTAL_BYTES,
                         XMLExchangeError, archive_member_bytes, bool_attr,
                         child_text, format_of_root, int_attr,
                         parse_exchange_xml, read_xml_upload, require_attr,
                         require_child_text)

POLICY_SKIP = "skip"
POLICY_NEW_VERSION = "create-new-version"
POLICY_RENAME = "rename"
CONFLICT_POLICIES = (POLICY_SKIP, POLICY_NEW_VERSION, POLICY_RENAME)
UNMATCHED_SKIP = "skip"
UNMATCHED_REPORT = "report"
UNMATCHED_POLICIES = (UNMATCHED_SKIP, UNMATCHED_REPORT)
ATTR_CREATED_AT = "created-at"
ATTR_SUITE_KEY = "suite-key"
ATTR_GROUP_KEY = "group-key"
ATTR_EXECUTION_TYPE = "execution-type"
REQ_SPECS_ELEMENT = "requirement-specifications"
OBJECT_CUSTOM_FIELD_DEFINITION = "custom field definition"


def normalize_policy(value):
    value = (value or POLICY_RENAME).strip().replace("_", "-")
    if value == "update":
        value = POLICY_NEW_VERSION
    if value not in CONFLICT_POLICIES:
        raise XMLExchangeError(
            "conflict policy must be skip, create-new-version or rename")
    return value


def normalize_unmatched_policy(value):
    value = (value or UNMATCHED_REPORT).strip()
    if value not in UNMATCHED_POLICIES:
        raise XMLExchangeError("unmatched-row policy must be skip or report")
    return value


def parse_uploaded_exchange(payload, filename="", mapping_profile=None):
    """Read XML/zip, optionally transform foreign XML, parse and validate."""
    uploaded = read_xml_upload(payload, filename)
    xml_bytes = uploaded.xml_bytes
    if mapping_profile is not None:
        from .xml_mapping import transform_foreign_xml
        xml_bytes = transform_foreign_xml(xml_bytes, mapping_profile)
    root = parse_exchange_xml(xml_bytes)
    return uploaded, root, xml_bytes


def _parse_dt(value, *, naive=False, element=None):
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise XMLExchangeError(
            f"invalid ISO timestamp: {raw}",
            line=getattr(element, "sourceline", None),
            element=getattr(element, "tag", "")) from exc
    if naive and parsed.tzinfo is not None:
        return parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _enum(enum_cls, value, element, label):
    try:
        return enum_cls((value or "").strip())
    except ValueError as exc:
        raise XMLExchangeError(
            f"invalid {label}: {value}",
            line=getattr(element, "sourceline", None),
            element=getattr(element, "tag", "")) from exc


def _limited(value, length):
    return (value or "")[:length]


class XMLImportContext:
    def __init__(self, project, archive_bytes, actor, signature_auth=None):
        self.project = project
        self.archive_bytes = archive_bytes
        self.actor = actor
        self.signature_auth = signature_auth
        self.actor_name = getattr(actor, "username", str(actor))
        self.report = []
        self.warnings = []
        self.keywords = {}
        self.platforms = {}
        self.inventory = {}
        self.suite_keys = {}
        self.case_map = {}
        self.requirement_map = {}
        self.spec_keys = {}
        self.group_keys = {}
        self.plan_map = {}
        self.plan_key_map = {}
        self.build_map = {}
        self.created_attachments = []
        self.created_execution_ids = []
        self.archive_attachment_total = 0

    def row(self, object_type, action, source_key, target="", message=""):
        row = {"object_type": object_type, "action": action,
               "source": source_key or "", "target": target or "",
               "message": message or ""}
        self.report.append(row)
        return row

    def warning(self, object_type, source_key, message):
        self.warnings.append({"object_type": object_type,
                              "source": source_key or "",
                              "message": message})
        self.row(object_type, "warning", source_key, message=message)

    def cleanup_stored_attachments(self):
        for row in self.created_attachments:
            delete_stored_file(row)
        self.created_attachments.clear()


def _child_elements(parent, name):
    return list(parent.findall(name)) if parent is not None else []


def _first(parent, name):
    return parent.find(name) if parent is not None else None


def _supporting_sections(root):
    return root


def _user_by_username(username):
    if not username:
        return None
    return User.query.filter_by(username=username).first()


def _import_keywords(root, ctx):
    container = _first(_supporting_sections(root), "keywords")
    for element in _child_elements(container, "keyword"):
        name = _limited(require_attr(element, "name"), 128)
        keyword = TMKeyword.query.filter_by(
            project_id=ctx.project.id, name=name).first()
        if keyword is None:
            keyword = TMKeyword(
                project_id=ctx.project.id, name=name,
                description=_limited(element.get("description"), 512))
            db.session.add(keyword)
            db.session.flush()
            ctx.row("keyword", "created", name, name)
        else:
            ctx.row("keyword", "reused", name, name)
        ctx.keywords[name] = keyword


def _keyword_for(ctx, name):
    keyword = ctx.keywords.get(name)
    if keyword is not None:
        return keyword
    keyword = TMKeyword.query.filter_by(
        project_id=ctx.project.id, name=name).first()
    if keyword is None:
        keyword = TMKeyword(project_id=ctx.project.id, name=name,
                            description="")
        db.session.add(keyword)
        db.session.flush()
    ctx.keywords[name] = keyword
    return keyword


def _import_platforms(root, ctx):
    container = _first(root, "platforms")
    for element in _child_elements(container, "platform"):
        name = _limited(require_attr(element, "name"), 128)
        platform = TMPlatform.query.filter_by(
            project_id=ctx.project.id, name=name).first()
        if platform is None:
            platform = TMPlatform(
                project_id=ctx.project.id, name=name,
                description=_limited(element.get("description"), 512),
                active=bool_attr(element, "active", True))
            db.session.add(platform)
            db.session.flush()
            ctx.row("platform", "created", name, name)
        else:
            ctx.row("platform", "reused", name, name)
        ctx.platforms[name] = platform


def _import_inventory(root, ctx):
    container = _first(root, "inventory-items")
    for element in _child_elements(container, "item"):
        name = _limited(require_attr(element, "name"), 128)
        item = TMInventoryItem.query.filter_by(
            project_id=ctx.project.id, name=name).first()
        if item is None:
            owner = _user_by_username(element.get("owner") or "")
            item = TMInventoryItem(
                project_id=ctx.project.id, name=name,
                address=_limited(element.get("address"), 255),
                purpose=_limited(element.get("purpose"), 255),
                hardware=_limited(element.get("hardware"), 512),
                notes=element.get("notes") or "",
                owner_user_id=owner.id if owner else None,
                active=bool_attr(element, "active", True),
                created_by=ctx.actor_name)
            db.session.add(item)
            db.session.flush()
            ctx.row("inventory item", "created", name, name)
        else:
            ctx.row("inventory item", "reused", name, name)
        ctx.inventory[name] = item


def _create_missing_custom_field(element):
    field_type = element.get("type") or "text"
    if field_type not in CF_TYPES:
        raise XMLExchangeError(
            f"custom field type is invalid: {field_type}",
            line=getattr(element, "sourceline", None), element=element.tag)
    applies_to = element.get("applies-to") or "case"
    applies = [part.strip() for part in applies_to.split(",") if part.strip()]
    if not applies or any(part not in CF_OBJECTS for part in applies):
        raise XMLExchangeError(
            f"custom field applies-to object list is invalid: {applies_to}",
            line=getattr(element, "sourceline", None), element=element.tag)
    return TMCustomField(
        name=_limited(require_attr(element, "name"), 64),
        label=_limited(element.get("label") or element.get("name"), 128),
        type=field_type,
        applies_to=",".join(sorted(set(applies))),
        required=bool_attr(element, "required"),
        position=int_attr(element, "position", 0) or 0,
        default_value=element.get("default") or "",
        options=element.get("options") or "",
        retired=bool_attr(element, "retired"),
        validation_pattern=_limited(element.get("validation-pattern"), 512),
        min_length=int_attr(element, "min-length"),
        max_length=int_attr(element, "max-length"),
        min_value=_limited(element.get("min-value"), 64),
        max_value=_limited(element.get("max-value"), 64),
        show_in_spec=bool_attr(element, "show-in-spec", True),
        show_in_execution=bool_attr(element, "show-in-execution", True),
        editable_in_execution=bool_attr(element, "editable-in-execution"))


def _import_custom_field_definitions(root, ctx):
    container = _first(root, "custom-field-definitions")
    for element in _child_elements(container, "field"):
        name = _limited(require_attr(element, "name"), 64)
        field = TMCustomField.query.filter_by(name=name).first()
        if field is None:
            if getattr(ctx.actor, "is_admin", False):
                field = _create_missing_custom_field(element)
                db.session.add(field)
                db.session.flush()
                ctx.row(OBJECT_CUSTOM_FIELD_DEFINITION, "created", name, name)
            else:
                ctx.warning(OBJECT_CUSTOM_FIELD_DEFINITION, name,
                            "definition does not exist and XML import cannot "
                            "create administrator-owned global fields as a Manager")
                continue
        else:
            ctx.row(OBJECT_CUSTOM_FIELD_DEFINITION, "reused", name, name)
        link = TMCustomFieldProject.query.filter_by(
            project_id=ctx.project.id, field_id=field.id).first()
        if link is None:
            db.session.add(TMCustomFieldProject(
                project_id=ctx.project.id, field_id=field.id))


def _decode_embedded_attachment(element):
    data_element = element.find("data")
    encoded = (data_element.text or "") if data_element is not None else ""
    try:
        return base64.b64decode(encoded.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError) as exc:
        raise XMLExchangeError(
            "embedded attachment data is not valid base64",
            line=getattr(element, "sourceline", None),
            element=element.tag) from exc


def _decode_archive_attachment(element, ctx, expected_size):
    href = require_attr(element, "href")
    if not ctx.archive_bytes:
        raise XMLExchangeError(
            "attachment references an archive member but the upload is plain XML",
            line=getattr(element, "sourceline", None), element=element.tag)
    data = archive_member_bytes(ctx.archive_bytes, href, expected_size)
    ctx.archive_attachment_total += len(data)
    if ctx.archive_attachment_total > MAX_ARCHIVE_TOTAL_BYTES:
        raise XMLExchangeError(
            "archive attachment bytes exceed the total uncompressed size limit",
            line=getattr(element, "sourceline", None), element=element.tag)
    return data


def _validate_attachment_metadata(element, data, expected_size):
    if expected_size is not None and len(data) != expected_size:
        raise XMLExchangeError(
            "attachment byte size does not match the XML metadata",
            line=getattr(element, "sourceline", None), element=element.tag)
    checksum = element.get("checksum-sha256") or ""
    if checksum and hashlib.sha256(data).hexdigest() != checksum.lower():
        raise XMLExchangeError(
            "attachment checksum does not match the XML metadata",
            line=getattr(element, "sourceline", None), element=element.tag)


def _decode_attachment_data(element, ctx):
    storage = require_attr(element, "storage")
    expected_size = int_attr(element, "size")
    if storage == "embedded":
        data = _decode_embedded_attachment(element)
    elif storage == "archive":
        data = _decode_archive_attachment(element, ctx, expected_size)
    else:
        raise XMLExchangeError(
            f"unsupported attachment storage mode: {storage}",
            line=getattr(element, "sourceline", None), element=element.tag)
    _validate_attachment_metadata(element, data, expected_size)
    return data

def _import_attachments(parent, object_type, object_id, ctx):
    container = _first(parent, "attachments")
    attachment_map = {}
    for element in _child_elements(container, "attachment"):
        filename = (element.get("filename") or "attachment").split("\\")[-1]
        filename = filename.split("/")[-1].strip()[:255] or "attachment"
        data = _decode_attachment_data(element, ctx)
        attachment = TMAttachment(
            id=new_id(), project_id=ctx.project.id, object_type=object_type,
            object_id=object_id, filename=filename,
            content_type="application/octet-stream", size_bytes=0,
            checksum_sha256="", storage_path="",
            description=_limited(element.get("description"), 2000),
            uploaded_by=element.get("uploaded-by") or ctx.actor_name,
            uploaded_by_id=getattr(ctx.actor, "id", None))
        created_at = _parse_dt(element.get(ATTR_CREATED_AT), element=element)
        if created_at is not None:
            attachment.created_at = created_at
        try:
            content_type, size, checksum, relative, destination = store_upload(
                io.BytesIO(data), filename, ctx.project.id, attachment.id)
        except (AttachmentValidationError, TMStorageError, OSError) as exc:
            raise XMLExchangeError(
                f"attachment {filename} was rejected by the normal storage checks: {exc}",
                line=getattr(element, "sourceline", None), element=element.tag) from exc
        attachment.content_type = content_type
        attachment.size_bytes = size
        attachment.checksum_sha256 = checksum
        attachment.storage_path = relative
        attachment.storage_destination = destination
        db.session.add(attachment)
        db.session.flush()
        ctx.created_attachments.append(attachment)
        if element.get("key"):
            attachment_map[element.get("key")] = attachment.id
        ctx.row("attachment", "created", filename, filename,
                f"{object_type} attachment")
    return attachment_map


def _import_custom_values(parent, object_type, object_id, ctx, source_key):
    container = _first(parent, "custom-fields")
    for element in _child_elements(container, "custom-field"):
        name = require_attr(element, "field")
        field = TMCustomField.query.filter_by(name=name).first()
        if field is None:
            ctx.warning(object_type, source_key,
                        f"custom field {name} does not exist; value dropped")
            continue
        value = element.text or ""
        error = validate_value(field, value)
        if error:
            raise XMLExchangeError(
                f"custom field {name}: {error}",
                line=getattr(element, "sourceline", None), element=element.tag)
        row = TMCustomFieldValue.query.filter_by(
            field_id=field.id, object_type=object_type,
            object_id=object_id).first()
        if row is None:
            row = TMCustomFieldValue(field_id=field.id,
                                     object_type=object_type,
                                     object_id=object_id, value=value)
            db.session.add(row)
        else:
            row.value = value


def _unique_name(existing_names, wanted):
    if wanted not in existing_names:
        return wanted
    base = f"{wanted} (imported)"
    if base not in existing_names:
        return base
    index = 2
    while f"{base} {index}" in existing_names:
        index += 1
    return f"{base} {index}"


def _suite_query(ctx, parent_id, name):
    query = TMSuite.query.filter_by(project_id=ctx.project.id, name=name)
    if parent_id:
        query = query.filter_by(parent_id=parent_id)
    else:
        query = query.filter(TMSuite.parent_id.is_(None))
    return query.first()


def _suite_parent(element, ctx):
    parent_key = element.get("parent-key") or ""
    parent = ctx.suite_keys.get(parent_key) if parent_key else None
    if parent_key and parent is None:
        raise XMLExchangeError(
            f"suite parent key is unknown: {parent_key}",
            line=getattr(element, "sourceline", None), element=element.tag)
    return parent


def _suite_target_name(ctx, parent, name, existing, policy):
    if existing is None or policy != POLICY_RENAME:
        return name
    siblings = {row.name for row in TMSuite.query.filter_by(
        project_id=ctx.project.id,
        parent_id=parent.id if parent else None).all()}
    return _unique_name(siblings, name)


def _create_imported_suite(element, ctx, parent, target_name):
    suite = TMSuite(project_id=ctx.project.id,
                    parent_id=parent.id if parent else None,
                    name=target_name,
                    description=child_text(element, "description"),
                    details=child_text(element, "details"),
                    order=int_attr(element, "order", 0) or 0)
    db.session.add(suite)
    db.session.flush()
    return suite


def _import_suite(element, ctx, policy):
    key = require_attr(element, "key")
    parent = _suite_parent(element, ctx)
    name = _limited(require_attr(element, "name"), 255)
    existing = _suite_query(ctx, parent.id if parent else None, name)
    if existing is not None and policy in (POLICY_SKIP, POLICY_NEW_VERSION):
        ctx.suite_keys[key] = existing
        ctx.row("suite", "skipped" if policy == POLICY_SKIP else "reused",
                key, existing.name, "same suite path already exists")
        return existing
    target_name = _suite_target_name(ctx, parent, name, existing, policy)
    suite = _create_imported_suite(element, ctx, parent, target_name)
    _import_custom_values(element, "suite", suite.id, ctx, key)
    _import_attachments(element, "suite", suite.id, ctx)
    ctx.suite_keys[key] = suite
    action = "created" if existing is None else "renamed"
    ctx.row("suite", action, key, suite.name)
    return suite

def _version_elements(parent, element_label="version"):
    rows = list(parent.findall(element_label))
    numbers = []
    for row in rows:
        number = int_attr(row, "number")
        if number is None or number < 1:
            raise XMLExchangeError(
                "version numbers must be positive integers",
                line=getattr(row, "sourceline", None), element=row.tag)
        numbers.append(number)
    if len(numbers) != len(set(numbers)):
        raise XMLExchangeError("version numbers must not repeat",
                               line=getattr(parent, "sourceline", None),
                               element=parent.tag)
    rows.sort(key=lambda row: int_attr(row, "number"))
    return rows


def _import_case_steps(version_element, version, ctx):
    container = _first(version_element, "steps")
    for element in _child_elements(container, "step"):
        step = TMStep(version_id=version.id,
                      order=int_attr(element, "order", 0) or 0,
                      action=child_text(element, "action"),
                      expected=child_text(element, "expected"))
        db.session.add(step)
        db.session.flush()
        _import_attachments(element, "step", step.id, ctx)


def _import_version_keywords(version_element, version, ctx):
    container = _first(version_element, "keywords")
    ids = []
    for element in _child_elements(container, "keyword-ref"):
        ids.append(_keyword_for(ctx, _limited(require_attr(element, "name"), 128)).id)
    replace_version_keywords(ctx.project, version, ids)


def _connection_for_script_link(element, ctx):
    name = require_attr(element, "connection")
    connection = TMRepositoryConnection.query.filter_by(name=name).first()
    if connection is None or not connection.active:
        ctx.warning("script link", name,
                    "active repository connection does not exist; link dropped")
        return None
    binding = TMRepositoryProjectBinding.query.filter_by(
        project_id=ctx.project.id, connection_id=connection.id).first()
    if binding is None:
        binding = TMRepositoryProjectBinding(
            project_id=ctx.project.id, connection_id=connection.id,
            created_by=ctx.actor_name)
        db.session.add(binding)
        db.session.flush()
    return connection


def _import_script_links(version_element, version, ctx):
    container = _first(version_element, "script-links")
    for element in _child_elements(container, "script-link"):
        connection = _connection_for_script_link(element, ctx)
        if connection is None:
            continue
        try:
            path = validate_script_path(require_attr(element, "path"))
            ref_type, ref_value = validate_ref(
                element.get("ref-type") or "branch",
                require_attr(element, "ref-value"))
        except RepositoryError as exc:
            raise XMLExchangeError(
                f"script link is invalid: {exc.message}",
                line=getattr(element, "sourceline", None), element=element.tag) from exc
        row = TMCaseScriptLink(
            project_id=ctx.project.id, version_id=version.id,
            connection_id=connection.id, path=path, ref_type=ref_type,
            ref_value=ref_value, created_by=ctx.actor_name)
        db.session.add(row)
        if element.get("automation-item"):
            ctx.warning("script link", path,
                        "Arktos Firn discovered-item identity is installation-local; "
                        "the repository path/ref was imported without automation reconnection")


def _case_version_values(element):
    return {
        "execution_type": _enum(TMExecutionType,
                                require_attr(element, ATTR_EXECUTION_TYPE),
                                element, "execution type"),
        "importance": _enum(TMImportance, require_attr(element, "importance"),
                            element, "importance"),
        "author": _limited(element.get("author"), 64),
        "change_note": _limited(element.get("change-note") or "imported", 512),
        "created_at": _parse_dt(element.get(ATTR_CREATED_AT), element=element),
    }


def _create_case_version(case, element, number, ctx):
    values = _case_version_values(element)
    version = TMTestCaseVersion(
        case_id=case.id, version=number,
        title=_limited(require_child_text(element, "title"), 255),
        summary=child_text(element, "summary"),
        preconditions=child_text(element, "preconditions"),
        postconditions=child_text(element, "postconditions"),
        execution_type=values["execution_type"],
        importance=values["importance"], author=values["author"],
        change_note=values["change_note"])
    if values["created_at"] is not None:
        version.created_at = values["created_at"]
    db.session.add(version)
    db.session.flush()
    _import_case_steps(element, version, ctx)
    _import_version_keywords(element, version, ctx)
    _import_script_links(element, version, ctx)
    return version


def _append_imported_case_version(case, element, ctx):
    source_versions = _version_elements(element)
    latest = source_versions[-1]
    number = (case.version_seq or case.current_version or 0) + 1
    version = _create_case_version(case, latest, number, ctx)
    case.current_version = number
    case.version_seq = number
    case.execution_type = version.execution_type
    case.importance = version.importance
    return version


def _case_suite_for_import(element, ctx):
    suite = ctx.suite_keys.get(element.get(ATTR_SUITE_KEY) or "")
    if element.get(ATTR_SUITE_KEY) and suite is None:
        raise XMLExchangeError(
            f"case suite key is unknown: {element.get(ATTR_SUITE_KEY)}",
            line=getattr(element, "sourceline", None), element=element.tag)
    return suite


def _validate_case_automation_attrs(element):
    if bool_attr(element, "not-automatable") \
            and not (element.get("not-automatable-reason") or "").strip():
        raise XMLExchangeError(
            "not-automatable cases require a reason",
            line=getattr(element, "sourceline", None), element=element.tag)


def _case_classification_values(element, latest_values):
    execution_type = latest_values["execution_type"]
    if element.get(ATTR_EXECUTION_TYPE):
        execution_type = _enum(TMExecutionType, element.get(ATTR_EXECUTION_TYPE),
                               element, "case execution type")
    importance = latest_values["importance"]
    if element.get("importance"):
        importance = _enum(TMImportance, element.get("importance"),
                           element, "case importance")
    return execution_type, importance


def _new_imported_case(project, element, ctx, suite, latest_values):
    execution_type, importance = _case_classification_values(
        element, latest_values)
    return TMTestCase(
        project_id=project.id, identifier=project.next_identifier("TC"),
        suite_id=suite.id if suite else None,
        execution_type=execution_type,
        importance=importance,
        status=_enum(TMMainStatus, require_attr(element, "status"),
                     element, "case status"),
        owner=_limited(element.get("owner"), 64),
        estimated_minutes=int_attr(element, "estimated-minutes"),
        order=int_attr(element, "order", 0) or 0,
        not_automatable=bool_attr(element, "not-automatable"),
        not_automatable_reason=_limited(
            element.get("not-automatable-reason"), 255),
        current_version=1, version_seq=1, created_by=ctx.actor_name)


def _import_case_version_history(case, versions, ctx):
    highest = 0
    for version_element in versions:
        number = int_attr(version_element, "number")
        if number != highest + 1:
            raise XMLExchangeError(
                "case version history must be contiguous from version 1",
                line=getattr(version_element, "sourceline", None),
                element=version_element.tag)
        _create_case_version(case, version_element, number, ctx)
        highest = number
    return highest


def _create_imported_case(project, element, ctx):
    identifier = require_attr(element, "identifier")
    suite = _case_suite_for_import(element, ctx)
    versions = _version_elements(element)
    _validate_case_automation_attrs(element)
    case = _new_imported_case(
        project, element, ctx, suite, _case_version_values(versions[-1]))
    db.session.add(case)
    db.session.flush()
    highest = _import_case_version_history(case, versions, ctx)
    case.current_version = int_attr(element, "current-version", highest) or highest
    if case.current_version < 1 or case.current_version > highest:
        case.current_version = highest
    case.version_seq = highest
    _import_custom_values(element, "case", case.id, ctx, identifier)
    _import_attachments(element, "case", case.id, ctx)
    return case


def _import_case(element, ctx, policy):
    source_identifier = require_attr(element, "identifier")
    existing = TMTestCase.query.filter_by(
        project_id=ctx.project.id, identifier=source_identifier).first()
    if existing is not None and policy == POLICY_SKIP:
        ctx.case_map[source_identifier] = existing
        ctx.row("case", "skipped", source_identifier, existing.identifier)
        return existing
    if existing is not None and policy == POLICY_NEW_VERSION:
        _append_imported_case_version(existing, element, ctx)
        _import_custom_values(element, "case", existing.id, ctx, source_identifier)
        _import_attachments(element, "case", existing.id, ctx)
        ctx.case_map[source_identifier] = existing
        ctx.row("case", "changed", source_identifier, existing.identifier,
                "new version appended")
        return existing
    case = _create_imported_case(ctx.project, element, ctx)
    ctx.case_map[source_identifier] = case
    action = "created" if existing is None else "renamed"
    ctx.row("case", action, source_identifier, case.identifier)
    return case


def _import_specification(root, ctx, policy):
    container = _first(root, "specification")
    if container is None:
        return
    for element in _child_elements(container, "suite"):
        _import_suite(element, ctx, policy)
    for element in _child_elements(container, "case"):
        _import_case(element, ctx, policy)


def _existing_req_spec(ctx, title):
    return TMRequirementSpecification.query.filter_by(
        project_id=ctx.project.id, title=title).first()


def _import_req_spec(element, ctx, policy):
    key = require_attr(element, "key")
    title = _limited(require_attr(element, "title"), 255)
    existing = _existing_req_spec(ctx, title)
    if existing is not None and policy in (POLICY_SKIP, POLICY_NEW_VERSION):
        ctx.spec_keys[key] = existing
        ctx.row(OBJECT_REQUIREMENT_SPECIFICATION,
                "skipped" if policy == POLICY_SKIP else "reused",
                key, existing.title)
        return existing
    target_title = title
    if existing is not None and policy == POLICY_RENAME:
        names = {row.title for row in TMRequirementSpecification.query.filter_by(
            project_id=ctx.project.id).all()}
        target_title = _unique_name(names, title)
    spec = TMRequirementSpecification(
        project_id=ctx.project.id, title=target_title,
        scope=child_text(element, "scope"),
        acceptance_criteria=child_text(element, "acceptance-criteria"),
        type=_enum(TMRequirementSpecificationType,
                   require_attr(element, "type"), element,
                   "requirement specification type"),
        status=_enum(TMRequirementSpecificationStatus,
                     require_attr(element, "status"), element,
                     "requirement specification status"),
        order=int_attr(element, "order", 0) or 0,
        created_by=ctx.actor_name)
    db.session.add(spec)
    db.session.flush()
    attachment_map = _import_attachments(
        element, "requirement_specification", spec.id, ctx)
    if attachment_map:
        from .copy_engine import _remap_attachment_refs
        spec.scope = _remap_attachment_refs(spec.scope, attachment_map)
        spec.acceptance_criteria = _remap_attachment_refs(
            spec.acceptance_criteria, attachment_map)
    ctx.spec_keys[key] = spec
    ctx.row(OBJECT_REQUIREMENT_SPECIFICATION,
            "created" if existing is None else "renamed", key, spec.title)
    return spec


def _import_req_group(element, spec, ctx, policy):
    key = require_attr(element, "key")
    parent_key = element.get("parent-key") or ""
    parent = ctx.group_keys.get(parent_key) if parent_key else None
    if parent_key and parent is None:
        raise XMLExchangeError(
            f"requirement group parent key is unknown: {parent_key}",
            line=getattr(element, "sourceline", None), element=element.tag)
    name = _limited(require_attr(element, "name"), 255)
    query = TMRequirementGroup.query.filter_by(
        project_id=ctx.project.id, specification_id=spec.id, name=name)
    if parent:
        query = query.filter_by(parent_id=parent.id)
    else:
        query = query.filter(TMRequirementGroup.parent_id.is_(None))
    existing = query.first()
    if existing is not None and policy in (POLICY_SKIP, POLICY_NEW_VERSION):
        ctx.group_keys[key] = existing
        ctx.row("requirement group", "reused", key, existing.name)
        return existing
    group = TMRequirementGroup(
        project_id=ctx.project.id, specification_id=spec.id,
        parent_id=parent.id if parent else None, name=name,
        order=int_attr(element, "order", 0) or 0)
    db.session.add(group)
    db.session.flush()
    ctx.group_keys[key] = group
    ctx.row("requirement group", "created", key, group.name)
    return group


def _create_requirement_version(requirement, element, number):
    version = TMRequirementVersion(
        requirement_id=requirement.id, version=number,
        title=_limited(require_child_text(element, "title"), 255),
        description=child_text(element, "description"),
        author=_limited(element.get("author"), 64),
        change_note=_limited(element.get("change-note") or "imported", 512))
    created_at = _parse_dt(element.get(ATTR_CREATED_AT), element=element)
    if created_at is not None:
        version.created_at = created_at
    db.session.add(version)
    db.session.flush()
    return version


def _import_requirement_keywords(element, requirement, ctx):
    container = _first(element, "keywords")
    for item in _child_elements(container, "keyword-ref"):
        keyword = _keyword_for(ctx, _limited(require_attr(item, "name"), 128))
        exists = TMRequirementKeyword.query.filter_by(
            requirement_id=requirement.id, keyword_id=keyword.id).first()
        if exists is None:
            db.session.add(TMRequirementKeyword(
                requirement_id=requirement.id, keyword_id=keyword.id))


def _create_imported_requirement(spec, element, ctx):
    identifier = require_attr(element, "identifier")
    group = ctx.group_keys.get(element.get(ATTR_GROUP_KEY) or "")
    if element.get(ATTR_GROUP_KEY) and group is None:
        raise XMLExchangeError(
            f"requirement group key is unknown: {element.get(ATTR_GROUP_KEY)}",
            line=getattr(element, "sourceline", None), element=element.tag)
    versions = _version_elements(element)
    req = TMRequirement(
        project_id=ctx.project.id, specification_id=spec.id,
        group_id=group.id if group else None,
        identifier=ctx.project.next_identifier("REQ"),
        type=_enum(TMRequirementType, require_attr(element, "type"),
                   element, "requirement type"),
        status=_enum(TMRequirementStatus, require_attr(element, "status"),
                     element, "requirement status"),
        priority=_limited(element.get("priority") or "medium", 16),
        owner=_limited(element.get("owner"), 64),
        external_ref=_limited(element.get("external-ref"), 512),
        current_version=1, version_seq=1,
        order=int_attr(element, "order", 0) or 0,
        created_by=ctx.actor_name)
    db.session.add(req)
    db.session.flush()
    highest = 0
    for version_element in versions:
        number = int_attr(version_element, "number")
        if number != highest + 1:
            raise XMLExchangeError(
                "requirement version history must be contiguous from version 1",
                line=getattr(version_element, "sourceline", None),
                element=version_element.tag)
        _create_requirement_version(req, version_element, number)
        highest = number
    req.current_version = int_attr(element, "current-version", highest) or highest
    if req.current_version < 1 or req.current_version > highest:
        req.current_version = highest
    req.version_seq = highest
    _import_requirement_keywords(element, req, ctx)
    _import_custom_values(element, "requirement", req.id, ctx, identifier)
    _import_attachments(element, "requirement", req.id, ctx)
    return req


def _append_imported_requirement_version(requirement, element):
    versions = _version_elements(element)
    latest = versions[-1]
    number = (requirement.version_seq or requirement.current_version or 0) + 1
    _create_requirement_version(requirement, latest, number)
    requirement.current_version = number
    requirement.version_seq = number
    requirement.type = _enum(TMRequirementType, require_attr(element, "type"),
                             element, "requirement type")
    requirement.status = _enum(TMRequirementStatus,
                               require_attr(element, "status"), element,
                               "requirement status")
    requirement.priority = _limited(element.get("priority") or requirement.priority, 16)


def _source_mastered(requirement):
    try:
        from .ers_svc import source_link_for_requirement
        return source_link_for_requirement(requirement.id) is not None
    except Exception:
        return False


def _import_requirement(element, spec, ctx, policy):
    source_identifier = require_attr(element, "identifier")
    existing = TMRequirement.query.filter_by(
        project_id=ctx.project.id, identifier=source_identifier).first()
    if existing is not None and policy == POLICY_SKIP:
        ctx.requirement_map[source_identifier] = existing
        ctx.row("requirement", "skipped", source_identifier, existing.identifier)
        return existing
    if existing is not None and policy == POLICY_NEW_VERSION:
        if _source_mastered(existing):
            raise XMLExchangeError(
                "requirement is mastered by an external requirement source; "
                "XML version update refused",
                line=getattr(element, "sourceline", None), element=element.tag)
        _append_imported_requirement_version(existing, element)
        _import_requirement_keywords(element, existing, ctx)
        _import_custom_values(element, "requirement", existing.id, ctx,
                              source_identifier)
        _import_attachments(element, "requirement", existing.id, ctx)
        ctx.requirement_map[source_identifier] = existing
        ctx.row("requirement", "changed", source_identifier,
                existing.identifier, "new version appended")
        return existing
    requirement = _create_imported_requirement(spec, element, ctx)
    ctx.requirement_map[source_identifier] = requirement
    ctx.row("requirement", "created" if existing is None else "renamed",
            source_identifier, requirement.identifier)
    return requirement


def _import_requirements(root, ctx, policy):
    container = _first(root, REQ_SPECS_ELEMENT)
    for spec_element in _child_elements(container, "specification"):
        spec = _import_req_spec(spec_element, ctx, policy)
        for group_element in _child_elements(spec_element, "group"):
            _import_req_group(group_element, spec, ctx, policy)
        for requirement_element in _child_elements(spec_element, "requirement"):
            _import_requirement(requirement_element, spec, ctx, policy)


def _case_by_source(ctx, identifier):
    if identifier in ctx.case_map:
        return ctx.case_map[identifier]
    return TMTestCase.query.filter_by(
        project_id=ctx.project.id, identifier=identifier).first()


def _requirement_by_source(ctx, identifier):
    if identifier in ctx.requirement_map:
        return ctx.requirement_map[identifier]
    return TMRequirement.query.filter_by(
        project_id=ctx.project.id, identifier=identifier).first()


def _import_case_relations(root, ctx):
    spec = _first(root, "specification")
    container = _first(spec, "case-relations") if spec is not None else None
    for element in _child_elements(container, "relation"):
        source = _case_by_source(ctx, require_attr(element, "source"))
        target = _case_by_source(ctx, require_attr(element, "target"))
        if source is None or target is None:
            raise XMLExchangeError(
                "case relation endpoint cannot be resolved",
                line=getattr(element, "sourceline", None), element=element.tag)
        rel_type = relation_type_value(require_attr(element, "type"))
        if find_duplicate_relation(ctx.project.id, source.id, target.id, rel_type):
            ctx.row("case relation", "reused",
                    f"{source.identifier}->{target.identifier}")
            continue
        create_relation(ctx.project, source, target, rel_type, ctx.actor_name)
        ctx.row("case relation", "created",
                f"{require_attr(element, 'source')}->{require_attr(element, 'target')}",
                f"{source.identifier}->{target.identifier}")


def _import_requirement_relations(root, ctx):
    container = _first(root, REQ_SPECS_ELEMENT)
    for spec in _child_elements(container, "specification"):
        relations = _first(spec, "requirement-relations")
        for element in _child_elements(relations, "relation"):
            source = _requirement_by_source(ctx, require_attr(element, "source"))
            target = _requirement_by_source(ctx, require_attr(element, "target"))
            if source is None or target is None:
                raise XMLExchangeError(
                    "requirement relation endpoint cannot be resolved",
                    line=getattr(element, "sourceline", None), element=element.tag)
            rel_type = _enum(TMRequirementRelationType,
                             require_attr(element, "type"), element,
                             "requirement relation type")
            duplicate = TMRequirementRelation.query.filter_by(
                project_id=ctx.project.id, requirement_id=source.id,
                related_requirement_id=target.id, relation_type=rel_type).first()
            if duplicate is None:
                db.session.add(TMRequirementRelation(
                    project_id=ctx.project.id, requirement_id=source.id,
                    related_requirement_id=target.id, relation_type=rel_type,
                    created_by=ctx.actor_name))
                ctx.row("requirement relation", "created",
                        f"{source.identifier}->{target.identifier}")
            else:
                ctx.row("requirement relation", "reused",
                        f"{source.identifier}->{target.identifier}")


def _import_requirement_case_link(element, ctx):
    req = _requirement_by_source(ctx, require_attr(element, "requirement"))
    case = _case_by_source(ctx, require_attr(element, "case"))
    if req is None or case is None:
        ctx.warning(OBJECT_REQUIREMENT_LINK,
                    require_attr(element, "requirement"),
                    "endpoint cannot be resolved; link dropped")
        return
    exists = TMReqCaseLink.query.filter_by(
        requirement_id=req.id, case_id=case.id).first()
    if exists is not None:
        ctx.row(OBJECT_REQUIREMENT_LINK, "reused",
                f"{req.identifier}->{case.identifier}")
        return
    version = int_attr(element, "requirement-version", 1) or 1
    if req.version_row(version) is None:
        raise XMLExchangeError(
            f"requirement version {version} does not exist for the coverage link",
            line=getattr(element, "sourceline", None), element=element.tag)
    db.session.add(TMReqCaseLink(
        requirement_id=req.id, case_id=case.id,
        requirement_version=version))
    ctx.row(OBJECT_REQUIREMENT_LINK, "created",
            f"{require_attr(element, 'requirement')}->{require_attr(element, 'case')}",
            f"{req.identifier}->{case.identifier}")


def _import_requirement_case_links(root, ctx):
    spec = _first(root, "specification")
    container = _first(spec, "requirement-links") if spec is not None else None
    for element in _child_elements(container, "link"):
        _import_requirement_case_link(element, ctx)


def _find_plan(ctx, element):
    identifier = require_attr(element, "identifier")
    plan = TMPlan.query.filter_by(project_id=ctx.project.id,
                                  identifier=identifier).first()
    if plan is None:
        plan = TMPlan.query.filter_by(
            project_id=ctx.project.id, name=require_attr(element, "name")).first()
    return plan


def _create_plan(element, ctx, existing=None):
    name = _limited(require_attr(element, "name"), 255)
    if existing is not None:
        names = {row.name for row in TMPlan.query.filter_by(
            project_id=ctx.project.id).all()}
        name = _unique_name(names, name)
    plan = TMPlan(
        project_id=ctx.project.id,
        identifier=ctx.project.next_identifier("PLAN"), name=name,
        description=child_text(element, "description"),
        status=_enum(TMPlanStatus, require_attr(element, "status"),
                     element, "plan status"),
        planned_start=_limited(element.get("planned-start"), 10),
        planned_end=_limited(element.get("planned-end"), 10),
        owner=_limited(element.get("owner"), 64),
        auto_adopt_newer_versions=bool_attr(element, "auto-adopt"),
        created_by=ctx.actor_name)
    db.session.add(plan)
    db.session.flush()
    return plan


def _import_plan_platforms(element, plan, ctx):
    container = _first(element, "platforms")
    for item in _child_elements(container, "platform-ref"):
        name = require_attr(item, "name")
        platform = ctx.platforms.get(name) or TMPlatform.query.filter_by(
            project_id=ctx.project.id, name=name).first()
        if platform is None:
            platform = TMPlatform(project_id=ctx.project.id, name=name,
                                  description="", active=True)
            db.session.add(platform)
            db.session.flush()
        ctx.platforms[name] = platform
        if TMPlanPlatform.query.filter_by(
                plan_id=plan.id, platform_id=platform.id).first() is None:
            db.session.add(TMPlanPlatform(plan_id=plan.id,
                                          platform_id=platform.id))


def _import_plan_entries(element, plan, ctx):
    container = _first(element, "entries")
    for item in _child_elements(container, "entry"):
        source_case = require_attr(item, "case")
        case = _case_by_source(ctx, source_case)
        if case is None:
            raise XMLExchangeError(
                f"plan entry case cannot be resolved: {source_case}",
                line=getattr(item, "sourceline", None), element=item.tag)
        number = int_attr(item, "pinned-version")
        version = case.version_row(number)
        if version is None:
            raise XMLExchangeError(
                f"pinned case version {number} does not exist for {source_case}",
                line=getattr(item, "sourceline", None), element=item.tag)
        if TMPlanEntry.query.filter_by(plan_id=plan.id, case_id=case.id).first() is None:
            db.session.add(TMPlanEntry(
                plan_id=plan.id, case_id=case.id, pinned_version_id=version.id,
                position=int_attr(item, "position", 0) or 0,
                urgency=_limited(item.get("urgency"), 16),
                detached=bool_attr(item, "detached")))
            ctx.row("plan entry", "created", source_case, case.identifier)
        else:
            ctx.row("plan entry", "reused", source_case, case.identifier)


def _import_plan_builds(element, plan, source_identifier, ctx):
    container = _first(element, "builds")
    for item in _child_elements(container, "build"):
        name = _limited(require_attr(item, "name"), 255)
        build = TMBuild.query.filter_by(plan_id=plan.id, name=name).first()
        if build is None:
            build = TMBuild(
                plan_id=plan.id, name=name,
                description=child_text(item, "description"),
                release_date=_limited(item.get("release-date"), 10),
                state=_enum(TMBuildState, require_attr(item, "state"),
                            item, "build state"),
                product_version=_limited(item.get("product-version"), 128),
                carry_forward=bool_attr(item, "carry-forward"),
                active=bool_attr(item, "active", True),
                created_by=ctx.actor_name)
            db.session.add(build)
            db.session.flush()
            _import_custom_values(item, "build", build.id, ctx, name)
            _import_attachments(item, "build", build.id, ctx)
            ctx.row("build", "created", name, name)
        else:
            ctx.row("build", "reused", name, name)
        ctx.build_map[(source_identifier, name)] = build


def _assignment_parts(item, plan, source_identifier, ctx):
    case = _case_by_source(ctx, require_attr(item, "case"))
    build = ctx.build_map.get((source_identifier, require_attr(item, "build")))
    platform_name = item.get("platform") or ""
    platform = ctx.platforms.get(platform_name) if platform_name else None
    user = _user_by_username(require_attr(item, "user"))
    entry = TMPlanEntry.query.filter_by(
        plan_id=plan.id, case_id=case.id).first() if case else None
    return case, build, platform, user, entry


def _assignment_query(entry, build, platform):
    query = TMAssignment.query.filter_by(entry_id=entry.id,
                                         build_id=build.id)
    if platform is not None:
        return query.filter_by(platform_id=platform.id)
    return query.filter(TMAssignment.platform_id.is_(None))


def _add_imported_assignment(item, entry, build, platform, user, ctx):
    db.session.add(TMAssignment(
        entry_id=entry.id, build_id=build.id,
        platform_id=platform.id if platform else None,
        user_id=user.id, due_date=_limited(item.get("due-date"), 10),
        assigned_by=_limited(item.get("assigned-by") or ctx.actor_name, 64)))


def _import_assignments(element, plan, source_identifier, ctx):
    container = _first(element, "assignments")
    for item in _child_elements(container, "assignment"):
        case, build, platform, user, entry = _assignment_parts(
            item, plan, source_identifier, ctx)
        if case is None or build is None or user is None or entry is None:
            ctx.warning("assignment", require_attr(item, "case"),
                        "case, build or user cannot be resolved; assignment dropped")
            continue
        exists = _assignment_query(entry, build, platform).first() is not None
        if not exists:
            _add_imported_assignment(item, entry, build, platform, user, ctx)
        ctx.row("assignment", "reused" if exists else "created",
                case.identifier, user.username)

def _import_milestones(element, plan, ctx):
    container = _first(element, "milestones")
    for item in _child_elements(container, "milestone"):
        name = _limited(require_attr(item, "name"), 255)
        if TMMilestone.query.filter_by(plan_id=plan.id, name=name).first() is not None:
            ctx.row("milestone", "reused", name, name)
            continue
        db.session.add(TMMilestone(
            plan_id=plan.id, name=name,
            target_date=_limited(item.get("target-date"), 10),
            description=child_text(item, "description"),
            goal_basis=_limited(item.get("goal-basis") or "executed", 16),
            goal_overall=int_attr(item, "goal-overall"),
            goal_high=int_attr(item, "goal-high"),
            goal_medium=int_attr(item, "goal-medium"),
            goal_low=int_attr(item, "goal-low"),
            position=int_attr(item, "position", 0) or 0,
            created_by=ctx.actor_name))
        ctx.row("milestone", "created", name, name)


def _import_plan(element, ctx, policy):
    source_identifier = require_attr(element, "identifier")
    existing = _find_plan(ctx, element)
    if existing is not None and policy in (POLICY_SKIP, POLICY_NEW_VERSION):
        ctx.plan_map[source_identifier] = existing
        ctx.plan_map[require_attr(element, "name")] = existing
        ctx.plan_map[existing.name] = existing
        ctx.plan_key_map[source_identifier] = existing
        ctx.row("plan", "skipped" if policy == POLICY_SKIP else "reused",
                source_identifier, existing.identifier)
        for build in TMBuild.query.filter_by(plan_id=existing.id).all():
            ctx.build_map[(source_identifier, build.name)] = build
        return existing
    plan = _create_plan(element, ctx, existing)
    _import_plan_platforms(element, plan, ctx)
    _import_plan_entries(element, plan, ctx)
    _import_plan_builds(element, plan, source_identifier, ctx)
    _import_assignments(element, plan, source_identifier, ctx)
    _import_milestones(element, plan, ctx)
    _import_custom_values(element, "plan", plan.id, ctx, source_identifier)
    _import_attachments(element, "plan", plan.id, ctx)
    ctx.plan_map[source_identifier] = plan
    ctx.plan_map[require_attr(element, "name")] = plan
    ctx.plan_map[plan.name] = plan
    ctx.plan_key_map[source_identifier] = plan
    ctx.row("plan", "created" if existing is None else "renamed",
            source_identifier, plan.identifier)
    return plan


def _import_plans(root, ctx, policy):
    container = _first(root, "plans")
    for element in _child_elements(container, "plan"):
        _import_plan(element, ctx, policy)


def _resolve_result_case(ctx, element):
    source_identifier = require_attr(element, "case")
    case = _case_by_source(ctx, source_identifier)
    return case, source_identifier


def _resolve_result_plan(ctx, element):
    name = require_attr(element, "plan")
    plan = ctx.plan_map.get(name)
    if plan is not None:
        return plan, name
    plan = TMPlan.query.filter_by(project_id=ctx.project.id, name=name).first()
    if plan is None:
        plan = TMPlan.query.filter_by(project_id=ctx.project.id,
                                      identifier=name).first()
    return plan, name


def _resolve_result_version(case, plan, element):
    number = int_attr(element, "case-version")
    if number:
        version = case.version_row(number)
        if version is not None:
            return version
    entry = TMPlanEntry.query.filter_by(
        plan_id=plan.id, case_id=case.id).first()
    if entry is not None:
        pinned = db.session.get(TMTestCaseVersion, entry.pinned_version_id)
        if pinned is not None:
            return pinned
    return case.version_row()


def _result_unmatched(ctx, label, unmatched_policy):
    message = "case, plan, build or platform name cannot be resolved"
    if unmatched_policy == UNMATCHED_REPORT:
        ctx.warnings.append({"object_type": OBJECT_EXECUTION_RESULT,
                             "source": label, "message": message})
        ctx.row(OBJECT_EXECUTION_RESULT, "unmatched", label, message=message)
    else:
        ctx.row(OBJECT_EXECUTION_RESULT, "skipped", label, message=message)
    return None


def _result_platform(ctx, element):
    platform_name = element.get("platform") or ""
    platform = ctx.platforms.get(platform_name) if platform_name else None
    if platform_name and platform is None:
        platform = TMPlatform.query.filter_by(
            project_id=ctx.project.id, name=platform_name).first()
    return platform_name, platform


def _result_references(element, ctx):
    case, case_label = _resolve_result_case(ctx, element)
    plan, plan_label = _resolve_result_plan(ctx, element)
    label = f"{case_label} / {plan_label}"
    if case is None or plan is None:
        return None, None, None, None, None, label
    build = TMBuild.query.filter_by(
        plan_id=plan.id, name=require_attr(element, "build")).first()
    platform_name, platform = _result_platform(ctx, element)
    plan_platform_ids = {row.id for row in plan.platforms}
    if plan_platform_ids:
        platform_matches_plan = platform is not None \
            and platform.id in plan_platform_ids
    else:
        platform_matches_plan = platform is None and not platform_name
    if build is None or not platform_matches_plan:
        return case, plan, None, None, None, label
    version = _resolve_result_version(case, plan, element)
    return case, plan, build, platform, version, label


def _result_inventory(ctx, element):
    inventory_name = element.get("inventory-item") or ""
    if not inventory_name:
        return None
    return ctx.inventory.get(inventory_name) or TMInventoryItem.query.filter_by(
        project_id=ctx.project.id, name=inventory_name).first()


def _create_result_execution(element, ctx, case, plan, build, platform, version):
    inventory = _result_inventory(ctx, element)
    execution = TMExecution(
        plan_id=plan.id, case_id=case.id, build_id=build.id,
        platform_id=platform.id if platform else None,
        inventory_item_id=inventory.id if inventory else None,
        case_version_id=version.id,
        status=_enum(TMResultStatus, require_attr(element, "status"),
                     element, "result status"),
        origin=TMResultOrigin.IMPORT,
        executor=_limited(require_attr(element, "executor"), 64),
        executed_at=_parse_dt(require_attr(element, "executed-at"),
                              naive=True, element=element),
        duration_seconds=int_attr(element, "duration-seconds"),
        corrections=int_attr(element, "corrections", 0) or 0,
        notes=child_text(element, "notes"))
    db.session.add(execution)
    db.session.flush()
    return execution


def _import_result_steps(element, execution, ctx):
    steps = _first(element, "steps")
    for step_element in _child_elements(steps, "step"):
        status_text = step_element.get("status") or ""
        step = TMExecutionStep(
            execution_id=execution.id,
            position=int_attr(step_element, "position", 0) or 0,
            status=_enum(TMResultStatus, status_text, step_element,
                         "step result status") if status_text else None,
            actual=child_text(step_element, "actual"))
        db.session.add(step)
        db.session.flush()
        _import_attachments(step_element, "execution_step", step.id, ctx)


def _import_result(element, ctx, unmatched_policy):
    case, plan, build, platform, version, label = _result_references(element, ctx)
    if case is None or plan is None or build is None or version is None:
        return _result_unmatched(ctx, label, unmatched_policy)
    execution = _create_result_execution(
        element, ctx, case, plan, build, platform, version)
    _import_result_steps(element, execution, ctx)
    if ctx.signature_auth is not None:
        db.session.flush()
        sign_object(
            ctx.actor, ctx.signature_auth, action="result_recording",
            object_type="execution", object_id=execution.id,
            object_version=execution.sequence,
            object_identifier=f"execution #{execution.sequence}",
            content_hash=execution_content_hash(execution),
            project_id=ctx.project.id, comment=signature_comment(),
            content_reference=f"tm.execution/{execution.id}")
    _import_custom_values(element, "execution", execution.id, ctx, label)
    _import_attachments(element, "execution", execution.id, ctx)
    ctx.created_execution_ids.append(execution.id)
    ctx.row(OBJECT_EXECUTION_RESULT, "created", label, case.identifier)
    return execution

def _import_results(root, ctx, unmatched_policy):
    container = _first(root, "execution-results")
    for element in _child_elements(container, "result"):
        _import_result(element, ctx, unmatched_policy)


def execute_xml_import(project, root, archive_bytes, actor,
                       policy=POLICY_RENAME,
                       unmatched_policy=UNMATCHED_REPORT,
                       created_execution_ids=None, signature_auth=None):
    """Atomically import a validated canonical document.

    The caller owns commit/rollback. Object rows are transactional; attachment
    bytes already written to the active destination are removed if the caller
    propagates an exception before commit.
    """
    policy = normalize_policy(policy)
    unmatched_policy = normalize_unmatched_policy(unmatched_policy)
    ctx = XMLImportContext(project, archive_bytes, actor,
                           signature_auth=signature_auth)
    if created_execution_ids is not None:
        ctx.created_execution_ids = created_execution_ids
    try:
        _import_keywords(root, ctx)
        _import_platforms(root, ctx)
        _import_inventory(root, ctx)
        _import_custom_field_definitions(root, ctx)
        _import_specification(root, ctx, policy)
        _import_requirements(root, ctx, policy)
        _import_case_relations(root, ctx)
        _import_requirement_relations(root, ctx)
        _import_requirement_case_links(root, ctx)
        _import_plans(root, ctx, policy)
        _import_results(root, ctx, unmatched_policy)
        db.session.flush()
    except Exception:
        ctx.cleanup_stored_attachments()
        raise
    counts = {}
    for row in ctx.report:
        counts[row["action"]] = counts.get(row["action"], 0) + 1
    return {"format": format_of_root(root) or FORMAT_PROJECT,
            "rows": ctx.report, "warnings": ctx.warnings,
            "counts": counts}


ACTION_CREATE = "create"
ACTION_CREATE_OR_REUSE = "create-or-reuse"
ACTION_RENAME_CREATE = "rename-create"
OBJECT_EXECUTION_RESULT = "execution result"
OBJECT_REQUIREMENT_LINK = "requirement link"
OBJECT_REQUIREMENT_SPECIFICATION = "requirement specification"


def _preview_row(rows, kind, action, source, message=""):
    rows.append({"object_type": kind, "action": action,
                 "source": source, "message": message})


def _versioned_preview_action(exists, policy):
    if not exists:
        return ACTION_CREATE
    if policy == POLICY_SKIP:
        return "skip"
    if policy == POLICY_NEW_VERSION:
        return "new-version"
    return ACTION_RENAME_CREATE


def _preview_specification_rows(project, spec, policy, rows):
    for element in spec.findall("suite"):
        _preview_row(rows, "suite", ACTION_CREATE_OR_REUSE,
                     element.get("key") or "", element.get("name") or "")
    for element in spec.findall("case"):
        identifier = element.get("identifier") or ""
        exists = TMTestCase.query.filter_by(
            project_id=project.id, identifier=identifier).first() is not None
        _preview_row(rows, "case", _versioned_preview_action(exists, policy),
                     identifier)


def _preview_requirement_rows(project, container, policy, rows):
    for spec_element in container.findall("specification"):
        _preview_row(rows, OBJECT_REQUIREMENT_SPECIFICATION,
                     ACTION_CREATE_OR_REUSE, spec_element.get("key") or "",
                     spec_element.get("title") or "")
        for element in spec_element.findall("requirement"):
            identifier = element.get("identifier") or ""
            exists = TMRequirement.query.filter_by(
                project_id=project.id, identifier=identifier).first() is not None
            _preview_row(rows, "requirement",
                         _versioned_preview_action(exists, policy), identifier)


def _preview_plan_action(exists, policy):
    if not exists:
        return ACTION_CREATE
    if policy == POLICY_SKIP:
        return "skip"
    if policy == POLICY_RENAME:
        return ACTION_RENAME_CREATE
    return ACTION_CREATE_OR_REUSE


def _preview_plan_rows(project, plans, policy, rows):
    for element in plans.findall("plan"):
        identifier = element.get("identifier") or ""
        exists = TMPlan.query.filter_by(
            project_id=project.id, identifier=identifier).first() is not None
        _preview_row(rows, "plan", _preview_plan_action(exists, policy),
                     identifier, element.get("name") or "")


def _preview_result_rows(results, rows):
    for element in results.findall("result"):
        message = f"{element.get('plan') or ''} / {element.get('build') or ''}"
        _preview_row(rows, OBJECT_EXECUTION_RESULT, ACTION_CREATE,
                     element.get("case") or "", message)


def preview_xml_import(project, root, policy=POLICY_RENAME,
                       unmatched_policy=UNMATCHED_REPORT):
    """Build a non-mutating per-object preview for the confirm step."""
    policy = normalize_policy(policy)
    unmatched_policy = normalize_unmatched_policy(unmatched_policy)
    rows = []
    spec = root.find("specification")
    if spec is not None:
        _preview_specification_rows(project, spec, policy, rows)
    req_container = root.find(REQ_SPECS_ELEMENT)
    if req_container is not None:
        _preview_requirement_rows(project, req_container, policy, rows)
    plans = root.find("plans")
    if plans is not None:
        _preview_plan_rows(project, plans, policy, rows)
    results = root.find("execution-results")
    if results is not None:
        _preview_result_rows(results, rows)
    counts = {}
    for row in rows:
        counts[row["action"]] = counts.get(row["action"], 0) + 1
    return {"format": format_of_root(root), "rows": rows, "counts": counts,
            "policy": policy, "unmatched_policy": unmatched_policy}

def compress_payload(payload):
    import gzip
    return gzip.compress(payload, compresslevel=6)


def decompress_payload(payload, limit=None):
    """Inflate a stored preview payload with a hard output ceiling."""
    import gzip
    from .xml_format import MAX_ARCHIVE_BYTES
    limit = limit or (MAX_ARCHIVE_BYTES + 1)
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(payload)) as stream:
            data = stream.read(limit + 1)
    except (OSError, EOFError) as exc:
        raise XMLExchangeError("stored import payload is corrupt") from exc
    if len(data) > limit:
        raise XMLExchangeError("stored import payload exceeds its size limit")
    return data
